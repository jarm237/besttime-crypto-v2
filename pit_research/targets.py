"""Daily UTC forecast panel builder, target maturity, and horizon-aware purging (N3).

Hard invariants:
- Reuses pit_research PITDataset as-of semantics (observed_at <= decision_at).
- Uses 24/7 cryptocurrency calendar lookbacks: strictly 1, 7, and 30 calendar days.
- Never bridges missing 5m bars, never zero-fills or forward-fills.
- Keeps Spot (`spot_kline_5m`) and Perp (`um_kline_5m`) strictly separate.
- Keeps NATIVE_PIT, HISTORICAL_NON_NATIVE_PIT_DEV, and SYNTHETIC_FIXTURE provenance distinct.
- Enforces strict target maturity and horizon-aware overlap purging for 1d and 3d targets.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math
from typing import Any, Iterable

from pit_collector.config import stamp
from .dataset import FIVE_MIN_MS, ObservationRecord, PITDataset
from .features import (
    FEATURE_NOT_READY_COVERAGE_GAP,
    FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
    FEATURE_READY,
)

DAY_MS = 86_400_000
BARS_PER_DAY = 288  # 24h * 12 five-minute bars/hour
SUPPORTED_HORIZON_DAYS = (1, 3)
HAR_LOOKBACK_DAYS = (1, 7, 30)  # 24/7 crypto calendar days (never 1/5/22 equity days)

PROVENANCE_NATIVE_PIT = "NATIVE_PIT"
PROVENANCE_HISTORICAL_DEV = "HISTORICAL_NON_NATIVE_PIT_DEV"
PROVENANCE_SYNTHETIC = "SYNTHETIC_FIXTURE"

STATUS_TARGET_NOT_MATURE = "TARGET_NOT_MATURE"
STATUS_TARGET_COVERAGE_GAP = "TARGET_COVERAGE_GAP"


@dataclass(frozen=True)
class DailyRealizedMetrics:
    """Single UTC calendar day [day_start_ms, day_end_ms] realized variation summary."""
    day_start_ms: int
    day_end_ms: int
    rv: float
    rs_pos: float
    rs_neg: float
    bv: float
    c_var: float
    j_var: float
    rq: float
    sqrt_rq: float
    max_observed_at: int
    bar_count: int


@dataclass(frozen=True)
class ForecastRow:
    decision_at: int
    feature_available_at: int | None
    target_start: int
    target_end: int
    target_observed_at: int | None
    horizon_days: int
    stream_id: str
    source_dataset_id: str
    source_provenance: str
    feature_lineage: dict[str, Any]
    coverage_status: str
    feature_statuses: dict[str, str]
    features: dict[str, float | None]
    target_value: float | None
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


def compute_daily_realized_metrics(
    bars_by_open: dict[int, ObservationRecord],
    day_start_ms: int,
    *,
    earliest_open_ms: int | None = None,
) -> tuple[DailyRealizedMetrics | None, str, str]:
    """Compute exact 1-day realized variation measures over 288 contiguous 5m returns.

    Returns (metrics, status, detail).
    Requires 289 contiguous finalized 5m bars:
      anchor close at [day_start_ms - 5m] plus all 288 bars in [day_start_ms .. day_start_ms + 24h - 5m].
    """
    if not bars_by_open:
        return None, FEATURE_NOT_READY_INSUFFICIENT_HISTORY, "no finalized 5m bars observed"

    earliest = earliest_open_ms if earliest_open_ms is not None else min(bars_by_open.keys())
    first_needed = day_start_ms - FIVE_MIN_MS
    last_needed = day_start_ms + (BARS_PER_DAY - 1) * FIVE_MIN_MS
    day_end_ms = day_start_ms + DAY_MS - 1

    if earliest > first_needed:
        return (
            None,
            FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
            f"history starts at {stamp(earliest)}, need {stamp(first_needed)}",
        )

    grid = [first_needed + i * FIVE_MIN_MS for i in range(BARS_PER_DAY + 1)]
    missing = [t for t in grid if t not in bars_by_open]
    if missing:
        return (
            None,
            FEATURE_NOT_READY_COVERAGE_GAP,
            f"{len(missing)} missing 5m bars in [{stamp(missing[0])}..{stamp(missing[-1])}]",
        )

    closes: list[float] = []
    max_obs = 0
    for t in grid:
        rec = bars_by_open[t]
        c = rec.values.get("close")
        if c is None or not math.isfinite(float(c)) or float(c) <= 0.0:
            return None, FEATURE_NOT_READY_COVERAGE_GAP, f"invalid close price at {stamp(t)}"
        closes.append(float(c))
        if rec.observed_at > max_obs:
            max_obs = rec.observed_at

    returns = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
    n = len(returns)  # 288
    rv = sum(r * r for r in returns)
    rs_pos = sum(r * r for r in returns if r > 0.0)
    rs_neg = sum(r * r for r in returns if r < 0.0)
    bv = (math.pi / 2.0) * (n / (n - 1)) * sum(abs(returns[i]) * abs(returns[i - 1]) for i in range(1, n))
    j_var = max(rv - bv, 0.0)
    c_var = rv - j_var  # == min(rv, bv) >= 0; exact additive decomposition c_var + j_var == rv
    rq = (n / 3.0) * sum((r ** 4) for r in returns)
    sqrt_rq = math.sqrt(max(rq, 0.0))

    return (
        DailyRealizedMetrics(
            day_start_ms=day_start_ms,
            day_end_ms=day_end_ms,
            rv=rv,
            rs_pos=rs_pos,
            rs_neg=rs_neg,
            bv=bv,
            c_var=c_var,
            j_var=j_var,
            rq=rq,
            sqrt_rq=sqrt_rq,
            max_observed_at=max_obs,
            bar_count=BARS_PER_DAY,
        ),
        FEATURE_READY,
        "",
    )


def _bars_as_of(
    dataset: PITDataset,
    stream_id: str,
    cutoff_ms: int,
    *,
    native_only: bool,
    source_provenance: str,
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
    if source_provenance == PROVENANCE_NATIVE_PIT:
        recs = [r for r in recs if r.is_native]
    elif source_provenance == PROVENANCE_HISTORICAL_DEV:
        recs = [r for r in recs if r.capture_origin == "BACKFILLED"]
    elif native_only:
        recs = [r for r in recs if r.is_native]
    out: dict[int, ObservationRecord] = {}
    for r in recs:
        ot = r.values.get("open_time_ms")
        if type(ot) is int:
            out[ot] = r
    return out


def _aggregate_lookback_days(
    bars_by_open: dict[int, ObservationRecord],
    anchor_day_start_ms: int,
    lookback_days: int,
    *,
    earliest_open_ms: int | None = None,
    day_cache: dict[int, tuple[DailyRealizedMetrics | None, str, str]] | None = None,
) -> tuple[list[DailyRealizedMetrics] | None, str, str]:
    """Require `lookback_days` contiguous complete UTC calendar days ending at `anchor_day_start_ms`."""
    days: list[DailyRealizedMetrics] = []
    saw_gap = False
    saw_insuff = False
    reasons: list[str] = []
    for k in range(lookback_days - 1, -1, -1):
        d_start = anchor_day_start_ms - k * DAY_MS
        if day_cache is not None and d_start in day_cache:
            m, st, det = day_cache[d_start]
        else:
            m, st, det = compute_daily_realized_metrics(
                bars_by_open, d_start, earliest_open_ms=earliest_open_ms
            )
            if day_cache is not None:
                day_cache[d_start] = (m, st, det)
        if st != FEATURE_READY or m is None:
            if st == FEATURE_NOT_READY_COVERAGE_GAP:
                saw_gap = True
            else:
                saw_insuff = True
            reasons.append(f"{stamp(d_start)}:{det}")
        else:
            days.append(m)
    if saw_insuff:
        return None, FEATURE_NOT_READY_INSUFFICIENT_HISTORY, reasons[0]
    if saw_gap:
        return None, FEATURE_NOT_READY_COVERAGE_GAP, reasons[0]
    return days, FEATURE_READY, ""


def build_forecast_panel(
    dataset: PITDataset,
    *,
    stream_id: str,
    decision_times_ms: Iterable[int],
    horizon_days: int = 1,
    evaluation_as_of_ms: int | None = None,
    source_dataset_id: str | None = None,
    source_provenance: str = PROVENANCE_NATIVE_PIT,
    native_only: bool = True,
    enforce_causal_target_start: bool = False,
) -> list[ForecastRow]:
    """Build strictly causal daily UTC forecast panel for next-1d or next-3d realized variance.

    - Features at `decision_at` use ONLY bars with `observed_at <= decision_at`.
    - Target `(target_start, target_end]` is populated ONLY if all `horizon_days` future
      days are complete AND observed at or before `evaluation_as_of_ms`
      (if `evaluation_as_of_ms` is None, uses latest available observation in `dataset`).
    - When `enforce_causal_target_start=False` (legacy N3 calendar-day mode), `target_start`
      snaps to UTC midnight `(decision_at // DAY_MS) * DAY_MS`.
    - When `enforce_causal_target_start=True` (N4/N5 strictly causal mode, e.g. `decision_at=00:05:00Z`),
      `target_start` aligns to the 5m grid AT or AFTER `decision_at` so `target_start >= decision_at`
      while trailing HAR features remain completed UTC calendar days ending at `UTC midnight <= decision_at`.
    """
    if stream_id not in ("spot_kline_5m", "um_kline_5m"):
        raise ValueError(f"Unsupported price-only kline stream_id: {stream_id}")
    if horizon_days not in SUPPORTED_HORIZON_DAYS:
        raise ValueError(f"horizon_days must be in {SUPPORTED_HORIZON_DAYS}, got {horizon_days}")
    if source_provenance not in (PROVENANCE_NATIVE_PIT, PROVENANCE_HISTORICAL_DEV, PROVENANCE_SYNTHETIC):
        raise ValueError(f"Invalid source_provenance: {source_provenance}")
    if source_provenance == PROVENANCE_NATIVE_PIT and not native_only:
        raise ValueError("NATIVE_PIT provenance requires native_only=True; backfill cannot be relabeled native")
    if source_provenance == PROVENANCE_HISTORICAL_DEV and native_only:
        raise ValueError("HISTORICAL_NON_NATIVE_PIT_DEV provenance requires native_only=False")

    ds_id = source_dataset_id or dataset.evidence_root.name

    # Pre-filter eligible finalized records once for O(N) monotonic as-of sweep.
    eligible_stream_recs: list[ObservationRecord] = []
    for r in dataset.records:
        if r.stream_id != stream_id or not r.is_success or not r.is_finalized:
            continue
        if "DUPLICATE_OBSERVATION" in r.data_quality_flags:
            continue
        if source_provenance == PROVENANCE_NATIVE_PIT and not r.is_native:
            continue
        if source_provenance == PROVENANCE_HISTORICAL_DEV and r.capture_origin != "BACKFILLED":
            continue
        if source_provenance == PROVENANCE_SYNTHETIC and native_only and not r.is_native:
            continue
        eligible_stream_recs.append(r)

    if evaluation_as_of_ms is None:
        eval_cutoff = max((r.observed_at for r in eligible_stream_recs), default=0)
    else:
        eval_cutoff = evaluation_as_of_ms

    # Sort eligible records once by (observed_at, capture_id) to match PITDataset.as_of semantics.
    eligible_stream_recs.sort(key=lambda r: (r.observed_at, r.capture_id))

    # Build target pool strictly bounded by eval_cutoff.
    target_latest_by_key: dict[str, ObservationRecord] = {}
    for r in eligible_stream_recs:
        if r.observed_at > eval_cutoff:
            break
        prev = target_latest_by_key.get(r.observation_key)
        if prev is None or (r.observed_at, r.capture_id) >= (prev.observed_at, prev.capture_id):
            target_latest_by_key[r.observation_key] = r
    target_bars_pool: dict[int, ObservationRecord] = {}
    for r in target_latest_by_key.values():
        ot = r.values.get("open_time_ms")
        if type(ot) is int:
            target_bars_pool[ot] = r
    earliest_target_open = min(target_bars_pool.keys()) if target_bars_pool else None
    last_target_bar_close = (max(target_bars_pool.keys()) + FIVE_MIN_MS - 1) if target_bars_pool else 0
    target_day_cache: dict[int, tuple[DailyRealizedMetrics | None, str, str]] = {}

    # Monotonic sweep state for strictly causal feature bars (observed_at <= decision_at).
    feat_latest_by_key: dict[str, ObservationRecord] = {}
    feat_bars: dict[int, ObservationRecord] = {}
    earliest_feat_open: int | None = None
    feat_day_cache: dict[int, tuple[DailyRealizedMetrics | None, str, str]] = {}
    rec_idx = 0
    n_recs = len(eligible_stream_recs)

    rows: list[ForecastRow] = []
    for decision_at in sorted(decision_times_ms):
        utc_midnight = (decision_at // DAY_MS) * DAY_MS
        prev_day_start = utc_midnight - DAY_MS
        if enforce_causal_target_start:
            if decision_at % FIVE_MIN_MS == 0:
                target_start = decision_at
            else:
                target_start = ((decision_at // FIVE_MIN_MS) + 1) * FIVE_MIN_MS
            if target_start < decision_at:
                raise AssertionError("Causal boundary violated: target_start < decision_at")
            target_mode = "rolling_causal_from_decision_at"
        else:
            target_start = utc_midnight
            target_mode = "calendar_utc_day_legacy"
        target_end = target_start + horizon_days * DAY_MS - 1

        # Advance strictly causal feature pool up to observed_at <= decision_at
        while rec_idx < n_recs and eligible_stream_recs[rec_idx].observed_at <= decision_at:
            r = eligible_stream_recs[rec_idx]
            rec_idx += 1
            prev = feat_latest_by_key.get(r.observation_key)
            if prev is None or (r.observed_at, r.capture_id) >= (prev.observed_at, prev.capture_id):
                feat_latest_by_key[r.observation_key] = r
                ot = r.values.get("open_time_ms")
                if type(ot) is int:
                    feat_bars[ot] = r
                    if earliest_feat_open is None or ot < earliest_feat_open:
                        earliest_feat_open = ot
                        # Earlier history may flip prior INSUFFICIENT_HISTORY cache entries
                        feat_day_cache.clear()
                    else:
                        d_floor = (ot // DAY_MS) * DAY_MS
                        feat_day_cache.pop(d_floor, None)
                        if ot == d_floor + (BARS_PER_DAY - 1) * FIVE_MIN_MS:
                            feat_day_cache.pop(d_floor + DAY_MS, None)

        feature_statuses: dict[str, str] = {}
        features: dict[str, float | None] = {
            "rv_1d": None, "rv_7d": None, "rv_30d": None,
            "rs_pos_1d": None, "rs_neg_1d": None,
            "bv_1d": None,
            "c_1d": None, "c_7d": None, "c_30d": None,
            "j_1d": None, "j_7d": None, "j_30d": None,
            "rq_1d": None, "sqrt_rq_1d": None,
        }
        obs_times: list[int] = []
        lineage: dict[str, Any] = {
            "stream_id": stream_id,
            "lookback_calendar_days": list(HAR_LOOKBACK_DAYS),
            "target_mode": target_mode,
        }

        # 1-day components
        d1_list, st1, det1 = _aggregate_lookback_days(
            feat_bars, prev_day_start, 1, earliest_open_ms=earliest_feat_open, day_cache=feat_day_cache,
        )
        feature_statuses["1d"] = st1
        if st1 == FEATURE_READY and d1_list is not None:
            m1 = d1_list[0]
            features["rv_1d"] = m1.rv
            features["rs_pos_1d"] = m1.rs_pos
            features["rs_neg_1d"] = m1.rs_neg
            features["bv_1d"] = m1.bv
            features["c_1d"] = m1.c_var
            features["j_1d"] = m1.j_var
            features["rq_1d"] = m1.rq
            features["sqrt_rq_1d"] = m1.sqrt_rq
            obs_times.append(m1.max_observed_at)
            lineage["window_1d"] = [stamp(m1.day_start_ms), stamp(m1.day_end_ms)]
        else:
            lineage["window_1d_reason"] = det1

        # 7-day components (24/7 calendar days)
        d7_list, st7, det7 = _aggregate_lookback_days(
            feat_bars, prev_day_start, 7, earliest_open_ms=earliest_feat_open, day_cache=feat_day_cache,
        )
        feature_statuses["7d"] = st7
        if st7 == FEATURE_READY and d7_list is not None:
            features["rv_7d"] = sum(m.rv for m in d7_list) / 7.0
            features["c_7d"] = sum(m.c_var for m in d7_list) / 7.0
            features["j_7d"] = sum(m.j_var for m in d7_list) / 7.0
            obs_times.append(max(m.max_observed_at for m in d7_list))
            lineage["window_7d"] = [stamp(d7_list[0].day_start_ms), stamp(d7_list[-1].day_end_ms)]
        else:
            lineage["window_7d_reason"] = det7

        # 30-day components (24/7 calendar days)
        d30_list, st30, det30 = _aggregate_lookback_days(
            feat_bars, prev_day_start, 30, earliest_open_ms=earliest_feat_open, day_cache=feat_day_cache,
        )
        feature_statuses["30d"] = st30
        if st30 == FEATURE_READY and d30_list is not None:
            features["rv_30d"] = sum(m.rv for m in d30_list) / 30.0
            features["c_30d"] = sum(m.c_var for m in d30_list) / 30.0
            features["j_30d"] = sum(m.j_var for m in d30_list) / 30.0
            obs_times.append(max(m.max_observed_at for m in d30_list))
            lineage["window_30d"] = [stamp(d30_list[0].day_start_ms), stamp(d30_list[-1].day_end_ms)]
        else:
            lineage["window_30d_reason"] = det30

        feat_avail_at = max(obs_times) if obs_times else None
        if feat_avail_at is not None and feat_avail_at > decision_at:
            raise AssertionError("PIT violation: feature_available_at exceeded decision_at")

        # Target computation with strict maturity & completeness check
        target_value: float | None = None
        target_obs_at: int | None = None
        target_status = FEATURE_READY

        if eval_cutoff <= target_end:
            target_status = STATUS_TARGET_NOT_MATURE
        else:
            t_days: list[DailyRealizedMetrics] = []
            for h in range(horizon_days):
                t_day_start = target_start + h * DAY_MS
                if t_day_start in target_day_cache:
                    tm, tst, tdet = target_day_cache[t_day_start]
                else:
                    tm, tst, tdet = compute_daily_realized_metrics(
                        target_bars_pool, t_day_start, earliest_open_ms=earliest_target_open,
                    )
                    target_day_cache[t_day_start] = (tm, tst, tdet)
                if tst != FEATURE_READY or tm is None:
                    if last_target_bar_close < target_end:
                        target_status = STATUS_TARGET_NOT_MATURE
                    else:
                        target_status = STATUS_TARGET_COVERAGE_GAP
                    lineage["target_reason"] = tdet
                    t_days = []
                    break
                t_days.append(tm)
            if t_days:
                target_obs_at = max(m.max_observed_at for m in t_days)
                if target_obs_at > eval_cutoff:
                    target_status = STATUS_TARGET_NOT_MATURE
                    target_obs_at = None
                else:
                    target_value = sum(m.rv for m in t_days) / float(horizon_days)

        # Overall row coverage_status
        if target_status != FEATURE_READY:
            overall = target_status
        elif st30 == FEATURE_READY and st7 == FEATURE_READY and st1 == FEATURE_READY:
            overall = FEATURE_READY
        elif FEATURE_NOT_READY_COVERAGE_GAP in (st1, st7, st30):
            overall = FEATURE_NOT_READY_COVERAGE_GAP
        else:
            overall = FEATURE_NOT_READY_INSUFFICIENT_HISTORY

        rows.append(
            ForecastRow(
                decision_at=decision_at,
                feature_available_at=feat_avail_at,
                target_start=target_start,
                target_end=target_end,
                target_observed_at=target_obs_at,
                horizon_days=horizon_days,
                stream_id=stream_id,
                source_dataset_id=ds_id,
                source_provenance=source_provenance,
                feature_lineage=lineage,
                coverage_status=overall,
                feature_statuses=feature_statuses,
                features=features,
                target_value=target_value,
            )
        )
    return rows


def purged_chronological_split(
    rows: list[ForecastRow],
    *,
    train_cutoff_ms: int,
    embargo_days: int | None = None,
) -> tuple[list[ForecastRow], list[ForecastRow], list[ForecastRow]]:
    """Horizon-aware purged chronological split returning (train_rows, purged_rows, eval_rows).

    - Training rows must satisfy:
        * decision_at <= train_cutoff_ms
        * target_end <= train_cutoff_ms  (purges overlapping 3d labels crossing cutoff!)
        * target_observed_at is not None and target_observed_at <= train_cutoff_ms
    - Eval rows must satisfy:
        * decision_at >= train_cutoff_ms + embargo_days * DAY_MS
    - Rows falling between cutoff / overlap purge / embargo are returned in `purged_rows`.
    """
    if not rows:
        return [], [], []
    horizons = {r.horizon_days for r in rows}
    if len(horizons) != 1:
        raise ValueError("purged_chronological_split requires one homogeneous forecast horizon")
    horizon = next(iter(horizons))
    emb_days = horizon if embargo_days is None else embargo_days
    if emb_days < 0:
        raise ValueError("embargo_days must be non-negative")
    eval_start_ms = train_cutoff_ms + emb_days * DAY_MS

    train: list[ForecastRow] = []
    purged: list[ForecastRow] = []
    eval_rows: list[ForecastRow] = []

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


def build_synthetic_5m_dataset(
    bars: list[tuple[int, float, int]],
    *,
    stream_id: str = "um_kline_5m",
    dataset_name: str = "synthetic_fixture",
    activation_ms: int | None = None,
    origin: str = "NATIVE_REALTIME",
) -> PITDataset:
    """Construct an in-memory PITDataset from (open_time_ms, close_price, observed_at_ms) tuples for fast deterministic tests."""
    from pathlib import Path

    source = "binance_spot" if stream_id == "spot_kline_5m" else "binance_um"
    recs: list[ObservationRecord] = []
    for idx, (open_ms, close_px, obs_ms) in enumerate(sorted(bars, key=lambda x: (x[2], x[0]))):
        close_ms = open_ms + FIVE_MIN_MS - 1
        flags: tuple[str, ...] = ("BACKFILLED_NOT_NATIVE_PIT",) if origin == "BACKFILLED" else ()
        recs.append(
            ObservationRecord(
                source=source,
                stream_id=stream_id,
                instrument="BTCUSDT",
                observation_key=f"{stream_id}:BTCUSDT:{open_ms}",
                exchange_event_time=close_ms,
                observed_at=obs_ms,
                capture_id=f"syn-{idx}",
                raw_payload_sha256="0" * 64,
                scheduled_slot_ms=open_ms + FIVE_MIN_MS,
                capture_status="SUCCESS",
                capture_origin=origin,
                first_seen_at=obs_ms,
                revision_number=0,
                schema_fingerprint="0" * 64,
                data_quality_flags=flags,
                semantic_payload_sha256="0" * 64,
                values={"open_time_ms": open_ms, "close_time_ms": close_ms, "close": float(close_px)},
            )
        )
    act = activation_ms if activation_ms is not None else (min(b[0] for b in bars) if bars else 0)
    return PITDataset(
        evidence_root=Path(dataset_name),
        activation_ms_by_stream={stream_id: act},
        config_sha256=None,
        records=tuple(recs),
    )
