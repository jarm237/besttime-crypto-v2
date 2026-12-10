"""Deterministic PIT, accounting, and liquidation tests for F1_BTC_SPOT_PERP_FUNDING_CARRY."""
from __future__ import annotations

from datetime import datetime, timezone
import math
import pytest

from pit_research.dataset import FIVE_MIN_MS
from pit_research.f1_funding_carry import (
    Bar5m,
    FEE_SCENARIOS,
    FundingSlotRow,
    build_causal_8h_panel,
    fit_and_evaluate_funding_predictors,
    normalize_binance_epoch_ms,
    simulate_carry_policy,
)
from pit_research.historical_derivatives import EIGHT_HOUR_MS


def _ms(y: int, m: int, d: int, h: int = 0, mi: int = 0) -> int:
    return int(datetime(y, m, d, h, mi, tzinfo=timezone.utc).timestamp() * 1000)


def _make_synthetic_panel(
    n_slots: int = 30,
    start_ms: int | None = None,
    funding_bps_fn=None,
    spot_px_fn=None,
    perp_px_fn=None,
    mark_high_fn=None,
):
    if start_ms is None:
        start_ms = _ms(2024, 1, 1, 0, 0)
    funding = {}
    spot = {}
    perp = {}
    mark = {}
    prem = {}
    for k in range(n_slots + 2):
        s_ms = start_ms + k * EIGHT_HOUR_MS
        f_bps = funding_bps_fn(k) if funding_bps_fn else 1.5
        funding[s_ms] = (s_ms + 50, f_bps / 1e4, 8)
        s_px = spot_px_fn(k) if spot_px_fn else 50_000.0
        p_px = perp_px_fn(k) if perp_px_fn else 50_050.0  # +10 bps basis
        mh = mark_high_fn(k) if mark_high_fn else p_px

        # Signal bar [S_k - 5m, S_k)
        sig_open = s_ms - FIVE_MIN_MS
        spot[sig_open] = Bar5m(sig_open, s_ms - 1, s_px, s_px, s_px, s_px, 10.0)
        perp[sig_open] = Bar5m(sig_open, s_ms - 1, p_px, p_px, p_px, p_px, 10.0)
        mark[sig_open] = Bar5m(sig_open, s_ms - 1, p_px, p_px, p_px, p_px, 0.0)
        prem[sig_open] = Bar5m(sig_open, s_ms - 1, 0.001, 0.001, 0.001, 0.001, 0.0)

        # Exec bar [S_k + 5m, S_k + 10m)
        ex_open = s_ms + FIVE_MIN_MS
        spot[ex_open] = Bar5m(ex_open, ex_open + FIVE_MIN_MS - 1, s_px, s_px, s_px, s_px, 10.0)
        perp[ex_open] = Bar5m(ex_open, ex_open + FIVE_MIN_MS - 1, p_px, mh, p_px, p_px, 10.0)
        mark[ex_open] = Bar5m(ex_open, ex_open + FIVE_MIN_MS - 1, p_px, mh, p_px, p_px, 0.0)

    end_excl = start_ms + n_slots * EIGHT_HOUR_MS
    rows, summary = build_causal_8h_panel(
        funding, spot, perp, mark, prem, start_ms=start_ms, end_excl_ms=end_excl
    )
    return rows, summary


def test_timestamp_normalization_handles_ms_and_2025_us():
    ts_ms = _ms(2025, 1, 15, 8, 0)
    val_ms, u1 = normalize_binance_epoch_ms(str(ts_ms))
    assert val_ms == ts_ms and u1 == "ms"

    val_us, u2 = normalize_binance_epoch_ms(str(ts_ms * 1000))
    assert val_us == ts_ms and u2 == "us"

    with pytest.raises(ValueError):
        normalize_binance_epoch_ms("12345")


def test_causal_panel_strict_no_future_funding_leakage():
    # Funding jumps violently at slot k=10; must NOT appear in any feature at k < 10
    rows_a, _ = _make_synthetic_panel(
        n_slots=15, funding_bps_fn=lambda k: 1.0 if k < 10 else 50.0
    )
    rows_b, _ = _make_synthetic_panel(
        n_slots=15, funding_bps_fn=lambda k: 1.0 if k < 10 else -50.0
    )
    for k in range(10):
        assert rows_a[k].f_last_bps == rows_b[k].f_last_bps == 1.0
        assert rows_a[k].f_ema3_bps == rows_b[k].f_ema3_bps
        assert rows_a[k].f_ema9_bps == rows_b[k].f_ema9_bps
        assert rows_a[k].decision_ms == rows_a[k].slot_ms + FIVE_MIN_MS
        assert rows_a[k].exec_bar_open_ms == rows_a[k].decision_ms

    # At k=9, next_funding_bps is strictly future S_10 (+50 vs -50) while features stay identical!
    assert rows_a[9].next_funding_bps == pytest.approx(50.0)
    assert rows_b[9].next_funding_bps == pytest.approx(-50.0)
    assert rows_a[9].f_last_bps == pytest.approx(1.0)
    # Under LAG_15M, even at k=10, f_lag1_bps still reflects k=9 (1.0 bps)
    assert rows_a[10].f_lag1_bps == pytest.approx(1.0)
    assert rows_a[10].f_last_bps == pytest.approx(50.0)


