"""Deterministic N3 strong price-only baseline, PIT causality, purge, and numeric parity tests."""
from __future__ import annotations

import math

import pytest

from pit_research import (
    BARS_PER_DAY,
    EWMAModel,
    FEATURE_NOT_READY_COVERAGE_GAP,
    FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
    FEATURE_READY,
    ForecastRow,
    HARCJModel,
    HARQModel,
    HARRSModel,
    LastRVModel,
    MODEL_REGISTRY,
    PROVENANCE_HISTORICAL_DEV,
    PROVENANCE_NATIVE_PIT,
    PROVENANCE_SYNTHETIC,
    PureHARRVModel,
    STATUS_TARGET_NOT_MATURE,
    build_forecast_panel,
    build_synthetic_5m_dataset,
    compute_daily_realized_metrics,
    evaluate_forecasts,
    model_from_dict,
    purged_chronological_split,
    qlike_loss,
)

FIVE_MIN_MS = 300_000
DAY_MS = 86_400_000
BASE_DAY_MS = 1_793_491_200_000  # 2026-11-01T00:00:00.000Z


def _make_daily_bars(
    n_days: int,
    *,
    stream_id: str = "um_kline_5m",
    origin: str = "NATIVE_REALTIME",
    obs_delay_ms: int = 60_000,
    drop_bar_opens: set[int] | None = None,
    jump_every_days: int = 5,
) -> list[tuple[int, float, int]]:
    """Fast deterministic synthetic 5m bars over n_days + 1 anchor bar (varies vol & jumps by day)."""
    drop = drop_bar_opens or set()
    bars: list[tuple[int, float, int]] = []
    px = 50_000.0
    anchor_open = BASE_DAY_MS - FIVE_MIN_MS
    bars.append((anchor_open, px, BASE_DAY_MS + obs_delay_ms))
    for d in range(n_days):
        # Deterministic day-varying scale + asymmetric up/down + periodic jump bar
        scale = 0.0008 + 0.0004 * math.sin(d * 0.37) + 0.0002 * ((d % 7) / 6.0)
        has_jump = jump_every_days > 0 and (d % jump_every_days == 0)
        for j in range(BARS_PER_DAY):
            open_ms = BASE_DAY_MS + d * DAY_MS + j * FIVE_MIN_MS
            if has_jump and j == 144:
                r = -25.0 * scale
            else:
                # Asymmetric sign pattern so RS+ != RS-
                r = (1.15 * scale) if ((j + d) % 3 != 0) else (-1.35 * scale)
            px *= math.exp(r)
            if open_ms not in drop:
                obs_ms = open_ms + FIVE_MIN_MS + obs_delay_ms
                bars.append((open_ms, px, obs_ms))
    return bars


def _synthetic_feature_row(
    day_idx: int,
    *,
    rv1: float,
    rv7: float,
    rv30: float,
    rs_pos: float | None = None,
    rs_neg: float | None = None,
    c1: float | None = None,
    c7: float | None = None,
    c30: float | None = None,
    j1: float = 0.0,
    j7: float = 0.0,
    j30: float = 0.0,
    rq1: float = 1e-6,
    target: float | None = None,
    horizon_days: int = 1,
    provenance: str = PROVENANCE_SYNTHETIC,
    stream_id: str = "um_kline_5m",
) -> ForecastRow:
    dec = BASE_DAY_MS + day_idx * DAY_MS + 120_000
    t_start = BASE_DAY_MS + day_idx * DAY_MS
    t_end = t_start + horizon_days * DAY_MS - 1
    rsp = 0.45 * rv1 if rs_pos is None else rs_pos
    rsn = (rv1 - rsp) if rs_neg is None else rs_neg
    cv1 = (rv1 - j1) if c1 is None else c1
    cv7 = (rv7 - j7) if c7 is None else c7
    cv30 = (rv30 - j30) if c30 is None else c30
    return ForecastRow(
        decision_at=dec,
        feature_available_at=dec - 5_000,
        target_start=t_start,
        target_end=t_end,
        target_observed_at=(t_end + 65_000) if target is not None else None,
        horizon_days=horizon_days,
        stream_id=stream_id,
        source_dataset_id="syn",
        source_provenance=provenance,
        feature_lineage={"stream_id": stream_id},
        coverage_status=FEATURE_READY,
        feature_statuses={"1d": FEATURE_READY, "7d": FEATURE_READY, "30d": FEATURE_READY},
        features={
            "rv_1d": rv1, "rv_7d": rv7, "rv_30d": rv30,
            "rs_pos_1d": rsp, "rs_neg_1d": rsn,
            "bv_1d": cv1, "c_1d": cv1, "c_7d": cv7, "c_30d": cv30,
            "j_1d": j1, "j_7d": j7, "j_30d": j30,
            "rq_1d": rq1, "sqrt_rq_1d": math.sqrt(rq1),
        },
        target_value=target,
    )


