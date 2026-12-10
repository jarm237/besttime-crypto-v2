"""N8 Historical Deribit DVOL (1D) Adapter & 4-Arm Matched DEV Evaluator.

Minimal, auditable extension to N5-N7 measuring whether historical Deribit DVOL
(`resolution=1D`, `GET /api/v2/public/get_volatility_index_data`) adds incremental
forecasting information for BTCUSDT realized variance on 2022-2023 historical DEV.

Hard scientific & PIT invariants:
- Explicitly labeled `HISTORICAL_NON_NATIVE_PIT_DEV` / `HISTORICAL_ASSUMED_PUBLICATION_LAG`
  (`historical_native_pit=False`).
- Integrity recorded as retrieved HTTP response SHA-256 content hashes, NOT exchange-signed
  archive checksums (`RETRIEVED_RESPONSE_CONTENT_HASH_NOT_EXCHANGE_SIGNED`).
- Empirically verified Deribit 1D OHLC interval semantics: `candle_end = candle_start + 24h`.
- Eligibility requires `candle_end + assumed_lag_ms <= decision_at`; never uses incomplete
  day candles, never forward-fills unavailable DVOL days.
- Strict naming separation: `C_DVOL_ONLY` and `D_DVOL_ONLY` exclude ATM IV 7d/30d, term
  structure, and skew and are NEVER aliased to full N4 Options arms.
- Fits and evaluates all 4 arms on identical eligible training and evaluation populations.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Sequence

import httpx

from pit_collector.config import canonical, stamp
from .baselines import (
    DEFAULT_FORECAST_FLOOR,
    DEFAULT_RIDGE_EPS,
    ForecastPrediction,
    PureHARRVModel,
    _fit_ols_deterministic,
    _quantile_sorted,
    evaluate_forecasts,
    qlike_loss,
)
from .features import (
    FEATURE_NOT_READY_COVERAGE_GAP,
    FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
    FEATURE_READY,
)
from .historical import _guard_outside_evidence_roots, validate_epoch_ms
from .historical_derivatives import (
    AVAILABILITY_CLASS_ASSUMED_LAG,
    LAG_SCENARIOS_MS,
    N7DevRow,
    N7_FUNDING_BASIS_FEATURES,
    N7_OI_FEATURES,
    N7_PRICE_FEATURES,
    VARIANT_A,
    VARIANT_B2,
)
from .targets import DAY_MS, PROVENANCE_HISTORICAL_DEV, purged_chronological_split

DERIBIT_DVOL_URL = "https://www.deribit.com/api/v2/public/get_volatility_index_data"
DVOL_INTEGRITY_CLASS = "RETRIEVED_RESPONSE_CONTENT_HASH_NOT_EXCHANGE_SIGNED"
DVOL_MAX_ALLOWED_CANDLE_START_MS = 1_703_980_800_000  # 2023-12-31T00:00:00.000Z (no 2024+ candles)

# Strict N8 exploratory arm identifiers (NEVER relabeled as full N4 Options arms!)
ARM_N8_A = "A_PRICE_ONLY"
ARM_N8_B = "B_PRICE_PLUS_DERIVATIVES"
ARM_N8_C_DVOL = "C_DVOL_ONLY"
ARM_N8_D_DVOL = "D_DVOL_ONLY"
N8_ARMS = (ARM_N8_A, ARM_N8_B, ARM_N8_C_DVOL, ARM_N8_D_DVOL)

N8_DVOL_FEATURES = ("dvol_level", "dvol_change_1d")
FORBIDDEN_FULL_OPTIONS_FEATURES = frozenset({
    "atm_iv_7d", "atm_iv_30d", "iv_term_spread_30d_7d", "iv_skew_proxy",
})

N8_ARM_FEATURES: dict[str, tuple[str, ...]] = {
    ARM_N8_A: N7_PRICE_FEATURES,
    ARM_N8_B: N7_PRICE_FEATURES + N7_FUNDING_BASIS_FEATURES + N7_OI_FEATURES,
    ARM_N8_C_DVOL: N7_PRICE_FEATURES + N8_DVOL_FEATURES,
    ARM_N8_D_DVOL: N7_PRICE_FEATURES + N7_FUNDING_BASIS_FEATURES + N7_OI_FEATURES + N8_DVOL_FEATURES,
}

N8_CONTRASTS = (
    ("C_DVOL_ONLY_vs_A", ARM_N8_A, ARM_N8_C_DVOL, "Incremental historical DVOL over frozen B2 Pure HAR-RV"),
    ("D_DVOL_ONLY_vs_C_DVOL_ONLY", ARM_N8_C_DVOL, ARM_N8_D_DVOL, "Incremental historical Derivatives conditional on DVOL"),
    ("D_DVOL_ONLY_vs_B", ARM_N8_B, ARM_N8_D_DVOL, "Incremental historical DVOL conditional on Derivatives"),
    ("B_vs_A", ARM_N8_A, ARM_N8_B, "Incremental historical Derivatives over frozen B2 Pure HAR-RV"),
)


def fetch_deribit_dvol_1d_history(
    *,
    start_ms: int,
    end_ms: int,
    output_dir: Path | str,
    currency: str = "BTC",
    forbidden_evidence_roots: Sequence[Path | str] = (),
    timeout_s: float = 30.0,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """Fetch and persist bounded Deribit DVOL 1D OHLC history with raw HTTP content hash."""
    if start_ms >= end_ms:
        raise ValueError("start_ms must be strictly less than end_ms")
    if end_ms > DVOL_MAX_ALLOWED_CANDLE_START_MS + DAY_MS:
        raise ValueError("end_ms exceeds 2023-12-31 DEV boundary; 2024+ DVOL is prohibited in N8 DEV")

    out = Path(output_dir).resolve()
    _guard_outside_evidence_roots(out, forbidden_evidence_roots)
    out.mkdir(parents=True, exist_ok=True)

    params = {
        "currency": currency,
        "start_timestamp": int(start_ms),
        "end_timestamp": int(end_ms),
        "resolution": "1D",
    }
    own = client is None
    http = client if client is not None else httpx.Client(timeout=timeout_s, follow_redirects=True)
    try:
        resp = http.get(DERIBIT_DVOL_URL, params=params)
        resp.raise_for_status()
        raw_bytes = resp.content
        request_url = str(resp.request.url)
        http_status = int(resp.status_code)
    finally:
        if own:
            http.close()

    retrieved_at_utc = stamp(int(datetime.now(timezone.utc).timestamp() * 1000))
    raw_sha256 = hashlib.sha256(raw_bytes).hexdigest()

    raw_path = out / f"deribit_dvol_{currency}_1D_{start_ms}_{end_ms}.raw.json"
    raw_path.write_bytes(raw_bytes)

    parsed = json.loads(raw_bytes.decode("utf-8"))
    if parsed.get("error") is not None:
        raise ValueError(f"Deribit JSON-RPC error: {parsed['error']}")

    meta = {
        "endpoint": DERIBIT_DVOL_URL,
        "request_url": request_url,
        "request_params": params,
        "http_status": http_status,
        "retrieved_at_utc": retrieved_at_utc,
        "raw_response_path": str(raw_path),
        "raw_response_byte_size": len(raw_bytes),
        "raw_response_sha256": raw_sha256,
        "integrity_class": DVOL_INTEGRITY_CLASS,
        "exchange_signed_checksum": False,
        "source_provenance": PROVENANCE_HISTORICAL_DEV,
        "availability_class": AVAILABILITY_CLASS_ASSUMED_LAG,
        "historical_native_pit": False,
    }
    meta_path = out / f"deribit_dvol_{currency}_1D_{start_ms}_{end_ms}.meta.json"
    meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return meta


def load_deribit_dvol_1d_payload(
    raw_json_path: Path | str,
    *,
    expected_start_ms: int,
    expected_end_ms_excl: int,
    expected_sha256: str | None = None,
) -> tuple[dict[int, dict[str, Any]], dict[str, Any]]:
    """Verify raw content hash, validate 1D OHLC candles, and index by `candle_end_ms`.

    Empirically verified Deribit 1D semantics: `candle_start_ms = row[0]` (UTC midnight),
    `candle_end_ms = candle_start_ms + DAY_MS`.
    """
    p = Path(raw_json_path)
    raw_bytes = p.read_bytes()
    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    if expected_sha256 is not None and actual_sha != expected_sha256:
        raise ValueError(f"DVOL raw response content hash mismatch: expected {expected_sha256}, got {actual_sha}")

    payload = json.loads(raw_bytes.decode("utf-8"))
    if payload.get("error") is not None:
        raise ValueError(f"Deribit JSON-RPC error payload: {payload['error']}")
    raw_rows = payload.get("result", {}).get("data")
    if not isinstance(raw_rows, list):
        raise ValueError("Malformed Deribit DVOL payload: result.data must be a list")

    by_candle_end: dict[int, dict[str, Any]] = {}
    dup_exact = 0
    nonmono = 0
    misaligned_day = 0
    malformed_ohlc = 0
    out_of_bounds_skipped = 0
    prev_start: int | None = None

    for idx, row in enumerate(raw_rows):
        if not isinstance(row, list) or len(row) < 5:
            malformed_ohlc += 1
            continue
        ts_ms = validate_epoch_ms(str(row[0]), "dvol_candle_start")
        if prev_start is not None and ts_ms <= prev_start:
            nonmono += 1
        prev_start = ts_ms

        if ts_ms < expected_start_ms or ts_ms >= expected_end_ms_excl:
            out_of_bounds_skipped += 1
            continue
        if ts_ms % DAY_MS != 0:
            misaligned_day += 1
            continue

        try:
            o_v, h_v, l_v, c_v = float(row[1]), float(row[2]), float(row[3]), float(row[4])
        except (TypeError, ValueError):
            malformed_ohlc += 1
            continue
        if not (
            math.isfinite(o_v) and math.isfinite(h_v) and math.isfinite(l_v) and math.isfinite(c_v)
            and 0.0 < l_v <= o_v <= h_v <= 500.0
            and 0.0 < l_v <= c_v <= h_v <= 500.0
        ):
            malformed_ohlc += 1
            continue

        candle_end_ms = ts_ms + DAY_MS
        candle = {
            "candle_start_ms": ts_ms,
            "candle_start_utc": stamp(ts_ms),
            "candle_end_ms": candle_end_ms,
            "candle_end_utc": stamp(candle_end_ms),
            "open": o_v,
            "high": h_v,
            "low": l_v,
            "close": c_v,
        }
        if candle_end_ms in by_candle_end:
            if (
                by_candle_end[candle_end_ms]["open"] == o_v
                and by_candle_end[candle_end_ms]["high"] == h_v
                and by_candle_end[candle_end_ms]["low"] == l_v
                and by_candle_end[candle_end_ms]["close"] == c_v
            ):
                dup_exact += 1
            else:
                raise ValueError(f"Conflicting duplicate DVOL 1D candle at {stamp(ts_ms)}")
            continue
        by_candle_end[candle_end_ms] = candle

    expected_starts = list(range(expected_start_ms, expected_end_ms_excl, DAY_MS))
    present_starts = {c["candle_start_ms"] for c in by_candle_end.values()}
    missing_days = [stamp(s)[:10] for s in expected_starts if s not in present_starts]

    qa = {
        "dataset_type": "deribit_dvol_btc_1D",
        "source_provenance": PROVENANCE_HISTORICAL_DEV,
        "availability_class": AVAILABILITY_CLASS_ASSUMED_LAG,
        "integrity_class": DVOL_INTEGRITY_CLASS,
        "raw_response_sha256": actual_sha,
        "ohlc_interval_semantics": "candle_start=ts_utc_midnight; candle_end=candle_start+24h",
        "raw_row_count": len(raw_rows),
        "expected_day_count": len(expected_starts),
        "valid_in_range_candles": len(by_candle_end),
        "missing_day_count": len(missing_days),
        "missing_days": missing_days,
        "duplicate_exact_count": dup_exact,
        "nonmonotonic_count": nonmono,
        "misaligned_day_count": misaligned_day,
        "malformed_ohlc_count": malformed_ohlc,
        "out_of_bounds_skipped_count": out_of_bounds_skipped,
        "first_candle_start_utc": stamp(min(present_starts)) if present_starts else None,
        "last_candle_start_utc": stamp(max(present_starts)) if present_starts else None,
    }
    return by_candle_end, qa


@dataclass(frozen=True)
class N8DvolDevRow:
    decision_at: int
    feature_available_at: int | None
    target_start: int
    target_end: int
    target_observed_at: int | None
    horizon_days: int
    stream_id: str
    source_dataset_id: str
    source_provenance: str
    availability_class: str
    lag_scenario_id: str
    assumed_lag_ms: int
    dvol_candle_start_ms: int | None
    dvol_candle_end_ms: int | None
    dvol_age_seconds: float | None
    n7_row: N7DevRow
    features: dict[str, float | None]
    feature_statuses: dict[str, str]
    arm_readiness: dict[str, str]
    target_value: float | None
    target_status: str


def build_n8_dvol_panel(
    n7_rows: Sequence[N7DevRow],
    *,
    dvol_by_candle_end: dict[int, dict[str, Any]],
) -> list[N8DvolDevRow]:
    """Attach strictly causal completed 1D DVOL features (`candle_end + assumed_lag <= decision_at`)."""
    earliest_end = min(dvol_by_candle_end) if dvol_by_candle_end else None
    out: list[N8DvolDevRow] = []

    for r7 in sorted(n7_rows, key=lambda r: r.decision_at):
        if r7.source_provenance != PROVENANCE_HISTORICAL_DEV:
            raise ValueError(f"N8 requires {PROVENANCE_HISTORICAL_DEV}, got {r7.source_provenance}")
        if r7.target_start < r7.decision_at:
            raise ValueError("Causal boundary violated: target_start < decision_at")

        dec = r7.decision_at
        lag_ms = r7.assumed_lag_ms
        # Exact latest completed 1D candle satisfying `candle_end + lag_ms <= decision_at`
        max_candle_end = dec - lag_ms
        eligible_end = (max_candle_end // DAY_MS) * DAY_MS

        feats = dict(r7.features)
        f_st = dict(r7.feature_statuses)
        feats["dvol_level"] = None
        feats["dvol_change_1d"] = None

        dvol_start_ms: int | None = None
        dvol_end_ms: int | None = None
        dvol_age_s: float | None = None
        avail_candidates: list[int] = []
        if r7.feature_available_at is not None:
            avail_candidates.append(r7.feature_available_at)

        if eligible_end in dvol_by_candle_end:
            c0 = dvol_by_candle_end[eligible_end]
            assert c0["candle_end_ms"] + lag_ms <= dec
            dvol_start_ms = c0["candle_start_ms"]
            dvol_end_ms = c0["candle_end_ms"]
            dvol_age_s = (dec - dvol_end_ms) / 1000.0
            feats["dvol_level"] = float(c0["close"])
            f_st["dvol_level"] = FEATURE_READY
            avail_candidates.append(dvol_end_ms + lag_ms)

            prev_end = eligible_end - DAY_MS
            if prev_end in dvol_by_candle_end:
                c_prev = dvol_by_candle_end[prev_end]
                feats["dvol_change_1d"] = float(c0["close"]) - float(c_prev["close"])
                f_st["dvol_change_1d"] = FEATURE_READY
            else:
                f_st["dvol_change_1d"] = (
                    FEATURE_NOT_READY_INSUFFICIENT_HISTORY
                    if (earliest_end is None or prev_end < earliest_end)
                    else FEATURE_NOT_READY_COVERAGE_GAP
                )
        else:
            st_miss = (
                FEATURE_NOT_READY_INSUFFICIENT_HISTORY
                if (earliest_end is None or eligible_end < earliest_end)
                else FEATURE_NOT_READY_COVERAGE_GAP
            )
            f_st["dvol_level"] = st_miss
            f_st["dvol_change_1d"] = st_miss

        # Guard: DVOL must never populate full-options ATM IV / skew / term features
        for forbidden in FORBIDDEN_FULL_OPTIONS_FEATURES:
            if forbidden in feats:
                raise AssertionError(f"Forbidden full-options feature leaked into N8 DVOL-only panel: {forbidden}")

        feat_avail = max(avail_candidates) if avail_candidates else None
        if feat_avail is not None and feat_avail > dec:
            raise AssertionError("PIT violation: feature_available_at > decision_at")

        arm_ready: dict[str, str] = {}
        for arm_id, req in N8_ARM_FEATURES.items():
            sts = [f_st[k] for k in req]
            if all(s == FEATURE_READY for s in sts):
                arm_ready[arm_id] = FEATURE_READY
            elif FEATURE_NOT_READY_COVERAGE_GAP in sts:
                arm_ready[arm_id] = FEATURE_NOT_READY_COVERAGE_GAP
            else:
                arm_ready[arm_id] = FEATURE_NOT_READY_INSUFFICIENT_HISTORY

        out.append(
            N8DvolDevRow(
                decision_at=dec,
                feature_available_at=feat_avail,
                target_start=r7.target_start,
                target_end=r7.target_end,
                target_observed_at=r7.target_observed_at,
                horizon_days=r7.horizon_days,
                stream_id=r7.stream_id,
                source_dataset_id=r7.source_dataset_id,
                source_provenance=PROVENANCE_HISTORICAL_DEV,
                availability_class=AVAILABILITY_CLASS_ASSUMED_LAG,
                lag_scenario_id=r7.lag_scenario_id,
                assumed_lag_ms=lag_ms,
                dvol_candle_start_ms=dvol_start_ms,
                dvol_candle_end_ms=dvol_end_ms,
                dvol_age_seconds=dvol_age_s,
                n7_row=r7,
                features=feats,
                feature_statuses=f_st,
                arm_readiness=arm_ready,
                target_value=r7.target_value,
                target_status=r7.target_status,
            )
        )
    return out


class _N8StandardizedArmModel:
    """Deterministic train-only z-standardized Ridge model for B / C_DVOL_ONLY / D_DVOL_ONLY."""

    def __init__(self, arm_id: str, *, ridge_alpha: float = 1e-4, forecast_floor: float = DEFAULT_FORECAST_FLOOR):
        if arm_id not in (ARM_N8_B, ARM_N8_C_DVOL, ARM_N8_D_DVOL):
            raise ValueError(f"Unsupported N8 augmented arm: {arm_id}")
        self.arm_id = arm_id
        self.feature_names = N8_ARM_FEATURES[arm_id]
        self.ridge_alpha = float(ridge_alpha)
        self.forecast_floor = float(forecast_floor)
        self.feature_means: dict[str, float] = {}
        self.feature_stds: dict[str, float] = {}
        self.coefficients: dict[str, float] = {}
        self.n_train_rows: int = 0

    def fit(self, train_rows: Sequence[N8DvolDevRow]) -> "_N8StandardizedArmModel":
        valid = [
            r for r in train_rows
            if r.target_value is not None and math.isfinite(r.target_value) and r.target_value > 0.0
            and r.target_observed_at is not None
            and r.arm_readiness.get(self.arm_id) == FEATURE_READY
            and all(r.features.get(k) is not None and math.isfinite(float(r.features[k])) for k in self.feature_names)
        ]
        if len(valid) < 2:
            raise ValueError(f"{self.arm_id} requires >= 2 valid mature training rows, got {len(valid)}")
        n = len(valid)
        means: dict[str, float] = {}
        stds: dict[str, float] = {}
        for k in self.feature_names:
            col = [float(r.features[k]) for r in valid]
            mu = sum(col) / float(n)
            sd = math.sqrt(sum((v - mu) ** 2 for v in col) / float(n))
            means[k] = mu
            stds[k] = sd if sd > 1e-15 else 1.0
        x_std = [[(float(r.features[k]) - means[k]) / stds[k] for k in self.feature_names] for r in valid]
        y_vals = [float(r.target_value) for r in valid]
        alpha = max(self.ridge_alpha, DEFAULT_RIDGE_EPS) if n <= len(self.feature_names) else self.ridge_alpha
        beta = _fit_ols_deterministic(x_std, y_vals, ridge_alpha=alpha)

        self.feature_means = means
        self.feature_stds = stds
        self.coefficients = {"intercept": float(beta[0])}
        for name, val in zip(self.feature_names, beta[1:]):
            self.coefficients[name] = float(val)
        ys = sorted(y_vals)
        self.forecast_floor = max(DEFAULT_FORECAST_FLOOR, _quantile_sorted(ys, 0.01))
        self.n_train_rows = n
        return self

    def predict(self, rows: Sequence[N8DvolDevRow]) -> list[ForecastPrediction]:
        out: list[ForecastPrediction] = []
        for r in rows:
            st = r.arm_readiness.get(self.arm_id, FEATURE_NOT_READY_INSUFFICIENT_HISTORY)
            if st != FEATURE_READY or any(r.features.get(k) is None for k in self.feature_names):
                out.append(ForecastPrediction(self.arm_id, r.decision_at, r.horizon_days, r.stream_id, None, None, st))
                continue
            raw = self.coefficients["intercept"] + sum(
                self.coefficients[k] * ((float(r.features[k]) - self.feature_means[k]) / self.feature_stds[k])
                for k in self.feature_names
            )
            pred = max(raw, self.forecast_floor)
            out.append(
                ForecastPrediction(
                    self.arm_id, r.decision_at, r.horizon_days, r.stream_id,
                    raw, pred, FEATURE_READY, clamped=(pred != raw),
                )
            )
        return out

    def fingerprint(self) -> str:
        payload = {
            "arm_id": self.arm_id,
            "feature_names": list(self.feature_names),
            "ridge_alpha": self.ridge_alpha,
            "forecast_floor": self.forecast_floor,
            "n_train_rows": self.n_train_rows,
            "feature_means": self.feature_means,
            "feature_stds": self.feature_stds,
            "coefficients": self.coefficients,
        }
        return hashlib.sha256(canonical(payload)).hexdigest()


def _paired_contrast_stats(
    rows: Sequence[N8DvolDevRow],
    base_preds: Sequence[ForecastPrediction],
    aug_preds: Sequence[ForecastPrediction],
    *,
    contrast_id: str,
    base_floor: float,
    aug_floor: float,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    assert len(rows) == len(base_preds) == len(aug_preds)
    price_rows = [r.n7_row.price_row for r in rows]
    base_ev = evaluate_forecasts(price_rows, base_preds, forecast_floor=base_floor)
    aug_ev = evaluate_forecasts(price_rows, aug_preds, forecast_floor=aug_floor)
    if base_ev.valid_target_count != len(rows) or aug_ev.valid_target_count != len(rows):
        raise AssertionError(
            f"Paired sample parity violated in {contrast_id}: "
            f"base={base_ev.valid_target_count}, aug={aug_ev.valid_target_count}, expected={len(rows)}"
        )

    recs: list[dict[str, Any]] = []
    for r, bp, ap in zip(rows, base_preds, aug_preds):
        y = float(r.target_value)
        yb = float(bp.prediction)
        ya = float(ap.prediction)
        ql_b = qlike_loss(y, yb, forecast_floor=base_floor)
        ql_a = qlike_loss(y, ya, forecast_floor=aug_floor)
        recs.append({
            "contrast_id": contrast_id,
            "lag_scenario_id": r.lag_scenario_id,
            "horizon_days": r.horizon_days,
            "decision_at": r.decision_at,
            "decision_at_utc": stamp(r.decision_at),
            "dvol_candle_end_utc": stamp(r.dvol_candle_end_ms) if r.dvol_candle_end_ms else None,
            "dvol_age_seconds": r.dvol_age_seconds,
            "target_value": y,
            "base_prediction": yb,
            "aug_prediction": ya,
            "base_qlike": ql_b,
            "aug_qlike": ql_a,
            "qlike_diff_aug_minus_base": ql_a - ql_b,
            "mse_diff_aug_minus_base": (ya - y) ** 2 - (yb - y) ** 2,
            "mae_diff_aug_minus_base": abs(ya - y) - abs(yb - y),
        })

    n = len(recs)
    summary = {
        "contrast_id": contrast_id,
        "matched_count": n,
        "base_qlike": base_ev.qlike,
        "aug_qlike": aug_ev.qlike,
        "qlike_diff_aug_minus_base": (aug_ev.qlike - base_ev.qlike) if n else None,
        "qlike_improvement_base_minus_aug": (base_ev.qlike - aug_ev.qlike) if n else None,
        "base_mse": base_ev.mse,
        "aug_mse": aug_ev.mse,
        "mse_diff_aug_minus_base": (aug_ev.mse - base_ev.mse) if n else None,
        "base_mae": base_ev.mae,
        "aug_mae": aug_ev.mae,
        "mae_diff_aug_minus_base": (aug_ev.mae - base_ev.mae) if n else None,
        "base_clamped_count": sum(1 for p in base_preds if p.clamped),
        "aug_clamped_count": sum(1 for p in aug_preds if p.clamped),
        "base_non_positive_raw_count": sum(1 for p in base_preds if p.raw_prediction is not None and p.raw_prediction <= 0.0),
        "aug_non_positive_raw_count": sum(1 for p in aug_preds if p.raw_prediction is not None and p.raw_prediction <= 0.0),
        "confirmatory_test_executed": False,
        "auto_promoted": False,
    }
    return summary, recs


def evaluate_n8_four_arm_dev(
    n8_rows: Sequence[N8DvolDevRow],
    *,
    fold_specs: Sequence[dict[str, Any]],
    embargo_days: int | None = None,
    ridge_alpha: float = 1e-4,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Fit and evaluate A, B, C_DVOL_ONLY, D_DVOL_ONLY on identical eligible train & eval populations."""
    if not n8_rows:
        raise ValueError("Cannot evaluate N8 on empty panel")
    ordered = sorted(n8_rows, key=lambda r: r.decision_at)
    horizon = ordered[0].horizon_days
    emb = horizon if embargo_days is None else embargo_days
    lag_id = ordered[0].lag_scenario_id

    price_rows_all = [r.n7_row.price_row for r in ordered]
    by_dec = {r.decision_at: r for r in ordered}

    fold_reports: list[dict[str, Any]] = []
    pooled_eval_common: list[N8DvolDevRow] = []
    pooled_preds: dict[str, list[ForecastPrediction]] = {arm: [] for arm in N8_ARMS}
    pooled_floors: dict[str, list[float]] = {arm: [] for arm in N8_ARMS}

    # Explicit attrition-check diagnostic: C_DVOL_ONLY vs A without B's missing-day attrition
    pooled_ac_eval: list[N8DvolDevRow] = []
    pooled_ac_preds: dict[str, list[ForecastPrediction]] = {ARM_N8_A: [], ARM_N8_C_DVOL: []}
    pooled_ac_floors: dict[str, list[float]] = {ARM_N8_A: [], ARM_N8_C_DVOL: []}

    for spec in fold_specs:
        cutoff = int(spec["train_cutoff_ms"])
        ev_end = int(spec["eval_end_ms"]) if spec.get("eval_end_ms") is not None else None
        tr_p, purged_p, ev_p_all = purged_chronological_split(price_rows_all, train_cutoff_ms=cutoff, embargo_days=emb)
        ev_p = [r for r in ev_p_all if (ev_end is None or r.decision_at <= ev_end)]
        tr_all = [by_dec[r.decision_at] for r in tr_p]
        ev_all = [by_dec[r.decision_at] for r in ev_p]

        # Strict maturity invariant check
        for tr in tr_all:
            if tr.target_end > cutoff or tr.target_observed_at is None or tr.target_observed_at > cutoff:
                raise AssertionError("Training label maturity violated in N8 fold")

        # EXACT identical 4-arm common eligible training and evaluation populations!
        train_common = [
            r for r in tr_all
            if r.target_value is not None and math.isfinite(r.target_value) and r.target_value > 0.0
            and all(r.arm_readiness.get(arm) == FEATURE_READY for arm in N8_ARMS)
        ]
        eval_common = [
            r for r in ev_all
            if r.target_value is not None and math.isfinite(r.target_value) and r.target_value > 0.0
            and all(r.arm_readiness.get(arm) == FEATURE_READY for arm in N8_ARMS)
        ]

        # Fit ALL 4 arms on identical `train_common`
        mdl_a = PureHARRVModel().fit([r.n7_row.price_row for r in train_common])
        mdl_b = _N8StandardizedArmModel(ARM_N8_B, ridge_alpha=ridge_alpha).fit(train_common)
        mdl_c = _N8StandardizedArmModel(ARM_N8_C_DVOL, ridge_alpha=ridge_alpha).fit(train_common)
        mdl_d = _N8StandardizedArmModel(ARM_N8_D_DVOL, ridge_alpha=ridge_alpha).fit(train_common)

        preds_map = {
            ARM_N8_A: mdl_a.predict([r.n7_row.price_row for r in eval_common]),
            ARM_N8_B: mdl_b.predict(eval_common),
            ARM_N8_C_DVOL: mdl_c.predict(eval_common),
            ARM_N8_D_DVOL: mdl_d.predict(eval_common),
        }
        floor_map = {
            ARM_N8_A: mdl_a.forecast_floor,
            ARM_N8_B: mdl_b.forecast_floor,
            ARM_N8_C_DVOL: mdl_c.forecast_floor,
            ARM_N8_D_DVOL: mdl_d.forecast_floor,
        }

        fold_contrasts = {}
        for cid, b_arm, a_arm, _ in N8_CONTRASTS:
            csum, _ = _paired_contrast_stats(
                eval_common, preds_map[b_arm], preds_map[a_arm],
                contrast_id=cid, base_floor=floor_map[b_arm], aug_floor=floor_map[a_arm],
            )
            fold_contrasts[cid] = csum

        # Per-arm fold diagnostics (QLIKE/MSE/MAE/clamps/nonpos/fingerprint/coefficients)
        arm_diag = {}
        for arm_id, mdl in ((ARM_N8_A, mdl_a), (ARM_N8_B, mdl_b), (ARM_N8_C_DVOL, mdl_c), (ARM_N8_D_DVOL, mdl_d)):
            ev_s = evaluate_forecasts([r.n7_row.price_row for r in eval_common], preds_map[arm_id], forecast_floor=floor_map[arm_id])
            arm_diag[arm_id] = {
                "n_train_rows": mdl.n_train_rows,
                "forecast_floor": floor_map[arm_id],
                "model_fingerprint": mdl.model_fingerprint() if arm_id == ARM_N8_A else mdl.fingerprint(),
                "coefficients": dict(mdl.coefficients),
                "qlike": ev_s.qlike,
                "mse": ev_s.mse,
                "mae": ev_s.mae,
                "clamped_count": sum(1 for p in preds_map[arm_id] if p.clamped),
                "non_positive_raw_count": sum(1 for p in preds_map[arm_id] if p.raw_prediction is not None and p.raw_prediction <= 0.0),
            }

        pooled_eval_common.extend(eval_common)
        for arm_id in N8_ARMS:
            pooled_preds[arm_id].extend(preds_map[arm_id])
            pooled_floors[arm_id].append(floor_map[arm_id])

        # Attrition check: A + C_DVOL_ONLY on full price+DVOL eligible population (no B attrition)
        tr_ac = [
            r for r in tr_all
            if r.target_value is not None and math.isfinite(r.target_value) and r.target_value > 0.0
            and r.arm_readiness.get(ARM_N8_A) == FEATURE_READY
            and r.arm_readiness.get(ARM_N8_C_DVOL) == FEATURE_READY
        ]
        ev_ac = [
            r for r in ev_all
            if r.target_value is not None and math.isfinite(r.target_value) and r.target_value > 0.0
            and r.arm_readiness.get(ARM_N8_A) == FEATURE_READY
            and r.arm_readiness.get(ARM_N8_C_DVOL) == FEATURE_READY
        ]
        mdl_a_ac = PureHARRVModel().fit([r.n7_row.price_row for r in tr_ac])
        mdl_c_ac = _N8StandardizedArmModel(ARM_N8_C_DVOL, ridge_alpha=ridge_alpha).fit(tr_ac)
        pooled_ac_eval.extend(ev_ac)
        pooled_ac_preds[ARM_N8_A].extend(mdl_a_ac.predict([r.n7_row.price_row for r in ev_ac]))
        pooled_ac_preds[ARM_N8_C_DVOL].extend(mdl_c_ac.predict(ev_ac))
        pooled_ac_floors[ARM_N8_A].append(mdl_a_ac.forecast_floor)
        pooled_ac_floors[ARM_N8_C_DVOL].append(mdl_c_ac.forecast_floor)

        ages = [r.dvol_age_seconds for r in eval_common if r.dvol_age_seconds is not None]
        fold_reports.append({
            "fold_id": spec["fold_id"],
            "train_cutoff_utc": stamp(cutoff),
            "train_start_utc": stamp(train_common[0].decision_at) if train_common else None,
            "train_end_utc": stamp(train_common[-1].decision_at) if train_common else None,
            "eval_start_utc": stamp(eval_common[0].decision_at) if eval_common else None,
            "eval_end_utc": stamp(eval_common[-1].decision_at) if eval_common else None,
            "n_train_mature_before_4arm_match": len(tr_all),
            "n_train_common_4arm": len(train_common),
            "n_train_dvol_eligible": sum(1 for r in tr_all if r.arm_readiness.get(ARM_N8_C_DVOL) == FEATURE_READY),
            "n_purged": len(purged_p),
            "n_eval_requested": len(ev_all),
            "n_eval_common_4arm": len(eval_common),
            "n_eval_dvol_eligible": sum(1 for r in ev_all if r.arm_readiness.get(ARM_N8_C_DVOL) == FEATURE_READY and r.target_value is not None),
            "dvol_age_seconds_min": min(ages) if ages else None,
            "dvol_age_seconds_max": max(ages) if ages else None,
            "arms": arm_diag,
            "contrasts": fold_contrasts,
        })

    pooled_contrasts: dict[str, Any] = {}
    all_paired_records: list[dict[str, Any]] = []
    for cid, b_arm, a_arm, desc in N8_CONTRASTS:
        csum, recs = _paired_contrast_stats(
            pooled_eval_common, pooled_preds[b_arm], pooled_preds[a_arm],
            contrast_id=cid,
            base_floor=min(pooled_floors[b_arm]),
            aug_floor=min(pooled_floors[a_arm]),
        )
        csum["description"] = desc
        pooled_contrasts[cid] = csum
        all_paired_records.extend(recs)

    pooled_arms: dict[str, Any] = {}
    for arm_id in N8_ARMS:
        ev_s = evaluate_forecasts(
            [r.n7_row.price_row for r in pooled_eval_common],
            pooled_preds[arm_id],
            forecast_floor=min(pooled_floors[arm_id]),
        )
        pooled_arms[arm_id] = {
            **ev_s.to_dict(),
            "clamped_count": sum(1 for p in pooled_preds[arm_id] if p.clamped),
            "non_positive_raw_count": sum(1 for p in pooled_preds[arm_id] if p.raw_prediction is not None and p.raw_prediction <= 0.0),
        }

    ac_attrition_summary, _ = _paired_contrast_stats(
        pooled_ac_eval, pooled_ac_preds[ARM_N8_A], pooled_ac_preds[ARM_N8_C_DVOL],
        contrast_id="C_DVOL_ONLY_vs_A_NO_B_ATTRITION",
        base_floor=min(pooled_ac_floors[ARM_N8_A]),
        aug_floor=min(pooled_ac_floors[ARM_N8_C_DVOL]),
    )

    all_ages = [r.dvol_age_seconds for r in pooled_eval_common if r.dvol_age_seconds is not None]
    report = {
        "evaluation_class": "HISTORICAL_DEV_EXPLORATORY_ONLY",
        "source_provenance": PROVENANCE_HISTORICAL_DEV,
        "availability_class": AVAILABILITY_CLASS_ASSUMED_LAG,
        "historical_native_pit": False,
        "full_options_historical_dev": False,
        "lag_scenario_id": lag_id,
        "assumed_lag_ms": ordered[0].assumed_lag_ms,
        "horizon_days": horizon,
        "embargo_days": emb,
        "ridge_alpha": ridge_alpha,
        "confirmatory_tests_executed": False,
        "independent_oos": False,
        "auto_promoted_model": None,
        "paired_sample_parity": True,
        "arm_features": {k: list(v) for k, v in N8_ARM_FEATURES.items()},
        "fold_count": len(fold_reports),
        "pooled_eval_common_4arm_count": len(pooled_eval_common),
        "pooled_dvol_age_seconds_min": min(all_ages) if all_ages else None,
        "pooled_dvol_age_seconds_max": max(all_ages) if all_ages else None,
        "pooled_arms": pooled_arms,
        "pooled_contrasts": pooled_contrasts,
        "attrition_check_C_DVOL_vs_A_without_B_gaps": ac_attrition_summary,
        "folds": fold_reports,
    }
    return report, all_paired_records
