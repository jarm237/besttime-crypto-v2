"""Targeted N8 tests: historical Deribit DVOL 1D semantics, lag causality, and 4-arm matched DEV parity."""
from __future__ import annotations

from datetime import date, datetime, timezone
import hashlib
import json
import math
from pathlib import Path

import pytest

from pit_research import (
    ARM_N8_A,
    ARM_N8_B,
    ARM_N8_C_DVOL,
    ARM_N8_D_DVOL,
    AVAILABILITY_CLASS_ASSUMED_LAG,
    DVOL_INTEGRITY_CLASS,
    FEATURE_NOT_READY_COVERAGE_GAP,
    FEATURE_READY,
    FORBIDDEN_FULL_OPTIONS_FEATURES,
    LAG_SCENARIOS_MS,
    N8_ARMS,
    N8_ARM_FEATURES,
    PROVENANCE_HISTORICAL_DEV,
    build_daily_decision_grid,
    build_forecast_panel,
    build_n7_derivatives_panel,
    build_n8_dvol_panel,
    evaluate_n8_four_arm_dev,
    fetch_deribit_dvol_1d_history,
    iter_dates_inclusive,
    load_5m_aux_kline_archives,
    load_deribit_dvol_1d_payload,
    load_funding_rate_archives,
    load_historical_5m_dataset,
    load_metrics_oi_archives,
)
from pit_research.targets import DAY_MS
from tests.test_derivatives_n7 import _synth_aux_5m_zip, _synth_funding_zip, _synth_metrics_day_zip
from tests.test_historical_n5 import _write_synthetic_monthly_zip


def _write_synth_dvol_json(
    path: Path,
    *,
    start_day: date,
    end_day_incl: date,
    drop_days: set[date] | None = None,
    duplicate_day: date | None = None,
    conflict_day: date | None = None,
    malformed_day: date | None = None,
    override_close: dict[date, float] | None = None,
) -> tuple[Path, str]:
    drop = drop_days or set()
    ovr = override_close or {}
    rows: list[list] = []
    for idx, d in enumerate(iter_dates_inclusive(start_day, end_day_incl)):
        if d in drop:
            continue
        ts_ms = int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)
        if d == malformed_day:
            rows.append([ts_ms, 70.0, 60.0, 80.0, 65.0])  # invalid: high < low
            continue
        c_val = ovr.get(d, round(62.0 + 12.0 * math.sin(idx * 0.17) + 4.0 * math.cos(idx * 0.07), 2))
        o_val = round(c_val - 0.5, 2)
        h_val = round(max(o_val, c_val) + 2.0, 2)
        l_val = round(min(o_val, c_val) - 2.0, 2)
        row = [ts_ms, o_val, h_val, l_val, c_val]
        rows.append(row)
        if d == duplicate_day:
            rows.append(list(row))
        if d == conflict_day:
            rows.append([ts_ms, o_val, h_val, l_val, round(c_val + 1.0, 2)])
    payload = {"jsonrpc": "2.0", "result": {"data": rows, "continuation": None}}
    raw = json.dumps(payload).encode("utf-8")
    path.write_bytes(raw)
    return path, hashlib.sha256(raw).hexdigest()


