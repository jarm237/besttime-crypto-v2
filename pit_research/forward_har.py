"""PIT-Safe Daily Pure HAR-RV Forward Forecast Engine & Append-Only Ledger.

Read-only BTCUSDT realized-variance forward forecasting pipeline using frozen
N3-N6 `B2_Pure_HAR_RV` (1d and 3d) models, historical 45-60d warmup, strict
pre-target `00:05:00Z` commit enforcement, and an independent append-only
SQLite WAL ledger outside all Native-PIT collector evidence roots.

Hard scientific & PIT invariants:
- Frozen models fitted ONCE on 2020-2023 historical DEV (`um_kline_5m`); never
  automatically refitted and never fitted on 2024-2026 outcome data.
- Reuses exact `pit_research.targets.compute_daily_realized_metrics` (288
  contiguous 5m returns + boundary anchor close = 289 bars/day) and
  `pit_research.baselines.PureHARRVModel` / `qlike_loss`.
- Exclusive kline upper bound `< 00:00:00Z` verified post-retrieval on every bar.
- Strict deadline: forecasts MUST be durably committed before `target_start`
  (`00:05:00.000Z`); late jobs fail closed with `MISSED` (never retroactive).
- Incomplete 1/7/30d windows fail closed with `SKIPPED_DATA_QUALITY` (zero fill).
- Append-only SQLite triggers forbid UPDATE/DELETE on `forecast_ledger` and
  `forecast_outcomes`.
- Public read-only GET only (`https://fapi.binance.com/fapi/v1/klines`); zero
  credentials, zero private endpoints, zero trading.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import time
from typing import Any, Callable, Sequence
from uuid import uuid4

import httpx

from pit_collector.config import canonical, parse_stamp, stamp, utc_ms
from .baselines import PureHARRVModel, model_from_dict, qlike_loss
from .dataset import FIVE_MIN_MS, ObservationRecord
from .features import FEATURE_READY
from .historical import (
    _guard_outside_evidence_roots,
    build_daily_decision_grid,
    download_monthly_archives,
    iter_year_months,
    load_historical_5m_dataset,
)
from .targets import (
    BARS_PER_DAY,
    DAY_MS,
    HAR_LOOKBACK_DAYS,
    PROVENANCE_HISTORICAL_DEV,
    STATUS_TARGET_COVERAGE_GAP,
    build_forecast_panel,
    compute_daily_realized_metrics,
)

BINANCE_FAPI_KLINES_URL = "https://fapi.binance.com/fapi/v1/klines"
ARTIFACT_SCHEMA_VERSION = "har-rv-frozen-v1"
MODEL_VERSION_TAG = "B2_Pure_HAR_RV_v1.0"
HISTORICAL_WARMUP_PROVENANCE = "HISTORICAL_BACKFILL_WARMUP_PUBLIC_REST_NOT_NATIVE_PIT"
OUTCOME_PROVENANCE = "BINANCE_PUBLIC_REST_KLINES_MATURED_REALIZED_RV"

DECISION_PREP_OFFSET_MS = 2 * 60_000   # 00:02:00.000Z
TARGET_START_OFFSET_MS = 5 * 60_000    # 00:05:00.000Z (hard commit deadline)
DEFAULT_WARMUP_DAYS = 50               # 45-60 day historical warmup window
OUTCOME_MATURATION_BUFFER_MS = 60_000  # Wait >=60s after target_end before evaluating
SCHEDULE_META_FILENAME = "schedule_meta.json"

FORBIDDEN_COLLECTOR_ROOTS = (
    Path(r"D:\pit_forward_evidence"),
    Path(r"D:\pit_forward_runtime"),
    Path(r"E:\pit_forward_backup"),
)

LEDGER_DDL = """
CREATE TABLE IF NOT EXISTS forecast_ledger (
    forecast_id            TEXT PRIMARY KEY,
    scheduled_decision_utc TEXT NOT NULL UNIQUE,
    actual_emitted_at_utc  TEXT NOT NULL,
    input_data_cutoff_utc  TEXT NOT NULL,
    target_start_utc       TEXT NOT NULL,
    target_end_1d_utc      TEXT NOT NULL,
    target_end_3d_utc      TEXT NOT NULL,
    run_status             TEXT NOT NULL CHECK (run_status IN ('EMITTED', 'MISSED', 'SKIPPED_DATA_QUALITY')),
    model_sha_1d           TEXT NOT NULL,
    model_sha_3d           TEXT NOT NULL,
    input_data_sha         TEXT,
    input_provenance       TEXT NOT NULL,
    rv_hat_1d              REAL,
    rv_hat_3d              REAL,
    detail_json            TEXT NOT NULL,
    CHECK (
        (run_status = 'EMITTED' AND rv_hat_1d IS NOT NULL AND rv_hat_1d > 0.0
         AND rv_hat_3d IS NOT NULL AND rv_hat_3d > 0.0
         AND input_data_sha IS NOT NULL AND actual_emitted_at_utc < target_start_utc)
        OR
        (run_status IN ('MISSED', 'SKIPPED_DATA_QUALITY') AND rv_hat_1d IS NULL AND rv_hat_3d IS NULL)
    )
);

CREATE TABLE IF NOT EXISTS forecast_outcomes (
    forecast_id            TEXT NOT NULL REFERENCES forecast_ledger(forecast_id),
    horizon                TEXT NOT NULL CHECK (horizon IN ('1d', '3d')),
    outcome_observed_at    TEXT NOT NULL,
    realized_rv            REAL,
    outcome_data_sha       TEXT NOT NULL,
    coverage_status        TEXT NOT NULL,
    qlike                  REAL,
    mse_contribution       REAL,
    mae_contribution       REAL,
    PRIMARY KEY (forecast_id, horizon),
    CHECK (
        (coverage_status = 'READY' AND realized_rv IS NOT NULL AND realized_rv > 0.0
         AND qlike IS NOT NULL AND mse_contribution IS NOT NULL AND mae_contribution IS NOT NULL)
        OR
        (coverage_status <> 'READY' AND realized_rv IS NULL AND qlike IS NULL
         AND mse_contribution IS NULL AND mae_contribution IS NULL)
    )
);

CREATE TRIGGER IF NOT EXISTS forecast_ledger_no_update BEFORE UPDATE ON forecast_ledger
BEGIN SELECT RAISE(ABORT, 'append-only forecast_ledger: updates forbidden'); END;

CREATE TRIGGER IF NOT EXISTS forecast_ledger_no_delete BEFORE DELETE ON forecast_ledger
BEGIN SELECT RAISE(ABORT, 'append-only forecast_ledger: deletes forbidden'); END;

CREATE TRIGGER IF NOT EXISTS forecast_outcomes_no_update BEFORE UPDATE ON forecast_outcomes
BEGIN SELECT RAISE(ABORT, 'append-only forecast_outcomes: updates forbidden'); END;

