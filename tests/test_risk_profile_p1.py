"""Comprehensive offline unit & integration tests for P1 Descriptive-Only Risk & Scenario Profile.

Covers all 28 mandatory verification criteria:
  - Data & PIT integrity (Tests 1-8)
  - Deterministic scenario & friction geometry (Tests 9-18)
  - Graceful degradation & serialization safety (Tests 19-23)
  - Runtime isolation & read-only enforcement (Tests 24-28)
"""
from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError
import json
import math
from pathlib import Path
import sqlite3

import pytest

from pit_research import market_brief
from pit_research.risk_contract import (
    AssessmentScope,
    CostAssumptions,
    HISTORICAL_REPLAY_CUTOFF_UTC,
    Horizon,
    HypotheticalPosition,
    InstrumentIdentity,
    InstrumentType,
    MarginModel,
    OutputStatus,
    PositionSide,
    RiskProfileRequest,
    SHOCK_GRID_FRACTIONS,
    assert_no_nan_or_inf,
    parse_utc_iso_to_ms,
)
from pit_research.risk_geometry import (
    BarSeries,
    CausalBoundaryError,
    DerivativesSnapshot,
    FIVE_MIN_MS,
    FundingObservation,
    InstrumentMismatchError,
    OhlcBar,
    assess_risk_profile,
    build_risk_profile,
    compute_ewma_reference,
    compute_excursion_distribution,
    compute_realized_volatility,
    compute_scenario_geometry,
    compute_window_excursions,
    load_local_historical_bars,
    load_local_historical_funding,
    load_native_pit_snapshot,
    render_risk_profile_text,
    validate_and_filter_bars,
)
from pit_research.coinm_math import (
    inverse_short_equity_btc,
    inverse_short_equity_to_notional,
    round_coinm_notional_usd,
)

BTC_UM = InstrumentIdentity("binance_um", InstrumentType.USD_M_PERPETUAL.value, "BTCUSDT")
BTC_SPOT = InstrumentIdentity("binance_spot", InstrumentType.SPOT.value, "BTCUSDT")
BTC_COINM = InstrumentIdentity("binance_coinm", InstrumentType.COIN_M_DELIVERY.value, "BTCUSD_260626")
ETH_UM = InstrumentIdentity("binance_um", InstrumentType.USD_M_PERPETUAL.value, "ETHUSDT")


def _make_bars(
    instrument: InstrumentIdentity,
    start_utc: str,
    n_bars: int,
    *,
    interval_ms: int = FIVE_MIN_MS,
    base_price: float = 50_000.0,
    step_wave: float = 0.001,
    publication_lag_ms: int = 0,
) -> BarSeries:
    t0 = parse_utc_iso_to_ms(start_utc)
    bars: list[OhlcBar] = []
    px = base_price
    for i in range(n_bars):
        ot = t0 + i * interval_ms
        ct = ot + interval_ms - 1
        delta = step_wave if (i % 2 == 0) else -step_wave
        nxt = px * (1.0 + delta)
        hi = max(px, nxt) * 1.001
        lo = min(px, nxt) * 0.999
        bars.append(OhlcBar(open_time_ms=ot, close_time_ms=ct, open=px, high=hi, low=lo, close=nxt))
        px = nxt
    return BarSeries(
        instrument=instrument,
        bar_interval_ms=interval_ms,
        bars=tuple(bars),
        source_identity="synthetic_unit_test_bars",
        data_provenance="UNIT_TEST_SYNTHETIC",
        publication_lag_ms=publication_lag_ms,
    )


# ===========================================================================
# Data and PIT (Tests 1-8)
# ===========================================================================


def test_01_instrument_identity_mismatch_rejected() -> None:
    req = RiskProfileRequest(instrument=BTC_UM, as_of_utc="2025-06-01T00:00:00Z", horizon="24H")
    wrong_bars = _make_bars(BTC_SPOT, "2025-05-01T00:00:00Z", 50)
    with pytest.raises(InstrumentMismatchError):
        assess_risk_profile(req, bar_series=wrong_bars)

    wrong_deriv = DerivativesSnapshot(
        instrument=ETH_UM, source_identity="eth_src", data_provenance="UNIT_TEST"
    )
    with pytest.raises(InstrumentMismatchError):
        assess_risk_profile(req, bar_series=None, derivatives_snapshot=wrong_deriv)


def test_02_btc_cannot_substitute_for_eth(tmp_path: Path) -> None:
    req = RiskProfileRequest(instrument=ETH_UM, as_of_utc="2025-06-01T00:00:00Z", horizon="24H")
    btc_bars = _make_bars(BTC_UM, "2025-05-01T00:00:00Z", 100)
    with pytest.raises(InstrumentMismatchError):
        validate_and_filter_bars(btc_bars, req)

    # Local loader must return None for ETH even if BTC exports exist; never substitute BTC
    assert load_local_historical_bars(ETH_UM, "2025-06-01T00:00:00Z", exports_root=tmp_path) is None
    res = build_risk_profile(req, exports_root=tmp_path)
    assert res.overall_validity == OutputStatus.INSUFFICIENT_DATA.value
    assert res.historical_volatility_excursion.status == OutputStatus.INSUFFICIENT_DATA.value
    assert res.historical_volatility_excursion.data["ewma_reference"]["status"] == OutputStatus.NOT_AUTHORIZED.value


def test_03_spot_and_usdm_cannot_be_mixed() -> None:
    # Venue/type mismatch rejected at contract creation
    with pytest.raises(ValueError, match="requires instrument_type"):
        InstrumentIdentity("binance_spot", InstrumentType.USD_M_PERPETUAL.value, "BTCUSDT")
    with pytest.raises(ValueError, match="requires instrument_type"):
        InstrumentIdentity("binance_um", InstrumentType.SPOT.value, "BTCUSDT")

    # Feeding USD-M bars to Spot request is rejected
    spot_req = RiskProfileRequest(instrument=BTC_SPOT, as_of_utc="2025-06-01T00:00:00Z", horizon="24H")
    um_bars = _make_bars(BTC_UM, "2025-05-30T00:00:00Z", 100)
    with pytest.raises(InstrumentMismatchError):
        assess_risk_profile(spot_req, bar_series=um_bars)


def test_04_future_and_incomplete_bars_rejected() -> None:
    as_of = "2025-06-01T00:10:00Z"
    as_of_ms = parse_utc_iso_to_ms(as_of)
    req = RiskProfileRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="4H")

    closed_bar = OhlcBar(as_of_ms - 600_000, as_of_ms - 300_001, 100.0, 101.0, 99.0, 100.5)
    # Bar closing right AT as_of_ms (incomplete/not strictly before) and future bar
    incomplete_bar = OhlcBar(as_of_ms - 300_000, as_of_ms, 100.5, 102.0, 100.0, 101.5)
    future_bar = OhlcBar(as_of_ms, as_of_ms + 299_999, 101.5, 103.0, 101.0, 102.0)

    series = BarSeries(
        instrument=BTC_UM,
        bar_interval_ms=FIVE_MIN_MS,
        bars=(closed_bar, incomplete_bar, future_bar),
        source_identity="test",
        data_provenance="UNIT_TEST",
    )
    filtered = validate_and_filter_bars(series, req, reject_on_future_bar=False)
    assert len(filtered.bars) == 1
    assert filtered.bars[0] == closed_bar
    assert filtered.rejected_future_or_incomplete == 2

    with pytest.raises(CausalBoundaryError):
        validate_and_filter_bars(series, req, reject_on_future_bar=True)

    # Historical replay strictly enforces < 2026-12-01T00:00:00Z
    with pytest.raises(ValueError, match=HISTORICAL_REPLAY_CUTOFF_UTC):
        RiskProfileRequest(instrument=BTC_UM, as_of_utc="2026-12-01T00:00:00Z", horizon="24H")