# 1. HAR feature equations (1/7/30 calendar days, pure HAR-RV without leverage)
def test_01_har_feature_equations_and_pure_har_recovery():
    # Exact noiseless linear DGP: y = 0.0005 + 0.35*rv1 + 0.40*rv7 + 0.20*rv30
    rows = []
    for i in range(40):
        rv1 = 0.001 + 0.0003 * math.sin(i * 0.5) + 0.0001 * (i % 5)
        rv7 = 0.0012 + 0.0002 * math.cos(i * 0.3)
        rv30 = 0.0015 + 0.0001 * math.sin(i * 0.13)
        y = 0.0005 + 0.35 * rv1 + 0.40 * rv7 + 0.20 * rv30
        rows.append(_synthetic_feature_row(i, rv1=rv1, rv7=rv7, rv30=rv30, target=y))

    m = PureHARRVModel().fit(rows)
    assert m.required_features == ("rv_1d", "rv_7d", "rv_30d")  # Pure HAR-RV: NO leverage term
    assert m.coefficients["intercept"] == pytest.approx(0.0005, abs=1e-10)
    assert m.coefficients["rv_1d"] == pytest.approx(0.35, abs=1e-10)
    assert m.coefficients["rv_7d"] == pytest.approx(0.40, abs=1e-10)
    assert m.coefficients["rv_30d"] == pytest.approx(0.20, abs=1e-10)


# 2. HAR-RS decomposition (RS+ + RS- == RV_1d and asymmetric weight recovery)
def test_02_har_rs_decomposition_and_recovery():
    rows = []
    for i in range(40):
        rsp = 0.0004 + 0.0001 * (i % 7)
        rsn = 0.0005 + 0.00015 * ((i * 3) % 5)
        rv1 = rsp + rsn
        rv7 = 0.0011 + 0.0001 * math.sin(i * 0.4)
        rv30 = 0.0013 + 0.00008 * math.cos(i * 0.2)
        y = 0.0002 + 0.15 * rsp + 0.55 * rsn + 0.20 * rv7 + 0.10 * rv30
        rows.append(_synthetic_feature_row(i, rv1=rv1, rv7=rv7, rv30=rv30, rs_pos=rsp, rs_neg=rsn, target=y))

    m = HARRSModel().fit(rows)
    assert m.coefficients["rs_pos_1d"] == pytest.approx(0.15, abs=1e-10)
    assert m.coefficients["rs_neg_1d"] == pytest.approx(0.55, abs=1e-10)
    assert m.coefficients["rv_7d"] == pytest.approx(0.20, abs=1e-10)
    assert m.coefficients["rv_30d"] == pytest.approx(0.10, abs=1e-10)