CREATE TRIGGER IF NOT EXISTS forecast_outcomes_no_delete BEFORE DELETE ON forecast_outcomes
BEGIN SELECT RAISE(ABORT, 'append-only forecast_outcomes: deletes forbidden'); END;
"""


@contextmanager
def exclusive_forecast_lock(root: Path):
    """Nonblocking advisory lock preventing overlapping daily forecast executions."""
    root.mkdir(parents=True, exist_ok=True)
    fd = os.open(root / "forecast.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError("Forward forecast job already active (forecast.lock)") from exc
        else:
            import fcntl
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError("Forward forecast job already active (forecast.lock)") from exc
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        os.close(fd)


# ---------------------------------------------------------------------------
# Phase 1: Frozen Pure HAR-RV Artifact Creation & Integrity Loading
# ---------------------------------------------------------------------------

def build_frozen_har_rv_artifact(
    model: PureHARRVModel,
    *,
    train_start_utc: str,
    train_end_utc: str,
    source_manifest_sha256: str,
    source_dataset_id: str,
) -> dict[str, Any]:
    """Serialize a fitted PureHARRVModel into an immutable, SHA-256-verified artifact dict."""
    if not model.fitted or model.horizon_days not in (1, 3):
        raise ValueError("Model must be a fitted 1d or 3d PureHARRVModel")
    h = int(model.horizon_days)
    target_def = (
        "Next 24h rolling realized variance over 288 contiguous 5m returns "
        "[decision_day 00:05:00.000Z .. +24h - 1ms] (anchor close at 00:00..00:05 bar)"
        if h == 1
        else "Mean daily realized variance over next 72h (3 consecutive 288-return days, 864 returns) "
        "[decision_day 00:05:00.000Z .. +72h - 1ms], scaled to daily_mean_rv"
    )
    ser = model.to_dict()
    payload = {
        "artifact_schema_version": ARTIFACT_SCHEMA_VERSION,
        "model_id": model.model_id,
        "model_name": model.model_name,
        "model_version": MODEL_VERSION_TAG,
        "horizon_days": h,
        "stream_id": model.stream_id,
        "asset": "BTCUSDT",
        "frozen_training_start_utc": train_start_utc,
        "frozen_training_end_utc": train_end_utc,
        "n_train_rows": model.n_train_rows,
        "required_features": list(model.required_features),
        "lookback_calendar_days": list(HAR_LOOKBACK_DAYS),
        "coefficients": dict(model.coefficients),
        "rv_formula": "sum_{i=1..288} (ln(close_i / close_{i-1}))^2",
        "rv_unit": "daily_squared_log_return_variance",
        "target_definition": target_def,
        "target_scale": "daily_mean_rv",
        "decision_schedule_utc": "00:05:00.000Z",
        "input_data_cutoff_utc_rule": "00:00:00.000Z (exclusive upper bound on 5m bar open/close)",
        "forecast_floor": model.forecast_floor,
        "forecast_floor_policy": "max(1e-12, train_target_p01)",
        "numeric_normalization_policy": "NONE_RAW_DAILY_RV_LEVELS_OLS",
        "automatic_refit_enabled": False,
        "source_dataset_id": source_dataset_id,
        "source_provenance": PROVENANCE_HISTORICAL_DEV,
        "source_manifest_sha256": source_manifest_sha256,
        "model_fingerprint": ser["model_fingerprint"],
        "serialized_model": ser,
    }
    payload["artifact_sha256"] = hashlib.sha256(canonical(payload)).hexdigest()
    return payload


def freeze_har_rv_artifacts_from_dev(
    dev_archive_dir: Path | str,
    dev_manifest_path: Path | str,
    output_dir: Path | str,
    *,
    forbidden_roots: Sequence[Path | str] = FORBIDDEN_COLLECTOR_ROOTS,
) -> dict[str, dict[str, Any]]:
    """Fit B2_Pure_HAR_RV ONCE on verified 2020-2023 historical DEV (1d & 3d) and write frozen JSONs."""
    out = Path(output_dir).resolve()
    _guard_outside_evidence_roots(out, forbidden_roots)
    out.mkdir(parents=True, exist_ok=True)

    manifest_sha = hashlib.sha256(Path(dev_manifest_path).read_bytes()).hexdigest()
    um_arcs = download_monthly_archives(
        "um_kline_5m",
        iter_year_months((2020, 1), (2023, 12)),
        Path(dev_archive_dir),
    )
    if not all(a.reused_cached_verified for a in um_arcs):
        raise RuntimeError("Expected all 48 verified 2020-2023 DEV um_kline_5m archives to be cached locally")

    ds_id = "binance_vision_dev_2020_2023_um_kline_5m"
    um_ds, _ = load_historical_5m_dataset(um_arcs, dataset_name=ds_id, stream_id="um_kline_5m")
    decisions = build_daily_decision_grid("2020-01-01", "2023-12-31")

    frozen_out: dict[str, dict[str, Any]] = {}
    for h in (1, 3):
        panel = build_forecast_panel(
            um_ds,
            stream_id="um_kline_5m",
            decision_times_ms=decisions,
            horizon_days=h,
            source_dataset_id=ds_id,
            source_provenance=PROVENANCE_HISTORICAL_DEV,
            native_only=False,
            enforce_causal_target_start=True,
        )
        mature_ready = [
            r for r in panel
            if r.coverage_status == FEATURE_READY and r.target_value is not None and r.target_observed_at is not None
        ]
        model = PureHARRVModel().fit(mature_ready)
        artifact = build_frozen_har_rv_artifact(
            model,
            train_start_utc=stamp(mature_ready[0].decision_at),
            train_end_utc=stamp(mature_ready[-1].decision_at),
            source_manifest_sha256=manifest_sha,
            source_dataset_id=ds_id,
        )
        fname = f"har_rv_{h}d_frozen_v1.json"
        dest = out / fname
        dest.write_text(json.dumps(artifact, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        frozen_out[f"{h}d"] = {
            "path": str(dest),
            "artifact_sha256": artifact["artifact_sha256"],
            "model_fingerprint": artifact["model_fingerprint"],
            "n_train_rows": artifact["n_train_rows"],
            "train_start_utc": artifact["frozen_training_start_utc"],
            "train_end_utc": artifact["frozen_training_end_utc"],
            "forecast_floor": artifact["forecast_floor"],
            "coefficients": artifact["coefficients"],
        }
    return frozen_out


class FrozenLinearRVArtifactModel:
    """Read-only linear realized-variance model loaded from a SHA-256-verified Phase F/C4 artifact."""

    def __init__(
        self,
        *,
        model_id: str,
        model_name: str,
        horizon_days: int,
        required_features: Sequence[str],
        coefficients: dict[str, float],
        forecast_floor: float,
    ):
        self.model_id = model_id
        self.model_name = model_name
        self.horizon_days = int(horizon_days)
        self.required_features = tuple(required_features)
        self.coefficients = {k: float(v) for k, v in coefficients.items()}
        self.forecast_floor = float(forecast_floor)
        self.fitted = True

    def model_fingerprint(self) -> str:
        return hashlib.sha256(
            canonical({
                "model_id": self.model_id,
                "model_name": self.model_name,
                "horizon_days": self.horizon_days,
                "required_features": list(self.required_features),
                "coefficients": self.coefficients,
                "forecast_floor": self.forecast_floor,
            })
        ).hexdigest()


def load_frozen_har_rv_artifact(path: Path | str) -> tuple[PureHARRVModel | FrozenLinearRVArtifactModel, dict[str, Any]]:
    """Load and cryptographically verify a frozen HAR-RV JSON artifact (`har-rv-frozen-v1` or `phase-f-candidate-v1`)."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    supplied_sha = raw.get("artifact_sha256")
    payload = dict(raw)
    payload.pop("artifact_sha256", None)
    actual_sha = hashlib.sha256(canonical(payload)).hexdigest()
    if supplied_sha != actual_sha:
        raise ValueError(f"Frozen HAR-RV artifact SHA-256 mismatch for {path}: expected {supplied_sha}, got {actual_sha}")

    schema_ver = raw.get("artifact_schema_version")
    if schema_ver == "phase-f-candidate-v1":
        fnames = tuple(raw["feature_names"])
        if fnames != ("rv_1d", "rv_7d", "rv_30d"):
            raise ValueError(f"Unsupported Phase F shadow feature schema {fnames} in {path}")
        model = FrozenLinearRVArtifactModel(
            model_id=str(raw["candidate_id"]),
            model_name=str(raw["model_family"]),
            horizon_days=int(raw["horizon_days"]),
            required_features=fnames,
            coefficients=dict(raw["coefficients"]),
            forecast_floor=float(raw["forecast_floor"]),
        )
        meta = dict(raw)
        meta.setdefault("model_version", f"{raw['candidate_id']}_{raw['model_family']}")
        meta.setdefault("model_fingerprint", model.model_fingerprint())
        meta.setdefault("source_provenance", PROVENANCE_HISTORICAL_DEV)
        meta.setdefault("automatic_refit_enabled", False)
        return model, meta

    model = model_from_dict(raw["serialized_model"])
    if not isinstance(model, PureHARRVModel):
        raise ValueError(f"Expected PureHARRVModel in {path}, got {type(model).__name__}")
    if model.model_fingerprint() != raw["model_fingerprint"]:
        raise ValueError(f"Model fingerprint mismatch in {path}")
    return model, raw


# ---------------------------------------------------------------------------
# Phase 2: Public REST 5m Kline Fetcher, Post-Retrieval Validator & Warmup Cache
# ---------------------------------------------------------------------------

