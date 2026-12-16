"""P1-B / P1-C / P1-D: Historical Descriptive Risk Engine & Deterministic Scenario Geometry.

Pure, deterministic, stdlib-only computation engine (+ read-only local archive &
Native-PIT readers, plus self-contained inverse COIN-M accounting identities from
`pit_research.coinm_math`).

Governance & Hard Boundaries:
  - Strictly read-only: ZERO database writes, ZERO implicit network calls,
    ZERO HAR-RV forward outcome/performance table reads, ZERO v1 imports.
  - Descriptive historical risk + deterministic scenario geometry ONLY.
  - NO BUY/SELL/HOLD recommendations, NO calibrated win/stop-hit probabilities,
    NO 4H EWMA superiority claims, NO cross-instrument proxy substitution.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import io
import json
import math
from pathlib import Path
from typing import Any, Sequence
import zipfile

from .risk_contract import (
    AssessmentBlock,
    AssessmentScope,
    CostAssumptions,
    DependencyClass,
    HISTORICAL_REPLAY_CUTOFF_MS,
    HISTORICAL_REPLAY_CUTOFF_UTC,
    Horizon,
    HypotheticalPosition,
    InstrumentIdentity,
    InstrumentType,
    MarginModel,
    ObservationProvenance,
    OutputStatus,
    PositionSide,
    QuantifiedMetric,
    RiskProfileAssessment,
    RiskProfileRequest,
    SCHEMA_VERSION,
    SHOCK_GRID_FRACTIONS,
    ValueRole,
    clean_float,
    compute_assessment_id,
    format_utc_ms,
    parse_utc_iso_to_ms,
    require_finite,
)
from .coinm_math import (
    inverse_short_equity_btc,
    inverse_short_equity_to_notional,
    round_coinm_notional_usd,
)

FIVE_MIN_MS = 300_000
FOUR_H_MS = 4 * 3_600_000
DAY_MS = 86_400_000
FUNDING_HISTORICAL_PUB_LAG_MS = 60_000  # Conservative 60s post-settlement publication lag
HOURS_PER_YEAR = 365.0 * 24.0
QLIKE_FLOOR = 1e-10
EWMA_LAMBDA_1D = 0.94
EWMA_LAMBDA_4H = EWMA_LAMBDA_1D ** (4.0 / 24.0)
EWMA_MIN_WARMUP_4H_STEPS = 180  # 30 calendar days of 4H blocks
DEFAULT_MIN_NON_OVERLAPPING_EXCURSION_OBS = 20

# Strict authorization set for B3 fixed-lambda EWMA reference (from P0 audit)
EWMA_AUTHORIZED_INSTRUMENT = InstrumentIdentity(
    venue="binance_um",
    instrument_type=InstrumentType.USD_M_PERPETUAL.value,
    symbol="BTCUSDT",
)
EWMA_AUTHORIZED_HORIZONS: frozenset[str] = frozenset({Horizon.H24.value, Horizon.H72.value})


class InstrumentMismatchError(ValueError):
    """Raised when input market data does not match the requested InstrumentIdentity."""


class CausalBoundaryError(ValueError):
    """Raised when future, incomplete, or post-cutoff observations violate PIT rules."""


# ---------------------------------------------------------------------------
# Immutable Input Observation Containers
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class OhlcBar:
    """Single closed OHLC bar in epoch milliseconds."""

    open_time_ms: int
    close_time_ms: int
    open: float
    high: float
    low: float
    close: float

    def __post_init__(self) -> None:
        if self.close_time_ms < self.open_time_ms:
            raise ValueError("Bar close_time_ms must be >= open_time_ms")
        o = require_finite(self.open, "open")
        h = require_finite(self.high, "high")
        l = require_finite(self.low, "low")
        c = require_finite(self.close, "close")
        if l <= 0.0 or h < l or o < l or o > h or c < l or c > h:
            raise ValueError(f"Invalid OHLC bounds: O={o}, H={h}, L={l}, C={c}")


@dataclass(frozen=True)
class BarSeries:
    """Typed, provenance-tagged historical bar series bound to one InstrumentIdentity."""

    instrument: InstrumentIdentity
    bar_interval_ms: int
    bars: tuple[OhlcBar, ...]
    source_identity: str
    data_provenance: str
    publication_lag_ms: int = 0
    observed_at_utc: str | None = None
    # P3 Native-PIT: exact first response_received_ms for each bar.
    # None preserves P1 archive and synthetic input behavior unchanged.
    bar_available_at_ms: tuple[int, ...] | None = None

    def __post_init__(self) -> None:
        if self.bar_interval_ms <= 0:
            raise ValueError("bar_interval_ms must be > 0")
        if self.publication_lag_ms < 0:
            raise ValueError("publication_lag_ms must be >= 0")
        if self.bar_available_at_ms is not None:
            if len(self.bar_available_at_ms) != len(self.bars):
                raise ValueError("bar_available_at_ms must align with bars")
            for bar, available in zip(self.bars, self.bar_available_at_ms):
                if type(available) is not int or available < bar.close_time_ms:
                    raise ValueError("Bar cannot be available before close_time_ms")


@dataclass(frozen=True)
class FundingObservation:
    """Single historical or live settled/predicted funding observation."""

    instrument: InstrumentIdentity
    funding_time_ms: int
    available_at_ms: int
    funding_rate_per_8h: float
    funding_interval_hours: float
    source_identity: str
    data_provenance: str
    is_settled: bool = True

    def __post_init__(self) -> None:
        require_finite(self.funding_rate_per_8h, "funding_rate_per_8h")
        ih = require_finite(self.funding_interval_hours, "funding_interval_hours")
        if ih <= 0.0:
            raise ValueError("funding_interval_hours must be > 0")


@dataclass(frozen=True)
class DerivativesSnapshot:
    """Optional derivatives context bound strictly to one InstrumentIdentity."""

    instrument: InstrumentIdentity
    source_identity: str
    data_provenance: str
    observed_at_utc: str | None = None
    available_at_utc: str | None = None
    funding_observations: tuple[FundingObservation, ...] = ()
    mark_price: float | None = None
    index_price: float | None = None
    open_interest_base: float | None = None
    dvol_30d_pct: float | None = None
    is_stale: bool | None = None


# ---------------------------------------------------------------------------
# Internal Math Utilities
# ---------------------------------------------------------------------------


def _quantile_linear(sorted_vals: Sequence[float], q: float) -> float:
    n = len(sorted_vals)
    if n == 0:
        raise ValueError("Cannot compute quantile on empty sequence")
    pos = q * (n - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(sorted_vals[lo])
    return float(sorted_vals[lo] + (pos - lo) * (sorted_vals[hi] - sorted_vals[lo]))


def _metric(
    value: float | None,
    *,
    unit: str,
    horizon: str,
    coverage: str,
    value_role: ValueRole,
    status: OutputStatus = OutputStatus.VALID,
    caveats: tuple[str, ...] = (),
    digits: int = 6,
) -> dict[str, Any]:
    qm = QuantifiedMetric(
        value=clean_float(value, digits),
        unit=unit,
        horizon=horizon,
        coverage=coverage,
        value_role=value_role.value,
        status=status.value,
        caveats=caveats,
    )
    return {
        "value": qm.value,
        "unit": qm.unit,
        "horizon": qm.horizon,
        "coverage": qm.coverage,
        "value_role": qm.value_role,
        "status": qm.status,
        "caveats": list(qm.caveats),
    }


# ---------------------------------------------------------------------------
# Strict Causal Bar Validation & Health Check
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FilteredBarResult:
    bars: tuple[OhlcBar, ...]
    provenance: ObservationProvenance
    rejected_future_or_incomplete: int
    rejected_post_cutoff: int
    duplicate_bars_dropped: int
    expected_bar_count: int
    missing_bars: int
    last_close_price: float | None
    last_closed_bar_close_ms: int | None
    is_stale: bool | None


def validate_and_filter_bars(
    series: BarSeries,
    request: RiskProfileRequest,
    *,
    reject_on_future_bar: bool = False,
) -> FilteredBarResult:
    """Enforce instrument identity, closed-bar causality, replay cutoff, and staleness."""
    if not series.instrument.matches(request.instrument):
        raise InstrumentMismatchError(
            f"BarSeries instrument {series.instrument.canonical_key!r} does not match "
            f"requested instrument {request.instrument.canonical_key!r} — cross-instrument "
            "substitution is prohibited."
        )

    as_of_ms = request.as_of_ms
    pub_lag = series.publication_lag_ms
    native_available = (
        {id(b): at for b, at in zip(series.bars, series.bar_available_at_ms)}
        if series.bar_available_at_ms is not None else {}
    )
    seen_open: set[int] = set()
    kept: list[OhlcBar] = []
    rejected_future = 0
    rejected_cutoff = 0
    dup_dropped = 0

    for bar in sorted(series.bars, key=lambda b: b.open_time_ms):
        if request.historical_replay_mode and (
            bar.open_time_ms >= HISTORICAL_REPLAY_CUTOFF_MS
            or bar.close_time_ms >= HISTORICAL_REPLAY_CUTOFF_MS
        ):
            rejected_cutoff += 1
            if reject_on_future_bar:
                raise CausalBoundaryError(
                    f"Bar ending at {format_utc_ms(bar.close_time_ms)} violates historical "
                    f"replay cutoff {HISTORICAL_REPLAY_CUTOFF_UTC}"
                )
            continue

        # Strictly closed AND available at as_of_ms
        if (
            bar.open_time_ms >= as_of_ms
            or bar.close_time_ms >= as_of_ms
            or (bar.close_time_ms + pub_lag) > as_of_ms
            or native_available.get(id(bar), bar.close_time_ms + pub_lag) > as_of_ms
        ):
            rejected_future += 1
            if reject_on_future_bar:
                raise CausalBoundaryError(
                    f"Bar [{format_utc_ms(bar.open_time_ms)}, {format_utc_ms(bar.close_time_ms)}] "
                    f"is future or incomplete relative to as_of_utc={request.as_of_utc}"
                )
            continue

        if bar.open_time_ms in seen_open:
            dup_dropped += 1
            continue
        seen_open.add(bar.open_time_ms)
        kept.append(bar)

    if not kept:
        prov = ObservationProvenance(
            instrument=request.instrument,
            observed_at_utc=series.observed_at_utc,
            available_at_utc=None,
            source_identity=series.source_identity,
            data_provenance=series.data_provenance,
            last_closed_bar_utc=None,
            is_stale=True,
            coverage_ratio=0.0,
            missing_bars=None,
        )
        return FilteredBarResult(
            bars=(),
            provenance=prov,
            rejected_future_or_incomplete=rejected_future,
            rejected_post_cutoff=rejected_cutoff,
            duplicate_bars_dropped=dup_dropped,
            expected_bar_count=0,
            missing_bars=0,
            last_close_price=None,
            last_closed_bar_close_ms=None,
            is_stale=True,
        )

    first_ot = kept[0].open_time_ms
    last_bar = kept[-1]
    last_available_ms = native_available.get(
        id(last_bar), last_bar.close_time_ms + pub_lag
    )
    span_steps = ((last_bar.open_time_ms - first_ot) // series.bar_interval_ms) + 1
    missing = max(0, span_steps - len(kept))
    coverage = len(kept) / span_steps if span_steps > 0 else 0.0
    age_ms = as_of_ms - (last_bar.close_time_ms + pub_lag)
    is_stale = age_ms > (request.max_data_age_seconds * 1000)

    prov = ObservationProvenance(
        instrument=request.instrument,
        observed_at_utc=series.observed_at_utc or format_utc_ms(last_bar.close_time_ms),
        available_at_utc=format_utc_ms(last_available_ms),
        source_identity=series.source_identity,
        data_provenance=series.data_provenance,
        last_closed_bar_utc=format_utc_ms(last_bar.close_time_ms),
        is_stale=is_stale,
        coverage_ratio=round(coverage, 6),
        missing_bars=missing,
    )
    return FilteredBarResult(
        bars=tuple(kept),
        provenance=prov,
        rejected_future_or_incomplete=rejected_future,
        rejected_post_cutoff=rejected_cutoff,
        duplicate_bars_dropped=dup_dropped,
        expected_bar_count=span_steps,
        missing_bars=missing,
        last_close_price=last_bar.close,
        last_closed_bar_close_ms=last_bar.close_time_ms,
        is_stale=is_stale,
    )


# ---------------------------------------------------------------------------
# P1-B: Historical Descriptive Risk Engine (B1 RV, B2 Excursions, B3 EWMA)
# ---------------------------------------------------------------------------


def compute_window_excursions(
    p_start: float,
    window_bars: Sequence[OhlcBar],
) -> dict[str, float]:
    """Compute exact 4 descriptive excursion metrics for one closed window."""
    if p_start <= 0.0:
        raise ValueError("p_start must be > 0")
    if not window_bars:
        raise ValueError("window_bars must be non-empty")
    max_hi = max(b.high for b in window_bars)
    min_lo = min(b.low for b in window_bars)
    p_end = window_bars[-1].close
    abs_term = abs((p_end / p_start) - 1.0)
    max_up = max(0.0, (max_hi / p_start) - 1.0)
    max_dn = max(0.0, 1.0 - (min_lo / p_start))
    max_abs = max(max_up, max_dn)
    return {
        "abs_terminal_return": abs_term,
        "max_up_excursion": max_up,
        "max_down_excursion": max_dn,
        "max_abs_excursion": max_abs,
    }


def _contiguous_trailing_rv(
    bars: Sequence[OhlcBar],
    bar_interval_ms: int,
    n_bars: int,
) -> dict[str, Any] | None:
    """Compute realized variance over the last `n_bars` strictly contiguous bars (+1 anchor)."""
    if len(bars) < n_bars + 1:
        return None
    tail = bars[-(n_bars + 1):]
    rv = 0.0
    for i in range(1, len(tail)):
        if tail[i].open_time_ms - tail[i - 1].open_time_ms != bar_interval_ms:
            return None
        r = math.log(tail[i].close / tail[i - 1].close)
        rv += r * r
    window_bars = tail[1:]
    p_open = tail[0].close
    max_hi = max(b.high for b in window_bars)
    min_lo = min(b.low for b in window_bars)
    peak = p_open
    max_dd = 0.0
    for b in window_bars:
        if b.high > peak:
            peak = b.high
        dd = max(0.0, 1.0 - (b.low / peak))
        if dd > max_dd:
            max_dd = dd
    return {
        "rv": rv,
        "price_range_fraction": (max_hi - min_lo) / p_open,
        "max_adverse_excursion_from_peak": max_dd,
        "n_returns": n_bars,
    }


def compute_realized_volatility(
    bars: Sequence[OhlcBar],
    bar_interval_ms: int,
    horizon: Horizon,
    *,
    coverage_label: str,
) -> dict[str, Any]:
    """B1: Descriptive realized variance, standard deviation, annualized vol, and rolling refs."""
    if horizon.milliseconds % bar_interval_ms != 0:
        return {
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "reason": f"Bar interval {bar_interval_ms}ms does not evenly divide {horizon.value}",
        }
    n_h = horizon.milliseconds // bar_interval_ms
    trail_h = _contiguous_trailing_rv(bars, bar_interval_ms, n_h)
    if trail_h is None:
        return {
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "reason": f"Insufficient contiguous closed bars for trailing {horizon.value} RV (need {n_h + 1})",
        }

    rv_h = trail_h["rv"]
    sd_h = math.sqrt(max(rv_h, 0.0))
    ann_vol_pct = math.sqrt(max(rv_h, 0.0) * (HOURS_PER_YEAR / horizon.hours)) * 100.0
    cov = f"n_returns={n_h} contiguous ({bar_interval_ms // 1000}s bars); {coverage_label}"
    caveats = ("HISTORICAL_DESCRIPTION_NOT_FORECAST",)

    # Rolling 1d / 7d / 30d references where contiguous history supports them
    rolling_refs: dict[str, Any] = {}
    for label, days in (("1d", 1), ("7d", 7), ("30d", 30)):
        n_d = (days * DAY_MS) // bar_interval_ms
        res_d = _contiguous_trailing_rv(bars, bar_interval_ms, n_d)
        if res_d is None:
            rolling_refs[f"rv_{label}"] = _metric(
                None,
                unit="daily_mean_variance",
                horizon=f"{days}D",
                coverage=f"missing_contiguous_{n_d + 1}_bars",
                value_role=ValueRole.HISTORICAL_DESCRIPTION,
                status=OutputStatus.INSUFFICIENT_DATA,
                caveats=caveats,
            )
            rolling_refs[f"ann_vol_{label}_pct"] = _metric(
                None,
                unit="pct_annualized",
                horizon=f"{days}D",
                coverage=f"missing_contiguous_{n_d + 1}_bars",
                value_role=ValueRole.HISTORICAL_DESCRIPTION,
                status=OutputStatus.INSUFFICIENT_DATA,
                caveats=caveats,
            )
        else:
            daily_mean_rv = res_d["rv"] / float(days)
            ann_d = math.sqrt(max(daily_mean_rv, 0.0) * 365.0) * 100.0
            rcov = f"n_returns={n_d} contiguous ({days}D trailing)"
            rolling_refs[f"rv_{label}"] = _metric(
                daily_mean_rv,
                unit="daily_mean_variance",
                horizon=f"{days}D",
                coverage=rcov,
                value_role=ValueRole.HISTORICAL_DESCRIPTION,
                caveats=caveats,
                digits=8,
            )
            rolling_refs[f"ann_vol_{label}_pct"] = _metric(
                ann_d,
                unit="pct_annualized",
                horizon=f"{days}D",
                coverage=rcov,
                value_role=ValueRole.HISTORICAL_DESCRIPTION,
                caveats=caveats,
                digits=4,
            )

    return {
        "status": OutputStatus.VALID.value,
        "realized_variance_horizon": _metric(
            rv_h,
            unit="variance_per_horizon",
            horizon=horizon.value,
            coverage=cov,
            value_role=ValueRole.HISTORICAL_DESCRIPTION,
            caveats=caveats,
            digits=8,
        ),
        "realized_std_horizon": _metric(
            sd_h,
            unit="std_return_per_horizon",
            horizon=horizon.value,
            coverage=cov,
            value_role=ValueRole.HISTORICAL_DESCRIPTION,
            caveats=caveats,
            digits=6,
        ),
        "realized_vol_annualized_pct": _metric(
            ann_vol_pct,
            unit="pct_annualized",
            horizon=horizon.value,
            coverage=cov,
            value_role=ValueRole.HISTORICAL_DESCRIPTION,
            caveats=caveats,
            digits=4,
        ),
        "trailing_price_range_fraction": _metric(
            trail_h["price_range_fraction"],
            unit="fraction_of_start_price",
            horizon=horizon.value,
            coverage=cov,
            value_role=ValueRole.HISTORICAL_DESCRIPTION,
            caveats=caveats,
            digits=6,
        ),
        "trailing_max_adverse_excursion": _metric(
            trail_h["max_adverse_excursion_from_peak"],
            unit="fraction_drawdown_from_peak",
            horizon=horizon.value,
            coverage=cov,
            value_role=ValueRole.HISTORICAL_DESCRIPTION,
            caveats=caveats,
            digits=6,
        ),
        "rolling_references": rolling_refs,
    }


def compute_excursion_distribution(
    bars: Sequence[OhlcBar],
    bar_interval_ms: int,
    horizon: Horizon,
    as_of_ms: int,
    *,
    publication_lag_ms: int = 0,
    data_provenance: str = "HISTORICAL_NON_NATIVE_PIT_ARCHIVE",
    min_observations: int = DEFAULT_MIN_NON_OVERLAPPING_EXCURSION_OBS,
) -> dict[str, Any]:
    """B2: Strictly matured historical excursion percentiles (P50/P80/P90/P95).

    Enforces `historical_start + H <= as_of_ms` AND `last_bar.close_time_ms + publication_lag_ms <= as_of_ms`.
    Computes non-overlapping contiguous windows as the primary effective sample and also
    reports total eligible step observations.
    """
    if horizon.milliseconds % bar_interval_ms != 0:
        return {
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "reason": f"Bar interval {bar_interval_ms}ms does not evenly divide {horizon.value}",
        }
    n_sub = horizon.milliseconds // bar_interval_ms
    if len(bars) < n_sub + 1:
        return {
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "reason": f"Fewer than {n_sub + 1} closed bars available for horizon {horizon.value}",
        }

    # Index bars by open_time_ms for O(1) contiguity checks
    by_ot = {b.open_time_ms: i for i, b in enumerate(bars)}
    first_ot = bars[0].open_time_ms
    last_ot = bars[-1].open_time_ms

    # Align non-overlapping UTC-anchored windows of length H
    h_ms = horizon.milliseconds
    anchor_start = ((first_ot + bar_interval_ms + h_ms - 1) // h_ms) * h_ms

    nonov_metrics: dict[str, list[float]] = {
        "abs_terminal_return": [],
        "max_up_excursion": [],
        "max_down_excursion": [],
        "max_abs_excursion": [],
    }
    valid_window_starts: list[int] = []
    skipped_incomplete_windows = 0

    t_start = anchor_start
    while t_start + h_ms <= as_of_ms:
        prev_idx = by_ot.get(t_start - bar_interval_ms)
        start_idx = by_ot.get(t_start)
        end_idx = by_ot.get(t_start + h_ms - bar_interval_ms)
        if (
            prev_idx is not None
            and start_idx is not None
            and end_idx is not None
            and end_idx - start_idx == n_sub - 1
        ):
            last_bar = bars[end_idx]
            if last_bar.close_time_ms + publication_lag_ms <= as_of_ms:
                p_start = bars[prev_idx].close
                exc = compute_window_excursions(p_start, bars[start_idx : end_idx + 1])
                for k, v in exc.items():
                    nonov_metrics[k].append(v)
                valid_window_starts.append(t_start)
            else:
                skipped_incomplete_windows += 1
        elif t_start <= last_ot:
            skipped_incomplete_windows += 1
        t_start += h_ms

    n_nonov = len(valid_window_starts)

    # Also count total eligible matured observations on 4H grid (or bar grid if bar_interval > 4H)
    step_ms = min(h_ms, FOUR_H_MS) if FOUR_H_MS % bar_interval_ms == 0 else h_ms
    step_obs_count = 0
    if step_ms == h_ms:
        step_obs_count = n_nonov
    else:
        s_t = ((first_ot + bar_interval_ms + step_ms - 1) // step_ms) * step_ms
        while s_t + h_ms <= as_of_ms:
            p_i = by_ot.get(s_t - bar_interval_ms)
            st_i = by_ot.get(s_t)
            en_i = by_ot.get(s_t + h_ms - bar_interval_ms)
            if p_i is not None and st_i is not None and en_i is not None and en_i - st_i == n_sub - 1:
                if bars[en_i].close_time_ms + publication_lag_ms <= as_of_ms:
                    step_obs_count += 1
            s_t += step_ms

    if n_nonov < min_observations:
        return {
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "reason": (
                f"Insufficient strictly matured non-overlapping observations for {horizon.value}: "
                f"got {n_nonov}, require >= {min_observations}"
            ),
            "observation_count": step_obs_count,
            "effective_non_overlapping_count": n_nonov,
            "skipped_incomplete_windows": skipped_incomplete_windows,
            "bar_granularity_seconds": bar_interval_ms // 1000,
            "provenance_label": data_provenance,
        }

    total_attempted = n_nonov + skipped_incomplete_windows
    window_cov = n_nonov / total_attempted if total_attempted > 0 else 0.0
    period_start = format_utc_ms(valid_window_starts[0])
    period_end = format_utc_ms(valid_window_starts[-1] + h_ms)
    lookback_days = round((valid_window_starts[-1] + h_ms - valid_window_starts[0]) / float(DAY_MS), 2)
    cov_str = (
        f"effective_non_overlapping_n={n_nonov} (step_obs_n={step_obs_count}); "
        f"window_coverage={window_cov:.4f}; {bar_interval_ms // 1000}s bars"
    )
    caveats = (
        "HISTORICAL_DESCRIPTION_NOT_CALIBRATED_PROBABILITY",
        "OHLC_SUBBARS_CANNOT_ORDER_SAME_BAR_DUAL_BARRIER_HITS",
    )

    distributions: dict[str, Any] = {}
    for metric_name, vals in nonov_metrics.items():
        s_vals = sorted(vals)
        distributions[metric_name] = {
            "p50": _metric(
                _quantile_linear(s_vals, 0.50),
                unit="fraction_return",
                horizon=horizon.value,
                coverage=cov_str,
                value_role=ValueRole.HISTORICAL_DESCRIPTION,
                caveats=caveats,
            ),
            "p80": _metric(
                _quantile_linear(s_vals, 0.80),
                unit="fraction_return",
                horizon=horizon.value,
                coverage=cov_str,
                value_role=ValueRole.HISTORICAL_DESCRIPTION,
                caveats=caveats,
            ),
            "p90": _metric(
                _quantile_linear(s_vals, 0.90),
                unit="fraction_return",
                horizon=horizon.value,
                coverage=cov_str,
                value_role=ValueRole.HISTORICAL_DESCRIPTION,
                caveats=caveats,
            ),
            "p95": _metric(
                _quantile_linear(s_vals, 0.95),
                unit="fraction_return",
                horizon=horizon.value,
                coverage=cov_str,
                value_role=ValueRole.HISTORICAL_DESCRIPTION,
                caveats=caveats,
            ),
            "mean": _metric(
                sum(s_vals) / len(s_vals),
                unit="fraction_return",
                horizon=horizon.value,
                coverage=cov_str,
                value_role=ValueRole.HISTORICAL_DESCRIPTION,
                caveats=caveats,
            ),
        }

    return {
        "status": OutputStatus.VALID.value,
        "observation_count": step_obs_count,
        "effective_non_overlapping_count": n_nonov,
        "skipped_incomplete_windows": skipped_incomplete_windows,
        "window_coverage_ratio": round(window_cov, 6),
        "bar_granularity_seconds": bar_interval_ms // 1000,
        "sub_bars_per_horizon": n_sub,
        "lookback_days": lookback_days,
        "historical_period_start_utc": period_start,
        "historical_period_end_utc": period_end,
        "provenance_label": data_provenance,
        "dual_barrier_ordering_caveat": (
            "OHLC sub-bars cannot establish stop-loss vs take-profit first-crossing order when "
            "both barriers lie within the same sub-bar; threshold-hit frequency is not a "
            "calibrated trade win probability."
        ),
        "distributions": distributions,
    }


def compute_ewma_reference(
    instrument: InstrumentIdentity,
    horizon: Horizon,
    bars: Sequence[OhlcBar],
    bar_interval_ms: int,
) -> dict[str, Any]:
    """B3: Fixed lambda_1d=0.94 EWMA baseline reference (STRICTLY 24H/72H BTCUSDT USD-M only)."""
    if not instrument.matches(EWMA_AUTHORIZED_INSTRUMENT):
        return {
            "status": OutputStatus.NOT_AUTHORIZED.value,
            "reason": (
                f"EWMA reference is NOT_AUTHORIZED for {instrument.canonical_key}; "
                f"P0 evidence covers only {EWMA_AUTHORIZED_INSTRUMENT.canonical_key} "
                "(no transfer to Spot, ETH, or COIN-M)."
            ),
            "caveats": ["NOT_AUTHORIZED_CROSS_INSTRUMENT_TRANSFER_PROHIBITED"],
        }
    if horizon.value not in EWMA_AUTHORIZED_HORIZONS:
        return {
            "status": OutputStatus.NOT_AUTHORIZED.value,
            "reason": (
                f"EWMA reference is NOT_AUTHORIZED for horizon {horizon.value}; "
                "P0 audit found 4H EWMA indistinguishable from RV persistence (t_HAC=-0.26)."
            ),
            "caveats": ["NOT_AUTHORIZED_FOR_4H_HORIZON"],
        }
    if FOUR_H_MS % bar_interval_ms != 0:
        return {
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "reason": f"Bar interval {bar_interval_ms}ms does not evenly divide 4H EWMA base step",
        }

    bars_per_4h = FOUR_H_MS // bar_interval_ms
    # Build contiguous 4H RV blocks ending at the last closed bar
    n_total = len(bars)
    if n_total < (EWMA_MIN_WARMUP_4H_STEPS * bars_per_4h) + 1:
        return {
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "reason": (
                f"Insufficient closed bars for 30D EWMA warmup "
                f"(need >= {EWMA_MIN_WARMUP_4H_STEPS * bars_per_4h + 1}, got {n_total})"
            ),
        }

    # Walk backwards from the last bar in 4H contiguous blocks until a gap or start
    rv_4h_blocks_rev: list[float] = []
    end_idx = n_total - 1
    while end_idx - bars_per_4h >= 0:
        start_idx = end_idx - bars_per_4h  # anchor close index
        contiguous = True
        rv_blk = 0.0
        for i in range(start_idx + 1, end_idx + 1):
            if bars[i].open_time_ms - bars[i - 1].open_time_ms != bar_interval_ms:
                contiguous = False
                break
            r = math.log(bars[i].close / bars[i - 1].close)
            rv_blk += r * r
        if not contiguous:
            break
        rv_4h_blocks_rev.append(rv_blk)
        end_idx = start_idx

    if len(rv_4h_blocks_rev) < EWMA_MIN_WARMUP_4H_STEPS:
        return {
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "reason": (
                f"Contiguous trailing 4H history has only {len(rv_4h_blocks_rev)} blocks; "
                f"need >= {EWMA_MIN_WARMUP_4H_STEPS} for EWMA warmup"
            ),
        }

    rv_4h_blocks = list(reversed(rv_4h_blocks_rev))
    ewma_4h = rv_4h_blocks[0]
    for rv_blk in rv_4h_blocks[1:]:
        ewma_4h = EWMA_LAMBDA_4H * ewma_4h + (1.0 - EWMA_LAMBDA_4H) * rv_blk

    m = horizon.four_h_blocks
    f_ewma_var = max(m * ewma_4h, QLIKE_FLOOR)
    f_ewma_sd = math.sqrt(f_ewma_var)
    f_ewma_ann_pct = math.sqrt(f_ewma_var * (HOURS_PER_YEAR / horizon.hours)) * 100.0

    # Companion persistence reference on exact same horizon
    rv_persist_var = max(sum(rv_4h_blocks[-m:]), QLIKE_FLOOR)
    rv_persist_ann_pct = math.sqrt(rv_persist_var * (HOURS_PER_YEAR / horizon.hours)) * 100.0

    cov = f"n_4h_blocks={len(rv_4h_blocks)} contiguous trailing; lambda_1d={EWMA_LAMBDA_1D}, lambda_4h={EWMA_LAMBDA_4H:.6f}"
    caveats = (
        "BASELINE_ONLY",
        "NOT_CALIBRATED",
        "HISTORICAL_DIAGNOSTIC_REFERENCE_ONLY",
        "NO_HIGH_RISK_WARNING",
        "NO_CALIBRATED_PROBABILITY",
    )

    return {
        "status": OutputStatus.BASELINE_ONLY.value,
        "parameters": {
            "base_step": "4H",
            "lambda_1d": EWMA_LAMBDA_1D,
            "lambda_4h": round(EWMA_LAMBDA_4H, 10),
            "horizon_blocks_m": m,
            "variance_floor": QLIKE_FLOOR,
        },
        "ewma_variance_reference": _metric(
            f_ewma_var,
            unit="variance_per_horizon",
            horizon=horizon.value,
            coverage=cov,
            value_role=ValueRole.MODEL_REFERENCE,
            status=OutputStatus.BASELINE_ONLY,
            caveats=caveats,
            digits=8,
        ),
        "ewma_std_reference": _metric(
            f_ewma_sd,
            unit="std_return_per_horizon",
            horizon=horizon.value,
            coverage=cov,
            value_role=ValueRole.MODEL_REFERENCE,
            status=OutputStatus.BASELINE_ONLY,
            caveats=caveats,
            digits=6,
        ),
        "ewma_annualized_vol_pct_reference": _metric(
            f_ewma_ann_pct,
            unit="pct_annualized",
            horizon=horizon.value,
            coverage=cov,
            value_role=ValueRole.MODEL_REFERENCE,
            status=OutputStatus.BASELINE_ONLY,
            caveats=caveats,
            digits=4,
        ),
        "rv_persistence_variance_reference": _metric(
            rv_persist_var,
            unit="variance_per_horizon",
            horizon=horizon.value,
            coverage=f"trailing_{m}_4h_blocks_contiguous",
            value_role=ValueRole.HISTORICAL_DESCRIPTION,
            status=OutputStatus.VALID,
            caveats=("HISTORICAL_PERSISTENCE_REFERENCE",),
            digits=8,
        ),
        "rv_persistence_annualized_vol_pct": _metric(
            rv_persist_ann_pct,
            unit="pct_annualized",
            horizon=horizon.value,
            coverage=f"trailing_{m}_4h_blocks_contiguous",
            value_role=ValueRole.HISTORICAL_DESCRIPTION,
            status=OutputStatus.VALID,
            caveats=("HISTORICAL_PERSISTENCE_REFERENCE",),
            digits=4,
        ),
        "high_risk_warning": OutputStatus.NOT_AUTHORIZED.value,
        "calibrated_probability": OutputStatus.NOT_AUTHORIZED.value,
        "caveats": list(caveats),
    }


# ---------------------------------------------------------------------------
# P1-C: Deterministic Scenario & Friction Geometry (C1..C7)
# ---------------------------------------------------------------------------


def _evaluate_break_even(
    *,
    gross_gain: float,
    gross_loss_mag: float,
    net_gain: float | None,
    net_loss_mag: float | None,
    unit: str,
    horizon_label: str,
    cost_available: bool,
    extra_caveats: tuple[str, ...] = (),
) -> dict[str, Any]:
    """C1: Break-even win rate strictly from separate TP/SL net outcomes."""
    gross_be: float | None = None
    gross_status = OutputStatus.VALID
    gross_reason: str | None = None
    if gross_gain > 0.0 and gross_loss_mag > 0.0:
        gross_be = gross_loss_mag / (gross_gain + gross_loss_mag)
    else:
        gross_status = OutputStatus.INSUFFICIENT_DATA
        gross_reason = "UNDEFINED_GROSS_BREAK_EVEN_NON_POSITIVE_GAIN_OR_LOSS"

    net_be: float | None = None
    net_status = OutputStatus.VALID
    net_reason: str | None = None
    if not cost_available or net_gain is None or net_loss_mag is None:
        net_status = OutputStatus.INSUFFICIENT_DATA
        net_reason = "COSTS_UNAVAILABLE_GROSS_GEOMETRY_ONLY"
    elif net_gain <= 0.0:
        net_status = OutputStatus.INSUFFICIENT_DATA
        net_reason = "UNDEFINED_NET_BREAK_EVEN_NON_POSITIVE_NET_GAIN_AFTER_COSTS"
    elif net_loss_mag <= 0.0:
        net_status = OutputStatus.INSUFFICIENT_DATA
        net_reason = "UNDEFINED_NET_BREAK_EVEN_NON_POSITIVE_NET_LOSS"
    else:
        net_be = net_loss_mag / (net_gain + net_loss_mag)

    return {
        "gross_gain_at_tp": _metric(
            gross_gain,
            unit=unit,
            horizon=horizon_label,
            coverage="deterministic_from_inputs",
            value_role=ValueRole.DETERMINISTIC_SCENARIO,
            status=gross_status,
            caveats=extra_caveats,
        ),
        "gross_loss_magnitude_at_sl": _metric(
            gross_loss_mag,
            unit=unit,
            horizon=horizon_label,
            coverage="deterministic_from_inputs",
            value_role=ValueRole.DETERMINISTIC_SCENARIO,
            status=gross_status,
            caveats=extra_caveats,
        ),
        "gross_break_even_win_rate": _metric(
            gross_be,
            unit="probability_threshold_fraction",
            horizon=horizon_label,
            coverage="deterministic_from_inputs",
            value_role=ValueRole.DETERMINISTIC_SCENARIO,
            status=gross_status,
            caveats=("GROSS_BEFORE_COSTS_NOT_ACTUAL_WIN_PROBABILITY",) + extra_caveats,
        ),
        "gross_reason": gross_reason,
        "net_gain_at_tp": _metric(
            net_gain,
            unit=unit,
            horizon=horizon_label,
            coverage="deterministic_from_inputs",
            value_role=ValueRole.DETERMINISTIC_SCENARIO,
            status=net_status if cost_available else OutputStatus.INSUFFICIENT_DATA,
            caveats=extra_caveats,
        ),
        "net_loss_magnitude_at_sl": _metric(
            net_loss_mag,
            unit=unit,
            horizon=horizon_label,
            coverage="deterministic_from_inputs",
            value_role=ValueRole.DETERMINISTIC_SCENARIO,
            status=net_status if cost_available else OutputStatus.INSUFFICIENT_DATA,
            caveats=extra_caveats,
        ),
        "net_break_even_win_rate": _metric(
            net_be,
            unit="probability_threshold_fraction",
            horizon=horizon_label,
            coverage="deterministic_from_inputs",
            value_role=ValueRole.DETERMINISTIC_SCENARIO,
            status=net_status,
            caveats=("DETERMINISTIC_BREAK_EVEN_NOT_ACTUAL_WIN_PROBABILITY",) + extra_caveats,
        ),
        "net_reason": net_reason,
        "estimated_actual_win_probability": {
            "value": None,
            "status": OutputStatus.NOT_AUTHORIZED.value,
            "reason": "Calibrated win probability estimation is NOT_AUTHORIZED in P1.",
        },
    }


def _compute_linear_liquidation(
    *,
    side_sign: float,
    entry_price: float,
    qty_base: float,
    position: HypotheticalPosition,
    costs: CostAssumptions | None,
    entry_cost_quote: float,
    horizon_label: str,
) -> dict[str, Any]:
    """C6: Conditional isolated-margin linear liquidation boundary without invented defaults."""
    if position.margin_model == MarginModel.CASH_SPOT.value:
        return {
            "label": "ESTIMATED_LIQUIDATION_BOUNDARY",
            "status": OutputStatus.VALID.value,
            "boundary_exists_in_positive_price_space": False,
            "estimated_liquidation_price": None,
            "reason": "CASH_SPOT_UNLEVERED_NO_MARGIN_LIQUIDATION",
            "caveats": ["CONDITIONAL_ESTIMATE_NOT_EXCHANGE_EXACT"],
        }

    missing: list[str] = []
    if position.margin_model in (MarginModel.CROSS.value, MarginModel.PORTFOLIO.value):
        if position.account_equity_total is None:
            missing.append("account_equity_total")
        return {
            "label": "ESTIMATED_LIQUIDATION_BOUNDARY",
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "boundary_exists_in_positive_price_space": None,
            "estimated_liquidation_price": None,
            "missing_specifications": missing + ["exchange_cross_or_portfolio_margin_offset_rules"],
            "reason": (
                f"Margin model {position.margin_model!r} requires explicit account-level equity "
                "and exchange cross/portfolio offset rules; omitted to avoid misleading estimates."
            ),
            "caveats": ["DO_NOT_INVENT_EXCHANGE_MARGIN_RULES"],
        }

    # Isolated margin requires collateral, MMR, liquidation fee/reserve, and mark convention
    initial_margin = position.collateral_amount
    if initial_margin is None and position.leverage is not None:
        initial_margin = (qty_base * entry_price) / position.leverage
    if initial_margin is None:
        missing.append("collateral_amount_or_leverage")
    if position.maintenance_margin_rate is None:
        missing.append("maintenance_margin_rate")
    liq_fee_rate = costs.liquidation_fee_rate if costs is not None else None
    if liq_fee_rate is None and position.fee_reserve_amount is None:
        missing.append("liquidation_fee_rate_or_fee_reserve_amount")
    if not position.mark_price_convention:
        missing.append("mark_price_convention")

    if missing:
        return {
            "label": "ESTIMATED_LIQUIDATION_BOUNDARY",
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "boundary_exists_in_positive_price_space": None,
            "estimated_liquidation_price": None,
            "missing_specifications": missing,
            "reason": "Missing explicit margin/liquidation specifications; no defaults invented.",
            "caveats": ["NO_INVENTED_EXCHANGE_SPECIFICATIONS"],
        }

    assert initial_margin is not None and position.maintenance_margin_rate is not None
    mmr = position.maintenance_margin_rate
    lf = liq_fee_rate if liq_fee_rate is not None else 0.0
    fee_res = position.fee_reserve_amount if position.fee_reserve_amount is not None else 0.0
    c_eff = initial_margin - entry_cost_quote - fee_res
    maint_at_entry = (mmr + lf) * qty_base * entry_price
    if c_eff <= maint_at_entry:
        return {
            "label": "ESTIMATED_LIQUIDATION_BOUNDARY",
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "boundary_exists_in_positive_price_space": None,
            "immediately_below_maintenance_at_entry": True,
            "estimated_liquidation_price": None,
            "mark_price_convention": position.mark_price_convention,
            "assumptions": {
                "margin_model": position.margin_model,
                "initial_margin_quote": clean_float(initial_margin, 6),
                "entry_cost_deducted_quote": clean_float(entry_cost_quote, 6),
                "fee_reserve_quote": clean_float(fee_res, 6),
                "effective_collateral_quote": clean_float(c_eff, 6),
                "maintenance_plus_liq_fee_at_entry_quote": clean_float(maint_at_entry, 6),
                "maintenance_margin_rate": mmr,
                "liquidation_fee_rate": lf,
            },
            "reason": "IMMEDIATELY_BELOW_MAINTENANCE_MARGIN_AT_ENTRY",
            "caveats": ["EFFECTIVE_COLLATERAL_AT_OR_BELOW_MAINTENANCE_AT_ENTRY"],
        }

    # Solve C_eff + side * Q * (P - E) = (mmr + lf) * Q * P
    # => P * Q * (side - mmr - lf) = side * Q * E - C_eff
    denom_factor = side_sign - mmr - lf
    if abs(denom_factor) < 1e-12:
        return {
            "label": "ESTIMATED_LIQUIDATION_BOUNDARY",
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "boundary_exists_in_positive_price_space": None,
            "estimated_liquidation_price": None,
            "reason": "Degenerate liquidation denominator (side - mmr - liq_fee == 0).",
        }

    if side_sign > 0.0:
        if denom_factor <= 0.0:
            return {
                "label": "ESTIMATED_LIQUIDATION_BOUNDARY",
                "status": OutputStatus.INSUFFICIENT_DATA.value,
                "boundary_exists_in_positive_price_space": None,
                "estimated_liquidation_price": None,
                "reason": "mmr + liquidation_fee_rate >= 1.0 makes long liquidation boundary invalid.",
            }
        p_liq = (qty_base * entry_price - c_eff) / (qty_base * denom_factor)
        if p_liq <= 0.0:
            return {
                "label": "ESTIMATED_LIQUIDATION_BOUNDARY",
                "status": OutputStatus.VALID.value,
                "boundary_exists_in_positive_price_space": False,
                "estimated_liquidation_price": None,
                "distance_from_entry_pct": None,
                "mark_price_convention": position.mark_price_convention,
                "assumptions": {
                    "margin_model": position.margin_model,
                    "effective_collateral_quote": clean_float(c_eff, 6),
                    "maintenance_margin_rate": mmr,
                    "liquidation_fee_rate": lf,
                    "fee_reserve_quote": fee_res,
                },
                "reason": "NO_LIQUIDATION_BOUNDARY_IN_POSITIVE_PRICE_SPACE_OVERCOLLATERALIZED_LONG",
                "caveats": ["CONDITIONAL_ESTIMATE_NOT_EXCHANGE_EXACT"],
            }
    else:
        # Short: P * Q * (-1 - mmr - lf) = -Q * E - C_eff => P = (Q * E + C_eff) / (Q * (1 + mmr + lf))
        p_liq = (qty_base * entry_price + c_eff) / (qty_base * (1.0 + mmr + lf))

    dist_pct = ((p_liq / entry_price) - 1.0) * 100.0
    return {
        "label": "ESTIMATED_LIQUIDATION_BOUNDARY",
        "status": OutputStatus.VALID.value,
        "boundary_exists_in_positive_price_space": True,
        "estimated_liquidation_price": _metric(
            p_liq,
            unit="quote_price",
            horizon=horizon_label,
            coverage="deterministic_from_explicit_margin_assumptions",
            value_role=ValueRole.DETERMINISTIC_SCENARIO,
            caveats=("CONDITIONAL_ESTIMATE_NOT_EXCHANGE_EXACT",),
            digits=4,
        ),
        "distance_from_entry_pct": _metric(
            dist_pct,
            unit="pct_price_move",
            horizon=horizon_label,
            coverage="deterministic_from_explicit_margin_assumptions",
            value_role=ValueRole.DETERMINISTIC_SCENARIO,
            caveats=("CONDITIONAL_ESTIMATE_NOT_EXCHANGE_EXACT",),
            digits=4,
        ),
        "mark_price_convention": position.mark_price_convention,
        "assumptions": {
            "margin_model": position.margin_model,
            "initial_margin_quote": clean_float(initial_margin, 6),
            "entry_cost_deducted_quote": clean_float(entry_cost_quote, 6),
            "fee_reserve_quote": clean_float(fee_res, 6),
            "effective_collateral_quote": clean_float(c_eff, 6),
            "maintenance_margin_rate": mmr,
            "liquidation_fee_rate": lf,
        },
        "caveats": [
            "CONDITIONAL_ESTIMATE_NOT_EXCHANGE_EXACT",
            "IGNORES_UNMODELED_TIER_JUMPS_AND_INSURANCE_RULES",
        ],
    }


def _compute_inverse_liquidation(
    *,
    side_sign: float,
    entry_price: float,
    q_usd: float,
    position: HypotheticalPosition,
    costs: CostAssumptions | None,
    entry_cost_btc: float,
    horizon_label: str,
) -> dict[str, Any]:
    """C6: Conditional isolated-margin inverse COIN-M liquidation boundary."""
    missing: list[str] = []
    if position.margin_model in (MarginModel.CROSS.value, MarginModel.PORTFOLIO.value):
        if position.account_equity_total is None:
            missing.append("account_equity_total")
        return {
            "label": "ESTIMATED_LIQUIDATION_BOUNDARY",
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "boundary_exists_in_positive_price_space": None,
            "estimated_liquidation_price": None,
            "missing_specifications": missing + ["exchange_cross_or_portfolio_margin_offset_rules"],
            "reason": (
                f"Margin model {position.margin_model!r} requires explicit account-level equity "
                "and exchange cross/portfolio rules; omitted to avoid misleading estimates."
            ),
            "caveats": ["DO_NOT_INVENT_EXCHANGE_MARGIN_RULES"],
        }

    b_init = position.collateral_amount
    if b_init is None and position.leverage is not None:
        b_init = (q_usd / entry_price) / position.leverage
    if b_init is None:
        missing.append("collateral_amount_btc_or_leverage")
    if position.maintenance_margin_rate is None:
        missing.append("maintenance_margin_rate")
    liq_fee_rate = costs.liquidation_fee_rate if costs is not None else None
    if liq_fee_rate is None and position.fee_reserve_amount is None:
        missing.append("liquidation_fee_rate_or_fee_reserve_amount")
    if not position.mark_price_convention:
        missing.append("mark_price_convention")

    if missing:
        return {
            "label": "ESTIMATED_LIQUIDATION_BOUNDARY",
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "boundary_exists_in_positive_price_space": None,
            "estimated_liquidation_price": None,
            "missing_specifications": missing,
            "reason": "Missing explicit COIN-M margin/liquidation specifications; no defaults invented.",
            "caveats": ["NO_INVENTED_EXCHANGE_SPECIFICATIONS"],
        }

    assert b_init is not None and position.maintenance_margin_rate is not None
    mmr = position.maintenance_margin_rate
    lf = liq_fee_rate if liq_fee_rate is not None else 0.0
    fee_res_btc = position.fee_reserve_amount if position.fee_reserve_amount is not None else 0.0
    b_eff = b_init - entry_cost_btc - fee_res_btc
    maint_at_entry_btc = (mmr + lf) * (q_usd / entry_price)
    if b_eff <= maint_at_entry_btc:
        return {
            "label": "ESTIMATED_LIQUIDATION_BOUNDARY",
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "boundary_exists_in_positive_price_space": None,
            "immediately_below_maintenance_at_entry": True,
            "estimated_liquidation_price": None,
            "mark_price_convention": position.mark_price_convention,
            "assumptions": {
                "margin_model": position.margin_model,
                "collateral_initial_btc": clean_float(b_init, 8),
                "entry_cost_deducted_btc": clean_float(entry_cost_btc, 8),
                "fee_reserve_btc": clean_float(fee_res_btc, 8),
                "effective_collateral_btc": clean_float(b_eff, 8),
                "maintenance_plus_liq_fee_at_entry_btc": clean_float(maint_at_entry_btc, 8),
                "maintenance_margin_rate": mmr,
                "liquidation_fee_rate": lf,
            },
            "reason": "IMMEDIATELY_BELOW_MAINTENANCE_MARGIN_AT_ENTRY",
            "caveats": ["EFFECTIVE_COLLATERAL_AT_OR_BELOW_MAINTENANCE_AT_ENTRY"],
        }

    # Solve B_eff + side * Q * (1/E - 1/P) = (mmr + lf) * (Q / P)
    # => Q * (side + mmr + lf) / P = B_eff + side * Q / E
    # => P_liq = Q * (side + mmr + lf) / (B_eff + side * Q / E)
    num = q_usd * (side_sign + mmr + lf)
    den = b_eff + side_sign * (q_usd / entry_price)

    if side_sign < 0.0:
        # Short: num = -Q * (1 - mmr - lf) < 0 when mmr + lf < 1
        # If B_eff >= Q / E (fully collateralized 1x short), den >= 0 => NO liquidation for any P > 0!
        if (1.0 - mmr - lf) <= 0.0:
            return {
                "label": "ESTIMATED_LIQUIDATION_BOUNDARY",
                "status": OutputStatus.INSUFFICIENT_DATA.value,
                "boundary_exists_in_positive_price_space": None,
                "estimated_liquidation_price": None,
                "reason": "mmr + liquidation_fee_rate >= 1.0 makes inverse short boundary invalid.",
            }
        if den >= 0.0:
            return {
                "label": "ESTIMATED_LIQUIDATION_BOUNDARY",
                "status": OutputStatus.VALID.value,
                "boundary_exists_in_positive_price_space": False,
                "estimated_liquidation_price": None,
                "distance_from_entry_pct": None,
                "mark_price_convention": position.mark_price_convention,
                "assumptions": {
                    "margin_model": position.margin_model,
                    "collateral_initial_btc": clean_float(b_init, 8),
                    "entry_cost_deducted_btc": clean_float(entry_cost_btc, 8),
                    "fee_reserve_btc": clean_float(fee_res_btc, 8),
                    "effective_collateral_btc": clean_float(b_eff, 8),
                    "maintenance_margin_rate": mmr,
                    "liquidation_fee_rate": lf,
                },
                "reason": (
                    "NO_LIQUIDATION_BOUNDARY_IN_MODELED_PRICE_RANGE_FULLY_COLLATERALIZED_INVERSE_SHORT"
                ),
                "caveats": [
                    "CONDITIONAL_ESTIMATE_NOT_EXCHANGE_EXACT",
                    "VALID_ONLY_WHILE_B_EFF_GE_Q_OVER_ENTRY_AND_ZERO_UNMODELED_DEDUCTIONS",
                ],
            }
        p_liq = num / den  # negative / negative > 0
    else:
        # Long: num > 0; if den <= 0, equity already <= 0
        if den <= 0.0:
            return {
                "label": "ESTIMATED_LIQUIDATION_BOUNDARY",
                "status": OutputStatus.INSUFFICIENT_DATA.value,
                "boundary_exists_in_positive_price_space": None,
                "estimated_liquidation_price": None,
                "reason": "Effective collateral insufficient to establish positive inverse long boundary.",
            }
        p_liq = num / den

    dist_pct = ((p_liq / entry_price) - 1.0) * 100.0
    return {
        "label": "ESTIMATED_LIQUIDATION_BOUNDARY",
        "status": OutputStatus.VALID.value,
        "boundary_exists_in_positive_price_space": True,
        "estimated_liquidation_price": _metric(
            p_liq,
            unit="usd_price",
            horizon=horizon_label,
            coverage="deterministic_from_explicit_margin_assumptions",
            value_role=ValueRole.DETERMINISTIC_SCENARIO,
            caveats=("CONDITIONAL_ESTIMATE_NOT_EXCHANGE_EXACT",),
            digits=4,
        ),
        "distance_from_entry_pct": _metric(
            dist_pct,
            unit="pct_price_move",
            horizon=horizon_label,
            coverage="deterministic_from_explicit_margin_assumptions",
            value_role=ValueRole.DETERMINISTIC_SCENARIO,
            caveats=("CONDITIONAL_ESTIMATE_NOT_EXCHANGE_EXACT",),
            digits=4,
        ),
        "mark_price_convention": position.mark_price_convention,
        "assumptions": {
            "margin_model": position.margin_model,
            "collateral_initial_btc": clean_float(b_init, 8),
            "entry_cost_deducted_btc": clean_float(entry_cost_btc, 8),
            "fee_reserve_btc": clean_float(fee_res_btc, 8),
            "effective_collateral_btc": clean_float(b_eff, 8),
            "maintenance_margin_rate": mmr,
            "liquidation_fee_rate": lf,
        },
        "caveats": [
            "CONDITIONAL_ESTIMATE_NOT_EXCHANGE_EXACT",
            "SEPARATE_SPOT_HEDGE_AND_FUTURES_COLLATERAL_NOT_ASSUMED",
        ],
    }


def compute_scenario_geometry(
    request: RiskProfileRequest,
    *,
    historical_excursion_block: dict[str, Any] | None = None,
    observed_funding_rate_per_8h: float | None = None,
    observed_funding_is_stale: bool | None = None,
    observed_market_price_available: bool = False,
) -> AssessmentBlock:
    """P1-C: Complete deterministic scenario, break-even, shock-grid, and liquidation geometry."""
    pos = request.hypothetical_position
    inst = request.instrument
    h_label = request.horizon

    deps: dict[str, str] = {
        "instrument_identity": DependencyClass.REQUIRED.value,
        "hypothetical_position": DependencyClass.REQUIRED.value,
        "cost_assumptions": DependencyClass.OPTIONAL.value,
        "historical_excursion_p50_p90": DependencyClass.OPTIONAL.value,
        "funding_holding_cost": (
            DependencyClass.OPTIONAL.value
            if inst.instrument_type == InstrumentType.USD_M_PERPETUAL.value
            else DependencyClass.NOT_APPLICABLE.value
        ),
        "maintenance_margin_spec": DependencyClass.OPTIONAL.value,
    }

    if pos is None:
        return AssessmentBlock(
            status=OutputStatus.INSUFFICIENT_DATA.value,
            dependencies=deps,
            data={"reason": "No hypothetical position supplied by user."},
            abstention_reasons=("NO_HYPOTHETICAL_POSITION_SUPPLIED",),
        )

    costs = request.cost_assumptions
    side_sign = 1.0 if pos.side == PositionSide.LONG.value else -1.0
    entry = pos.entry_price
    is_inverse = inst.instrument_type == InstrumentType.COIN_M_DELIVERY.value
    is_spot = inst.instrument_type == InstrumentType.SPOT.value
    is_um = inst.instrument_type == InstrumentType.USD_M_PERPETUAL.value

    caveats: list[str] = [
        "DETERMINISTIC_SCENARIO_ON_USER_SUPPLIED_POSITION_NOT_A_RECOMMENDATION",
        "NO_DIRECTIONAL_OR_SIZING_ADVICE",
    ]
    abstentions: list[str] = []

    # Execution cost components (explicit only; never silently invent missing fees)
    has_exec_costs = costs is not None and costs.has_branch_execution_costs()
    entry_fee_r = (costs.entry_fee_rate or 0.0) if has_exec_costs and costs is not None else 0.0
    tp_exit_fee_r = (costs.resolved_tp_exit_fee_rate or 0.0) if has_exec_costs and costs is not None else 0.0
    sl_exit_fee_r = (costs.resolved_sl_exit_fee_rate or 0.0) if has_exec_costs and costs is not None else 0.0
    entry_slip_r = (costs.entry_slippage_rate or 0.0) if costs is not None else 0.0
    tp_slip_r = (costs.tp_exit_slippage_rate or 0.0) if costs is not None else 0.0
    sl_slip_r = (costs.sl_exit_slippage_rate or 0.0) if costs is not None else 0.0
    half_spread_r = (costs.half_spread_rate or 0.0) if costs is not None else 0.0

    # C7: Instrument-dependent funding & holding costs
    funding_section: dict[str, Any]
    funding_holding_cost_fraction = 0.0
    funding_net_available = True
    if is_spot:
        funding_section = {
            "status": OutputStatus.VALID.value,
            "applicability": DependencyClass.NOT_APPLICABLE.value,
            "funding_cost_amount": 0.0,
            "note": "Spot instruments have no perpetual funding payments.",
        }
    elif is_inverse:
        funding_section = {
            "status": OutputStatus.VALID.value,
            "applicability": DependencyClass.NOT_APPLICABLE.value,
            "funding_cost_amount": 0.0,
            "note": "COIN-M dated delivery futures have no periodic perpetual funding payments.",
        }
    else:
        # USD-M perpetual: use user-supplied holding funding assumption or fresh observed funding
        hold_hours = (
            costs.holding_hours
            if (costs is not None and costs.holding_hours is not None)
            else float(request.horizon_enum.hours)
        )
        if costs is not None and costs.holding_funding_rate_per_8h is not None:
            fr_8h = costs.holding_funding_rate_per_8h
            funding_holding_cost_fraction = side_sign * fr_8h * (hold_hours / 8.0)
            funding_section = {
                "status": OutputStatus.VALID.value,
                "applicability": DependencyClass.OPTIONAL.value,
                "source": "USER_SUPPLIED_FUNDING_ASSUMPTION",
                "assumed_funding_rate_per_8h": fr_8h,
                "holding_hours": hold_hours,
                "signed_cost_fraction_of_entry_notional": clean_float(funding_holding_cost_fraction, 8),
                "caveats": ["FUNDING_SENSITIVITY_ASSUMPTION_NOT_GUARANTEED_FUTURE_FUNDING"],
            }
        elif observed_funding_rate_per_8h is not None and not observed_funding_is_stale:
            fr_8h = observed_funding_rate_per_8h
            funding_holding_cost_fraction = side_sign * fr_8h * (hold_hours / 8.0)
            funding_section = {
                "status": OutputStatus.VALID.value,
                "applicability": DependencyClass.OPTIONAL.value,
                "source": "OBSERVED_RECENT_FUNDING_SENSITIVITY_ONLY",
                "assumed_funding_rate_per_8h": fr_8h,
                "holding_hours": hold_hours,
                "signed_cost_fraction_of_entry_notional": clean_float(funding_holding_cost_fraction, 8),
                "caveats": ["LATEST_OBSERVED_FUNDING_IS_NOT_GUARANTEED_FUTURE_FUNDING"],
            }
        else:
            funding_net_available = False
            reason = (
                "OBSERVED_FUNDING_STALE"
                if observed_funding_is_stale
                else "FUNDING_RATE_UNAVAILABLE"
            )
            funding_section = {
                "status": OutputStatus.INSUFFICIENT_DATA.value,
                "applicability": DependencyClass.OPTIONAL.value,
                "reason": reason,
                "note": "Holding-cost funding component degraded independently; gross and ex-funding geometry remain valid.",
            }
            abstentions.append(f"FUNDING_HOLDING_COST_{reason}")

    # Validate SL/TP directional sanity if supplied
    sl = pos.stop_loss_price
    tp = pos.take_profit_price
    sl_valid = sl is not None and ((side_sign > 0 and sl < entry) or (side_sign < 0 and sl > entry))
    tp_valid = tp is not None and ((side_sign > 0 and tp > entry) or (side_sign < 0 and tp < entry))
    if sl is not None and not sl_valid:
        abstentions.append("INVALID_STOP_LOSS_SIDE_PLACEMENT")
    if tp is not None and not tp_valid:
        abstentions.append("INVALID_TAKE_PROFIT_SIDE_PLACEMENT")

    # Helper to attach SL distance vs matching historical P50/P90 max_abs excursion (C2)
    def _sl_vs_history(sl_dist_frac: float | None) -> dict[str, Any]:
        if sl_dist_frac is None:
            return {
                "status": OutputStatus.INSUFFICIENT_DATA.value,
                "reason": "No valid stop-loss price supplied.",
            }
        if (
            historical_excursion_block is None
            or historical_excursion_block.get("status") != OutputStatus.VALID.value
        ):
            return {
                "status": OutputStatus.INSUFFICIENT_DATA.value,
                "reason": "Matching-instrument historical excursion distribution unavailable.",
            }
        dists = historical_excursion_block.get("distributions", {})
        max_abs = dists.get("max_abs_excursion", {})
        p50_val = (max_abs.get("p50") or {}).get("value")
        p90_val = (max_abs.get("p90") or {}).get("value")
        if not p50_val or not p90_val:
            return {
                "status": OutputStatus.INSUFFICIENT_DATA.value,
                "reason": "Historical P50/P90 excursion percentiles unavailable.",
            }
        return {
            "status": OutputStatus.VALID.value,
            "sl_distance_to_hist_p50_max_abs_ratio": _metric(
                sl_dist_frac / p50_val,
                unit="ratio",
                horizon=h_label,
                coverage="matched_instrument_historical_excursion",
                value_role=ValueRole.HISTORICAL_DESCRIPTION,
                caveats=("DESCRIPTIVE_RATIO_NOT_STOP_HIT_PROBABILITY",),
                digits=4,
            ),
            "sl_distance_to_hist_p90_max_abs_ratio": _metric(
                sl_dist_frac / p90_val,
                unit="ratio",
                horizon=h_label,
                coverage="matched_instrument_historical_excursion",
                value_role=ValueRole.HISTORICAL_DESCRIPTION,
                caveats=("DESCRIPTIVE_RATIO_NOT_STOP_HIT_PROBABILITY",),
                digits=4,
            ),
        }

    # -----------------------------------------------------------------------
    # Branch 1: Inverse COIN-M Delivery (C5)
    # -----------------------------------------------------------------------
    if is_inverse:
        if pos.contract_size_usd is None and pos.notional_usd is None:
            return AssessmentBlock(
                status=OutputStatus.INSUFFICIENT_DATA.value,
                dependencies=deps,
                data={
                    "contract_model": "INVERSE_COIN_M",
                    "reason": "Requires explicit notional_usd or (collateral_amount + verified contract_size_usd).",
                },
                caveats=tuple(caveats),
                abstention_reasons=("MISSING_COINM_NOTIONAL_AND_CONTRACT_SIZE",),
            )

        rounding_info: dict[str, Any] = {"contract_size_usd": pos.contract_size_usd}
        if pos.notional_usd is not None:
            if pos.contract_size_usd is not None:
                n_contracts = math.floor(pos.notional_usd / pos.contract_size_usd)
                q_usd = float(n_contracts) * pos.contract_size_usd
                rounding_info.update({
                    "requested_notional_usd": clean_float(pos.notional_usd, 4),
                    "rounded_notional_usd": clean_float(q_usd, 4),
                    "contract_count": n_contracts,
                    "rounding_residual_usd": clean_float(pos.notional_usd - q_usd, 4),
                })
            else:
                q_usd = pos.notional_usd
                rounding_info["note"] = "contract_size_usd not provided; exact contract increment rounding not applied."
                caveats.append("COINM_CONTRACT_SIZE_UNVERIFIED_UNROUNDED_NOTIONAL")
        else:
            if pos.collateral_amount is None or pos.contract_size_usd is None:
                return AssessmentBlock(
                    status=OutputStatus.INSUFFICIENT_DATA.value,
                    dependencies=deps,
                    data={"reason": "Provide notional_usd or both collateral_amount (BTC) and contract_size_usd."},
                    abstention_reasons=("MISSING_COINM_POSITION_SIZE",),
                )
            # Self-contained inverse COIN-M contract rounding
            q_usd = round_coinm_notional_usd(pos.collateral_amount, entry, pos.contract_size_usd)
            n_contracts = int(round(q_usd / pos.contract_size_usd))
            rounding_info.update({
                "derived_from": "coinm_math.round_coinm_notional_usd",
                "rounded_notional_usd": clean_float(q_usd, 4),
                "contract_count": n_contracts,
            })

        if q_usd <= 0.0:
            return AssessmentBlock(
                status=OutputStatus.INSUFFICIENT_DATA.value,
                dependencies=deps,
                data={"reason": "Rounded COIN-M notional Q_usd is 0.", "contract_rounding": rounding_info},
                abstention_reasons=("ZERO_ROUNDED_COINM_NOTIONAL",),
            )

        b_init = pos.collateral_amount
        if b_init is None and pos.leverage is not None:
            b_init = (q_usd / entry) / pos.leverage

        entry_notional_btc = q_usd / entry
        entry_cost_btc = entry_notional_btc * (entry_fee_r + entry_slip_r + half_spread_r) if has_exec_costs else 0.0

        def _inv_pnl_btc(price: float) -> float:
            # PnL_BTC(P) = side * Q_usd * (1/E - 1/P)
            pnl = side_sign * q_usd * (1.0 / entry - 1.0 / price)
            # Cross-check SHORT identity against coinm_math.inverse_short_equity_btc
            if side_sign < 0.0 and b_init is not None:
                eq_check = inverse_short_equity_btc(b_init, q_usd, entry, price) - b_init
                assert abs(pnl - eq_check) < 1e-12, "Inverse short identity mismatch vs coinm_math"
            return pnl

        def _inv_exit_cost_btc(price: float, exit_fee: float, exit_slip: float) -> float:
            return (q_usd / price) * (exit_fee + exit_slip + half_spread_r)

        # Risk/Reward & Break-even
        rr_section: dict[str, Any] = {
            "entry_to_stop_distance_abs": clean_float(abs(entry - sl), 4) if sl_valid and sl is not None else None,
            "entry_to_stop_distance_pct": clean_float(abs(entry - sl) / entry * 100.0, 4) if sl_valid and sl is not None else None,
            "entry_to_target_distance_abs": clean_float(abs(tp - entry), 4) if tp_valid and tp is not None else None,
            "entry_to_target_distance_pct": clean_float(abs(tp - entry) / entry * 100.0, 4) if tp_valid and tp is not None else None,
            "sl_vs_historical_excursion": _sl_vs_history(abs(entry - sl) / entry if sl_valid and sl is not None else None),
        }

        if sl_valid and tp_valid and sl is not None and tp is not None:
            gross_gain_btc = _inv_pnl_btc(tp)
            gross_loss_btc_mag = -_inv_pnl_btc(sl)
            rr_section["gross_reward_risk_ratio_btc"] = _metric(
                gross_gain_btc / gross_loss_btc_mag if gross_loss_btc_mag > 0 else None,
                unit="ratio_btc_payoff",
                horizon=h_label,
                coverage="deterministic_from_inputs",
                value_role=ValueRole.DETERMINISTIC_SCENARIO,
                digits=4,
            )
            if has_exec_costs:
                tp_cost_btc = entry_cost_btc + _inv_exit_cost_btc(tp, tp_exit_fee_r, tp_slip_r)
                sl_cost_btc = entry_cost_btc + _inv_exit_cost_btc(sl, sl_exit_fee_r, sl_slip_r)
                net_gain_btc = gross_gain_btc - tp_cost_btc
                net_loss_btc_mag = gross_loss_btc_mag + sl_cost_btc
                rr_section["net_reward_risk_ratio_btc"] = _metric(
                    net_gain_btc / net_loss_btc_mag if (net_gain_btc > 0 and net_loss_btc_mag > 0) else None,
                    unit="ratio_btc_payoff",
                    horizon=h_label,
                    coverage="deterministic_from_inputs",
                    value_role=ValueRole.DETERMINISTIC_SCENARIO,
                    status=OutputStatus.VALID if (net_gain_btc > 0 and net_loss_btc_mag > 0) else OutputStatus.INSUFFICIENT_DATA,
                    digits=4,
                )
                rr_section["branch_costs_btc"] = {
                    "entry_cost_btc": clean_float(entry_cost_btc, 8),
                    "tp_total_cost_btc": clean_float(tp_cost_btc, 8),
                    "sl_total_cost_btc": clean_float(sl_cost_btc, 8),
                }
            else:
                net_gain_btc = None
                net_loss_btc_mag = None
                rr_section["net_reward_risk_ratio_btc"] = _metric(
                    None,
                    unit="ratio_btc_payoff",
                    horizon=h_label,
                    coverage="costs_unavailable",
                    value_role=ValueRole.DETERMINISTIC_SCENARIO,
                    status=OutputStatus.INSUFFICIENT_DATA,
                )

            be_section = _evaluate_break_even(
                gross_gain=gross_gain_btc,
                gross_loss_mag=gross_loss_btc_mag,
                net_gain=net_gain_btc,
                net_loss_mag=net_loss_btc_mag,
                unit="btc",
                horizon_label=h_label,
                cost_available=has_exec_costs,
                extra_caveats=("INVERSE_COINM_BTC_SETTLED_PAYOFF",),
            )
            be_section["numeraire"] = "btc"
            # Consistent companion USD-equivalent numeraire valued at each branch's exit price
            # (strictly payoff-only; excludes mark-to-market USD change of posted BTC collateral)
            gross_gain_usd_exit = gross_gain_btc * tp
            gross_loss_usd_exit = gross_loss_btc_mag * sl
            net_gain_usd_exit = (net_gain_btc * tp) if net_gain_btc is not None else None
            net_loss_usd_exit = (net_loss_btc_mag * sl) if net_loss_btc_mag is not None else None
            usd_be = _evaluate_break_even(
                gross_gain=gross_gain_usd_exit,
                gross_loss_mag=gross_loss_usd_exit,
                net_gain=net_gain_usd_exit,
                net_loss_mag=net_loss_usd_exit,
                unit="usd_equivalent_at_exit_price",
                horizon_label=h_label,
                cost_available=has_exec_costs,
                extra_caveats=(
                    "USD_VALUED_AT_RESPECTIVE_EXIT_PRICE_TP_VS_SL",
                    "EXCLUDES_COLLATERAL_BTC_USD_VALUATION_CHANGE",
                ),
            )
            usd_be["numeraire"] = "usd_equivalent_at_exit_price"
            be_section["usd_equivalent_at_exit_reference"] = usd_be
        else:
            be_section = {
                "status": OutputStatus.INSUFFICIENT_DATA.value,
                "reason": "Requires valid stop_loss_price and take_profit_price for break-even calculation.",
            }

        # Shock grid (C3 + C5)
        shock_rows: list[dict[str, Any]] = []
        for s_frac in SHOCK_GRID_FRACTIONS:
            p_s = entry * (1.0 + s_frac)
            pnl_btc = _inv_pnl_btc(p_s)
            exit_c_btc = _inv_exit_cost_btc(p_s, sl_exit_fee_r, sl_slip_r) if has_exec_costs else 0.0
            tot_c_btc = (entry_cost_btc + exit_c_btc) if has_exec_costs else None
            net_pnl_btc = (pnl_btc - tot_c_btc) if tot_c_btc is not None else None
            eq_btc_gross = (b_init + pnl_btc) if b_init is not None else None
            eq_btc_net = (b_init + net_pnl_btc) if (b_init is not None and net_pnl_btc is not None) else None
            eq_usd_gross = (eq_btc_gross * p_s) if eq_btc_gross is not None else None
            eq_usd_net = (eq_btc_net * p_s) if eq_btc_net is not None else None
            notional_btc_at_p = q_usd / p_s
            eq_ratio_gross = (eq_btc_gross / notional_btc_at_p) if eq_btc_gross is not None else None
            eq_ratio_net = (eq_btc_net / notional_btc_at_p) if eq_btc_net is not None else None
            # Cross-check inverse short ratio identity against coinm_math
            if side_sign < 0.0 and b_init is not None and eq_ratio_gross is not None:
                ratio_ref = inverse_short_equity_to_notional(b_init, q_usd, entry, p_s)
                assert abs(eq_ratio_gross - ratio_ref) < 1e-12, "Inverse equity_to_notional mismatch"
            shock_rows.append({
                "shock_pct": round(s_frac * 100.0, 1),
                "shocked_price_usd": clean_float(p_s, 4),
                "gross_pnl_btc": clean_float(pnl_btc, 8),
                "gross_pnl_usd_equiv": clean_float(pnl_btc * p_s, 4),
                "net_pnl_btc": clean_float(net_pnl_btc, 8),
                "net_pnl_usd_equiv": clean_float(net_pnl_btc * p_s, 4) if net_pnl_btc is not None else None,
                "equity_btc_gross": clean_float(eq_btc_gross, 8),
                "equity_btc_net": clean_float(eq_btc_net, 8),
                "equity_usd_gross": clean_float(eq_usd_gross, 4),
                "equity_usd_net": clean_float(eq_usd_net, 4),
                "equity_to_notional_gross": clean_float(eq_ratio_gross, 6),
                "equity_to_notional_net": clean_float(eq_ratio_net, 6),
            })

        liq_section = _compute_inverse_liquidation(
            side_sign=side_sign,
            entry_price=entry,
            q_usd=q_usd,
            position=pos,
            costs=costs,
            entry_cost_btc=entry_cost_btc,
            horizon_label=h_label,
        )

        # Explicitly flag under-collateralized 1x short after fee deduction
        under_collat_flag = False
        if side_sign < 0.0 and b_init is not None and (b_init - entry_cost_btc) < (q_usd / entry):
            under_collat_flag = True
            caveats.append("INVERSE_SHORT_COLLATERAL_BELOW_Q_OVER_ENTRY_AFTER_FEES")

        return AssessmentBlock(
            status=OutputStatus.VALID.value,
            dependencies=deps,
            data={
                "contract_model": "INVERSE_COIN_M",
                "position_summary": {
                    "side_for_calculation_only": pos.side,
                    "entry_price_usd": clean_float(entry, 4),
                    "entry_price_provenance": "USER_SUPPLIED_HYPOTHETICAL_NOT_OBSERVED_MARKET_PRICE",
                    "observed_market_price_available": observed_market_price_available,
                    "notional_usd": clean_float(q_usd, 4),
                    "initial_notional_btc": clean_float(entry_notional_btc, 8),
                    "collateral_initial_btc": clean_float(b_init, 8),
                    "margin_model": pos.margin_model,
                    "contract_rounding": rounding_info,
                    "under_collateralized_1x_short_flag": under_collat_flag,
                    "separate_spot_hedge_pool_assumed": False,
                },
                "risk_reward_geometry": rr_section,
                "break_even_win_rate": be_section,
                "funding_and_holding_costs": funding_section,
                "price_shock_grid": {
                    "unit_pnl": "btc",
                    "unit_price": "usd",
                    "shocks": shock_rows,
                },
                "liquidation_boundary": liq_section,
            },
            caveats=tuple(caveats),
            abstention_reasons=tuple(abstentions),
        )

    # -----------------------------------------------------------------------
    # Branch 2: Spot & Linear USD-M Perpetual (C4)
    # -----------------------------------------------------------------------
    qty_base = pos.quantity_base
    if qty_base is None and pos.notional_usd is not None:
        qty_base = pos.notional_usd / entry
    if qty_base is None or qty_base <= 0.0:
        return AssessmentBlock(
            status=OutputStatus.INSUFFICIENT_DATA.value,
            dependencies=deps,
            data={"reason": "Requires explicit positive quantity_base or notional_usd."},
            caveats=tuple(caveats),
            abstention_reasons=("MISSING_POSITION_QUANTITY_OR_NOTIONAL",),
        )

    entry_notional = qty_base * entry
    initial_margin = pos.collateral_amount
    if initial_margin is None:
        if is_spot and pos.margin_model == MarginModel.CASH_SPOT.value and side_sign > 0.0:
            initial_margin = entry_notional
        elif pos.leverage is not None:
            initial_margin = entry_notional / pos.leverage

    entry_cost_quote = entry_notional * (entry_fee_r + entry_slip_r + half_spread_r) if has_exec_costs else 0.0
    funding_cost_quote = entry_notional * funding_holding_cost_fraction if funding_net_available else None

    def _lin_pnl(price: float) -> float:
        return side_sign * qty_base * (price - entry)

    def _lin_exit_cost(price: float, exit_fee: float, exit_slip: float) -> float:
        return (qty_base * price) * (exit_fee + exit_slip + half_spread_r)

    rr_section = {
        "entry_to_stop_distance_abs": clean_float(abs(entry - sl), 4) if sl_valid and sl is not None else None,
        "entry_to_stop_distance_pct": clean_float(abs(entry - sl) / entry * 100.0, 4) if sl_valid and sl is not None else None,
        "entry_to_target_distance_abs": clean_float(abs(tp - entry), 4) if tp_valid and tp is not None else None,
        "entry_to_target_distance_pct": clean_float(abs(tp - entry) / entry * 100.0, 4) if tp_valid and tp is not None else None,
        "sl_vs_historical_excursion": _sl_vs_history(abs(entry - sl) / entry if sl_valid and sl is not None else None),
    }

    if sl_valid and tp_valid and sl is not None and tp is not None:
        gross_gain = _lin_pnl(tp)
        gross_loss_mag = -_lin_pnl(sl)
        rr_section["gross_reward_risk_ratio"] = _metric(
            gross_gain / gross_loss_mag if gross_loss_mag > 0 else None,
            unit="ratio_quote_payoff",
            horizon=h_label,
            coverage="deterministic_from_inputs",
            value_role=ValueRole.DETERMINISTIC_SCENARIO,
            digits=4,
        )
        if has_exec_costs:
            tp_exec_cost = entry_cost_quote + _lin_exit_cost(tp, tp_exit_fee_r, tp_slip_r)
            sl_exec_cost = entry_cost_quote + _lin_exit_cost(sl, sl_exit_fee_r, sl_slip_r)
            net_gain_ex_funding = gross_gain - tp_exec_cost
            net_loss_ex_funding = gross_loss_mag + sl_exec_cost

            rr_section["branch_execution_costs_quote"] = {
                "entry_cost_quote": clean_float(entry_cost_quote, 6),
                "tp_total_exec_cost_quote": clean_float(tp_exec_cost, 6),
                "sl_total_exec_cost_quote": clean_float(sl_exec_cost, 6),
            }
            rr_section["net_reward_risk_ratio_ex_funding"] = _metric(
                net_gain_ex_funding / net_loss_ex_funding if (net_gain_ex_funding > 0 and net_loss_ex_funding > 0) else None,
                unit="ratio_quote_payoff",
                horizon=h_label,
                coverage="deterministic_from_inputs",
                value_role=ValueRole.DETERMINISTIC_SCENARIO,
                status=OutputStatus.VALID if (net_gain_ex_funding > 0 and net_loss_ex_funding > 0) else OutputStatus.INSUFFICIENT_DATA,
                digits=4,
            )

            # Funding-adjusted net geometry (USD-M perp degrades ONLY this sub-field if funding missing)
            if is_um and not funding_net_available:
                net_gain_final = None
                net_loss_final = None
                rr_section["net_reward_risk_ratio_funding_adjusted"] = _metric(
                    None,
                    unit="ratio_quote_payoff",
                    horizon=h_label,
                    coverage="funding_unavailable",
                    value_role=ValueRole.DETERMINISTIC_SCENARIO,
                    status=OutputStatus.INSUFFICIENT_DATA,
                    caveats=("FUNDING_UNAVAILABLE_EX_FUNDING_GEOMETRY_REMAINS_VALID",),
                )
            else:
                fc = funding_cost_quote if funding_cost_quote is not None else 0.0
                net_gain_final = net_gain_ex_funding - fc
                net_loss_final = net_loss_ex_funding + fc
                rr_section["net_reward_risk_ratio_funding_adjusted"] = _metric(
                    net_gain_final / net_loss_final if (net_gain_final > 0 and net_loss_final > 0) else None,
                    unit="ratio_quote_payoff",
                    horizon=h_label,
                    coverage="deterministic_from_inputs",
                    value_role=ValueRole.DETERMINISTIC_SCENARIO,
                    status=OutputStatus.VALID if (net_gain_final > 0 and net_loss_final > 0) else OutputStatus.INSUFFICIENT_DATA,
                    digits=4,
                )
        else:
            net_gain_ex_funding = None
            net_loss_ex_funding = None
            net_gain_final = None
            net_loss_final = None
            rr_section["net_reward_risk_ratio_ex_funding"] = _metric(
                None,
                unit="ratio_quote_payoff",
                horizon=h_label,
                coverage="costs_unavailable",
                value_role=ValueRole.DETERMINISTIC_SCENARIO,
                status=OutputStatus.INSUFFICIENT_DATA,
            )

        be_section = _evaluate_break_even(
            gross_gain=gross_gain,
            gross_loss_mag=gross_loss_mag,
            net_gain=net_gain_ex_funding,
            net_loss_mag=net_loss_ex_funding,
            unit="quote_currency",
            horizon_label=h_label,
            cost_available=has_exec_costs,
            extra_caveats=("LINEAR_EX_FUNDING_EXECUTION_COSTS",) if is_um else (),
        )
        if is_um:
            be_section["funding_adjusted_net_break_even"] = _evaluate_break_even(
                gross_gain=gross_gain,
                gross_loss_mag=gross_loss_mag,
                net_gain=net_gain_final,
                net_loss_mag=net_loss_final,
                unit="quote_currency",
                horizon_label=h_label,
                cost_available=(has_exec_costs and funding_net_available),
                extra_caveats=("INCLUDES_ASSUMED_HOLDING_FUNDING_COST",),
            )["net_break_even_win_rate"]
    else:
        be_section = {
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "reason": "Requires valid stop_loss_price and take_profit_price for break-even calculation.",
        }

    # Shock grid (C3 + C4)
    shock_rows = []
    for s_frac in SHOCK_GRID_FRACTIONS:
        p_s = entry * (1.0 + s_frac)
        pnl_q = _lin_pnl(p_s)
        exit_c = _lin_exit_cost(p_s, sl_exit_fee_r, sl_slip_r) if has_exec_costs else 0.0
        tot_exec_c = (entry_cost_quote + exit_c) if has_exec_costs else None
        net_pnl_ex_f = (pnl_q - tot_exec_c) if tot_exec_c is not None else None
        eq_gross = (initial_margin + pnl_q) if initial_margin is not None else None
        eq_net = (initial_margin + net_pnl_ex_f) if (initial_margin is not None and net_pnl_ex_f is not None) else None
        eq_ratio = (eq_gross / (qty_base * p_s)) if eq_gross is not None else None
        shock_rows.append({
            "shock_pct": round(s_frac * 100.0, 1),
            "shocked_price_quote": clean_float(p_s, 4),
            "gross_pnl_quote": clean_float(pnl_q, 4),
            "net_pnl_ex_funding_quote": clean_float(net_pnl_ex_f, 4),
            "equity_quote_gross": clean_float(eq_gross, 4),
            "equity_quote_net_ex_funding": clean_float(eq_net, 4),
            "equity_to_notional_gross": clean_float(eq_ratio, 6),
        })

    liq_section = _compute_linear_liquidation(
        side_sign=side_sign,
        entry_price=entry,
        qty_base=qty_base,
        position=pos,
        costs=costs,
        entry_cost_quote=entry_cost_quote,
        horizon_label=h_label,
    )

    return AssessmentBlock(
        status=OutputStatus.VALID.value,
        dependencies=deps,
        data={
            "contract_model": "SPOT_CASH" if is_spot else "LINEAR_USD_M",
            "position_summary": {
                "side_for_calculation_only": pos.side,
                "entry_price_quote": clean_float(entry, 4),
                "entry_price_provenance": "USER_SUPPLIED_HYPOTHETICAL_NOT_OBSERVED_MARKET_PRICE",
                "observed_market_price_available": observed_market_price_available,
                "quantity_base": clean_float(qty_base, 8),
                "entry_notional_quote": clean_float(entry_notional, 4),
                "initial_margin_quote": clean_float(initial_margin, 4),
                "margin_model": pos.margin_model,
            },
            "risk_reward_geometry": rr_section,
            "break_even_win_rate": be_section,
            "funding_and_holding_costs": funding_section,
            "price_shock_grid": {
                "unit_pnl": "quote_currency",
                "unit_price": "quote_currency",
                "shocks": shock_rows,
            },
            "liquidation_boundary": liq_section,
        },
        caveats=tuple(caveats),
        abstention_reasons=tuple(abstentions),
    )


# ---------------------------------------------------------------------------
# P1-D: Graceful Degradation & Full RiskProfileAssessment Assembly
# ---------------------------------------------------------------------------


def assess_risk_profile(
    request: RiskProfileRequest,
    *,
    bar_series: BarSeries | None = None,
    derivatives_snapshot: DerivativesSnapshot | None = None,
    min_excursion_observations: int = DEFAULT_MIN_NON_OVERLAPPING_EXCURSION_OBS,
    reject_on_future_bar: bool = False,
) -> RiskProfileAssessment:
    """Assemble the complete 4-block P1 Descriptive-Only Risk & Scenario Profile.

    Enforces strict instrument isolation, causal PIT filtering, independent graceful
    degradation across all 4 blocks, and zero calibrated-probability / trade-signal claims.
    """
    inst = request.instrument
    h_enum = request.horizon_enum
    as_of_ms = request.as_of_ms
    top_caveats: list[str] = [
        "PRODUCT_MODE_RISK_INTELLIGENCE_DESCRIPTIVE_ONLY",
        "CALIBRATED_FORECASTS_NOT_AUTHORIZED",
        "BUY_SELL_HOLD_RECOMMENDATIONS_NOT_AUTHORIZED",
        "LIVE_TRADING_DISABLED",
    ]
    top_abstentions: list[str] = []

    # -----------------------------------------------------------------------
    # 1. Validate Market Bars & Build Block 1 (`pit_data_health`)
    # -----------------------------------------------------------------------
    filtered: FilteredBarResult | None = None
    if bar_series is not None:
        filtered = validate_and_filter_bars(
            bar_series,
            request,
            reject_on_future_bar=reject_on_future_bar,
        )

    # Validate derivatives snapshot instrument match & causal availability (fail closed!)
    if derivatives_snapshot is not None and not derivatives_snapshot.instrument.matches(inst):
        raise InstrumentMismatchError(
            f"DerivativesSnapshot instrument {derivatives_snapshot.instrument.canonical_key!r} "
            f"does not match requested instrument {inst.canonical_key!r}."
        )
    snap_avail_ok = False
    if derivatives_snapshot is not None:
        snap_ts_str = derivatives_snapshot.available_at_utc or derivatives_snapshot.observed_at_utc
        if snap_ts_str is None:
            snap_avail_ok = True
        else:
            snap_ms = parse_utc_iso_to_ms(snap_ts_str)
            snap_avail_ok = (
                snap_ms <= as_of_ms
                and (not request.historical_replay_mode or snap_ms < HISTORICAL_REPLAY_CUTOFF_MS)
            )
    snap_mark = derivatives_snapshot.mark_price if (derivatives_snapshot and snap_avail_ok) else None
    snap_index = derivatives_snapshot.index_price if (derivatives_snapshot and snap_avail_ok) else None
    snap_oi = derivatives_snapshot.open_interest_base if (derivatives_snapshot and snap_avail_ok) else None
    snap_dvol = derivatives_snapshot.dvol_30d_pct if (derivatives_snapshot and snap_avail_ok) else None

    # -----------------------------------------------------------------------
    # 2. Build Block 3 (`derivatives_context`) early so funding status informs health/geometry
    # -----------------------------------------------------------------------
    latest_funding_rate_8h: float | None = None
    funding_is_stale: bool | None = None
    deriv_deps = {
        "instrument_identity": DependencyClass.REQUIRED.value,
        "funding_observations": (
            DependencyClass.REQUIRED.value
            if inst.instrument_type == InstrumentType.USD_M_PERPETUAL.value
            else DependencyClass.NOT_APPLICABLE.value
        ),
        "mark_index_oi_dvol": DependencyClass.OPTIONAL.value,
    }
    if inst.instrument_type != InstrumentType.USD_M_PERPETUAL.value:
        has_valid_snap = derivatives_snapshot is not None and snap_avail_ok
        deriv_block = AssessmentBlock(
            status=OutputStatus.VALID.value if has_valid_snap else OutputStatus.INSUFFICIENT_DATA.value,
            dependencies=deriv_deps,
            data={
                "funding_applicability": DependencyClass.NOT_APPLICABLE.value,
                "note": (
                    "Perpetual funding is NOT_APPLICABLE for Spot / COIN-M delivery instruments."
                ),
                "mark_price": clean_float(snap_mark, 4),
                "index_price": clean_float(snap_index, 4),
            },
            caveats=("PERPETUAL_FUNDING_NOT_APPLICABLE",),
            abstention_reasons=(
                ()
                if has_valid_snap
                else (
                    ("DERIVATIVES_SNAPSHOT_NOT_AVAILABLE_AT_AS_OF",)
                    if derivatives_snapshot is not None
                    else ("NO_DERIVATIVES_SNAPSHOT_FOR_INSTRUMENT",)
                )
            ),
        )
    else:
        if derivatives_snapshot is None:
            deriv_block = AssessmentBlock(
                status=OutputStatus.INSUFFICIENT_DATA.value,
                dependencies=deriv_deps,
                data={"reason": "No derivatives/funding snapshot available for requested USD-M instrument."},
                abstention_reasons=("MISSING_DERIVATIVES_CONTEXT",),
            )
        else:
            eligible_funding = [
                f for f in derivatives_snapshot.funding_observations
                if f.instrument.matches(inst)
                and f.available_at_ms <= as_of_ms
                and (not request.historical_replay_mode or f.funding_time_ms < HISTORICAL_REPLAY_CUTOFF_MS)
            ]
            eligible_funding.sort(key=lambda f: f.funding_time_ms)
            if not eligible_funding:
                funding_is_stale = True
                deriv_block = AssessmentBlock(
                    status=OutputStatus.INSUFFICIENT_DATA.value,
                    dependencies=deriv_deps,
                    data={
                        "reason": "No causally available funding observations at as_of_utc.",
                        "mark_price": clean_float(snap_mark, 4),
                        "index_price": clean_float(snap_index, 4),
                    },
                    abstention_reasons=("NO_ELIGIBLE_FUNDING_OBSERVATIONS",),
                )
            else:
                latest_f = eligible_funding[-1]
                latest_funding_rate_8h = latest_f.funding_rate_per_8h
                # Settled funding arrives every 8h; stale if older than max(max_data_age, 8h + 15m) for settled
                settled_max_age_ms = max(request.max_data_age_seconds * 1000, (8 * 3600 + 900) * 1000)
                f_age_ms = as_of_ms - latest_f.available_at_ms
                funding_is_stale = (
                    derivatives_snapshot.is_stale
                    if derivatives_snapshot.is_stale is not None
                    else (f_age_ms > settled_max_age_ms)
                )
                basis_bps = None
                if snap_mark is not None and snap_index is not None and snap_index > 0:
                    basis_bps = ((snap_mark / snap_index) - 1.0) * 10_000.0
                deriv_status = OutputStatus.INSUFFICIENT_DATA if funding_is_stale else OutputStatus.VALID
                deriv_block = AssessmentBlock(
                    status=deriv_status.value,
                    dependencies=deriv_deps,
                    data={
                        "latest_funding_rate_per_8h": _metric(
                            latest_f.funding_rate_per_8h,
                            unit="fraction_per_8h",
                            horizon="8H",
                            coverage=f"n_obs={len(eligible_funding)}; latest={format_utc_ms(latest_f.funding_time_ms)}",
                            value_role=ValueRole.OBSERVATIONAL_TELEMETRY,
                            status=deriv_status,
                            caveats=("OBSERVED_FUNDING_NOT_GUARANTEED_FUTURE_FUNDING",),
                            digits=8,
                        ),
                        "latest_funding_bps_per_8h": _metric(
                            latest_f.funding_rate_per_8h * 10_000.0,
                            unit="bps_per_8h",
                            horizon="8H",
                            coverage=f"latest={format_utc_ms(latest_f.funding_time_ms)}",
                            value_role=ValueRole.OBSERVATIONAL_TELEMETRY,
                            status=deriv_status,
                            digits=4,
                        ),
                        "funding_is_stale": funding_is_stale,
                        "funding_age_seconds": clean_float(f_age_ms / 1000.0, 2),
                        "mark_index_basis_bps": _metric(
                            basis_bps,
                            unit="bps",
                            horizon="point_in_time",
                            coverage=derivatives_snapshot.source_identity,
                            value_role=ValueRole.OBSERVATIONAL_TELEMETRY,
                            status=OutputStatus.VALID if basis_bps is not None else OutputStatus.INSUFFICIENT_DATA,
                            digits=3,
                        ),
                        "open_interest_base": _metric(
                            snap_oi,
                            unit="base_asset",
                            horizon="point_in_time",
                            coverage=derivatives_snapshot.source_identity,
                            value_role=ValueRole.OBSERVATIONAL_TELEMETRY,
                            status=OutputStatus.VALID if snap_oi is not None else OutputStatus.INSUFFICIENT_DATA,
                            digits=4,
                        ),
                        "dvol_30d_pct": _metric(
                            snap_dvol,
                            unit="pct_annualized_30d_iv",
                            horizon="30D",
                            coverage=derivatives_snapshot.source_identity,
                            value_role=ValueRole.OBSERVATIONAL_TELEMETRY,
                            status=OutputStatus.VALID if snap_dvol is not None else OutputStatus.INSUFFICIENT_DATA,
                            caveats=("30D_IV_INDEX_DO_NOT_EQUATE_TO_1D_OR_3D_RV",),
                            digits=3,
                        ),
                        "provenance": {
                            "source_identity": derivatives_snapshot.source_identity,
                            "data_provenance": derivatives_snapshot.data_provenance,
                            "observed_at_utc": (
                                derivatives_snapshot.observed_at_utc
                                if snap_avail_ok
                                else format_utc_ms(latest_f.funding_time_ms)
                            ),
                            "available_at_utc": format_utc_ms(latest_f.available_at_ms),
                        },
                    },
                    caveats=("OBSERVED_FUNDING_NOT_GUARANTEED_FUTURE_FUNDING",),
                    abstention_reasons=("STALE_FUNDING_OBSERVATION",) if funding_is_stale else (),
                )

    # -----------------------------------------------------------------------
    # Build Block 1 (`pit_data_health`)
    # -----------------------------------------------------------------------
    health_deps = {
        "instrument_identity": DependencyClass.REQUIRED.value,
        "as_of_utc": DependencyClass.REQUIRED.value,
        "price_bar_series": DependencyClass.REQUIRED.value,
        "derivatives_context": DependencyClass.OPTIONAL.value,
    }
    if filtered is None or not filtered.bars:
        health_block = AssessmentBlock(
            status=OutputStatus.INSUFFICIENT_DATA.value,
            dependencies=health_deps,
            data={
                "price_anchor_available": False,
                "last_close_price": None,
                "is_stale": True,
                "coverage_ratio": 0.0,
                "funding_coverage_warning": (
                    inst.instrument_type == InstrumentType.USD_M_PERPETUAL.value
                    and deriv_block.status != OutputStatus.VALID.value
                ),
                "rejected_future_or_incomplete_bars": filtered.rejected_future_or_incomplete if filtered else 0,
                "rejected_post_cutoff_bars": filtered.rejected_post_cutoff if filtered else 0,
            },
            caveats=("NO_CLOSED_PRICE_BARS_AVAILABLE_FOR_REQUESTED_INSTRUMENT",),
            abstention_reasons=("MISSING_MATCHING_INSTRUMENT_PRICE_DATA",),
        )
    else:
        health_warnings: list[str] = []
        if filtered.is_stale:
            health_warnings.append("PRICE_DATA_STALE_EXCEEDS_MAX_DATA_AGE_SECONDS")
        if filtered.missing_bars > 0:
            health_warnings.append(f"MISSING_BARS_DETECTED_{filtered.missing_bars}")
        funding_warn = (
            inst.instrument_type == InstrumentType.USD_M_PERPETUAL.value
            and deriv_block.status != OutputStatus.VALID.value
        )
        if funding_warn:
            health_warnings.append("OPTIONAL_FUNDING_COVERAGE_MISSING_OR_STALE")
        health_status = OutputStatus.INSUFFICIENT_DATA if filtered.is_stale else OutputStatus.VALID
        health_block = AssessmentBlock(
            status=health_status.value,
            dependencies=health_deps,
            data={
                "price_anchor_available": True,
                "last_close_price": _metric(
                    filtered.last_close_price,
                    unit="price",
                    horizon="point_in_time",
                    coverage=f"n_bars={len(filtered.bars)}; coverage_ratio={filtered.provenance.coverage_ratio}",
                    value_role=ValueRole.OBSERVATIONAL_TELEMETRY,
                    status=health_status,
                    digits=4,
                ),
                "observed_at_utc": filtered.provenance.observed_at_utc,
                "available_at_utc": filtered.provenance.available_at_utc,
                "last_closed_bar_utc": filtered.provenance.last_closed_bar_utc,
                "source_identity": filtered.provenance.source_identity,
                "data_provenance": filtered.provenance.data_provenance,
                "is_stale": filtered.is_stale,
                "max_data_age_seconds": request.max_data_age_seconds,
                "coverage_ratio": filtered.provenance.coverage_ratio,
                "closed_bars_loaded": len(filtered.bars),
                "missing_bars": filtered.missing_bars,
                "duplicate_bars_dropped": filtered.duplicate_bars_dropped,
                "rejected_future_or_incomplete_bars": filtered.rejected_future_or_incomplete,
                "rejected_post_cutoff_bars": filtered.rejected_post_cutoff,
                "funding_coverage_warning": funding_warn,
            },
            caveats=tuple(health_warnings),
            abstention_reasons=("STALE_PRICE_BARS",) if filtered.is_stale else (),
        )

    # -----------------------------------------------------------------------
    # 3. Build Block 2 (`historical_volatility_excursion`)
    # -----------------------------------------------------------------------
    hist_deps = {
        "instrument_identity": DependencyClass.REQUIRED.value,
        "closed_historical_bars": DependencyClass.REQUIRED.value,
        "ewma_baseline_eligibility": DependencyClass.OPTIONAL.value,
    }
    excursion_dict: dict[str, Any] | None = None
    if filtered is None or not filtered.bars or bar_series is None:
        hist_block = AssessmentBlock(
            status=OutputStatus.INSUFFICIENT_DATA.value,
            dependencies=hist_deps,
            data={
                "realized_volatility": {"status": OutputStatus.INSUFFICIENT_DATA.value},
                "historical_excursion": {"status": OutputStatus.INSUFFICIENT_DATA.value},
                "ewma_reference": compute_ewma_reference(inst, h_enum, (), FIVE_MIN_MS),
                "calibrated_probability_forecast": {
                    "status": OutputStatus.NOT_AUTHORIZED.value,
                    "reason": "Calibrated forecasts are NOT_AUTHORIZED in P1.",
                },
            },
            caveats=("NO_SYNTHETIC_HISTORICAL_PERCENTILES",),
            abstention_reasons=("INSUFFICIENT_HISTORICAL_BARS",),
        )
    else:
        cov_lbl = f"coverage_ratio={filtered.provenance.coverage_ratio}"
        rv_dict = compute_realized_volatility(
            filtered.bars, bar_series.bar_interval_ms, h_enum, coverage_label=cov_lbl
        )
        excursion_dict = compute_excursion_distribution(
            filtered.bars,
            bar_series.bar_interval_ms,
            h_enum,
            as_of_ms,
            publication_lag_ms=bar_series.publication_lag_ms,
            data_provenance=bar_series.data_provenance,
            min_observations=min_excursion_observations,
        )
        ewma_dict = compute_ewma_reference(inst, h_enum, filtered.bars, bar_series.bar_interval_ms)

        hist_valid = (
            rv_dict.get("status") == OutputStatus.VALID.value
            and excursion_dict.get("status") == OutputStatus.VALID.value
        )
        hist_abst: list[str] = []
        if rv_dict.get("status") != OutputStatus.VALID.value:
            hist_abst.append("INSUFFICIENT_CONTIGUOUS_BARS_FOR_RV")
        if excursion_dict.get("status") != OutputStatus.VALID.value:
            hist_abst.append("INSUFFICIENT_MATURED_WINDOWS_FOR_EXCURSION_DISTRIBUTION")
        hist_status = OutputStatus.VALID if hist_valid else OutputStatus.INSUFFICIENT_DATA
        hist_block = AssessmentBlock(
            status=hist_status.value,
            dependencies=hist_deps,
            data={
                "realized_volatility": rv_dict,
                "historical_excursion": excursion_dict,
                "ewma_reference": ewma_dict,
                "calibrated_probability_forecast": {
                    "status": OutputStatus.NOT_AUTHORIZED.value,
                    "reason": "Calibrated stop-hit or tail-move probabilities are NOT_AUTHORIZED in P1.",
                },
                "har_rv_comparison": {
                    "status": "BENCHMARK_NOT_EVALUABLE",
                    "reason": "Blinded HAR-RV forward outcomes are strictly off-limits in P1.",
                },
            },
            caveats=(
                "HISTORICAL_DIAGNOSTIC_DESCRIPTION_NOT_CLEAN_OOS",
                "OHLC_CANNOT_ORDER_SAME_BAR_DUAL_BARRIERS",
            ),
            abstention_reasons=tuple(hist_abst),
        )

    # -----------------------------------------------------------------------
    # 4. Build Block 4 (`deterministic_scenario_geometry`)
    # -----------------------------------------------------------------------
    has_market_price = filtered is not None and filtered.last_close_price is not None and not filtered.is_stale
    geom_block = compute_scenario_geometry(
        request,
        historical_excursion_block=excursion_dict,
        observed_funding_rate_per_8h=latest_funding_rate_8h,
        observed_funding_is_stale=funding_is_stale,
        observed_market_price_available=has_market_price,
    )

    # -----------------------------------------------------------------------
    # Overall Validity & Scope Rule (Check 1 — Market-Linked vs Hypothetical-Only):
    # User-supplied entry prices may support pure hypothetical scenario geometry
    # (deterministic_scenario_geometry.status == VALID), but MUST NEVER substitute
    # for missing/stale observed market price observations to produce a misleading
    # overall_validity == VALID market-linked assessment.
    # -----------------------------------------------------------------------
    has_scenario_anchor = request.hypothetical_position is not None and geom_block.status == OutputStatus.VALID.value
    if has_market_price:
        overall = OutputStatus.VALID
        scope = AssessmentScope.MARKET_LINKED
    elif has_scenario_anchor:
        overall = OutputStatus.INSUFFICIENT_DATA
        scope = AssessmentScope.HYPOTHETICAL_SCENARIO_ONLY
        top_caveats.append("HYPOTHETICAL_SCENARIO_ONLY_NO_OBSERVED_MARKET_PRICE")
        top_abstentions.append("MISSING_OR_STALE_OBSERVED_MARKET_PRICE_HYPOTHETICAL_SCENARIO_ONLY")
    else:
        overall = OutputStatus.INSUFFICIENT_DATA
        scope = AssessmentScope.UNAVAILABLE
        top_abstentions.append("NO_VALID_OBSERVED_MARKET_PRICE_OR_SCENARIO_INPUT")

    prov_summary = {
        "instrument_key": inst.canonical_key,
        "assessment_scope": scope.value,
        "observed_market_price_available": has_market_price,
        "scenario_entry_price_provenance": (
            "USER_SUPPLIED_HYPOTHETICAL_NOT_OBSERVED_MARKET_PRICE"
            if request.hypothetical_position is not None
            else None
        ),
        "historical_replay_mode": request.historical_replay_mode,
        "historical_replay_cutoff_utc": HISTORICAL_REPLAY_CUTOFF_UTC if request.historical_replay_mode else None,
        "bar_source": filtered.provenance.source_identity if filtered else None,
        "bar_data_provenance": filtered.provenance.data_provenance if filtered else None,
        "derivatives_source": derivatives_snapshot.source_identity if derivatives_snapshot else None,
        "har_rv_forward_accessed": False,
        "db_write_performed": False,
    }
    aid = compute_assessment_id(request, provenance_tag=str(prov_summary["bar_source"] or "none"))

    return RiskProfileAssessment(
        schema_version=SCHEMA_VERSION,
        assessment_id=aid,
        as_of_utc=format_utc_ms(as_of_ms),
        instrument=inst,
        horizon=request.horizon,
        overall_validity=overall.value,
        assessment_scope=scope.value,
        pit_data_health=health_block,
        historical_volatility_excursion=hist_block,
        derivatives_context=deriv_block,
        deterministic_scenario_geometry=geom_block,
        caveats=tuple(top_caveats),
        abstention_reasons=tuple(top_abstentions),
        provenance=prov_summary,
    )


# ---------------------------------------------------------------------------
# Read-Only Local Archive & Native-PIT Loaders (Zero Network / Zero Writes)
# ---------------------------------------------------------------------------


def _parse_ym_from_zip_name(name: str) -> tuple[int, int] | None:
    stem = name[:-4] if name.lower().endswith(".zip") else name
    parts = stem.split("-")
    if len(parts) >= 2 and len(parts[-2]) == 4 and len(parts[-1]) == 2:
        try:
            return int(parts[-2]), int(parts[-1])
        except ValueError:
            return None
    return None


def _norm_ms(raw: str) -> int:
    v = int(raw.strip())
    if v > 10**14:
        return v // 1000
    if v < 10**11:
        return v * 1000
    return v


def load_local_historical_bars(
    instrument: InstrumentIdentity,
    as_of_utc: str,
    *,
    exports_root: Path,
    historical_replay_mode: bool = True,
    lookback_days: int = 730,
) -> BarSeries | None:
    """Load strictly matching local Binance 5m ZIP archives (read-only, zero cross-instrument fallback)."""
    as_of_ms = parse_utc_iso_to_ms(as_of_utc)
    if historical_replay_mode and as_of_ms >= HISTORICAL_REPLAY_CUTOFF_MS:
        raise CausalBoundaryError(
            f"Replay as_of_utc {as_of_utc} violates strict cutoff {HISTORICAL_REPLAY_CUTOFF_UTC}"
        )
    start_ms = as_of_ms - (lookback_days * DAY_MS)

    search_dirs: list[Path] = []
    if instrument == InstrumentIdentity("binance_um", InstrumentType.USD_M_PERPETUAL.value, "BTCUSDT"):
        search_dirs = [
            exports_root / "n5_historical_dev" / "archives" / "um_kline_5m",
            exports_root / "har_rv_parallel_eval" / "archives" / "um_kline_5m",
        ]
    elif instrument == InstrumentIdentity("binance_spot", InstrumentType.SPOT.value, "BTCUSDT"):
        search_dirs = [
            exports_root / "n5_historical_dev" / "archives" / "spot_kline_5m",
            exports_root / "f1_funding_carry" / "archives" / "spot_kline_5m",
        ]
    elif instrument.venue == "binance_coinm" and instrument.instrument_type == InstrumentType.COIN_M_DELIVERY.value:
        search_dirs = [
            exports_root / "slow_carry_gate2" / "archives" / "cm_klines_5m",
        ]
    else:
        # Strict non-substitution: ETH or unsupported venue/instrument returns None
        return None

    start_dt = datetime.fromtimestamp(start_ms / 1000.0, tz=timezone.utc)
    end_dt = datetime.fromtimestamp(as_of_ms / 1000.0, tz=timezone.utc)
    min_ym = (start_dt.year, start_dt.month)
    max_ym = (end_dt.year, end_dt.month)

    zip_map: dict[str, Path] = {}
    prefix = f"{instrument.symbol}-5m-"
    for d in search_dirs:
        if not d.is_dir():
            continue
        for zp in sorted(d.rglob(f"{prefix}*.zip")):
            ym = _parse_ym_from_zip_name(zp.name)
            if ym is not None:
                if ym < min_ym or ym > max_ym:
                    continue
                if historical_replay_mode and ym >= (2026, 12):
                    continue
            zip_map.setdefault(zp.name, zp)

    if not zip_map:
        return None

    bars_by_ot: dict[int, OhlcBar] = {}
    for zp in sorted(zip_map.values(), key=lambda p: p.name):
        with zipfile.ZipFile(zp, "r") as zf:
            csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if not csv_names:
                continue
            with zf.open(csv_names[0], "r") as fh:
                for row in csv.reader(io.TextIOWrapper(fh, encoding="utf-8", newline="")):
                    if not row or not row[0].strip().isdigit() or len(row) < 7:
                        continue
                    ot = _norm_ms(row[0])
                    ct = _norm_ms(row[6])
                    if ot < start_ms - FIVE_MIN_MS or ct >= as_of_ms:
                        continue
                    if historical_replay_mode and ct >= HISTORICAL_REPLAY_CUTOFF_MS:
                        continue
                    bars_by_ot[ot] = OhlcBar(
                        open_time_ms=ot,
                        close_time_ms=ct,
                        open=float(row[1]),
                        high=float(row[2]),
                        low=float(row[3]),
                        close=float(row[4]),
                    )

    if not bars_by_ot:
        return None

    ordered = tuple(bars_by_ot[k] for k in sorted(bars_by_ot))
    return BarSeries(
        instrument=instrument,
        bar_interval_ms=FIVE_MIN_MS,
        bars=ordered,
        source_identity=f"local_binance_5m_zip_archives({len(zip_map)}_files)",
        data_provenance="HISTORICAL_NON_NATIVE_PIT_ARCHIVE",
        publication_lag_ms=0,
    )


def load_local_historical_funding(
    instrument: InstrumentIdentity,
    as_of_utc: str,
    *,
    exports_root: Path,
    historical_replay_mode: bool = True,
) -> DerivativesSnapshot | None:
    """Load strictly matching local Binance USD-M settled funding ZIPs (read-only)."""
    if instrument != InstrumentIdentity("binance_um", InstrumentType.USD_M_PERPETUAL.value, "BTCUSDT"):
        return None
    as_of_ms = parse_utc_iso_to_ms(as_of_utc)
    if historical_replay_mode and as_of_ms >= HISTORICAL_REPLAY_CUTOFF_MS:
        raise CausalBoundaryError(
            f"Replay as_of_utc {as_of_utc} violates strict cutoff {HISTORICAL_REPLAY_CUTOFF_UTC}"
        )

    search_dirs = [
        exports_root / "f1_funding_carry" / "archives" / "fundingRate",
        exports_root / "n7_historical_derivatives" / "archives" / "fundingRate",
    ]
    end_dt = datetime.fromtimestamp(as_of_ms / 1000.0, tz=timezone.utc)
    max_ym = (end_dt.year, end_dt.month)

    zip_map: dict[str, Path] = {}
    for d in search_dirs:
        if not d.is_dir():
            continue
        for zp in sorted(d.glob(f"{instrument.symbol}-fundingRate-*.zip")):
            ym = _parse_ym_from_zip_name(zp.name)
            if ym is not None and ym <= max_ym:
                if historical_replay_mode and ym >= (2026, 12):
                    continue
                zip_map.setdefault(zp.name, zp)

    if not zip_map:
        return None

    # Read up to the 2 most recent matching months before as_of_utc for fast bounded loading
    recent_zips = sorted(zip_map.values(), key=lambda p: p.name)[-2:]
    obs_by_time: dict[int, FundingObservation] = {}
    for zp in recent_zips:
        with zipfile.ZipFile(zp, "r") as zf:
            csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
            if not csv_names:
                continue
            with zf.open(csv_names[0], "r") as fh:
                for row in csv.reader(io.TextIOWrapper(fh, encoding="utf-8", newline="")):
                    if not row or not row[0].strip().isdigit() or len(row) < 3:
                        continue
                    ftime = _norm_ms(row[0])
                    avail_ms = ftime + FUNDING_HISTORICAL_PUB_LAG_MS
                    if avail_ms > as_of_ms:
                        continue
                    if historical_replay_mode and avail_ms >= HISTORICAL_REPLAY_CUTOFF_MS:
                        continue
                    obs_by_time[ftime] = FundingObservation(
                        instrument=instrument,
                        funding_time_ms=ftime,
                        available_at_ms=avail_ms,
                        funding_rate_per_8h=float(row[2]),
                        funding_interval_hours=float(row[1]),
                        source_identity=f"local_binance_funding_zip({zp.name})",
                        data_provenance="HISTORICAL_NON_NATIVE_PIT_ARCHIVE",
                        is_settled=True,
                    )

    if not obs_by_time:
        return None
    ordered = tuple(obs_by_time[k] for k in sorted(obs_by_time))
    return DerivativesSnapshot(
        instrument=instrument,
        source_identity=f"local_binance_funding_zips({len(recent_zips)}_files)",
        data_provenance="HISTORICAL_NON_NATIVE_PIT_ARCHIVE",
        observed_at_utc=format_utc_ms(ordered[-1].funding_time_ms),
        available_at_utc=format_utc_ms(ordered[-1].available_at_ms),
        funding_observations=ordered,
    )


def load_native_pit_snapshot(
    instrument: InstrumentIdentity,
    evidence_root: Path,
    as_of_utc: str,
) -> DerivativesSnapshot | None:
    """Read strictly matching PIT telemetry from Native-PIT evidence root (mode=ro, response_received_ms <= as_of_ms).

    Queries SQLite directly with `response_received_ms <= as_of_ms` so future captures
    after `as_of_utc` can NEVER leak into mark/index/OI/DVOL/funding fields.
    Zero database writes; never touches HAR-RV forward databases.
    """
    if instrument != InstrumentIdentity("binance_um", InstrumentType.USD_M_PERPETUAL.value, "BTCUSDT"):
        return None
    from .dataset import _extract_observations, _open_readonly_db, _read_verified_blob

    as_of_ms = parse_utc_iso_to_ms(as_of_utc)
    root = Path(evidence_root).resolve()
    conn = _open_readonly_db(root)
    try:
        latest_by_stream: dict[str, tuple[int, dict[str, Any]]] = {}
        for sid in ("um_premium", "um_funding_settled", "um_oi_now", "deribit_dvol_btc"):
            row = conn.execute(
                """
                SELECT *
                FROM captures
                WHERE stream_id = ?
                  AND capture_status = 'SUCCESS'
                  AND response_received_ms IS NOT NULL
                  AND response_received_ms <= ?
                ORDER BY response_received_ms DESC
                LIMIT 1
                """,
                (sid, as_of_ms),
            ).fetchone()
            if row is None or not row["raw_blob_path"]:
                continue
            raw_bytes = _read_verified_blob(root, row["raw_blob_path"], row["raw_payload_sha256"])
            payload = json.loads(raw_bytes.decode("utf-8"))
            extracted = _extract_observations(row, payload)
            if not extracted:
                continue
            # Use latest element in extracted records (chronological order for series streams)
            _, _, _, vals, _ = extracted[-1]
            latest_by_stream[sid] = (int(row["response_received_ms"]), vals)
    finally:
        conn.close()

    if not latest_by_stream:
        return None

    funding_obs: list[FundingObservation] = []
    if "um_funding_settled" in latest_by_stream:
        obs_ms, vals = latest_by_stream["um_funding_settled"]
        fr = vals.get("funding_rate")
        if fr is not None:
            ftime_ms = int(vals.get("funding_time_ms") or obs_ms)
            funding_obs.append(
                FundingObservation(
                    instrument=instrument,
                    funding_time_ms=ftime_ms,
                    available_at_ms=obs_ms,
                    funding_rate_per_8h=float(fr),
                    funding_interval_hours=8.0,
                    source_identity=f"native_pit_ro({root.name}/um_funding_settled)",
                    data_provenance="NATIVE_PIT_OBSERVED",
                    is_settled=True,
                )
            )

    prem_vals = latest_by_stream.get("um_premium", (0, {}))[1]
    oi_vals = latest_by_stream.get("um_oi_now", (0, {}))[1]
    dvol_vals = latest_by_stream.get("deribit_dvol_btc", (0, {}))[1]
    max_obs_ms = max(t for t, _ in latest_by_stream.values())
    assert max_obs_ms <= as_of_ms

    return DerivativesSnapshot(
        instrument=instrument,
        source_identity=f"native_pit_ro({root.name})",
        data_provenance="NATIVE_PIT_OBSERVED",
        observed_at_utc=format_utc_ms(max_obs_ms),
        available_at_utc=format_utc_ms(max_obs_ms),
        funding_observations=tuple(funding_obs),
        mark_price=prem_vals.get("mark_price"),
        index_price=prem_vals.get("index_price"),
        open_interest_base=oi_vals.get("open_interest"),
        dvol_30d_pct=dvol_vals.get("close"),
    )


def build_risk_profile(
    request: RiskProfileRequest,
    *,
    exports_root: Path | None = None,
    evidence_root: Path | None = None,
    lookback_days: int = 730,
    min_excursion_observations: int = DEFAULT_MIN_NON_OVERLAPPING_EXCURSION_OBS,
) -> RiskProfileAssessment:
    """High-level read-only entry point loading local archives / Native-PIT without network calls."""
    bar_series: BarSeries | None = None
    deriv_snap: DerivativesSnapshot | None = None

    if exports_root is not None:
        bar_series = load_local_historical_bars(
            request.instrument,
            request.as_of_utc,
            exports_root=exports_root,
            historical_replay_mode=request.historical_replay_mode,
            lookback_days=lookback_days,
        )
        deriv_snap = load_local_historical_funding(
            request.instrument,
            request.as_of_utc,
            exports_root=exports_root,
            historical_replay_mode=request.historical_replay_mode,
        )

    if evidence_root is not None and not request.historical_replay_mode:
        pit_snap = load_native_pit_snapshot(request.instrument, evidence_root, request.as_of_utc)
        if pit_snap is not None:
            deriv_snap = pit_snap

    return assess_risk_profile(
        request,
        bar_series=bar_series,
        derivatives_snapshot=deriv_snap,
        min_excursion_observations=min_excursion_observations,
    )


def render_risk_profile_text(assessment: RiskProfileAssessment) -> str:
    """Concise human-readable text rendering of a P1 Descriptive-Only Risk Profile."""
    d = assessment.to_dict()
    lines = [
        f"=== Besttime-Crypto P1 Descriptive Risk & Scenario Profile ({d['as_of_utc']}) ===",
        f"Instrument: {assessment.instrument.canonical_key} | Horizon: {d['horizon']} | "
        f"Overall: {d['overall_validity']} | Scope: {d['assessment_scope']} | ID: {d['assessment_id']}",
        "Governance: DESCRIPTIVE_ONLY | Calibrated Forecasts: NOT_AUTHORIZED | "
        "Signals: DISABLED | Live Trading: DISABLED",
        "",
        f"[1. PIT Data Health] status={d['pit_data_health']['status']}",
    ]
    hd = d["pit_data_health"]["data"]
    if hd.get("price_anchor_available"):
        lines.append(
            f"  Last Close: {hd['last_close_price']['value']} | Last Bar: {hd['last_closed_bar_utc']} | "
            f"Stale: {hd['is_stale']} | Coverage: {hd['coverage_ratio']} | Missing: {hd['missing_bars']}"
        )
    else:
        lines.append("  Price Anchor: UNAVAILABLE (no proxy substitution)")

    hb = d["historical_volatility_excursion"]
    lines.append(f"\n[2. Historical Volatility & Excursion] status={hb['status']}")
    rv = hb["data"].get("realized_volatility") or {}
    if rv.get("status") == OutputStatus.VALID.value:
        lines.append(
            f"  Trailing {d['horizon']} RV: var={rv['realized_variance_horizon']['value']} | "
            f"std={rv['realized_std_horizon']['value']} | "
            f"ann_vol={rv['realized_vol_annualized_pct']['value']}%"
        )
    exc = hb["data"].get("historical_excursion") or {}
    if exc.get("status") == OutputStatus.VALID.value:
        ma = exc["distributions"]["max_abs_excursion"]
        at = exc["distributions"]["abs_terminal_return"]
        lines.append(
            f"  Excursions (n_nonov={exc['effective_non_overlapping_count']}, "
            f"{exc['bar_granularity_seconds']}s bars, {exc['historical_period_start_utc']}..{exc['historical_period_end_utc']}):"
        )
        lines.append(
            f"    |Terminal Ret|: P50={at['p50']['value']*100:.2f}% P80={at['p80']['value']*100:.2f}% "
            f"P90={at['p90']['value']*100:.2f}% P95={at['p95']['value']*100:.2f}%"
        )
        lines.append(
            f"    Max Abs Exc:    P50={ma['p50']['value']*100:.2f}% P80={ma['p80']['value']*100:.2f}% "
            f"P90={ma['p90']['value']*100:.2f}% P95={ma['p95']['value']*100:.2f}%"
        )
    ew = hb["data"].get("ewma_reference") or {}
    if ew.get("status") == OutputStatus.BASELINE_ONLY.value:
        lines.append(
            f"  EWMA Ref [BASELINE_ONLY / NOT_CALIBRATED]: "
            f"ann_vol={ew['ewma_annualized_vol_pct_reference']['value']}% "
            f"(vs RV_Persist={ew['rv_persistence_annualized_vol_pct']['value']}%)"
        )
    else:
        lines.append(f"  EWMA Ref: {ew.get('status')} ({ew.get('reason', 'n/a')})")

    db = d["derivatives_context"]
    lines.append(f"\n[3. Derivatives Context] status={db['status']}")
    if db["status"] == OutputStatus.VALID.value and "latest_funding_bps_per_8h" in db["data"]:
        lines.append(
            f"  Funding: {db['data']['latest_funding_bps_per_8h']['value']} bps/8h "
            f"(stale={db['data']['funding_is_stale']})"
        )
    else:
        lines.append(f"  Note: {db['data'].get('note') or db['data'].get('reason', 'n/a')}")

    gb = d["deterministic_scenario_geometry"]
    lines.append(f"\n[4. Deterministic Scenario Geometry] status={gb['status']}")
    if gb["status"] == OutputStatus.VALID.value:
        ps = gb["data"]["position_summary"]
        be = gb["data"]["break_even_win_rate"]
        liq = gb["data"]["liquidation_boundary"]
        lines.append(f"  Model: {gb['data']['contract_model']} | Side(calc): {ps['side_for_calculation_only']}")
        if "gross_break_even_win_rate" in be:
            g_be = be["gross_break_even_win_rate"]["value"]
            n_be = be["net_break_even_win_rate"]["value"]
            lines.append(
                f"  Break-Even Win Rate: gross={f'{g_be*100:.2f}%' if g_be is not None else 'N/A'} | "
                f"net={f'{n_be*100:.2f}%' if n_be is not None else be.get('net_reason')}"
            )
        liq_p = (liq.get("estimated_liquidation_price") or {}).get("value") if isinstance(liq.get("estimated_liquidation_price"), dict) else None
        lines.append(
            f"  ESTIMATED_LIQUIDATION_BOUNDARY: status={liq['status']} | "
            f"exists={liq.get('boundary_exists_in_positive_price_space')} | price={liq_p}"
        )
    else:
        lines.append(f"  Note: {gb['data'].get('reason', 'n/a')}")

    return "\n".join(lines)