def test_positive_and_negative_funding_cashflow_and_dollar_conservation():
    # Constant prices (zero basis drift) and +10 bps funding per 8h -> Short Perp MUST receive funding
    rows_pos, _ = _make_synthetic_panel(
        n_slots=10,
        funding_bps_fn=lambda k: 10.0,
        spot_px_fn=lambda k: 50_000.0,
        perp_px_fn=lambda k: 50_000.0,
    )
    fee = FEE_SCENARIOS["VIP0_LIMIT_BNB"]
    res_pos = simulate_carry_policy(
        rows_pos, policy_name="B1_UNCONDITIONAL_CARRY", fee=fee, margin_target=0.35
    )
    assert res_pos["gross_funding_pnl_usdt"] > 0.0
    assert res_pos["funding_paid_usdt"] == 0.0
    assert res_pos["margin_failures"] == 0
    # Verify identity: net_pnl == gross_funding + basis_mtm - total_friction
    reconstructed = (
        res_pos["gross_funding_pnl_usdt"]
        + res_pos["basis_and_mtm_pnl_usdt"]
        - res_pos["total_friction_usdt"]
    )
    assert reconstructed == pytest.approx(res_pos["net_pnl_usdt"], abs=1e-6)

    # Negative funding (-10 bps/8h) -> Short Perp MUST pay funding
    rows_neg, _ = _make_synthetic_panel(
        n_slots=10,
        funding_bps_fn=lambda k: -10.0,
        spot_px_fn=lambda k: 50_000.0,
        perp_px_fn=lambda k: 50_000.0,
    )
    res_neg = simulate_carry_policy(
        rows_neg, policy_name="B1_UNCONDITIONAL_CARRY", fee=fee, margin_target=0.35
    )
    assert res_neg["gross_funding_pnl_usdt"] < 0.0
    assert res_neg["funding_received_usdt"] == 0.0
    assert res_neg["net_pnl_usdt"] < 0.0


def test_intraperiod_mark_price_spike_triggers_liquidation():
    # With margin_target=0.20 (5x perp), a +25% intrabar mark spike must liquidate short Perp
    rows, _ = _make_synthetic_panel(
        n_slots=6,
        funding_bps_fn=lambda k: 1.0,
        spot_px_fn=lambda k: 50_000.0,
        perp_px_fn=lambda k: 50_000.0,
        mark_high_fn=lambda k: 63_000.0 if k == 2 else 50_000.0,
    )
    res = simulate_carry_policy(
        rows,
        policy_name="B1_UNCONDITIONAL_CARRY",
        fee=FEE_SCENARIOS["VIP0_LIMIT_BNB"],
        margin_target=0.20,
        mmr=0.01,
    )
    assert res["margin_failures"] >= 1
    assert res["liquidation_penalty_usdt"] > 0.0
    assert res["min_margin_ratio_observed"] < 0.01


def test_btc_rally_triggers_dynamic_margin_rebalance_without_liquidation():
    # Smooth +25% BTC rally over 10 slots with 35% margin -> triggers rebalance (MR < 15%) before liquidation
    rows, _ = _make_synthetic_panel(
        n_slots=12,
        funding_bps_fn=lambda k: 1.0,
        spot_px_fn=lambda k: 50_000.0 * (1.0 + 0.025 * k),
        perp_px_fn=lambda k: 50_000.0 * (1.0 + 0.025 * k),
    )
    res = simulate_carry_policy(
        rows,
        policy_name="B1_UNCONDITIONAL_CARRY",
        fee=FEE_SCENARIOS["VIP0_LIMIT_BNB"],
        margin_target=0.35,
        rebalance_low=0.15,
        mmr=0.01,
    )
    assert res["margin_failures"] == 0
    assert res["rebalance_count"] >= 1
    assert res["rebalance_notional_usdt"] > 0.0
    # Delta-neutral hedge holds equity near initial capital despite +25% BTC spot move
    assert abs(res["total_return_pct"]) < 2.0