def validate_and_index_5m_klines(
    raw_klines: Sequence[Sequence[Any]],
    *,
    start_ms: int,
    upper_bound_excl_ms: int,
    now_ms: int,
    observed_at_ms: int,
) -> tuple[dict[int, ObservationRecord], dict[str, Any]]:
    """Strictly validate every returned 5m candle AFTER retrieval (never trust API filter alone)."""
    by_open: dict[int, ObservationRecord] = {}
    rejected_future_or_open = 0
    rejected_out_of_range = 0
    rejected_misaligned = 0
    rejected_bad_close_time = 0
    rejected_invalid_price = 0
    duplicate_exact = 0

    for idx, row in enumerate(raw_klines):
        if not isinstance(row, (list, tuple)) or len(row) < 7:
            rejected_invalid_price += 1
            continue
        try:
            open_ms = int(row[0])
            close_ms = int(row[6])
            o_px = float(row[1])
            h_px = float(row[2])
            l_px = float(row[3])
            c_px = float(row[4])
        except (TypeError, ValueError):
            rejected_invalid_price += 1
            continue

        # Hard exclusive upper bound + incomplete candle exclusion!
        if open_ms >= upper_bound_excl_ms or close_ms >= upper_bound_excl_ms or close_ms >= now_ms:
            rejected_future_or_open += 1
            continue
        if open_ms < start_ms:
            rejected_out_of_range += 1
            continue
        if open_ms % FIVE_MIN_MS != 0:
            rejected_misaligned += 1
            continue
        if close_ms != open_ms + FIVE_MIN_MS - 1:
            rejected_bad_close_time += 1
            continue
        if not (
            math.isfinite(o_px) and math.isfinite(h_px) and math.isfinite(l_px) and math.isfinite(c_px)
            and o_px > 0.0 and h_px > 0.0 and l_px > 0.0 and c_px > 0.0
        ):
            rejected_invalid_price += 1
            continue

        if open_ms in by_open:
            if float(by_open[open_ms].values["close"]) == c_px:
                duplicate_exact += 1
                continue
            raise ValueError(f"Conflicting duplicate 5m kline close at {stamp(open_ms)}")

        by_open[open_ms] = ObservationRecord(
            source="binance_um",
            stream_id="um_kline_5m",
            instrument="BTCUSDT",
            observation_key=f"um_kline_5m:BTCUSDT:{open_ms}",
            exchange_event_time=close_ms,
            observed_at=observed_at_ms,
            capture_id=f"rest-um5m-{open_ms}",
            raw_payload_sha256=None,
            scheduled_slot_ms=open_ms + FIVE_MIN_MS,
            capture_status="SUCCESS",
            capture_origin="BACKFILLED",
            first_seen_at=observed_at_ms,
            revision_number=0,
            schema_fingerprint=None,
            data_quality_flags=("BACKFILLED_NOT_NATIVE_PIT",),
            semantic_payload_sha256=None,
            values={"open_time_ms": open_ms, "close_time_ms": close_ms, "close": c_px},
        )

    expected_count = max(0, (upper_bound_excl_ms - start_ms) // FIVE_MIN_MS)
    missing_opens = [t for t in range(start_ms, upper_bound_excl_ms, FIVE_MIN_MS) if t not in by_open]

    canon_payload = [
        [t, by_open[t].values["close_time_ms"], f"{float(by_open[t].values['close']):.10f}"]
        for t in sorted(by_open.keys())
    ]
    dataset_sha = hashlib.sha256(canonical(canon_payload)).hexdigest()

    qa = {
        "expected_bar_count": expected_count,
        "valid_bar_count": len(by_open),
        "missing_bar_count": len(missing_opens),
        "missing_sample_utc": [stamp(t) for t in missing_opens[:10]],
        "rejected_future_or_open_count": rejected_future_or_open,
        "rejected_out_of_range_count": rejected_out_of_range,
        "rejected_misaligned_count": rejected_misaligned,
        "rejected_bad_close_time_count": rejected_bad_close_time,
        "rejected_invalid_price_count": rejected_invalid_price,
        "duplicate_exact_count": duplicate_exact,
        "dataset_sha256": dataset_sha,
    }
    return by_open, qa


def fetch_binance_um_5m_klines_range(
    *,
    start_ms: int,
    upper_bound_excl_ms: int,
    symbol: str = "BTCUSDT",
    timeout_s: float = 12.0,
    client: httpx.Client | None = None,
) -> list[list[Any]]:
    """Paginated read-only public GET fetch of BTCUSDT UM 5m klines strictly `< upper_bound_excl_ms`."""
    if start_ms >= upper_bound_excl_ms:
        raise ValueError("start_ms must be < upper_bound_excl_ms")
    own = client is None
    http = client if client is not None else httpx.Client(timeout=timeout_s)
    rows: list[list[Any]] = []
    cur = start_ms
    end_incl = upper_bound_excl_ms - 1
    try:
        while cur <= end_incl:
            resp = http.get(
                BINANCE_FAPI_KLINES_URL,
                params={
                    "symbol": symbol,
                    "interval": "5m",
                    "startTime": cur,
                    "endTime": end_incl,
                    "limit": 1500,
                },
            )
            resp.raise_for_status()
            batch = resp.json()
            if not isinstance(batch, list):
                raise ValueError("Unexpected non-list klines response from Binance")
            if not batch:
                break
            rows.extend(batch)
            last_open = int(batch[-1][0])
            if last_open < cur:
                break
            cur = last_open + FIVE_MIN_MS
            if len(batch) < 1500:
                break
    finally:
        if own:
            http.close()
    return rows


def _is_complete_clean_day_qa(qa: dict[str, Any]) -> bool:
    """True iff a single UTC day contains exact 288 valid contiguous 5m bars with zero defects."""
    return (
        qa["missing_bar_count"] == 0
        and qa["valid_bar_count"] == BARS_PER_DAY
        and qa["rejected_future_or_open_count"] == 0
        and qa["rejected_out_of_range_count"] == 0
        and qa["rejected_misaligned_count"] == 0
        and qa["rejected_bad_close_time_count"] == 0
        and qa["rejected_invalid_price_count"] == 0
        and qa["duplicate_exact_count"] == 0
    )


def sync_historical_warmup_cache(
    warmup_dir: Path | str,
    *,
    cutoff_utc_midnight_ms: int,
    warmup_days: int = DEFAULT_WARMUP_DAYS,
    now_ms: int | None = None,
    fetcher: Callable[..., list[list[Any]]] = fetch_binance_um_5m_klines_range,
    forbidden_roots: Sequence[Path | str] = FORBIDDEN_COLLECTOR_ROOTS,
) -> tuple[dict[int, ObservationRecord], dict[str, Any]]:
    """Maintain a verified daily-chunked 45-60d BTCUSDT 5m kline warmup cache strictly `< cutoff_utc_midnight_ms`."""
    if warmup_days < 32:
        raise ValueError("warmup_days must be >= 32 to cover 30d HAR + boundary close")
    if cutoff_utc_midnight_ms % DAY_MS != 0:
        raise ValueError("cutoff_utc_midnight_ms must be aligned to UTC midnight")

    now = utc_ms() if now_ms is None else now_ms
    out_dir = Path(warmup_dir).resolve()
    _guard_outside_evidence_roots(out_dir, forbidden_roots)
    days_dir = out_dir / "daily_um_kline_5m"
    days_dir.mkdir(parents=True, exist_ok=True)

    # Fetch/reuse exact UTC calendar days `[cutoff - warmup_days*DAY .. cutoff - DAY]`
    # (includes extra anchor day before 30d window so boundary close at day -31 23:55Z is present)
    raw_all: list[list[Any]] = []
    cached_days = 0
    invalidated_cached_days = 0
    fetched_days = 0
    start_ms = cutoff_utc_midnight_ms - warmup_days * DAY_MS

    for k in range(warmup_days, 0, -1):
        d_start = cutoff_utc_midnight_ms - k * DAY_MS
        d_end_excl = d_start + DAY_MS
        day_label = stamp(d_start)[:10]
        day_file = days_dir / f"BTCUSDT-5m-{day_label}.json"

        loaded_rows: list[list[Any]] | None = None
        if day_file.exists():
            try:
                cached = json.loads(day_file.read_text(encoding="utf-8"))
                supplied = cached.get("payload_sha256")
                rows_c = cached.get("klines", [])
                if (
                    supplied == hashlib.sha256(canonical(rows_c)).hexdigest()
                    and len(rows_c) == BARS_PER_DAY
                ):
                    _, qa_c = validate_and_index_5m_klines(
                        rows_c,
                        start_ms=d_start,
                        upper_bound_excl_ms=d_end_excl,
                        now_ms=now,
                        observed_at_ms=now,
                    )
                    if _is_complete_clean_day_qa(qa_c):
                        loaded_rows = rows_c
                        cached_days += 1
                    else:
                        invalidated_cached_days += 1
                else:
                    invalidated_cached_days += 1
            except Exception:
                loaded_rows = None
                invalidated_cached_days += 1

        if loaded_rows is None:
            loaded_rows = fetcher(start_ms=d_start, upper_bound_excl_ms=d_end_excl)
            # Validate day before caching; only cache complete, clean, finalized days
            _, qa_d = validate_and_index_5m_klines(
                loaded_rows,
                start_ms=d_start,
                upper_bound_excl_ms=d_end_excl,
                now_ms=now,
                observed_at_ms=now,
            )
            fetched_days += 1
            if _is_complete_clean_day_qa(qa_d):
                day_payload = {
                    "source": "binance_um_public_rest_klines",
                    "endpoint": BINANCE_FAPI_KLINES_URL,
                    "symbol": "BTCUSDT",
                    "interval": "5m",
                    "day_utc": day_label,
                    "provenance": HISTORICAL_WARMUP_PROVENANCE,
                    "retrieved_at_utc": stamp(now),
                    "payload_sha256": hashlib.sha256(canonical(loaded_rows)).hexdigest(),
                    "klines": loaded_rows,
                }
                tmp = days_dir / f".{day_file.name}.tmp.{os.getpid()}"
                tmp.write_text(json.dumps(day_payload, separators=(",", ":")) + "\n", encoding="utf-8")
                os.replace(tmp, day_file)

        raw_all.extend(loaded_rows)

    bars, qa = validate_and_index_5m_klines(
        raw_all,
        start_ms=start_ms,
        upper_bound_excl_ms=cutoff_utc_midnight_ms,
        now_ms=now,
        observed_at_ms=now,
    )
    expected_latest_open = cutoff_utc_midnight_ms - FIVE_MIN_MS
    latest_open = max(bars.keys()) if bars else None
    latest_close = int(bars[latest_open].values["close_time_ms"]) if latest_open is not None else None
    is_fresh = (
        expected_latest_open in bars
        and int(bars[expected_latest_open].values["close_time_ms"]) == cutoff_utc_midnight_ms - 1
    )
    meta = {
        "source": "binance_um_public_rest_klines",
        "endpoint": BINANCE_FAPI_KLINES_URL,
        "provenance": HISTORICAL_WARMUP_PROVENANCE,
        "warmup_days": warmup_days,
        "window_start_utc": stamp(start_ms),
        "input_data_cutoff_utc": stamp(cutoff_utc_midnight_ms),
        "expected_latest_bar_open_utc": stamp(expected_latest_open),
        "latest_bar_open_utc": stamp(latest_open) if latest_open is not None else None,
        "latest_bar_close_utc": stamp(latest_close) if latest_close is not None else None,
        "is_fresh_through_cutoff": is_fresh,
        "retrieved_at_utc": stamp(now),
        "cached_complete_days_reused": cached_days,
        "invalidated_cached_days": invalidated_cached_days,
        "fetched_days_this_run": fetched_days,
        **qa,
    }
    (out_dir / "warmup_manifest_latest.json").write_text(
        json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return bars, meta


def compute_har_features_for_cutoff(
    bars_by_open: dict[int, ObservationRecord],
    cutoff_utc_midnight_ms: int,
) -> tuple[dict[str, float] | None, str, dict[str, Any]]:
    """Compute exact N5/N6 1/7/30 calendar-day RV features ending at `cutoff_utc_midnight_ms`.

    Uses `compute_daily_realized_metrics` verbatim; fails closed on ANY missing bar or boundary anchor.
    """
    if not bars_by_open:
        return None, "SKIPPED_DATA_QUALITY", {"reason": "no valid 5m bars available"}
    earliest = min(bars_by_open.keys())
    prev_day_start = cutoff_utc_midnight_ms - DAY_MS
    daily_rvs: list[float] = []
    missing_days: list[dict[str, str]] = []

    for k in range(30):
        d_start = prev_day_start - k * DAY_MS
        m, st, det = compute_daily_realized_metrics(bars_by_open, d_start, earliest_open_ms=earliest)
        if st != FEATURE_READY or m is None:
            missing_days.append({"day_utc": stamp(d_start)[:10], "status": st, "detail": det})
        else:
            daily_rvs.append(m.rv)

    if missing_days or len(daily_rvs) != 30:
        return None, "SKIPPED_DATA_QUALITY", {
            "reason": f"incomplete 30-day HAR window: {len(missing_days)} day(s) failed completeness",
            "missing_days": missing_days[:10],
        }

    feats = {
        "rv_1d": daily_rvs[0],
        "rv_7d": sum(daily_rvs[:7]) / 7.0,
        "rv_30d": sum(daily_rvs[:30]) / 30.0,
    }
    return feats, FEATURE_READY, {
        "window_30d_start_utc": stamp(prev_day_start - 29 * DAY_MS),
        "window_1d_end_utc": stamp(cutoff_utc_midnight_ms - 1),
    }


# ---------------------------------------------------------------------------
# Phase 4: Independent Append-Only SQLite WAL Forecast & Outcome Ledger
# ---------------------------------------------------------------------------

FORECAST_LEDGER_COLS = (
    "forecast_id", "scheduled_decision_utc", "actual_emitted_at_utc",
    "input_data_cutoff_utc", "target_start_utc", "target_end_1d_utc",
    "target_end_3d_utc", "run_status", "model_sha_1d", "model_sha_3d",
    "input_data_sha", "input_provenance", "rv_hat_1d", "rv_hat_3d", "detail_json",
)
FORECAST_OUTCOME_COLS = (
    "forecast_id", "horizon", "outcome_observed_at", "realized_rv",
    "outcome_data_sha", "coverage_status", "qlike", "mse_contribution", "mae_contribution",
)


def load_schedule_meta(root: Path | str) -> dict[str, Any] | None:
    p = Path(root).resolve() / SCHEDULE_META_FILENAME
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


def save_schedule_meta(
    root: Path | str,
    *,
    active_from_date_utc: str,
    now_ms: int | None = None,
    forbidden_roots: Sequence[Path | str] = FORBIDDEN_COLLECTOR_ROOTS,
) -> Path:
    out = Path(root).resolve()
    _guard_outside_evidence_roots(out, forbidden_roots)
    datetime.strptime(active_from_date_utc, "%Y-%m-%d")
    out.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": "har-rv-schedule-meta-v1",
        "active_from_date_utc": active_from_date_utc,
        "decision_prep_utc": "00:02:00Z",
        "target_start_utc": "00:05:00Z",
        "outcome_maturation_utc": "00:15:00Z",
        "updated_at_utc": stamp(utc_ms() if now_ms is None else now_ms),
    }
    dest = out / SCHEDULE_META_FILENAME
    dest.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return dest


class ForwardForecastLedger:
    """Append-only SQLite WAL ledger strictly isolated outside all collector evidence roots."""

    def __init__(self, db_path: Path | str, *, forbidden_roots: Sequence[Path | str] = FORBIDDEN_COLLECTOR_ROOTS):
        self.db_path = Path(db_path).resolve()
        _guard_outside_evidence_roots(self.db_path.parent, forbidden_roots)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.db_path), timeout=30.0, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA synchronous = FULL")
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(LEDGER_DDL)

    @contextmanager
    def _write_tx(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> "ForwardForecastLedger":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def get_slot(self, scheduled_decision_utc: str) -> dict[str, Any] | None:
        row = self.db.execute(
            "SELECT * FROM forecast_ledger WHERE scheduled_decision_utc = ?",
            (scheduled_decision_utc,),
        ).fetchone()
        return dict(row) if row is not None else None

    def insert_forecast(self, record: dict[str, Any]) -> dict[str, Any]:
        placeholders = ",".join("?" for _ in FORECAST_LEDGER_COLS)
        with self._write_tx():
            self.db.execute(
                f"INSERT INTO forecast_ledger ({','.join(FORECAST_LEDGER_COLS)}) VALUES ({placeholders})",
                tuple(record[c] for c in FORECAST_LEDGER_COLS),
            )
        return record

    def insert_forecast_if_absent(self, record: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
        """Atomically insert a forecast/MISSED/SKIPPED row iff scheduled_decision_utc is absent."""
        placeholders = ",".join("?" for _ in FORECAST_LEDGER_COLS)
        with self._write_tx():
            existing = self.db.execute(
                "SELECT * FROM forecast_ledger WHERE scheduled_decision_utc = ?",
                (record["scheduled_decision_utc"],),
            ).fetchone()
            if existing is not None:
                return False, dict(existing)
            self.db.execute(
                f"INSERT INTO forecast_ledger ({','.join(FORECAST_LEDGER_COLS)}) VALUES ({placeholders})",
                tuple(record[c] for c in FORECAST_LEDGER_COLS),
            )
        return True, record

    def commit_forecast_before_deadline(
        self,
        *,
        scheduled_decision_utc: str,
        target_start_ms: int,
        now_fn: Callable[[], int],
        build_emitted_record: Callable[[int], dict[str, Any]],
        build_missed_record: Callable[[int], dict[str, Any]],
    ) -> tuple[str, dict[str, Any]]:
        """Acquire SQLite write lock (`BEGIN IMMEDIATE`), verify `now_fn() < target_start_ms`
        at SQLite transaction commit time immediately before INSERT, and commit atomically.
        """
        placeholders = ",".join("?" for _ in FORECAST_LEDGER_COLS)
        with self._write_tx():
            existing = self.db.execute(
                "SELECT * FROM forecast_ledger WHERE scheduled_decision_utc = ?",
                (scheduled_decision_utc,),
            ).fetchone()
            if existing is not None:
                return "IDEMPOTENT_EXISTING", dict(existing)

            commit_now_ms = now_fn()
            if commit_now_ms < target_start_ms:
                record = build_emitted_record(commit_now_ms)
                action = "EMITTED"
            else:
                record = build_missed_record(commit_now_ms)
                action = "RECORDED_MISSED"

            self.db.execute(
                f"INSERT INTO forecast_ledger ({','.join(FORECAST_LEDGER_COLS)}) VALUES ({placeholders})",
                tuple(record[c] for c in FORECAST_LEDGER_COLS),
            )
            return action, record

    def insert_outcome(self, record: dict[str, Any]) -> dict[str, Any]:
        placeholders = ",".join("?" for _ in FORECAST_OUTCOME_COLS)
        with self._write_tx():
            self.db.execute(
                f"INSERT INTO forecast_outcomes ({','.join(FORECAST_OUTCOME_COLS)}) VALUES ({placeholders})",
                tuple(record[c] for c in FORECAST_OUTCOME_COLS),
            )
        return record

    def insert_outcome_idempotent(self, record: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
        """Atomically append an outcome iff (forecast_id, horizon) does not already exist."""
        placeholders = ",".join("?" for _ in FORECAST_OUTCOME_COLS)
        with self._write_tx():
            existing = self.db.execute(
                "SELECT * FROM forecast_outcomes WHERE forecast_id = ? AND horizon = ?",
                (record["forecast_id"], record["horizon"]),
            ).fetchone()
            if existing is not None:
                return False, dict(existing)
            self.db.execute(
                f"INSERT INTO forecast_outcomes ({','.join(FORECAST_OUTCOME_COLS)}) VALUES ({placeholders})",
                tuple(record[c] for c in FORECAST_OUTCOME_COLS),
            )
        return True, record

    def pending_outcomes(self) -> list[tuple[dict[str, Any], str]]:
        rows = self.db.execute(
            "SELECT * FROM forecast_ledger WHERE run_status = 'EMITTED' ORDER BY scheduled_decision_utc"
        ).fetchall()
        done = {
            (r["forecast_id"], r["horizon"])
            for r in self.db.execute("SELECT forecast_id, horizon FROM forecast_outcomes").fetchall()
        }
        out: list[tuple[dict[str, Any], str]] = []
        for r in rows:
            d = dict(r)
            for h_key in ("1d", "3d"):
                if (d["forecast_id"], h_key) not in done:
                    out.append((d, h_key))
        return out

    def status_report(
        self,
        *,
        artifact_1d: dict[str, Any] | None = None,
        artifact_3d: dict[str, Any] | None = None,
        active_from_date_utc: str | None = None,
        now_ms: int | None = None,
    ) -> dict[str, Any]:
        integ = self.db.execute("PRAGMA integrity_check").fetchone()[0]
        status_rows = self.db.execute(
            "SELECT run_status, COUNT(*) AS cnt FROM forecast_ledger GROUP BY run_status"
        ).fetchall()
        by_status = {r["run_status"]: int(r["cnt"]) for r in status_rows}
        total_runs = sum(by_status.values())
        latest = self.db.execute(
            "SELECT scheduled_decision_utc, actual_emitted_at_utc, run_status, rv_hat_1d, rv_hat_3d "
            "FROM forecast_ledger ORDER BY scheduled_decision_utc DESC LIMIT 1"
        ).fetchone()

        now = utc_ms() if now_ms is None else now_ms
        absent_slots = (
            find_absent_scheduled_slots(self, active_from_date_utc=active_from_date_utc, now_ms=now)
            if active_from_date_utc
            else []
        )
        recorded_missed = by_status.get("MISSED", 0)
        absent_missed = len(absent_slots)

        outcomes_summary: dict[str, Any] = {}
        for h_key in ("1d", "3d"):
            o_rows = self.db.execute(
                "SELECT coverage_status, qlike, mse_contribution, mae_contribution "
                "FROM forecast_outcomes WHERE horizon = ?",
                (h_key,),
            ).fetchall()
            ready = [r for r in o_rows if r["coverage_status"] == FEATURE_READY]
            gaps = [r for r in o_rows if r["coverage_status"] != FEATURE_READY]
            n_ok = len(ready)
            outcomes_summary[h_key] = {
                "mature_valid_count": n_ok,
                "coverage_gap_count": len(gaps),
                "cumulative_qlike": (sum(float(r["qlike"]) for r in ready) / n_ok) if n_ok else None,
                "cumulative_mse": (sum(float(r["mse_contribution"]) for r in ready) / n_ok) if n_ok else None,
                "cumulative_mae": (sum(float(r["mae_contribution"]) for r in ready) / n_ok) if n_ok else None,
            }

        return {
            "ledger_db_path": str(self.db_path),
            "sqlite_integrity_check": integ,
            "schedule_active_from_date_utc": active_from_date_utc,
            "scheduled_runs_recorded": total_runs,
            "forecasts_emitted": by_status.get("EMITTED", 0),
            "recorded_missed_runs": recorded_missed,
            "absent_unrecorded_missed_runs": absent_missed,
            "absent_unrecorded_missed_slots": [s["scheduled_decision_utc"] for s in absent_slots],
            "missed_runs": recorded_missed + absent_missed,
            "skipped_data_quality_runs": by_status.get("SKIPPED_DATA_QUALITY", 0),
            "latest_slot": dict(latest) if latest is not None else None,
            "outcomes": outcomes_summary,
            "artifacts": {
                "1d": {
                    "model_version": artifact_1d["model_version"],
                    "artifact_sha256": artifact_1d["artifact_sha256"],
                    "model_fingerprint": artifact_1d["model_fingerprint"],
                    "source_provenance": artifact_1d["source_provenance"],
                    "automatic_refit_enabled": artifact_1d["automatic_refit_enabled"],
                } if artifact_1d else None,
                "3d": {
                    "model_version": artifact_3d["model_version"],
                    "artifact_sha256": artifact_3d["artifact_sha256"],
                    "model_fingerprint": artifact_3d["model_fingerprint"],
                    "source_provenance": artifact_3d["source_provenance"],
                    "automatic_refit_enabled": artifact_3d["automatic_refit_enabled"],
                } if artifact_3d else None,
            },
            "trading": "DISABLED",
        }


def find_absent_scheduled_slots(
    ledger: ForwardForecastLedger,
    *,
    active_from_date_utc: str,
    now_ms: int,
) -> list[dict[str, Any]]:
    """Identify past scheduled 00:02Z slots (>= active_from_date_utc) whose 00:05Z target_start
    has already elapsed with zero ledger record (e.g., machine off / scheduler did not execute).
    """
    start_dt = datetime.strptime(active_from_date_utc, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    end_dt = datetime.fromtimestamp(now_ms / 1000.0, tz=timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    if end_dt < start_dt:
        return []

    existing_slots = {
        r[0] for r in ledger.db.execute("SELECT scheduled_decision_utc FROM forecast_ledger").fetchall()
    }
    absent: list[dict[str, Any]] = []
    cur = start_dt
    while cur <= end_dt:
        cutoff_ms = int(cur.timestamp() * 1000)
        sched_dec_ms = cutoff_ms + DECISION_PREP_OFFSET_MS
        target_start_ms = cutoff_ms + TARGET_START_OFFSET_MS
        sched_dec_utc = stamp(sched_dec_ms)
        if now_ms >= target_start_ms and sched_dec_utc not in existing_slots:
            absent.append({
                "slot_day_utc": cur.strftime("%Y-%m-%d"),
                "cutoff_ms": cutoff_ms,
                "scheduled_decision_ms": sched_dec_ms,
                "scheduled_decision_utc": sched_dec_utc,
                "target_start_ms": target_start_ms,
                "target_end_1d_ms": target_start_ms + DAY_MS - 1,
                "target_end_3d_ms": target_start_ms + 3 * DAY_MS - 1,
            })
        cur += timedelta(days=1)
    return absent


def reconcile_missed_slots(
    *,
    ledger: ForwardForecastLedger,
    active_from_date_utc: str,
    artifact_1d_path: Path | str,
    artifact_3d_path: Path | str,
    now_fn: Callable[[], int] = utc_ms,
) -> list[dict[str, Any]]:
    """Persist immutable `MISSED` rows for absent past scheduled slots (NEVER manufactures predictions)."""
    _, art1 = load_frozen_har_rv_artifact(artifact_1d_path)
    _, art3 = load_frozen_har_rv_artifact(artifact_3d_path)
    sha1 = art1["artifact_sha256"]
    sha3 = art3["artifact_sha256"]

    now = now_fn()
    absent = find_absent_scheduled_slots(ledger, active_from_date_utc=active_from_date_utc, now_ms=now)
    recorded: list[dict[str, Any]] = []
    for slot in absent:
        inserted, rec = ledger.insert_forecast_if_absent({
            "forecast_id": str(uuid4()),
            "scheduled_decision_utc": slot["scheduled_decision_utc"],
            "actual_emitted_at_utc": stamp(now),
            "input_data_cutoff_utc": stamp(slot["cutoff_ms"]),
            "target_start_utc": stamp(slot["target_start_ms"]),
            "target_end_1d_utc": stamp(slot["target_end_1d_ms"]),
            "target_end_3d_utc": stamp(slot["target_end_3d_ms"]),
            "run_status": "MISSED",
            "model_sha_1d": sha1,
            "model_sha_3d": sha3,
            "input_data_sha": None,
            "input_provenance": HISTORICAL_WARMUP_PROVENANCE,
            "rv_hat_1d": None,
            "rv_hat_3d": None,
            "detail_json": json.dumps({
                "reason": "absent_scheduled_run_no_process_executed",
                "deadline_utc": stamp(slot["target_start_ms"]),
                "reconciled_at_utc": stamp(now),
            }, sort_keys=True),
        })
        if inserted:
            recorded.append(rec)
    return recorded


# ---------------------------------------------------------------------------
# Phase 3 & 4 Execution: Daily PIT-Safe Forecast Slot & Mature Outcome Updater
# ---------------------------------------------------------------------------

def _predict_from_frozen_model(model: PureHARRVModel, feats: dict[str, float]) -> tuple[float, float, bool]:
    raw = float(model.coefficients["intercept"]) + sum(
        float(model.coefficients[k]) * float(feats[k]) for k in model.required_features
    )
    pred = max(raw, float(model.forecast_floor))
    return raw, pred, (pred != raw)


def run_daily_forecast_slot(
    *,
    ledger: ForwardForecastLedger,
    artifact_1d_path: Path | str,
    artifact_3d_path: Path | str,
    warmup_dir: Path | str,
    slot_day_utc: str,
    now_fn: Callable[[], int] = utc_ms,
    fetcher: Callable[..., list[list[Any]]] = fetch_binance_um_5m_klines_range,
    warmup_days: int = DEFAULT_WARMUP_DAYS,
    retry_delays_s: Sequence[float] = (3.0, 6.0, 10.0),
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Execute one idempotent PIT-safe daily HAR-RV forecast slot strictly before `00:05:00Z`."""
    day_dt = datetime.strptime(slot_day_utc, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    cutoff_ms = int(day_dt.timestamp() * 1000)  # D 00:00:00.000Z
    sched_dec_ms = cutoff_ms + DECISION_PREP_OFFSET_MS  # D 00:02:00.000Z
    target_start_ms = cutoff_ms + TARGET_START_OFFSET_MS  # D 00:05:00.000Z
    target_end_1d_ms = target_start_ms + DAY_MS - 1
    target_end_3d_ms = target_start_ms + 3 * DAY_MS - 1

    sched_dec_utc = stamp(sched_dec_ms)

    # Idempotency check: never overwrite or re-emit an existing slot
    existing = ledger.get_slot(sched_dec_utc)
    if existing is not None:
        return {"action": "IDEMPOTENT_EXISTING", "record": existing}

    m1, art1 = load_frozen_har_rv_artifact(artifact_1d_path)
    m3, art3 = load_frozen_har_rv_artifact(artifact_3d_path)
    sha1 = art1["artifact_sha256"]
    sha3 = art3["artifact_sha256"]

    now = now_fn()
    if now < cutoff_ms:
        raise ValueError(
            f"Refusing to run slot {slot_day_utc} before data cutoff {stamp(cutoff_ms)} (now={stamp(now)})"
        )

    # Hard deadline guard: NEVER issue a retrospective forecast once target_start has arrived!
    if now >= target_start_ms:
        _, rec = ledger.insert_forecast_if_absent({
            "forecast_id": str(uuid4()),
            "scheduled_decision_utc": sched_dec_utc,
            "actual_emitted_at_utc": stamp(now),
            "input_data_cutoff_utc": stamp(cutoff_ms),
            "target_start_utc": stamp(target_start_ms),
            "target_end_1d_utc": stamp(target_end_1d_ms),
            "target_end_3d_utc": stamp(target_end_3d_ms),
            "run_status": "MISSED",
            "model_sha_1d": sha1,
            "model_sha_3d": sha3,
            "input_data_sha": None,
            "input_provenance": HISTORICAL_WARMUP_PROVENANCE,
            "rv_hat_1d": None,
            "rv_hat_3d": None,
            "detail_json": json.dumps({
                "reason": "started_at_or_after_target_start_deadline",
                "deadline_utc": stamp(target_start_ms),
                "observed_now_utc": stamp(now),
            }, sort_keys=True),
        })
        return {"action": "RECORDED_MISSED", "record": rec}

    # Bounded retries strictly before target_start deadline
    bars = None
    w_meta: dict[str, Any] | None = None
    last_err: str | None = None
    attempts = 0
    for retry_idx in range(len(retry_delays_s) + 1):
        now = now_fn()
        if now >= target_start_ms:
            last_err = f"deadline_exceeded_before_attempt_{retry_idx + 1}"
            break
        attempts += 1
        try:
            bars, w_meta = sync_historical_warmup_cache(
                warmup_dir,
                cutoff_utc_midnight_ms=cutoff_ms,
                warmup_days=warmup_days,
                now_ms=now,
                fetcher=fetcher,
            )
            last_err = None
            break
        except Exception as exc:
            last_err = f"{type(exc).__name__}: {exc}"
            if retry_idx < len(retry_delays_s):
                delay = float(retry_delays_s[retry_idx])
                if now_fn() + int(delay * 1000) + 2_000 >= target_start_ms:
                    break
                sleep_fn(delay)

    emit_now = now_fn()
    if emit_now >= target_start_ms or bars is None or w_meta is None:
        _, rec = ledger.insert_forecast_if_absent({
            "forecast_id": str(uuid4()),
            "scheduled_decision_utc": sched_dec_utc,
            "actual_emitted_at_utc": stamp(emit_now),
            "input_data_cutoff_utc": stamp(cutoff_ms),
            "target_start_utc": stamp(target_start_ms),
            "target_end_1d_utc": stamp(target_end_1d_ms),
            "target_end_3d_utc": stamp(target_end_3d_ms),
            "run_status": "MISSED",
            "model_sha_1d": sha1,
            "model_sha_3d": sha3,
            "input_data_sha": w_meta["dataset_sha256"] if w_meta else None,
            "input_provenance": HISTORICAL_WARMUP_PROVENANCE,
            "rv_hat_1d": None,
            "rv_hat_3d": None,
            "detail_json": json.dumps({
                "reason": "missed_deadline_or_fetch_failure",
                "attempts": attempts,
                "last_error": last_err,
            }, sort_keys=True),
        })
        return {"action": "RECORDED_MISSED", "record": rec}

    # Fail closed on future/open bars, malformed bars, or stale data missing the 23:55Z->00:00Z bar
    dq_rejection_reason: str | None = None
    if w_meta["rejected_future_or_open_count"] > 0:
        dq_rejection_reason = "rejected_future_or_open_bars_detected"
    elif (
        w_meta["rejected_misaligned_count"] > 0
        or w_meta["rejected_bad_close_time_count"] > 0
        or w_meta["rejected_invalid_price_count"] > 0
    ):
        dq_rejection_reason = "rejected_malformed_bars_detected"
    elif not w_meta["is_fresh_through_cutoff"]:
        dq_rejection_reason = "stale_bars_missing_cutoff_closing_candle"

    feats, feat_status, feat_detail = compute_har_features_for_cutoff(bars, cutoff_ms)
    if dq_rejection_reason is not None or feat_status != FEATURE_READY or feats is None:
        _, rec = ledger.insert_forecast_if_absent({
            "forecast_id": str(uuid4()),
            "scheduled_decision_utc": sched_dec_utc,
            "actual_emitted_at_utc": stamp(now_fn()),
            "input_data_cutoff_utc": stamp(cutoff_ms),
            "target_start_utc": stamp(target_start_ms),
            "target_end_1d_utc": stamp(target_end_1d_ms),
            "target_end_3d_utc": stamp(target_end_3d_ms),
            "run_status": "SKIPPED_DATA_QUALITY",
            "model_sha_1d": sha1,
            "model_sha_3d": sha3,
            "input_data_sha": w_meta["dataset_sha256"],
            "input_provenance": HISTORICAL_WARMUP_PROVENANCE,
            "rv_hat_1d": None,
            "rv_hat_3d": None,
            "detail_json": json.dumps({
                "dq_rejection_reason": dq_rejection_reason,
                "feature_detail": feat_detail,
                "warmup_qa": {
                    k: w_meta[k] for k in (
                        "valid_bar_count", "missing_bar_count", "rejected_future_or_open_count",
                        "rejected_misaligned_count", "rejected_bad_close_time_count",
                        "rejected_invalid_price_count", "is_fresh_through_cutoff",
                        "latest_bar_open_utc", "expected_latest_bar_open_utc",
                    )
                },
            }, sort_keys=True),
        })
        return {"action": "RECORDED_SKIPPED_DATA_QUALITY", "record": rec}

    raw1, pred1, clamp1 = _predict_from_frozen_model(m1, feats)
    raw3, pred3, clamp3 = _predict_from_frozen_model(m3, feats)

    # Atomic SQLite commit-time deadline check: `now_fn() < target_start_ms` verified INSIDE `BEGIN IMMEDIATE`!
    def _build_emitted(commit_now_ms: int) -> dict[str, Any]:
        return {
            "forecast_id": str(uuid4()),
            "scheduled_decision_utc": sched_dec_utc,
            "actual_emitted_at_utc": stamp(commit_now_ms),
            "input_data_cutoff_utc": stamp(cutoff_ms),
            "target_start_utc": stamp(target_start_ms),
            "target_end_1d_utc": stamp(target_end_1d_ms),
            "target_end_3d_utc": stamp(target_end_3d_ms),
            "run_status": "EMITTED",
            "model_sha_1d": sha1,
            "model_sha_3d": sha3,
            "input_data_sha": w_meta["dataset_sha256"],
            "input_provenance": HISTORICAL_WARMUP_PROVENANCE,
            "rv_hat_1d": pred1,
            "rv_hat_3d": pred3,
            "detail_json": json.dumps({
                "features": feats,
                "feature_detail": feat_detail,
                "raw_1d": raw1,
                "clamped_1d": clamp1,
                "raw_3d": raw3,
                "clamped_3d": clamp3,
                "attempts": attempts,
                "warmup_qa": {
                    k: w_meta[k] for k in (
                        "valid_bar_count", "missing_bar_count", "rejected_future_or_open_count",
                        "is_fresh_through_cutoff", "latest_bar_open_utc", "invalidated_cached_days",
                    )
                },
            }, sort_keys=True),
        }

    def _build_missed(commit_now_ms: int) -> dict[str, Any]:
        return {
            "forecast_id": str(uuid4()),
            "scheduled_decision_utc": sched_dec_utc,
            "actual_emitted_at_utc": stamp(commit_now_ms),
            "input_data_cutoff_utc": stamp(cutoff_ms),
            "target_start_utc": stamp(target_start_ms),
            "target_end_1d_utc": stamp(target_end_1d_ms),
            "target_end_3d_utc": stamp(target_end_3d_ms),
            "run_status": "MISSED",
            "model_sha_1d": sha1,
            "model_sha_3d": sha3,
            "input_data_sha": w_meta["dataset_sha256"],
            "input_provenance": HISTORICAL_WARMUP_PROVENANCE,
            "rv_hat_1d": None,
            "rv_hat_3d": None,
            "detail_json": json.dumps({
                "reason": "missed_deadline_at_sqlite_commit",
                "deadline_utc": stamp(target_start_ms),
                "commit_observed_now_utc": stamp(commit_now_ms),
            }, sort_keys=True),
        }

    action, rec = ledger.commit_forecast_before_deadline(
        scheduled_decision_utc=sched_dec_utc,
        target_start_ms=target_start_ms,
        now_fn=now_fn,
        build_emitted_record=_build_emitted,
        build_missed_record=_build_missed,
    )
    return {"action": action, "record": rec}


def evaluate_mature_outcomes(
    *,
    ledger: ForwardForecastLedger,
    artifact_1d_path: Path | str,
    artifact_3d_path: Path | str,
    now_fn: Callable[[], int] = utc_ms,
    fetcher: Callable[..., list[list[Any]]] = fetch_binance_um_5m_klines_range,
    diagnostics: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Append ONLY mature, fully covered 1d and 3d realized-RV outcomes to `forecast_outcomes`.

    Strictly idempotent and fail-closed: unmatured targets, incomplete coverage, or rejected/future
    bars are NOT written into the append-only outcome table.
    """
    m1, _ = load_frozen_har_rv_artifact(artifact_1d_path)
    m3, _ = load_frozen_har_rv_artifact(artifact_3d_path)
    floors = {"1d": m1.forecast_floor, "3d": m3.forecast_floor}

    appended: list[dict[str, Any]] = []
    skipped_incomplete: list[dict[str, Any]] = []
    not_yet_mature = 0
    now = now_fn()
    for f_row, h_key in ledger.pending_outcomes():
        h_days = 1 if h_key == "1d" else 3
        t_start = parse_stamp(f_row["target_start_utc"])
        t_end = parse_stamp(f_row[f"target_end_{h_key}_utc"])
        if now < t_end + OUTCOME_MATURATION_BUFFER_MS:
            not_yet_mature += 1
            continue  # Target not yet mature

        # Fetch exact anchor bar (t_start - 5m) through target_end inclusive (`upper_bound_excl = t_end + 1`)
        fetch_start = t_start - FIVE_MIN_MS
        fetch_end_excl = t_end + 1
        raw_rows = fetcher(start_ms=fetch_start, upper_bound_excl_ms=fetch_end_excl)
        bars, qa = validate_and_index_5m_klines(
            raw_rows,
            start_ms=fetch_start,
            upper_bound_excl_ms=fetch_end_excl,
            now_ms=now,
            observed_at_ms=now,
        )

        clean_range = (
            qa["missing_bar_count"] == 0
            and qa["rejected_future_or_open_count"] == 0
            and qa["rejected_misaligned_count"] == 0
            and qa["rejected_bad_close_time_count"] == 0
            and qa["rejected_invalid_price_count"] == 0
        )
        day_rvs: list[float] = []
        gap = not clean_range
        earliest = min(bars.keys()) if bars else None
        if not gap:
            for d in range(h_days):
                dm, st, _ = compute_daily_realized_metrics(bars, t_start + d * DAY_MS, earliest_open_ms=earliest)
                if st != FEATURE_READY or dm is None:
                    gap = True
                    break
                day_rvs.append(dm.rv)

        if gap or len(day_rvs) != h_days:
            skipped_incomplete.append({
                "forecast_id": f_row["forecast_id"],
                "scheduled_decision_utc": f_row["scheduled_decision_utc"],
                "horizon": h_key,
                "status": STATUS_TARGET_COVERAGE_GAP,
                "missing_bar_count": qa["missing_bar_count"],
                "rejected_future_or_open_count": qa["rejected_future_or_open_count"],
                "valid_bar_count": qa["valid_bar_count"],
                "expected_bar_count": qa["expected_bar_count"],
            })
            continue

        realized = sum(day_rvs) / float(h_days)  # Exact daily_mean_rv scale!
        rv_hat = float(f_row[f"rv_hat_{h_key}"])
        if realized <= 0.0 or not math.isfinite(realized):
            skipped_incomplete.append({
                "forecast_id": f_row["forecast_id"],
                "scheduled_decision_utc": f_row["scheduled_decision_utc"],
                "horizon": h_key,
                "status": "INVALID_NON_POSITIVE_TARGET",
            })
            continue

        ql = qlike_loss(realized, rv_hat, forecast_floor=floors[h_key])
        err = rv_hat - realized
        inserted, out_rec = ledger.insert_outcome_idempotent({
            "forecast_id": f_row["forecast_id"],
            "horizon": h_key,
            "outcome_observed_at": stamp(now),
            "realized_rv": realized,
            "outcome_data_sha": qa["dataset_sha256"],
            "coverage_status": FEATURE_READY,
            "qlike": ql,
            "mse_contribution": err * err,
            "mae_contribution": abs(err),
        })
        if inserted:
            appended.append(out_rec)

    if diagnostics is not None:
        diagnostics["evaluated_at_utc"] = stamp(now)
        diagnostics["not_yet_mature_count"] = not_yet_mature
        diagnostics["skipped_incomplete"] = skipped_incomplete
        diagnostics["appended_count"] = len(appended)
    return appended


def run_outcome_maturation_job(
    *,
    ledger: ForwardForecastLedger,
    artifact_1d_path: Path | str,
    artifact_3d_path: Path | str,
    active_from_date_utc: str | None = None,
    now_fn: Callable[[], int] = utc_ms,
    fetcher: Callable[..., list[list[Any]]] = fetch_binance_um_5m_klines_range,
) -> dict[str, Any]:
    """Minimal idempotent outcome maturation & absent-missed-slot reconciliation job."""
    reconciled = (
        reconcile_missed_slots(
            ledger=ledger,
            active_from_date_utc=active_from_date_utc,
            artifact_1d_path=artifact_1d_path,
            artifact_3d_path=artifact_3d_path,
            now_fn=now_fn,
        )
        if active_from_date_utc
        else []
    )
    diag: dict[str, Any] = {}
    appended = evaluate_mature_outcomes(
        ledger=ledger,
        artifact_1d_path=artifact_1d_path,
        artifact_3d_path=artifact_3d_path,
        now_fn=now_fn,
        fetcher=fetcher,
        diagnostics=diag,
    )
    integ = ledger.db.execute("PRAGMA integrity_check").fetchone()[0]
    return {
        "reconciled_missed_count": len(reconciled),
        "reconciled_missed_slots": [r["scheduled_decision_utc"] for r in reconciled],
        "evaluated_outcomes": appended,
        "skipped_incomplete": diag.get("skipped_incomplete", []),
        "not_yet_mature_count": diag.get("not_yet_mature_count", 0),
        "evaluated_at_utc": diag.get("evaluated_at_utc"),
        "sqlite_integrity_check": integ,
    }


# ---------------------------------------------------------------------------
# Phase 6: Minimal CLI & JSON Status Reporting
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="PIT-Safe Daily Pure HAR-RV Forward Forecast Runner (Read-Only)")
    ap.add_argument(
        "command",
        choices=["freeze-models", "sync-warmup", "run-daily", "reconcile-missed", "evaluate-outcomes", "status"],
    )
    ap.add_argument("--root", required=True, type=Path, help="Isolated forward-forecast root (outside collector evidence)")
    ap.add_argument("--dev-archive-dir", type=Path, help="Verified 2020-2023 um_kline_5m archive dir (freeze-models)")
    ap.add_argument("--dev-manifest", type=Path, help="Verified N5 DEV provenance manifest JSON (freeze-models)")
    ap.add_argument("--slot-date", type=str, help="UTC slot date YYYY-MM-DD (default: current UTC date)")
    ap.add_argument("--active-from-date", type=str, help="Schedule active UTC start date YYYY-MM-DD")
    ap.add_argument("--warmup-days", type=int, default=DEFAULT_WARMUP_DAYS, help="Warmup lookback days (45-60)")
    ap.add_argument("--db-name", type=str, default="har_rv_forward.sqlite", help="SQLite ledger filename inside --root")
    ap.add_argument("--model-1d", type=str, default="har_rv_1d_frozen_v1.json", help="1D frozen artifact filename inside --root/models")
    ap.add_argument("--model-3d", type=str, default="har_rv_3d_frozen_v1.json", help="3D frozen artifact filename inside --root/models")
    args = ap.parse_args(argv)

    root = args.root.resolve()
    _guard_outside_evidence_roots(root, FORBIDDEN_COLLECTOR_ROOTS)
    models_dir = root / "models"
    warmup_dir = root / "warmup"
    db_path = root / args.db_name
    art_1d_path = models_dir / args.model_1d
    art_3d_path = models_dir / args.model_3d
    sched_meta = load_schedule_meta(root)
    active_from = args.active_from_date or (sched_meta.get("active_from_date_utc") if sched_meta else None)

    if args.command == "freeze-models":
        if args.dev_archive_dir is None or args.dev_manifest is None:
            ap.error("freeze-models requires --dev-archive-dir and --dev-manifest")
        res = freeze_har_rv_artifacts_from_dev(args.dev_archive_dir, args.dev_manifest, models_dir)
        print(json.dumps(res, indent=2, sort_keys=True))
        return 0

    if args.command == "status":
        art1 = load_frozen_har_rv_artifact(art_1d_path)[1] if art_1d_path.exists() else None
        art3 = load_frozen_har_rv_artifact(art_3d_path)[1] if art_3d_path.exists() else None
        with ForwardForecastLedger(db_path) as ledger:
            rep = ledger.status_report(
                artifact_1d=art1,
                artifact_3d=art3,
                active_from_date_utc=active_from,
            )
        warmup_meta_path = warmup_dir / "warmup_manifest_latest.json"
        if warmup_meta_path.exists():
            wm = json.loads(warmup_meta_path.read_text(encoding="utf-8"))
            rep["warmup_coverage"] = {
                k: wm.get(k) for k in (
                    "window_start_utc", "input_data_cutoff_utc", "valid_bar_count",
                    "missing_bar_count", "is_fresh_through_cutoff", "latest_bar_open_utc",
                    "dataset_sha256", "provenance",
                )
            }
        print(json.dumps(rep, indent=2, sort_keys=True))
        return 0

    with exclusive_forecast_lock(root):
        if args.command == "sync-warmup":
            day_str = args.slot_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
            cutoff_ms = int(datetime.strptime(day_str, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
            bars, meta = sync_historical_warmup_cache(
                warmup_dir, cutoff_utc_midnight_ms=cutoff_ms, warmup_days=args.warmup_days,
            )
            feats, fst, fdet = compute_har_features_for_cutoff(bars, cutoff_ms)
            print(json.dumps({
                "warmup_meta": meta,
                "feature_readiness": fst,
                "features_preview": feats,
                "feature_detail": fdet,
            }, indent=2, sort_keys=True))
            return 0 if (fst == FEATURE_READY and meta["is_fresh_through_cutoff"]) else 2

        with ForwardForecastLedger(db_path) as ledger:
            if args.command == "reconcile-missed":
                if not active_from:
                    ap.error("reconcile-missed requires --active-from-date or schedule_meta.json")
                rec_m = reconcile_missed_slots(
                    ledger=ledger,
                    active_from_date_utc=active_from,
                    artifact_1d_path=art_1d_path,
                    artifact_3d_path=art_3d_path,
                )
                print(json.dumps({"reconciled_missed_count": len(rec_m), "reconciled_missed": rec_m}, indent=2, sort_keys=True))
                return 0

            if args.command == "evaluate-outcomes":
                res = run_outcome_maturation_job(
                    ledger=ledger,
                    artifact_1d_path=art_1d_path,
                    artifact_3d_path=art_3d_path,
                    active_from_date_utc=active_from,
                )
                print(json.dumps(res, indent=2, sort_keys=True))
                return 0

            if args.command == "run-daily":
                day_str = args.slot_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
                reconciled = (
                    reconcile_missed_slots(
                        ledger=ledger,
                        active_from_date_utc=active_from,
                        artifact_1d_path=art_1d_path,
                        artifact_3d_path=art_3d_path,
                    )
                    if active_from
                    else []
                )
                f_res = run_daily_forecast_slot(
                    ledger=ledger,
                    artifact_1d_path=art_1d_path,
                    artifact_3d_path=art_3d_path,
                    warmup_dir=warmup_dir,
                    slot_day_utc=day_str,
                    warmup_days=args.warmup_days,
                )
                print(json.dumps({
                    "reconciled_missed_count": len(reconciled),
                    "forecast_result": f_res,
                }, indent=2, sort_keys=True))
                return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