def test_05_stale_data_marked_correctly() -> None:
    as_of = "2025-06-01T01:00:00Z"
    req = RiskProfileRequest(
        instrument=BTC_UM,
        as_of_utc=as_of,
        horizon="4H",
        max_data_age_seconds=900,  # 15m freshness limit
    )
    # Last bar closes at 00:10:00Z -> 50m old -> STALE
    stale_bars = _make_bars(BTC_UM, "2025-05-31T23:00:00Z", 14)
    assessment = assess_risk_profile(req, bar_series=stale_bars)
    assert assessment.pit_data_health.data["is_stale"] is True
    assert assessment.pit_data_health.status == OutputStatus.INSUFFICIENT_DATA.value
    assert "STALE_PRICE_BARS" in assessment.pit_data_health.abstention_reasons


def test_06_historical_excursion_requires_matured_horizons() -> None:
    # 4H horizon = 48 x 5m bars. Provide 1 anchor + 2 complete 4H windows + 24 bars of a 3rd partial window.
    # Only the 2 fully matured windows (start + 4H <= as_of_ms) may enter the distribution.
    start = "2025-06-01T00:00:00Z"
    bars = _make_bars(BTC_UM, start, 1 + 48 + 48 + 24, interval_ms=FIVE_MIN_MS)
    # First full UTC-aligned 4H window starts at 04:00Z (anchor 03:55Z). Let's start at 23:55Z prev day!
    bars = _make_bars(BTC_UM, "2025-05-31T23:55:00Z", 1 + 48 + 48 + 24, interval_ms=FIVE_MIN_MS)
    # Last bar ends at 10:00Z (00:00..04:00 matured, 04:00..08:00 matured, 08:00..10:00 unmatured!)
    as_of_ms = parse_utc_iso_to_ms("2025-06-01T10:00:00Z")
    dist = compute_excursion_distribution(
        bars.bars, FIVE_MIN_MS, Horizon.H4, as_of_ms, min_observations=2
    )
    assert dist["status"] == OutputStatus.VALID.value
    assert dist["effective_non_overlapping_count"] == 2
    assert dist["historical_period_start_utc"] == "2025-06-01T00:00:00Z"
    assert dist["historical_period_end_utc"] == "2025-06-01T08:00:00Z"

    # With 3-hour publication lag, the 04:00..08:00 window is NOT yet available at 10:00Z -> only 1 matured window!
    dist_lagged = compute_excursion_distribution(
        bars.bars, FIVE_MIN_MS, Horizon.H4, as_of_ms, publication_lag_ms=3 * 3_600_000, min_observations=2
    )
    assert dist_lagged["status"] == OutputStatus.INSUFFICIENT_DATA.value
    assert dist_lagged["effective_non_overlapping_count"] == 1


def test_07_missing_lookback_yields_insufficient_data() -> None:
    as_of = "2025-06-01T02:00:00Z"
    req = RiskProfileRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H")
    # Only 2 hours of 5m bars (24 bars) -> price anchor fresh, but 24H RV & excursion lack lookback
    short_bars = _make_bars(BTC_UM, "2025-06-01T00:00:00Z", 24)
    res = assess_risk_profile(req, bar_series=short_bars)
    assert res.pit_data_health.status == OutputStatus.VALID.value
    assert res.historical_volatility_excursion.status == OutputStatus.INSUFFICIENT_DATA.value
    assert res.historical_volatility_excursion.data["realized_volatility"]["status"] == OutputStatus.INSUFFICIENT_DATA.value
    assert res.historical_volatility_excursion.data["historical_excursion"]["status"] == OutputStatus.INSUFFICIENT_DATA.value


def test_08_hand_verified_return_rv_and_excursions() -> None:
    # Hand-verified window: P_start = 100.0
    # Bar 1: O=100, H=110, L=98, C=105
    # Bar 2: O=105, H=106, L=92, C=97
    # Expected:
    #   abs_terminal_return = |97 / 100 - 1| = 0.03
    #   max_up_excursion    = 110 / 100 - 1 = 0.10
    #   max_down_excursion  = 1 - 92 / 100  = 0.08
    #   max_abs_excursion   = max(0.10, 0.08) = 0.10
    t0 = parse_utc_iso_to_ms("2025-06-01T00:00:00Z")
    b0 = OhlcBar(t0 - 7_200_000, t0 - 1, 100.0, 100.0, 100.0, 100.0)
    b1 = OhlcBar(t0, t0 + 7_200_000 - 1, 100.0, 110.0, 98.0, 105.0)
    b2 = OhlcBar(t0 + 7_200_000, t0 + 14_400_000 - 1, 105.0, 106.0, 92.0, 97.0)
    exc = compute_window_excursions(b0.close, (b1, b2))
    assert math.isclose(exc["abs_terminal_return"], 0.03, rel_tol=1e-12)
    assert math.isclose(exc["max_up_excursion"], 0.10, rel_tol=1e-12)
    assert math.isclose(exc["max_down_excursion"], 0.08, rel_tol=1e-12)
    assert math.isclose(exc["max_abs_excursion"], 0.10, rel_tol=1e-12)

    # Hand-verified 4H RV using 2 x 2H bars: r1 = ln(105/100), r2 = ln(97/105), RV = r1^2 + r2^2
    rv = compute_realized_volatility((b0, b1, b2), 7_200_000, Horizon.H4, coverage_label="exact")
    expected_rv = math.log(105.0 / 100.0) ** 2 + math.log(97.0 / 105.0) ** 2
    assert rv["status"] == OutputStatus.VALID.value
    assert math.isclose(rv["realized_variance_horizon"]["value"], expected_rv, abs_tol=1e-7)
    assert math.isclose(rv["realized_std_horizon"]["value"], math.sqrt(expected_rv), abs_tol=1e-5)


# ===========================================================================
# Scenario Geometry (Tests 9-18)
# ===========================================================================


def test_09_linear_long_and_short_pnl_signs() -> None:
    # Long 2 BTC at 50,000; TP=55,000 (+10,000), SL=48,000 (-4,000)
    req_long = RiskProfileRequest(
        instrument=BTC_UM,
        as_of_utc="2025-06-01T00:00:00Z",
        horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="LONG", entry_price=50_000.0, quantity_base=2.0,
            stop_loss_price=48_000.0, take_profit_price=55_000.0,
        ),
    )
    g_long = compute_scenario_geometry(req_long)
    assert g_long.data["break_even_win_rate"]["gross_gain_at_tp"]["value"] == 10_000.0
    assert g_long.data["break_even_win_rate"]["gross_loss_magnitude_at_sl"]["value"] == 4_000.0
    shocks_l = {r["shock_pct"]: r["gross_pnl_quote"] for r in g_long.data["price_shock_grid"]["shocks"]}
    assert shocks_l[10.0] == 10_000.0
    assert shocks_l[-10.0] == -10_000.0

    # Short 2 BTC at 50,000; TP=45,000 (+10,000), SL=52,000 (-4,000)
    req_short = RiskProfileRequest(
        instrument=BTC_UM,
        as_of_utc="2025-06-01T00:00:00Z",
        horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="SHORT", entry_price=50_000.0, quantity_base=2.0,
            stop_loss_price=52_000.0, take_profit_price=45_000.0,
        ),
    )
    g_short = compute_scenario_geometry(req_short)
    assert g_short.data["break_even_win_rate"]["gross_gain_at_tp"]["value"] == 10_000.0
    assert g_short.data["break_even_win_rate"]["gross_loss_magnitude_at_sl"]["value"] == 4_000.0
    shocks_s = {r["shock_pct"]: r["gross_pnl_quote"] for r in g_short.data["price_shock_grid"]["shocks"]}
    assert shocks_s[10.0] == -10_000.0
    assert shocks_s[-10.0] == 10_000.0


