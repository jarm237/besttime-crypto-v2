"""P5-C1-B offline stats regression against the actual P2 math (synthetic sources).

These dataclass fixtures model trusted-loader output, not exchange-signed or
first-seen PIT records. Real-source Windows replay is a separate field gate.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256

import pytest

from pit_research.archive_verified import BAR_MS, VerifiedKline, VerifiedMonthlyKlines
from pit_research.p5_c_historical_stats import (
    calculate_archive_only_statistics, load_historical_archive_periods,
)
from pit_research.risk_contract import Horizon
from pit_research.risk_geometry import OhlcBar, compute_ewma_reference
from pit_research.p5_c_historical_stats import EXACT_INSTRUMENT
from pit_research.p5_c1_archive_stats_cli import _assess_pinned_50d_pilot, _rehash_source_receipts

AS_OF = int(datetime(2026, 12, 21, tzinfo=timezone.utc).timestamp() * 1000)
NOV_START = int(datetime(2026, 11, 1, tzinfo=timezone.utc).timestamp() * 1000)
SHA = "a" * 64


def _bar(i: int, sha: str = SHA) -> VerifiedKline:
    stamp = NOV_START + i * BAR_MS
    # Deterministic changing returns, no fabricated NaN/zero prices.
    price = 45000.0 + (i % 120) * .75 + i * .001
    opening = price - .15
    return VerifiedKline(
        venue="binance_um", instrument_type="usd_m_perpetual", symbol="BTCUSDT",
        interval="5m", open_time_ms=stamp, close_time_ms=stamp + BAR_MS - 1,
        open=opening, high=price + .4, low=opening - .4, close=price,
        volume=0, quote_volume=0, trade_count=0,
        taker_buy_base_volume=0, taker_buy_quote_volume=0,
        raw_open_time=stamp, raw_close_time=stamp + BAR_MS - 1,
        raw_unit="ms", source_zip_sha256=sha,
    )


def _periods(*, missing_days: tuple[int, ...] = ()) -> tuple[VerifiedMonthlyKlines, ...]:
    periods = [
        VerifiedMonthlyKlines(
            venue="binance_um", instrument_type="usd_m_perpetual",
            symbol="BTCUSDT", year=2026, month=11, timestamp_unit="ms",
            zip_sha256=SHA, bars=tuple(_bar(i) for i in range(30 * 288)),
            duplicate_exact_count=0, header_present=True,
            expected_bar_count=30 * 288, missing_bar_count=0,
        )
    ]
    for day in range(1, 21):
        if day in missing_days:
            continue
        sha = f"{day:064x}"
        start = 30 * 288 + (day - 1) * 288
        periods.append(VerifiedMonthlyKlines(
            venue="binance_um", instrument_type="usd_m_perpetual", symbol="BTCUSDT",
            year=2026, month=12, day=day, timestamp_unit="ms",
            zip_sha256=sha, bars=tuple(_bar(i, sha) for i in range(start, start + 288)),
            duplicate_exact_count=0, header_present=True,
            expected_bar_count=288, missing_bar_count=0,
        ))
    return tuple(periods)


def test_c1b_full_50d_24h_reuses_p2_ewma_baseline_without_new_seeding():
    periods = _periods()
    report = calculate_archive_only_statistics(periods, archive_cutoff_ms=AS_OF, horizon=Horizon.H24)
    assert report["archive_input_bar_count"] == 14_400
    assert report["metric_window_bar_count"] == 8_641
    assert report["metric_window_missing_bars"] == 0
    assert report["metric_window_start_ms"] == int(datetime(
        2026, 11, 20, 23, 55, tzinfo=timezone.utc,
    ).timestamp() * 1000)
    assert report["pre_window_loaded_bar_count"] == 14_400 - 8_641
    assert report["ewma_actual_contiguous_4h_blocks"] == 299
    assert report["ewma_effective_used_bar_count"] == 299 * 48 + 1
    assert report["warmup_bar_count"] == (299 - 180) * 48
    sensitivity = report["ewma_input_sensitivity"]
    assert sensitivity["full_input_bars"] == 14_400
    assert sensitivity["short_input_bars"] == 8_641
    assert sensitivity["full_total_5m_return_count"] == 14_399
    assert sensitivity["short_total_5m_return_count"] == 8_640
    assert sensitivity["full_complete_4h_return_count"] == 299 * 48
    assert sensitivity["short_complete_4h_return_count"] == 180 * 48
    assert sensitivity["full_unused_initial_5m_return_count"] == 47
    assert sensitivity["short_unused_initial_5m_return_count"] == 0
    assert sensitivity["full_unused_prefix_first_open_ms"] == NOV_START
    assert sensitivity["full_unused_prefix_last_open_ms"] == NOV_START + 46 * BAR_MS
    assert sensitivity["full_input_seed_anchor_open_ms"] == NOV_START + 47 * BAR_MS
    assert sensitivity["full_seed_first_block_end_open_ms"] == NOV_START + 95 * BAR_MS
    assert sensitivity["short_input_seed_anchor_open_ms"] == AS_OF - 8_641 * BAR_MS
    assert sensitivity["short_seed_first_block_end_open_ms"] == AS_OF - (8_641 - 48) * BAR_MS
    assert sensitivity["full_seed_first_block_rv_4h"] >= 0.0
    assert sensitivity["short_seed_first_block_rv_4h"] >= 0.0
    assert sensitivity["full_seed_first_block_rv_4h"] != sensitivity["short_seed_first_block_rv_4h"]
    assert sensitivity["full_initial_seed_retention_to_last_block"] == pytest.approx(
        (.94 ** (4 / 24)) ** 298
    )
    assert sensitivity["short_initial_seed_retention_to_last_block"] == pytest.approx(
        (.94 ** (4 / 24)) ** 179
    )
    assert sensitivity["extra_complete_4h_blocks"] == 119
    assert 0.989 < sensitivity["lambda_4h"] < 0.991
    assert sensitivity["lambda_extra_block_retention"] == pytest.approx(0.293113460689)
    assert sensitivity["full_input_ann_vol_pct"] == report["ewma"][
        "ewma_annualized_vol_pct_reference"
    ]["value"]
    assert sensitivity["p2_4h_block_alignment"] == "BACKWARD_FROM_LAST_CLOSED_BAR"
    assert sensitivity["shared_trailing_4h_block_count"] == 180
    assert sensitivity["shared_trailing_4h_block_mismatch_count"] == 0
    assert sensitivity["shared_trailing_4h_blocks_exactly_aligned"] is True
    assert sensitivity["full_seed_anchor_phase_ms"] == 4 * 3_600_000 - BAR_MS
    assert sensitivity["short_seed_anchor_phase_ms"] == 4 * 3_600_000 - BAR_MS
    assert sensitivity["full_seed_first_block_end_phase_ms"] == 4 * 3_600_000 - BAR_MS
    assert sensitivity["short_seed_first_block_end_phase_ms"] == 4 * 3_600_000 - BAR_MS
    assert sensitivity["latest_4h_block_end_open_ms"] == AS_OF - BAR_MS
    assert sensitivity["precision_diagnostic_parity"] == "MATCHES_P2_ROUNDED_4DP"
    assert sensitivity["p2_formatted_vol_pct_digits"] == 4
    assert round(sensitivity["full_input_unrounded_ann_vol_pct"], 4) == (
        sensitivity["full_input_ann_vol_pct"]
    )
    assert round(sensitivity["short_input_unrounded_ann_vol_pct"], 4) == (
        sensitivity["short_input_ann_vol_pct"]
    )
    assert sensitivity["unrounded_difference_percentage_points"] == pytest.approx(
        sensitivity["full_input_unrounded_ann_vol_pct"] -
        sensitivity["short_input_unrounded_ann_vol_pct"]
    )
    assert report["source_archive_gap_count"] == 0
    assert report["source_boundary_missing_bars"] == 0
    assert report["source_periods"][0] == "2026-11"
    assert report["source_periods"][1] == "2026-12-01"
    assert report["source_periods"][-1] == "2026-12-20"
    assert report["archive_first_open_ms"] == NOV_START
    assert report["archive_last_closed_open_ms"] == AS_OF - BAR_MS
    assert report["archive_last_closed_close_ms"] == AS_OF - 1
    assert report["source_period_diagnostics"][0]["header_present"] is True
    assert report["source_period_diagnostics"][0]["timestamp_unit"] == "ms"
    assert report["source_period_diagnostics"][0]["zero_volume_bar_count"] == 8_640
    assert report["source_period_diagnostics"][-1]["last_close_ms"] == AS_OF - 1
    assert report["archive_as_of_ms"] == AS_OF
    assert report["rv"]["status"] == "VALID"
    assert report["ewma"]["status"] == "BASELINE_ONLY"
    assert report["historical_excursion"]["status"] == "VALID"
    assert report["historical_excursion"]["effective_non_overlapping_count"] == 49
    assert report["direct_overlap_match_count"] is None
    assert report["provenance_rollup"] == "ARCHIVE_CHECKSUM_ONLY_DIRECT_NATIVE_OVERLAP_UNASSESSED"
    assert report["archive_input_provenance_counts"] == {
        "CHECKSUM_VERIFIED_RECONSTRUCTED": 14_400
    }
    assert report["source_presence_audit_status"] == "NOT_EVALUATED_NO_NATIVE_RECEIPT_INPUT"
    assert report["native_first_seen_claim_for_archive"] == "NOT_ESTABLISHED"
    assert report["live_trading"] == "DISABLED"

    # Compare to P2's very same function on exactly the same 50D bars.
    original = tuple(
        OhlcBar(
            open_time_ms=b.open_time_ms, close_time_ms=b.close_time_ms,
            open=b.open, high=b.high, low=b.low, close=b.close,
        ) for period in periods for b in period.bars
    )
    p2 = compute_ewma_reference(EXACT_INSTRUMENT, Horizon.H24, original, BAR_MS)
    assert report["ewma"] == p2
    # Additional historical warmup changes the seed/input horizon, not formula.
    shorter = compute_ewma_reference(EXACT_INSTRUMENT, Horizon.H24, original[-8641:], BAR_MS)
    assert shorter["status"] == "BASELINE_ONLY"
    assert report["ewma_actual_contiguous_4h_blocks"] > 180


def test_c1b_72h_excursion_remains_insufficient_with_50d_archive():
    result = calculate_archive_only_statistics(
        _periods(), archive_cutoff_ms=AS_OF, horizon=Horizon.H72,
    )
    assert result["rv"]["status"] == "VALID"
    assert result["ewma"]["status"] == "BASELINE_ONLY"
    assert result["historical_excursion"]["status"] == "INSUFFICIENT_DATA"
    assert result["historical_excursion"]["effective_non_overlapping_count"] == 16


def test_c1b_missing_dec01_bridge_blocks_30d_ewma_not_native_metrics():
    report = calculate_archive_only_statistics(
        _periods(missing_days=(1,)), archive_cutoff_ms=AS_OF,
        horizon=Horizon.H24,
    )
    assert report["source_boundary_missing_bars"] == 288
    assert report["source_archive_gap_count"] == 288
    assert report["metric_window_missing_bars"] == 288
    assert report["ewma"]["status"] == "INSUFFICIENT_DATA"
    assert report["ewma"]["reason_code"] == "INSUFFICIENT_CONTIGUOUS_BARS"
    assert report["p2_p4_integration"] == "NOT_AUTHORIZED"


def test_c1b_archive_short_tail_never_pretends_requested_asof():
    no_last_day = calculate_archive_only_statistics(
        _periods(missing_days=(20,)), archive_cutoff_ms=AS_OF,
        horizon=Horizon.H24,
    )
    assert no_last_day["archive_as_of_ms"] == AS_OF - 288 * BAR_MS
    assert no_last_day["requested_archive_cutoff_ms"] == AS_OF
    assert no_last_day["ewma"]["status"] == "INSUFFICIENT_DATA"
    assert no_last_day["ewma"]["reason_code"] == "ARCHIVE_TAIL_BEHIND_REQUESTED_CUTOFF"


def test_c1b_wrong_feed_and_cutoff_fail_closed():
    periods = _periods()
    with pytest.raises(ValueError, match="feed/instrument mismatch|exact USD-M"):
        calculate_archive_only_statistics(
            (replace(periods[0], venue="binance_spot", instrument_type="spot"),),
            archive_cutoff_ms=AS_OF, horizon=Horizon.H24,
        )
    with pytest.raises(ValueError, match="align"):
        calculate_archive_only_statistics(
            periods, archive_cutoff_ms=AS_OF + 1, horizon=Horizon.H24,
        )
    with pytest.raises(ValueError, match="Only"):
        calculate_archive_only_statistics(
            periods, archive_cutoff_ms=AS_OF, horizon=Horizon.H4,
        )


def test_c1b_loader_must_start_dec1_after_nov_month(tmp_path):
    root = tmp_path / "archive"
    root.mkdir()
    with pytest.raises(ValueError, match="immediately after"):
        load_historical_archive_periods(
            root, monthly_year=2026, monthly_month=11,
            daily_start=(2026, 12, 2), daily_end=(2026, 12, 20),
            archive_cutoff_ms=AS_OF,
        )
    with pytest.raises((FileNotFoundError, OSError)):
        load_historical_archive_periods(
            root, monthly_year=2026, monthly_month=11,
            daily_start=(2026, 12, 1), daily_end=(2026, 12, 20),
            archive_cutoff_ms=AS_OF,
        )



def test_c1b_rejects_source_zip_or_checksum_symlink_escaping_root(tmp_path):
    root = tmp_path / "approved_archives"
    (root / "monthly").mkdir(parents=True)
    (root / "daily").mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    name = "BTCUSDT-5m-2026-11.zip"
    link = root / "monthly" / name
    try:
        link.symlink_to(outside / "untrusted.zip")
    except (OSError, NotImplementedError):
        pytest.skip("OS does not permit creating symlinks for this fixture")
    with pytest.raises(ValueError, match="escapes verified archive root"):
        load_historical_archive_periods(
            root, monthly_year=2026, monthly_month=11,
            daily_start=(2026, 12, 1), daily_end=(2026, 12, 20),
            archive_cutoff_ms=AS_OF,
        )

    link.unlink()
    link.write_bytes(b"placeholder ZIP not parsed")
    checksum_link = link.with_name(name + ".CHECKSUM")
    try:
        checksum_link.symlink_to(outside / "untrusted.CHECKSUM")
    except (OSError, NotImplementedError):
        pytest.skip("OS does not permit checksum symlink fixture")
    with pytest.raises(ValueError, match="escapes verified archive root"):
        load_historical_archive_periods(
            root, monthly_year=2026, monthly_month=11,
            daily_start=(2026, 12, 1), daily_end=(2026, 12, 20),
            archive_cutoff_ms=AS_OF,
        )



def test_c1b_pin_gate_recognizes_exact_50d_and_does_not_promote_72h_excursion():
    periods = _periods()
    results = {
        h.value: calculate_archive_only_statistics(
            periods, archive_cutoff_ms=AS_OF, horizon=h,
        ) for h in (Horizon.H24, Horizon.H72)
    }
    gate = _assess_pinned_50d_pilot(periods, results)
    assert gate["verdict"] == "PASS_PINNED_50D_SOURCE_WINDOW"
    assert gate["failures"] == []
    assert gate["expected_last_close_ms"] == AS_OF - 1
    assert results["72H"]["historical_excursion"]["status"] == "INSUFFICIENT_DATA"
    missing_bridge = _periods(missing_days=(1,))
    faulty = {
        h.value: calculate_archive_only_statistics(
            missing_bridge, archive_cutoff_ms=AS_OF, horizon=h,
        ) for h in (Horizon.H24, Horizon.H72)
    }
    failed = _assess_pinned_50d_pilot(missing_bridge, faulty)
    assert failed["verdict"] == "FAIL_PINNED_50D_SOURCE_WINDOW"
    assert failed["failures"]


def test_c1b_offline_receipts_include_both_zip_and_checksum_file_sha(tmp_path):
    root = tmp_path / "archives"
    (root / "monthly").mkdir(parents=True)
    blob = b"synthetic ZIP receipt bytes, NOT A VALID BINANCE ARCHIVE"
    digest = sha256(blob).hexdigest()
    name = "BTCUSDT-5m-2026-11.zip"
    (root / "monthly" / name).write_bytes(blob)
    checksum_bytes = f"{digest}  {name}\r\n".encode("utf-8")
    (root / "monthly" / (name + ".CHECKSUM")).write_bytes(checksum_bytes)
    source = replace(_periods()[0], zip_sha256=digest)
    receipts = _rehash_source_receipts(root, (source,))
    assert len(receipts) == 1
    receipt = receipts[0]
    assert receipt["zip_sha256_rehashed"] == digest
    assert receipt["checksum_sha256"] == sha256(checksum_bytes).hexdigest()
    assert receipt["checksum_declared_name"] == name
    assert receipt["actual_download_url_and_timestamp_receipt"] == "OPERATOR_SEPARATE_RECEIPT_REQUIRED"
    assert receipt["official_download_url_expected"].endswith("/monthly/klines/BTCUSDT/5m/" + name)
    (root / "monthly" / (name + ".CHECKSUM")).write_text(
        f"{'0'*64}  {name}\n", encoding="utf-8",
    )
    with pytest.raises(ValueError, match="changed after verified load"):
        _rehash_source_receipts(root, (source,))
