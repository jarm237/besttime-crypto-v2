"""P5-B2 pure, offline overlap diagnostic. Not a PIT stitcher or P2 adapter.

Inputs must already have independent verified sources/first-seen receipts.
This module *does not* open Native-PIT or authenticate checksums itself.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from statistics import median
from typing import Any

from .archive_verified import BAR_MS, VerifiedKline
from .historical import MIN_VALID_EPOCH_MS, MAX_VALID_EPOCH_MS

_FEED = ("binance_um", "usd_m_perpetual", "BTCUSDT", "5m")
_FIELDS = (
    "open", "high", "low", "close", "volume", "quote_volume",
    "trade_count", "taker_buy_base_volume", "taker_buy_quote_volume",
)
_PRICE_FIELDS = frozenset({"open", "high", "low", "close"})


@dataclass(frozen=True)
class NativeFirstSeenKline:
    venue: str
    instrument_type: str
    symbol: str
    interval: str
    open_time_ms: int
    close_time_ms: int
    open: float
    high: float
    low: float
    close: float
    volume: float
    quote_volume: float
    trade_count: int
    taker_buy_base_volume: float
    taker_buy_quote_volume: float
    received_ms: int
    capture_id: str
    raw_payload_sha256: str
    capture_origin: str = "NATIVE_REALTIME"


def _check_bar(bar: NativeFirstSeenKline | VerifiedKline, as_of_ms: int) -> None:
    if (bar.venue, bar.instrument_type, bar.symbol, bar.interval) != _FEED:
        raise ValueError("Not the exact USD-M BTCUSDT trade 5m feed")
    if (type(bar.open_time_ms) is not int or type(bar.close_time_ms) is not int
            or bar.open_time_ms % BAR_MS
            or bar.close_time_ms != bar.open_time_ms + BAR_MS - 1
            or bar.close_time_ms >= as_of_ms):
        raise ValueError("Off-grid, future, or unclosed 5m bar")
    for field in _FIELDS:
        value = getattr(bar, field)
        if field == "trade_count":
            if type(value) is not int or value < 0:
                raise ValueError("Invalid trade count")
        elif isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or (
            value <= 0 if field in _PRICE_FIELDS else value < 0
        ):
            raise ValueError(f"Invalid {field}")
    if not (bar.low <= min(bar.open, bar.close) <= max(bar.open, bar.close) <= bar.high):
        raise ValueError("Malformed OHLC geometry")
    if isinstance(bar, NativeFirstSeenKline):
        if (bar.capture_origin not in {"NATIVE_REALTIME", "NATIVE_LATE"}
                or type(bar.received_ms) is not int
                or not bar.close_time_ms < bar.received_ms <= as_of_ms
                or not bar.capture_id or len(bar.raw_payload_sha256) != 64
                or any(c not in "0123456789abcdef" for c in bar.raw_payload_sha256)):
            raise ValueError("Native first-seen availability/receipt invalid")
    elif (bar.provenance != "ARCHIVE_CHECKSUM_MATCHED_NOT_NATIVE_PIT"
          or len(bar.source_zip_sha256) != 64
          or any(c not in "0123456789abcdef" for c in bar.source_zip_sha256)):
        raise ValueError("Archive is not checksum-qualified history")


def _index(bars: tuple[NativeFirstSeenKline | VerifiedKline, ...], as_of_ms: int) -> dict[int, Any]:
    index: dict[int, Any] = {}
    for bar in bars:
        _check_bar(bar, as_of_ms)
        if bar.open_time_ms in index:
            raise ValueError("Duplicate first-seen or archive kline key; deduplicate upstream with receipts")
        index[bar.open_time_ms] = bar
    return index


def _percentile_nearest_rank(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    sorted_vals = sorted(vals)
    return sorted_vals[max(0, math.ceil(p * len(vals)) - 1)]


def _field_error(native: Any, archive: Any, field: str) -> tuple[float, float | None]:
    n, a = getattr(native, field), getattr(archive, field)
    delta = abs(float(n) - float(a))
    # A zero denominator is not evidence of zero relative error unless both are zero.
    bps = (delta / abs(float(n)) * 10_000.0
           if n != 0 else (0.0 if delta == 0 else None))
    return delta, bps


def audit_native_archive_overlap(
    native: tuple[NativeFirstSeenKline, ...],
    archive: tuple[VerifiedKline, ...],
    *,
    as_of_ms: int,
    min_overlap: int = 100,
) -> dict[str, Any]:
    """Compare exact sources, keeping archive-only candles non-PIT.

    Source receipts (actual raw hash checks and URL authentication) are a
    **separate precondition**; caller assertions alone cannot substitute them.
    """
    if type(as_of_ms) is not int or not MIN_VALID_EPOCH_MS <= as_of_ms <= MAX_VALID_EPOCH_MS:
        raise ValueError("Invalid as_of_ms")
    if type(min_overlap) is not int or not 1 <= min_overlap <= 100_000:
        raise ValueError("Invalid overlap threshold")
    n_by_time = _index(native, as_of_ms)
    a_by_time = _index(archive, as_of_ms)
    n_keys = set(n_by_time)
    a_keys = set(a_by_time)
    both = sorted(n_keys & a_keys)
    native_only = sorted(n_keys - a_keys)
    archive_only = sorted(a_keys - n_keys)
    per_field: dict[str, Any] = {}
    all_match = True
    for name in _FIELDS:
        errors = [_field_error(n_by_time[t], a_by_time[t], name) for t in both]
        abs_errors = [x[0] for x in errors]
        bps_errors = [x[1] for x in errors if x[1] is not None]
        mismatches = sum(err > 0 for err in abs_errors)
        all_match = all_match and mismatches == 0
        per_field[name] = {
            "compared": len(both),
            "exact_match_count": len(both) - mismatches,
            "mismatch_count": mismatches,
            "max_abs_error": max(abs_errors) if abs_errors else None,
            "median_abs_error": median(abs_errors) if abs_errors else None,
            "p99_abs_error": _percentile_nearest_rank(abs_errors, .99),
            "max_relative_error_bps": max(bps_errors) if bps_errors else None,
            "median_relative_error_bps": median(bps_errors) if bps_errors else None,
            "p99_relative_error_bps": _percentile_nearest_rank(bps_errors, .99),
            "relative_error_unavailable_zero_denominator_count": len(errors) - len(bps_errors),
        }

    # Only a hypothetical full-source union, never a permitted P2/P4 history.
    union = sorted(n_keys | a_keys)
    switches = {"ARCHIVE_TO_NATIVE_PIT": 0, "NATIVE_PIT_TO_ARCHIVE": 0}
    discrepancies: list[float] = []
    any_step_diffs: list[float] = []
    last_time: int | None = None
    last_label: str | None = None
    for t in union:
        label = "NATIVE_PIT" if t in n_by_time else "ARCHIVE_ONLY"
        if last_time is not None and t - last_time == BAR_MS:
            if last_label != label:
                k = "ARCHIVE_TO_NATIVE_PIT" if label == "NATIVE_PIT" else "NATIVE_PIT_TO_ARCHIVE"
                switches[k] += 1
            if t in a_by_time and last_time in a_by_time:
                current = n_by_time.get(t, a_by_time[t])
                prior = n_by_time.get(last_time, a_by_time[last_time])
                alt_return = math.log(current.close / prior.close)
                archive_return = math.log(a_by_time[t].close / a_by_time[last_time].close)
                d = abs(alt_return - archive_return) * 10_000.0
                any_step_diffs.append(d)
                if last_label != label:
                    discrepancies.append(d)
        last_time = t
        last_label = label

    if len(both) < min_overlap:
        status = "INSUFFICIENT_OVERLAP_EVIDENCE"
    elif not all_match:
        status = "SOURCE_MISMATCH"
    else:
        status = "EXACT_AGREEMENT_ON_OBSERVED_OVERLAP"

    return {
        "schema_version": "besttime-p5-b2-pure-overlap-diagnostic-v1",
        "result": status,
        "release_gate": "INDEPENDENT_RAW_SOURCE_REPLAY_PENDING",
        "scope": "TRADE_KLINE_OHLCV_OBSERVED_OVERLAP_ONLY",
        "as_of_ms": as_of_ms,
        "min_overlap": min_overlap,
        "archive_total": len(a_by_time),
        "native_first_seen_total": len(n_by_time),
        "overlap_total": len(both),
        "native_only": len(native_only),
        "archive_only": len(archive_only),
        "first_overlap_open_ms": both[0] if both else None,
        "last_overlap_open_ms": both[-1] if both else None,
        "per_field": per_field,
        "hypothetical_source_transitions": switches,
        "hypothetical_boundary_comparable_steps": len(discrepancies),
        "max_hypothetical_boundary_return_error_bps": max(discrepancies) if discrepancies else None,
        "max_hypothetical_any_step_return_error_bps": max(any_step_diffs) if any_step_diffs else None,
        "archive_only_provenance": "RECONSTRUCTED_HISTORY_NO_VERIFIED_FIRST_SEEN",
        "native_only_gaps_policy": "DO_NOT_BACKFILL_INNER_NATIVE_GAPS",
        "p2_p4_integration": "NOT_AUTHORIZED",
        "har_rv_outcomes_access": "NONE",
        "live_trading": "DISABLED",
    }