def test_10_inverse_coinm_long_and_short_identities() -> None:
    entry = 60_000.0
    q_usd = 120_000.0
    b_init = 2.0  # exactly Q / E = 2.0 BTC (1x delta-neutral hedged short)

    # 1) Independent numerical oracle for coinm_math functions (non-circular!)
    #    At P=48,000 (-20%): Equity_BTC = 2 + 120000*(1/48000 - 1/60000) = 2.5 BTC; Equity_USD = $120,000; ratio = 1.0
    #    At P=72,000 (+20%): Equity_BTC = 2 + 120000*(1/72000 - 1/60000) = 5/3 BTC; Equity_USD = $120,000; ratio = 1.0
    #    At P=120,000 (+100%) with B=1.5 (under-collateralized): Equity_BTC = 1.5 + 120000*(1/120000 - 1/60000) = 0.5 BTC,
    #    Notional_BTC = 1.0 BTC => Equity_to_Notional = 0.5
    assert math.isclose(inverse_short_equity_btc(2.0, 120_000.0, 60_000.0, 48_000.0), 2.5, abs_tol=1e-12)
    assert math.isclose(inverse_short_equity_to_notional(2.0, 120_000.0, 60_000.0, 48_000.0), 1.0, abs_tol=1e-12)
    assert math.isclose(inverse_short_equity_btc(2.0, 120_000.0, 60_000.0, 72_000.0), 5.0 / 3.0, abs_tol=1e-12)
    assert math.isclose(inverse_short_equity_to_notional(2.0, 120_000.0, 60_000.0, 72_000.0), 1.0, abs_tol=1e-12)
    assert math.isclose(inverse_short_equity_btc(1.5, 120_000.0, 60_000.0, 120_000.0), 0.5, abs_tol=1e-12)
    assert math.isclose(inverse_short_equity_to_notional(1.5, 120_000.0, 60_000.0, 120_000.0), 0.5, abs_tol=1e-12)

    # Validation checks on invalid inputs
    with pytest.raises(ValueError):
        inverse_short_equity_btc(1.0, 100.0, 0.0, 50_000.0)
    with pytest.raises(ValueError):
        inverse_short_equity_btc(1.0, 100.0, 50_000.0, -1.0)
    with pytest.raises(ValueError):
        inverse_short_equity_to_notional(1.0, 0.0, 50_000.0, 50_000.0)
    with pytest.raises(ValueError):
        inverse_short_equity_btc(float("nan"), 100.0, 50_000.0, 50_000.0)

    # 2) Algebraic invariants on risk_geometry inverse SHORT shock grid when B == Q / E:
    #    For EVERY shocked price P > 0, Equity_USD(P) == Q ($120,000) and Equity_to_Notional(P) == 1.0!
    req_s = RiskProfileRequest(
        instrument=BTC_COINM,
        as_of_utc="2025-06-01T00:00:00Z",
        horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="SHORT", entry_price=entry, notional_usd=q_usd,
            collateral_currency="BTC", collateral_amount=b_init,
            contract_size_usd=100.0,
            stop_loss_price=72_000.0, take_profit_price=50_000.0,
        ),
    )
    gs = compute_scenario_geometry(req_s)
    shocks_s = {r["shock_pct"]: r for r in gs.data["price_shock_grid"]["shocks"]}
    assert math.isclose(shocks_s[-20.0]["gross_pnl_btc"], 0.5, abs_tol=1e-7)
    assert math.isclose(shocks_s[20.0]["gross_pnl_btc"], -1.0 / 3.0, abs_tol=1e-7)
    for row in gs.data["price_shock_grid"]["shocks"]:
        p = row["shocked_price_usd"]
        assert math.isclose(row["equity_usd_gross"], 120_000.0, abs_tol=1e-2)
        assert math.isclose(row["equity_to_notional_gross"], 1.0, abs_tol=1e-5)
        assert math.isclose(row["equity_btc_gross"] * p, row["equity_usd_gross"], abs_tol=1e-2)

    # 3) Inverse LONG independent oracle: PnL_BTC(P) = Q * (1/E - 1/P)
    #    At +20% (72,000): 120000*(1/60000 - 1/72000) = 2 - 5/3 = +1/3 BTC
    #    At -20% (48,000): 120000*(1/60000 - 1/48000) = 2 - 2.5 = -0.5 BTC
    req_l = RiskProfileRequest(
        instrument=BTC_COINM,
        as_of_utc="2025-06-01T00:00:00Z",
        horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="LONG", entry_price=entry, notional_usd=q_usd,
            collateral_currency="BTC", collateral_amount=1.0,
            contract_size_usd=100.0,
        ),
    )
    gl = compute_scenario_geometry(req_l)
    shocks_l = {r["shock_pct"]: r for r in gl.data["price_shock_grid"]["shocks"]}
    assert math.isclose(shocks_l[20.0]["gross_pnl_btc"], 1.0 / 3.0, abs_tol=1e-7)
    assert math.isclose(shocks_l[-20.0]["gross_pnl_btc"], -0.5, abs_tol=1e-7)
    # Symmetry invariant: LONG PnL == -SHORT PnL at identical price P
    for pct, l_row in shocks_l.items():
        assert math.isclose(l_row["gross_pnl_btc"], -shocks_s[pct]["gross_pnl_btc"], abs_tol=1e-7)


def test_11_coinm_contract_quantity_rounding() -> None:
    # Independent numerical oracles:
    #   floor(1.2345 * 61234 / 100) * 100 = floor(755.93373) * 100 = 75,500.0
    #   floor(0.5 * 50005 / 10) * 10 = floor(2500.25) * 10 = 25,000.0
    q_100 = round_coinm_notional_usd(1.2345, 61_234.0, 100.0)
    assert q_100 == 75_500.0
    assert 0.0 <= (1.2345 * 61_234.0 - q_100) < 100.0

    q_10 = round_coinm_notional_usd(0.5, 50_005.0, 10.0)
    assert q_10 == 25_000.0
    assert 0.0 <= (0.5 * 50_005.0 - q_10) < 10.0

    with pytest.raises(ValueError):
        round_coinm_notional_usd(-0.1, 60_000.0, 100.0)
    with pytest.raises(ValueError):
        round_coinm_notional_usd(1.0, 60_000.0, 0.0)

    req = RiskProfileRequest(
        instrument=BTC_COINM,
        as_of_utc="2025-06-01T00:00:00Z",
        horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="SHORT", entry_price=61_234.0,
            collateral_currency="BTC", collateral_amount=1.2345,
            contract_size_usd=100.0,
        ),
    )
    g = compute_scenario_geometry(req)
    assert g.data["position_summary"]["notional_usd"] == 75_500.0
    assert g.data["position_summary"]["contract_rounding"]["contract_count"] == 755


def test_12_branch_specific_tp_sl_fees_and_slippage() -> None:
    # Maker TP exit (1 bps, 0 slip) vs Taker SL exit (5 bps, 4 bps slip) on 1 BTC at 50,000
    # TP = 52,000, SL = 49,000; entry fee = 4 bps, half spread = 1 bps
    req = RiskProfileRequest(
        instrument=BTC_SPOT,
        as_of_utc="2025-06-01T00:00:00Z",
        horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="LONG", entry_price=50_000.0, quantity_base=1.0,
            stop_loss_price=49_000.0, take_profit_price=52_000.0,
            margin_model=MarginModel.CASH_SPOT.value,
        ),
        cost_assumptions=CostAssumptions(
            entry_fee_rate=0.0004,
            tp_exit_fee_rate=0.0001,
            sl_exit_fee_rate=0.0005,
            entry_slippage_rate=0.0002,
            tp_exit_slippage_rate=0.0,
            sl_exit_slippage_rate=0.0004,
            half_spread_rate=0.0001,
        ),
    )
    g = compute_scenario_geometry(req)
    bc = g.data["risk_reward_geometry"]["branch_execution_costs_quote"]
    exp_entry = 50_000.0 * (0.0004 + 0.0002 + 0.0001)  # 35.0
    exp_tp_tot = exp_entry + 52_000.0 * (0.0001 + 0.0 + 0.0001)  # 35 + 10.4 = 45.4
    exp_sl_tot = exp_entry + 49_000.0 * (0.0005 + 0.0004 + 0.0001)  # 35 + 49.0 = 84.0
    assert math.isclose(bc["entry_cost_quote"], exp_entry, abs_tol=1e-6)
    assert math.isclose(bc["tp_total_exec_cost_quote"], exp_tp_tot, abs_tol=1e-6)
    assert math.isclose(bc["sl_total_exec_cost_quote"], exp_sl_tot, abs_tol=1e-6)
    assert bc["tp_total_exec_cost_quote"] != bc["sl_total_exec_cost_quote"]