# 3. BV and jump decomposition (C >= 0, J >= 0, C + J == RV, HAR-CJ recovery)
def test_03_bv_jump_decomposition_and_har_cj():
    bars = _make_daily_bars(2, jump_every_days=1)
    ds = build_synthetic_5m_dataset(bars)
    pool = {int(r.values["open_time_ms"]): r for r in ds.records}
    m0, st0, _ = compute_daily_realized_metrics(pool, BASE_DAY_MS)
    assert st0 == FEATURE_READY and m0 is not None
    assert m0.j_var > 0.0  # Day 0 has a -6*scale jump bar
    assert m0.c_var >= 0.0
    assert m0.c_var + m0.j_var == pytest.approx(m0.rv, rel=1e-12)
    assert m0.rs_pos + m0.rs_neg == pytest.approx(m0.rv, rel=1e-12)

    # Exact HAR-CJ recovery
    rows = []
    for i in range(45):
        c1 = 0.0008 + 0.0002 * math.sin(i * 0.4)
        c7 = 0.0009 + 0.00015 * math.cos(i * 0.3)
        c30 = 0.0010 + 0.0001 * math.sin(i * 0.17)
        j1 = 0.0003 * ((i % 4) / 3.0)
        j7 = 0.00015 + 0.00005 * (i % 3)
        j30 = 0.00010 + 0.00003 * math.cos(i * 0.23)
        y = 0.0001 + 0.40 * c1 + 0.30 * c7 + 0.20 * c30 + 0.05 * j1 + 0.03 * j7 + 0.02 * j30
        rows.append(_synthetic_feature_row(
            i, rv1=c1 + j1, rv7=c7 + j7, rv30=c30 + j30,
            c1=c1, c7=c7, c30=c30, j1=j1, j7=j7, j30=j30, target=y,
        ))
    cj = HARCJModel().fit(rows)
    assert cj.coefficients["c_1d"] == pytest.approx(0.40, abs=1e-10)
    assert cj.coefficients["j_1d"] == pytest.approx(0.05, abs=1e-10)
    assert cj.coefficients["c_30d"] == pytest.approx(0.20, abs=1e-10)


# 4. RQ normalization and HARQ interaction (centered on train only + insanity filter)
def test_04_rq_and_harq_interaction_and_insanity_filter():
    qs = [0.001 + 0.0008 * ((i % 6) / 5.0) for i in range(50)]
    q_mean = sum(qs) / len(qs)
    rows = []
    for i, q in enumerate(qs):
        rv1 = 0.001 + 0.0004 * math.sin(i * 0.45) + 0.0001 * (i % 4)
        rv7 = 0.0012 + 0.0002 * math.cos(i * 0.25)
        rv30 = 0.0014 + 0.0001 * math.sin(i * 0.11)
        # True BPQ HARQ DGP with negative measurement-error attenuation beta_1Q = -80.0
        y = 0.0003 + 0.45 * rv1 - 80.0 * (q - q_mean) * rv1 + 0.30 * rv7 + 0.15 * rv30
        rows.append(_synthetic_feature_row(i, rv1=rv1, rv7=rv7, rv30=rv30, rq1=q * q, target=y))

    hq = HARQModel(use_insanity_filter=True).fit(rows)
    assert hq.rq_train_mean == pytest.approx(q_mean, rel=1e-12)
    assert hq.coefficients["rv_1d"] == pytest.approx(0.45, abs=1e-8)
    assert hq.coefficients["rv_1d_x_sqrt_rq_1d_centered"] == pytest.approx(-80.0, abs=1e-6)

    # Extreme out-of-range RQ produces a negative raw prediction; the study-style
    # insanity filter replaces it with the unconditional training-target mean.
    extreme_row = _synthetic_feature_row(60, rv1=0.002, rv7=0.0012, rv30=0.0014, rq1=(1.0 ** 2), target=0.0015)
    pred = hq.predict_row(extreme_row)
    assert pred.raw_prediction is not None and pred.raw_prediction < 0.0
    assert pred.clamped is True
    assert pred.prediction == pytest.approx(max(hq.forecast_floor, hq.train_y_mean))


