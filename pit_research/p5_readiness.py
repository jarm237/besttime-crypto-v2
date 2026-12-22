"""P5-A: deterministic read-only diagnostic of P2 snapshot history readiness.

Does NOT authorize historical percentile, forecasts, trading or archival PIT.
Uses one immutable P2 snapshot: no SQLite/network and no HAR-RV access.
"""
from __future__ import annotations

from typing import Any

from .p2_contracts import SharedMarketSnapshot
from .risk_contract import Horizon, format_utc_ms, parse_utc_iso_to_ms
from .risk_geometry import (
    EWMA_AUTHORIZED_HORIZONS,
    EWMA_AUTHORIZED_INSTRUMENT,
    EWMA_MIN_WARMUP_4H_STEPS,
    FOUR_H_MS,
)


def inspect_history_coverage(
    snapshot: SharedMarketSnapshot,
    *,
    horizon: str = "24H",
    max_gap_ranges: int = 12,
) -> dict[str, Any]:
    """Diagnose bars retained by P2; do not promote archive source or status.

    A contiguous bar-count check is only a necessary *structural* precondition
    for RV/EWMA, never an alternative to the P2 risk calculation. The P2
    snapshot has no certified per-bar archive/native source tags.
    """
    if type(max_gap_ranges) is not int or not 0 <= max_gap_ranges <= 100:
        raise ValueError("max_gap_ranges must be integer 0..100")
    if not isinstance(horizon, str):
        raise ValueError("horizon must be one of 4H, 24H, 72H")
    try:
        h = Horizon(horizon)
    except ValueError as exc:
        raise ValueError("horizon must be one of 4H, 24H, 72H") from exc

    bars = snapshot.bars
    step = snapshot.bar_interval_ms
    if bars and (type(step) is not int or step <= 0):
        raise ValueError("A nonempty snapshot needs a positive bar interval")

    gap_ranges: list[dict[str, Any]] = []
    gap_range_count = 0
    missing_count = 0
    trailing_count = 0
    trailing_start_open: int | None = None
    last_open: int | None = None
    last_gap_utc: str | None = None
    as_of_ms = parse_utc_iso_to_ms(snapshot.as_of_utc)

    for bar, available_at in zip(bars, snapshot.bar_availability_utc):
        open_ms = bar.open_time_ms
        if step is None or open_ms % step or bar.close_time_ms != open_ms + step - 1:
            raise ValueError("Snapshot contains an off-grid or malformed closed bar")
        if open_ms >= as_of_ms or bar.close_time_ms >= as_of_ms:
            raise ValueError("Snapshot contains a bar at or after as_of_utc")
        available_ms = parse_utc_iso_to_ms(available_at)
        if available_ms > as_of_ms:
            raise ValueError("Snapshot contains a bar received after as_of_utc")
        if available_ms < bar.close_time_ms:
            raise ValueError("Snapshot contains a bar available before its close time")
        if last_open is None:
            trailing_count = 1
            trailing_start_open = open_ms
        else:
            delta = open_ms - last_open
            if step is None or delta <= 0 or delta % step:
                raise ValueError("Out-of-order, duplicate or off-grid snapshot bars")
            missing = delta // step - 1
            if missing:
                missing_count += missing
                gap_range_count += 1
                last_gap_utc = format_utc_ms(open_ms - step)
                if len(gap_ranges) < max_gap_ranges:
                    gap_ranges.append({
                        "start_open_utc": format_utc_ms(last_open + step),
                        "end_open_utc": format_utc_ms(open_ms - step),
                        "missing_bar_count": missing,
                    })
                trailing_count = 1
                trailing_start_open = open_ms
            else:
                trailing_count += 1
        last_open = open_ms

    expected = len(bars) + missing_count
    origin = snapshot.data_provenance
    native_only = origin == "NATIVE_PIT_OBSERVED"
    mixed = origin == "NATIVE_PIT_WITH_HISTORICAL_NON_NATIVE_PIT_ARCHIVE"

    rv_required: int | None = None
    if type(step) is int and step > 0 and h.milliseconds % step == 0:
        rv_required = h.milliseconds // step + 1
    rv_reasons: list[str] = []
    if rv_required is None:
        rv_reasons.append("BAR_INTERVAL_UNAVAILABLE_OR_INCOMPATIBLE")
    else:
        if len(bars) < rv_required:
            rv_reasons.append("TOTAL_BARS_BELOW_HORIZON_MINIMUM")
        if gap_range_count and trailing_count < rv_required:
            rv_reasons.append("RECENT_INTERNAL_GAP_BREAKS_TRAILING_WINDOW")
        if trailing_count < rv_required and not gap_range_count:
            rv_reasons.append("INSUFFICIENT_TRAILING_ACCUMULATION")
    if snapshot.freshness_status != "FRESH":
        rv_reasons.append("OPERATIONAL_PRICE_NOT_FRESH")
    rv_structural = rv_required is not None and trailing_count >= rv_required

    ewma_authorized = (
        snapshot.instrument.matches(EWMA_AUTHORIZED_INSTRUMENT)
        and h.value in EWMA_AUTHORIZED_HORIZONS
    )
    ewma_required = (
        EWMA_MIN_WARMUP_4H_STEPS * (FOUR_H_MS // step) + 1
        if ewma_authorized and type(step) is int and step > 0 and FOUR_H_MS % step == 0
        else None
    )
    ewma_structural = ewma_required is not None and trailing_count >= ewma_required

    # Snapshot-level labels and counts cannot prove individual source identities.
    # When source is mixed, even a FRESH reference cannot upgrade all bars to native PIT.
    if mixed:
        per_bar_origin = "UNKNOWN_UNVERIFIED_MIXED_PER_BAR"
        native_claim = "MIXED_SOURCE_NOT_INDEPENDENTLY_ATTESTED"
    elif native_only:
        per_bar_origin = "NATIVE_PIT_LABEL_FROM_P2_SOURCE_NO_BAR_RECEIPTS_IN_SNAPSHOT"
        native_claim = (
            "VALIDATED_BY_P2_SNAPSHOT" if snapshot.freshness_status == "FRESH"
            and snapshot.reference_price is not None else "NOT_AVAILABLE"
        )
    else:
        per_bar_origin = "UNKNOWN_UNVERIFIED"
        native_claim = "NOT_AVAILABLE"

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
        "native_price_source_claim": native_claim,
        "freshness_status": snapshot.freshness_status,
        "interval_ms": step,
        "closed_bars_loaded": len(bars),
        "expected_bars_within_observed_span": expected,
        "missing_bars_within_observed_span": missing_count,
        "coverage_ratio_within_observed_span": round(len(bars) / expected, 6) if expected else 0.0,
        "trailing_contiguous_bars": trailing_count,
        "last_contiguous_run": {
            "bar_count": trailing_count,
            "start_open_utc": format_utc_ms(trailing_start_open) if trailing_start_open is not None else None,
            "end_close_utc": format_utc_ms(bars[-1].close_time_ms) if bars else None,
            "preceding_gap_last_open_utc": last_gap_utc,
        },
        "rv_contiguity_diagnostic": {
            "horizon": h.value,
            "required_bars": rv_required,
            "trailing_bar_count": trailing_count,
            "missing_trailing_bars_to_threshold": max(0, rv_required - trailing_count)
            if rv_required is not None else None,
            "structural_precondition_met": rv_structural,
            "insufficient_reasons": rv_reasons,
            "note": "DIAGNOSTIC_ONLY_P2_RV_BLOCK_IS_AUTHORITATIVE",
        },
        "ewma_warmup_diagnostic": {
            "authorized_instrument_and_horizon": ewma_authorized,
            "required_bars": ewma_required,
            "total_bars_below_threshold": max(0, ewma_required - len(bars))
            if ewma_required is not None else None,
            "trailing_bars_below_threshold": max(0, ewma_required - trailing_count)
            if ewma_required is not None else None,
            "structural_precondition_met": ewma_structural,
            "note": "DIAGNOSTIC_ONLY_P2_EWMA_BLOCK_IS_AUTHORITATIVE",
        },
        "first_bar_open_utc": format_utc_ms(bars[0].open_time_ms) if bars else None,
        "last_bar_close_utc": format_utc_ms(bars[-1].close_time_ms) if bars else None,
        "gap_range_count": gap_range_count,
        "gap_ranges_sample": gap_ranges,
        "gap_ranges_truncated": gap_range_count > len(gap_ranges),
        "per_bar_archive_vs_native_origin": per_bar_origin,
        "per_bar_source_receipts_available": False,
        "historical_stats_authority": "P2_BLOCK_STATUSES_ONLY",
        "pit_first_seen_claim_for_archive": "NOT_ESTABLISHED",
        "forecast_status": "NOT_AUTHORIZED",
        "opportunity_status": "NO_VALIDATED_OPPORTUNITY",
        "live_trading": "DISABLED",
    }