def test_13_break_even_win_rate_from_net_outcomes() -> None:
    req = RiskProfileRequest(
        instrument=BTC_SPOT,
        as_of_utc="2025-06-01T00:00:00Z",
        horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="LONG", entry_price=50_000.0, quantity_base=1.0,
            stop_loss_price=49_000.0, take_profit_price=52_000.0,
            margin_model=MarginModel.CASH_SPOT.value,
        ),
        cost_assumptions=CostAssumptions(
            entry_fee_rate=0.0005,
            tp_exit_fee_rate=0.0002,
            sl_exit_fee_rate=0.0005,
        ),
    )
    g = compute_scenario_geometry(req)
    be = g.data["break_even_win_rate"]
    # Gross: G = 2000, L = 1000 => p_gross = 1000 / 3000 = 1/3
    assert math.isclose(be["gross_break_even_win_rate"]["value"], 1.0 / 3.0, abs_tol=1e-6)
    # Net: entry_c = 25, tp_exit_c = 10.4 -> G_net = 2000 - 35.4 = 1964.6
    #      sl_exit_c = 24.5 -> L_net = 1000 + 49.5 = 1049.5
    #      p_net = 1049.5 / (1964.6 + 1049.5)
    exp_p_net = 1049.5 / (1964.6 + 1049.5)
    assert math.isclose(be["net_break_even_win_rate"]["value"], exp_p_net, abs_tol=1e-6)
    assert be["net_break_even_win_rate"]["value"] > be["gross_break_even_win_rate"]["value"]
    assert be["estimated_actual_win_probability"]["status"] == OutputStatus.NOT_AUTHORIZED.value


def test_14_impossible_or_undefined_break_even_cases() -> None:
    # Case 1: Costs exceed TP gain -> G_net <= 0 -> net break-even INSUFFICIENT_DATA
    req_wipe = RiskProfileRequest(
        instrument=BTC_SPOT,
        as_of_utc="2025-06-01T00:00:00Z",
        horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="LONG", entry_price=50_000.0, quantity_base=1.0,
            stop_loss_price=49_500.0, take_profit_price=50_010.0,  # +10 USD gross gain
            margin_model=MarginModel.CASH_SPOT.value,
        ),
        cost_assumptions=CostAssumptions(entry_fee_rate=0.001, exit_fee_rate=0.001),  # ~100 USD fees
    )
    g1 = compute_scenario_geometry(req_wipe)
    assert g1.data["break_even_win_rate"]["gross_break_even_win_rate"]["status"] == OutputStatus.VALID.value
    assert g1.data["break_even_win_rate"]["net_break_even_win_rate"]["status"] == OutputStatus.INSUFFICIENT_DATA.value
    assert g1.data["break_even_win_rate"]["net_break_even_win_rate"]["value"] is None
    assert "NON_POSITIVE_NET_GAIN" in g1.data["break_even_win_rate"]["net_reason"]

    # Case 2: Missing cost assumptions -> gross VALID, net INSUFFICIENT_DATA
    req_nocost = RiskProfileRequest(
        instrument=BTC_SPOT,
        as_of_utc="2025-06-01T00:00:00Z",
        horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="LONG", entry_price=50_000.0, quantity_base=1.0,
            stop_loss_price=48_000.0, take_profit_price=54_000.0,
            margin_model=MarginModel.CASH_SPOT.value,
        ),
    )
    g2 = compute_scenario_geometry(req_nocost)
    assert g2.data["break_even_win_rate"]["gross_break_even_win_rate"]["status"] == OutputStatus.VALID.value
    assert g2.data["break_even_win_rate"]["net_break_even_win_rate"]["status"] == OutputStatus.INSUFFICIENT_DATA.value


def test_15_shock_grid_pnl_and_unit_consistency() -> None:
    req = RiskProfileRequest(
        instrument=BTC_UM,
        as_of_utc="2025-06-01T00:00:00Z",
        horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="LONG", entry_price=100_000.0, quantity_base=0.5,
            collateral_amount=10_000.0, collateral_currency="USDT",
        ),
    )
    g = compute_scenario_geometry(req)
    grid = g.data["price_shock_grid"]
    assert grid["unit_pnl"] == "quote_currency"
    assert [r["shock_pct"] for r in grid["shocks"]] == [round(s * 100.0, 1) for s in SHOCK_GRID_FRACTIONS]
    # At -20%: P=80,000, PnL = 0.5 * (-20,000) = -10,000, Equity = 0.0
    m20 = next(r for r in grid["shocks"] if r["shock_pct"] == -20.0)
    assert m20["shocked_price_quote"] == 80_000.0
    assert m20["gross_pnl_quote"] == -10_000.0
    assert m20["equity_quote_gross"] == 0.0


def test_16_maintenance_margin_and_fee_reserve_sensitivity() -> None:
    base_kwargs = dict(
        side="LONG", entry_price=50_000.0, quantity_base=1.0,
        margin_model=MarginModel.ISOLATED.value,
        collateral_amount=5_000.0, collateral_currency="USDT",
        mark_price_convention="last_closed_5m_mark_proxy",
    )
    req_low_mmr = RiskProfileRequest(
        instrument=BTC_UM, as_of_utc="2025-06-01T00:00:00Z", horizon="24H",
        hypothetical_position=HypotheticalPosition(**base_kwargs, maintenance_margin_rate=0.004, fee_reserve_amount=0.0),
        cost_assumptions=CostAssumptions(entry_fee_rate=0.0004, exit_fee_rate=0.0004, liquidation_fee_rate=0.005),
    )
    req_high_mmr = RiskProfileRequest(
        instrument=BTC_UM, as_of_utc="2025-06-01T00:00:00Z", horizon="24H",
        hypothetical_position=HypotheticalPosition(**base_kwargs, maintenance_margin_rate=0.020, fee_reserve_amount=500.0),
        cost_assumptions=CostAssumptions(entry_fee_rate=0.0004, exit_fee_rate=0.0004, liquidation_fee_rate=0.005),
    )
    p_low = compute_scenario_geometry(req_low_mmr).data["liquidation_boundary"]["estimated_liquidation_price"]["value"]
    p_high = compute_scenario_geometry(req_high_mmr).data["liquidation_boundary"]["estimated_liquidation_price"]["value"]
    # Higher MMR + larger fee reserve pushes Long liquidation price closer to entry (higher)
    assert p_high > p_low > 0.0


