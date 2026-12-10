"""N4 Comparative Research Design & Causal Paired Evaluation Harness.

Implements the four fixed research arms for future BTCUSDT volatility evaluation:
- Arm A (PRICE_ONLY): N3 price-only baseline family (primary benchmark: B2 Pure HAR-RV).
- Arm B (PRICE_PLUS_DERIVATIVES): Arm A + Binance Funding, OI, and Perp/Spot basis.
- Arm C (PRICE_PLUS_OPTIONS): Arm A + Deribit DVOL, ATM IV, term structure, and skew.
- Arm D (PRICE_PLUS_DERIVATIVES_PLUS_OPTIONS): Arm A + Derivatives + Options.

Hard scientific & PIT invariants:
- Strict causal timeline: feature_available_at <= decision_at <= target_start < target_end < target_observed_at.
- All features are evaluated via pit_research.features.compute_features_as_of (strictly observed_at <= decision_at).
- DVOL and ATM IV are distinct predictors and are never silently substituted for one another.
- Pairwise comparisons (B vs A, C vs A, D vs C, D vs B) enforce exact matched timestamps/targets/coverage.
- No confirmatory p-values executed and no OOS auto-promotion permitted.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Iterable, Sequence

from pit_collector.config import canonical, stamp
from .baselines import (
    ALLOWED_PRICE_ONLY_FEATURES,
    DEFAULT_FORECAST_FLOOR,
    DEFAULT_RIDGE_EPS,
    ForecastPrediction,
    _fit_ols_deterministic,
    _quantile_sorted,
    qlike_loss,
)
from .dataset import FIVE_MIN_MS, ObservationRecord, PITDataset
from .features import (
    FEATURE_NOT_READY_COVERAGE_GAP,
    FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
    FEATURE_READY,
    compute_features_as_of,
)
from .targets import (
    BARS_PER_DAY,
    DAY_MS,
    HAR_LOOKBACK_DAYS,
    PROVENANCE_HISTORICAL_DEV,
    PROVENANCE_SYNTHETIC,
    STATUS_TARGET_COVERAGE_GAP,
    STATUS_TARGET_NOT_MATURE,
    compute_daily_realized_metrics,
)

# Explicit N4 dataset source classes
SOURCE_CLASS_NATIVE_PIT_FORWARD = "NATIVE_PIT_FORWARD"
SOURCE_CLASS_HISTORICAL_DEV = PROVENANCE_HISTORICAL_DEV
SOURCE_CLASS_SYNTHETIC = PROVENANCE_SYNTHETIC
VALID_SOURCE_CLASSES = frozenset({
    SOURCE_CLASS_NATIVE_PIT_FORWARD,
    SOURCE_CLASS_HISTORICAL_DEV,
    SOURCE_CLASS_SYNTHETIC,
})

# Fixed four-arm identifiers and prespecified pairwise contrasts
ARM_A = "A_PRICE_ONLY"
ARM_B = "B_PRICE_PLUS_DERIVATIVES"
ARM_C = "C_PRICE_PLUS_OPTIONS"
ARM_D = "D_PRICE_PLUS_DERIVATIVES_PLUS_OPTIONS"
COMPARISON_ARMS = (ARM_A, ARM_B, ARM_C, ARM_D)

PRESPECIFIED_CONTRASTS = (
    ("B_vs_A", ARM_A, ARM_B, "Incremental Funding/OI information over price-only"),
    ("C_vs_A", ARM_A, ARM_C, "Incremental Options IV/DVOL information over price-only"),
    ("D_vs_C", ARM_C, ARM_D, "Incremental Derivatives conditional on Options"),
    ("D_vs_B", ARM_B, ARM_D, "Incremental Options conditional on Derivatives"),
)

# Fixed feature whitelists per arm (zero cross-arm contamination)
PRICE_BENCHMARK_FEATURES = ("rv_1d", "rv_7d", "rv_30d")  # Primary benchmark: B2 Pure HAR-RV (1/7/30 calendar days)

DERIVATIVES_ARM_FEATURES = (
    "funding_settled_latest",
    "funding_settled_lag1",
    "funding_settled_avg_1d",
    "funding_settled_abs_dev_zero_1d",
    "funding_settled_change_1",
    "perp_mark_index_basis_bps",
    "perp_spot_kline_basis_bps",
    "oi_now_log_change_1d",
    "oi_hist5_log_change_1h",
    "oi_hist5_first_seen_lag_s",
)

OPTIONS_CORE_FEATURES = (
    "dvol_level",
    "dvol_change_1h",
    "dvol_change_1d",
    "atm_iv_7d",
    "iv_skew_proxy",
)

OPTIONS_TERM_FEATURES = (
    "atm_iv_30d",
    "iv_term_spread_30d_7d",
)


def arm_feature_list(arm_id: str, *, include_term_structure: bool = True) -> tuple[str, ...]:
    """Return exact deterministic feature whitelist for a comparison arm."""
    opt_feats = OPTIONS_CORE_FEATURES + (OPTIONS_TERM_FEATURES if include_term_structure else ())
    if arm_id == ARM_A:
        return PRICE_BENCHMARK_FEATURES
    if arm_id == ARM_B:
        return PRICE_BENCHMARK_FEATURES + DERIVATIVES_ARM_FEATURES
    if arm_id == ARM_C:
        return PRICE_BENCHMARK_FEATURES + opt_feats
    if arm_id == ARM_D:
        return PRICE_BENCHMARK_FEATURES + DERIVATIVES_ARM_FEATURES + opt_feats
    raise ValueError(f"Unknown comparison arm: {arm_id}")


@dataclass(frozen=True)
class N4ResearchContract:
    asset: str = "BTCUSDT"
    price_stream_id: str = "um_kline_5m"
    primary_benchmark_id: str = "B2_Pure_HAR_RV"
    robustness_benchmarks: tuple[str, ...] = ("B0", "B1", "B3", "B4", "B5")
    primary_horizon_days: int = 1
    secondary_horizon_days: int = 3
    primary_metric: str = "qlike"
    secondary_metrics: tuple[str, ...] = ("mse", "mae")
    target_scale: str = "daily_mean_rv"
    decision_offset_ms: int = FIVE_MIN_MS  # 00:05:00Z -> strictly after 00:01:15Z kline & 00:03:00Z funding captures
    lookback_calendar_days: tuple[int, int, int] = HAR_LOOKBACK_DAYS
    include_term_structure: bool = True
    statistical_test_protocol: str = "Diebold-Mariano with Newey-West HAC (lag>=horizon_days); Holm-Bonferroni FWER alpha=0.05 across 4 contrasts"
    confirmatory_tests_executed: bool = False
    auto_promote_oos: bool = False

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["contract_sha256"] = hashlib.sha256(canonical(d)).hexdigest()
        return d


@dataclass(frozen=True)
class ComparativeRow:
    decision_at: int
    feature_available_at: int | None
    target_start: int
    target_end: int
    target_observed_at: int | None
    horizon_days: int
    stream_id: str
    source_dataset_id: str
    source_class: str
    features: dict[str, float | None]
    feature_statuses: dict[str, str]
    feature_lineage: dict[str, Any]
    arm_readiness: dict[str, str]
    target_value: float | None
    target_status: str
    target_scale: str = "daily_mean_rv"

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["decision_at_utc"] = stamp(self.decision_at)
        d["feature_available_at_utc"] = (
            stamp(self.feature_available_at) if self.feature_available_at is not None else None
        )
        d["target_start_utc"] = stamp(self.target_start)
        d["target_end_utc"] = stamp(self.target_end)
        d["target_observed_at_utc"] = (
            stamp(self.target_observed_at) if self.target_observed_at is not None else None
        )
        return d


def _validate_causal_comparative_row(row: ComparativeRow) -> None:
    """Fail closed on any comparative row violating the N4 causal timing contract."""
    if row.target_start < row.decision_at:
        raise ValueError(
            f"Causal boundary violated: target_start ({stamp(row.target_start)}) "
            f"< decision_at ({stamp(row.decision_at)})"
        )
    expected_end = row.target_start + row.horizon_days * DAY_MS - 1
    if row.target_end != expected_end:
        raise ValueError(
            f"Invalid target window length for h={row.horizon_days}d: "
            f"expected target_end={stamp(expected_end)}, got {stamp(row.target_end)}"
        )
    if row.feature_available_at is not None and row.feature_available_at > row.decision_at:
        raise ValueError(
            f"PIT violation: feature_available_at ({stamp(row.feature_available_at)}) "
            f"> decision_at ({stamp(row.decision_at)})"
        )
    if row.target_observed_at is not None and row.target_observed_at <= row.target_end:
        raise ValueError(
            f"PIT violation: target_observed_at ({stamp(row.target_observed_at)}) "
            f"<= target_end ({stamp(row.target_end)})"
        )


def _bars_as_of(
    dataset: PITDataset,
    stream_id: str,
    cutoff_ms: int,
    *,
    native_only: bool,
    source_class: str = SOURCE_CLASS_NATIVE_PIT_FORWARD,
) -> dict[int, ObservationRecord]:
    recs = dataset.as_of(
        cutoff_ms,
        stream_id=stream_id,
        native_only=False,
        success_only=True,
        finalized_only=True,
        include_pre_activation=True,
        latest_revision_only=True,
    )
    if source_class == SOURCE_CLASS_NATIVE_PIT_FORWARD:
        recs = [r for r in recs if r.is_native]
    elif source_class == SOURCE_CLASS_HISTORICAL_DEV:
        recs = [r for r in recs if r.capture_origin == "BACKFILLED"]
    elif native_only:
        recs = [r for r in recs if r.is_native]
    out: dict[int, ObservationRecord] = {}
    for r in recs:
        ot = r.values.get("open_time_ms")
        if type(ot) is int:
            out[ot] = r
    return out


def _compute_shifted_day_rv(
    bars_by_open: dict[int, ObservationRecord],
    window_start_ms: int,
) -> tuple[float | None, int | None, str, str]:
    """Compute 1-day realized variance over 288 contiguous 5m returns starting at `window_start_ms`.

    First future return is ln(close[window_start_ms] / close[window_start_ms - 5m]).
    Requires 289 contiguous finalized bars: [window_start_ms - 5m .. window_start_ms + 287*5m].
    """
    m, st, det = compute_daily_realized_metrics(bars_by_open, window_start_ms)
    if st != FEATURE_READY or m is None:
        return None, None, st, det
    return m.rv, m.max_observed_at, FEATURE_READY, ""


def build_comparative_panel(
    dataset: PITDataset,
    *,
    decision_times_ms: Iterable[int],
    horizon_days: int = 1,
    price_stream_id: str = "um_kline_5m",
    evaluation_as_of_ms: int | None = None,
    source_dataset_id: str | None = None,
    source_class: str = SOURCE_CLASS_NATIVE_PIT_FORWARD,
    native_only: bool = True,
    include_term_structure: bool = True,
) -> list[ComparativeRow]:
    """Build strictly causal 4-arm comparative panel satisfying feature_available_at <= decision_at <= target_start."""
    if source_class not in VALID_SOURCE_CLASSES:
        raise ValueError(f"Invalid source_class: {source_class}")
    if source_class == SOURCE_CLASS_NATIVE_PIT_FORWARD and not native_only:
        raise ValueError("NATIVE_PIT_FORWARD requires native_only=True; backfill cannot be relabeled native")
    if source_class == SOURCE_CLASS_HISTORICAL_DEV and native_only:
        raise ValueError("HISTORICAL_NON_NATIVE_PIT_DEV requires native_only=False")
    if price_stream_id not in ("um_kline_5m", "spot_kline_5m"):
        raise ValueError(f"Unsupported price_stream_id: {price_stream_id}")
    if horizon_days not in (1, 3):
        raise ValueError(f"horizon_days must be 1 or 3, got {horizon_days}")

    ds_id = source_dataset_id or dataset.evidence_root.name
    if evaluation_as_of_ms is None:
        all_obs = [r.observed_at for r in dataset.records if r.stream_id == price_stream_id and r.is_success]
        eval_cutoff = max(all_obs) if all_obs else 0
    else:
        eval_cutoff = evaluation_as_of_ms
    target_pool = _bars_as_of(dataset, price_stream_id, eval_cutoff, native_only=native_only, source_class=source_class)

    rows: list[ComparativeRow] = []
    for decision_at in sorted(decision_times_ms):
        # Strictly causal boundary: target starts AT or AFTER decision_at on the 5m grid!
        if decision_at % FIVE_MIN_MS == 0:
            target_start = decision_at
        else:
            target_start = ((decision_at // FIVE_MIN_MS) + 1) * FIVE_MIN_MS
        if decision_at > target_start:
            raise AssertionError("Causal boundary violated: decision_at > target_start")
        target_end = target_start + horizon_days * DAY_MS - 1

        # Trailing daily HAR windows end cleanly at UTC midnight <= decision_at
        utc_midnight = (decision_at // DAY_MS) * DAY_MS
        prev_day_start = utc_midnight - DAY_MS

        feat_bars = _bars_as_of(dataset, price_stream_id, decision_at, native_only=native_only, source_class=source_class)

        # 1. Price-only 1/7/30 calendar-day features (reusing N3 compute_daily_realized_metrics)
        features: dict[str, float | None] = {k: None for k in PRICE_BENCHMARK_FEATURES}
        f_statuses: dict[str, str] = {}
        lineage: dict[str, Any] = {"price_stream_id": price_stream_id, "lookback_calendar_days": list(HAR_LOOKBACK_DAYS)}
        obs_times: list[int] = []

        daily_cache: dict[int, tuple[float | None, int | None, str, str]] = {}
        for k in range(30):
            ds_ms = prev_day_start - k * DAY_MS
            daily_cache[k] = _compute_shifted_day_rv(feat_bars, ds_ms)

        for w, key in ((1, "rv_1d"), (7, "rv_7d"), (30, "rv_30d")):
            vals = []
            max_o = 0
            st_set = set()
            for k in range(w):
                rv_k, obs_k, st_k, det_k = daily_cache[k]
                if st_k != FEATURE_READY or rv_k is None or obs_k is None:
                    st_set.add(st_k)
                    lineage.setdefault(f"{key}_reason", det_k)
                else:
                    vals.append(rv_k)
                    if obs_k > max_o:
                        max_o = obs_k
            if len(vals) == w:
                features[key] = sum(vals) / float(w)
                f_statuses[key] = FEATURE_READY
                obs_times.append(max_o)
            else:
                f_statuses[key] = (
                    FEATURE_NOT_READY_INSUFFICIENT_HISTORY
                    if FEATURE_NOT_READY_INSUFFICIENT_HISTORY in st_set
                    else FEATURE_NOT_READY_COVERAGE_GAP
                )

        # 2. Derivatives & Options features strictly as-of decision_at (reusing N1/N2 compute_features_as_of)
        snap = compute_features_as_of(dataset, decision_at)
        non_price_keys = DERIVATIVES_ARM_FEATURES + OPTIONS_CORE_FEATURES + OPTIONS_TERM_FEATURES
        for k in non_price_keys:
            fv = snap.features[k]
            features[k] = fv.value if fv.status == FEATURE_READY else None
            f_statuses[k] = fv.status
            if fv.latest_observed_at is not None and fv.status == FEATURE_READY:
                obs_times.append(fv.latest_observed_at)
            if fv.lineage:
                lineage[k] = list(fv.lineage)
            elif fv.detail:
                lineage[f"{k}_detail"] = fv.detail

        feat_avail_at = max(obs_times) if obs_times else None
        if feat_avail_at is not None and feat_avail_at > decision_at:
            raise AssertionError("PIT violation: feature_available_at > decision_at")

        # 3. Per-arm readiness evaluation (fail closed on ANY missing predictor in arm)
        arm_readiness: dict[str, str] = {}
        for arm in COMPARISON_ARMS:
            req = arm_feature_list(arm, include_term_structure=include_term_structure)
            sts = [f_statuses[k] for k in req]
            if all(s == FEATURE_READY for s in sts):
                arm_readiness[arm] = FEATURE_READY
            elif FEATURE_NOT_READY_COVERAGE_GAP in sts:
                arm_readiness[arm] = FEATURE_NOT_READY_COVERAGE_GAP
            else:
                arm_readiness[arm] = FEATURE_NOT_READY_INSUFFICIENT_HISTORY

        # 4. Future target over [target_start .. target_end] (strictly AFTER decision_at!)
        target_value: float | None = None
        target_obs_at: int | None = None
        target_status = FEATURE_READY
        if eval_cutoff <= target_end:
            target_status = STATUS_TARGET_NOT_MATURE
        else:
            t_rvs: list[float] = []
            t_obs_max = 0
            for h in range(horizon_days):
                rv_h, obs_h, st_h, det_h = _compute_shifted_day_rv(target_pool, target_start + h * DAY_MS)
                if st_h != FEATURE_READY or rv_h is None or obs_h is None:
                    last_bar_close = (max(target_pool.keys()) + FIVE_MIN_MS - 1) if target_pool else 0
                    target_status = STATUS_TARGET_NOT_MATURE if last_bar_close < target_end else STATUS_TARGET_COVERAGE_GAP
                    lineage["target_reason"] = det_h
                    t_rvs = []
                    break
                t_rvs.append(rv_h)
                if obs_h > t_obs_max:
                    t_obs_max = obs_h
            if t_rvs:
                if t_obs_max > eval_cutoff:
                    target_status = STATUS_TARGET_NOT_MATURE
                else:
                    target_obs_at = t_obs_max
                    target_value = sum(t_rvs) / float(horizon_days)

        rows.append(
            ComparativeRow(
                decision_at=decision_at,
                feature_available_at=feat_avail_at,
                target_start=target_start,
                target_end=target_end,
                target_observed_at=target_obs_at,
                horizon_days=horizon_days,
                stream_id=price_stream_id,
                source_dataset_id=ds_id,
                source_class=source_class,
                features=features,
                feature_statuses=f_statuses,
                feature_lineage=lineage,
                arm_readiness=arm_readiness,
                target_value=target_value,
                target_status=target_status,
            )
        )
    return rows


def purged_comparative_split(
    rows: Sequence[ComparativeRow],
    *,
    train_cutoff_ms: int,
    embargo_days: int | None = None,
) -> tuple[list[ComparativeRow], list[ComparativeRow], list[ComparativeRow]]:
    """Horizon-aware chronological split purging overlapping labels and immature targets."""
    if not rows:
        return [], [], []
    for r in rows:
        _validate_causal_comparative_row(r)
    horizon = max(r.horizon_days for r in rows)
    emb_days = horizon if embargo_days is None else embargo_days
    if emb_days < 0:
        raise ValueError("embargo_days must be non-negative")
    eval_start_ms = train_cutoff_ms + emb_days * DAY_MS

    train: list[ComparativeRow] = []
    purged: list[ComparativeRow] = []
    eval_rows: list[ComparativeRow] = []
    for r in rows:
        if r.decision_at <= train_cutoff_ms:
            if (
                r.target_value is not None
                and r.target_end <= train_cutoff_ms
                and r.target_observed_at is not None
                and r.target_observed_at <= train_cutoff_ms
            ):
                train.append(r)
            else:
                purged.append(r)
        elif r.decision_at >= eval_start_ms:
            eval_rows.append(r)
        else:
            purged.append(r)
    return train, purged, eval_rows


class ComparativeArmModel:
    """Deterministic linear/ridge model for Arms A, B, C, or D with train-only standardization."""

    def __init__(
        self,
        arm_id: str,
        *,
        include_term_structure: bool = True,
        ridge_alpha: float = 1e-4,
        forecast_floor: float = DEFAULT_FORECAST_FLOOR,
    ):
        self.arm_id = arm_id
        self.include_term_structure = bool(include_term_structure)
        self.feature_names = arm_feature_list(arm_id, include_term_structure=include_term_structure)
        if arm_id == ARM_A and not set(self.feature_names) <= ALLOWED_PRICE_ONLY_FEATURES:
            raise ValueError("Arm A violated strict price-only whitelist")
        self.ridge_alpha = float(ridge_alpha)
        self.forecast_floor = float(forecast_floor)
        self.fitted = False
        self.horizon_days: int | None = None
        self.stream_id: str | None = None
        self.source_class: str | None = None
        self.n_train_rows: int = 0
        self.train_cutoff_ms: int | None = None
        self.feature_means: dict[str, float] = {}
        self.feature_stds: dict[str, float] = {}
        self.coefficients: dict[str, float] = {}

    def feature_set_fingerprint(self) -> str:
        return hashlib.sha256(canonical({"arm_id": self.arm_id, "features": list(self.feature_names)})).hexdigest()

    def model_fingerprint(self) -> str:
        d = self.to_dict()
        d.pop("model_fingerprint", None)
        return hashlib.sha256(canonical(d)).hexdigest()

    def fit(self, train_rows: Sequence[ComparativeRow]) -> "ComparativeArmModel":
        for r in train_rows:
            _validate_causal_comparative_row(r)
        valid = [
            r for r in train_rows
            if r.target_value is not None
            and math.isfinite(r.target_value)
            and r.target_value > 0.0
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
            var = sum((v - mu) ** 2 for v in col) / float(n)
            sd = math.sqrt(var)
            means[k] = mu
            stds[k] = sd if sd > 1e-15 else 1.0

        x_std = [
            [(float(r.features[k]) - means[k]) / stds[k] for k in self.feature_names]
            for r in valid
        ]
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
        self.horizon_days = valid[0].horizon_days
        self.stream_id = valid[0].stream_id
        self.source_class = valid[0].source_class
        self.train_cutoff_ms = max(r.target_observed_at for r in valid if r.target_observed_at is not None)
        self.fitted = True
        return self

    def predict_row(self, row: ComparativeRow) -> ForecastPrediction:
        if not self.fitted:
            raise RuntimeError(f"{self.arm_id} must be fitted before predict")
        _validate_causal_comparative_row(row)
        arm_st = row.arm_readiness.get(self.arm_id, FEATURE_NOT_READY_INSUFFICIENT_HISTORY)
        if arm_st != FEATURE_READY or any(row.features.get(k) is None for k in self.feature_names):
            return ForecastPrediction(self.arm_id, row.decision_at, row.horizon_days, row.stream_id, None, None, arm_st)
        raw = self.coefficients["intercept"] + sum(
            self.coefficients[k] * ((float(row.features[k]) - self.feature_means[k]) / self.feature_stds[k])
            for k in self.feature_names
        )
        pred = max(raw, self.forecast_floor)
        return ForecastPrediction(
            self.arm_id, row.decision_at, row.horizon_days, row.stream_id,
            raw, pred, FEATURE_READY, clamped=(pred != raw),
        )

    def predict(self, rows: Sequence[ComparativeRow]) -> list[ForecastPrediction]:
        return [self.predict_row(r) for r in rows]

    def to_dict(self) -> dict[str, Any]:
        d = {
            "arm_id": self.arm_id,
            "include_term_structure": self.include_term_structure,
            "feature_names": list(self.feature_names),
            "feature_set_fingerprint": self.feature_set_fingerprint(),
            "ridge_alpha": self.ridge_alpha,
            "forecast_floor": self.forecast_floor,
            "fitted": self.fitted,
            "horizon_days": self.horizon_days,
            "stream_id": self.stream_id,
            "source_class": self.source_class,
            "n_train_rows": self.n_train_rows,
            "train_cutoff_ms": self.train_cutoff_ms,
            "feature_means": dict(self.feature_means),
            "feature_stds": dict(self.feature_stds),
            "coefficients": dict(self.coefficients),
        }
        d["model_fingerprint"] = hashlib.sha256(canonical(d)).hexdigest()
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ComparativeArmModel":
        m = cls(
            data["arm_id"],
            include_term_structure=bool(data["include_term_structure"]),
            ridge_alpha=float(data["ridge_alpha"]),
            forecast_floor=float(data["forecast_floor"]),
        )
        m.fitted = bool(data["fitted"])
        m.horizon_days = data.get("horizon_days")
        m.stream_id = data.get("stream_id")
        m.source_class = data.get("source_class")
        m.n_train_rows = int(data["n_train_rows"])
        m.train_cutoff_ms = data.get("train_cutoff_ms")
        m.feature_means = {k: float(v) for k, v in data["feature_means"].items()}
        m.feature_stds = {k: float(v) for k, v in data["feature_stds"].items()}
        m.coefficients = {k: float(v) for k, v in data["coefficients"].items()}
        return m


@dataclass(frozen=True)
class PairedComparisonResult:
    contrast_id: str
    base_arm: str
    aug_arm: str
    horizon_days: int | None
    source_class: str | None
    matched_count: int
    total_requested_count: int
    dropped_base_only_count: int
    dropped_aug_only_count: int
    sample_selection_difference_reported: bool
    base_qlike: float | None
    aug_qlike: float | None
    qlike_mean_diff: float | None  # mean(base - aug); positive = aug lower loss (descriptive only)
    qlike_rel_improvement_pct: float | None
    base_mse: float | None
    aug_mse: float | None
    mse_rel_improvement_pct: float | None
    base_mae: float | None
    aug_mae: float | None
    mae_rel_improvement_pct: float | None
    forecast_floor: float
    confirmatory_test_executed: bool
    auto_promoted: bool
    paired_series: tuple[dict[str, Any], ...]

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["paired_series"] = list(self.paired_series)
        return d


def compare_arms_paired(
    rows: Sequence[ComparativeRow],
    base_preds: Sequence[ForecastPrediction],
    aug_preds: Sequence[ForecastPrediction],
    *,
    contrast_id: str,
    forecast_floor: float = DEFAULT_FORECAST_FLOOR,
    require_identical_sample: bool = True,
) -> PairedComparisonResult:
    """Strictly paired evaluation on matched decision timestamps, targets, and coverage eligibility.

    - If `require_identical_sample=True`, raises ValueError whenever `base_preds` and `aug_preds`
      do not have identical READY eligibility sets (rejecting silent apples-to-oranges comparisons).
    - Never executes confirmatory p-values and never auto-promotes a model (`auto_promoted=False`).
    """
    if not (len(rows) == len(base_preds) == len(aug_preds)):
        raise ValueError("rows, base_preds, and aug_preds must have identical length")
    if not rows:
        raise ValueError("Cannot compare arms on empty row sequence")

    base_arm = base_preds[0].model_id
    aug_arm = aug_preds[0].model_id
    horizon = rows[0].horizon_days
    source_class = rows[0].source_class

    base_ready_ts: set[int] = set()
    aug_ready_ts: set[int] = set()
    for r, bp, ap in zip(rows, base_preds, aug_preds):
        _validate_causal_comparative_row(r)
        if not (r.decision_at == bp.decision_at == ap.decision_at):
            raise ValueError("Misaligned decision_at across rows, base_preds, and aug_preds")
        if r.target_value is None or not math.isfinite(r.target_value) or r.target_value <= 0.0:
            continue
        if bp.status == FEATURE_READY and bp.prediction is not None:
            base_ready_ts.add(r.decision_at)
        if ap.status == FEATURE_READY and ap.prediction is not None:
            aug_ready_ts.add(r.decision_at)

    base_only = sorted(base_ready_ts - aug_ready_ts)
    aug_only = sorted(aug_ready_ts - base_ready_ts)
    if require_identical_sample and (base_only or aug_only):
        raise ValueError(
            f"Sample mismatch between {base_arm} and {aug_arm}: "
            f"{len(base_only)} base-only ready timestamps, {len(aug_only)} aug-only ready timestamps"
        )

    matched_ts = base_ready_ts & aug_ready_ts
    paired_series: list[dict[str, Any]] = []
    b_ql, a_ql, b_mse, a_mse, b_mae, a_mae = [], [], [], [], [], []

    for r, bp, ap in zip(rows, base_preds, aug_preds):
        if r.decision_at not in matched_ts:
            continue
        y = float(r.target_value)
        yb = float(bp.prediction)
        ya = float(ap.prediction)
        ql_b = qlike_loss(y, yb, forecast_floor=forecast_floor)
        ql_a = qlike_loss(y, ya, forecast_floor=forecast_floor)
        mse_b = (yb - y) ** 2
        mse_a = (ya - y) ** 2
        mae_b = abs(yb - y)
        mae_a = abs(ya - y)
        b_ql.append(ql_b)
        a_ql.append(ql_a)
        b_mse.append(mse_b)
        a_mse.append(mse_a)
        b_mae.append(mae_b)
        a_mae.append(mae_a)
        paired_series.append({
            "decision_at": r.decision_at,
            "decision_at_utc": stamp(r.decision_at),
            "target_value": y,
            "base_prediction": yb,
            "aug_prediction": ya,
            "base_qlike": ql_b,
            "aug_qlike": ql_a,
            "qlike_diff": ql_b - ql_a,
            "mse_diff": mse_b - mse_a,
            "mae_diff": mae_b - mae_a,
        })

    n = len(paired_series)
    if n == 0:
        return PairedComparisonResult(
            contrast_id=contrast_id, base_arm=base_arm, aug_arm=aug_arm,
            horizon_days=horizon, source_class=source_class,
            matched_count=0, total_requested_count=len(rows),
            dropped_base_only_count=len(base_only), dropped_aug_only_count=len(aug_only),
            sample_selection_difference_reported=True,
            base_qlike=None, aug_qlike=None, qlike_mean_diff=None, qlike_rel_improvement_pct=None,
            base_mse=None, aug_mse=None, mse_rel_improvement_pct=None,
            base_mae=None, aug_mae=None, mae_rel_improvement_pct=None,
            forecast_floor=float(forecast_floor),
            confirmatory_test_executed=False, auto_promoted=False,
            paired_series=(),
        )

    mb_ql = sum(b_ql) / n
    ma_ql = sum(a_ql) / n
    mb_mse = sum(b_mse) / n
    ma_mse = sum(a_mse) / n
    mb_mae = sum(b_mae) / n
    ma_mae = sum(a_mae) / n

    def _rel(base_v: float, aug_v: float) -> float | None:
        return (100.0 * (base_v - aug_v) / base_v) if base_v > 0.0 else None

    return PairedComparisonResult(
        contrast_id=contrast_id, base_arm=base_arm, aug_arm=aug_arm,
        horizon_days=horizon, source_class=source_class,
        matched_count=n, total_requested_count=len(rows),
        dropped_base_only_count=len(base_only), dropped_aug_only_count=len(aug_only),
        sample_selection_difference_reported=True,
        base_qlike=mb_ql, aug_qlike=ma_ql,
        qlike_mean_diff=mb_ql - ma_ql,
        qlike_rel_improvement_pct=_rel(mb_ql, ma_ql),
        base_mse=mb_mse, aug_mse=ma_mse, mse_rel_improvement_pct=_rel(mb_mse, ma_mse),
        base_mae=mb_mae, aug_mae=ma_mae, mae_rel_improvement_pct=_rel(mb_mae, ma_mae),
        forecast_floor=float(forecast_floor),
        confirmatory_test_executed=False, auto_promoted=False,
        paired_series=tuple(paired_series),
    )


def run_expanding_dev_folds(
    rows: Sequence[ComparativeRow],
    *,
    fold_cutoffs_ms: Sequence[int],
    embargo_days: int | None = None,
    include_term_structure: bool = True,
    ridge_alpha: float = 1e-4,
    require_identical_sample: bool = True,
) -> dict[str, Any]:
    """Run expanding purged chronological DEV folds across all 4 arms with zero OOS auto-promotion."""
    if not fold_cutoffs_ms:
        raise ValueError("fold_cutoffs_ms must contain at least one cutoff timestamp")
    ordered_cutoffs = sorted(fold_cutoffs_ms)
    horizon = rows[0].horizon_days if rows else 1
    emb = horizon if embargo_days is None else embargo_days

    fold_reports: list[dict[str, Any]] = []
    pooled_rows: list[ComparativeRow] = []
    pooled_preds: dict[str, list[ForecastPrediction]] = {arm: [] for arm in COMPARISON_ARMS}

    for idx, cutoff in enumerate(ordered_cutoffs):
        next_cutoff = ordered_cutoffs[idx + 1] if idx + 1 < len(ordered_cutoffs) else None
        train, purged, ev_all = purged_comparative_split(rows, train_cutoff_ms=cutoff, embargo_days=emb)
        ev = [r for r in ev_all if (next_cutoff is None or r.decision_at <= next_cutoff)]
        if not ev:
            continue

        arm_models: dict[str, ComparativeArmModel] = {}
        arm_preds: dict[str, list[ForecastPrediction]] = {}
        for arm in COMPARISON_ARMS:
            model = ComparativeArmModel(
                arm, include_term_structure=include_term_structure, ridge_alpha=ridge_alpha
            ).fit(train)
            arm_models[arm] = model
            arm_preds[arm] = model.predict(ev)

        pooled_rows.extend(ev)
        for arm in COMPARISON_ARMS:
            pooled_preds[arm].extend(arm_preds[arm])

        fold_contrasts = {}
        for cid, b_arm, a_arm, _ in PRESPECIFIED_CONTRASTS:
            floor = max(arm_models[b_arm].forecast_floor, arm_models[a_arm].forecast_floor)
            res = compare_arms_paired(
                ev, arm_preds[b_arm], arm_preds[a_arm],
                contrast_id=cid, forecast_floor=floor,
                require_identical_sample=require_identical_sample,
            )
            fold_contrasts[cid] = res.to_dict()

        fold_reports.append({
            "fold_index": idx,
            "train_cutoff_ms": cutoff,
            "train_cutoff_utc": stamp(cutoff),
            "n_train_rows": len(train),
            "n_purged_rows": len(purged),
            "n_eval_rows": len(ev),
            "model_fingerprints": {arm: m.model_fingerprint() for arm, m in arm_models.items()},
            "feature_set_fingerprints": {arm: m.feature_set_fingerprint() for arm, m in arm_models.items()},
            "contrasts": fold_contrasts,
        })

    pooled_contrasts = {}
    if pooled_rows:
        for cid, b_arm, a_arm, _ in PRESPECIFIED_CONTRASTS:
            res = compare_arms_paired(
                pooled_rows, pooled_preds[b_arm], pooled_preds[a_arm],
                contrast_id=cid, require_identical_sample=require_identical_sample,
            )
            pooled_contrasts[cid] = res.to_dict()

    return {
        "contract": N4ResearchContract(
            primary_horizon_days=horizon,
            include_term_structure=include_term_structure,
        ).to_dict(),
        "source_class": rows[0].source_class if rows else None,
        "confirmatory_tests_executed": False,
        "auto_promoted_arm": None,  # Hard invariant: never auto-promote from retrospective metrics
        "fold_count": len(fold_reports),
        "folds": fold_reports,
        "pooled_contrasts": pooled_contrasts,
    }


def export_comparison_artifacts(
    result: dict[str, Any],
    output_dir: Path | str,
    *,
    forbidden_evidence_roots: Sequence[Path | str] = (),
) -> dict[str, Any]:
    """Export predictions, loss differentials, and fingerprints strictly outside evidence roots."""
    out = Path(output_dir).resolve()
    for root in forbidden_evidence_roots:
        ev = Path(root).resolve()
        if out == ev or ev in out.parents:
            raise ValueError("Comparison exports must be written outside raw evidence roots")
    out.mkdir(parents=True, exist_ok=True)

    summary_path = out / "n4_comparison_summary.json"
    summary_bytes = (json.dumps(result, indent=2, sort_keys=True) + "\n").encode("utf-8")
    summary_path.write_bytes(summary_bytes)

    diffs_path = out / "n4_paired_loss_differentials.jsonl"
    diff_lines: list[bytes] = []
    for cid, cdata in sorted(result.get("pooled_contrasts", {}).items()):
        for item in cdata.get("paired_series", []):
            rec = {"contrast_id": cid, "base_arm": cdata["base_arm"], "aug_arm": cdata["aug_arm"], **item}
            diff_lines.append(canonical(rec) + b"\n")
    diff_bytes = b"".join(diff_lines)
    diffs_path.write_bytes(diff_bytes)

    meta = {
        "summary_path": str(summary_path),
        "summary_sha256": hashlib.sha256(summary_bytes).hexdigest(),
        "differentials_path": str(diffs_path),
        "differentials_sha256": hashlib.sha256(diff_bytes).hexdigest(),
        "differential_row_count": len(diff_lines),
        "source_class": result.get("source_class"),
        "confirmatory_tests_executed": False,
        "auto_promoted_arm": None,
    }
    (out / "export_manifest.json").write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return meta