# 5. EWMA causality and gap reset (never forward-fill, zero future lookahead)
def test_05_ewma_causality_and_gap_handling():
    lam = 0.94
    r0 = _synthetic_feature_row(0, rv1=0.0010, rv7=0.001, rv30=0.001, target=0.001)
    r1 = _synthetic_feature_row(1, rv1=0.0020, rv7=0.001, rv30=0.001, target=0.001)
    r2 = _synthetic_feature_row(2, rv1=0.0030, rv7=0.001, rv30=0.001, target=0.001)
    ewma = EWMAModel(decay=lam).fit([r0, r1, r2])
    preds = ewma.predict([r0, r1, r2])

    h0 = 0.0010
    h1 = lam * h0 + (1.0 - lam) * 0.0020
    h2 = lam * h1 + (1.0 - lam) * 0.0030
    assert preds[0].prediction == pytest.approx(h0, rel=1e-12)
    assert preds[1].prediction == pytest.approx(h1, rel=1e-12)
    assert preds[2].prediction == pytest.approx(h2, rel=1e-12)

    # Mutating day 2 MUST NOT change day 0 or day 1 forecasts (strict causality)
    r2_shock = _synthetic_feature_row(2, rv1=0.999, rv7=0.001, rv30=0.001, target=0.001)
    preds_shock = ewma.predict([r0, r1, r2_shock])
    assert preds_shock[0].prediction == preds[0].prediction
    assert preds_shock[1].prediction == preds[1].prediction

    # Gap day (rv_1d=None) and the first post-gap day both fail closed. The latter
    # seeds a fresh recursion, so the following contiguous day is ready.
    r1_gap = ForecastRow(**{**r1.__dict__, "features": {**r1.features, "rv_1d": None}, "feature_statuses": {"1d": FEATURE_NOT_READY_COVERAGE_GAP, "7d": FEATURE_READY, "30d": FEATURE_READY}})
    r3 = _synthetic_feature_row(3, rv1=0.0040, rv7=0.001, rv30=0.001, target=0.001)
    preds_gap = ewma.predict([r0, r1_gap, r2, r3])
    assert preds_gap[1].status == FEATURE_NOT_READY_COVERAGE_GAP and preds_gap[1].prediction is None
    assert preds_gap[2].status == FEATURE_NOT_READY_COVERAGE_GAP and preds_gap[2].prediction is None
    assert preds_gap[3].prediction == pytest.approx(lam * 0.0030 + (1.0 - lam) * 0.0040, rel=1e-12)

    # fit(train) must carry its causal EWMA state into the next chronological forecast.
    next_row = _synthetic_feature_row(3, rv1=0.0040, rv7=0.001, rv30=0.001, target=0.001)
    next_pred = ewma.predict([next_row])[0]
    assert next_pred.prediction == pytest.approx(lam * h2 + (1.0 - lam) * 0.0040, rel=1e-12)


# 6 & 7. No future feature access + Target maturity enforcement
def test_06_07_no_future_feature_access_and_target_maturity():
    # 3 days of 5m bars; day 0 ends at BASE_DAY_MS + DAY_MS - 1, observed at +60s
    bars = _make_daily_bars(3, obs_delay_ms=60_000)
    ds = build_synthetic_5m_dataset(bars)

    dec_day1_early = BASE_DAY_MS + DAY_MS + 10_000  # 00:00:10Z: BEFORE day-0's last bar observed (+60s)!
    dec_day1_ready = BASE_DAY_MS + DAY_MS + 120_000  # 00:02:00Z: AFTER day-0 observed (+60s)

    # At 00:00:10Z, last bar of day 0 is NOT observed yet -> 1d feature MUST NOT be READY!
    rows_early = build_forecast_panel(
        ds, stream_id="um_kline_5m", decision_times_ms=[dec_day1_early],
        horizon_days=1, evaluation_as_of_ms=BASE_DAY_MS + 3 * DAY_MS + 200_000,
    )
    assert rows_early[0].feature_statuses["1d"] == FEATURE_NOT_READY_COVERAGE_GAP
    assert rows_early[0].features["rv_1d"] is None

    # At 00:02:00Z with evaluation_as_of_ms BEFORE day 1 matures -> feature READY, target NOT MATURE!
    rows_immature = build_forecast_panel(
        ds, stream_id="um_kline_5m", decision_times_ms=[dec_day1_ready],
        horizon_days=1, evaluation_as_of_ms=BASE_DAY_MS + 2 * DAY_MS - 1_000,
    )
    assert rows_immature[0].feature_statuses["1d"] == FEATURE_READY
    assert rows_immature[0].feature_available_at <= dec_day1_ready
    assert rows_immature[0].target_value is None
    assert rows_immature[0].coverage_status == STATUS_TARGET_NOT_MATURE

    # Once evaluation_as_of_ms passes day 1 observation -> target matures!
    rows_mature = build_forecast_panel(
        ds, stream_id="um_kline_5m", decision_times_ms=[dec_day1_ready],
        horizon_days=1, evaluation_as_of_ms=BASE_DAY_MS + 2 * DAY_MS + 120_000,
    )
    assert rows_mature[0].target_value is not None and rows_mature[0].target_value > 0
    assert rows_mature[0].target_observed_at == BASE_DAY_MS + 2 * DAY_MS + 60_000


