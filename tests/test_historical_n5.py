"""Deterministic N5 tests: Binance 5m historical archive adapter, provenance, timing, and DEV baselines."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
import zipfile

import pytest

from pit_research import (
    ArchiveProvenanceRecord,
    BARS_PER_DAY,
    FEATURE_NOT_READY_COVERAGE_GAP,
    FEATURE_READY,
    HISTORICAL_AVAILABILITY_MODEL,
    N5_DECISION_OFFSET_MS,
    PROVENANCE_HISTORICAL_DEV,
    STATUS_TARGET_COVERAGE_GAP,
    STATUS_TARGET_NOT_MATURE,
    build_binance_monthly_urls,
    build_daily_decision_grid,
    build_forecast_panel,
    compute_daily_realized_metrics,
    download_monthly_archives,
    evaluate_baselines_expanding_dev,
    historical_assumed_available_at_ms,
    load_binance_5m_archive,
    load_historical_5m_dataset,
    parse_official_checksum,
    purged_chronological_split,
    validate_epoch_ms,
    verify_archive_checksum,
    write_dev_json_artifact,
)
from pit_research.dataset import FIVE_MIN_MS
from pit_research.historical import month_bounds_utc_ms
from pit_research.targets import DAY_MS


def _write_synthetic_monthly_zip(
    tmp_dir: Path,
    *,
    stream_id: str,
    year: int,
    month: int,
    include_header: bool = True,
    drop_indices: set[int] | None = None,
    duplicate_index: int | None = None,
    conflict_duplicate_index: int | None = None,
    truncate_close_index: int | None = None,
    swap_order_indices: tuple[int, int] | None = None,
    bad_unit_index: int | None = None,
    bad_unit_mode: str = "microseconds",
    start_price: float = 40_000.0,
) -> tuple[Path, Path, ArchiveProvenanceRecord]:
    start_ms, _end_ms, n_bars = month_bounds_utc_ms(year, month)
    drop = drop_indices or set()
    rows: list[list[str]] = []
    px = start_price
    for i in range(n_bars):
        open_ms = start_ms + i * FIVE_MIN_MS
        close_ms = open_ms + FIVE_MIN_MS - 1
        # Deterministic realistic volatility variation across days
        day_idx = i // BARS_PER_DAY
        scale = 0.0007 + 0.0003 * math.sin(day_idx * 0.41) + 0.0002 * ((day_idx % 5) / 4.0)
        r = (1.1 * scale) if ((i + day_idx) % 3 != 0) else (-1.25 * scale)
        if i % BARS_PER_DAY == 120 and day_idx % 6 == 0:
            r = -8.0 * scale
        o_px = px
        c_px = px * math.exp(r)
        h_px = max(o_px, c_px) * 1.0005
        l_px = min(o_px, c_px) * 0.9995
        px = c_px

        if i in drop:
            continue
        if i == truncate_close_index:
            close_ms = open_ms + 45_000  # Truncated 45s candle (matches real Spot anomaly)

        ot_str = str(open_ms)
        ct_str = str(close_ms)
        if i == bad_unit_index:
            if bad_unit_mode == "seconds":
                ot_str = str(open_ms // 1000)
            elif bad_unit_mode == "microseconds":
                ot_str = str(open_ms * 1000)
            elif bad_unit_mode == "nanoseconds":
                ot_str = str(open_ms * 1_000_000)

        row = [
            ot_str, f"{o_px:.6f}", f"{h_px:.6f}", f"{l_px:.6f}", f"{c_px:.6f}",
            "12.34", ct_str, "500000.0", "100", "6.0", "250000.0", "0",
        ]
        rows.append(row)
        if i == duplicate_index:
            rows.append(list(row))
        if i == conflict_duplicate_index:
            bad_dup = list(row)
            bad_dup[4] = f"{c_px * 1.05:.6f}"
            rows.append(bad_dup)

    if swap_order_indices is not None:
        a, b = swap_order_indices
        rows[a], rows[b] = rows[b], rows[a]

    fname = f"BTCUSDT-5m-{year:04d}-{month:02d}.zip"
    csv_name = f"BTCUSDT-5m-{year:04d}-{month:02d}.csv"
    zip_path = tmp_dir / fname
    csum_path = tmp_dir / f"{fname}.CHECKSUM"

    lines: list[str] = []
    if include_header:
        lines.append("open_time,open,high,low,close,volume,close_time,quote_volume,count,taker_buy_volume,taker_buy_quote_volume,ignore")
    lines.extend(",".join(r) for r in rows)
    csv_bytes = ("\n".join(lines) + "\n").encode("utf-8")

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(csv_name, csv_bytes)

    digest = hashlib.sha256(zip_path.read_bytes()).hexdigest()
    csum_path.write_text(f"{digest}  {fname}\n", encoding="utf-8")
    zip_url, csum_url, _ = build_binance_monthly_urls(stream_id, year, month)
    rec = ArchiveProvenanceRecord(
        stream_id=stream_id,
        source="binance_um" if stream_id == "um_kline_5m" else "binance_spot",
        symbol="BTCUSDT",
        year=year,
        month=month,
        filename=fname,
        zip_url=zip_url,
        checksum_url=csum_url,
        local_zip_path=str(zip_path),
        local_checksum_path=str(csum_path),
        downloaded_at_utc="2026-12-06T00:00:00.000Z",
        byte_size=zip_path.stat().st_size,
        official_checksum_sha256=digest,
        computed_zip_sha256=digest,
        checksum_verified=True,
        reused_cached_verified=False,
    )
    return zip_path, csum_path, rec


# 1. Official archive checksum verification (valid, tampered ZIP, filename mismatch, malformed)
def test_01_archive_checksum_verification(tmp_path: Path):
    zp, cp, _ = _write_synthetic_monthly_zip(tmp_path, stream_id="um_kline_5m", year=2022, month=1)
    res = verify_archive_checksum(zp, cp)
    assert res["checksum_verified"] is True
    assert res["computed_zip_sha256"] == res["official_checksum_sha256"]

    # Tampered ZIP fails closed
    zp.write_bytes(zp.read_bytes() + b"corrupt")
    with pytest.raises(ValueError, match="checksum mismatch"):
        verify_archive_checksum(zp, cp)

    # Filename mismatch fails closed
    zp2, cp2, _ = _write_synthetic_monthly_zip(tmp_path, stream_id="um_kline_5m", year=2022, month=2)
    digest2, _ = parse_official_checksum(cp2.read_text(encoding="utf-8"))
    cp2.write_text(f"{digest2}  OTHER-5m-2022-02.zip\n", encoding="utf-8")
    with pytest.raises(ValueError, match="filename mismatch"):
        verify_archive_checksum(zp2, cp2)

    # Malformed checksum fails closed
    cp2.write_text("not-a-sha256  BTCUSDT-5m-2022-02.zip\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Malformed SHA-256"):
        verify_archive_checksum(zp2, cp2)


# 2. Timestamp unit validation, UTC boundaries, Spot/Perp URL separation, and 2024-2026 DEV guard
def test_02_timestamp_units_utc_boundaries_and_dev_guard(tmp_path: Path):
    assert validate_epoch_ms("1640995200000") == 1_640_995_200_000  # 2022-01-01T00:00:00Z
    with pytest.raises(ValueError, match="seconds"):
        validate_epoch_ms("1640995200")
    with pytest.raises(ValueError, match="microseconds"):
        validate_epoch_ms("1640995200000000")
    with pytest.raises(ValueError, match="microseconds"):
        validate_epoch_ms("1640995200000000000")
    with pytest.raises(ValueError, match="Non-integer"):
        validate_epoch_ms("2022-01-01T00:00:00Z")

    # Microsecond archive row rejected on load
    zp_us, cp_us, _ = _write_synthetic_monthly_zip(
        tmp_path, stream_id="spot_kline_5m", year=2022, month=1, bad_unit_index=5, bad_unit_mode="microseconds"
    )
    with pytest.raises(ValueError, match="microseconds"):
        load_binance_5m_archive(zp_us, cp_us, stream_id="spot_kline_5m", year=2022, month=1)

    # Separate Spot vs Perp URLs
    u_zip, _, _ = build_binance_monthly_urls("um_kline_5m", 2022, 1)
    s_zip, _, _ = build_binance_monthly_urls("spot_kline_5m", 2022, 1)
    assert "/data/futures/um/monthly/klines/" in u_zip
    assert "/data/spot/monthly/klines/" in s_zip

    # 2024-2026 DEV guard rejects 2024-01 download
    with pytest.raises(ValueError, match="exceeds DEV guard"):
        download_monthly_archives("um_kline_5m", [(2024, 1)], tmp_path / "out")

    # Guard refuses writing inside raw native-PIT evidence root
    ev_root = tmp_path / "pit_evidence_soak_24h"
    ev_root.mkdir()
    with pytest.raises(ValueError, match="cannot reside inside native-PIT evidence root"):
        download_monthly_archives("um_kline_5m", [(2022, 1)], ev_root / "sub", forbidden_evidence_roots=[ev_root])
    with pytest.raises(ValueError, match="cannot reside inside native-PIT evidence root"):
        write_dev_json_artifact({"ok": True}, ev_root / "bad.json", forbidden_evidence_roots=[ev_root])


# 3. Duplicate timestamps, nonmonotonic ordering, truncated close_time, and missing 5m rows
def test_03_duplicate_missing_nonmonotonic_and_truncated_rows(tmp_path: Path):
    # Exact duplicate + nonmonotonic swap + missing bar + truncated close_time
    zp, cp, _ = _write_synthetic_monthly_zip(
        tmp_path,
        stream_id="spot_kline_5m",
        year=2022,
        month=2,
        include_header=False,  # Spot CSVs have no header
        drop_indices={50, 51},
        duplicate_index=10,
        truncate_close_index=200,
        swap_order_indices=(300, 301),
    )
    recs, qa = load_binance_5m_archive(zp, cp, stream_id="spot_kline_5m", year=2022, month=2)
    assert qa["header_skipped"] is False
    assert qa["expected_bar_count"] == 28 * BARS_PER_DAY
    assert qa["duplicate_exact_count"] == 1
    assert qa["duplicate_conflict_count"] == 0
    assert qa["nonmonotonic_count"] >= 2  # 1 from duplicate + 1 from swap
    assert qa["unexpected_close_time_count"] == 1
    # 2 dropped + 1 rejected truncated close_time = 3 missing bars, NEVER interpolated
    assert qa["missing_bar_count"] == 3
    assert qa["unique_valid_bar_count"] == 28 * BARS_PER_DAY - 3
    assert len(recs) == 28 * BARS_PER_DAY - 3
    assert len(qa["missing_intervals"]) == 2

    # Conflicting duplicate fails closed
    zp_bad, cp_bad, _ = _write_synthetic_monthly_zip(
        tmp_path, stream_id="um_kline_5m", year=2022, month=2, conflict_duplicate_index=15
    )
    with pytest.raises(ValueError, match="conflicting duplicate"):
        load_binance_5m_archive(zp_bad, cp_bad, stream_id="um_kline_5m", year=2022, month=2)


# 4 & 5. 288-return daily RV completeness & strict HISTORICAL_NON_NATIVE_PIT_DEV provenance
def test_04_05_288_return_completeness_and_historical_provenance(tmp_path: Path):
    # Drop one interior bar on 2022-01-03 (day index 2, bar 100) AND anchor bar 2022-01-09T23:55Z
    drop_interior = 2 * BARS_PER_DAY + 100
    drop_boundary_anchor = 8 * BARS_PER_DAY + (BARS_PER_DAY - 1)  # 2022-01-09 23:55Z
    _, _, arc = _write_synthetic_monthly_zip(
        tmp_path,
        stream_id="um_kline_5m",
        year=2022,
        month=1,
        drop_indices={drop_interior, drop_boundary_anchor},
    )
    ds, _ = load_historical_5m_dataset([arc], dataset_name="hist_test", stream_id="um_kline_5m")

    # Verify strict non-native historical provenance on every ObservationRecord
    sample = ds.records[0]
    assert sample.capture_origin == "BACKFILLED"
    assert sample.is_native is False
    assert "BACKFILLED_NOT_NATIVE_PIT" in sample.data_quality_flags
    assert "HISTORICAL_ASSUMED_AVAILABILITY_NOT_NATIVE_OBSERVED" in sample.data_quality_flags
    assert sample.values["source_provenance"] == PROVENANCE_HISTORICAL_DEV
    assert sample.values["historical_availability_model"] == HISTORICAL_AVAILABILITY_MODEL
    assert sample.observed_at == sample.values["historical_assumed_available_at_ms"]
    assert sample.observed_at == historical_assumed_available_at_ms(sample.exchange_event_time, "um_kline_5m")

    # Cannot relabel historical dataset as native_only=True
    with pytest.raises(ValueError, match="native_only=False"):
        build_forecast_panel(
            ds, stream_id="um_kline_5m",
            decision_times_ms=build_daily_decision_grid("2022-01-05", "2022-01-05"),
            source_provenance=PROVENANCE_HISTORICAL_DEV, native_only=True,
        )

    pool = {int(r.values["open_time_ms"]): r for r in ds.records}
    jan01_ms, _, _ = month_bounds_utc_ms(2022, 1)
    # Day 1 (2022-01-02): complete 288 returns (289 contiguous bars including Jan 1 23:55Z anchor) -> READY
    m_ok, st_ok, _ = compute_daily_realized_metrics(pool, jan01_ms + 1 * DAY_MS)
    assert st_ok == FEATURE_READY and m_ok is not None and m_ok.bar_count == BARS_PER_DAY
    # Day 2 (2022-01-03): 1 missing interior bar -> COVERAGE_GAP
    m_gap, st_gap, _ = compute_daily_realized_metrics(pool, jan01_ms + 2 * DAY_MS)
    assert st_gap == FEATURE_NOT_READY_COVERAGE_GAP and m_gap is None
    # Day 9 (2022-01-10): missing prior-day 23:55Z boundary anchor close -> COVERAGE_GAP
    m_anc, st_anc, _ = compute_daily_realized_metrics(pool, jan01_ms + 9 * DAY_MS)
    assert st_anc == FEATURE_NOT_READY_COVERAGE_GAP and m_anc is None


# 6. Forecast timing contract audit (00:05:00Z causal target_start >= decision_at vs legacy calendar overlap)
def test_06_causal_forecast_timing_and_availability(tmp_path: Path):
    _, _, arc1 = _write_synthetic_monthly_zip(tmp_path, stream_id="um_kline_5m", year=2021, month=12)
    _, _, arc2 = _write_synthetic_monthly_zip(tmp_path, stream_id="um_kline_5m", year=2022, month=1)
    ds, _ = load_historical_5m_dataset([arc1, arc2], dataset_name="timing_test", stream_id="um_kline_5m")

    dec_jan01 = build_daily_decision_grid("2022-01-01", "2022-01-01", decision_offset_ms=N5_DECISION_OFFSET_MS)[0]
    jan01_midnight = dec_jan01 - N5_DECISION_OFFSET_MS

    # Causal N5/N4 mode: target_start == decision_at (00:05:00Z), NEVER 00:00:00Z
    causal_rows = build_forecast_panel(
        ds, stream_id="um_kline_5m", decision_times_ms=[dec_jan01], horizon_days=1,
        source_provenance=PROVENANCE_HISTORICAL_DEV, native_only=False,
        enforce_causal_target_start=True,
    )
    r = causal_rows[0]
    assert r.coverage_status == FEATURE_READY
    assert r.feature_available_at == jan01_midnight + 75_000  # 00:01:15Z strictly < 00:05:00Z
    assert r.feature_available_at <= r.decision_at
    assert r.target_start == r.decision_at == jan01_midnight + FIVE_MIN_MS
    assert r.target_end == r.target_start + DAY_MS - 1
    assert r.target_observed_at is not None and r.target_observed_at > r.target_end
    assert r.feature_lineage["target_mode"] == "rolling_causal_from_decision_at"

    # Legacy N3 mode contrast: snaps backwards to 00:00:00Z (< decision_at = 00:05:00Z)
    legacy_rows = build_forecast_panel(
        ds, stream_id="um_kline_5m", decision_times_ms=[dec_jan01], horizon_days=1,
        source_provenance=PROVENANCE_HISTORICAL_DEV, native_only=False,
        enforce_causal_target_start=False,
    )
    assert legacy_rows[0].target_start == jan01_midnight < legacy_rows[0].decision_at
    assert legacy_rows[0].feature_lineage["target_mode"] == "calendar_utc_day_legacy"


# 7 & 8. Chronological fold maturity, overlapping 3d purge, real-data adapter parity & deterministic B0-B5 fit
def test_07_08_expanding_dev_maturity_3d_purge_parity_and_determinism(tmp_path: Path):
    arcs = []
    px = 35_000.0
    for ym in ((2021, 11), (2021, 12), (2022, 1), (2022, 2), (2022, 3)):
        _, _, arc = _write_synthetic_monthly_zip(
            tmp_path, stream_id="um_kline_5m", year=ym[0], month=ym[1], start_price=px
        )
        arcs.append(arc)
        px *= 1.02

    ds, qa = load_historical_5m_dataset(arcs, dataset_name="dev_parity_test", stream_id="um_kline_5m")
    assert qa["total_missing_bars"] == 0

    decs = build_daily_decision_grid("2021-12-05", "2022-03-31")
    panel_1d = build_forecast_panel(
        ds, stream_id="um_kline_5m", decision_times_ms=decs, horizon_days=1,
        source_provenance=PROVENANCE_HISTORICAL_DEV, native_only=False,
        enforce_causal_target_start=True,
    )
    panel_3d = build_forecast_panel(
        ds, stream_id="um_kline_5m", decision_times_ms=decs, horizon_days=3,
        source_provenance=PROVENANCE_HISTORICAL_DEV, native_only=False,
        enforce_causal_target_start=True,
    )

    # Final day (2022-03-31) has immature 1d target (needs 2022-04-01 00:00Z bar); final 3 days immature for 3d
    assert panel_1d[-1].coverage_status == STATUS_TARGET_NOT_MATURE
    assert all(r.coverage_status == STATUS_TARGET_NOT_MATURE for r in panel_3d[-3:])

    # Adapter RV numeric parity against direct compute_daily_realized_metrics
    pool = {int(r.values["open_time_ms"]): r for r in ds.records}
    sample_row = panel_1d[10]
    prev_midnight = ((sample_row.decision_at // DAY_MS) * DAY_MS) - DAY_MS
    direct_m, direct_st, _ = compute_daily_realized_metrics(pool, prev_midnight)
    assert direct_st == FEATURE_READY and direct_m is not None
    assert sample_row.features["rv_1d"] == pytest.approx(direct_m.rv, rel=1e-14)
    assert sample_row.features["rs_pos_1d"] + sample_row.features["rs_neg_1d"] == pytest.approx(direct_m.rv, rel=1e-12)
    assert sample_row.features["c_1d"] + sample_row.features["j_1d"] == pytest.approx(direct_m.rv, rel=1e-12)

    # Overlapping 3d target purge check
    cutoff_ms = build_daily_decision_grid("2022-02-15", "2022-02-15")[0]
    train3, purged3, eval3 = purged_chronological_split(panel_3d, train_cutoff_ms=cutoff_ms, embargo_days=3)
    assert all(r.target_end <= cutoff_ms and r.target_observed_at <= cutoff_ms for r in train3)
    assert min(r.decision_at for r in eval3) >= cutoff_ms + 3 * DAY_MS
    assert len(purged3) >= 6  # 4 overlapping/unobserved train days + 2 embargo days

    # Deterministic expanding DEV evaluation across all 6 baselines (B0-B5)
    fold_specs = [
        {"fold_id": "f1", "train_cutoff_ms": build_daily_decision_grid("2022-01-31", "2022-01-31")[0],
         "eval_end_ms": build_daily_decision_grid("2022-02-28", "2022-02-28")[0]},
        {"fold_id": "f2", "train_cutoff_ms": build_daily_decision_grid("2022-02-28", "2022-02-28")[0],
         "eval_end_ms": build_daily_decision_grid("2022-03-31", "2022-03-31")[0]},
    ]
    res1_a = evaluate_baselines_expanding_dev(panel_1d, fold_specs=fold_specs, embargo_days=1)
    res1_b = evaluate_baselines_expanding_dev(panel_1d, fold_specs=fold_specs, embargo_days=1)
    res3 = evaluate_baselines_expanding_dev(panel_3d, fold_specs=fold_specs, embargo_days=3)

    assert res1_a == res1_b  # 100% deterministic across repeated runs
    assert res1_a["confirmatory_tests_executed"] is False
    assert res1_a["independent_oos"] is False
    assert res1_a["auto_promoted_model"] is None
    assert res1_a["source_provenance"] == PROVENANCE_HISTORICAL_DEV
    assert set(res1_a["pooled_matched_common_sample_metrics"].keys()) == {"B0", "B1", "B2", "B3", "B4", "B5"}
    assert set(res3["pooled_matched_common_sample_metrics"].keys()) == {"B0", "B1", "B2", "B3", "B4", "B5"}
    for mid in ("B0", "B1", "B2", "B3", "B4", "B5"):
        assert res1_a["pooled_matched_common_sample_metrics"][mid]["qlike"] > 0.0
        assert res3["pooled_matched_common_sample_metrics"][mid]["qlike"] > 0.0
