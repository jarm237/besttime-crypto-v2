"""P5-D0 offline phase/RV archive precheck. Read-only; stdout JSON only.

This is NOT a full D0/PIT acceptance test. Native-PIT source parity requires
separate operator field evidence; no disk writes, network, or forward-outcome reads.
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import sys
from time import perf_counter
from typing import Any

from .archive_verified import BAR_MS
from .p2_engine import _extract_matured_non_overlapping_windows
from .p5_c_historical_stats import _as_ohlc_bars, load_historical_archive_periods
from .p5_c1_archive_stats_cli import _rehash_source_receipts
from .risk_contract import Horizon
from .risk_geometry import _contiguous_trailing_rv

D = 288
DAY_MS = D * BAR_MS
N = 14_400
START = int(datetime(2026, 11, 1, tzinfo=timezone.utc).timestamp() * 1000)
CUTOFF = int(datetime(2026, 12, 21, tzinfo=timezone.utc).timestamp() * 1000)
SCRIPT_VERSION = "p5-d0-phase-rv-audit-v1"
POLICY_C_BOUNDARY = "UTC_PHASE_MATCHED_5M"
PLACEHOLDER_BOUNDARY = "TO_BE_SELECTED_BY_D0"
CANONICAL_SERIES_IDENTITY = (
    "binance_um",
    "usd_m_perpetual",
    "BTCUSDT",
    "TRADE_PRICE_KLINES",
    "5m",
    "/fapi/v1/klines",
    "24H",
)


def build_metric_descriptor(boundary_policy: str = POLICY_C_BOUNDARY) -> dict[str, Any]:
    """Return the exact 19-key canonical D0 semantic descriptor."""
    return {
        "version": "rv24h-comparability-v1",
        "venue": "binance_um",
        "instrument_type": "usd_m_perpetual",
        "symbol": "BTCUSDT",
        "feed": "TRADE_PRICE_KLINES",
        "source_endpoint": "/fapi/v1/klines",
        "bar_interval_ms": BAR_MS,
        "time_semantics": "UTC_5M_OPEN_AND_EXCLUSIVE_END_FULLY_CLOSED",
        "return": "LOG_CLOSE_OVER_PREVIOUS_CLOSE",
        "statistic": "SUM_288_SQUARED_LOG_RETURNS_RAW_VARIANCE",
        "sample_bars": D + 1,
        "return_count": D,
        "normalization": "NONE",
        "annualization": "NONE",
        "sqrt": False,
        "zero_volume_bars": "ALLOW_IF_VALID_CLOSED_POSITIVE_OHLC_AND_CONTIGUOUS",
        "missing_bars": "REJECT_NO_INTERPOLATION",
        "boundary_policy": boundary_policy,
        "ranking": "RIGHT_CONTINUOUS_ECDF_LE",
    }


def compute_metric_fingerprint(descriptor: Mapping[str, Any]) -> str:
    """Compute canonical sorted-key compact UTF-8 SHA-256 metric fingerprint."""
    canonical = json.dumps(
        dict(descriptor),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return sha256(canonical.encode("utf-8")).hexdigest()


POLICY_C_METRIC_FINGERPRINT_SHA256 = compute_metric_fingerprint(
    build_metric_descriptor(POLICY_C_BOUNDARY)
)
PLACEHOLDER_METRIC_FINGERPRINT_SHA256 = compute_metric_fingerprint(
    build_metric_descriptor(PLACEHOLDER_BOUNDARY)
)


@dataclass(frozen=True)
class NativeObservedBar:
    """Minimal research-only Native-PIT 5m bar observation for D0 contract checks."""

    open_time_ms: int
    close_time_ms: int
    close: float
    first_seen_ms: int
    provenance: str = "NATIVE_PIT_OBSERVED"
    request_started_ms: int | None = None


class ResearchArchiveReferenceStore:
    """Research-only immutable 288-phase reference holder with sticky invalidation.

    Simulates the D0 contract's archive-reference invariants without modifying
    P5-C2, P4, or authorizing D1 runtime cache implementation.
    """

    def __init__(
        self,
        *,
        generation_id: str | None,
        metric_fingerprint: str,
        phase_tables: Mapping[int, Sequence[float]] | None,
        cutoff_exclusive_ms: int = CUTOFF,
        initial_state: str = "AVAILABLE",
        initial_reason: str | None = None,
        integrity_probe: Callable[[], bool] | None = None,
    ) -> None:
        if initial_state not in ("AVAILABLE", "UNAVAILABLE", "INVALID_ARCHIVE"):
            raise ValueError(f"Unsupported archive state: {initial_state}")
        self.generation_id = generation_id
        self.metric_fingerprint = metric_fingerprint
        self.cutoff_exclusive_ms = cutoff_exclusive_ms
        self._state = initial_state
        self._reason = initial_reason
        self._sticky_invalidated = initial_state == "INVALID_ARCHIVE"
        self._integrity_probe = integrity_probe
        self._phase_tables: dict[Any, tuple[Any, ...]] | None = (
            {p: tuple(vals) for p, vals in phase_tables.items()}
            if phase_tables is not None else None
        )

    def check_state(self) -> tuple[str, str | None]:
        """Re-check archive integrity with sticky invalidation; never un-invalidate."""
        if self._state == "UNAVAILABLE":
            return "UNAVAILABLE", self._reason or "ARCHIVE_UNAVAILABLE"
        if self._sticky_invalidated or self._state == "INVALID_ARCHIVE":
            return "INVALID_ARCHIVE", self._reason or "ARCHIVE_CHANGED"
        if self._integrity_probe is not None:
            try:
                ok = bool(self._integrity_probe())
            except Exception:
                ok = False
            if not ok:
                self._sticky_invalidated = True
                self._state = "INVALID_ARCHIVE"
                self._reason = "ARCHIVE_CHANGED"
                return "INVALID_ARCHIVE", "ARCHIVE_CHANGED"
        return "AVAILABLE", None

    def get_phase_references(self, phase_id: int) -> tuple[float, ...] | None:
        state, _ = self.check_state()
        if state != "AVAILABLE" or self._phase_tables is None:
            return None
        if type(phase_id) is not int:
            return None
        refs = self._phase_tables.get(phase_id)
        if refs is None:
            return None
        validated: list[float] = []
        for val in refs:
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val < 0.0:
                return None
            validated.append(float(val))
        return tuple(validated)

    def validate_all_288_phases(self) -> tuple[bool, str | None]:
        if self._phase_tables is None or len(self._phase_tables) != D:
            return False, "REFERENCE_WINDOW_COVERAGE_FAILED"
        if any(type(k) is not int for k in self._phase_tables):
            return False, "INVALID_REFERENCE_RV"
        for p in range(D):
            refs = self._phase_tables.get(p)
            if refs is None or len(refs) != 49:
                return False, "REFERENCE_WINDOW_COVERAGE_FAILED"
            for val in refs:
                if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val < 0.0:
                    return False, "INVALID_REFERENCE_RV"
        return True, None


def _d0_fail_payload(
    status: str,
    reason_code: str,
    *,
    metric_fingerprint: str | None,
    generation_id: str | None,
    phase_id: int | None = None,
    window_end_exclusive_ms: int | None = None,
) -> dict[str, Any]:
    return {
        "status": status,
        "reason_code": reason_code,
        "percentile": None,
        "percentile_unrounded": None,
        "rank_count": None,
        "effective_n": None,
        "raw_rv": None,
        "formula": "RIGHT_CONTINUOUS_ECDF_LE_V1",
        "boundary_policy": POLICY_C_BOUNDARY,
        "phase_id": phase_id,
        "metric_fingerprint": metric_fingerprint,
        "generation_id": generation_id,
        "observation_window_end_exclusive_ms": window_end_exclusive_ms,
        "semantic_label": "HISTORICAL_DESCRIPTIVE_NOT_PREDICTIVE",
        "evaluation_scope": "RESEARCH_CONTRACT_ONLY_NOT_D1_RUNTIME",
        "d1_authorized": False,
        "live_trading": "DISABLED",
        "har_rv_outcomes_access": "NONE",
    }


def evaluate_d0_native_rv_percentile(
    *,
    archive_store: ResearchArchiveReferenceStore,
    native_bars: Sequence[NativeObservedBar],
    as_of_ms: int,
    max_age_seconds: int = 900,
    venue: str = "binance_um",
    instrument_type: str = "usd_m_perpetual",
    symbol: str = "BTCUSDT",
    feed: str = "TRADE_PRICE_KLINES",
    interval: str = "5m",
    source_endpoint: str = "/fapi/v1/klines",
    horizon: str = "24H",
    boundary_policy: str = POLICY_C_BOUNDARY,
    expected_metric_fingerprint: str = POLICY_C_METRIC_FINGERPRINT_SHA256,
    opt_in: bool = True,
    override_current_raw_rv: float | None = None,
) -> dict[str, Any]:
    """Pure research-only D0 fail-closed evaluator for §2, §5, §6, and §7.5/§7.6.

    Evaluates P5-C2 preconditions (opt-in, unsupported instrument/horizon,
    ARCHIVE_CUTOFF_AFTER_REQUEST, UNAVAILABLE archive) and then the exact 6-level
    D0 priority order:
      1. INVALID_ARCHIVE
      2. INCOMPATIBLE_SERIES
      3. STALE_NATIVE
      4. DISCONTINUOUS
      5. OVERLAPPING_REFERENCE
      6. VALID

    Direct 288-term accumulation (`rv += r * r`) only; zero prefix-sum, zero
    disk/DB/network access, and NOT a D1 runtime implementation.
    """
    if not opt_in:
        return _d0_fail_payload(
            "UNAVAILABLE",
            "HISTORICAL_OPT_IN_DISABLED",
            metric_fingerprint=expected_metric_fingerprint,
            generation_id=None,
        )
    if type(as_of_ms) is not int or as_of_ms < archive_store.cutoff_exclusive_ms:
        return _d0_fail_payload(
            "UNAVAILABLE",
            "ARCHIVE_CUTOFF_AFTER_REQUEST",
            metric_fingerprint=expected_metric_fingerprint,
            generation_id=None,
        )

    # Check archive store state (triggers sticky invalidation probe if configured).
    arch_state, arch_reason = archive_store.check_state()
    if arch_state == "UNAVAILABLE":
        return _d0_fail_payload(
            "UNAVAILABLE",
            arch_reason or "ARCHIVE_UNAVAILABLE",
            metric_fingerprint=expected_metric_fingerprint,
            generation_id=None,
        )

    # Priority 1: INVALID_ARCHIVE (sticky-invalidated, corrupt, missing/invalid
    # generation_id, fingerprint mismatch, missing phase / n != 49, or bad ref RV).
    if arch_state == "INVALID_ARCHIVE":
        return _d0_fail_payload(
            "INVALID_ARCHIVE",
            arch_reason or "ARCHIVE_CHANGED",
            metric_fingerprint=archive_store.metric_fingerprint,
            generation_id=None,
        )
    gid = archive_store.generation_id
    if (
        not isinstance(gid, str)
        or len(gid) != 64
        or any(ch not in "0123456789abcdefABCDEF" for ch in gid)
    ):
        return _d0_fail_payload(
            "INVALID_ARCHIVE",
            "INVALID_ARCHIVE_GENERATION_ID",
            metric_fingerprint=archive_store.metric_fingerprint,
            generation_id=None,
        )
    if archive_store.metric_fingerprint != POLICY_C_METRIC_FINGERPRINT_SHA256:
        return _d0_fail_payload(
            "INVALID_ARCHIVE",
            "ARCHIVE_FINGERPRINT_MISMATCH",
            metric_fingerprint=archive_store.metric_fingerprint,
            generation_id=archive_store.generation_id,
        )
    phases_ok, phases_reason = archive_store.validate_all_288_phases()
    if not phases_ok:
        return _d0_fail_payload(
            "INVALID_ARCHIVE",
            phases_reason or "REFERENCE_WINDOW_COVERAGE_FAILED",
            metric_fingerprint=archive_store.metric_fingerprint,
            generation_id=archive_store.generation_id,
        )

    # Priority 2: INCOMPATIBLE_SERIES (source identity, horizon, policy, fingerprint,
    # or non-Native provenance on any bar in the Native series including T1 anchor).
    actual_identity = (
        venue, instrument_type, symbol, feed, interval, source_endpoint, horizon
    )
    if actual_identity != CANONICAL_SERIES_IDENTITY:
        return _d0_fail_payload(
            "INCOMPATIBLE_SERIES",
            "SERIES_IDENTITY_OR_HORIZON_MISMATCH",
            metric_fingerprint=expected_metric_fingerprint,
            generation_id=archive_store.generation_id,
        )
    if boundary_policy != POLICY_C_BOUNDARY:
        return _d0_fail_payload(
            "INCOMPATIBLE_SERIES",
            "BOUNDARY_POLICY_MISMATCH",
            metric_fingerprint=expected_metric_fingerprint,
            generation_id=archive_store.generation_id,
        )
    if expected_metric_fingerprint != POLICY_C_METRIC_FINGERPRINT_SHA256:
        return _d0_fail_payload(
            "INCOMPATIBLE_SERIES",
            "METRIC_FINGERPRINT_MISMATCH",
            metric_fingerprint=expected_metric_fingerprint,
            generation_id=archive_store.generation_id,
        )
    if any(b.provenance != "NATIVE_PIT_OBSERVED" for b in native_bars):
        return _d0_fail_payload(
            "INCOMPATIBLE_SERIES",
            "NON_NATIVE_PROVENANCE_SUBSTITUTION",
            metric_fingerprint=expected_metric_fingerprint,
            generation_id=archive_store.generation_id,
        )

    # Priority 3: STALE_NATIVE (no causally closed bar, forming/future bar,
    # invalid max_age_seconds, or latest closed bar exceeds freshness threshold).
    if isinstance(max_age_seconds, bool) or type(max_age_seconds) is not int or not (1 <= max_age_seconds <= 900):
        return _d0_fail_payload(
            "STALE_NATIVE",
            "INVALID_MAX_AGE_SECONDS",
            metric_fingerprint=expected_metric_fingerprint,
            generation_id=archive_store.generation_id,
        )
    if not native_bars:
        return _d0_fail_payload(
            "STALE_NATIVE",
            "NO_NATIVE_BARS_AVAILABLE",
            metric_fingerprint=expected_metric_fingerprint,
            generation_id=archive_store.generation_id,
        )
    ordered = sorted(native_bars, key=lambda b: b.open_time_ms)
    latest = ordered[-1]
    if (
        type(latest.open_time_ms) is not int
        or type(latest.close_time_ms) is not int
        or type(latest.first_seen_ms) is not int
        or latest.close_time_ms != latest.open_time_ms + BAR_MS - 1
        or latest.close_time_ms >= as_of_ms
        or latest.first_seen_ms > as_of_ms
        or latest.first_seen_ms < latest.close_time_ms
    ):
        return _d0_fail_payload(
            "STALE_NATIVE",
            "LATEST_NATIVE_BAR_NOT_CAUSALLY_CLOSED",
            metric_fingerprint=expected_metric_fingerprint,
            generation_id=archive_store.generation_id,
        )
    if (
        type(latest.request_started_ms) is not int
        or latest.request_started_ms <= latest.close_time_ms
        or latest.request_started_ms > latest.first_seen_ms
    ):
        return _d0_fail_payload(
            "STALE_NATIVE",
            "LATEST_NATIVE_BAR_UNFINALIZED_CAPTURE",
            metric_fingerprint=expected_metric_fingerprint,
            generation_id=archive_store.generation_id,
        )
    if (as_of_ms - latest.close_time_ms) > max_age_seconds * 1000:
        return _d0_fail_payload(
            "STALE_NATIVE",
            "LATEST_NATIVE_BAR_STALE",
            metric_fingerprint=expected_metric_fingerprint,
            generation_id=archive_store.generation_id,
        )

    # Priority 4: DISCONTINUOUS (need 289 strictly consecutive closed 5m bars,
    # causal first_seen on every bar, finite positive closes, finite >= 0 raw RV).
    if len(ordered) < D + 1:
        return _d0_fail_payload(
            "DISCONTINUOUS",
            "INSUFFICIENT_NATIVE_BARS_FOR_289_WINDOW",
            metric_fingerprint=expected_metric_fingerprint,
            generation_id=archive_store.generation_id,
        )
    tail = ordered[-(D + 1):]
    for idx, bar in enumerate(tail):
        if (
            type(bar.open_time_ms) is not int
            or type(bar.close_time_ms) is not int
            or type(bar.first_seen_ms) is not int
            or bar.open_time_ms % BAR_MS != 0
            or bar.close_time_ms != bar.open_time_ms + BAR_MS - 1
            or bar.close_time_ms >= as_of_ms
            or bar.first_seen_ms < bar.close_time_ms
            or bar.first_seen_ms > as_of_ms
        ):
            return _d0_fail_payload(
                "DISCONTINUOUS",
                "INVALID_BAR_GRID_OR_CAUSALITY",
                metric_fingerprint=expected_metric_fingerprint,
                generation_id=archive_store.generation_id,
            )
        if (
            type(bar.request_started_ms) is not int
            or bar.request_started_ms <= bar.close_time_ms
            or bar.request_started_ms > bar.first_seen_ms
        ):
            return _d0_fail_payload(
                "DISCONTINUOUS",
                "UNFINALIZED_NATIVE_CAPTURE",
                metric_fingerprint=expected_metric_fingerprint,
                generation_id=archive_store.generation_id,
            )
        if idx > 0 and bar.open_time_ms - tail[idx - 1].open_time_ms != BAR_MS:
            return _d0_fail_payload(
                "DISCONTINUOUS",
                "NON_CONTIGUOUS_5M_WINDOW",
                metric_fingerprint=expected_metric_fingerprint,
                generation_id=archive_store.generation_id,
            )
        if isinstance(bar.close, bool) or not isinstance(bar.close, (int, float)) or not math.isfinite(bar.close) or bar.close <= 0.0:
            return _d0_fail_payload(
                "DISCONTINUOUS",
                "INVALID_CLOSE_PRICE",
                metric_fingerprint=expected_metric_fingerprint,
                generation_id=archive_store.generation_id,
            )

    if override_current_raw_rv is not None:
        raw_rv = override_current_raw_rv
    else:
        raw_rv = 0.0
        try:
            for i in range(1, D + 1):
                r = math.log(tail[i].close / tail[i - 1].close)
                raw_rv += r * r
        except (ValueError, ZeroDivisionError, OverflowError):
            return _d0_fail_payload(
                "DISCONTINUOUS",
                "NUMERIC_DOMAIN_OR_OVERFLOW_ERROR",
                metric_fingerprint=expected_metric_fingerprint,
                generation_id=archive_store.generation_id,
            )

    if isinstance(raw_rv, bool) or not isinstance(raw_rv, (int, float)) or not math.isfinite(raw_rv) or raw_rv < 0.0:
        return _d0_fail_payload(
            "DISCONTINUOUS",
            "NONFINITE_OR_NEGATIVE_CURRENT_RV",
            metric_fingerprint=expected_metric_fingerprint,
            generation_id=archive_store.generation_id,
        )

    # Priority 5: OVERLAPPING_REFERENCE (first return interval starts before T1).
    window_start_ms = tail[1].open_time_ms
    window_end_exclusive_ms = tail[-1].close_time_ms + 1
    phase_id = (window_end_exclusive_ms % DAY_MS) // BAR_MS
    if window_start_ms < archive_store.cutoff_exclusive_ms:
        return _d0_fail_payload(
            "OVERLAPPING_REFERENCE",
            "FIRST_RETURN_BEFORE_ARCHIVE_CUTOFF_T1",
            metric_fingerprint=expected_metric_fingerprint,
            generation_id=archive_store.generation_id,
            phase_id=phase_id,
            window_end_exclusive_ms=window_end_exclusive_ms,
        )

    # Priority 6: VALID — compute exact right-continuous ECDF with oracle cross-check.
    refs = archive_store.get_phase_references(phase_id)
    if refs is None or len(refs) != 49:
        return _d0_fail_payload(
            "INVALID_ARCHIVE",
            "REFERENCE_WINDOW_COVERAGE_FAILED",
            metric_fingerprint=archive_store.metric_fingerprint,
            generation_id=None,
            phase_id=phase_id,
            window_end_exclusive_ms=window_end_exclusive_ms,
        )
    sorted_refs = sorted(refs)
    rank_count = bisect_right(sorted_refs, raw_rv)
    oracle = sum(x <= raw_rv for x in sorted_refs)
    if rank_count != oracle:
        raise AssertionError("RIGHT_ECDF_ORACLE_MISMATCH")
    pct_unrounded = 100.0 * rank_count / len(sorted_refs)
    return {
        "status": "VALID",
        "reason_code": None,
        "percentile": round(pct_unrounded),
        "percentile_unrounded": pct_unrounded,
        "rank_count": rank_count,
        "effective_n": len(sorted_refs),
        "raw_rv": raw_rv,
        "formula": "RIGHT_CONTINUOUS_ECDF_LE_V1",
        "boundary_policy": POLICY_C_BOUNDARY,
        "phase_id": phase_id,
        "metric_fingerprint": POLICY_C_METRIC_FINGERPRINT_SHA256,
        "generation_id": archive_store.generation_id,
        "observation_window_end_exclusive_ms": window_end_exclusive_ms,
        "semantic_label": "HISTORICAL_DESCRIPTIVE_NOT_PREDICTIVE",
        "evaluation_scope": "RESEARCH_CONTRACT_ONLY_NOT_D1_RUNTIME",
        "d1_authorized": False,
        "live_trading": "DISABLED",
        "har_rv_outcomes_access": "NONE",
    }
GAP_EXPECTED = {
    0: {49: 287, 48: 1},
    287: {48: 288},
    288: {48: 287, 47: 1},
    14_111: {48: 287, 47: 1},
    14_112: {48: 288},
    14_399: {49: 287, 48: 1},
}


def starts_for_phase(phase: int, n: int = N) -> tuple[int, ...]:
    """Start index = first return bar, not the anchor bar."""
    if not 0 <= phase < D:
        raise ValueError("phase out of range")
    first = D if phase == 0 else phase
    return tuple(range(first, n - D + 1, D))


def missing_bar_counts(index: int, n: int = N) -> dict[int, int]:
    """All phases: invalidate window if its anchor OR any return bar is absent."""
    if not 0 <= index < n:
        raise ValueError("missing-bar index out of range")
    counts: Counter[int] = Counter()
    for p in range(D):
        starts = starts_for_phase(p, n)
        counts[sum(not (s - 1 <= index < s + D) for s in starts)] += 1
    return dict(sorted(counts.items()))


def _percentile(sorted_values: list[float], q: float) -> float:
    pos = (len(sorted_values) - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def _finite_rv(value: float) -> None:
    if not math.isfinite(value) or value < 0.0:
        raise ValueError("NONFINITE_OR_NEGATIVE_RV")


def _checked_bars(periods: tuple[Any, ...]) -> tuple[Any, ...]:
    if len(periods) != 21:
        raise ValueError("REQUIRED_21_VERIFIED_PERIODS")
    if any(period.duplicate_exact_count or period.missing_bar_count for period in periods):
        raise ValueError("DUPLICATE_OR_MISSING_ARCHIVE_PERIOD_BARS")
    bars = tuple(b for period in periods for b in period.bars)
    if len(bars) != N:
        raise ValueError("NOT_14400_BARS")
    zeros = 0
    for i, bar in enumerate(bars):
        if (bar.venue, bar.instrument_type, bar.symbol, bar.interval) != (
            "binance_um", "usd_m_perpetual", "BTCUSDT", "5m"
        ):
            raise ValueError("SOURCE_IDENTITY_MISMATCH")
        if bar.open_time_ms != START + i * BAR_MS:
            raise ValueError("MISSING_DUPLICATE_OR_UNORDERED_OPEN_TIME")
        if bar.close_time_ms != bar.open_time_ms + BAR_MS - 1:
            raise ValueError("CLOSE_TIME_INCLUSIVE_BOUNDARY_MISMATCH")
        values = (bar.open, bar.high, bar.low, bar.close)
        if any(not math.isfinite(v) or v <= 0 for v in values):
            raise ValueError("INVALID_OHLC")
        if not (bar.low <= min(bar.open, bar.close)
                <= max(bar.open, bar.close) <= bar.high):
            raise ValueError("INVALID_OHLC_BOUNDS")
        if not math.isfinite(bar.volume) or bar.volume < 0:
            raise ValueError("INVALID_VOLUME")
        zeros += bar.volume == 0
    if bars[-1].close_time_ms + 1 != CUTOFF:
        raise ValueError("ARCHIVE_CUTOFF_MISMATCH")
    return bars


def _tie_probes(direct: list[float], prefix: list[float]) -> dict[str, int]:
    """For every real direct reference and its ±1 ULP, test P2 ECDF ordering."""
    expected = sorted(direct)
    other = sorted(prefix)
    disagreements = 0
    oracle_mismatches = 0
    comparisons = 0
    for v in direct:
        candidates = (v, math.nextafter(v, -math.inf),
                      math.nextafter(v, math.inf))
        for current in candidates:
            if not math.isfinite(current) or current < 0.0:
                continue
            oracle = sum(x <= current for x in direct)
            canonical = bisect_right(expected, current)
            alternate = bisect_right(other, current)
            oracle_mismatches += canonical != oracle
            disagreements += alternate != canonical
            comparisons += 1
    return {
        "test_points": comparisons,
        "direct_bisect_oracle_mismatches": oracle_mismatches,
        "prefix_rank_disagreements": disagreements,
    }


def audit_archive(root: Path) -> dict[str, Any]:
    t0 = perf_counter()
    root = root.expanduser().resolve(strict=True)
    if not root.is_dir() or (root / "manifest.db").exists() or (root / "har_rv_forward.sqlite").exists():
        raise ValueError("INVALID_ARCHIVE_ROOT_OR_PROTECTED_RUNTIME_ROOT")
    periods = load_historical_archive_periods(
        root, monthly_year=2026, monthly_month=11,
        daily_start=(2026, 12, 1), daily_end=(2026, 12, 20),
        archive_cutoff_ms=CUTOFF,
    )
    receipts = _rehash_source_receipts(root, periods)
    bars = _checked_bars(periods)
    if len(receipts) != 21:
        raise ValueError("RECEIPT_COUNT_MISMATCH")
    load_ms = round((perf_counter() - t0) * 1000, 3)

    closes = [b.close for b in bars]
    q = [0.0]
    for i in range(1, N):
        value = math.log(closes[i] / closes[i - 1])
        term = value * value
        _finite_rv(term)
        q.append(term)
    prefix = [0.0]
    for x in q:
        prefix.append(prefix[-1] + x)

    stage = perf_counter()
    ohlc = _as_ohlc_bars(periods)
    phase_results: list[dict[str, Any]] = []
    samples: list[list[float]] = []
    kernel_mismatches = 0
    q_direct_mismatches = 0
    max_abs_diff_prefix = 0.0
    max_rel_diff_prefix = 0.0
    max_abs_diff_fsum = 0.0
    prefix_rank_disagreements = 0
    direct_oracle_mismatches = 0
    tie_points = 0

    for p in range(D):
        starts = starts_for_phase(p)
        if len(starts) != 49:
            raise ValueError("REFERENCE_WINDOW_COVERAGE_FAILED")
        direct: list[float] = []
        optimized: list[float] = []
        for s in starts:
            # Exact P2 calculation order and exact same input close floats.
            reference = 0.0
            for i in range(s, s + D):
                r = math.log(closes[i] / closes[i - 1])
                reference += r * r
            by_q = 0.0
            for term in q[s:s + D]:
                by_q += term
            diagnostic_fsum = math.fsum(q[s:s + D])
            by_prefix = prefix[s + D] - prefix[s]
            kernel = _contiguous_trailing_rv(ohlc[s-1:s+D], BAR_MS, D)
            if kernel is None:
                raise ValueError("P2_CONTIGUITY_KERNEL_FAILED")
            _finite_rv(reference)
            _finite_rv(by_prefix)
            kernel_mismatches += kernel["rv"] != reference
            q_direct_mismatches += by_q != reference
            max_abs_diff_prefix = max(max_abs_diff_prefix, abs(by_prefix - reference))
            max_rel_diff_prefix = max(
                max_rel_diff_prefix,
                abs(by_prefix - reference) / max(abs(reference), sys.float_info.min),
            )
            max_abs_diff_fsum = max(max_abs_diff_fsum, abs(diagnostic_fsum-reference))
            direct.append(reference)
            optimized.append(by_prefix)
        samples.append(direct)
        probes = _tie_probes(direct, optimized)
        prefix_rank_disagreements += probes["prefix_rank_disagreements"]
        direct_oracle_mismatches += probes["direct_bisect_oracle_mismatches"]
        tie_points += probes["test_points"]
        full = sorted(direct)
        core = sorted(direct[1:48])
        # At midnight the k=0..46 cohort is adjacent to phase=1.
        midnight_right = sorted(direct[0:47]) if p == 0 else None
        phase_results.append({
            "phase_5m": p,
            "effective_n": len(direct),
            "first_return_open_ms": START + starts[0]*BAR_MS,
            "last_return_end_exclusive_ms": START + (starts[-1]+D)*BAR_MS,
            "full_p50_raw": _percentile(full, 0.50),
            "full_p90_raw": _percentile(full, 0.90),
            "core_j1_47_p50_raw": _percentile(core, 0.50),
            "core_j1_47_p90_raw": _percentile(core, 0.90),
            "midnight_j0_46_p50_raw": (
                _percentile(midnight_right, 0.50) if midnight_right else None
            ),
            "midnight_j0_46_p90_raw": (
                _percentile(midnight_right, 0.90) if midnight_right else None
            ),
        })
    compute_ms = round((perf_counter() - stage) * 1000, 3)

    phase0 = _extract_matured_non_overlapping_windows(
        ohlc, BAR_MS, Horizon.H24, CUTOFF, publication_lag_ms=0
    )
    p2_phase0_parity = (
        phase0["n_nonov"] == 49
        and phase0["rvs"] == samples[0]
        and phase0["window_starts"] == [
            START + s * BAR_MS for s in starts_for_phase(0)
        ]
    )
    synthetic = {
        str(m): {"actual": missing_bar_counts(m), "expected": GAP_EXPECTED[m]}
        for m in GAP_EXPECTED
    }
    gap_checks_pass = all(synthetic[str(m)]["actual"] == GAP_EXPECTED[m] for m in GAP_EXPECTED)
    if not gap_checks_pass:
        raise ValueError("SYNTHETIC_MISSING_BAR_MATRIX_FAILED")
    direct_ok = (
        not kernel_mismatches and not q_direct_mismatches
        and not direct_oracle_mismatches and p2_phase0_parity
    )
    archive_precheck = "PASS" if direct_ok else "FAIL"
    return {
        "schema_version": SCRIPT_VERSION,
        "archive_precheck": archive_precheck,
        "overall_d0_compatibility": "BLOCKED_NATIVE_PIT_FIELD_PARITY" if direct_ok else "FAIL",
        "selected_boundary_policy": "NOT_SELECTED",
        "code_provenance": "OPERATOR_MUST_RECORD_GIT_HEAD_AND_SCRIPT_SHA256",
        "archive_scope": {
            "archive_start_ms": START, "cutoff_exclusive_ms": CUTOFF,
            "verified_archive_count": len(receipts),
            "bar_count": len(bars), "return_count": len(q)-1,
            "zero_volume_bar_count": sum(b.volume == 0 for b in bars),
            "checksum_verified_period_receipts": receipts,
            "archive_is_not_native_online_pit": True,
        },
        "phase_reference": {
            "phase_count": D,
            "min_effective_n": min(len(x) for x in samples),
            "max_effective_n": max(len(x) for x in samples),
            "all_288_exact_49": all(len(x) == 49 for x in samples),
            "phase_rows": phase_results,
            "midnight_seam_cohorts": {
                "p0_j1_47_left_of_287": phase_results[0]["core_j1_47_p50_raw"],
                "p0_j0_46_right_of_1": phase_results[0]["midnight_j0_46_p50_raw"],
            },
        },
        "numeric_parity": {
            "windows_compared": sum(map(len, samples)),
            "risk_geometry_kernel_mismatches": kernel_mismatches,
            "q_direct_vs_p2_mismatches": q_direct_mismatches,
            "p2_utc_phase0_parity": p2_phase0_parity,
            "direct_bisect_oracle_mismatches": direct_oracle_mismatches,
            "prefix_rank_disagreements": prefix_rank_disagreements,
            "prefix_eligible_for_d1": prefix_rank_disagreements == 0,
            "max_abs_prefix_diff": max_abs_diff_prefix,
            "max_rel_prefix_diff": max_rel_diff_prefix,
            "max_abs_fsum_diff": max_abs_diff_fsum,
            "rank_probe_count": tie_points,
            "synthetic_missing_bar_matrix": synthetic,
        },
        "elapsed_ms": {
            "archive_verified_load_and_receipt": load_ms,
            "phase_direct_and_diagnostic": compute_ms,
            "total": round((perf_counter()-t0)*1000, 3),
        },
        "limitations": [
            "Native-PIT live source parity/capture gating was not executed by this archive-only tool.",
            "No actual Native current RV percentile calculated; no D1 product authorization.",
            "Prefix diagnostic disagreements disallow prefix optimization, not direct archive RV validity.",
            "Full vs 47-core phase comparisons are descriptive, not OOS or independent samples.",
            "Never treat archive .CHECKSUM verification as online PIT first-seen provenance.",
        ],
        "har_rv_outcomes_access": "NONE",
        "live_trading": "DISABLED",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-root", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        out = audit_archive(args.archive_root)
        rc = 0 if out["archive_precheck"] == "PASS" else 2
    except (OSError, ValueError, TypeError, ArithmeticError) as e:
        rc = 2
        out = {
            "schema_version": SCRIPT_VERSION,
            "archive_precheck": "FAIL",
            "overall_d0_compatibility": "BLOCKED",
            "reason_code": type(e).__name__,
            "reason": str(e)[:300],
            "har_rv_outcomes_access": "NONE",
            "live_trading": "DISABLED",
        }
    print(json.dumps(out, ensure_ascii=False, sort_keys=True, allow_nan=False))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
