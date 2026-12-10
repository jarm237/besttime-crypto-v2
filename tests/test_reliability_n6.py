"""Targeted N6 regression tests: fail-closed N4/N5 causal timing and real N4/N5 integration parity."""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from pit_research import (
    ARM_A,
    ARM_B,
    ComparativeArmModel,
    FEATURE_READY,
    N5_DECISION_OFFSET_MS,
    PROVENANCE_HISTORICAL_DEV,
    SOURCE_CLASS_HISTORICAL_DEV,
    SOURCE_CLASS_NATIVE_PIT_FORWARD,
    build_comparative_panel,
    build_daily_decision_grid,
    build_forecast_panel,
    compare_arms_paired,
    evaluate_baselines_expanding_dev,
    load_historical_5m_dataset,
    purged_comparative_split,
    run_expanding_dev_folds,
)
from pit_research.dataset import FIVE_MIN_MS
from pit_research.targets import DAY_MS
from tests.test_comparative_n4 import _make_synthetic_comp_row
from tests.test_historical_n5 import _write_synthetic_monthly_zip


def test_01_n4_comparative_paths_fail_closed_on_target_before_decision():
    good_rows = [_make_synthetic_comp_row(d, horizon_days=1) for d in range(20)]
    bad_row = replace(
        good_rows[5],
        target_start=good_rows[5].decision_at - FIVE_MIN_MS,  # 00:00:00Z < 00:05:00Z
        target_end=good_rows[5].decision_at - FIVE_MIN_MS + DAY_MS - 1,
    )

    # 1. purged_comparative_split fails closed
    with pytest.raises(ValueError, match="Causal boundary violated"):
        purged_comparative_split([bad_row], train_cutoff_ms=bad_row.decision_at + DAY_MS)

    # 2. ComparativeArmModel.fit fails closed
    model_a = ComparativeArmModel(ARM_A)
    with pytest.raises(ValueError, match="Causal boundary violated"):
        model_a.fit(good_rows[:5] + [bad_row])

    # 3. ComparativeArmModel.predict_row fails closed
    model_a.fit(good_rows[:12])
    with pytest.raises(ValueError, match="Causal boundary violated"):
        model_a.predict_row(bad_row)

    # 4. compare_arms_paired fails closed
    model_b = ComparativeArmModel(ARM_B).fit(good_rows[:12])
    pa = model_a.predict([good_rows[15]])
    pb = model_b.predict([good_rows[15]])
    bad_eval = replace(
        good_rows[15],
        target_start=good_rows[15].decision_at - FIVE_MIN_MS,
        target_end=good_rows[15].decision_at - FIVE_MIN_MS + DAY_MS - 1,
    )
    with pytest.raises(ValueError, match="Causal boundary violated"):
        compare_arms_paired([bad_eval], pa, pb, contrast_id="B_vs_A")

    # 5. run_expanding_dev_folds fails closed
    with pytest.raises(ValueError, match="Causal boundary violated"):
        run_expanding_dev_folds(
            good_rows[:14] + [bad_eval] + good_rows[16:],
            fold_cutoffs_ms=[good_rows[12].decision_at],
        )

    # 6. Invalid target window length fails closed
    short_window = replace(good_rows[5], target_end=good_rows[5].target_end - FIVE_MIN_MS)
    with pytest.raises(ValueError, match="Invalid target window length"):
        purged_comparative_split([short_window], train_cutoff_ms=short_window.decision_at + DAY_MS)


