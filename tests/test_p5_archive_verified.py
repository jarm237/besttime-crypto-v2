"""P5-B0 staging parser: no P2/P4 consumer switch or evidence writes."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import zipfile

import pytest

from pit_research.archive_verified import (
    audit_verified_monthly_sequence, audit_verified_period_sequence,
    load_verified_monthly_klines, load_verified_daily_klines, parse_epoch_integer,
)


def _ms(year: int, month: int) -> int:
    return int(datetime(year, month, 1, tzinfo=timezone.utc).timestamp() * 1000)


def _record(start_ms: int, unit: str = "ms", *,
            o: str = "45100", h: str = "45200", l: str = "45000",
            c: str = "45150", v: str = "7") -> str:
    scale = 1_000 if unit == "us" else 1
    open_raw = start_ms * scale
    close_raw = (start_ms + 300_000) * scale - 1
    # Binance trade-kline CSV has 12 columns; preserve volume and quote-volume.
    return ",".join(map(str, (
        open_raw, o, h, l, c, v, close_raw, "320000", "23", "3", "150000", "0",
    )))


def _archive(tmp_path: Path, year: int, month: int, lines: list[str],
             *, name: str | None = None) -> tuple[Path, Path]:
    filename = name or f"BTCUSDT-5m-{year:04d}-{month:02d}.zip"
    zp = tmp_path / filename
    with zipfile.ZipFile(zp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(filename.removesuffix(".zip") + ".csv", "\n".join(lines) + "\n")
    chk = tmp_path / (filename + ".CHECKSUM")
    chk.write_text(hashlib.sha256(zp.read_bytes()).hexdigest() + "  " + filename + "\n")
    return zp, chk


@pytest.mark.parametrize("unit", ["ms", "us"])
def test_p5_b0_timestamp_exact_integer_floor(unit):
    original_ms = _ms(2025, 1)
    raw = original_ms * (1000 if unit == "us" else 1)
    parsed = parse_epoch_integer(str(raw), expected_unit=unit)
    assert parsed.milliseconds == original_ms
    assert parsed.raw == raw
    assert parsed.raw_unit == unit
    if unit == "us":
        assert parse_epoch_integer(str(raw + 999)).milliseconds == original_ms
        assert parse_epoch_integer(str(raw + 999)).raw == raw + 999


@pytest.mark.parametrize("raw", ["", "1", "-1740000000000", "1740000000",
                                   "1740000000000000000", "NaN", " 1740000000000",
                                   "1740000000000.5", "１７４００００００００００"])
def test_p5_b0_timestamp_unit_and_syntax_fail_closed(raw):
    with pytest.raises(ValueError):
        parse_epoch_integer(raw)


def test_p5_b0_mixed_unit_without_source_policy_is_rejected():
    with pytest.raises(ValueError, match="unit mismatch"):
        parse_epoch_integer(str(_ms(2025, 1)), expected_unit="us")


def test_p5_b0_valid_spot_micros_after_2025_and_usdm_milliseconds(tmp_path):
    start = _ms(2025, 1)
    zp, chk = _archive(tmp_path, 2025, 1, [_record(start, "us")])
    original_zip = zp.read_bytes()
    spot = load_verified_monthly_klines(
        zp, chk, venue="binance_spot", symbol="BTCUSDT", year=2025, month=1,
    )
    assert spot.timestamp_unit == "us"
    assert spot.bars[0].open_time_ms == start
    assert spot.bars[0].close_time_ms == start + 299_999
    assert spot.bars[0].raw_close_time == (start + 300_000) * 1000 - 1
    assert spot.bars[0].volume == 7
    assert spot.bars[0].quote_volume == 320000
    assert spot.bars[0].trade_count == 23
    assert spot.bars[0].provenance == "ARCHIVE_CHECKSUM_MATCHED_NOT_NATIVE_PIT"
    assert spot.missing_bar_count == spot.expected_bar_count - 1
    assert zp.read_bytes() == original_zip

    um_zip, um_chk = _archive(tmp_path, 2025, 1, [_record(start, "ms")])
    um = load_verified_monthly_klines(
        um_zip, um_chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1,
    )
    assert um.timestamp_unit == "ms"
    assert um.instrument_type == "usd_m_perpetual"
    assert um.bars[0].open_time_ms == start


def test_p5_b0_spot_pre2025_requires_milliseconds(tmp_path):
    start = _ms(2024, 12)
    zp, chk = _archive(tmp_path, 2024, 12, [_record(start, "ms")])
    out = load_verified_monthly_klines(
        zp, chk, venue="binance_spot", symbol="BTCUSDT", year=2024, month=12,
    )
    assert out.timestamp_unit == "ms"
    assert out.bars[0].close_time_ms == start + 299_999


@pytest.mark.parametrize("venue,unit", [
    ("binance_spot", "ms"), ("binance_um", "us"),
])
def test_p5_b0_wrong_feed_unit_fails(tmp_path, venue, unit):
    start = _ms(2025, 1)
    zp, chk = _archive(tmp_path, 2025, 1, [_record(start, unit)])
    with pytest.raises(ValueError, match="unit mismatch"):
        load_verified_monthly_klines(
            zp, chk, venue=venue, symbol="BTCUSDT", year=2025, month=1,
        )


def test_p5_b0_checksum_required_and_wrong_sha_fails_before_parsing(tmp_path):
    start = _ms(2025, 1)
    zp, chk = _archive(tmp_path, 2025, 1, ["a,broken,csv"])
    chk.unlink()
    with pytest.raises(FileNotFoundError, match="checksum"):
        load_verified_monthly_klines(zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1)
    chk.write_text("0" * 64 + "  " + zp.name + "\n")
    with pytest.raises(ValueError, match="checksum mismatch"):
        load_verified_monthly_klines(zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1)


def test_p5_b0_reject_wrong_feed_filename(tmp_path):
    start = _ms(2025, 1)
    zp, chk = _archive(tmp_path, 2025, 1, [_record(start)], name="ETHUSDT-5m-2025-01.zip")
    with pytest.raises(ValueError, match="filename"):
        load_verified_monthly_klines(zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1)


@pytest.mark.parametrize("badline", [
    lambda start: _record(start, o="0"),
    lambda start: _record(start, h="44999"),
    lambda start: _record(start, l="45201"),
    lambda start: _record(start, c="NaN"),
    lambda start: _record(start, v="-0.1"),
    lambda start: _record(start, v="Infinity"),
])
def test_p5_b0_ohlcv_validation(tmp_path, badline):
    start = _ms(2025, 1)
    zp, chk = _archive(tmp_path, 2025, 1, [badline(start)])
    with pytest.raises(ValueError):
        load_verified_monthly_klines(zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1)


def test_p5_b0_exact_duplicate_count_but_conflict_is_fatal(tmp_path):
    start = _ms(2025, 1)
    one = _record(start)
    zp, chk = _archive(tmp_path, 2025, 1, [one, one])
    result = load_verified_monthly_klines(
        zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1,
    )
    assert len(result.bars) == 1
    assert result.duplicate_exact_count == 1
    zp, chk = _archive(tmp_path, 2025, 1, [one, _record(start, c="45151")])
    with pytest.raises(ValueError, match="Conflicting duplicate"):
        load_verified_monthly_klines(zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1)


def test_p5_b0_nonmonotonic_and_offgrid_are_fatal(tmp_path):
    start = _ms(2025, 1)
    zp, chk = _archive(tmp_path, 2025, 1, [_record(start + 300_000), _record(start)])
    with pytest.raises(ValueError, match="monotonically"):
        load_verified_monthly_klines(zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1)
    zp, chk = _archive(tmp_path, 2025, 1, [_record(start + 1)])
    with pytest.raises(ValueError, match="Off-grid"):
        load_verified_monthly_klines(zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1)


def test_p5_b0_reject_archive_pretending_to_be_another_month(tmp_path):
    start = _ms(2025, 2)
    zp, chk = _archive(tmp_path, 2025, 1, [_record(start)])
    with pytest.raises(ValueError, match="out-of-month"):
        load_verified_monthly_klines(zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1)



def _resign(zip_path: Path, checksum_path: Path) -> None:
    checksum_path.write_text(hashlib.sha256(zip_path.read_bytes()).hexdigest()
                             + "  " + zip_path.name + "\n")


def test_p5_b0_futures_known_header_allowed_and_spot_header_blocked(tmp_path):
    header = (
        "open_time,open,high,low,close,volume,close_time,"
        "quote_volume,count,taker_buy_volume,taker_buy_quote_volume,ignore"
    )
    start = _ms(2025, 1)
    zp, chk = _archive(tmp_path, 2025, 1, [header, _record(start)])
    result = load_verified_monthly_klines(
        zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1,
    )
    assert result.header_present is True
    zp, chk = _archive(tmp_path, 2025, 1, [header, _record(start, "us")])
    with pytest.raises(ValueError, match="unauthorized"):
        load_verified_monthly_klines(
            zp, chk, venue="binance_spot", symbol="BTCUSDT", year=2025, month=1,
        )


def test_p5_b0_unknown_header_is_not_silently_skipped(tmp_path):
    start = _ms(2025, 1)
    bad = (
        "open_time,open,high,low,close,volume,close_time,"
        "quote_volume,unrecognized,taker_buy_volume,taker_buy_quote_volume,ignore"
    )
    zp, chk = _archive(tmp_path, 2025, 1, [bad, _record(start)])
    with pytest.raises(ValueError, match="header"):
        load_verified_monthly_klines(
            zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1,
        )


def test_p5_b0_zip_extras_and_high_expansion_ratio_rejected(tmp_path):
    start = _ms(2025, 1)
    zp, chk = _archive(tmp_path, 2025, 1, [_record(start)])
    with zipfile.ZipFile(zp, "a") as zf:
        zf.writestr("unexpected.txt", "hidden")
    _resign(zp, chk)
    with pytest.raises(ValueError, match="exactly one expected CSV"):
        load_verified_monthly_klines(
            zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1,
        )
    zp, chk = _archive(tmp_path, 2025, 1, ["0" * (2 * 1024 * 1024)])
    with pytest.raises(ValueError, match="expansion ratio"):
        load_verified_monthly_klines(
            zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1,
        )


def test_p5_b0_reject_7_field_rows_and_bad_quote_volume(tmp_path):
    start = _ms(2025, 1)
    zp, chk = _archive(tmp_path, 2025, 1, [_record(start).split(",")[0] + ",1,2,1,2,3,4"])
    with pytest.raises(ValueError, match="exactly 12"):
        load_verified_monthly_klines(
            zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1,
        )
    bad = _record(start).split(",")
    bad[7] = "-10"
    zp, chk = _archive(tmp_path, 2025, 1, [",".join(bad)])
    with pytest.raises(ValueError, match="OHLCV"):
        load_verified_monthly_klines(
            zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1,
        )


def test_p5_b0_malformed_us_close_instead_of_exact_999999(tmp_path):
    start = _ms(2025, 1)
    row = _record(start, "us").split(",")
    row[6] = str(int(row[6]) - 500)  # still 16 digits, but not the inclusive end.
    zp, chk = _archive(tmp_path, 2025, 1, [",".join(row)])
    with pytest.raises(ValueError, match="nonclosed"):
        load_verified_monthly_klines(
            zp, chk, venue="binance_spot", symbol="BTCUSDT", year=2025, month=1,
        )


def test_p5_b0_verified_monthly_sequence_detects_month_boundary_gap(tmp_path):
    jan_last = _ms(2025, 2) - 300_000
    feb_first = _ms(2025, 2) + 600_000
    zp, chk = _archive(tmp_path, 2025, 1, [_record(jan_last)])
    jan = load_verified_monthly_klines(
        zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1,
    )
    zp, chk = _archive(tmp_path, 2025, 2, [_record(feb_first)])
    feb = load_verified_monthly_klines(
        zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=2,
    )
    audit = audit_verified_monthly_sequence(
        (jan, feb), as_of_ms=_ms(2025, 3),
    )
    assert audit.archive_months == ("2025-01", "2025-02")
    assert audit.unique_bar_count == 2
    assert audit.expected_bars_within_observed_span == 4
    assert audit.missing_bars_within_observed_span == 2
    assert audit.cross_month_boundary_gap_pairs == 1
    assert audit.missing_bars_across_month_boundaries == 2
    assert audit.provenance == "VERIFIED_LOCAL_ARCHIVE_SEQUENCE_NOT_NATIVE_PIT"
    with pytest.raises(ValueError, match="ordered"):
        audit_verified_monthly_sequence((feb, jan), as_of_ms=_ms(2025, 3))
    with pytest.raises(ValueError, match="unclosed"):
        audit_verified_monthly_sequence((jan, feb), as_of_ms=feb.bars[0].close_time_ms)


def test_p5_b0_multi_month_sequence_checks_source_and_duplicate_month(tmp_path):
    start = _ms(2025, 1)
    zp, chk = _archive(tmp_path, 2025, 1, [_record(start)])
    jan = load_verified_monthly_klines(
        zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1,
    )
    with pytest.raises(ValueError, match="duplicated"):
        audit_verified_monthly_sequence((jan, jan), as_of_ms=_ms(2025, 3))
    corrupted = replace(jan, bars=(replace(jan.bars[0], source_zip_sha256="0" * 64),))
    with pytest.raises(ValueError, match="source mismatch"):
        audit_verified_monthly_sequence((corrupted,), as_of_ms=_ms(2025, 3))



def test_p5_b0_checksum_filename_mandatory_not_just_a_valid_sha(tmp_path):
    start = _ms(2025, 1)
    zp, chk = _archive(tmp_path, 2025, 1, [_record(start)])
    sha = hashlib.sha256(zp.read_bytes()).hexdigest()
    chk.write_text(sha + "\n")
    with pytest.raises(ValueError, match="CHECKSUM must declare"):
        load_verified_monthly_klines(
            zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1,
        )
    chk.write_text(sha + "  OTHER-5m-2025-01.zip\n")
    with pytest.raises(ValueError, match="CHECKSUM must declare"):
        load_verified_monthly_klines(
            zp, chk, venue="binance_um", symbol="BTCUSDT", year=2025, month=1,
        )



def test_p5_b1_valid_daily_klines_accept_closed_bar_at_exact_asof_plus_1ms(tmp_path):
    start = _ms(2026, 12)
    name = "BTCUSDT-5m-2026-12-01.zip"
    zp, chk = _archive(tmp_path, 2026, 12, [_record(start)], name=name)
    cutoff = start + 300_000
    day = load_verified_daily_klines(
        zp, chk, venue="binance_um", symbol="BTCUSDT",
        year=2026, month=12, day=1, as_of_ms=cutoff,
    )
    assert day.day == 1
    assert day.expected_bar_count == 288
    assert day.missing_bar_count == 287
    assert day.bars[0].close_time_ms == cutoff - 1
    assert day.bars[0].source_zip_sha256 == day.zip_sha256

    with pytest.raises(ValueError, match="unclosed"):
        load_verified_daily_klines(
            zp, chk, venue="binance_um", symbol="BTCUSDT",
            year=2026, month=12, day=1, as_of_ms=cutoff - 1,
        )


def test_p5_b1_monthly_to_daily_2026_nov30_dec1_boundary(tmp_path):
    dec1 = _ms(2026, 12)
    nov_last_open = dec1 - 300_000
    november_zip, november_checksum = _archive(
        tmp_path, 2026, 11, [_record(nov_last_open)],
    )
    november = load_verified_monthly_klines(
        november_zip, november_checksum, venue="binance_um",
        symbol="BTCUSDT", year=2026, month=11,
    )

    daily_name = "BTCUSDT-5m-2026-12-01.zip"
    daily_zip, daily_checksum = _archive(
        tmp_path, 2026, 12, [_record(dec1)], name=daily_name,
    )
    december = load_verified_daily_klines(
        daily_zip, daily_checksum, venue="binance_um", symbol="BTCUSDT",
        year=2026, month=12, day=1, as_of_ms=dec1 + 300_000,
    )
    audit = audit_verified_period_sequence(
        (november, december), as_of_ms=dec1 + 300_000,
    )
    assert audit.source_periods == ("2026-11", "2026-12-01")
    assert audit.unique_bar_count == 2
    assert audit.expected_bars_within_observed_span == 2
    assert audit.missing_bars_within_observed_span == 0
    assert audit.cross_file_gap_pairs == 0
    assert audit.missing_bars_across_file_boundaries == 0

    with pytest.raises(ValueError, match="unclosed"):
        audit_verified_period_sequence((november, december),
                                       as_of_ms=dec1 + 299_999)

    # Add one missing December boundary bar: explicit gap rather than fill.
    late_zip, late_checksum = _archive(
        tmp_path, 2026, 12, [_record(dec1 + 300_000)], name=daily_name,
    )
    late_day = load_verified_daily_klines(
        late_zip, late_checksum, venue="binance_um", symbol="BTCUSDT",
        year=2026, month=12, day=1, as_of_ms=dec1 + 600_000,
    )
    gap_audit = audit_verified_period_sequence(
        (november, late_day), as_of_ms=dec1 + 600_000,
    )
    assert gap_audit.missing_bars_within_observed_span == 1
    assert gap_audit.cross_file_gap_pairs == 1
    assert gap_audit.missing_bars_across_file_boundaries == 1


def test_p5_b1_daily_and_monthly_same_month_must_not_be_mixed(tmp_path):
    start = _ms(2026, 12)
    zp, chk = _archive(tmp_path, 2026, 12, [_record(start)])
    monthly = load_verified_monthly_klines(
        zp, chk, venue="binance_um", symbol="BTCUSDT", year=2026, month=12,
    )
    zp, chk = _archive(
        tmp_path, 2026, 12, [_record(start)],
        name="BTCUSDT-5m-2026-12-01.zip",
    )
    daily = load_verified_daily_klines(
        zp, chk, venue="binance_um", symbol="BTCUSDT",
        year=2026, month=12, day=1, as_of_ms=start + 300_000,
    )
    with pytest.raises(ValueError, match="mix monthly and daily"):
        audit_verified_period_sequence((monthly, daily),
                                       as_of_ms=start + 300_000)
    with pytest.raises(ValueError, match="Monthly audit"):
        audit_verified_monthly_sequence((daily,), as_of_ms=start + 300_000)


def test_p5_b1_zero_volume_zero_trade_candle_is_not_invalid(tmp_path):
    start = _ms(2026, 12)
    row = _record(start, o="45100", h="45100", l="45100",
                  c="45100", v="0").split(",")
    for i in (7, 8, 9, 10):
        row[i] = "0"
    zp, chk = _archive(
        tmp_path, 2026, 12, [",".join(row)],
        name="BTCUSDT-5m-2026-12-01.zip",
    )
    result = load_verified_daily_klines(
        zp, chk, venue="binance_um", symbol="BTCUSDT",
        year=2026, month=12, day=1, as_of_ms=start + 300_000,
    )
    candle = result.bars[0]
    assert candle.volume == 0
    assert candle.quote_volume == 0
    assert candle.trade_count == 0
    assert candle.taker_buy_base_volume == 0
    assert candle.taker_buy_quote_volume == 0


def test_p5_b1_official_checksum_whitespace_crlf_and_tab_are_supported(tmp_path):
    start = _ms(2026, 12)
    zp, chk = _archive(
        tmp_path, 2026, 12, [_record(start)],
        name="BTCUSDT-5m-2026-12-01.zip",
    )
    digest = hashlib.sha256(zp.read_bytes()).hexdigest()
    chk.write_bytes((digest + "\t  " + zp.name + "\r\n").encode("ascii"))
    result = load_verified_daily_klines(
        zp, chk, venue="binance_um", symbol="BTCUSDT",
        year=2026, month=12, day=1, as_of_ms=start + 300_000,
    )
    assert result.zip_sha256 == digest


def test_p5_b1_daily_archive_reject_wrong_date_and_mixed_feed(tmp_path):
    start = _ms(2026, 12)
    zp, chk = _archive(
        tmp_path, 2026, 12, [_record(start)],
        name="BTCUSDT-5m-2026-12-02.zip",
    )
    with pytest.raises(ValueError, match="out-of-day"):
        load_verified_daily_klines(
            zp, chk, venue="binance_um", symbol="BTCUSDT",
            year=2026, month=12, day=2, as_of_ms=start + 300_000,
        )
    with pytest.raises(ValueError, match="unit mismatch"):
        load_verified_daily_klines(
            zp, chk, venue="binance_spot", symbol="BTCUSDT",
            year=2026, month=12, day=2, as_of_ms=start + 300_000,
        )



def test_p5_b1_operator_archive_pilot_is_read_only_and_never_labels_native(tmp_path, capsys):
    import json

    from pit_research import p5_archive_pilot_cli as cli

    native = tmp_path / "protected_native"
    native.mkdir()
    manifest = native / "manifest.db"
    manifest.write_bytes(b"locked-and-untouched")
    archive = tmp_path / "external_archives"
    (archive / "monthly").mkdir(parents=True)
    (archive / "daily").mkdir(parents=True)

    feb = _ms(2025, 2)
    zp, chk = _archive(archive / "monthly", 2025, 1, [_record(feb - 300_000, "ms")])
    daily_zip, daily_chk = _archive(
        archive / "daily", 2025, 2, [_record(feb, "ms")],
        name="BTCUSDT-5m-2025-02-01.zip",
    )
    before_zip = (zp.read_bytes(), daily_zip.read_bytes())
    assert cli.main([
        "--archive-root", str(archive),
        "--native-pit-root", str(native),
        "--venue", "binance_um",
        "--monthly", "2025-01",
        "--daily", "2025-02-01",
    ]) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["native_pit_access"] == "NONE"
    assert receipt["har_rv_outcomes_access"] == "NONE"
    assert receipt["source_verification"] == "LOCAL_CHECKSUM_ONLY_UPSTREAM_RECEIPT_PENDING"
    assert receipt["p2_statistical_integration"] == "NOT_AUTHORIZED"
    assert receipt["sequence_audit"]["source_periods"] == [
        "2025-01", "2025-02-01",
    ]
    assert receipt["sequence_audit"]["missing_bars_within_observed_span"] == 0
    assert all(f["checksum_matched"] is True for f in receipt["files"])
    assert all(f["source_url_receipt_verified"] is False for f in receipt["files"])
    assert manifest.read_bytes() == b"locked-and-untouched"
    assert (zp.read_bytes(), daily_zip.read_bytes()) == before_zip
    with pytest.raises(SystemExit, match="2"):
        cli.main([
            "--archive-root", str(native),
            "--native-pit-root", str(native),
            "--monthly", "2025-01",
            "--daily", "2025-02-01",
        ])



def test_p5_b1_daily_only_fallback_for_unavailable_monthly_archive(tmp_path, capsys):
    import json

    from pit_research import p5_archive_pilot_cli as cli

    archive = tmp_path / "archives"
    (archive / "daily").mkdir(parents=True)
    native = tmp_path / "native"
    native.mkdir()
    dec = _ms(2026, 12)
    _archive(
        archive / "daily", 2026, 11, [_record(dec - 300_000)],
        name="BTCUSDT-5m-2026-11-30.zip",
    )
    _archive(
        archive / "daily", 2026, 12, [_record(dec)],
        name="BTCUSDT-5m-2026-12-01.zip",
    )
    assert cli.main([
        "--archive-root", str(archive),
        "--native-pit-root", str(native),
        "--daily", "2026-11-30",
        "--daily", "2026-12-01",
    ]) == 0
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["sequence_audit"]["source_periods"] == [
        "2026-11-30", "2026-12-01",
    ]
    assert receipt["sequence_audit"]["missing_bars_within_observed_span"] == 0


def test_p5_b1_cli_rejects_out_of_order_daily_files(tmp_path):
    from pit_research import p5_archive_pilot_cli as cli

    archive = tmp_path / "archives"
    archive.mkdir()
    native = tmp_path / "native"
    native.mkdir()
    with pytest.raises(SystemExit):
        cli.main([
            "--archive-root", str(archive),
            "--native-pit-root", str(native),
            "--daily", "2026-12-01",
            "--daily", "2026-11-30",
        ])
