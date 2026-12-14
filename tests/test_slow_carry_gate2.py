"""Deterministic unit tests for Slow Carry Gate 2 COIN-M accounting, margin, DGS3MO cutoff, and settlement rules."""
from __future__ import annotations

from datetime import date, datetime, timezone
import pytest

from pit_research.slow_carry_gate2 import (
    SCENARIOS,
    inverse_short_equity_btc,
    inverse_short_equity_to_notional,
    parse_fred_dgs3mo_csv,
    round_coinm_notional_usd,
    select_causal_dgs3mo,
    settlement_averaging_minutes,
    simulate_coinm_cycle,
    verify_coinm_accounting_identities,
)


def test_coinm_rounding_and_inverse_short_identities() -> None:
    res = verify_coinm_accounting_identities(contract_size_usd=100.0)
    assert res["status"] == "PASS"
    assert res["max_equity_ratio_identity_err"] < 1e-12
    assert res["under_collateralized_detected"] is True
    assert res["b2_roll_recomputes_collateral_and_notional"] is True

    # Explicit rounding check with non-100 contract size (ensuring no hardcoded 100!)
    assert round_coinm_notional_usd(1.0, 50_075.0, 100.0) == 50_000.0
    assert round_coinm_notional_usd(1.0, 50_075.0, 50.0) == 50_050.0

    # Exact identity across 10x price rally: Equity_to_Notional stays >= 1.0 when B >= Q/F_entry
    b = 1.0
    f0 = 50_075.0
    q = round_coinm_notional_usd(b, f0, 100.0)
    for fm in (10_000.0, 50_075.0, 200_000.0, 500_000.0):
        eq_btc = inverse_short_equity_btc(b, q, f0, fm)
        ratio = inverse_short_equity_to_notional(b, q, f0, fm)
        assert eq_btc / (q / fm) == pytest.approx(ratio, abs=1e-12)
        assert ratio >= 1.0


def test_settlement_averaging_window_date_rule() -> None:
    pre = int(datetime(2024, 6, 28, 8, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
    exact = int(datetime(2024, 11, 11, 8, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
    post = int(datetime(2025, 6, 27, 8, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
    assert settlement_averaging_minutes(pre) == 60
    assert settlement_averaging_minutes(exact) == 30
    assert settlement_averaging_minutes(post) == 30


def test_causal_dgs3mo_minus_2d_cutoff_and_weekends() -> None:
    sample_csv = (
        "observation_date,DGS3MO\n"
        "2024-05-24,5.40\n"
        "2024-05-25,.\n"
        "2024-05-26,.\n"
        "2024-05-27,.\n"
        "2024-05-28,5.45\n"
        "2024-05-29,5.50\n"
    )
    series = parse_fred_dgs3mo_csv(sample_csv)
    # Entry on 2024-05-29 -> cutoff is 2024-05-27 (Memorial Day null) -> must pick 2024-05-24 (5.40%), NOT 2024-05-28!
    entry_ms = int(datetime(2024, 5, 29, 8, 5, 0, tzinfo=timezone.utc).timestamp() * 1000)
    h = select_causal_dgs3mo(series, entry_ms, dte_days=30.0)
    assert h["selected_obs_date"] == "2024-05-24"
    assert h["published_yield_pct"] == pytest.approx(5.40)
    assert h["matched_period_hurdle_pct"] == pytest.approx(5.40 * (30.0 / 365.0), abs=1e-4)


def test_b1_cashout_basis_capture_invariant_to_spot_move() -> None:
    # Idealized zero-fee zero-fx test: F_entry = 101000, S_entry = 100000 (+1% basis in 30d = +12.17%/yr)
    # Regardless of whether settlement/spot_exit crashes to 50000 or doubles to 200000, USD profit locks ~1%!
    from pit_research.slow_carry_gate2 import CostScenario
    zero_cost = CostScenario("ZERO", 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.025)
    sim_down = simulate_coinm_cycle(
        spot_entry_usd=100_000.0, spot_exit_usd=50_000.0, fut_entry_usd=101_000.0,
        settle_price_usd=50_000.0, mark_highs_usd=[101_000.0], dte_days=30.0,
        contract_size_usd=100.0, scenario=zero_cost, initial_spot_notional_usd=100_000.0,
    )
    sim_up = simulate_coinm_cycle(
        spot_entry_usd=100_000.0, spot_exit_usd=200_000.0, fut_entry_usd=101_000.0,
        settle_price_usd=200_000.0, mark_highs_usd=[220_000.0], dte_days=30.0,
        contract_size_usd=100.0, scenario=zero_cost, initial_spot_notional_usd=100_000.0,
    )
    assert sim_down["cycle_net_roe_pct"] == pytest.approx(1.0, abs=1e-3)
    assert sim_up["cycle_net_roe_pct"] == pytest.approx(1.0, abs=1e-3)
    assert sim_up["margin_shortfall_or_liquidation"] is False
    assert sim_up["min_equity_to_notional"] >= 1.0
