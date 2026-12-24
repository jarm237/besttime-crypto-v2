"""P5-D0 offline phase/RV archive precheck. Read-only; stdout JSON only.

This is NOT a full D0/PIT acceptance test. Native-PIT source parity requires
separate operator field evidence; no disk writes, network, or forward-outcome reads.
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter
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
N = 14_400
START = int(datetime(2026, 11, 1, tzinfo=timezone.utc).timestamp() * 1000)
CUTOFF = int(datetime(2026, 12, 21, tzinfo=timezone.utc).timestamp() * 1000)
SCRIPT_VERSION = "p5-d0-phase-rv-audit-v1"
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
