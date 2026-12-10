"""Deterministic tests for frozen Track A v1 cross-asset holdout runner."""
from __future__ import annotations

import pytest
from pit_research.track_a_cross_asset_holdout import (
    DAY_MS,
    HOUR_MS,
    WARMUP_START_MS,
    _solve_post_fee_equity,
    build_daily_ohlc_and_track_a_signals,
    simulate_single_asset_daily,
)


def test_solve_post_fee_equity_exact_cash_conservation():
    for v_pre, cur_val, target_w, fee_rate in [
        (10_000.0, 0.0, 1.0, 0.003),
        (10_000.0, 3_000.0, 0.6667, 0.003),
        (10_000.0, 8_000.0, 0.3333, 0.003),
        (10_000.0, 10_000.0, 0.0, 0.003),
    ]:
        v_post = _solve_post_fee_equity(v_pre, cur_val, target_w, fee_rate)
        target_val = target_w * v_post
        fee = abs(target_val - cur_val) * fee_rate
        assert v_post + fee == pytest.approx(v_pre, rel=1e-9, abs=1e-9)
        assert v_post - target_val >= -1e-9


def test_track_a_donchian_causality_and_two_day_confirmation():
    # Build 120 flat days at price=100, then breakout to 110 for 2 consecutive days
    kl = {}
    for d in range(130):
        d_ms = WARMUP_START_MS + d * DAY_MS
        px = 100.0 if d < 100 else 110.0
        for h in range(24):
            kl[d_ms + h * HOUR_MS] = (px, px, px, px)

    sigs = build_daily_ohlc_and_track_a_signals(
        kl, start_ms=WARMUP_START_MS, end_excl_ms=WARMUP_START_MS + 130 * DAY_MS
    )
    # Day 99 closes at 100 -> decision at day 100 00:00Z must still be 0.0
    assert sigs[WARMUP_START_MS + 100 * DAY_MS] == pytest.approx(0.0)
    # Day 100 closes at 110 (> max prior 20/55/90=100) -> raw=1.0, 1st day unconfirmed -> decision at day 101 still 0.0
    assert sigs[WARMUP_START_MS + 101 * DAY_MS] == pytest.approx(0.0)
    # Day 101 closes at 110 (still state=1 across 20/55/90) -> raw=1.0 confirmed on day 2 -> decision at day 102 == 1.0!
    assert sigs[WARMUP_START_MS + 102 * DAY_MS] == pytest.approx(1.0)


def test_perp_funding_drag_reduces_long_return():
    kl = {}
    fn = {}
    for d in range(110):
        d_ms = WARMUP_START_MS + d * DAY_MS
        px = 100.0
        for h in range(24):
            kl[d_ms + h * HOUR_MS] = (px, px, px, px)
            if h in (0, 8, 16):
                fn[d_ms + h * HOUR_MS] = 0.001  # +10 bps positive funding paid by longs
    sigs = {WARMUP_START_MS + d * DAY_MS: 1.0 for d in range(110)}
    spot = simulate_single_asset_daily(
        kl, fn, sigs, policy="BUY_AND_HOLD", fee_bps=10.0, include_perp_funding=False,
        eval_start_ms=WARMUP_START_MS, eval_end_excl_ms=WARMUP_START_MS + 30 * DAY_MS,
    )
    perp = simulate_single_asset_daily(
        kl, fn, sigs, policy="BUY_AND_HOLD", fee_bps=10.0, include_perp_funding=True,
        eval_start_ms=WARMUP_START_MS, eval_end_excl_ms=WARMUP_START_MS + 30 * DAY_MS,
    )
    assert perp["total_funding_pnl_usd"] < 0.0
    assert perp["final_equity"] < spot["final_equity"]
