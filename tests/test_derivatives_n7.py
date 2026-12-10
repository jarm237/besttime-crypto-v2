"""Targeted N7 tests: historical derivatives archives, lag causality, OI QA, and paired DEV evaluation."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import hashlib
import math
from pathlib import Path
import zipfile

import pytest

from pit_research import (
    AVAILABILITY_CLASS_ASSUMED_LAG,
    DerivativesArchiveRecord,
    FEATURE_NOT_READY_COVERAGE_GAP,
    FEATURE_READY,
    LAG_SCENARIOS_MS,
    N7_OI_FEATURES,
    PROVENANCE_HISTORICAL_DEV,
    PROVENANCE_NATIVE_PIT,
    VARIANT_A,
    VARIANT_B1,
    VARIANT_B2,
    build_daily_decision_grid,
    build_forecast_panel,
    build_n7_derivatives_panel,
    download_daily_metrics_archives,
    download_monthly_derivatives_archives,
    evaluate_n7_paired_dev,
    export_n7_paired_differentials_jsonl,
    iter_dates_inclusive,
    load_5m_aux_kline_archives,
    load_funding_rate_archives,
    load_historical_5m_dataset,
    load_metrics_oi_archives,
)
from pit_research.dataset import FIVE_MIN_MS
from pit_research.historical import month_bounds_utc_ms
from pit_research.historical_derivatives import EIGHT_HOUR_MS
from pit_research.targets import BARS_PER_DAY, DAY_MS
from tests.test_historical_n5 import _write_synthetic_monthly_zip


def _make_zip_with_checksum(tmp_dir: Path, fname: str, csv_name: str, lines: list[str], *, dataset_type: str, cadence: str, period_label: str) -> DerivativesArchiveRecord:
    zp = tmp_dir / fname
    cp = tmp_dir / f"{fname}.CHECKSUM"
    with zipfile.ZipFile(zp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(csv_name, ("\n".join(lines) + "\n").encode("utf-8"))
    sha = hashlib.sha256(zp.read_bytes()).hexdigest()
    cp.write_text(f"{sha}  {fname}\n", encoding="utf-8")
    return DerivativesArchiveRecord(
        dataset_type=dataset_type, cadence=cadence, period_label=period_label,
        symbol="BTCUSDT", filename=fname, zip_url="https://example.invalid/" + fname,
        checksum_url="https://example.invalid/" + fname + ".CHECKSUM",
        local_zip_path=str(zp), local_checksum_path=str(cp),
        downloaded_at_utc="2026-12-06T00:00:00.000Z", byte_size=zp.stat().st_size,
        official_checksum_sha256=sha, computed_zip_sha256=sha,
        checksum_verified=True, reused_cached_verified=False,
    )


def _synth_funding_zip(tmp_dir: Path, year: int, month: int, *, jitter_ms: int = 12, rate_offset: float = 0.0) -> DerivativesArchiveRecord:
    m_start, m_end, _ = month_bounds_utc_ms(year, month)
    lines = ["calc_time,funding_interval_hours,last_funding_rate"]
    t = m_start
    idx = 0
    while t < m_end:
        rate = 0.0001 + 0.00005 * math.sin(idx * 0.3) + rate_offset
        lines.append(f"{t + jitter_ms},8,{rate:.8f}")
        t += EIGHT_HOUR_MS
        idx += 1
    fname = f"BTCUSDT-fundingRate-{year:04d}-{month:02d}.zip"
    return _make_zip_with_checksum(
        tmp_dir, fname, fname.replace(".zip", ".csv"), lines,
        dataset_type="fundingRate", cadence="monthly", period_label=f"{year:04d}-{month:02d}",
    )


def _synth_aux_5m_zip(tmp_dir: Path, ds_type: str, year: int, month: int, *, base_val: float, drop_opens: set[int] | None = None) -> DerivativesArchiveRecord:
    m_start, _m_end, n_bars = month_bounds_utc_ms(year, month)
    drop = drop_opens or set()
    lines: list[str] = []
    for i in range(n_bars):
        ot = m_start + i * FIVE_MIN_MS
        if ot in drop:
            continue
        ct = ot + FIVE_MIN_MS - 1
        val = base_val * (1.0 + 0.0002 * math.sin(i * 0.05)) if base_val > 0 else (-0.0002 + 0.0004 * math.sin(i * 0.07))
        lines.append(f"{ot},{val:.8f},{val:.8f},{val:.8f},{val:.8f},0,{ct},0,60,0,0,0")
    fname = f"BTCUSDT-5m-{ds_type}-{year:04d}-{month:02d}.zip"
    return _make_zip_with_checksum(
        tmp_dir, fname, f"BTCUSDT-5m-{year:04d}-{month:02d}.csv", lines,
        dataset_type=ds_type, cadence="monthly", period_label=f"{year:04d}-{month:02d}",
    )


def _synth_metrics_day_zip(
    tmp_dir: Path,
    day: date,
    *,
    zero_oi_indices: set[int] | None = None,
    stale_range: tuple[int, int] | None = None,
    jump_index: int | None = None,
    wrong_symbol_index: int | None = None,
) -> DerivativesArchiveRecord:
    zset = zero_oi_indices or set()
    d0 = datetime(day.year, day.month, day.day, tzinfo=timezone.utc)
    lines = ["create_time,symbol,sum_open_interest,sum_open_interest_value,a,b,c,d"]
    oi = 80_000.0
    for i in range(BARS_PER_DAY):
        ts_str = (d0 + timedelta(minutes=5 * i)).strftime("%Y-%m-%d %H:%M:%S")
        sym = "ETHUSDT" if i == wrong_symbol_index else "BTCUSDT"
        if i in zset:
            lines.append(f'{ts_str},{sym},0E-8,0E-8,"","","",""')
            continue
        if stale_range is not None and stale_range[0] <= i <= stale_range[1]:
            pass  # keep identical OI to trigger stale-run detector
        elif i == jump_index:
            oi *= 0.90  # -10.5% log jump
        else:
            oi = 80_000.0 + 1500.0 * math.sin((day.toordinal() * BARS_PER_DAY + i) * 0.01)
        lines.append(f'{ts_str},{sym},{oi:.3f},{oi * 40000.0:.2f},"","","",""')
    fname = f"BTCUSDT-metrics-{day.isoformat()}.zip"
    return _make_zip_with_checksum(
        tmp_dir, fname, fname.replace(".zip", ".csv"), lines,
        dataset_type="metrics", cadence="daily", period_label=day.isoformat(),
    )


# 1 & 2. Archive checksum, format, DEV guard, evidence-root guard, settlement jitter & metrics OI QA
def test_01_02_archive_checksums_guards_and_oi_semantics(tmp_path: Path):
    # DEV 2024 guard & evidence-root guard fail closed
    ev_root = tmp_path / "pit_evidence_soak_24h"
    ev_root.mkdir()
    with pytest.raises(ValueError, match="exceeds DEV guard"):
        download_monthly_derivatives_archives("fundingRate", [(2024, 1)], tmp_path / "f")
    with pytest.raises(ValueError, match="exceeds DEV guard"):
        download_daily_metrics_archives([date(2024, 1, 1)], tmp_path / "m")
    with pytest.raises(ValueError, match="cannot reside inside native-PIT evidence root"):
        download_monthly_derivatives_archives("fundingRate", [(2022, 1)], ev_root / "sub", forbidden_evidence_roots=[ev_root])

    # Funding jitter accepted within bounds; tampered ZIP fails closed
    f_arc = _synth_funding_zip(tmp_path, 2022, 1, jitter_ms=25)
    f_map, f_qa = load_funding_rate_archives([f_arc])
    assert f_qa["total_missing_settlements"] == 0
    assert f_qa["max_abs_settlement_jitter_ms"] == 25
    assert f_qa["source_provenance"] == PROVENANCE_HISTORICAL_DEV
    assert f_qa["availability_class"] == AVAILABILITY_CLASS_ASSUMED_LAG
    assert len(f_map) == 31 * 3

    Path(f_arc.local_zip_path).write_bytes(Path(f_arc.local_zip_path).read_bytes() + b"tamper")
    with pytest.raises(ValueError, match="checksum mismatch"):
        load_funding_rate_archives([f_arc])

    # Premium index allows negative/zero closes
    p_arc = _synth_aux_5m_zip(tmp_path, "premiumIndexKlines", 2022, 1, base_val=0.0)
    p_map, p_qa = load_5m_aux_kline_archives([p_arc], allow_non_positive_close=True)
    assert p_qa["total_missing_bars"] == 0 and any(v[1] < 0.0 for v in p_map.values())

    # Metrics OI semantics: rejects 0E-8 zero OI & wrong symbol, detects stale run & large jump, no native first-seen feature
    m_arc = _synth_metrics_day_zip(
        tmp_path, date(2022, 1, 1),
        zero_oi_indices={10, 11}, stale_range=(50, 57), jump_index=100, wrong_symbol_index=200,
    )
    m_map, m_qa = load_metrics_oi_archives([m_arc])
    assert m_qa["oi_semantics"] == "5M_PERIOD_END_AGGREGATED_STATISTICS_NOT_LIVE_SNAPSHOT"
    assert m_qa["invalid_oi_count"] == 2
    assert m_qa["wrong_symbol_count"] == 1
    assert m_qa["total_missing_points_in_loaded_days"] == 3
    assert m_qa["stale_runs_ge_30m_count"] == 1
    assert m_qa["large_5m_jumps_ge_5pct_count"] >= 1
    assert "oi_hist5_first_seen_lag_s" not in N7_OI_FEATURES


# 3 & 4. Strict availability lag (00:00Z funding NEVER exposed at 00:05Z under LAG_15M) & missing-source fail-closed
def test_03_04_availability_lag_and_missing_source_fail_closed(tmp_path: Path):
    _, _, p_dec = _write_synthetic_monthly_zip(tmp_path, stream_id="um_kline_5m", year=2021, month=12)
    _, _, p_jan = _write_synthetic_monthly_zip(tmp_path, stream_id="um_kline_5m", year=2022, month=1)
    um_ds, _ = load_historical_5m_dataset([p_dec, p_jan], dataset_name="lag_test", stream_id="um_kline_5m")

    f_arcs = [_synth_funding_zip(tmp_path, 2021, 12), _synth_funding_zip(tmp_path, 2022, 1)]
    m_arcs = [_synth_aux_5m_zip(tmp_path, "markPriceKlines", 2021, 12, base_val=45000.0),
              _synth_aux_5m_zip(tmp_path, "markPriceKlines", 2022, 1, base_val=45000.0)]
    i_arcs = [_synth_aux_5m_zip(tmp_path, "indexPriceKlines", 2021, 12, base_val=44990.0),
              _synth_aux_5m_zip(tmp_path, "indexPriceKlines", 2022, 1, base_val=44990.0)]
    pr_arcs = [_synth_aux_5m_zip(tmp_path, "premiumIndexKlines", 2021, 12, base_val=0.0),
               _synth_aux_5m_zip(tmp_path, "premiumIndexKlines", 2022, 1, base_val=0.0)]
    oi_arcs = [_synth_metrics_day_zip(tmp_path, d) for d in iter_dates_inclusive(date(2021, 12, 20), date(2022, 1, 5))]

    f_map, _ = load_funding_rate_archives(f_arcs)
    m_map, _ = load_5m_aux_kline_archives(m_arcs)
    i_map, _ = load_5m_aux_kline_archives(i_arcs)
    pr_map, _ = load_5m_aux_kline_archives(pr_arcs, allow_non_positive_close=True)
    oi_map, _ = load_metrics_oi_archives(oi_arcs)

    dec_jan02 = build_daily_decision_grid("2022-01-02", "2022-01-02")[0]  # 2022-01-02T00:05:00Z
    price_rows = build_forecast_panel(
        um_ds, stream_id="um_kline_5m", decision_times_ms=[dec_jan02], horizon_days=1,
        source_dataset_id="lag_test", source_provenance=PROVENANCE_HISTORICAL_DEV,
        native_only=False, enforce_causal_target_start=True,
    )

    # Mutate 2022-01-02T00:00:00Z funding settlement to an extreme value (0.09) -> MUST NOT LEAK at 00:05Z under LAG_15M!
    jan02_midnight = dec_jan02 - FIVE_MIN_MS
    f_map_mut = dict(f_map)
    f_map_mut[jan02_midnight] = (jan02_midnight, 0.09, 8)
    panel_orig = build_n7_derivatives_panel(
        price_rows, funding_by_slot=f_map, mark_by_open=m_map, index_by_open=i_map,
        premium_by_open=pr_map, metrics_oi_by_ts=oi_map,
        lag_scenario_id="LAG_15M", assumed_lag_ms=LAG_SCENARIOS_MS["LAG_15M"],
    )
    panel_mut = build_n7_derivatives_panel(
        price_rows, funding_by_slot=f_map_mut, mark_by_open=m_map, index_by_open=i_map,
        premium_by_open=pr_map, metrics_oi_by_ts=oi_map,
        lag_scenario_id="LAG_15M", assumed_lag_ms=LAG_SCENARIOS_MS["LAG_15M"],
    )
    assert panel_orig[0].features["funding_settled_latest"] == panel_mut[0].features["funding_settled_latest"]
    assert panel_orig[0].features["funding_settled_latest"] != 0.09
    assert panel_orig[0].feature_available_at <= dec_jan02
    assert panel_orig[0].variant_readiness == {VARIANT_A: FEATURE_READY, VARIANT_B1: FEATURE_READY, VARIANT_B2: FEATURE_READY}

    # Missing OI point fails closed B2 ONLY (never silently drops OI feature while calling it B2!)
    oi_missing_ts = ((dec_jan02 - LAG_SCENARIOS_MS["LAG_15M"]) // FIVE_MIN_MS) * FIVE_MIN_MS
    oi_map_gap = {k: v for k, v in oi_map.items() if k != oi_missing_ts}
    panel_gap = build_n7_derivatives_panel(
        price_rows, funding_by_slot=f_map, mark_by_open=m_map, index_by_open=i_map,
        premium_by_open=pr_map, metrics_oi_by_ts=oi_map_gap,
        lag_scenario_id="LAG_15M", assumed_lag_ms=LAG_SCENARIOS_MS["LAG_15M"],
    )
    assert panel_gap[0].variant_readiness[VARIANT_A] == FEATURE_READY
    assert panel_gap[0].variant_readiness[VARIANT_B1] == FEATURE_READY
    assert panel_gap[0].variant_readiness[VARIANT_B2] == FEATURE_NOT_READY_COVERAGE_GAP

    # Cannot relabel NATIVE_PIT price rows into historical derivatives panel
    native_row = build_forecast_panel(
        um_ds, stream_id="um_kline_5m", decision_times_ms=[dec_jan02], horizon_days=1,
        source_dataset_id="lag_test", source_provenance=PROVENANCE_NATIVE_PIT,
        native_only=True, enforce_causal_target_start=True,
    )
    with pytest.raises(ValueError, match="HISTORICAL_NON_NATIVE_PIT_DEV"):
        build_n7_derivatives_panel(
            native_row, funding_by_slot=f_map, mark_by_open=m_map, index_by_open=i_map,
            premium_by_open=pr_map, metrics_oi_by_ts=oi_map,
            lag_scenario_id="LAG_15M", assumed_lag_ms=LAG_SCENARIOS_MS["LAG_15M"],
        )


# 5. End-to-end matched-sample parity, 1d/3d overlap purge, and deterministic paired-loss JSONL export
def test_05_matched_sample_1d_3d_purge_and_deterministic_export(tmp_path: Path):
    p_arcs, f_arcs, m_arcs, i_arcs, pr_arcs = [], [], [], [], []
    for ym in ((2021, 11), (2021, 12), (2022, 1), (2022, 2), (2022, 3)):
        _, _, pa = _write_synthetic_monthly_zip(tmp_path, stream_id="um_kline_5m", year=ym[0], month=ym[1])
        p_arcs.append(pa)
        if ym >= (2021, 12):
            f_arcs.append(_synth_funding_zip(tmp_path, ym[0], ym[1]))
            m_arcs.append(_synth_aux_5m_zip(tmp_path, "markPriceKlines", ym[0], ym[1], base_val=42000.0))
            i_arcs.append(_synth_aux_5m_zip(tmp_path, "indexPriceKlines", ym[0], ym[1], base_val=41990.0))
            pr_arcs.append(_synth_aux_5m_zip(tmp_path, "premiumIndexKlines", ym[0], ym[1], base_val=0.0))
    # Drop one OI day in Feb so B2 has strictly fewer eval rows than B1 -> verifies A is recomputed on each matched set!
    oi_days = [d for d in iter_dates_inclusive(date(2021, 12, 20), date(2022, 3, 31)) if d != date(2022, 3, 15)]
    oi_arcs = [_synth_metrics_day_zip(tmp_path, d) for d in oi_days]

    um_ds, _ = load_historical_5m_dataset(p_arcs, dataset_name="e2e_n7", stream_id="um_kline_5m")
    f_map, _ = load_funding_rate_archives(f_arcs)
    m_map, _ = load_5m_aux_kline_archives(m_arcs)
    i_map, _ = load_5m_aux_kline_archives(i_arcs)
    pr_map, _ = load_5m_aux_kline_archives(pr_arcs, allow_non_positive_close=True)
    oi_map, _ = load_metrics_oi_archives(oi_arcs)

    decs = build_daily_decision_grid("2022-01-01", "2022-03-31")
    folds = [{"fold_id": "f1", "train_cutoff_ms": build_daily_decision_grid("2022-02-28", "2022-02-28")[0]}]

    for h in (1, 3):
        p_rows = build_forecast_panel(
            um_ds, stream_id="um_kline_5m", decision_times_ms=decs, horizon_days=h,
            source_dataset_id="e2e_n7", source_provenance=PROVENANCE_HISTORICAL_DEV,
            native_only=False, enforce_causal_target_start=True,
        )
        n7_rows = build_n7_derivatives_panel(
            p_rows, funding_by_slot=f_map, mark_by_open=m_map, index_by_open=i_map,
            premium_by_open=pr_map, metrics_oi_by_ts=oi_map,
            lag_scenario_id="LAG_60M", assumed_lag_ms=LAG_SCENARIOS_MS["LAG_60M"],
        )
        rep_a, recs_a = evaluate_n7_paired_dev(n7_rows, fold_specs=folds, embargo_days=h)
        rep_b, recs_b = evaluate_n7_paired_dev(n7_rows, fold_specs=folds, embargo_days=h)
        assert rep_a == rep_b
        assert rep_a["confirmatory_tests_executed"] is False
        assert rep_a["independent_oos"] is False
        assert rep_a["historical_native_pit"] is False
        assert rep_a["auto_promoted_model"] is None
        # B2 has fewer matched rows than B1 due to missing 2022-03-15 OI day!
        assert rep_a["pooled_contrasts"]["B2_vs_A"]["matched_count"] < rep_a["pooled_contrasts"]["B1_vs_A"]["matched_count"]
        assert rep_a["pooled_contrasts"]["B2_vs_B1"]["matched_count"] == rep_a["pooled_contrasts"]["B2_vs_A"]["matched_count"]

        # Deterministic paired-loss JSONL export + evidence-root boundary guard
        exp1 = export_n7_paired_differentials_jsonl(recs_a, tmp_path / f"exp1_h{h}.jsonl")
        exp2 = export_n7_paired_differentials_jsonl(recs_b, tmp_path / f"exp2_h{h}.jsonl")
        assert exp1["sha256"] == exp2["sha256"]
        assert exp1["row_count"] == len(recs_a) > 0
        ev_root = tmp_path / "pit_evidence_smoke"
        ev_root.mkdir(exist_ok=True)
        with pytest.raises(ValueError, match="cannot reside inside native-PIT evidence root"):
            export_n7_paired_differentials_jsonl(recs_a, ev_root / "bad.jsonl", forbidden_evidence_roots=[ev_root])