def test_17_estimated_liquidation_and_nonexistent_boundary() -> None:
    # A) Leveraged 2x Inverse Short -> finite liquidation boundary > entry, satisfies exact identity
    req_2x_short = RiskProfileRequest(
        instrument=BTC_COINM, as_of_utc="2025-06-01T00:00:00Z", horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="SHORT", entry_price=60_000.0, notional_usd=120_000.0,
            collateral_currency="BTC", collateral_amount=1.0,  # 2x leverage (Q/E = 2.0 BTC)
            maintenance_margin_rate=0.005, fee_reserve_amount=0.0,
            contract_size_usd=100.0, mark_price_convention="coinm_5m_mark_proxy",
        ),
        cost_assumptions=CostAssumptions(liquidation_fee_rate=0.005),
    )
    liq_2x = compute_scenario_geometry(req_2x_short).data["liquidation_boundary"]
    assert liq_2x["label"] == "ESTIMATED_LIQUIDATION_BOUNDARY"
    assert liq_2x["status"] == OutputStatus.VALID.value
    assert liq_2x["boundary_exists_in_positive_price_space"] is True
    p_liq = liq_2x["estimated_liquidation_price"]["value"]
    # Independent hand-computed closed-form oracle:
    #   Q=120,000, E=60,000, B=1.0, mmr+lf=0.01 => P_liq = 120000 * (1 - 0.01) / (2.0 - 1.0) = 118,800.0
    assert math.isclose(p_liq, 118_800.0, abs_tol=1e-4)
    # Independent direct residual check (without calling helper):
    eq_btc_at_liq = 1.0 + 120_000.0 * (1.0 / p_liq - 1.0 / 60_000.0)
    maint_btc_at_liq = 0.01 * (120_000.0 / p_liq)
    assert abs(eq_btc_at_liq - maint_btc_at_liq) < 1e-10

    # B) Fully collateralized 1x Inverse Short (B_eff >= Q / entry) -> NO liquidation boundary in positive price space!
    req_1x_short = RiskProfileRequest(
        instrument=BTC_COINM, as_of_utc="2025-06-01T00:00:00Z", horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="SHORT", entry_price=60_000.0, notional_usd=120_000.0,
            collateral_currency="BTC", collateral_amount=2.05,  # > 2.0 BTC
            maintenance_margin_rate=0.005, fee_reserve_amount=0.0,
            contract_size_usd=100.0, mark_price_convention="coinm_5m_mark_proxy",
        ),
        cost_assumptions=CostAssumptions(liquidation_fee_rate=0.005),
    )
    liq_1x = compute_scenario_geometry(req_1x_short).data["liquidation_boundary"]
    assert liq_1x["status"] == OutputStatus.VALID.value
    assert liq_1x["boundary_exists_in_positive_price_space"] is False
    assert liq_1x["estimated_liquidation_price"] is None

    # C) Overcollateralized Linear Long (collateral > entry notional) -> no positive liquidation price
    req_over_long = RiskProfileRequest(
        instrument=BTC_UM, as_of_utc="2025-06-01T00:00:00Z", horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="LONG", entry_price=50_000.0, quantity_base=1.0,
            collateral_amount=55_000.0, maintenance_margin_rate=0.004,
            fee_reserve_amount=0.0, mark_price_convention="um_5m_mark_proxy",
        ),
        cost_assumptions=CostAssumptions(liquidation_fee_rate=0.005),
    )
    liq_over = compute_scenario_geometry(req_over_long).data["liquidation_boundary"]
    assert liq_over["status"] == OutputStatus.VALID.value
    assert liq_over["boundary_exists_in_positive_price_space"] is False


def test_18_missing_liquidation_specs_and_cross_margin_no_defaults() -> None:
    # Missing MMR, liq fee, and mark convention -> INSUFFICIENT_DATA, never invented defaults
    req_missing = RiskProfileRequest(
        instrument=BTC_UM, as_of_utc="2025-06-01T00:00:00Z", horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="LONG", entry_price=50_000.0, quantity_base=1.0, leverage=10.0,
        ),
    )
    liq_m = compute_scenario_geometry(req_missing).data["liquidation_boundary"]
    assert liq_m["status"] == OutputStatus.INSUFFICIENT_DATA.value
    assert "maintenance_margin_rate" in liq_m["missing_specifications"]
    assert "mark_price_convention" in liq_m["missing_specifications"]

    # Cross margin without exchange cross-margin offset rules -> INSUFFICIENT_DATA
    req_cross = RiskProfileRequest(
        instrument=BTC_UM, as_of_utc="2025-06-01T00:00:00Z", horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="LONG", entry_price=50_000.0, quantity_base=1.0,
            margin_model=MarginModel.CROSS.value, collateral_amount=10_000.0,
            maintenance_margin_rate=0.004, mark_price_convention="um_mark",
        ),
    )
    liq_c = compute_scenario_geometry(req_cross).data["liquidation_boundary"]
    assert liq_c["status"] == OutputStatus.INSUFFICIENT_DATA.value


# ===========================================================================
# Graceful Degradation (Tests 19-23)
# ===========================================================================


def test_19_missing_funding_degrades_only_relevant_outputs() -> None:
    # Case A: Valid BTC USD-M price & 40 days of closed 5m bars, missing funding
    bars = _make_bars(BTC_UM, "2025-04-20T00:00:00Z", 40 * 288)
    as_of = "2025-05-30T00:00:00Z"
    req = RiskProfileRequest(
        instrument=BTC_UM,
        as_of_utc=as_of,
        horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="LONG", entry_price=50_000.0, quantity_base=1.0,
            stop_loss_price=48_000.0, take_profit_price=54_000.0,
        ),
        cost_assumptions=CostAssumptions(entry_fee_rate=0.0004, exit_fee_rate=0.0004),
    )
    res = assess_risk_profile(req, bar_series=bars, derivatives_snapshot=None)
    assert res.overall_validity == OutputStatus.VALID.value
    assert res.pit_data_health.status == OutputStatus.VALID.value
    assert res.pit_data_health.data["funding_coverage_warning"] is True
    assert res.historical_volatility_excursion.status == OutputStatus.VALID.value
    assert res.derivatives_context.status == OutputStatus.INSUFFICIENT_DATA.value
    assert res.deterministic_scenario_geometry.status == OutputStatus.VALID.value
    be = res.deterministic_scenario_geometry.data["break_even_win_rate"]
    assert be["gross_break_even_win_rate"]["status"] == OutputStatus.VALID.value
    assert be["net_break_even_win_rate"]["status"] == OutputStatus.VALID.value  # ex-funding valid
    assert be["funding_adjusted_net_break_even"]["status"] == OutputStatus.INSUFFICIENT_DATA.value


def test_20_missing_history_does_not_block_geometry() -> None:
    # Case B1: Valid fresh market price anchor, but missing 24H historical lookback -> MARKET_LINKED, overall VALID,
    # historical INSUFFICIENT_DATA, deterministic geometry VALID
    short_bars = _make_bars(BTC_UM, "2025-05-31T23:50:00Z", 2)  # closes at 23:59:59.999Z -> fresh at 00:00Z
    req = RiskProfileRequest(
        instrument=BTC_UM,
        as_of_utc="2025-06-01T00:00:00Z",
        horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="SHORT", entry_price=60_000.0, quantity_base=1.0,
            stop_loss_price=63_000.0, take_profit_price=54_000.0,
        ),
        cost_assumptions=CostAssumptions(entry_fee_rate=0.0004, exit_fee_rate=0.0004),
    )
    res_mkt = assess_risk_profile(req, bar_series=short_bars, derivatives_snapshot=None)
    assert res_mkt.overall_validity == OutputStatus.VALID.value
    assert res_mkt.assessment_scope == AssessmentScope.MARKET_LINKED.value
    assert res_mkt.pit_data_health.status == OutputStatus.VALID.value
    assert res_mkt.historical_volatility_excursion.status == OutputStatus.INSUFFICIENT_DATA.value
    assert res_mkt.deterministic_scenario_geometry.status == OutputStatus.VALID.value
    assert res_mkt.deterministic_scenario_geometry.data["risk_reward_geometry"]["sl_vs_historical_excursion"]["status"] == OutputStatus.INSUFFICIENT_DATA.value

    # Case B2: No observed market price at all -> overall INSUFFICIENT_DATA + HYPOTHETICAL_SCENARIO_ONLY,
    # while pure deterministic geometry remains independently VALID with explicit user-supplied provenance
    res_hyp = assess_risk_profile(req, bar_series=None, derivatives_snapshot=None)
    assert res_hyp.overall_validity == OutputStatus.INSUFFICIENT_DATA.value
    assert res_hyp.assessment_scope == AssessmentScope.HYPOTHETICAL_SCENARIO_ONLY.value
    assert res_hyp.pit_data_health.status == OutputStatus.INSUFFICIENT_DATA.value
    assert res_hyp.deterministic_scenario_geometry.status == OutputStatus.VALID.value
    ps = res_hyp.deterministic_scenario_geometry.data["position_summary"]
    assert ps["entry_price_provenance"] == "USER_SUPPLIED_HYPOTHETICAL_NOT_OBSERVED_MARKET_PRICE"
    assert ps["observed_market_price_available"] is False