# 1. Daily DVOL candle end-time, missingness, duplicates, malformed OHLC, content hash, and guards
def test_01_dvol_1d_semantics_missingness_duplicates_and_guards(tmp_path: Path):
    s_ms = int(datetime(2022, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
    e_ms = int(datetime(2022, 1, 11, tzinfo=timezone.utc).timestamp() * 1000)

    # Guard: 2024+ DEV boundary & evidence root guard
    ev_root = tmp_path / "pit_evidence_soak_24h"
    ev_root.mkdir()
    with pytest.raises(ValueError, match="exceeds 2023-12-31 DEV boundary"):
        fetch_deribit_dvol_1d_history(
            start_ms=s_ms,
            end_ms=int(datetime(2024, 2, 1, tzinfo=timezone.utc).timestamp() * 1000),
            output_dir=tmp_path / "out",
        )
    with pytest.raises(ValueError, match="cannot reside inside native-PIT evidence root"):
        fetch_deribit_dvol_1d_history(
            start_ms=s_ms, end_ms=e_ms, output_dir=ev_root / "sub", forbidden_evidence_roots=[ev_root]
        )

    # Exact duplicate + missing day + malformed OHLC
    jp, sha = _write_synth_dvol_json(
        tmp_path / "dvol.json",
        start_day=date(2022, 1, 1), end_day_incl=date(2022, 1, 10),
        drop_days={date(2022, 1, 4)}, duplicate_day=date(2022, 1, 2), malformed_day=date(2022, 1, 6),
    )
    by_end, qa = load_deribit_dvol_1d_payload(jp, expected_start_ms=s_ms, expected_end_ms_excl=e_ms, expected_sha256=sha)
    assert qa["integrity_class"] == DVOL_INTEGRITY_CLASS
    assert qa["source_provenance"] == PROVENANCE_HISTORICAL_DEV
    assert qa["availability_class"] == AVAILABILITY_CLASS_ASSUMED_LAG
    assert qa["duplicate_exact_count"] == 1
    assert qa["malformed_ohlc_count"] == 1
    assert qa["missing_day_count"] == 2
    assert qa["missing_days"] == ["2022-01-04", "2022-01-06"]
    # Verify exact candle_end = candle_start + 24h
    jan01_end = s_ms + DAY_MS
    assert jan01_end in by_end
    assert by_end[jan01_end]["candle_start_ms"] == s_ms
    assert by_end[jan01_end]["candle_end_ms"] == jan01_end

    # Content hash mismatch fails closed
    with pytest.raises(ValueError, match="content hash mismatch"):
        load_deribit_dvol_1d_payload(jp, expected_start_ms=s_ms, expected_end_ms_excl=e_ms, expected_sha256="0" * 64)

    # Conflicting duplicate fails closed
    jp_bad, sha_bad = _write_synth_dvol_json(
        tmp_path / "dvol_bad.json",
        start_day=date(2022, 1, 1), end_day_incl=date(2022, 1, 5), conflict_day=date(2022, 1, 3),
    )
    with pytest.raises(ValueError, match="Conflicting duplicate DVOL"):
        load_deribit_dvol_1d_payload(jp_bad, expected_start_ms=s_ms, expected_end_ms_excl=s_ms + 5 * DAY_MS, expected_sha256=sha_bad)


# 2. Publication lag at 00:05Z (candle ending 00:00Z NOT eligible under LAG_15M!), no lookahead, no ATM IV substitution
def test_02_publication_lag_no_lookahead_and_no_atm_iv_substitution(tmp_path: Path):
    _, _, p_dec = _write_synthetic_monthly_zip(tmp_path, stream_id="um_kline_5m", year=2021, month=12)
    _, _, p_jan = _write_synthetic_monthly_zip(tmp_path, stream_id="um_kline_5m", year=2022, month=1)
    um_ds, _ = load_historical_5m_dataset([p_dec, p_jan], dataset_name="n8_lag", stream_id="um_kline_5m")

    f_map, _ = load_funding_rate_archives([_synth_funding_zip(tmp_path, 2021, 12), _synth_funding_zip(tmp_path, 2022, 1)])
    m_map, _ = load_5m_aux_kline_archives([_synth_aux_5m_zip(tmp_path, "markPriceKlines", 2021, 12, base_val=45000.0), _synth_aux_5m_zip(tmp_path, "markPriceKlines", 2022, 1, base_val=45000.0)])
    i_map, _ = load_5m_aux_kline_archives([_synth_aux_5m_zip(tmp_path, "indexPriceKlines", 2021, 12, base_val=44990.0), _synth_aux_5m_zip(tmp_path, "indexPriceKlines", 2022, 1, base_val=44990.0)])
    pr_map, _ = load_5m_aux_kline_archives([_synth_aux_5m_zip(tmp_path, "premiumIndexKlines", 2021, 12, base_val=0.0), _synth_aux_5m_zip(tmp_path, "premiumIndexKlines", 2022, 1, base_val=0.0)], allow_non_positive_close=True)
    oi_map, _ = load_metrics_oi_archives([_synth_metrics_day_zip(tmp_path, d) for d in iter_dates_inclusive(date(2021, 12, 20), date(2022, 1, 10))])

    dvol_start = int(datetime(2021, 12, 25, tzinfo=timezone.utc).timestamp() * 1000)
    dvol_end = int(datetime(2022, 1, 11, tzinfo=timezone.utc).timestamp() * 1000)
    # 2022-01-04 candle ends at 2022-01-05T00:00:00Z -> MUST NOT be eligible at 2022-01-05T00:05:00Z under LAG_15M!
    jp1, s1 = _write_synth_dvol_json(tmp_path / "dv1.json", start_day=date(2021, 12, 25), end_day_incl=date(2022, 1, 10), override_close={date(2022, 1, 4): 55.0})
    jp2, s2 = _write_synth_dvol_json(tmp_path / "dv2.json", start_day=date(2021, 12, 25), end_day_incl=date(2022, 1, 10), override_close={date(2022, 1, 4): 199.0})
    dv1, _ = load_deribit_dvol_1d_payload(jp1, expected_start_ms=dvol_start, expected_end_ms_excl=dvol_end, expected_sha256=s1)
    dv2, _ = load_deribit_dvol_1d_payload(jp2, expected_start_ms=dvol_start, expected_end_ms_excl=dvol_end, expected_sha256=s2)

    dec_jan05 = build_daily_decision_grid("2022-01-05", "2022-01-05")[0]
    p_rows = build_forecast_panel(um_ds, stream_id="um_kline_5m", decision_times_ms=[dec_jan05], horizon_days=1, source_dataset_id="n8_lag", source_provenance=PROVENANCE_HISTORICAL_DEV, native_only=False, enforce_causal_target_start=True)
    n7_rows = build_n7_derivatives_panel(p_rows, funding_by_slot=f_map, mark_by_open=m_map, index_by_open=i_map, premium_by_open=pr_map, metrics_oi_by_ts=oi_map, lag_scenario_id="LAG_15M", assumed_lag_ms=LAG_SCENARIOS_MS["LAG_15M"])

    r1 = build_n8_dvol_panel(n7_rows, dvol_by_candle_end=dv1)[0]
    r2 = build_n8_dvol_panel(n7_rows, dvol_by_candle_end=dv2)[0]
    assert r1.features["dvol_level"] == r2.features["dvol_level"]
    assert r1.features["dvol_level"] != 199.0
    assert r1.dvol_age_seconds == 86_700.0  # 24h 05m: candle ending 2022-01-04T00:00Z
    assert r1.feature_available_at <= dec_jan05

    # Missing DVOL day does NOT forward-fill -> C_DVOL_ONLY & D_DVOL_ONLY fail closed
    jp_gap, s_gap = _write_synth_dvol_json(tmp_path / "dv_gap.json", start_day=date(2021, 12, 25), end_day_incl=date(2022, 1, 10), drop_days={date(2022, 1, 3)})
    dv_gap, _ = load_deribit_dvol_1d_payload(jp_gap, expected_start_ms=dvol_start, expected_end_ms_excl=dvol_end, expected_sha256=s_gap)
    rg = build_n8_dvol_panel(n7_rows, dvol_by_candle_end=dv_gap)[0]
    assert rg.arm_readiness[ARM_N8_A] == FEATURE_READY
    assert rg.arm_readiness[ARM_N8_B] == FEATURE_READY
    assert rg.arm_readiness[ARM_N8_C_DVOL] == FEATURE_NOT_READY_COVERAGE_GAP
    assert rg.arm_readiness[ARM_N8_D_DVOL] == FEATURE_NOT_READY_COVERAGE_GAP

    # Strict non-substitution of ATM IV / skew / term structure
    for arm_id, flist in N8_ARM_FEATURES.items():
        assert set(flist).isdisjoint(FORBIDDEN_FULL_OPTIONS_FEATURES)
    assert set(r1.features.keys()).isdisjoint(FORBIDDEN_FULL_OPTIONS_FEATURES)


# 3. Identical 4-arm train/eval populations, paired loss-differential parity, and provenance separation
def test_03_identical_4arm_populations_and_paired_differential_parity(tmp_path: Path):
    p_arcs, f_arcs, m_arcs, i_arcs, pr_arcs = [], [], [], [], []
    for ym in ((2021, 11), (2021, 12), (2022, 1), (2022, 2), (2022, 3)):
        _, _, pa = _write_synthetic_monthly_zip(tmp_path, stream_id="um_kline_5m", year=ym[0], month=ym[1])
        p_arcs.append(pa)
        if ym >= (2021, 12):
            f_arcs.append(_synth_funding_zip(tmp_path, ym[0], ym[1]))
            m_arcs.append(_synth_aux_5m_zip(tmp_path, "markPriceKlines", ym[0], ym[1], base_val=42000.0))
            i_arcs.append(_synth_aux_5m_zip(tmp_path, "indexPriceKlines", ym[0], ym[1], base_val=41990.0))
            pr_arcs.append(_synth_aux_5m_zip(tmp_path, "premiumIndexKlines", ym[0], ym[1], base_val=0.0))
    # Drop 1 OI day in train and 1 in eval -> ALL 4 arms MUST exclude those exact days in train & eval!
    oi_days = [d for d in iter_dates_inclusive(date(2021, 12, 20), date(2022, 3, 31)) if d not in (date(2022, 1, 20), date(2022, 3, 15))]
    oi_arcs = [_synth_metrics_day_zip(tmp_path, d) for d in oi_days]

    dvol_start = int(datetime(2021, 12, 25, tzinfo=timezone.utc).timestamp() * 1000)
    dvol_end = int(datetime(2022, 4, 1, tzinfo=timezone.utc).timestamp() * 1000)
    jp, sha = _write_synth_dvol_json(tmp_path / "dv_e2e.json", start_day=date(2021, 12, 25), end_day_incl=date(2022, 3, 31))
    dv_map, _ = load_deribit_dvol_1d_payload(jp, expected_start_ms=dvol_start, expected_end_ms_excl=dvol_end, expected_sha256=sha)

    um_ds, _ = load_historical_5m_dataset(p_arcs, dataset_name="e2e_n8", stream_id="um_kline_5m")
    f_map, _ = load_funding_rate_archives(f_arcs)
    m_map, _ = load_5m_aux_kline_archives(m_arcs)
    i_map, _ = load_5m_aux_kline_archives(i_arcs)
    pr_map, _ = load_5m_aux_kline_archives(pr_arcs, allow_non_positive_close=True)
    oi_map, _ = load_metrics_oi_archives(oi_arcs)

    decs = build_daily_decision_grid("2022-01-01", "2022-03-31")
    folds = [{"fold_id": "f1", "train_cutoff_ms": build_daily_decision_grid("2022-02-28", "2022-02-28")[0]}]

    for h in (1, 3):
        p_rows = build_forecast_panel(um_ds, stream_id="um_kline_5m", decision_times_ms=decs, horizon_days=h, source_dataset_id="e2e_n8", source_provenance=PROVENANCE_HISTORICAL_DEV, native_only=False, enforce_causal_target_start=True)
        n7_rows = build_n7_derivatives_panel(p_rows, funding_by_slot=f_map, mark_by_open=m_map, index_by_open=i_map, premium_by_open=pr_map, metrics_oi_by_ts=oi_map, lag_scenario_id="LAG_15M", assumed_lag_ms=LAG_SCENARIOS_MS["LAG_15M"])
        n8_rows = build_n8_dvol_panel(n7_rows, dvol_by_candle_end=dv_map)

        rep1, recs1 = evaluate_n8_four_arm_dev(n8_rows, fold_specs=folds, embargo_days=h)
        rep2, _ = evaluate_n8_four_arm_dev(n8_rows, fold_specs=folds, embargo_days=h)
        assert rep1 == rep2
        assert rep1["paired_sample_parity"] is True
        assert rep1["full_options_historical_dev"] is False
        assert rep1["historical_native_pit"] is False
        assert rep1["confirmatory_tests_executed"] is False
        assert rep1["independent_oos"] is False
        assert rep1["auto_promoted_model"] is None

        # Identical training population across ALL 4 arms in every fold
        f0 = rep1["folds"][0]
        train_counts = {f0["arms"][arm]["n_train_rows"] for arm in N8_ARMS}
        assert len(train_counts) == 1
        assert next(iter(train_counts)) == f0["n_train_common_4arm"] < f0["n_train_dvol_eligible"]

        # Identical evaluation population across ALL 4 contrasts & exact paired differential parity
        eval_counts = {c["matched_count"] for c in rep1["pooled_contrasts"].values()}
        assert len(eval_counts) == 1
        n_eval = next(iter(eval_counts))
        assert n_eval == rep1["pooled_eval_common_4arm_count"]
        assert len(recs1) == 4 * n_eval

        for cid, csum in rep1["pooled_contrasts"].items():
            sub = [r for r in recs1 if r["contrast_id"] == cid]
            mean_dq = sum(r["qlike_diff_aug_minus_base"] for r in sub) / len(sub)
            assert mean_dq == pytest.approx(csum["qlike_diff_aug_minus_base"], abs=1e-12)
