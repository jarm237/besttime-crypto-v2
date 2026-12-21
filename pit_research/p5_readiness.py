"""P5-A: deterministic read-only diagnostic of P2 snapshot history readiness.

Does NOT authorize historical percentile, forecasts, trading or archival PIT.
Uses the immutable P2 snapshot once: no SQLite/network, no HAR-RV access.
"""
from __future__ import annotations

from typing import Any

from .p2_contracts import SharedMarketSnapshot
from .risk_contract import format_utc_ms, parse_utc_iso_to_ms


def inspect_history_coverage(
    snapshot: SharedMarketSnapshot, *, max_gap_ranges: int = 12,
) -> dict[str, Any]:
    """Describe the bars P2 actually retained (not all bars that might exist).

    Output is a **diagnostic**, not a shortcut to P2 RV/EWMA/percentile
    status. Mixed archive/native snapshots do not carry certified *per-bar*
    origin, so this function must not invent one.
    """
    if type(max_gap_ranges) is not int or max_gap_ranges < 0 or max_gap_ranges > 100:
        raise ValueError("max_gap_ranges must be integer 0..100")

    bars = snapshot.bars
    step = snapshot.bar_interval_ms
    if bars and (type(step) is not int or step <= 0):
        raise ValueError("A nonempty snapshot needs a positive bar interval")

    gap_ranges: list[dict[str, Any]] = []
    gap_range_count = 0
    missing_count = 0
    trailing_count = 0
    last_open: int | None = None
    as_of_ms = parse_utc_iso_to_ms(snapshot.as_of_utc)

    for bar, available_at in zip(bars, snapshot.bar_availability_utc):
        open_ms = bar.open_time_ms
        if open_ms >= as_of_ms or bar.close_time_ms >= as_of_ms:
            raise ValueError("Snapshot contains a bar at or after as_of_utc")
        if parse_utc_iso_to_ms(available_at) > as_of_ms:
            raise ValueError("Snapshot contains a bar received after as_of_utc")
        if last_open is None:
            trailing_count = 1
        else:
            delta = open_ms - last_open
            if step is None or delta <= 0 or delta % step:
                raise ValueError("Out-of-order, duplicate or off-grid snapshot bars")
            missing = delta // step - 1
            if missing:
                missing_count += missing
                gap_range_count += 1
                if len(gap_ranges) < max_gap_ranges:
                    gap_ranges.append({
                        "start_open_utc": format_utc_ms(last_open + step),
                        "end_open_utc": format_utc_ms(open_ms - step),
                        "missing_bar_count": missing,
                    })
                trailing_count = 1
            else:
                trailing_count += 1
        last_open = open_ms

    expected = len(bars) + missing_count
    origin = snapshot.data_provenance
    has_native = origin.startswith("NATIVE_PIT")
    mixed = origin == "NATIVE_PIT_WITH_HISTORICAL_NON_NATIVE_PIT_ARCHIVE"
    return {
        "schema_version": "besttime-p5-history-coverage-diagnostic-v1",
        "assessment_kind": "HISTORICAL_DATA_READINESS_DIAGNOSTIC_ONLY",
        "as_of_utc": snapshot.as_of_utc,
        "instrument": {
            "venue": snapshot.instrument.venue,
            "instrument_type": snapshot.instrument.instrument_type,
            "symbol": snapshot.instrument.symbol,
        },
        "snapshot_digest": snapshot.snapshot_digest,
        "data_provenance": origin,
        "native_price_source_claim": (
            "VALIDATED_BY_P2_SNAPSHOT" if has_native and
            snapshot.freshness_status == "FRESH" and snapshot.reference_price is not None
            else "NOT_AVAILABLE"
        ),
        "freshness_status": snapshot.freshness_status,
        "interval_ms": step,
        "closed_bars_loaded": len(bars),
        "expected_bars_within_observed_span": expected,
        "missing_bars_within_observed_span": missing_count,
        "coverage_ratio_within_observed_span": round(len(bars) / expected, 6) if expected else 0.0,
        "trailing_contiguous_bars": trailing_count,
        "first_bar_open_utc": format_utc_ms(bars[0].open_time_ms) if bars else None,
        "last_bar_close_utc": format_utc_ms(bars[-1].close_time_ms) if bars else None,
        "gap_range_count": gap_range_count,
        "gap_ranges_sample": gap_ranges,
        "gap_ranges_truncated": gap_range_count > len(gap_ranges),
        "per_bar_archive_vs_native_origin": "UNAVAILABLE_IN_SHARED_P2_SNAPSHOT" if mixed
        else ("ALL_BARS_NATIVE_LABELED" if has_native else "NO_NATIVE_SOURCE_ATTESTED"),
        "historical_stats_authority": "P2_BLOCK_STATUSES_ONLY",
        "pit_first_seen_claim_for_archive": "NOT_ESTABLISHED",
        "forecast_status": "NOT_AUTHORIZED",
        "opportunity_status": "NO_VALIDATED_OPPORTUNITY",
        "live_trading": "DISABLED",
    }