# 8. 3-day overlapping label purge and embargo
def test_08_three_day_overlapping_label_purge():
    rows = [_synthetic_feature_row(d, rv1=0.001, rv7=0.001, rv30=0.001, target=0.001, horizon_days=3) for d in range(15)]
    # Cutoff at end of day 7 (BASE_DAY_MS + 8*DAY_MS - 1 -> day 7 decision is 00:02Z, its 3d target ends end of day 9!)
    cutoff = BASE_DAY_MS + 8 * DAY_MS
    train, purged, ev = purged_chronological_split(rows, train_cutoff_ms=cutoff, embargo_days=3)

    # Days 0..4 have target_end <= BASE_DAY_MS + 7*DAY_MS - 1 AND target_observed_at <= cutoff -> IN TRAIN
    # Days 5, 6, 7 have decision_at <= cutoff BUT 3d target spills past cutoff -> PURGED!
    # Days 8, 9, 10 fall inside 3d post-cutoff embargo -> PURGED!
    # Days 11..14 start >= cutoff + 3*DAY_MS -> IN EVAL!
    assert len(train) == 5
    assert all(r.target_end <= cutoff and r.target_observed_at <= cutoff for r in train)
    assert len(purged) == 6
    assert len(ev) == 4
    assert min(r.decision_at for r in ev) >= cutoff + 3 * DAY_MS
    assert max(r.target_end for r in train) < min(r.decision_at for r in ev)
    with pytest.raises(ValueError, match="homogeneous forecast horizon"):
        purged_chronological_split(rows + [_synthetic_feature_row(16, rv1=0.001, rv7=0.001, rv30=0.001, target=0.001, horizon_days=1)], train_cutoff_ms=cutoff)


# 9. Spot missing-candle fail-closed behavior (single missing 5m bar invalidates RV/BV/RQ)
def test_09_spot_missing_candle_fails_closed():
    missing_open = BASE_DAY_MS + 100 * FIVE_MIN_MS
    bars = _make_daily_bars(2, stream_id="spot_kline_5m", drop_bar_opens={missing_open})
    ds = build_synthetic_5m_dataset(bars, stream_id="spot_kline_5m")

    dec = BASE_DAY_MS + DAY_MS + 120_000
    rows = build_forecast_panel(
        ds, stream_id="spot_kline_5m", decision_times_ms=[dec],
        horizon_days=1, evaluation_as_of_ms=BASE_DAY_MS + 3 * DAY_MS,
    )
    r = rows[0]
    assert r.feature_statuses["1d"] == FEATURE_NOT_READY_COVERAGE_GAP
    for k in ("rv_1d", "rs_pos_1d", "rs_neg_1d", "bv_1d", "c_1d", "j_1d", "rq_1d"):
        assert r.features[k] is None

    b0_pred = LastRVModel().predict_row(r)
    assert b0_pred.status == FEATURE_NOT_READY_COVERAGE_GAP and b0_pred.prediction is None


# 10. Insufficient 7d / 30d history (1/7/30 calendar day lookback enforcement)
def test_10_insufficient_7d_and_30d_history():
    bars = _make_daily_bars(10)
    ds = build_synthetic_5m_dataset(bars)
    # Decision at day 5: 1d READY, 7d INSUFFICIENT_HISTORY, 30d INSUFFICIENT_HISTORY
    dec5 = BASE_DAY_MS + 5 * DAY_MS + 120_000
    # Decision at day 8: 1d READY, 7d READY, 30d INSUFFICIENT_HISTORY
    dec8 = BASE_DAY_MS + 8 * DAY_MS + 120_000
    rows = build_forecast_panel(
        ds, stream_id="um_kline_5m", decision_times_ms=[dec5, dec8],
        horizon_days=1, evaluation_as_of_ms=BASE_DAY_MS + 11 * DAY_MS,
    )
    assert rows[0].feature_statuses == {
        "1d": FEATURE_READY,
        "7d": FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
        "30d": FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
    }
    assert rows[1].feature_statuses == {
        "1d": FEATURE_READY,
        "7d": FEATURE_READY,
        "30d": FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
    }