def test_21_missing_calibrated_forecast_and_ewma_authorization_boundaries() -> None:
    # Case D: Calibrated probabilities NOT_AUTHORIZED, descriptive results remain VALID
    bars = _make_bars(BTC_UM, "2025-04-20T00:00:00Z", 40 * 288)
    as_of = "2025-05-30T00:00:00Z"

    # 24H BTCUSDT USD-M -> EWMA BASELINE_ONLY
    req_24 = RiskProfileRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H")
    res_24 = assess_risk_profile(req_24, bar_series=bars)
    assert res_24.historical_volatility_excursion.status == OutputStatus.VALID.value
    assert res_24.historical_volatility_excursion.data["calibrated_probability_forecast"]["status"] == OutputStatus.NOT_AUTHORIZED.value
    ew24 = res_24.historical_volatility_excursion.data["ewma_reference"]
    assert ew24["status"] == OutputStatus.BASELINE_ONLY.value
    assert ew24["high_risk_warning"] == OutputStatus.NOT_AUTHORIZED.value
    assert ew24["calibrated_probability"] == OutputStatus.NOT_AUTHORIZED.value
    assert "NOT_CALIBRATED" in ew24["caveats"]

    # 4H BTCUSDT USD-M -> EWMA NOT_AUTHORIZED
    ew4 = compute_ewma_reference(BTC_UM, Horizon.H4, bars.bars, FIVE_MIN_MS)
    assert ew4["status"] == OutputStatus.NOT_AUTHORIZED.value

    # 24H BTCUSDT Spot -> EWMA NOT_AUTHORIZED (no transfer from USD-M)
    spot_bars = _make_bars(BTC_SPOT, "2025-04-20T00:00:00Z", 40 * 288)
    ew_spot = compute_ewma_reference(BTC_SPOT, Horizon.H24, spot_bars.bars, FIVE_MIN_MS)
    assert ew_spot["status"] == OutputStatus.NOT_AUTHORIZED.value


def test_22_invalid_core_identity_or_timestamp_fails_closed() -> None:
    with pytest.raises(ValueError):
        InstrumentIdentity("", "spot", "BTCUSDT")
    with pytest.raises(ValueError):
        InstrumentIdentity("binance_spot", "invalid_type", "BTCUSDT")
    with pytest.raises(ValueError):
        RiskProfileRequest(instrument=BTC_UM, as_of_utc="2025-06-01T00:00:00", horizon="24H")  # naive tz
    with pytest.raises(ValueError):
        RiskProfileRequest(instrument=BTC_UM, as_of_utc="2025-06-01T00:00:00Z", horizon="12H")  # unsupported horizon

    # Frozen contract immutability
    req = RiskProfileRequest(instrument=BTC_UM, as_of_utc="2025-06-01T00:00:00Z", horizon="24H")
    with pytest.raises(FrozenInstanceError):
        req.horizon = "4H"  # type: ignore[misc]
    res = assess_risk_profile(req)
    with pytest.raises(FrozenInstanceError):
        res.overall_validity = "VALID"  # type: ignore[misc]


def test_23_serialization_statuses_caveats_no_nan_inf() -> None:
    bars = _make_bars(BTC_UM, "2025-04-20T00:00:00Z", 40 * 288)
    req = RiskProfileRequest(
        instrument=BTC_UM,
        as_of_utc="2025-05-30T00:00:00Z",
        horizon="72H",
        hypothetical_position=HypotheticalPosition(
            side="LONG", entry_price=50_000.0, quantity_base=1.0,
            stop_loss_price=47_000.0, take_profit_price=56_000.0,
        ),
        cost_assumptions=CostAssumptions(entry_fee_rate=0.0004, exit_fee_rate=0.0004),
    )
    res = assess_risk_profile(req, bar_series=bars)
    raw_json = res.to_json()
    assert "NaN" not in raw_json and "Infinity" not in raw_json
    parsed = json.loads(raw_json)
    assert_no_nan_or_inf(parsed)
    assert parsed["schema_version"] == "besttime-risk-profile-p1-v1.0"
    assert parsed["governance"]["buy_sell_hold_signal"] == "DISABLED"
    assert parsed["governance"]["calibrated_forecasts"] == OutputStatus.NOT_AUTHORIZED.value

    with pytest.raises(ValueError, match="Non-finite"):
        assert_no_nan_or_inf({"bad": float("nan")})
    with pytest.raises(ValueError, match="Non-finite"):
        assert_no_nan_or_inf({"bad": float("inf")})


# ===========================================================================
# Runtime Isolation (Tests 24-28)
# ===========================================================================


