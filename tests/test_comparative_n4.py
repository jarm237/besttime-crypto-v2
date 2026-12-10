"""Deterministic N4 comparative 4-arm design, PIT causality, and paired evaluation tests."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from pit_collector.config import activate, load
from pit_collector.storage import Storage
from pit_research import (
    ALLOWED_PRICE_ONLY_FEATURES,
    ARM_A,
    ARM_B,
    ARM_C,
    ARM_D,
    BARS_PER_DAY,
    COMPARISON_ARMS,
    ComparativeArmModel,
    ComparativeRow,
    DERIVATIVES_ARM_FEATURES,
    FEATURE_NOT_READY_COVERAGE_GAP,
    FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
    FEATURE_READY,
    ForecastPrediction,
    N4ResearchContract,
    OPTIONS_CORE_FEATURES,
    OPTIONS_TERM_FEATURES,
    PRESPECIFIED_CONTRASTS,
    PRICE_BENCHMARK_FEATURES,
    SOURCE_CLASS_HISTORICAL_DEV,
    SOURCE_CLASS_NATIVE_PIT_FORWARD,
    SOURCE_CLASS_SYNTHETIC,
    STATUS_TARGET_NOT_MATURE,
    arm_feature_list,
    build_comparative_panel,
    build_dataset,
    build_synthetic_5m_dataset,
    compare_arms_paired,
    export_comparison_artifacts,
    purged_comparative_split,
    qlike_loss,
    run_expanding_dev_folds,
)

ONE_MIN_MS = 60_000
FIVE_MIN_MS = 300_000
HOUR_MS = 3_600_000
EIGHT_HOUR_MS = 8 * HOUR_MS
DAY_MS = 86_400_000
BASE_DAY_MS = 1_796_515_200_000  # 2026-12-06T00:00:00.000Z


def _save_json(store: Storage, stream, config_sha: str, slot_ms: int, payload, *, req_ms: int, recv_ms: int, attempt_no: int = 1, origin: str = "NATIVE_REALTIME") -> str:
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return store.save(
        stream, config_sha, slot_ms, attempt_no, origin, "SUCCESS",
        body=body, parsed=payload, request_started_ms=req_ms, response_received_ms=recv_ms,
        rtt_ms=float(max(1, recv_ms - req_ms)), http_status=200, headers={},
        inserted_ms=recv_ms, request_params=stream.resolve_params(slot_ms),
    )


def _kline(open_ms: int, close_px: float) -> list:
    return [
        open_ms, f"{close_px:.8f}", f"{close_px:.8f}", f"{close_px:.8f}", f"{close_px:.8f}",
        "10.0", open_ms + FIVE_MIN_MS - 1, f"{10.0 * close_px:.8f}", 50, "5.0", f"{5.0 * close_px:.8f}", "0",
    ]


def _opt_entry(name: str, *, mark_iv: float = 70.0, bid: float = 0.050, ask: float = 0.052, und: float = 50_000.0, oi: float = 20.0, cts: int = BASE_DAY_MS) -> dict:
    return {
        "instrument_name": name, "mark_iv": mark_iv, "bid_price": bid, "ask_price": ask,
        "mark_price": 0.051, "mid_price": 0.051, "underlying_price": und,
        "underlying_index": "BTC-SYNTH", "open_interest": oi, "volume": 5.0,
        "volume_usd": 10000.0, "creation_timestamp": cts, "quote_currency": "BTC", "base_currency": "BTC",
    }


def _make_synthetic_comp_row(
    day_idx: int,
    *,
    horizon_days: int = 1,
    source_class: str = SOURCE_CLASS_SYNTHETIC,
    target_val: float | None = 0.0015,
    missing_options: bool = False,
    missing_derivs: bool = False,
    include_term_structure: bool = True,
) -> ComparativeRow:
    dec = BASE_DAY_MS + day_idx * DAY_MS + FIVE_MIN_MS  # 00:05:00Z
    t_start = dec
    t_end = t_start + horizon_days * DAY_MS - 1
    rv1 = 0.0010 + 0.0003 * math.sin(day_idx * 0.31) + 0.0001 * (day_idx % 5)
    rv7 = 0.0011 + 0.0002 * math.cos(day_idx * 0.21)
    rv30 = 0.0012 + 0.0001 * math.sin(day_idx * 0.11)
    feats: dict[str, float | None] = {
        "rv_1d": rv1, "rv_7d": rv7, "rv_30d": rv30,
        "funding_settled_latest": None if missing_derivs else (0.0001 + 0.00003 * math.sin(day_idx * 0.4)),
        "funding_settled_lag1": None if missing_derivs else (0.0001 + 0.00002 * math.cos(day_idx * 0.4)),
        "funding_settled_avg_1d": None if missing_derivs else (0.0001 + 0.00002 * math.sin(day_idx * 0.3)),
        "funding_settled_abs_dev_zero_1d": None if missing_derivs else abs(0.0001 + 0.00002 * math.sin(day_idx * 0.3)),
        "funding_settled_change_1": None if missing_derivs else (0.00001 * math.cos(day_idx * 0.5)),
        "perp_mark_index_basis_bps": None if missing_derivs else (3.0 + 1.5 * math.sin(day_idx * 0.2)),
        "perp_spot_kline_basis_bps": None if missing_derivs else (2.5 + 1.2 * math.cos(day_idx * 0.25)),
        "oi_now_log_change_1d": None if missing_derivs else (0.01 * math.sin(day_idx * 0.35)),
        "oi_hist5_log_change_1h": None if missing_derivs else (0.003 * math.cos(day_idx * 0.45)),
        "oi_hist5_first_seen_lag_s": None if missing_derivs else (320.0 + (day_idx % 3)),
        "dvol_level": None if missing_options else (75.0 + 5.0 * math.sin(day_idx * 0.22)),
        "dvol_change_1h": None if missing_options else (0.5 * math.cos(day_idx * 0.33)),
        "dvol_change_1d": None if missing_options else (2.0 * math.sin(day_idx * 0.19)),
        "atm_iv_7d": None if missing_options else (78.0 + 4.0 * math.sin(day_idx * 0.28)),
        "iv_skew_proxy": None if missing_options else (8.0 + 2.0 * math.cos(day_idx * 0.29)),
        "atm_iv_30d": None if missing_options else (74.0 + 3.0 * math.sin(day_idx * 0.17)),
        "iv_term_spread_30d_7d": None if missing_options else (-4.0 + 1.0 * math.cos(day_idx * 0.23)),
    }
    statuses = {k: (FEATURE_READY if v is not None else FEATURE_NOT_READY_COVERAGE_GAP) for k, v in feats.items()}
    arm_ready = {}
    for arm in COMPARISON_ARMS:
        req = arm_feature_list(arm, include_term_structure=include_term_structure)
        arm_ready[arm] = FEATURE_READY if all(statuses[k] == FEATURE_READY for k in req) else FEATURE_NOT_READY_COVERAGE_GAP
    return ComparativeRow(
        decision_at=dec,
        feature_available_at=dec - 5_000,
        target_start=t_start,
        target_end=t_end,
        target_observed_at=(t_end + HOUR_MS) if target_val is not None else None,
        horizon_days=horizon_days,
        stream_id="um_kline_5m",
        source_dataset_id="synthetic_n4",
        source_class=source_class,
        features=feats,
        feature_statuses=statuses,
        feature_lineage={"synthetic": True},
        arm_readiness=arm_ready,
        target_value=target_val,
        target_status=FEATURE_READY if target_val is not None else STATUS_TARGET_NOT_MATURE,
    )


# 1, 2, 3, 4. Arm feature whitelists (A=price-only, B=+derivatives, C=+options, D=combined)
def test_01_04_arm_feature_whitelists_and_separation():
    fa = set(arm_feature_list(ARM_A))
    fb = set(arm_feature_list(ARM_B))
    fc = set(arm_feature_list(ARM_C))
    fd = set(arm_feature_list(ARM_D))

    assert fa == set(PRICE_BENCHMARK_FEATURES)
    assert fa <= ALLOWED_PRICE_ONLY_FEATURES  # Strict price-only whitelist
    assert (fb - fa) == set(DERIVATIVES_ARM_FEATURES)
    assert (fb & set(OPTIONS_CORE_FEATURES + OPTIONS_TERM_FEATURES)) == set()
    assert (fc - fa) == set(OPTIONS_CORE_FEATURES + OPTIONS_TERM_FEATURES)
    assert (fc & set(DERIVATIVES_ARM_FEATURES)) == set()
    assert "dvol_level" in fc and "atm_iv_7d" in fc  # DVOL & ATM IV distinct
    assert fd == (fb | fc)
    assert len(PRESPECIFIED_CONTRASTS) == 4


# 5. No leakage through first-seen revisions (post-decision OI revision invisible at decision_at)
def test_05_no_leakage_through_post_decision_oi_revision(tmp_path):
    root = tmp_path / "oi_rev_leak"
    activate(root, at_ms=BASE_DAY_MS, include_deribit=True)
    streams, config_sha = load(root)
    oi_hist = next(s for s in streams if s.stream_id == "um_oi_hist5")

    decision_at = BASE_DAY_MS + HOUR_MS + FIVE_MIN_MS  # 01:05:00Z
    # 13 contiguous 5m OI points ending at 01:00:00Z observed BEFORE decision_at (at 01:00:20Z)
    with Storage(root) as store:
        pts_before = [
            {"symbol": "BTCUSDT", "sumOpenInterest": f"{100000.0 + i * 100.0:.3f}", "sumOpenInterestValue": "5000000000.0", "timestamp": BASE_DAY_MS + i * FIVE_MIN_MS}
            for i in range(13)
        ]
        _save_json(store, oi_hist, config_sha, BASE_DAY_MS + HOUR_MS + 20_000, pts_before, req_ms=BASE_DAY_MS + HOUR_MS + 19_000, recv_ms=BASE_DAY_MS + HOUR_MS + 20_000)

        # Retroactive revision of the 01:00:00Z point arrives AFTER decision_at (at 01:15:20Z) with HUGE +50% change!
        pts_revised = [{"symbol": "BTCUSDT", "sumOpenInterest": "150000.000", "sumOpenInterestValue": "7500000000.0", "timestamp": BASE_DAY_MS + 12 * FIVE_MIN_MS}]
        _save_json(store, oi_hist, config_sha, BASE_DAY_MS + HOUR_MS + 15 * ONE_MIN_MS + 20_000, pts_revised, req_ms=decision_at + 600_000, recv_ms=decision_at + 600_100)

    ds = build_dataset(root)
    panel = build_comparative_panel(ds, decision_times_ms=[decision_at], horizon_days=1, evaluation_as_of_ms=decision_at + 2 * DAY_MS)
    expected_chg = math.log(101200.0 / 100000.0)
    assert panel[0].features["oi_hist5_log_change_1h"] == pytest.approx(expected_chg, rel=1e-9)
    assert panel[0].feature_available_at <= decision_at


# 6. OI-history publication freeze fails closed Arms B & D with COVERAGE_GAP
def test_06_oi_history_publication_freeze_fails_closed(tmp_path):
    root = tmp_path / "oi_freeze"
    activate(root, at_ms=BASE_DAY_MS, include_deribit=True)
    streams, config_sha = load(root)
    oi_hist = next(s for s in streams if s.stream_id == "um_oi_hist5")
    decision_at = BASE_DAY_MS + HOUR_MS + FIVE_MIN_MS

    # Missing 2 interior 5m points (indices 5 and 6) due to upstream freeze!
    pts = [
        {"symbol": "BTCUSDT", "sumOpenInterest": "100000.0", "sumOpenInterestValue": "5000000000.0", "timestamp": BASE_DAY_MS + i * FIVE_MIN_MS}
        for i in range(13) if i not in (5, 6)
    ]
    with Storage(root) as store:
        _save_json(store, oi_hist, config_sha, BASE_DAY_MS + HOUR_MS + 20_000, pts, req_ms=BASE_DAY_MS + HOUR_MS + 19_000, recv_ms=BASE_DAY_MS + HOUR_MS + 20_000)

    ds = build_dataset(root)
    panel = build_comparative_panel(ds, decision_times_ms=[decision_at], horizon_days=1)
    assert panel[0].feature_statuses["oi_hist5_log_change_1h"] == FEATURE_NOT_READY_COVERAGE_GAP
    assert panel[0].features["oi_hist5_log_change_1h"] is None
    assert panel[0].arm_readiness[ARM_B] == FEATURE_NOT_READY_COVERAGE_GAP
    assert panel[0].arm_readiness[ARM_D] == FEATURE_NOT_READY_COVERAGE_GAP


# 7. Options missing-expiry fails closed Arms C & D (never substitutes DVOL for ATM IV)
def test_07_options_missing_30d_expiry_fails_closed(tmp_path):
    root = tmp_path / "opt_gap"
    activate(root, at_ms=BASE_DAY_MS, include_deribit=True)
    streams, config_sha = load(root)
    dvol_s = next(s for s in streams if s.stream_id == "deribit_dvol_btc")
    opt_s = next(s for s in streams if s.stream_id == "deribit_opt_summary_btc")
    decision_at = BASE_DAY_MS + FIVE_MIN_MS  # 2026-12-06T00:05:00Z

    with Storage(root) as store:
        # Provide valid DVOL and valid 7d expiry (13DEC26 = 7.33d), NO 30d expiry in [20d, 45d]!
        _save_json(
            store, dvol_s, config_sha, BASE_DAY_MS + 45_000,
            {"jsonrpc": "2.0", "result": {"data": [[BASE_DAY_MS - 60_000, 80.0, 80.0, 80.0, 80.0]], "continuation": None}},
            req_ms=BASE_DAY_MS + 45_000, recv_ms=BASE_DAY_MS + 45_100,
        )
        _save_json(
            store, opt_s, config_sha, BASE_DAY_MS + 100_000,
            {
                "jsonrpc": "2.0",
                "result": [
                    _opt_entry("BTC-13DEC26-50000-C", mark_iv=70.0, cts=BASE_DAY_MS + 99_500),
                    _opt_entry("BTC-13DEC26-50000-P", mark_iv=72.0, cts=BASE_DAY_MS + 99_500),
                    _opt_entry("BTC-25DEC26-50000-C", mark_iv=75.0, cts=BASE_DAY_MS + 99_500),  # 19.33d < 20d!
                ],
            },
            req_ms=BASE_DAY_MS + 100_000, recv_ms=BASE_DAY_MS + 100_100,
        )

    ds = build_dataset(root)
    panel = build_comparative_panel(ds, decision_times_ms=[decision_at], horizon_days=1, include_term_structure=True)
    r = panel[0]
    assert r.feature_statuses["dvol_level"] == FEATURE_READY
    assert r.feature_statuses["atm_iv_7d"] == FEATURE_READY
    assert r.feature_statuses["atm_iv_30d"] == FEATURE_NOT_READY_COVERAGE_GAP
    assert r.features["atm_iv_30d"] is None  # DVOL MUST NOT be substituted!
    assert r.arm_readiness[ARM_C] == FEATURE_NOT_READY_COVERAGE_GAP
    assert r.arm_readiness[ARM_D] == FEATURE_NOT_READY_COVERAGE_GAP


# 8 & 9. Same-sample pairwise comparison & different-sample comparison rejection
def test_08_09_same_sample_accepted_and_different_sample_rejected():
    rows = [_make_synthetic_comp_row(i, target_val=0.0012 + 0.0001 * (i % 4)) for i in range(10)]
    preds_a = [ForecastPrediction(ARM_A, r.decision_at, 1, "um_kline_5m", 0.0013, 0.0013, FEATURE_READY) for r in rows]
    preds_b = [ForecastPrediction(ARM_B, r.decision_at, 1, "um_kline_5m", 0.00125, 0.00125, FEATURE_READY) for r in rows]

    ok = compare_arms_paired(rows, preds_a, preds_b, contrast_id="B_vs_A", require_identical_sample=True)
    assert ok.matched_count == 10
    assert ok.dropped_base_only_count == 0 and ok.dropped_aug_only_count == 0
    assert ok.confirmatory_test_executed is False and ok.auto_promoted is False

    # Make last prediction of B NOT_READY -> MUST raise ValueError when require_identical_sample=True!
    preds_b_mismatch = preds_b[:-1] + [ForecastPrediction(ARM_B, rows[-1].decision_at, 1, "um_kline_5m", None, None, FEATURE_NOT_READY_COVERAGE_GAP)]
    with pytest.raises(ValueError, match="Sample mismatch"):
        compare_arms_paired(rows, preds_a, preds_b_mismatch, contrast_id="B_vs_A", require_identical_sample=True)

    # With explicit require_identical_sample=False, drops are explicitly counted & reported
    intersected = compare_arms_paired(rows, preds_a, preds_b_mismatch, contrast_id="B_vs_A", require_identical_sample=False)
    assert intersected.matched_count == 9
    assert intersected.dropped_base_only_count == 1
    assert intersected.sample_selection_difference_reported is True


# 10 & 11. Strict decision-before-target boundary (feature_available_at <= decision_at <= target_start) & no immature-label fitting
def test_10_11_decision_before_target_boundary_and_immature_label_rejection():
    # Build 3 full days of 5m bars observed +75s after each bar close
    bars = []
    px = 50_000.0
    bars.append((BASE_DAY_MS - FIVE_MIN_MS, px, BASE_DAY_MS + 75_000))
    for d in range(3):
        for j in range(BARS_PER_DAY):
            om = BASE_DAY_MS + d * DAY_MS + j * FIVE_MIN_MS
            px *= math.exp(0.0008 if (j % 2 == 0) else -0.0007)
            bars.append((om, px, om + FIVE_MIN_MS + 75_000))
    ds = build_synthetic_5m_dataset(bars, stream_id="um_kline_5m")

    # Decision at day 1 00:05:00Z -> trailing 1d ends day 0 23:59:59.999Z (observed 00:01:15Z <= 00:05:00Z!)
    # Target starts at day 1 00:05:00Z (NEVER 00:00:00Z before decision!) and ends day 2 00:04:59.999Z!
    dec = BASE_DAY_MS + DAY_MS + FIVE_MIN_MS
    panel_mature = build_comparative_panel(
        ds, decision_times_ms=[dec], horizon_days=1,
        evaluation_as_of_ms=BASE_DAY_MS + 3 * DAY_MS,
        source_class=SOURCE_CLASS_SYNTHETIC,
    )
    r = panel_mature[0]
    assert r.feature_available_at is not None
    assert r.feature_available_at <= r.decision_at <= r.target_start < r.target_end < r.target_observed_at
    assert r.target_start == dec  # Wholly future forecast starting at 00:05:00Z!

    # Before target_end matures, target MUST be None and rejected by split/fit
    panel_immature = build_comparative_panel(
        ds, decision_times_ms=[dec], horizon_days=1,
        evaluation_as_of_ms=r.target_end - 1_000,
        source_class=SOURCE_CLASS_SYNTHETIC,
    )
    assert panel_immature[0].target_value is None
    assert panel_immature[0].target_status == STATUS_TARGET_NOT_MATURE
    train, purged, _ = purged_comparative_split(panel_immature, train_cutoff_ms=dec + DAY_MS)
    assert train == [] and len(purged) == 1


# 12. Overlapping 3-day target purge & embargo
def test_12_overlapping_3d_target_purge():
    rows = [_make_synthetic_comp_row(d, horizon_days=3, target_val=0.0012) for d in range(18)]
    cutoff = BASE_DAY_MS + 10 * DAY_MS
    train, purged, ev = purged_comparative_split(rows, train_cutoff_ms=cutoff, embargo_days=3)
    assert len(train) > 0 and len(ev) > 0
    assert all(r.target_end <= cutoff and r.target_observed_at <= cutoff for r in train)
    assert min(r.decision_at for r in ev) >= cutoff + 3 * DAY_MS
    assert max(r.target_end for r in train) < min(r.decision_at for r in ev)
    # Days 7, 8, 9 overlap cutoff (target_end > cutoff) and days 10, 11, 12 fall in embargo -> purged!
    assert len(purged) >= 6


# 13. Dataset / source-class provenance separation & invalid class rejection
def test_13_provenance_source_class_separation():
    with pytest.raises(ValueError, match="Invalid source_class"):
        build_comparative_panel(
            build_synthetic_5m_dataset([], stream_id="um_kline_5m"),
            decision_times_ms=[BASE_DAY_MS + FIVE_MIN_MS],
            source_class="BOGUS_CLASS",
        )
    dev_rows = [_make_synthetic_comp_row(i, source_class=SOURCE_CLASS_HISTORICAL_DEV) for i in range(10)]
    m = ComparativeArmModel(ARM_A).fit(dev_rows)
    assert m.source_class == SOURCE_CLASS_HISTORICAL_DEV
    assert m.source_class != SOURCE_CLASS_NATIVE_PIT_FORWARD


# 14. Model & feature-set fingerprint reproducibility + serialization round-trip
def test_14_model_fingerprint_reproducibility():
    rows = [_make_synthetic_comp_row(i, target_val=0.001 + 0.0002 * math.sin(i * 0.3)) for i in range(30)]
    for arm in COMPARISON_ARMS:
        m1 = ComparativeArmModel(arm).fit(rows[:20])
        m2 = ComparativeArmModel(arm).fit(rows[:20])
        assert m1.model_fingerprint() == m2.model_fingerprint()
        assert m1.feature_set_fingerprint() == m2.feature_set_fingerprint()
        restored = ComparativeArmModel.from_dict(m1.to_dict())
        assert restored.model_fingerprint() == m1.model_fingerprint()
        assert [p.prediction for p in m1.predict(rows[20:])] == [p.prediction for p in restored.predict(rows[20:])]


# 15. QLIKE paired-loss parity against hand calculation
def test_15_qlike_paired_loss_parity():
    r1 = _make_synthetic_comp_row(0, target_val=0.004)
    r2 = _make_synthetic_comp_row(1, target_val=0.002)
    bp = [
        ForecastPrediction(ARM_A, r1.decision_at, 1, "um_kline_5m", 0.002, 0.002, FEATURE_READY),
        ForecastPrediction(ARM_A, r2.decision_at, 1, "um_kline_5m", 0.004, 0.004, FEATURE_READY),
    ]
    ap = [
        ForecastPrediction(ARM_B, r1.decision_at, 1, "um_kline_5m", 0.004, 0.004, FEATURE_READY),
        ForecastPrediction(ARM_B, r2.decision_at, 1, "um_kline_5m", 0.002, 0.002, FEATURE_READY),
    ]
    res = compare_arms_paired([r1, r2], bp, ap, contrast_id="B_vs_A", forecast_floor=1e-12)
    exp_b1 = qlike_loss(0.004, 0.002)  # 2 - ln(2) - 1
    exp_b2 = qlike_loss(0.002, 0.004)  # 0.5 - ln(0.5) - 1
    exp_base_ql = 0.5 * (exp_b1 + exp_b2)
    assert res.base_qlike == pytest.approx(exp_base_ql, rel=1e-12)
    assert res.aug_qlike == pytest.approx(0.0, abs=1e-15)
    assert res.qlike_mean_diff == pytest.approx(exp_base_ql, rel=1e-12)
    assert res.qlike_rel_improvement_pct == pytest.approx(100.0, rel=1e-12)
    assert len(res.paired_series) == 2


# 16. Expanding DEV folds end-to-end, export guard, and NO OOS auto-promotion
def test_16_expanding_dev_folds_export_and_no_auto_promotion(tmp_path):
    rows = [
        _make_synthetic_comp_row(
            i,
            target_val=0.0010 + 0.00025 * math.sin(i * 0.31) + 0.00005 * math.cos(i * 0.2),
            source_class=SOURCE_CLASS_SYNTHETIC,
        )
        for i in range(60)
    ]
    cutoffs = [BASE_DAY_MS + 35 * DAY_MS, BASE_DAY_MS + 45 * DAY_MS]
    out = run_expanding_dev_folds(rows, fold_cutoffs_ms=cutoffs, embargo_days=1, require_identical_sample=True)

    assert out["confirmatory_tests_executed"] is False
    assert out["auto_promoted_arm"] is None
    assert out["fold_count"] == 2
    assert set(out["pooled_contrasts"].keys()) == {"B_vs_A", "C_vs_A", "D_vs_C", "D_vs_B"}
    assert N4ResearchContract().auto_promote_oos is False

    # Export outside evidence root succeeds; export inside evidence root fails closed!
    fake_ev = tmp_path / "pit_evidence_fake"
    fake_ev.mkdir()
    with pytest.raises(ValueError, match="outside raw evidence roots"):
        export_comparison_artifacts(out, fake_ev / "sub", forbidden_evidence_roots=[fake_ev])

    meta = export_comparison_artifacts(out, tmp_path / "exports", forbidden_evidence_roots=[fake_ev])
    assert meta["auto_promoted_arm"] is None
    assert meta["confirmatory_tests_executed"] is False
    assert Path(meta["summary_path"]).is_file()
    assert Path(meta["differentials_path"]).is_file()
    assert meta["differential_row_count"] > 0