def test_02_n5_dev_evaluator_fails_closed_on_legacy_calendar_overlap(tmp_path: Path):
    arcs = []
    for ym in ((2021, 12), (2022, 1), (2022, 2)):
        _, _, arc = _write_synthetic_monthly_zip(tmp_path, stream_id="um_kline_5m", year=ym[0], month=ym[1])
        arcs.append(arc)
    ds, _ = load_historical_5m_dataset(arcs, dataset_name="legacy_guard_test", stream_id="um_kline_5m")
    decs = build_daily_decision_grid("2022-01-01", "2022-02-20", decision_offset_ms=N5_DECISION_OFFSET_MS)

    # Legacy mode creates target_start (00:00Z) < decision_at (00:05Z)
    legacy_panel = build_forecast_panel(
        ds, stream_id="um_kline_5m", decision_times_ms=decs, horizon_days=1,
        source_provenance=PROVENANCE_HISTORICAL_DEV, native_only=False,
        enforce_causal_target_start=False,
    )
    cutoff = build_daily_decision_grid("2022-02-05", "2022-02-05")[0]
    with pytest.raises(ValueError, match="Causal boundary violated"):
        evaluate_baselines_expanding_dev(legacy_panel, fold_specs=[{"fold_id": "f1", "train_cutoff_ms": cutoff}])


def test_03_real_n4_and_n5_integration_path_parity_for_1d_and_3d(tmp_path: Path):
    arcs = []
    for ym in ((2021, 12), (2022, 1), (2022, 2)):
        _, _, arc = _write_synthetic_monthly_zip(tmp_path, stream_id="um_kline_5m", year=ym[0], month=ym[1])
        arcs.append(arc)
    ds, _ = load_historical_5m_dataset(arcs, dataset_name="n4_n5_parity", stream_id="um_kline_5m")

    # Provenance guards fail closed in build_comparative_panel
    decs = build_daily_decision_grid("2022-01-10", "2022-01-15", decision_offset_ms=N5_DECISION_OFFSET_MS)
    with pytest.raises(ValueError, match="native_only=False"):
        build_comparative_panel(
            ds, decision_times_ms=decs[:1], source_class=SOURCE_CLASS_HISTORICAL_DEV, native_only=True
        )
    with pytest.raises(ValueError, match="native_only=True"):
        build_comparative_panel(
            ds, decision_times_ms=decs[:1], source_class=SOURCE_CLASS_NATIVE_PIT_FORWARD, native_only=False
        )

    # Bit-for-bit parity between N4 build_comparative_panel and N5 build_forecast_panel for both 1d and 3d
    for h in (1, 3):
        n4_rows = build_comparative_panel(
            ds, decision_times_ms=decs, horizon_days=h, price_stream_id="um_kline_5m",
            source_dataset_id="n4_n5_parity", source_class=SOURCE_CLASS_HISTORICAL_DEV, native_only=False,
        )
        n5_rows = build_forecast_panel(
            ds, stream_id="um_kline_5m", decision_times_ms=decs, horizon_days=h,
            source_dataset_id="n4_n5_parity", source_provenance=PROVENANCE_HISTORICAL_DEV,
            native_only=False, enforce_causal_target_start=True,
        )
        assert len(n4_rows) == len(n5_rows) == len(decs)
        for cr, fr in zip(n4_rows, n5_rows):
            assert cr.decision_at == fr.decision_at
            assert cr.feature_available_at == fr.feature_available_at
            assert cr.feature_available_at is not None and cr.feature_available_at <= cr.decision_at
            assert cr.target_start == fr.target_start == cr.decision_at
            assert cr.target_end == fr.target_end == cr.target_start + h * DAY_MS - 1
            assert cr.target_observed_at == fr.target_observed_at
            assert cr.target_observed_at is not None and cr.target_observed_at > cr.target_end
            assert cr.target_scale == fr.target_scale == "daily_mean_rv"
            assert cr.arm_readiness[ARM_A] == FEATURE_READY
            assert cr.features["rv_1d"] == pytest.approx(fr.features["rv_1d"], rel=1e-15)
            assert cr.features["rv_7d"] == pytest.approx(fr.features["rv_7d"], rel=1e-15)
            assert cr.features["rv_30d"] == pytest.approx(fr.features["rv_30d"], rel=1e-15)
            assert cr.target_value == pytest.approx(fr.target_value, rel=1e-15)