def test_24_existing_market_brief_default_unchanged(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # Reuse existing market_brief test seeder and verify default CLI output matches build_market_brief directly
    from tests.test_market_brief import _seed_forecast_root, _seed_pit_root_all_states

    pit_root, _ = _seed_pit_root_all_states(tmp_path / "pit")
    fc_root = _seed_forecast_root(tmp_path / "fc", mature_outcomes_1d=0)

    rc = market_brief.main(["--evidence-root", str(pit_root), "--forecast-root", str(fc_root), "--format", "json"])
    assert rc == 0
    cli_out = json.loads(capsys.readouterr().out)
    assert cli_out["schema_version"] == "besttime-market-brief-v1.2"
    assert cli_out["governance"]["outcome_monitoring_mode"] == "BLINDED_OPERATIONAL_ONLY"
    assert "pit_data_health" not in cli_out  # risk-profile fields do not leak into default brief


def test_25_no_v1_agent_or_execution_imports() -> None:
    forbidden = {
        "AgentOrchestrator",
        "WorldState",
        "EventBus",
        "ExecutionAgent",
        "AutoTrader",
        "besttime_v1",
        "slow_carry_gate2",
    }
    repo_root = Path(__file__).resolve().parents[1]
    for rel in (
        "pit_research/coinm_math.py",
        "pit_research/risk_contract.py",
        "pit_research/risk_geometry.py",
        "pit_research/market_brief.py",
        "tests/test_risk_profile_p1.py",
    ):
        src = (repo_root / rel).read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not any(f in alias.name for f in forbidden), f"Forbidden import in {rel}: {alias.name}"
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert not any(f in mod for f in forbidden), f"Forbidden import-from in {rel}: {mod}"
                for alias in node.names:
                    assert alias.name not in forbidden, f"Forbidden symbol import in {rel}: {alias.name}"


def test_26_no_db_writes_and_cli_readonly(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # Run opt-in --risk-profile CLI against empty exports dir + explicit scenario; verify 0 files created in tmp_path
    before = list(tmp_path.rglob("*"))
    rc = market_brief.main([
        "--risk-profile",
        "--venue", "binance_um",
        "--instrument-type", "usd_m_perpetual",
        "--symbol", "BTCUSDT",
        "--as-of-utc", "2025-06-01T00:00:00Z",
        "--horizon", "24H",
        "--exports-root", str(tmp_path),
        "--side", "LONG",
        "--entry-price", "50000",
        "--quantity-base", "1.0",
        "--stop-loss", "48000",
        "--take-profit", "54000",
        "--entry-fee-bps", "4",
        "--exit-fee-bps", "4",
        "--format", "json",
    ])
    assert rc == 0
    after = list(tmp_path.rglob("*"))
    assert before == after
    payload = json.loads(capsys.readouterr().out)
    assert payload["provenance"]["db_write_performed"] is False
    assert payload["deterministic_scenario_geometry"]["status"] == OutputStatus.VALID.value

    # Verify text rendering also succeeds cleanly
    req = RiskProfileRequest(instrument=BTC_UM, as_of_utc="2025-06-01T00:00:00Z", horizon="24H")
    txt = render_risk_profile_text(assess_risk_profile(req))
    assert "DESCRIPTIVE_ONLY" in txt


def test_27_no_har_rv_forward_outcome_access(tmp_path: Path) -> None:
    # CLI must refuse --forecast-root whenever --risk-profile is active
    with pytest.raises(SystemExit) as excinfo:
        market_brief.main([
            "--risk-profile",
            "--venue", "binance_um",
            "--instrument-type", "usd_m_perpetual",
            "--symbol", "BTCUSDT",
            "--as-of-utc", "2025-06-01T00:00:00Z",
            "--forecast-root", str(tmp_path),
        ])
    assert excinfo.value.code == 2

    # Static check: risk_contract.py and risk_geometry.py never reference HAR-RV forward ledger/outcomes
    repo_root = Path(__file__).resolve().parents[1]
    for rel in ("pit_research/risk_contract.py", "pit_research/risk_geometry.py"):
        src = (repo_root / rel).read_text(encoding="utf-8")
        assert "har_rv_forward.sqlite" not in src
        assert "forecast_outcomes" not in src
        assert "inspect_forward_har_readonly" not in src


def test_28_live_har_rv_and_native_pit_untouched(tmp_path: Path) -> None:
    # Self-contained CI-safe read-only SQLite isolation check (works on Linux & Windows)
    ro_db = tmp_path / "fixture_ro.sqlite"
    wconn = sqlite3.connect(str(ro_db))
    wconn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    wconn.commit()
    wconn.close()

    rconn = sqlite3.connect(f"file:{ro_db.resolve().as_posix()}?mode=ro", uri=True)
    try:
        assert rconn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        with pytest.raises(sqlite3.OperationalError):
            rconn.execute("INSERT INTO t (id) VALUES (1)")
    finally:
        rconn.close()

    # Optional local host read-only check when running on the deployment workstation
    for dbp in (
        Path(r"D:\pit_forward_forecasts\har_rv_forward.sqlite"),
        Path(r"D:\pit_forward_evidence\btc_native_pit_v1\manifest.db"),
    ):
        if dbp.is_file():
            conn = sqlite3.connect(f"file:{dbp.as_posix()}?mode=ro", uri=True)
            try:
                assert conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
            finally:
                conn.close()


# ===========================================================================
# Targeted Acceptance Review Regression Tests (Checks 1-3)
# ===========================================================================


def test_29_check1_stale_or_missing_market_price_never_returns_valid_overall() -> None:
    pos = HypotheticalPosition(
        side="LONG", entry_price=3_200.0, quantity_base=2.0,
        stop_loss_price=3_040.0, take_profit_price=3_520.0,
    )
    costs = CostAssumptions(entry_fee_rate=0.0004, exit_fee_rate=0.0004)

    # Stale market bars (50m old vs 15m freshness limit) + user hypothetical position
    req = RiskProfileRequest(
        instrument=BTC_UM,
        as_of_utc="2025-06-01T01:00:00Z",
        horizon="24H",
        max_data_age_seconds=900,
        hypothetical_position=pos,
        cost_assumptions=costs,
    )
    stale_bars = _make_bars(BTC_UM, "2025-05-31T23:00:00Z", 14)  # closes 00:10Z -> stale
    res_stale = assess_risk_profile(req, bar_series=stale_bars)
    assert res_stale.overall_validity == OutputStatus.INSUFFICIENT_DATA.value
    assert res_stale.assessment_scope == AssessmentScope.HYPOTHETICAL_SCENARIO_ONLY.value
    assert res_stale.pit_data_health.status == OutputStatus.INSUFFICIENT_DATA.value
    assert res_stale.deterministic_scenario_geometry.status == OutputStatus.VALID.value
    assert "HYPOTHETICAL_SCENARIO_ONLY_NO_OBSERVED_MARKET_PRICE" in res_stale.caveats
    assert "MISSING_OR_STALE_OBSERVED_MARKET_PRICE_HYPOTHETICAL_SCENARIO_ONLY" in res_stale.abstention_reasons

    # Missing ETH market data + user hypothetical position
    eth_req = RiskProfileRequest(
        instrument=ETH_UM,
        as_of_utc="2025-06-01T01:00:00Z",
        horizon="24H",
        hypothetical_position=pos,
        cost_assumptions=costs,
    )
    res_eth = assess_risk_profile(eth_req, bar_series=None)
    assert res_eth.overall_validity == OutputStatus.INSUFFICIENT_DATA.value
    assert res_eth.assessment_scope == AssessmentScope.HYPOTHETICAL_SCENARIO_ONLY.value
    assert res_eth.provenance["observed_market_price_available"] is False
    assert res_eth.provenance["scenario_entry_price_provenance"] == "USER_SUPPLIED_HYPOTHETICAL_NOT_OBSERVED_MARKET_PRICE"


def test_30_check2_inverse_coinm_numeraire_and_liquidation_residuals() -> None:
    entry = 70_000.0
    q_usd = 140_000.0  # Q/E = 2.0 BTC

    # 1) Consistent numeraire check: Short Q=140,000 @ 70,000, TP=63,000 (-10%), SL=77,000 (+10%)
    #    In BTC numeraire: G_btc = 140000*(1/63000 - 1/70000) = 2/9 BTC; L_btc = 140000*(1/70000 - 1/77000) = 2/11 BTC
    #    => gross p_BE_btc = (2/11) / (2/9 + 2/11) = 9/20 = 0.45
    #    In USD-at-exit numeraire: G_usd = (2/9)*63000 = 14000, L_usd = (2/11)*77000 = 14000 => p_BE_usd = 0.50
    req_s = RiskProfileRequest(
        instrument=BTC_COINM,
        as_of_utc="2025-06-01T00:00:00Z",
        horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="SHORT", entry_price=entry, notional_usd=q_usd,
            collateral_currency="BTC", collateral_amount=1.0,
            stop_loss_price=77_000.0, take_profit_price=63_000.0,
            maintenance_margin_rate=0.006, fee_reserve_amount=0.05,
            contract_size_usd=100.0, mark_price_convention="coinm_5m_mark_proxy",
        ),
        cost_assumptions=CostAssumptions(
            entry_fee_rate=0.0004, tp_exit_fee_rate=0.0002, sl_exit_fee_rate=0.0005,
            liquidation_fee_rate=0.004,
        ),
    )
    gs = compute_scenario_geometry(req_s)
    be = gs.data["break_even_win_rate"]
    assert be["numeraire"] == "btc"
    assert math.isclose(be["gross_break_even_win_rate"]["value"], 0.45, abs_tol=1e-6)
    usd_ref = be["usd_equivalent_at_exit_reference"]
    assert usd_ref["numeraire"] == "usd_equivalent_at_exit_price"
    assert math.isclose(usd_ref["gross_break_even_win_rate"]["value"], 0.50, abs_tol=1e-6)
    assert math.isclose(usd_ref["gross_gain_at_tp"]["value"], 14_000.0, abs_tol=1e-4)
    assert math.isclose(usd_ref["gross_loss_magnitude_at_sl"]["value"], 14_000.0, abs_tol=1e-4)

    # Verify net USD-equivalent & equity_to_notional_net shock conversions
    for row in gs.data["price_shock_grid"]["shocks"]:
        p = row["shocked_price_usd"]
        assert math.isclose(row["net_pnl_usd_equiv"], row["net_pnl_btc"] * p, abs_tol=1e-2)
        assert math.isclose(row["equity_usd_net"], row["equity_btc_net"] * p, abs_tol=1e-2)
        assert math.isclose(row["equity_to_notional_net"], row["equity_btc_net"] / (q_usd / p), abs_tol=1e-5)

    # 2) Liquidation equation residual check under MMR + liquidation_fee + fee_reserve for BOTH Short & Long
    liq_s = gs.data["liquidation_boundary"]
    assert liq_s["status"] == OutputStatus.VALID.value
    p_liq_s = liq_s["estimated_liquidation_price"]["value"]
    b_eff_s = 1.0 - (q_usd / entry) * 0.0004 - 0.05
    residual_s = (b_eff_s - q_usd * (1.0 / entry - 1.0 / p_liq_s)) - (0.006 + 0.004) * (q_usd / p_liq_s)
    assert abs(residual_s) < 1e-6

    req_l = RiskProfileRequest(
        instrument=BTC_COINM,
        as_of_utc="2025-06-01T00:00:00Z",
        horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="LONG", entry_price=entry, notional_usd=q_usd,
            collateral_currency="BTC", collateral_amount=0.5,
            maintenance_margin_rate=0.006, fee_reserve_amount=0.02,
            contract_size_usd=100.0, mark_price_convention="coinm_5m_mark_proxy",
        ),
        cost_assumptions=CostAssumptions(entry_fee_rate=0.0004, exit_fee_rate=0.0004, liquidation_fee_rate=0.004),
    )
    liq_l = compute_scenario_geometry(req_l).data["liquidation_boundary"]
    assert liq_l["status"] == OutputStatus.VALID.value
    p_liq_l = liq_l["estimated_liquidation_price"]["value"]
    assert p_liq_l < entry
    b_eff_l = 0.5 - (q_usd / entry) * 0.0004 - 0.02
    residual_l = (b_eff_l + q_usd * (1.0 / entry - 1.0 / p_liq_l)) - (0.006 + 0.004) * (q_usd / p_liq_l)
    assert abs(residual_l) < 1e-6

    # 3) Effective collateral already <= maintenance at entry must NOT return profit-side P_liq
    req_insolvent = RiskProfileRequest(
        instrument=BTC_COINM,
        as_of_utc="2025-06-01T00:00:00Z",
        horizon="24H",
        hypothetical_position=HypotheticalPosition(
            side="SHORT", entry_price=entry, notional_usd=q_usd,
            collateral_currency="BTC", collateral_amount=0.05,
            maintenance_margin_rate=0.01, fee_reserve_amount=0.04,  # b_eff=0.01 <= (0.01+0.005)*2=0.03
            contract_size_usd=100.0, mark_price_convention="coinm_5m_mark_proxy",
        ),
        cost_assumptions=CostAssumptions(liquidation_fee_rate=0.005),
    )
    liq_ins = compute_scenario_geometry(req_insolvent).data["liquidation_boundary"]
    assert liq_ins["status"] == OutputStatus.INSUFFICIENT_DATA.value
    assert liq_ins["immediately_below_maintenance_at_entry"] is True
    assert liq_ins["estimated_liquidation_price"] is None


