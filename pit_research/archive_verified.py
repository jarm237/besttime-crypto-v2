"""P5-B0: strict, local-only Binance trade-kline archive verification.

No Native-PIT or HAR-RV reads/writes, no network, no P2/P4 integration.
Callers MUST NOT equate checksum matching with network-origin authentication or
archive-derived hypothetical availability with Native-PIT first-seen time.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
import io
import math
from pathlib import Path
import zipfile

from .historical import (
    MAX_VALID_EPOCH_MS, MIN_VALID_EPOCH_MS, month_bounds_utc_ms,
    verify_archive_checksum,
)

BAR_MS = 300_000
ALLOWED_VENUES = {"binance_um": "usd_m_perpetual", "binance_spot": "spot"}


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
    expected_bar_count: int
    missing_bar_count: int
    provenance: str = "RECONSTRUCTED_HISTORICAL_NOT_VERIFIED_FIRST_SEEN"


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
    """Parse exact-source 5m trade klines; checksum first, fail on any bad row.

    This is a P5-B **staging** loader. Existing consumers intentionally remain
    on their legacy functions until B1/B2 integration and overlap gates pass.
    """
    if venue not in ALLOWED_VENUES or symbol != "BTCUSDT":
        raise ValueError("Only exact BTCUSDT Spot/USD-M trade-kline feeds are authorized for P5-B0")
    instrument_type = ALLOWED_VENUES[venue]
    expected_name = f"{symbol}-5m-{year:04d}-{month:02d}.zip"
    zip_path = Path(zip_path)
    checksum_path = Path(checksum_path)
    if zip_path.name != expected_name or checksum_path.name != expected_name + ".CHECKSUM":
        raise ValueError("Archive/checksum filename does not match instrument, interval or month")
    month_start, month_end, n_expected = month_bounds_utc_ms(year, month)
    expected_unit = "us" if venue == "binance_spot" and (year, month) >= (2025, 1) else "ms"
    verified = verify_archive_checksum(zip_path, checksum_path)  # BEFORE opening ZIP/CSV
    sha = verified["computed_zip_sha256"]

    first_by_time: dict[int, VerifiedKline] = {}
    exact_duplicates = 0
    prev_open: int | None = None
    with zipfile.ZipFile(zip_path, "r") as zf:
        csv_entries = [entry for entry in zf.infolist() if entry.filename.lower().endswith(".csv")]
        if len(csv_entries) != 1 or csv_entries[0].filename != expected_name.removesuffix(".zip") + ".csv":
            raise ValueError("Archive must contain the exact expected CSV and no other CSV")
        if csv_entries[0].file_size > 25 * 1024 * 1024:
            raise ValueError("Archive CSV exceeds the allowed uncompressed size")
        with zf.open(csv_entries[0], "r") as raw:
            reader = csv.reader(io.TextIOWrapper(raw, encoding="utf-8", newline=""))
            for row_i, cols in enumerate(reader):
                if not cols:
                    continue
                if row_i == 0 and cols[0].strip().lower() == "open_time":
                    continue
                if len(cols) < 7:
                    raise ValueError("Archive kline row missing OHLCV/close_time")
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
                if ot < month_start or ot >= month_end:
                    raise ValueError("Archive contains an out-of-month bar")
                if prev_open is not None and ot < prev_open:
                    raise ValueError("Archive timestamps not monotonically ordered")
                prev_open = ot
                o, hi, lo, cl = (
                    _finite_nonnegative(cols[j], strictly_positive=True) for j in (1, 2, 3, 4)
                )
                vol = _finite_nonnegative(cols[5], strictly_positive=False)
                if not (lo <= min(o, cl) <= max(o, cl) <= hi):
                    raise ValueError("Archive OHLC has inconsistent low/open/close/high bounds")

                bar = VerifiedKline(
                    venue=venue, instrument_type=instrument_type, symbol=symbol, interval="5m",
                    open_time_ms=ot, close_time_ms=ct, open=o, high=hi, low=lo,
                    close=cl, volume=vol, raw_open_time=o_stamp.raw,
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
        duplicate_exact_count=exact_duplicates,
        expected_bar_count=n_expected, missing_bar_count=n_expected - len(first_by_time),
    )
