"""P5-B0: strict, local-only Binance trade-kline archive verification.

No Native-PIT or HAR-RV reads/writes, no network, no P2/P4 integration.
Callers MUST NOT equate checksum matching with network-origin authentication or
archive-derived hypothetical availability with Native-PIT first-seen time.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import datetime, timezone
import io
import math
from pathlib import Path
import zipfile

from .historical import (
    MAX_VALID_EPOCH_MS, MIN_VALID_EPOCH_MS, month_bounds_utc_ms,
    parse_official_checksum, verify_archive_checksum,
)

BAR_MS = 300_000
MAX_UNCOMPRESSED_CSV_BYTES = 32 * 1024 * 1024
MAX_COMPRESSED_ZIP_BYTES = 32 * 1024 * 1024
MAX_EXPANSION_RATIO = 1_000
ALLOWED_VENUES = {"binance_um": "usd_m_perpetual", "binance_spot": "spot"}
# Binance trade-klines: official archives contain 12 fields, even when no
# human-readable CSV header is supplied. Only known header layouts are allowed.
HEADER_PREFIX = ("open_time", "open", "high", "low", "close", "volume", "close_time")
HEADER_TAILS = {
    ("quote_volume", "count", "taker_buy_volume", "taker_buy_quote_volume", "ignore"),
    ("quote_volume", "number_of_trades", "taker_buy_base_asset_volume",
     "taker_buy_quote_asset_volume", "ignore"),
    ("quote_asset_volume", "number_of_trades", "taker_buy_base_asset_volume",
     "taker_buy_quote_asset_volume", "ignore"),
}


@dataclass(frozen=True)
class ParsedEpoch:
    raw: int
    milliseconds: int
    raw_unit: str


def parse_epoch_integer(value: str, *, expected_unit: str | None = None) -> ParsedEpoch:
    """Normalize 13-digit ms or 16-digit us without float or round().

    Caller must check feed policy and interval/close alignment. Preserves raw
    integer and original unit for audit; rejects seconds/ns and mixed units.
    """
    if type(value) is not str or not value or value != value.strip() or not value.isascii() or not value.isdecimal():
        raise ValueError("Archive timestamp must be an unsigned ASCII decimal integer")
    if len(value) == 13:
        unit, scale = "ms", 1
    elif len(value) == 16:
        unit, scale = "us", 1_000
    else:
        raise ValueError("Archive timestamp must be 13-digit ms or 16-digit us")
    if expected_unit is not None and expected_unit not in {"ms", "us"}:
        raise ValueError("Invalid expected timestamp unit")
    if expected_unit is not None and expected_unit != unit:
        raise ValueError(f"Archive timestamp unit mismatch: expected {expected_unit}, got {unit}")
    raw = int(value)
    normalized = raw // scale
    if not MIN_VALID_EPOCH_MS <= normalized <= MAX_VALID_EPOCH_MS:
        raise ValueError("Archive timestamp outside accepted epoch range")
    return ParsedEpoch(raw=raw, milliseconds=normalized, raw_unit=unit)


@dataclass(frozen=True)
class VerifiedKline:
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
    raw_open_time: int
    raw_close_time: int
    raw_unit: str
    source_zip_sha256: str
    provenance: str = "ARCHIVE_CHECKSUM_MATCHED_NOT_NATIVE_PIT"


@dataclass(frozen=True)
class VerifiedMonthlyKlines:
    venue: str
    instrument_type: str
    symbol: str
    year: int
    month: int
    timestamp_unit: str
    zip_sha256: str
    bars: tuple[VerifiedKline, ...]
    duplicate_exact_count: int
    header_present: bool
    expected_bar_count: int
    missing_bar_count: int
    provenance: str = "RECONSTRUCTED_HISTORICAL_NOT_VERIFIED_FIRST_SEEN"
    day: int | None = None  # None = monthly, 1..31 = daily source period


def _finite_nonnegative(value: str, *, strictly_positive: bool) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("Invalid OHLCV numeric value") from exc
    if not math.isfinite(number) or (number <= 0 if strictly_positive else number < 0):
        raise ValueError("Nonfinite, nonpositive or negative OHLCV value")
    return number


def load_verified_monthly_klines(
    zip_path: Path, checksum_path: Path, *,
    venue: str, symbol: str, year: int, month: int,
) -> VerifiedMonthlyKlines:
    """Staging-only checksum-first monthly trade-price klines."""
    return _load_verified_period_klines(
        zip_path, checksum_path, venue=venue, symbol=symbol,
        year=year, month=month, day=None, as_of_ms=None,
    )


def load_verified_daily_klines(
    zip_path: Path, checksum_path: Path, *,
    venue: str, symbol: str, year: int, month: int, day: int, as_of_ms: int,
) -> VerifiedMonthlyKlines:
    """Staging-only verified daily klines; reject any not-yet-closed bar."""
    return _load_verified_period_klines(
        zip_path, checksum_path, venue=venue, symbol=symbol,
        year=year, month=month, day=day, as_of_ms=as_of_ms,
    )


def _load_verified_period_klines(
    zip_path: Path, checksum_path: Path, *,
    venue: str, symbol: str, year: int, month: int, day: int | None,
    as_of_ms: int | None,
) -> VerifiedMonthlyKlines:
    """Verify a single exact source and period; never write or access Native-PIT."""
    if day is not None and (type(day) is not int or not 1 <= day <= 31):
        raise ValueError("Invalid daily archive day")
    if as_of_ms is not None and (
        type(as_of_ms) is not int or not MIN_VALID_EPOCH_MS <= as_of_ms <= MAX_VALID_EPOCH_MS
    ):
        raise ValueError("Invalid as_of_ms cutoff")
    if venue not in ALLOWED_VENUES or symbol != "BTCUSDT":
        raise ValueError("Only exact BTCUSDT Spot/USD-M trade-kline feeds are authorized for P5-B0")
    instrument_type = ALLOWED_VENUES[venue]
    suffix = (f"{year:04d}-{month:02d}" if day is None
              else f"{year:04d}-{month:02d}-{day:02d}")
    expected_name = f"{symbol}-5m-{suffix}.zip"
    zip_path = Path(zip_path)
    checksum_path = Path(checksum_path)
    if zip_path.name != expected_name or checksum_path.name != expected_name + ".CHECKSUM":
        raise ValueError("Archive/checksum filename does not match instrument, interval or month")
    if not checksum_path.is_file():
        raise FileNotFoundError(f"Missing official checksum file: {checksum_path}")
    if day is None:
        period_start, period_end, n_expected = month_bounds_utc_ms(year, month)
    else:
        day_start = datetime(year, month, day, tzinfo=timezone.utc)
        period_start = int(day_start.timestamp() * 1000)
        period_end, n_expected = period_start + 86_400_000, 288
    expected_unit = "us" if venue == "binance_spot" and (year, month) >= (2025, 1) else "ms"
    if zip_path.stat().st_size > MAX_COMPRESSED_ZIP_BYTES:
        raise ValueError("Archive ZIP exceeds compressed size limit")
    # Unlike the general legacy checker, P5-B requires an explicitly named
    # checksum target, not merely a digest or a plausible renamed ZIP.
    listed_digest, listed_name = parse_official_checksum(checksum_path.read_text(encoding="utf-8"))
    if listed_name != expected_name:
        raise ValueError("CHECKSUM must declare the exact expected archive filename")
    verified = verify_archive_checksum(zip_path, checksum_path)  # BEFORE opening ZIP/CSV
    if verified["computed_zip_sha256"] != listed_digest:
        raise ValueError("Archive digest does not match declared checksum")
    sha = verified["computed_zip_sha256"]

    first_by_time: dict[int, VerifiedKline] = {}
    exact_duplicates = 0
    prev_open: int | None = None
    header_present = False
    with zipfile.ZipFile(zip_path, "r") as zf:
        all_entries = zf.infolist()
        expected_csv = expected_name.removesuffix(".zip") + ".csv"
        if len(all_entries) != 1 or all_entries[0].filename != expected_csv:
            raise ValueError("Archive must contain exactly one expected CSV entry")
        info = all_entries[0]
        if info.is_dir() or (info.flag_bits & 0x1):
            raise ValueError("Archive has a directory or encrypted CSV entry")
        if info.file_size > MAX_UNCOMPRESSED_CSV_BYTES:
            raise ValueError("Archive CSV exceeds the allowed uncompressed size")
        if info.file_size > MAX_EXPANSION_RATIO * max(info.compress_size, 1):
            raise ValueError("Archive CSV expansion ratio exceeds safety bound")
        with zf.open(info, "r") as raw:
            reader = csv.reader(io.TextIOWrapper(raw, encoding="utf-8", newline=""))
            for row_i, cols in enumerate(reader):
                if not cols:
                    continue
                if row_i == 0 and cols[0].strip().lower() == "open_time":
                    header = tuple(x.strip().lower() for x in cols)
                    if venue != "binance_um" or len(header) != 12 or header[:7] != HEADER_PREFIX or header[7:] not in HEADER_TAILS:
                        raise ValueError("Unrecognized or unauthorized kline CSV header")
                    header_present = True
                    continue
                if len(first_by_time) + exact_duplicates > n_expected * 4:
                    raise ValueError("Archive has unreasonable number of rows")
                if len(cols) != 12 or any(len(x) > 128 for x in cols):
                    raise ValueError("Archive kline row must have exactly 12 bounded fields")
                o_stamp = parse_epoch_integer(cols[0], expected_unit=expected_unit)
                c_stamp = parse_epoch_integer(cols[6], expected_unit=expected_unit)
                ot, ct = o_stamp.milliseconds, c_stamp.milliseconds
                scale = 1000 if expected_unit == "us" else 1
                if (
                    ot % BAR_MS != 0
                    or c_stamp.raw - o_stamp.raw != BAR_MS * scale - 1
                    or ct != ot + BAR_MS - 1
                ):
                    raise ValueError("Off-grid, ambiguous or nonclosed 5m bar timestamp")
                if ot < period_start or ot >= period_end:
                    raise ValueError(
                        "Archive contains an out-of-month bar" if day is None
                        else "Archive contains an out-of-day bar"
                    )
                if as_of_ms is not None and ct >= as_of_ms:
                    raise ValueError("Archive contains future or unclosed bar relative to as_of_ms")
                if prev_open is not None and ot < prev_open:
                    raise ValueError("Archive timestamps not monotonically ordered")
                prev_open = ot
                o, hi, lo, cl = (
                    _finite_nonnegative(cols[j], strictly_positive=True) for j in (1, 2, 3, 4)
                )
                vol = _finite_nonnegative(cols[5], strictly_positive=False)
                quote_vol = _finite_nonnegative(cols[7], strictly_positive=False)
                if not cols[8].isascii() or not cols[8].isdecimal():
                    raise ValueError("Invalid nonnegative trade count")
                trade_count = int(cols[8])
                taker_base = _finite_nonnegative(cols[9], strictly_positive=False)
                taker_quote = _finite_nonnegative(cols[10], strictly_positive=False)
                if cols[11] and not math.isfinite(float(cols[11])):
                    raise ValueError("Invalid ignore field")
                if not (lo <= min(o, cl) <= max(o, cl) <= hi):
                    raise ValueError("Archive OHLC has inconsistent low/open/close/high bounds")

                bar = VerifiedKline(
                    venue=venue, instrument_type=instrument_type, symbol=symbol, interval="5m",
                    open_time_ms=ot, close_time_ms=ct, open=o, high=hi, low=lo,
                    close=cl, volume=vol, quote_volume=quote_vol,
                    trade_count=trade_count, taker_buy_base_volume=taker_base,
                    taker_buy_quote_volume=taker_quote, raw_open_time=o_stamp.raw,
                    raw_close_time=c_stamp.raw, raw_unit=expected_unit,
                    source_zip_sha256=sha,
                )
                if ot in first_by_time:
                    if first_by_time[ot] != bar:
                        raise ValueError("Conflicting duplicate archive bar at same instrument/interval/open")
                    exact_duplicates += 1
                    continue
                first_by_time[ot] = bar

    return VerifiedMonthlyKlines(
        venue=venue, instrument_type=instrument_type, symbol=symbol,
        year=year, month=month, timestamp_unit=expected_unit, zip_sha256=sha,
        bars=tuple(first_by_time[key] for key in sorted(first_by_time)),
        duplicate_exact_count=exact_duplicates, header_present=header_present,
        expected_bar_count=n_expected, missing_bar_count=n_expected - len(first_by_time),
        day=day,
    )



@dataclass(frozen=True)
class VerifiedArchiveSequenceAudit:
    """Archive-only cross-month QA, not a Native-PIT or overlap attestation."""

    venue: str
    instrument_type: str
    symbol: str
    interval: str
    archive_months: tuple[str, ...]
    archive_sha256: tuple[str, ...]
    as_of_ms: int
    unique_bar_count: int
    expected_bars_within_observed_span: int
    missing_bars_within_observed_span: int
    cross_month_boundary_gap_pairs: int
    missing_bars_across_month_boundaries: int
    first_open_time_ms: int | None
    last_close_time_ms: int | None
    provenance: str = "VERIFIED_LOCAL_ARCHIVE_SEQUENCE_NOT_NATIVE_PIT"


def audit_verified_monthly_sequence(
    monthly_archives: tuple[VerifiedMonthlyKlines, ...],
    *, as_of_ms: int,
) -> VerifiedArchiveSequenceAudit:
    """Audit UTC ordering, exact feed, duplicate keys, gaps and causal cutoff.

    This routine does NOT merge Native-PIT observations, rewrite any ZIP, or
    authorize P2 history. Out-of-month bars must already be rejected upstream.
    Fail on a future/unclosed bar even if it lies inside a correct month.
    """
    if type(as_of_ms) is not int or not MIN_VALID_EPOCH_MS <= as_of_ms <= MAX_VALID_EPOCH_MS:
        raise ValueError("Invalid archive inspection as_of_ms")
    if not monthly_archives:
        raise ValueError("At least one checksum-verified monthly archive is required")
    first_archive = monthly_archives[0]
    first_key = (first_archive.venue, first_archive.instrument_type, first_archive.symbol)
    if first_key != (first_archive.venue, ALLOWED_VENUES.get(first_archive.venue), "BTCUSDT"):
        raise ValueError("Unsupported archive instrument for sequence")
    prev_month: tuple[int, int] | None = None
    prev_bar: VerifiedKline | None = None
    prev_last_bar: VerifiedKline | None = None
    first_open: int | None = None
    last_close: int | None = None
    cross_boundary_missing = 0
    cross_boundary_pairs = 0
    total_bars = 0
    months: list[str] = []
    hashes: list[str] = []

    for archive in monthly_archives:
        if archive.day is not None:
            raise ValueError("Monthly audit cannot silently consume daily archive periods")
        key = (archive.venue, archive.instrument_type, archive.symbol)
        if key != first_key or archive.provenance != "RECONSTRUCTED_HISTORICAL_NOT_VERIFIED_FIRST_SEEN":
            raise ValueError("Mixed feed or unverified archive provenance")
        ym = (archive.year, archive.month)
        if prev_month is not None and ym <= prev_month:
            raise ValueError("Monthly archives not strictly ordered, or month duplicated")
        if len(archive.zip_sha256) != 64 or any(c not in "0123456789abcdef" for c in archive.zip_sha256):
            raise ValueError("Missing verified ZIP SHA256 fingerprint")
        if not archive.bars:
            raise ValueError("Archive contains no valid bars to audit")
        month_start, month_end, _ = month_bounds_utc_ms(*ym)
        for bar in archive.bars:
            if (
                (bar.venue, bar.instrument_type, bar.symbol, bar.interval) != (*first_key, "5m")
                or bar.source_zip_sha256 != archive.zip_sha256
            ):
                raise ValueError("Per-bar source mismatch inside verified archive")
            if (
                bar.open_time_ms < month_start or bar.open_time_ms >= month_end
                or bar.open_time_ms % BAR_MS or bar.close_time_ms != bar.open_time_ms + BAR_MS - 1
            ):
                raise ValueError("Off-month or invalid closed bar in archive sequence")
            if bar.close_time_ms >= as_of_ms:
                raise ValueError("Archive contains future or unclosed bar relative to as_of_ms")
            if prev_bar is not None and bar.open_time_ms <= prev_bar.open_time_ms:
                raise ValueError("Cross-file duplicate/out-of-order archive bar")
            if prev_bar is not None:
                delta = bar.open_time_ms - prev_bar.open_time_ms
                if delta % BAR_MS:
                    raise ValueError("Cross-file 5-minute interval misalignment")
            if first_open is None:
                first_open = bar.open_time_ms
            prev_bar = bar
            last_close = bar.close_time_ms
            total_bars += 1

        if prev_last_bar is not None:
            gap = (archive.bars[0].open_time_ms - prev_last_bar.open_time_ms) // BAR_MS - 1
            if gap > 0:
                cross_boundary_pairs += 1
                cross_boundary_missing += gap
        prev_last_bar = archive.bars[-1]
        prev_month = ym
        months.append(f"{archive.year:04d}-{archive.month:02d}")
        hashes.append(archive.zip_sha256)

    expected = ((prev_bar.open_time_ms - first_open) // BAR_MS + 1) if prev_bar is not None and first_open is not None else 0
    return VerifiedArchiveSequenceAudit(
        venue=first_key[0], instrument_type=first_key[1], symbol=first_key[2],
        interval="5m", archive_months=tuple(months),
        archive_sha256=tuple(hashes), as_of_ms=as_of_ms,
        unique_bar_count=total_bars,
        expected_bars_within_observed_span=expected,
        missing_bars_within_observed_span=expected - total_bars,
        cross_month_boundary_gap_pairs=cross_boundary_pairs,
        missing_bars_across_month_boundaries=cross_boundary_missing,
        first_open_time_ms=first_open, last_close_time_ms=last_close,
    )



@dataclass(frozen=True)
class VerifiedPeriodSequenceAudit:
    """Read-only temporal QA for a non-overlapping monthly→daily archive chain."""

    venue: str
    instrument_type: str
    symbol: str
    interval: str
    source_periods: tuple[str, ...]
    zip_sha256: tuple[str, ...]
    as_of_ms: int
    unique_bar_count: int
    expected_bars_within_observed_span: int
    missing_bars_within_observed_span: int
    cross_file_gap_pairs: int
    missing_bars_across_file_boundaries: int
    first_open_time_ms: int
    last_close_time_ms: int
    provenance: str = "VERIFIED_ARCHIVE_TEMPORAL_AUDIT_NOT_NATIVE_PIT"


def audit_verified_period_sequence(
    archives: tuple[VerifiedMonthlyKlines, ...], *, as_of_ms: int,
) -> VerifiedPeriodSequenceAudit:
    """Check one exact feed across monthly & daily periods (without stitching it to PIT).

    A monthly period and daily files from the same calendar month may NOT be
    mixed: that is an ambiguous duplicate source that needs explicit policy.
    Strictly ordered UTC rows, no gaps filled, no future/incomplete 5m bar.
    """
    if type(as_of_ms) is not int or not MIN_VALID_EPOCH_MS <= as_of_ms <= MAX_VALID_EPOCH_MS:
        raise ValueError("Invalid as_of_ms cutoff")
    if not archives:
        raise ValueError("Cannot audit an empty archive sequence")
    initial = archives[0]
    feed = (initial.venue, initial.instrument_type, initial.symbol)
    if feed != (initial.venue, ALLOWED_VENUES.get(initial.venue), "BTCUSDT"):
        raise ValueError("Unsupported archive feed")
    prev_period_key: tuple[int, int, int] | None = None
    prev_kind: str | None = None
    prev_bar: VerifiedKline | None = None
    last_period_last_bar: VerifiedKline | None = None
    first_open: int | None = None
    total = boundary_gap_pairs = boundary_missing = 0
    periods: list[str] = []
    checksums: list[str] = []
    for arc in archives:
        if (arc.venue, arc.instrument_type, arc.symbol) != feed:
            raise ValueError("Archive sequence contains mixed feed or instrument")
        if arc.provenance != "RECONSTRUCTED_HISTORICAL_NOT_VERIFIED_FIRST_SEEN":
            raise ValueError("Archive sequence contains unverified source label")
        if len(arc.zip_sha256) != 64 or any(c not in "0123456789abcdef" for c in arc.zip_sha256):
            raise ValueError("Archive checksum fingerprint is invalid")
        kind = "monthly" if arc.day is None else "daily"
        current_key = (arc.year, arc.month, arc.day or 0)
        if prev_period_key is not None and current_key <= prev_period_key:
            raise ValueError("Archive periods duplicated or not strictly ordered")
        if prev_period_key is not None and current_key[:2] == prev_period_key[:2] and kind != prev_kind:
            raise ValueError("Cannot mix monthly and daily archives for the same month")
        if arc.day is None:
            period_start, period_end, _ = month_bounds_utc_ms(arc.year, arc.month)
            period_label = f"{arc.year:04d}-{arc.month:02d}"
        else:
            day_start = datetime(arc.year, arc.month, arc.day, tzinfo=timezone.utc)
            period_start = int(day_start.timestamp() * 1_000)
            period_end = period_start + 86_400_000
            period_label = f"{arc.year:04d}-{arc.month:02d}-{arc.day:02d}"
        if not arc.bars:
            raise ValueError("Archive period has no valid bars")
        for bar in arc.bars:
            if (bar.venue, bar.instrument_type, bar.symbol, bar.interval) != (*feed, "5m"):
                raise ValueError("Per-bar archive feed/instrument mismatch")
            if bar.source_zip_sha256 != arc.zip_sha256:
                raise ValueError("Per-bar archive checksum identity mismatch")
            if (bar.open_time_ms < period_start or bar.open_time_ms >= period_end
                or bar.open_time_ms % BAR_MS != 0
                or bar.close_time_ms != bar.open_time_ms + BAR_MS - 1):
                raise ValueError("Archive contains invalid period or bar close timestamp")
            if bar.close_time_ms >= as_of_ms:
                raise ValueError("Archive sequence contains future or unclosed bar")
            if prev_bar is not None:
                delta = bar.open_time_ms - prev_bar.open_time_ms
                if delta <= 0 or delta % BAR_MS:
                    raise ValueError("Archive sequence has duplicate or off-grid timestamp")
            if first_open is None:
                first_open = bar.open_time_ms
            prev_bar = bar
            total += 1

        if last_period_last_bar is not None:
            diff = arc.bars[0].open_time_ms - last_period_last_bar.open_time_ms
            missing = diff // BAR_MS - 1
            if missing > 0:
                boundary_gap_pairs += 1
                boundary_missing += missing
        last_period_last_bar = arc.bars[-1]
        prev_period_key = current_key
        prev_kind = kind
        periods.append(period_label)
        checksums.append(arc.zip_sha256)

    assert first_open is not None and prev_bar is not None
    expected = (prev_bar.open_time_ms - first_open) // BAR_MS + 1
    return VerifiedPeriodSequenceAudit(
        venue=feed[0], instrument_type=feed[1], symbol=feed[2], interval="5m",
        source_periods=tuple(periods), zip_sha256=tuple(checksums),
        as_of_ms=as_of_ms, unique_bar_count=total,
        expected_bars_within_observed_span=expected,
        missing_bars_within_observed_span=expected - total,
        cross_file_gap_pairs=boundary_gap_pairs,
        missing_bars_across_file_boundaries=boundary_missing,
        first_open_time_ms=first_open, last_close_time_ms=prev_bar.close_time_ms,
    )