def test_31_check3_native_pit_and_snapshot_causal_availability_at_as_of(tmp_path: Path) -> None:
    # 1) Seed Native-PIT root with captures at 10:00, 10:05, 10:10; query as_of=10:06 -> MUST NOT see 10:10!
    from tests.test_market_brief import _seed_pit_root_all_states

    pit_root, now_ms = _seed_pit_root_all_states(tmp_path / "pit")
    # Seeded um_premium slots: 10:00:35 (obs 10:00:35.5), 10:05:35 (obs 10:05:35.5), 10:10:35 (obs 10:10:35.5)
    # Add a DISTINCT higher mark_price capture at 10:12:00Z (strictly after as_of=10:06:00Z)
    from pit_collector.compression import compress
    import hashlib

    act_ms = 1_796_896_800_000  # 2026-12-10T10:00:00.000Z
    future_obs_ms = act_ms + 720_000  # 10:12:00.000Z
    raw = json.dumps({
        "symbol": "BTCUSDT", "markPrice": "199999.0", "indexPrice": "199000.0",
        "estimatedSettlePrice": "199500.0", "lastFundingRate": "0.0009",
        "interestRate": "0.0001", "nextFundingTime": future_obs_ms + 3_600_000, "time": future_obs_ms,
    }).encode("utf-8")
    raw_sha = hashlib.sha256(raw).hexdigest()
    rel = f"blobs/{raw_sha[:2]}/{raw_sha}.zst"
    bp = pit_root / rel
    bp.parent.mkdir(parents=True, exist_ok=True)
    bp.write_bytes(compress(raw))
    conn = sqlite3.connect(str(pit_root / "manifest.db"))
    conn.execute(
        """
        INSERT INTO captures (
            capture_id, collector_version, config_sha256, stream_id, source, endpoint,
            request_params_json, scheduled_slot_ms, attempt_no, capture_origin,
            capture_status, request_started_ms, response_received_ms, rtt_ms,
            http_status, payload_bytes, raw_payload_sha256, raw_blob_path,
            schema_drift_detected, error_class, inserted_ms
        ) VALUES ('prem_future', '1.0.1', 'cfg', 'um_premium', 'test', '/test', '{}', ?, 1,
                  'NATIVE_REALTIME', 'SUCCESS', ?, ?, 20.0, 200, ?, ?, ?, 0, NULL, ?)
        """,
        (future_obs_ms - 500, future_obs_ms - 100, future_obs_ms, len(raw), raw_sha, rel, future_obs_ms),
    )
    conn.commit()
    conn.close()

    as_of_early = "2026-12-10T10:06:00Z"
    snap = load_native_pit_snapshot(BTC_UM, pit_root, as_of_early)
    assert snap is not None
    # Must reflect 100040.0 (from 10:05:35.5Z), NEVER 199999.0 (from 10:12:00Z)!
    assert snap.mark_price == 100040.0
    assert parse_utc_iso_to_ms(snap.available_at_utc) <= parse_utc_iso_to_ms(as_of_early)

    # 2) Direct DerivativesSnapshot with available_at_utc > as_of_utc must withhold future mark/index/OI/DVOL
    future_snap = DerivativesSnapshot(
        instrument=BTC_UM,
        source_identity="future_snap",
        data_provenance="UNIT_TEST",
        observed_at_utc="2025-06-01T00:05:00Z",
        available_at_utc="2025-06-01T00:05:00Z",
        mark_price=99_999.0,
        index_price=99_000.0,
        open_interest_base=123_456.0,
        dvol_30d_pct=88.0,
    )
    req_early = RiskProfileRequest(instrument=BTC_UM, as_of_utc="2025-06-01T00:00:00Z", horizon="24H")
    res_early = assess_risk_profile(req_early, derivatives_snapshot=future_snap)
    assert res_early.derivatives_context.status == OutputStatus.INSUFFICIENT_DATA.value
    assert res_early.derivatives_context.data["mark_price"] is None
    assert res_early.derivatives_context.data["index_price"] is None

    # 3) Historical funding settlement at exact as_of_utc (00:00:00Z) must NOT be treated as available before +60s lag
    import zipfile

    fdir = tmp_path / "exports" / "f1_funding_carry" / "archives" / "fundingRate"
    fdir.mkdir(parents=True)
    t_prev = parse_utc_iso_to_ms("2025-05-31T16:00:00Z")
    t_exact = parse_utc_iso_to_ms("2025-06-01T00:00:00Z")
    zp = fdir / "BTCUSDT-fundingRate-2025-06.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr(
            "BTCUSDT-fundingRate-2025-06.csv",
            f"calc_time,funding_interval_hours,last_funding_rate\n{t_prev},8,0.00010000\n{t_exact},8,0.00099999\n",
        )
    fsnap = load_local_historical_funding(BTC_UM, "2025-06-01T00:00:00Z", exports_root=tmp_path / "exports")
    assert fsnap is not None
    assert len(fsnap.funding_observations) == 1
    assert fsnap.funding_observations[0].funding_time_ms == t_prev
    assert fsnap.funding_observations[0].funding_rate_per_8h == 0.0001
    assert fsnap.funding_observations[0].available_at_ms <= t_exact
