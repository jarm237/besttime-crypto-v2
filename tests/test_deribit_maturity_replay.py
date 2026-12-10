"""Targeted tests for C4 Deribit maturity-matched inverse-option replay & margin accounting."""
from __future__ import annotations

from datetime import datetime, timezone
import pytest

from pit_research.dataset import FIVE_MIN_MS
from pit_research.deribit_maturity_replay import (
    _select_best_atm_straddle_pair,
    evaluate_portfolio_series,
    simulate_maturity_matched_short_straddle,
)
from pit_research.targets import DAY_MS

T0 = int(datetime(2026, 6, 1, 0, 5, tzinfo=timezone.utc).timestamp() * 1000)
EXP_MS = int(datetime(2026, 6, 2, 8, 0, tzinfo=timezone.utc).timestamp() * 1000)


def _mk_trade(ts: int, opt_type: str, strike: float = 100_000.0, price: float = 0.015, mark: float = 0.016, iv: float = 55.0, qty: float = 2.0):
    return {
        "trade_id": f"{ts}-{opt_type}",
        "timestamp": ts,
        "instrument_name": f"BTC-2JUN26-{int(strike)}-{opt_type}",
        "expiry_ms": EXP_MS,
        "expiry_date": "2026-06-02",
        "strike": strike,
        "option_type": opt_type,
        "price": price,
        "mark_price": mark,
        "iv": iv,
        "index_price": 100_000.0,
        "amount": qty,
        "direction": "sell",
    }


def test_causal_pair_selection_enforces_sync_window_and_conservative_pricing():
    trades = [
        _mk_trade(T0 - 60_000, "C", price=0.020, mark=0.020),  # Pre-00:05Z (must NOT be selected for entry!)
        _mk_trade(T0 + 120_000, "C", price=0.015, mark=0.016),
        _mk_trade(T0 + 180_000, "P", price=0.017, mark=0.016),
    ]
    pair = _select_best_atm_straddle_pair(
        trades, win_start_ms=T0, win_end_ms=T0 + 3_600_000,
        target_dte_min=0.9, target_dte_max=1.6, max_leg_gap_ms=10 * 60_000, prefer="earliest",
    )
    assert pair is not None
    assert pair["call"]["timestamp"] == T0 + 120_000
    assert pair["put"]["timestamp"] == T0 + 180_000
    assert pair["leg_gap_ms"] == 60_000
    # Conservative short entry = min(price, mark) per leg: 0.015 + 0.016 = 0.031
    assert pair["prem_conservative_btc"] == pytest.approx(0.031, rel=1e-12)

    # Missing partner leg fails closed (no fabrication!)
    only_call = [_mk_trade(T0 + 120_000, "C")]
    assert _select_best_atm_straddle_pair(
        only_call, win_start_ms=T0, win_end_ms=T0 + 3_600_000,
        target_dte_min=0.9, target_dte_max=1.6,
    ) is None


def test_inverse_settlement_fees_and_intraday_margin_breach_detection():
    trades = [_mk_trade(T0 + 60_000, "C", price=0.015, mark=0.015), _mk_trade(T0 + 60_000, "P", price=0.015, mark=0.015)]
    pair = _select_best_atm_straddle_pair(
        trades, win_start_ms=T0, win_end_ms=T0 + 3_600_000, target_dte_min=0.9, target_dte_max=1.6,
    )
    assert pair is not None

    # Flat path at 100k -> zero intrinsic, zero delivery fee, trading fee = 2 * 0.0003 * 100k = $60
    flat_px = {t: 100_000.0 for t in range(T0, EXP_MS + FIVE_MIN_MS, FIVE_MIN_MS)}
    sim_flat = simulate_maturity_matched_short_straddle(
        pair=pair, s_delivery=100_000.0, open_px_by_open=flat_px,
        option_spread_und_bps=10.0, perp_hedge_fee_bps=5.0,
        use_mark_entry=False, apply_deribit_fees=True, funding_bps_per_day=0.0,
    )
    assert sim_flat is not None
    assert sim_flat["intrinsic_usd"] == 0.0
    assert sim_flat["deliv_fee_usd"] == 0.0
    assert sim_flat["opt_trade_fee_usd"] == pytest.approx(60.0, rel=1e-9)
    assert sim_flat["opt_spread_usd"] == pytest.approx(100.0, rel=1e-9)
    assert sim_flat["intraday_liquidation_breach"] is False

    # Extreme sudden gap crash (-30% in 1 bar before hourly rebalance) triggers intraday margin breach!
    crash_px = {}
    for t in range(T0, EXP_MS + FIVE_MIN_MS, FIVE_MIN_MS):
        crash_px[t] = 100_000.0 if t < T0 + 15 * 60_000 else 70_000.0
    sim_crash = simulate_maturity_matched_short_straddle(
        pair=pair, s_delivery=70_000.0, open_px_by_open=crash_px,
        option_spread_und_bps=10.0, perp_hedge_fee_bps=5.0,
        initial_capital_usd_per_btc=0.20,
    )
    assert sim_crash is not None
    assert sim_crash["intraday_liquidation_breach"] is True
    assert sim_crash["deliv_fee_usd"] == pytest.approx(0.00015 * 70_000.0, rel=1e-6)


def test_non_overlapping_portfolio_reconciliation():
    # Two items overlapping at 08:00Z expiry: second must be skipped so positions never overlap!
    item1 = {
        "entry_ts_ms": T0,
        "expiry_ms": EXP_MS,
        "entry_pair": {"min_leg_qty_btc": 2.0},
        "sims": {"BASE": {
            "entry_spot_usd": 100_000.0, "opt_spread_usd": 100.0, "opt_trade_fee_usd": 60.0,
            "deliv_fee_usd": 15.0, "hedge_fee_usd": 50.0, "funding_usd": 5.0,
            "gross_pnl_notional_frac": 0.005, "net_pnl_notional_frac": 0.0027,
            "net_pnl_on_capital_frac": 0.0108, "intraday_liquidation_breach": False,
            "peak_maint_margin_frac_of_spot": 0.10,
        }},
    }
    item2_overlap = dict(item1, entry_ts_ms=T0 + DAY_MS, expiry_ms=EXP_MS + DAY_MS)
    item3_non_overlap = dict(item1, entry_ts_ms=EXP_MS + 60_000, expiry_ms=EXP_MS + 2 * DAY_MS)
    rep = evaluate_portfolio_series(
        [item1, item2_overlap, item3_non_overlap],
        signal_fn=lambda _: True, sim_key="BASE", step_days=2,
    )
    assert rep["n_non_overlapping_slots"] == 2
    assert rep["n_trades"] == 2
    assert rep["net_cum_notional_pct"] == pytest.approx(0.54, rel=1e-3)