# 11. Numeric parity against independent hand-calculated fixture
def test_11_numeric_parity_hand_calculated():
    # Construct 1 exact day of 288 returns: alternating +a and -b with a=0.002, b=0.001
    a, b = 0.002, 0.001
    px = 10_000.0
    bars = [(BASE_DAY_MS - FIVE_MIN_MS, px, BASE_DAY_MS)]
    for j in range(BARS_PER_DAY):
        r = a if (j % 2 == 0) else -b
        px *= math.exp(r)
        open_ms = BASE_DAY_MS + j * FIVE_MIN_MS
        bars.append((open_ms, px, open_ms + FIVE_MIN_MS))

    ds = build_synthetic_5m_dataset(bars)
    pool = {int(r.values["open_time_ms"]): r for r in ds.records}
    m, st, _ = compute_daily_realized_metrics(pool, BASE_DAY_MS)
    assert st == FEATURE_READY and m is not None

    # Closed-form exact values: 144 returns of +a, 144 returns of -b
    exp_rs_pos = 144 * (a ** 2)
    exp_rs_neg = 144 * (b ** 2)
    exp_rv = exp_rs_pos + exp_rs_neg
    # Every adjacent pair has |r_i|*|r_{i-1}| = a*b (287 adjacent pairs)
    exp_bv = (math.pi / 2.0) * (288.0 / 287.0) * (287.0 * a * b)
    exp_j = max(exp_rv - exp_bv, 0.0)
    exp_c = exp_rv - exp_j
    exp_rq = (288.0 / 3.0) * (144 * (a ** 4) + 144 * (b ** 4))

    assert m.rs_pos == pytest.approx(exp_rs_pos, rel=1e-11)
    assert m.rs_neg == pytest.approx(exp_rs_neg, rel=1e-11)
    assert m.rv == pytest.approx(exp_rv, rel=1e-11)
    assert m.bv == pytest.approx(exp_bv, rel=1e-11)
    assert m.j_var == pytest.approx(exp_j, rel=1e-11)
    assert m.c_var == pytest.approx(exp_c, rel=1e-11)
    assert m.rq == pytest.approx(exp_rq, rel=1e-11)
    assert m.sqrt_rq == pytest.approx(math.sqrt(exp_rq), rel=1e-11)


# 12. Deterministic model fitting and JSON round-trip serialization across all 6 models (B0-B5)
def test_12_deterministic_fitting_and_serialization_all_six_models():
    rows = []
    for i in range(60):
        c1 = 0.0007 + 0.0002 * math.sin(i * 0.4)
        j1 = 0.0002 * ((i % 4) / 3.0)
        rv1 = c1 + j1
        rv7 = 0.0009 + 0.00015 * math.cos(i * 0.3)
        rv30 = 0.0010 + 0.0001 * math.sin(i * 0.15)
        rq1 = (0.001 + 0.0005 * (i % 5)) ** 2
        y = 0.0002 + 0.35 * rv1 + 0.30 * rv7 + 0.20 * rv30
        rows.append(_synthetic_feature_row(
            i, rv1=rv1, rv7=rv7, rv30=rv30,
            c1=c1, c7=rv7 * 0.85, c30=rv30 * 0.9, j1=j1, j7=rv7 * 0.15, j30=rv30 * 0.1,
            rq1=rq1, target=y,
        ))
    train, eval_rows = rows[:45], rows[45:]
    assert len(MODEL_REGISTRY) == 6

    for mid, cls in MODEL_REGISTRY.items():
        m1 = cls().fit(train)
        m2 = cls().fit(train)
        assert m1.model_fingerprint() == m2.model_fingerprint()
        restored = model_from_dict(m1.to_dict())
        assert restored.model_fingerprint() == m1.model_fingerprint()
        p1 = m1.predict(eval_rows)
        p2 = restored.predict(eval_rows)
        assert [x.prediction for x in p1] == [x.prediction for x in p2]
        ev = evaluate_forecasts(eval_rows, p1, forecast_floor=m1.forecast_floor)
        assert ev.valid_target_count == len(eval_rows)
        assert ev.coverage_rate == 1.0
        assert ev.qlike is not None and ev.qlike >= 0.0

    # Fitting must reject future features and mixed stream/horizon/provenance contracts.
    future_feature = ForecastRow(**{**train[0].__dict__, "feature_available_at": train[0].decision_at + 1})
    with pytest.raises(ValueError, match="feature_available_at"):
        PureHARRVModel().fit([future_feature, *train[1:]])
    mixed_stream = _synthetic_feature_row(61, rv1=0.001, rv7=0.001, rv30=0.001, target=0.001, stream_id="spot_kline_5m")
    with pytest.raises(ValueError, match="one horizon, stream, dataset, and provenance"):
        LastRVModel().fit([train[0], mixed_stream])

    tampered = PureHARRVModel().fit(train).to_dict()
    tampered["coefficients"]["rv_1d"] += 1.0
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        model_from_dict(tampered)


# 13. Historical DEV vs native-PIT provenance separation & Spot/Perp isolation
def test_13_provenance_separation_and_backfill_exclusion():
    bars = _make_daily_bars(2, stream_id="spot_kline_5m", origin="BACKFILLED")
    ds_bf = build_synthetic_5m_dataset(bars, stream_id="spot_kline_5m", origin="BACKFILLED")
    dec = BASE_DAY_MS + DAY_MS + 120_000

    # native_only=True MUST exclude BACKFILLED bars!
    native_panel = build_forecast_panel(
        ds_bf, stream_id="spot_kline_5m", decision_times_ms=[dec],
        horizon_days=1, evaluation_as_of_ms=BASE_DAY_MS + 3 * DAY_MS,
        source_provenance=PROVENANCE_NATIVE_PIT, native_only=True,
    )
    assert native_panel[0].features["rv_1d"] is None

    # Explicit HISTORICAL_NON_NATIVE_PIT_DEV preserves distinct provenance on rows and fitted models!
    dev_panel = build_forecast_panel(
        ds_bf, stream_id="spot_kline_5m", decision_times_ms=[dec],
        horizon_days=1, evaluation_as_of_ms=BASE_DAY_MS + 3 * DAY_MS,
        source_provenance=PROVENANCE_HISTORICAL_DEV, native_only=False,
    )
    assert dev_panel[0].source_provenance == PROVENANCE_HISTORICAL_DEV
    assert dev_panel[0].stream_id == "spot_kline_5m"
    assert dev_panel[0].features["rv_1d"] is not None
    fitted = LastRVModel().fit(dev_panel)
    assert fitted.source_provenance == PROVENANCE_HISTORICAL_DEV
    assert fitted.stream_id == "spot_kline_5m"

    # The provenance/selection contract cannot be bypassed by toggling native_only.
    with pytest.raises(ValueError, match="cannot be relabeled native"):
        build_forecast_panel(
            ds_bf, stream_id="spot_kline_5m", decision_times_ms=[dec],
            source_provenance=PROVENANCE_NATIVE_PIT, native_only=False,
        )
    with pytest.raises(ValueError, match="requires native_only=False"):
        build_forecast_panel(
            ds_bf, stream_id="spot_kline_5m", decision_times_ms=[dec],
            source_provenance=PROVENANCE_HISTORICAL_DEV, native_only=True,
        )


# 14. QLIKE handling, explicit floor, and invalid target rejection
def test_14_qlike_floor_and_invalid_target_rejection():
    assert qlike_loss(0.002, 0.002) == pytest.approx(0.0, abs=1e-15)
    # Hand-calculated QLIKE: y=0.004, y_hat=0.002 -> ratio=2.0 -> 2 - ln(2) - 1 = 1 - ln(2)
    assert qlike_loss(0.004, 0.002) == pytest.approx(1.0 - math.log(2.0), rel=1e-12)
    # Negative forecast floored cleanly at explicit forecast_floor
    assert qlike_loss(0.001, -0.5, forecast_floor=1e-4) == pytest.approx(10.0 - math.log(10.0) - 1.0, rel=1e-12)

    for bad_y in (0.0, -0.001, float("nan"), float("inf")):
        with pytest.raises(ValueError, match="Invalid realized variance target"):
            qlike_loss(bad_y, 0.001)

    r_ok = _synthetic_feature_row(0, rv1=0.001, rv7=0.001, rv30=0.001, target=0.001)
    r_zero = _synthetic_feature_row(1, rv1=0.001, rv7=0.001, rv30=0.001, target=0.0)
    r_none = _synthetic_feature_row(2, rv1=0.001, rv7=0.001, rv30=0.001, target=None)
    m = LastRVModel().fit([r_ok])
    preds = m.predict([r_ok, r_zero, r_none])
    ev = evaluate_forecasts([r_ok, r_zero, r_none], preds)
    assert ev.valid_target_count == 1
    assert ev.invalid_target_count == 1
    assert ev.missing_or_not_ready_count == 1
    assert ev.coverage_rate == pytest.approx(1.0 / 3.0)
    assert ev.qlike == pytest.approx(0.0, abs=1e-12)
