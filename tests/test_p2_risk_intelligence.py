"""Contract-first unit & governance tests for P2 Market Risk Intelligence & Optional Position Review.

Covers all 13 mandatory P2-D governance and regression criteria:
  1. Market Risk Brief works with no HypotheticalPosition.
  2. Market data blocks are identical across different hypothetical positions on one SharedMarketSnapshot.
  3. Price stress is symmetric and direction-neutral.
  4. Historical adverse excursion is side-specific when evaluating a position.
  5. Missing funding does not invalidate independent ex-funding calculations.
  6. Missing ETH history never triggers BTC proxy substitution (and stale price is never substituted).
  7. Missing margin information suppresses only dependent liquidation outputs.
  8. Historical exceedance is never promoted to trade probability.
  9. No recommendation/ranking/calibrated-probability fields appear in structured outputs.
 10. Explicit trade direction/entry inquiry returns NO_VALIDATED_OPPORTUNITY.
 11. Input and snapshot hashes are reproducible (and contracts are immutable).
 12. Read-only CLI subcommands work cleanly with zero DB/file writes (and existing P1 stays intact).
 13. HAR-RV forward outcome access, v1 agents, Slow Carry, and live execution remain disabled.
"""
from __future__ import annotations

import ast
from dataclasses import FrozenInstanceError, replace
import json
import math
from pathlib import Path
import sqlite3

import pytest

from pit_research.p2_contracts import (
    DecisionOrigin,
    FORBIDDEN_OUTPUT_KEYS,
    FreshnessStatus,
    MarketRiskBriefRequest,
    OPPORTUNITY_STATUS_NO_VALIDATED,
    OpportunityCheckRequest,
    P2_DEFAULT_SYMMETRIC_SHOCK_GRID,
    P2SemanticLabel,
    PositionRiskReviewRequest,
    SharedMarketSnapshot,
    StressGridRequest,
    assert_no_forbidden_keys,
    canonical_sha256,
    resolve_code_version,
    validate_symmetric_shock_grid,
)
from pit_research.p2_engine import (
    SnapshotMismatchError,
    build_market_risk_brief,
    build_objective_stress_grid,
    build_position_risk_review,
    build_shared_market_snapshot,
    evaluate_opportunity_request,
    load_shared_market_snapshot,
)
from pit_research import p2_cli
from pit_research.risk_contract import (
    AssessmentScope,
    CostAssumptions,
    HypotheticalPosition,
    InstrumentIdentity,
    InstrumentType,
    MarginModel,
    OutputStatus,
    assert_no_nan_or_inf,
    parse_utc_iso_to_ms,
)
from pit_research.risk_geometry import (
    BarSeries,
    DerivativesSnapshot,
    FIVE_MIN_MS,
    FundingObservation,
    OhlcBar,
)

BTC_UM = InstrumentIdentity("binance_um", InstrumentType.USD_M_PERPETUAL.value, "BTCUSDT")
BTC_SPOT = InstrumentIdentity("binance_spot", InstrumentType.SPOT.value, "BTCUSDT")
ETH_UM = InstrumentIdentity("binance_um", InstrumentType.USD_M_PERPETUAL.value, "ETHUSDT")
BTC_COINM = InstrumentIdentity("binance_coinm", InstrumentType.COIN_M_DELIVERY.value, "BTCUSD_260626")


def _make_symmetric_bars(
    instrument: InstrumentIdentity,
    start_utc: str,
    n_bars: int,
    *,
    base_price: float = 60_000.0,
    amp: float = 0.002,
    wick: float = 0.002,
) -> BarSeries:
    t0 = parse_utc_iso_to_ms(start_utc)
    bars: list[OhlcBar] = []
    px = base_price
    for i in range(n_bars):
        ot = t0 + i * FIVE_MIN_MS
        ct = ot + FIVE_MIN_MS - 1
        delta = amp if (i % 2 == 0) else -amp
        nxt = px * (1.0 + delta)
        hi = max(px, nxt) * (1.0 + wick)
        lo = min(px, nxt) * (1.0 - wick)
        bars.append(OhlcBar(open_time_ms=ot, close_time_ms=ct, open=px, high=hi, low=lo, close=nxt))
        px = nxt
    return BarSeries(
        instrument=instrument,
        bar_interval_ms=FIVE_MIN_MS,
        bars=tuple(bars),
        source_identity="synthetic_p2_bars",
        data_provenance="UNIT_TEST_SYNTHETIC",
        publication_lag_ms=0,
    )


def _make_asymmetric_wick_bars(
    instrument: InstrumentIdentity,
    start_utc: str,
    n_days: int,
    *,
    base_price: float = 50_000.0,
    up_spike: float = 0.08,
    down_dip: float = 0.01,
) -> BarSeries:
    """Create bars with large +8% upward excursions and tiny -1% downward dips each day."""
    t0 = parse_utc_iso_to_ms(start_utc)
    n_bars = n_days * 288 + 1
    bars: list[OhlcBar] = []
    for i in range(n_bars):
        ot = t0 + i * FIVE_MIN_MS
        ct = ot + FIVE_MIN_MS - 1
        # Spike upward once per day, tiny downward dip once per day, close returns to base_price
        in_day = (i - 1) % 288 if i > 0 else -1
        if in_day == 10:
            hi = base_price * (1.0 + up_spike)
            lo = base_price * (1.0 - down_dip)
        else:
            hi = base_price * 1.001
            lo = base_price * 0.999
        bars.append(OhlcBar(open_time_ms=ot, close_time_ms=ct, open=base_price, high=hi, low=lo, close=base_price))
    return BarSeries(
        instrument=instrument,
        bar_interval_ms=FIVE_MIN_MS,
        bars=tuple(bars),
        source_identity="synthetic_asymmetric_bars",
        data_provenance="UNIT_TEST_SYNTHETIC",
        publication_lag_ms=0,
    )


def _make_fresh_funding_snapshot(instrument: InstrumentIdentity, as_of_utc: str, rate_8h: float = 0.0001) -> DerivativesSnapshot:
    as_of_ms = parse_utc_iso_to_ms(as_of_utc)
    ftime = as_of_ms - 3_600_000  # 1h ago -> fresh
    f_obs = FundingObservation(
        instrument=instrument,
        funding_time_ms=ftime,
        available_at_ms=ftime + 60_000,
        funding_rate_per_8h=rate_8h,
        funding_interval_hours=8.0,
        source_identity="synthetic_funding",
        data_provenance="UNIT_TEST_SYNTHETIC",
        is_settled=True,
    )
    return DerivativesSnapshot(
        instrument=instrument,
        source_identity="synthetic_derivs",
        data_provenance="UNIT_TEST_SYNTHETIC",
        observed_at_utc=as_of_utc,
        available_at_utc=as_of_utc,
        funding_observations=(f_obs,),
        mark_price=60_012.0,
        index_price=60_000.0,
        open_interest_base=85_000.0,
        dvol_30d_pct=52.5,
    )


# ===========================================================================
# 1. Market Risk Brief works with NO HypotheticalPosition
# ===========================================================================


def test_01_market_risk_brief_works_without_position() -> None:
    # 35 days of 5m bars ending right at 2025-06-01T00:00:00Z
    bars = _make_symmetric_bars(BTC_UM, "2025-04-26T23:55:00Z", 35 * 288 + 1)
    as_of = "2025-06-01T00:00:00Z"
    req = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H", max_data_age_seconds=900)
    deriv = _make_fresh_funding_snapshot(BTC_UM, as_of)

    snap = build_shared_market_snapshot(req, bar_series=bars, derivatives_snapshot=deriv)
    assert snap.freshness_status == FreshnessStatus.FRESH.value
    assert snap.reference_price is not None and snap.reference_price > 0.0

    brief = build_market_risk_brief(req, snap)
    assert brief.overall_validity == OutputStatus.VALID.value
    assert brief.assessment_scope == AssessmentScope.MARKET_LINKED.value
    assert brief.opportunity_status == OPPORTUNITY_STATUS_NO_VALIDATED

    # RV + historical RV percentile rank context
    rv_data = brief.realized_volatility_block.data
    assert brief.realized_volatility_block.status == OutputStatus.VALID.value
    assert rv_data["semantic_label"] == P2SemanticLabel.HISTORICAL_DESCRIPTIVE.value
    assert rv_data["historical_rv_percentile_context"]["status"] == OutputStatus.VALID.value
    pct_val = rv_data["historical_rv_percentile_context"]["current_rv_percentile_rank"]["value"]
    assert 0.0 <= pct_val <= 100.0

    # Separate P50/P75/P90/P95 upward & downward excursions
    exc_data = brief.historical_excursion_block.data
    assert brief.historical_excursion_block.status == OutputStatus.VALID.value
    assert exc_data["effective_non_overlapping_count"] >= 30
    for key in ("max_up_excursion", "max_down_excursion", "abs_terminal_return", "max_abs_excursion"):
        dist = exc_data["distributions"][key]
        assert set(dist.keys()) >= {"p50", "p75", "p90", "p95"}
        assert dist["p50"]["value"] <= dist["p75"]["value"] <= dist["p90"]["value"] <= dist["p95"]["value"]

    # Authorized BASELINE_ONLY EWMA for 24H BTCUSDT USD-M; NOT_AUTHORIZED for 4H
    assert brief.ewma_reference_block.status == OutputStatus.BASELINE_ONLY.value
    req_4h = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="4H")
    brief_4h = build_market_risk_brief(req_4h, snap)
    assert brief_4h.ewma_reference_block.status == OutputStatus.NOT_AUTHORIZED.value

    # Derivatives telemetry populated
    assert brief.derivatives_context_block.status == OutputStatus.VALID.value
    assert brief.derivatives_context_block.data["dvol_30d_pct"]["value"] == 52.5


# ===========================================================================
# 2. Market data blocks identical across different hypothetical positions
# ===========================================================================


def test_02_market_blocks_identical_across_different_positions_on_shared_snapshot() -> None:
    bars = _make_symmetric_bars(BTC_UM, "2025-04-26T23:55:00Z", 35 * 288 + 1)
    as_of = "2025-06-01T00:00:00Z"
    mreq = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H")
    deriv = _make_fresh_funding_snapshot(BTC_UM, as_of)
    snap = build_shared_market_snapshot(mreq, bar_series=bars, derivatives_snapshot=deriv)

    brief = build_market_risk_brief(mreq, snap)
    pos_long = HypotheticalPosition(
        side="LONG", entry_price=60_000.0, quantity_base=1.0,
        stop_loss_price=58_000.0, take_profit_price=64_000.0,
    )
    pos_short = HypotheticalPosition(
        side="SHORT", entry_price=61_500.0, quantity_base=0.25,
        stop_loss_price=63_000.0, take_profit_price=57_000.0,
    )
    rev_long = build_position_risk_review(
        PositionRiskReviewRequest(
            snapshot_digest=snap.snapshot_digest,
            instrument=BTC_UM,
            as_of_utc=as_of,
            horizon="24H",
            position=pos_long,
            decision_origin=DecisionOrigin.EXTERNAL_POSITION.value,
        ),
        snap,
        market_brief=brief,
    )
    rev_short = build_position_risk_review(
        PositionRiskReviewRequest(
            snapshot_digest=snap.snapshot_digest,
            instrument=BTC_UM,
            as_of_utc=as_of,
            horizon="24H",
            position=pos_short,
            decision_origin=DecisionOrigin.HYPOTHETICAL_USER_PLAN.value,
        ),
        snap,
        market_brief=brief,
    )

    assert rev_long.snapshot_digest == snap.snapshot_digest == rev_short.snapshot_digest
    assert rev_long.snapshot_summary == brief.snapshot_summary == rev_short.snapshot_summary


# ===========================================================================
# 3. Price stress is symmetric and direction-neutral
# ===========================================================================


def test_03_stress_grid_symmetric_and_direction_neutral() -> None:
    # Asymmetric or zero-containing grids must fail at contract validation
    with pytest.raises(ValueError, match="symmetric"):
        validate_symmetric_shock_grid((-0.10, -0.05, 0.05))
    with pytest.raises(ValueError, match="0.0"):
        validate_symmetric_shock_grid((-0.05, 0.0, 0.05))

    bars = _make_symmetric_bars(BTC_UM, "2025-04-26T23:55:00Z", 35 * 288 + 1)
    as_of = "2025-06-01T00:00:00Z"
    mreq = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H")
    snap = build_shared_market_snapshot(mreq, bar_series=bars)
    brief = build_market_risk_brief(mreq, snap)

    # A) Without position inputs -> price levels & historical context only
    sg_plain = build_objective_stress_grid(
        StressGridRequest(
            snapshot_digest=snap.snapshot_digest,
            instrument=BTC_UM,
            as_of_utc=as_of,
            horizon="24H",
        ),
        snap,
        market_brief=brief,
    )
    assert sg_plain.overall_validity == OutputStatus.VALID.value
    rows = sg_plain.stress_grid_block.data["rows"]
    shocks = [r["shock_fraction"] for r in rows]
    assert tuple(shocks) == P2_DEFAULT_SYMMETRIC_SHOCK_GRID
    assert all(r["hypothetical_long"] is None and r["hypothetical_short"] is None for r in rows)

    # B) With reference_notional only -> BOTH symmetric Long & Short columns, NO direction picked,
    #    liquidation explicitly INSUFFICIENT_DATA (never inferred from notional alone!)
    sg_notional = build_objective_stress_grid(
        StressGridRequest(
            snapshot_digest=snap.snapshot_digest,
            instrument=BTC_UM,
            as_of_utc=as_of,
            horizon="24H",
            reference_notional=10_000.0,
        ),
        snap,
        market_brief=brief,
    )
    assert sg_notional.stress_grid_block.data["liquidation_summary"]["status"] == OutputStatus.INSUFFICIENT_DATA.value
    for r in sg_notional.stress_grid_block.data["rows"]:
        l_pnl = r["hypothetical_long"]["gross_pnl_quote"]
        s_pnl = r["hypothetical_short"]["gross_pnl_quote"]
        assert math.isclose(l_pnl, -s_pnl, abs_tol=1e-4)
        assert math.isclose(l_pnl, 10_000.0 * r["shock_fraction"], abs_tol=1e-2)


# ===========================================================================
# 4. Historical adverse excursion is side-specific when evaluating a position
# ===========================================================================


def test_04_historical_adverse_excursion_is_side_specific() -> None:
    # Synthetic bars: +8% daily upward spikes, -1% daily downward dips
    bars = _make_asymmetric_wick_bars(BTC_UM, "2025-04-26T23:55:00Z", n_days=35, up_spike=0.08, down_dip=0.01)
    as_of = "2025-06-01T00:00:00Z"
    mreq = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H")
    snap = build_shared_market_snapshot(mreq, bar_series=bars)
    brief = build_market_risk_brief(mreq, snap)

    # LONG with 2% SL (adverse = DOWN -> hist down P50 = 1% -> SL is 2.0x hist P50, 0% exceedance)
    rev_long = build_position_risk_review(
        PositionRiskReviewRequest(
            snapshot_digest=snap.snapshot_digest,
            instrument=BTC_UM,
            as_of_utc=as_of,
            horizon="24H",
            position=HypotheticalPosition(
                side="LONG", entry_price=50_000.0, quantity_base=1.0,
                stop_loss_price=49_000.0, take_profit_price=52_000.0,  # 2% SL
            ),
            decision_origin=DecisionOrigin.HYPOTHETICAL_USER_PLAN.value,
        ),
        snap,
        market_brief=brief,
    )
    # SHORT with 2% SL (adverse = UP -> hist up P50 = 8% -> SL is 0.25x hist P50, 100% exceedance!)
    rev_short = build_position_risk_review(
        PositionRiskReviewRequest(
            snapshot_digest=snap.snapshot_digest,
            instrument=BTC_UM,
            as_of_utc=as_of,
            horizon="24H",
            position=HypotheticalPosition(
                side="SHORT", entry_price=50_000.0, quantity_base=1.0,
                stop_loss_price=51_000.0, take_profit_price=48_000.0,  # 2% SL
            ),
            decision_origin=DecisionOrigin.HYPOTHETICAL_USER_PLAN.value,
        ),
        snap,
        market_brief=brief,
    )

    ld = rev_long.side_specific_adverse_excursion_block.data
    sd = rev_short.side_specific_adverse_excursion_block.data
    assert ld["adverse_direction"] == "DOWNWARD"
    assert sd["adverse_direction"] == "UPWARD"
    assert math.isclose(ld["historical_adverse_percentiles"]["p50"]["value"], 0.01, abs_tol=1e-4)
    assert math.isclose(sd["historical_adverse_percentiles"]["p50"]["value"], 0.08, abs_tol=1e-4)
    assert ld["sl_exceedance"]["numerator"] == 0
    assert sd["sl_exceedance"]["numerator"] == sd["sl_exceedance"]["denominator"]
    assert ld["sl_exceedance"]["semantic_label"] == P2SemanticLabel.HISTORICAL_EXCURSION_EXCEEDANCE.value


# ===========================================================================
# 5. Missing funding does not invalidate independent ex-funding calculations
# ===========================================================================


def test_05_missing_funding_does_not_invalidate_ex_funding_calculations() -> None:
    bars = _make_symmetric_bars(BTC_UM, "2025-04-26T23:55:00Z", 35 * 288 + 1)
    as_of = "2025-06-01T00:00:00Z"
    mreq = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H")
    snap = build_shared_market_snapshot(mreq, bar_series=bars, derivatives_snapshot=None)
    brief = build_market_risk_brief(mreq, snap)

    assert brief.overall_validity == OutputStatus.VALID.value
    assert brief.derivatives_context_block.status == OutputStatus.INSUFFICIENT_DATA.value

    rev = build_position_risk_review(
        PositionRiskReviewRequest(
            snapshot_digest=snap.snapshot_digest,
            instrument=BTC_UM,
            as_of_utc=as_of,
            horizon="24H",
            position=HypotheticalPosition(
                side="LONG", entry_price=60_000.0, quantity_base=0.5,
                stop_loss_price=58_000.0, take_profit_price=64_000.0,
            ),
            decision_origin=DecisionOrigin.PENDING_ORDER.value,
            max_loss_budget=2_000.0,
            risk_budget_currency="USDT",
            cost_assumptions=CostAssumptions(entry_fee_rate=0.0004, exit_fee_rate=0.0004),
        ),
        snap,
        market_brief=brief,
    )
    pr = rev.position_risk_review_block.data
    assert rev.position_risk_review_block.status == OutputStatus.VALID.value
    assert pr["modeled_loss_if_filled_at_sl"]["semantic_label"] == P2SemanticLabel.MODELED_LOSS_IF_FILLED_AT_SL.value
    assert pr["modeled_loss_if_filled_at_sl"]["gross_loss_amount"]["status"] == OutputStatus.VALID.value
    assert pr["modeled_loss_if_filled_at_sl"]["net_loss_ex_funding_amount"]["status"] == OutputStatus.VALID.value
    assert pr["risk_budget_utilization"]["status"] == OutputStatus.VALID.value
    assert pr["execution_cost_burden"]["status"] == OutputStatus.VALID.value
    # Only funding-adjusted sensitivity degrades
    assert pr["funding_adjusted_sensitivity"]["status"] == OutputStatus.INSUFFICIENT_DATA.value


# ===========================================================================
# 6. Missing ETH history never triggers BTC proxy substitution (and stale withheld)
# ===========================================================================


def test_06_missing_eth_history_never_triggers_btc_substitution(tmp_path: Path) -> None:
    as_of = "2025-06-01T00:00:00Z"
    eth_req = MarketRiskBriefRequest(instrument=ETH_UM, as_of_utc=as_of, horizon="24H")
    snap = load_shared_market_snapshot(eth_req, exports_root=tmp_path)
    assert snap.freshness_status == FreshnessStatus.MISSING.value
    assert snap.reference_price is None
    brief = build_market_risk_brief(eth_req, snap)
    assert brief.overall_validity == OutputStatus.INSUFFICIENT_DATA.value
    assert brief.historical_excursion_block.status == OutputStatus.INSUFFICIENT_DATA.value
    assert brief.ewma_reference_block.status == OutputStatus.NOT_AUTHORIZED.value

    # Stale bars must NEVER expose a stale price as active reference_price
    stale_bars = _make_symmetric_bars(BTC_UM, "2025-05-31T22:00:00Z", 12)  # ends 23:00Z -> 1h stale
    stale_req = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H", max_data_age_seconds=900)
    stale_snap = build_shared_market_snapshot(stale_req, bar_series=stale_bars)
    assert stale_snap.freshness_status == FreshnessStatus.STALE.value
    assert stale_snap.reference_price is None
    assert stale_snap.reference_price_provenance == "STALE_OBSERVED_PRICE_WITHHELD"

    # Contract invariant directly rejects stale snapshot with non-None reference_price
    with pytest.raises(ValueError, match="reference_price"):
        SharedMarketSnapshot(
            instrument=BTC_UM, as_of_utc=as_of, last_closed_bar_utc=as_of,
            reference_price=60_000.0, reference_price_provenance="BAD",
            bar_interval_ms=FIVE_MIN_MS, bars=(), bar_availability_utc=(),
            publication_lag_ms=0, derivatives_context={}, latest_funding_rate_per_8h=None,
            funding_is_stale=None, source_identities=(), data_provenance="TEST",
            coverage_ratio=0.0, missing_bars=0, is_stale=True, max_data_age_seconds=900,
            freshness_status=FreshnessStatus.STALE.value, historical_replay_mode=True,
            snapshot_digest="snap_bad",
        )


# ===========================================================================
# 7. Missing margin suppresses only dependent liquidation outputs (+ liq-before-SL)
# ===========================================================================


def test_07_missing_margin_suppresses_only_liquidation_and_checks_liq_before_sl() -> None:
    bars = _make_symmetric_bars(BTC_UM, "2025-04-26T23:55:00Z", 35 * 288 + 1)
    as_of = "2025-06-01T00:00:00Z"
    mreq = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H")
    snap = build_shared_market_snapshot(mreq, bar_series=bars)

    # A) Missing margin info -> loss & budget VALID, liquidation & liq-before-SL INSUFFICIENT_DATA
    rev_nomargin = build_position_risk_review(
        PositionRiskReviewRequest(
            snapshot_digest=snap.snapshot_digest,
            instrument=BTC_UM,
            as_of_utc=as_of,
            horizon="24H",
            position=HypotheticalPosition(
                side="LONG", entry_price=60_000.0, quantity_base=1.0,
                stop_loss_price=55_000.0, take_profit_price=66_000.0,
            ),
            decision_origin=DecisionOrigin.EXTERNAL_POSITION.value,
            max_loss_budget=10_000.0,
            risk_budget_currency="USDT",
            cost_assumptions=CostAssumptions(entry_fee_rate=0.0004, exit_fee_rate=0.0004),
        ),
        snap,
    )
    pr_nm = rev_nomargin.position_risk_review_block.data
    assert pr_nm["modeled_loss_if_filled_at_sl"]["gross_loss_amount"]["value"] == 5_000.0
    assert pr_nm["risk_budget_utilization"]["gross_utilization_ratio"]["value"] == 0.5
    assert pr_nm["liquidation_boundary"]["status"] == OutputStatus.INSUFFICIENT_DATA.value
    assert pr_nm["liquidation_before_sl_warning"]["status"] == OutputStatus.INSUFFICIENT_DATA.value

    # B) High leverage (20x isolated, collateral=3,000 on 60,000 notional -> P_liq ~ 57,540 > SL 55,000!)
    #    MUST emit conditional liquidation-before-SL warning = True!
    rev_liq_first = build_position_risk_review(
        PositionRiskReviewRequest(
            snapshot_digest=snap.snapshot_digest,
            instrument=BTC_UM,
            as_of_utc=as_of,
            horizon="24H",
            position=HypotheticalPosition(
                side="LONG", entry_price=60_000.0, quantity_base=1.0,
                stop_loss_price=55_000.0, take_profit_price=66_000.0,
                margin_model=MarginModel.ISOLATED.value,
                collateral_amount=3_000.0, collateral_currency="USDT",
                maintenance_margin_rate=0.004, fee_reserve_amount=0.0,
                mark_price_convention="last_closed_5m_mark_proxy",
            ),
            decision_origin=DecisionOrigin.HYPOTHETICAL_USER_PLAN.value,
            cost_assumptions=CostAssumptions(
                entry_fee_rate=0.0004, exit_fee_rate=0.0004, liquidation_fee_rate=0.005,
            ),
        ),
        snap,
    )
    warn = rev_liq_first.position_risk_review_block.data["liquidation_before_sl_warning"]
    assert warn["status"] == OutputStatus.VALID.value
    assert warn["warning_triggered"] is True


# ===========================================================================
# 8. Historical exceedance is never promoted to trade probability
# ===========================================================================


def test_08_historical_exceedance_never_promoted_to_trade_probability() -> None:
    bars = _make_symmetric_bars(BTC_UM, "2025-04-26T23:55:00Z", 35 * 288 + 1, amp=0.005, wick=0.005)
    as_of = "2025-06-01T00:00:00Z"
    mreq = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H")
    snap = build_shared_market_snapshot(mreq, bar_series=bars)
    brief = build_market_risk_brief(mreq, snap)
    sg = build_objective_stress_grid(
        StressGridRequest(snapshot_digest=snap.snapshot_digest, instrument=BTC_UM, as_of_utc=as_of, horizon="24H"),
        snap,
        market_brief=brief,
    )
    for row in sg.stress_grid_block.data["rows"]:
        ex = row["historical_exceedance"]
        assert ex["status"] == OutputStatus.VALID.value
        assert ex["semantic_label"] == P2SemanticLabel.HISTORICAL_EXCURSION_EXCEEDANCE.value
        assert isinstance(ex["numerator"], int)
        assert isinstance(ex["denominator"], int) and ex["denominator"] >= 30
        assert "observation_window_start_utc" in ex and "observation_window_end_utc" in ex
        assert math.isclose(ex["frequency"], ex["numerator"] / ex["denominator"], abs_tol=1e-6)
        assert "NOT_STOP_HIT_OR_TRADE_PROBABILITY" in ex["caveats"]


# ===========================================================================
# 9. No recommendation/ranking/calibrated-probability fields in outputs
# ===========================================================================


def test_09_no_recommendation_or_ranking_fields_in_outputs() -> None:
    # Verify guard rejects every forbidden key
    for fk in FORBIDDEN_OUTPUT_KEYS:
        with pytest.raises(ValueError, match="Forbidden output key"):
            assert_no_forbidden_keys({"nested": {fk: "LONG"}})

    bars = _make_symmetric_bars(BTC_UM, "2025-04-26T23:55:00Z", 35 * 288 + 1)
    as_of = "2025-06-01T00:00:00Z"
    mreq = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H")
    snap = build_shared_market_snapshot(mreq, bar_series=bars)
    brief = build_market_risk_brief(mreq, snap)
    sg = build_objective_stress_grid(
        StressGridRequest(
            snapshot_digest=snap.snapshot_digest, instrument=BTC_UM,
            as_of_utc=as_of, horizon="24H", reference_notional=10_000.0,
        ),
        snap,
        market_brief=brief,
    )
    rev = build_position_risk_review(
        PositionRiskReviewRequest(
            snapshot_digest=snap.snapshot_digest, instrument=BTC_UM,
            as_of_utc=as_of, horizon="24H",
            position=HypotheticalPosition(side="LONG", entry_price=60_000.0, quantity_base=0.5, stop_loss_price=58_000.0, take_profit_price=64_000.0),
            decision_origin=DecisionOrigin.EXTERNAL_POSITION.value,
        ),
        snap,
        market_brief=brief,
    )
    opp = evaluate_opportunity_request(OpportunityCheckRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H"))

    for obj in (brief, sg, rev, opp):
        raw = obj.to_json()
        assert "NaN" not in raw and "Infinity" not in raw
        parsed = json.loads(raw)
        assert_no_nan_or_inf(parsed)
        assert_no_forbidden_keys(parsed)


# ===========================================================================
# 10. Explicit trade direction/entry inquiry returns NO_VALIDATED_OPPORTUNITY
# ===========================================================================


def test_10_direction_or_entry_inquiry_returns_no_validated_opportunity(capsys: pytest.CaptureFixture[str]) -> None:
    req = OpportunityCheckRequest(
        instrument=BTC_UM,
        as_of_utc="2025-06-01T00:00:00Z",
        horizon="24H",
        query_type="REQUEST_TRADE_DIRECTION_AND_ENTRY",
    )
    res = evaluate_opportunity_request(req)
    assert res.opportunity_status == OPPORTUNITY_STATUS_NO_VALIDATED
    assert res.governance["actionable_entry_recommendations"] == OutputStatus.NOT_AUTHORIZED.value
    assert res.governance["buy_sell_hold_signal"] == "DISABLED"

    rc = p2_cli.main([
        "opportunity-status",
        "--venue", "binance_um",
        "--instrument-type", "usd_m_perpetual",
        "--symbol", "BTCUSDT",
        "--as-of-utc", "2025-06-01T00:00:00Z",
        "--horizon", "24H",
        "--format", "json",
    ])
    assert rc == 0
    cli_out = json.loads(capsys.readouterr().out)
    assert cli_out["opportunity_status"] == OPPORTUNITY_STATUS_NO_VALIDATED
    assert_no_forbidden_keys(cli_out)


# ===========================================================================
# 11. Input and snapshot hashes are reproducible (+ immutability & digest guard)
# ===========================================================================


def test_11_input_and_snapshot_hashes_are_reproducible() -> None:
    bars = _make_symmetric_bars(BTC_UM, "2025-04-26T23:55:00Z", 35 * 288 + 1)
    as_of = "2025-06-01T00:00:00Z"
    req1 = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H")
    req2 = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H")
    assert req1.request_digest == req2.request_digest

    snap1 = build_shared_market_snapshot(req1, bar_series=bars)
    snap2 = build_shared_market_snapshot(req2, bar_series=bars)
    assert snap1.snapshot_digest == snap2.snapshot_digest

    # Changing a bar price changes snapshot_digest deterministically
    bars_diff = _make_symmetric_bars(BTC_UM, "2025-04-26T23:55:00Z", 35 * 288 + 1, base_price=60_500.0)
    snap3 = build_shared_market_snapshot(req1, bar_series=bars_diff)
    assert snap3.snapshot_digest != snap1.snapshot_digest

    # Snapshot digest mismatch on StressGrid / PositionReview fails closed
    with pytest.raises(SnapshotMismatchError):
        build_objective_stress_grid(
            StressGridRequest(snapshot_digest="wrong_digest", instrument=BTC_UM, as_of_utc=as_of, horizon="24H"),
            snap1,
        )

    # Frozen contract immutability
    with pytest.raises(FrozenInstanceError):
        req1.horizon = "72H"  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        snap1.reference_price = 1.0  # type: ignore[misc]


# ===========================================================================
# 12. Read-only CLI subcommands work cleanly with zero DB/file writes
# ===========================================================================


def test_12_cli_readonly_and_no_db_writes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    before = list(tmp_path.rglob("*"))

    for argv in (
        [
            "market-brief", "--venue", "binance_um", "--instrument-type", "usd_m_perpetual",
            "--symbol", "BTCUSDT", "--as-of-utc", "2025-06-01T00:00:00Z", "--horizon", "24H",
            "--exports-root", str(tmp_path), "--format", "json",
        ],
        [
            "stress-grid", "--venue", "binance_um", "--instrument-type", "usd_m_perpetual",
            "--symbol", "BTCUSDT", "--as-of-utc", "2025-06-01T00:00:00Z", "--horizon", "24H",
            "--exports-root", str(tmp_path), "--reference-notional", "10000", "--format", "json",
        ],
        [
            "position-review", "--venue", "binance_um", "--instrument-type", "usd_m_perpetual",
            "--symbol", "BTCUSDT", "--as-of-utc", "2025-06-01T00:00:00Z", "--horizon", "24H",
            "--exports-root", str(tmp_path), "--decision-origin", "HYPOTHETICAL_USER_PLAN",
            "--side", "LONG", "--entry-price", "60000", "--quantity-base", "0.5",
            "--stop-loss", "57000", "--take-profit", "66000", "--max-loss-budget", "3000",
            "--risk-budget-currency", "USDT", "--entry-fee-bps", "4", "--exit-fee-bps", "4",
            "--format", "json",
        ],
    ):
        rc = p2_cli.main(argv)
        assert rc == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["governance"]["db_write_performed"] is False
        assert payload["governance"]["live_trading"] == "DISABLED"
        assert payload["opportunity_status"] == OPPORTUNITY_STATUS_NO_VALIDATED
        assert_no_nan_or_inf(payload)
        assert_no_forbidden_keys(payload)

    assert list(tmp_path.rglob("*")) == before


# ===========================================================================
# 13. HAR-RV forward outcome access & live execution remain disabled
# ===========================================================================


def test_13_har_rv_forward_and_live_execution_isolation(tmp_path: Path) -> None:
    forbidden_imports = {
        "AgentOrchestrator",
        "WorldState",
        "EventBus",
        "ExecutionAgent",
        "AutoTrader",
        "besttime_v1",
        "slow_carry_gate2",
        "forward_har",
    }
    forbidden_tokens = (
        "har_rv_forward.sqlite",
        "forecast_outcomes",
        "inspect_forward_har_readonly",
    )
    repo_root = Path(__file__).resolve().parents[1]
    for rel in (
        "pit_research/p2_contracts.py",
        "pit_research/p2_engine.py",
        "pit_research/p2_cli.py",
    ):
        src = (repo_root / rel).read_text(encoding="utf-8")
        for tok in forbidden_tokens:
            assert tok not in src, f"Forbidden HAR-RV token {tok!r} found in {rel}"
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not any(f in alias.name for f in forbidden_imports)
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert not any(f in mod for f in forbidden_imports)
                for alias in node.names:
                    assert alias.name not in forbidden_imports

    # Self-contained read-only SQLite verification
    ro_db = tmp_path / "p2_ro_check.sqlite"
    w = sqlite3.connect(str(ro_db))
    w.execute("CREATE TABLE t (x INTEGER)")
    w.commit()
    w.close()
    r = sqlite3.connect(f"file:{ro_db.resolve().as_posix()}?mode=ro", uri=True)
    try:
        assert r.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        with pytest.raises(sqlite3.OperationalError):
            r.execute("INSERT INTO t (x) VALUES (1)")
    finally:
        r.close()


# ===========================================================================
# 14. Narrow Acceptance Invariants (PIT exclusion, digests, liq None, units)
# ===========================================================================


def test_14_p2_acceptance_invariants_pit_digests_and_contract_units() -> None:
    as_of = "2025-06-01T00:00:00Z"
    as_of_ms = parse_utc_iso_to_ms(as_of)
    base_bars = _make_symmetric_bars(BTC_UM, "2025-04-26T23:55:00Z", 35 * 288 + 1)

    # A) Future/incomplete bars and future derivatives snapshot are excluded via PIT availability
    future_bar = OhlcBar(as_of_ms, as_of_ms + FIVE_MIN_MS - 1, 90_000.0, 95_000.0, 89_000.0, 94_000.0)
    bars_with_future = BarSeries(
        instrument=BTC_UM,
        bar_interval_ms=FIVE_MIN_MS,
        bars=base_bars.bars + (future_bar,),
        source_identity=base_bars.source_identity,
        data_provenance=base_bars.data_provenance,
        publication_lag_ms=0,
    )
    future_deriv = DerivativesSnapshot(
        instrument=BTC_UM,
        source_identity="future_deriv",
        data_provenance="UNIT_TEST",
        observed_at_utc="2025-06-01T00:05:00Z",
        available_at_utc="2025-06-01T00:05:00Z",
        funding_observations=(
            FundingObservation(
                instrument=BTC_UM,
                funding_time_ms=as_of_ms,
                available_at_ms=as_of_ms + 60_000,  # strictly after as_of_ms
                funding_rate_per_8h=0.005,
                funding_interval_hours=8.0,
                source_identity="future_funding",
                data_provenance="UNIT_TEST",
            ),
        ),
        mark_price=99_999.0,
        index_price=99_000.0,
    )
    mreq = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H")
    snap_pit = build_shared_market_snapshot(mreq, bar_series=bars_with_future, derivatives_snapshot=future_deriv)
    assert snap_pit.rejected_future_or_incomplete_bars == 1
    assert all(parse_utc_iso_to_ms(ts) <= as_of_ms for ts in snap_pit.bar_availability_utc)
    assert snap_pit.reference_price != 94_000.0
    assert snap_pit.derivatives_context["status"] == OutputStatus.INSUFFICIENT_DATA.value
    assert snap_pit.derivatives_context.get("mark_price") is None

    # B) Changing funding or cost assumptions changes the corresponding digest
    d1 = _make_fresh_funding_snapshot(BTC_UM, as_of, rate_8h=0.0001)
    d2 = _make_fresh_funding_snapshot(BTC_UM, as_of, rate_8h=0.0003)
    snap_f1 = build_shared_market_snapshot(mreq, bar_series=base_bars, derivatives_snapshot=d1)
    snap_f2 = build_shared_market_snapshot(mreq, bar_series=base_bars, derivatives_snapshot=d2)
    assert snap_f1.snapshot_digest != snap_f2.snapshot_digest

    # P2-A / P2-B / P2-C share identical snapshot_digest
    brief = build_market_risk_brief(mreq, snap_f1)
    sg = build_objective_stress_grid(
        StressGridRequest(snapshot_digest=snap_f1.snapshot_digest, instrument=BTC_UM, as_of_utc=as_of, horizon="24H"),
        snap_f1,
        market_brief=brief,
    )
    pos_um = HypotheticalPosition(
        side="LONG", entry_price=60_000.0, quantity_base=0.5,
        stop_loss_price=58_000.0, take_profit_price=64_000.0,
    )
    pr_c1 = PositionRiskReviewRequest(
        snapshot_digest=snap_f1.snapshot_digest, instrument=BTC_UM, as_of_utc=as_of, horizon="24H",
        position=pos_um, decision_origin=DecisionOrigin.EXTERNAL_POSITION.value,
        cost_assumptions=CostAssumptions(entry_fee_rate=0.0004, exit_fee_rate=0.0004),
    )
    pr_c2 = PositionRiskReviewRequest(
        snapshot_digest=snap_f1.snapshot_digest, instrument=BTC_UM, as_of_utc=as_of, horizon="24H",
        position=pos_um, decision_origin=DecisionOrigin.EXTERNAL_POSITION.value,
        cost_assumptions=CostAssumptions(entry_fee_rate=0.0010, exit_fee_rate=0.0010),
    )
    assert pr_c1.request_digest != pr_c2.request_digest
    rev_um = build_position_risk_review(pr_c1, snap_f1, market_brief=brief)
    assert brief.snapshot_digest == sg.snapshot_digest == rev_um.snapshot_digest == snap_f1.snapshot_digest

    # C) Missing liquidation inputs produce INSUFFICIENT_DATA with warning_triggered=None (NEVER False!)
    warn_missing = rev_um.position_risk_review_block.data["liquidation_before_sl_warning"]
    assert warn_missing["status"] == OutputStatus.INSUFFICIENT_DATA.value
    assert warn_missing["warning_triggered"] is None

    # D) Spot, USD-M, and inverse COIN-M accounting and units remain strictly distinct
    spot_bars = _make_symmetric_bars(BTC_SPOT, "2025-04-26T23:55:00Z", 35 * 288 + 1)
    spot_req = MarketRiskBriefRequest(instrument=BTC_SPOT, as_of_utc=as_of, horizon="24H")
    spot_snap = build_shared_market_snapshot(spot_req, bar_series=spot_bars)
    spot_brief = build_market_risk_brief(spot_req, spot_snap)
    assert spot_brief.ewma_reference_block.status == OutputStatus.NOT_AUTHORIZED.value
    assert spot_brief.derivatives_context_block.data["funding_applicability"] == "NOT_APPLICABLE"

    cm_bars = _make_symmetric_bars(BTC_COINM, "2025-04-26T23:55:00Z", 35 * 288 + 1)
    cm_req = MarketRiskBriefRequest(instrument=BTC_COINM, as_of_utc=as_of, horizon="24H")
    cm_snap = build_shared_market_snapshot(cm_req, bar_series=cm_bars)
    cm_brief = build_market_risk_brief(cm_req, cm_snap)
    assert cm_brief.ewma_reference_block.status == OutputStatus.NOT_AUTHORIZED.value
    assert cm_brief.derivatives_context_block.data["funding_applicability"] == "NOT_APPLICABLE"

    cm_sg = build_objective_stress_grid(
        StressGridRequest(
            snapshot_digest=cm_snap.snapshot_digest, instrument=BTC_COINM, as_of_utc=as_of,
            horizon="24H", reference_notional=100_000.0, contract_size_usd=100.0,
        ),
        cm_snap,
        market_brief=cm_brief,
    )
    assert "gross_pnl_btc" in cm_sg.stress_grid_block.data["rows"][0]["hypothetical_long"]
    assert "gross_pnl_usd_equiv" in cm_sg.stress_grid_block.data["rows"][0]["hypothetical_long"]

    # COIN-M risk budget rejects mismatched quote currency (USDT) and accepts BTC
    cm_pos = HypotheticalPosition(
        side="SHORT", entry_price=60_000.0, notional_usd=120_000.0,
        collateral_currency="BTC", collateral_amount=2.0, contract_size_usd=100.0,
        stop_loss_price=66_000.0, take_profit_price=54_000.0,
    )
    cm_rev_bad_cur = build_position_risk_review(
        PositionRiskReviewRequest(
            snapshot_digest=cm_snap.snapshot_digest, instrument=BTC_COINM, as_of_utc=as_of, horizon="24H",
            position=cm_pos, decision_origin=DecisionOrigin.EXTERNAL_POSITION.value,
            max_loss_budget=5_000.0, risk_budget_currency="USDT",
        ),
        cm_snap,
        market_brief=cm_brief,
    )
    assert cm_rev_bad_cur.position_risk_review_block.data["modeled_loss_if_filled_at_sl"]["gross_loss_amount"]["unit"] == "btc"
    assert cm_rev_bad_cur.position_risk_review_block.data["risk_budget_utilization"]["status"] == OutputStatus.INSUFFICIENT_DATA.value

    cm_rev_btc_cur = build_position_risk_review(
        PositionRiskReviewRequest(
            snapshot_digest=cm_snap.snapshot_digest, instrument=BTC_COINM, as_of_utc=as_of, horizon="24H",
            position=cm_pos, decision_origin=DecisionOrigin.EXTERNAL_POSITION.value,
            max_loss_budget=0.5, risk_budget_currency="BTC",
        ),
        cm_snap,
        market_brief=cm_brief,
    )
    assert cm_rev_btc_cur.position_risk_review_block.data["risk_budget_utilization"]["status"] == OutputStatus.VALID.value


# ===========================================================================
# 15-19. P2 PR #2 Targeted Acceptance Remediation Regression Tests (Fixes 1-5)
# ===========================================================================


def test_15_fix1_snapshot_deep_immutability_and_digest_integrity() -> None:
    as_of = "2025-06-01T00:00:00Z"
    bars = _make_symmetric_bars(BTC_UM, "2025-04-26T23:55:00Z", 35 * 288 + 1)
    deriv = _make_fresh_funding_snapshot(BTC_UM, as_of, rate_8h=0.0001)
    req = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H", max_data_age_seconds=900)
    snap = build_shared_market_snapshot(req, bar_series=bars, derivatives_snapshot=deriv)

    orig_digest = snap.snapshot_digest
    orig_brief_json = build_market_risk_brief(req, snap).to_json()

    # Attempt direct and nested mutation on SharedMarketSnapshot.derivatives_context -> MUST raise TypeError
    with pytest.raises(TypeError):
        snap.derivatives_context["status"] = "HACKED"  # type: ignore[index]
    with pytest.raises(TypeError):
        snap.derivatives_context["latest_funding_bps_per_8h"]["value"] = 999.0  # type: ignore[index]
    with pytest.raises(TypeError):
        snap.derivatives_context["provenance"]["source_identity"] = "spoofed"  # type: ignore[index]

    # Mutating caller's original dict after SharedMarketSnapshot construction cannot mutate snapshot
    caller_dict = {"status": "VALID", "nested": {"k": [1, 2]}}
    snap_custom = SharedMarketSnapshot(
        instrument=BTC_UM, as_of_utc=as_of, last_closed_bar_utc=as_of,
        reference_price=60_000.0, reference_price_provenance="OBSERVED_LAST_CLOSED_BAR_CLOSE",
        bar_interval_ms=FIVE_MIN_MS, bars=(), bar_availability_utc=(),
        publication_lag_ms=0, derivatives_context=caller_dict,
        latest_funding_rate_per_8h=None, funding_is_stale=None,
        source_identities=("test",), data_provenance="UNIT_TEST",
        coverage_ratio=1.0, missing_bars=0, is_stale=False,
        max_data_age_seconds=900, freshness_status=FreshnessStatus.FRESH.value,
        historical_replay_mode=True, snapshot_digest="snap_test_immutable",
    )
    caller_dict["status"] = "MUTATED_BY_CALLER"
    caller_dict["nested"]["k"].append(999)
    assert snap_custom.derivatives_context["status"] == "VALID"
    assert snap_custom.derivatives_context["nested"]["k"] == (1, 2)

    # Snapshot and downstream brief output remain byte-for-byte identical
    assert snap.snapshot_digest == orig_digest
    assert build_market_risk_brief(req, snap).to_json() == orig_brief_json

    # Changing max_data_age_seconds changes snapshot_digest
    req_alt_age = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H", max_data_age_seconds=3600)
    snap_alt = build_shared_market_snapshot(req_alt_age, bar_series=bars, derivatives_snapshot=deriv)
    assert snap_alt.snapshot_digest != snap.snapshot_digest


def test_16_fix2_spot_cash_short_suppressed_vs_usdm_symmetric_short() -> None:
    as_of = "2025-06-01T00:00:00Z"
    spot_bars = _make_symmetric_bars(BTC_SPOT, "2025-04-26T23:55:00Z", 35 * 288 + 1)
    um_bars = _make_symmetric_bars(BTC_UM, "2025-04-26T23:55:00Z", 35 * 288 + 1)

    spot_mreq = MarketRiskBriefRequest(instrument=BTC_SPOT, as_of_utc=as_of, horizon="24H")
    spot_snap = build_shared_market_snapshot(spot_mreq, bar_series=spot_bars)
    spot_sg = build_objective_stress_grid(
        StressGridRequest(
            snapshot_digest=spot_snap.snapshot_digest, instrument=BTC_SPOT, as_of_utc=as_of,
            horizon="24H", reference_notional=10_000.0, margin_model=MarginModel.CASH_SPOT.value,
        ),
        spot_snap,
    )
    # Spot cash: Long valid with exact independent oracle (+10% -> +1000, -10% -> -1000), Short suppressed!
    for r in spot_sg.stress_grid_block.data["rows"]:
        assert r["hypothetical_long"]["status"] == OutputStatus.VALID.value
        assert math.isclose(r["hypothetical_long"]["gross_pnl_quote"], 10_000.0 * r["shock_fraction"], abs_tol=1e-2)
        assert r["hypothetical_short"]["status"] == OutputStatus.INSUFFICIENT_DATA.value
        assert "SPOT_CASH_SHORT_UNSUPPORTED" in r["hypothetical_short"]["reason"]
    assert spot_sg.stress_grid_block.data["liquidation_summary"]["hypothetical_short_liquidation"]["status"] == OutputStatus.INSUFFICIENT_DATA.value

    # Spot cash SHORT in PositionRiskReview also cleanly suppressed
    spot_short_rev = build_position_risk_review(
        PositionRiskReviewRequest(
            snapshot_digest=spot_snap.snapshot_digest, instrument=BTC_SPOT, as_of_utc=as_of, horizon="24H",
            position=HypotheticalPosition(
                side="SHORT", entry_price=60_000.0, quantity_base=0.5,
                stop_loss_price=62_000.0, take_profit_price=56_000.0,
                margin_model=MarginModel.CASH_SPOT.value,
            ),
            decision_origin=DecisionOrigin.HYPOTHETICAL_USER_PLAN.value,
        ),
        spot_snap,
    )
    assert spot_short_rev.position_risk_review_block.status == OutputStatus.INSUFFICIENT_DATA.value
    assert "SPOT_CASH_SHORT_UNSUPPORTED" in spot_short_rev.position_risk_review_block.data["reason"]

    # USD-M Perpetual preserves full symmetric Long AND Short calculations
    um_mreq = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H")
    um_snap = build_shared_market_snapshot(um_mreq, bar_series=um_bars)
    um_sg = build_objective_stress_grid(
        StressGridRequest(
            snapshot_digest=um_snap.snapshot_digest, instrument=BTC_UM, as_of_utc=as_of,
            horizon="24H", reference_notional=10_000.0, margin_model=MarginModel.ISOLATED.value,
        ),
        um_snap,
    )
    for r in um_sg.stress_grid_block.data["rows"]:
        assert r["hypothetical_long"]["status"] == OutputStatus.VALID.value
        assert r["hypothetical_short"]["status"] == OutputStatus.VALID.value
        assert math.isclose(r["hypothetical_long"]["gross_pnl_quote"], 10_000.0 * r["shock_fraction"], abs_tol=1e-2)
        assert math.isclose(r["hypothetical_short"]["gross_pnl_quote"], -10_000.0 * r["shock_fraction"], abs_tol=1e-2)


def test_17_fix3_liquidation_status_propagation_isolated_cross_portfolio() -> None:
    as_of = "2025-06-01T00:00:00Z"
    # Constant close = 60,000 for crisp independent liquidation oracle verification
    bars = _make_asymmetric_wick_bars(BTC_UM, "2025-04-26T23:55:00Z", n_days=35, base_price=60_000.0, up_spike=0.02, down_dip=0.02)
    mreq = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H")
    snap = build_shared_market_snapshot(mreq, bar_series=bars)
    assert snap.reference_price == 60_000.0

    # A) Isolated with full valid specs -> VALID, exact independent closed-form oracle:
    #    E=60000, Notional=60000 (Q=1.0), C=6000, mmr=0.004, lf=0.005, entry_cost=0:
    #    Long:  P_liq = (60000 - 6000) / (1 - 0.009) = 54000 / 0.991 = 54490.4137...
    #    Short: P_liq = (60000 + 6000) / (1 + 0.009) = 66000 / 1.009 = 65411.2983...
    sg_iso = build_objective_stress_grid(
        StressGridRequest(
            snapshot_digest=snap.snapshot_digest, instrument=BTC_UM, as_of_utc=as_of, horizon="24H",
            reference_notional=60_000.0, collateral_amount=6_000.0, collateral_currency="USDT",
            margin_model=MarginModel.ISOLATED.value, maintenance_margin_rate=0.004, fee_reserve_amount=0.0,
            mark_price_convention="last_closed_5m_mark_proxy",
            cost_assumptions=CostAssumptions(liquidation_fee_rate=0.005),
        ),
        snap,
    )
    ls_iso = sg_iso.stress_grid_block.data["liquidation_summary"]
    assert ls_iso["status"] == OutputStatus.VALID.value
    assert math.isclose(ls_iso["hypothetical_long_liquidation"]["estimated_liquidation_price"]["value"], 54_000.0 / 0.991, abs_tol=1e-3)
    assert math.isclose(ls_iso["hypothetical_short_liquidation"]["estimated_liquidation_price"]["value"], 66_000.0 / 1.009, abs_tol=1e-3)

    # B) Isolated immediately below maintenance at entry -> INSUFFICIENT_DATA (never VALID!)
    sg_iso_bad = build_objective_stress_grid(
        StressGridRequest(
            snapshot_digest=snap.snapshot_digest, instrument=BTC_UM, as_of_utc=as_of, horizon="24H",
            reference_notional=60_000.0, collateral_amount=100.0, collateral_currency="USDT",
            margin_model=MarginModel.ISOLATED.value, maintenance_margin_rate=0.004, fee_reserve_amount=0.0,
            mark_price_convention="last_closed_5m_mark_proxy",
            cost_assumptions=CostAssumptions(liquidation_fee_rate=0.005),
        ),
        snap,
    )
    ls_bad = sg_iso_bad.stress_grid_block.data["liquidation_summary"]
    assert ls_bad["status"] == OutputStatus.INSUFFICIENT_DATA.value
    assert ls_bad["hypothetical_long_liquidation"]["immediately_below_maintenance_at_entry"] is True

    # C) Cross & Portfolio margin with subset of fields -> MUST propagate INSUFFICIENT_DATA + missing rules!
    for m_model in (MarginModel.CROSS.value, MarginModel.PORTFOLIO.value):
        sg_cp = build_objective_stress_grid(
            StressGridRequest(
                snapshot_digest=snap.snapshot_digest, instrument=BTC_UM, as_of_utc=as_of, horizon="24H",
                reference_notional=60_000.0, collateral_amount=6_000.0, collateral_currency="USDT",
                margin_model=m_model, maintenance_margin_rate=0.004, fee_reserve_amount=0.0,
                mark_price_convention="last_closed_5m_mark_proxy",
                cost_assumptions=CostAssumptions(liquidation_fee_rate=0.005),
            ),
            snap,
        )
        ls_cp = sg_cp.stress_grid_block.data["liquidation_summary"]
        assert ls_cp["status"] == OutputStatus.INSUFFICIENT_DATA.value
        assert "exchange_cross_or_portfolio_margin_offset_rules" in ls_cp["missing_specifications"]
        assert ls_cp["hypothetical_long_liquidation"]["status"] == OutputStatus.INSUFFICIENT_DATA.value
        assert ls_cp["hypothetical_short_liquidation"]["status"] == OutputStatus.INSUFFICIENT_DATA.value


def test_18_fix4_explicit_execution_cost_semantics_missing_vs_zero_vs_complete() -> None:
    as_of = "2025-06-01T00:00:00Z"
    bars = _make_symmetric_bars(BTC_UM, "2025-04-26T23:55:00Z", 35 * 288 + 1)
    mreq = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H")
    snap = build_shared_market_snapshot(mreq, bar_series=bars)
    pos = HypotheticalPosition(
        side="LONG", entry_price=60_000.0, quantity_base=1.0,
        stop_loss_price=58_000.0, take_profit_price=64_000.0,
    )

    # 1) Fee-only (missing slippage & half_spread = None) -> fee-only net VALID, complete_cost_adjusted INSUFFICIENT_DATA
    #    Oracle: gross_loss = 2000; entry_fee = 60000*0.0004 = 24.0; sl_fee = 58000*0.0004 = 23.2 => fee-only net = 2047.2
    rev_fee_only = build_position_risk_review(
        PositionRiskReviewRequest(
            snapshot_digest=snap.snapshot_digest, instrument=BTC_UM, as_of_utc=as_of, horizon="24H",
            position=pos, decision_origin=DecisionOrigin.EXTERNAL_POSITION.value,
            cost_assumptions=CostAssumptions(entry_fee_rate=0.0004, exit_fee_rate=0.0004),
        ),
        snap,
    )
    ml_fo = rev_fee_only.position_risk_review_block.data["modeled_loss_if_filled_at_sl"]
    cb_fo = rev_fee_only.position_risk_review_block.data["execution_cost_burden"]
    assert cb_fo["cost_completeness"] == "FEE_ONLY_MISSING_SLIPPAGE_OR_SPREAD"
    assert cb_fo["complete_cost_adjusted_status"] == OutputStatus.INSUFFICIENT_DATA.value
    assert "entry_slippage_rate" in cb_fo["missing_cost_components"]
    assert "sl_exit_slippage_rate" in cb_fo["missing_cost_components"]
    assert "half_spread_rate" in cb_fo["missing_cost_components"]
    assert math.isclose(ml_fo["net_loss_ex_funding_amount"]["value"], 2_047.2, abs_tol=1e-4)
    assert ml_fo["net_loss_complete_cost_adjusted_ex_funding"]["status"] == OutputStatus.INSUFFICIENT_DATA.value
    assert ml_fo["net_loss_complete_cost_adjusted_ex_funding"]["value"] is None
    assert "MISSING_SLIPPAGE_OR_SPREAD_NOT_MODELED_AS_ZERO" in cb_fo["caveats"]
    assert cb_fo["declared_rates_bps"]["entry_slippage_bps"] is None
    assert cb_fo["declared_rates_bps"]["sl_exit_fee_bps"] == 4.0

    # 2) Explicit zero slippage & zero half-spread -> explicitly labeled COMPLETE_WITH_EXPLICIT_ZERO_SLIPPAGE
    rev_zero_slip = build_position_risk_review(
        PositionRiskReviewRequest(
            snapshot_digest=snap.snapshot_digest, instrument=BTC_UM, as_of_utc=as_of, horizon="24H",
            position=pos, decision_origin=DecisionOrigin.EXTERNAL_POSITION.value,
            cost_assumptions=CostAssumptions(
                entry_fee_rate=0.0004, exit_fee_rate=0.0004,
                entry_slippage_rate=0.0, sl_exit_slippage_rate=0.0, tp_exit_slippage_rate=0.0,
                half_spread_rate=0.0,
            ),
        ),
        snap,
    )
    ml_zs = rev_zero_slip.position_risk_review_block.data["modeled_loss_if_filled_at_sl"]
    cb_zs = rev_zero_slip.position_risk_review_block.data["execution_cost_burden"]
    assert cb_zs["cost_completeness"] == "COMPLETE_WITH_EXPLICIT_ZERO_SLIPPAGE"
    assert cb_zs["explicit_zero_slippage"] is True
    assert cb_zs["complete_cost_adjusted_status"] == OutputStatus.VALID.value
    assert ml_zs["net_loss_complete_cost_adjusted_ex_funding"]["status"] == OutputStatus.VALID.value
    assert math.isclose(ml_zs["net_loss_complete_cost_adjusted_ex_funding"]["value"], 2_047.2, abs_tol=1e-4)

    # 3) Complete non-zero execution costs -> independent hand oracle:
    #    entry_c = 60000*(0.0004 + 0.0002 + 0.0001) = 42.0
    #    sl_c    = 58000*(0.0004 + 0.0003 + 0.0001) = 46.4
    #    net_sl  = 2000.0 + 42.0 + 46.4 = 2088.4
    rev_full = build_position_risk_review(
        PositionRiskReviewRequest(
            snapshot_digest=snap.snapshot_digest, instrument=BTC_UM, as_of_utc=as_of, horizon="24H",
            position=pos, decision_origin=DecisionOrigin.EXTERNAL_POSITION.value,
            cost_assumptions=CostAssumptions(
                entry_fee_rate=0.0004, exit_fee_rate=0.0004,
                entry_slippage_rate=0.0002, sl_exit_slippage_rate=0.0003, tp_exit_slippage_rate=0.0001,
                half_spread_rate=0.0001,
            ),
        ),
        snap,
    )
    ml_fc = rev_full.position_risk_review_block.data["modeled_loss_if_filled_at_sl"]
    cb_fc = rev_full.position_risk_review_block.data["execution_cost_burden"]
    assert cb_fc["cost_completeness"] == "COMPLETE_EXPLICIT_COSTS"
    assert cb_fc["explicit_zero_slippage"] is False
    assert cb_fc["complete_cost_adjusted_status"] == OutputStatus.VALID.value
    assert math.isclose(cb_fc["entry_cost"], 42.0, abs_tol=1e-4)
    assert math.isclose(cb_fc["sl_exit_cost"], 46.4, abs_tol=1e-4)
    assert math.isclose(cb_fc["sl_branch_total_cost"], 88.4, abs_tol=1e-4)
    assert math.isclose(cb_fc["sl_cost_pct_of_gross_sl_loss"], 4.42, abs_tol=1e-4)
    assert cb_fc["declared_rates_bps"] == {
        "entry_fee_bps": 4.0,
        "sl_exit_fee_bps": 4.0,
        "tp_exit_fee_bps": 4.0,
        "entry_slippage_bps": 2.0,
        "sl_exit_slippage_bps": 3.0,
        "tp_exit_slippage_bps": 1.0,
        "half_spread_bps": 1.0,
    }
    assert math.isclose(ml_fc["net_loss_complete_cost_adjusted_ex_funding"]["value"], 2_088.4, abs_tol=1e-4)


def test_19_fix5_canonical_numeric_hash_nonfinite_zero_coinm_and_partial_telemetry() -> None:
    as_of = "2025-06-01T00:00:00Z"

    # A) Equivalent numeric inputs canonicalize to identical digests (10000 == 10000.0, -0.0 == 0 == 0.0)
    assert canonical_sha256({"a": 10_000, "b": 0}) == canonical_sha256({"a": 10_000.0, "b": -0.0})
    sg_int = StressGridRequest(snapshot_digest="snap_1", instrument=BTC_UM, as_of_utc=as_of, horizon="24H", reference_notional=10_000)
    sg_flt = StressGridRequest(snapshot_digest="snap_1", instrument=BTC_UM, as_of_utc=as_of, horizon="24H", reference_notional=10_000.0)
    assert sg_int.request_digest == sg_flt.request_digest

    pr_int = PositionRiskReviewRequest(
        snapshot_digest="snap_1", instrument=BTC_UM, as_of_utc=as_of, horizon="24H",
        position=HypotheticalPosition(side="LONG", entry_price=60_000, quantity_base=1),
        decision_origin=DecisionOrigin.EXTERNAL_POSITION.value,
        max_loss_budget=2_000, risk_budget_currency="USDT",
    )
    pr_flt = PositionRiskReviewRequest(
        snapshot_digest="snap_1", instrument=BTC_UM, as_of_utc=as_of, horizon="24H",
        position=HypotheticalPosition(side="LONG", entry_price=60_000.0, quantity_base=1.0),
        decision_origin=DecisionOrigin.EXTERNAL_POSITION.value,
        max_loss_budget=2_000.0, risk_budget_currency="USDT",
    )
    assert pr_int.request_digest == pr_flt.request_digest

    # B) Reject non-finite inputs across contracts, hashing, and DerivativesSnapshot
    with pytest.raises(ValueError, match="Non-finite"):
        canonical_sha256({"x": float("nan")})
    with pytest.raises(ValueError, match="finite"):
        StressGridRequest(snapshot_digest="snap_1", instrument=BTC_UM, as_of_utc=as_of, horizon="24H", reference_notional=float("inf"))
    bad_deriv = DerivativesSnapshot(
        instrument=BTC_UM, source_identity="bad", data_provenance="UNIT_TEST",
        observed_at_utc=as_of, available_at_utc=as_of, open_interest_base=float("nan"),
    )
    mreq = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H")
    with pytest.raises(ValueError, match="finite"):
        build_shared_market_snapshot(mreq, derivatives_snapshot=bad_deriv)

    # C) Reject inverse COIN-M quantities that round to 0 contracts
    with pytest.raises(ValueError, match="rounds to 0 contracts"):
        StressGridRequest(
            snapshot_digest="snap_1", instrument=BTC_COINM, as_of_utc=as_of, horizon="24H",
            reference_notional=50.0, contract_size_usd=100.0,
        )
    with pytest.raises(ValueError, match="rounds to 0 contracts"):
        PositionRiskReviewRequest(
            snapshot_digest="snap_1", instrument=BTC_COINM, as_of_utc=as_of, horizon="24H",
            position=HypotheticalPosition(
                side="SHORT", entry_price=60_000.0, notional_usd=99.0, contract_size_usd=100.0,
            ),
            decision_origin=DecisionOrigin.EXTERNAL_POSITION.value,
        )
    with pytest.raises(ValueError, match="rounds to 0 contracts"):
        PositionRiskReviewRequest(
            snapshot_digest="snap_1", instrument=BTC_COINM, as_of_utc=as_of, horizon="24H",
            position=HypotheticalPosition(
                side="SHORT", entry_price=60_000.0, collateral_amount=0.001, contract_size_usd=100.0,
            ),
            decision_origin=DecisionOrigin.EXTERNAL_POSITION.value,
        )

    # D) Preserve valid independent OI, basis, and DVOL telemetry when funding observations are missing!
    bars = _make_symmetric_bars(BTC_UM, "2025-04-26T23:55:00Z", 35 * 288 + 1)
    deriv_no_funding = DerivativesSnapshot(
        instrument=BTC_UM,
        source_identity="oi_basis_dvol_only",
        data_provenance="UNIT_TEST",
        observed_at_utc=as_of,
        available_at_utc=as_of,
        funding_observations=(),  # missing funding!
        mark_price=60_012.0,
        index_price=60_000.0,     # basis = (60012/60000 - 1)*10000 = +2.0 bps exact!
        open_interest_base=85_000.0,
        dvol_30d_pct=52.5,
    )
    snap_nf = build_shared_market_snapshot(mreq, bar_series=bars, derivatives_snapshot=deriv_no_funding)
    brief_nf = build_market_risk_brief(mreq, snap_nf)
    dc = brief_nf.derivatives_context_block.data
    assert dc["funding_status"] == OutputStatus.INSUFFICIENT_DATA.value
    assert dc["latest_funding_rate_per_8h"]["status"] == OutputStatus.INSUFFICIENT_DATA.value
    assert dc["partial_telemetry_available"] is True
    assert dc["mark_index_basis_bps"]["status"] == OutputStatus.VALID.value
    assert math.isclose(dc["mark_index_basis_bps"]["value"], 2.0, abs_tol=1e-4)
    assert dc["open_interest_base"]["status"] == OutputStatus.VALID.value
    assert dc["open_interest_base"]["value"] == 85_000.0
    assert dc["dvol_30d_pct"]["status"] == OutputStatus.VALID.value
    assert dc["dvol_30d_pct"]["value"] == 52.5



# 20. Missing raw telemetry timestamp fails closed without affecting independent funding.


def test_20_missing_telemetry_timestamp_fails_closed() -> None:
    as_of = "2025-06-01T00:00:00Z"
    bars = _make_symmetric_bars(BTC_UM, "2025-04-26T23:55:00Z", 35 * 288 + 1)
    req = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H")
    baseline = build_market_risk_brief(req, build_shared_market_snapshot(
        req, bar_series=bars, derivatives_snapshot=_make_fresh_funding_snapshot(BTC_UM, as_of)))
    ms = parse_utc_iso_to_ms(as_of)
    funding = FundingObservation(
        instrument=BTC_UM, funding_time_ms=ms-3600000, available_at_ms=ms-3540000,
        funding_rate_per_8h=0.0001, funding_interval_hours=8.0,
        source_identity="funding_own_timestamp", data_provenance="UNIT_TEST",
    )
    for obs, avail in ((None, None), (as_of, None), (as_of, "")):
        raw = DerivativesSnapshot(
            instrument=BTC_UM, source_identity="raw_without_available_at", data_provenance="UNIT_TEST",
            observed_at_utc=obs, available_at_utc=avail, funding_observations=(funding,),
            mark_price=60012., index_price=60000., open_interest_base=85000., dvol_30d_pct=52.5,
        )
        brief = build_market_risk_brief(req, build_shared_market_snapshot(req, bar_series=bars, derivatives_snapshot=raw))
        d = brief.derivatives_context_block.data
        assert brief.realized_volatility_block.status == OutputStatus.VALID.value
        assert brief.historical_excursion_block.data == baseline.historical_excursion_block.data
        assert d["raw_telemetry_availability_status"] == OutputStatus.INSUFFICIENT_DATA.value
        assert "MISSING_AVAILABILITY_TIMESTAMP" in d["availability_caveats"]
        assert d.get("mark_price") is None and d.get("index_price") is None
        for k in ("mark_index_basis_bps", "open_interest_base", "dvol_30d_pct"):
            assert d[k]["status"] == OutputStatus.INSUFFICIENT_DATA.value
            assert d[k]["value"] is None
            assert "MISSING_AVAILABILITY_TIMESTAMP" in d[k]["caveats"]
        assert d["funding_status"] == OutputStatus.VALID.value


# 21. Four P2 outputs require runtime code version lineage.


def test_21_p2_reports_emit_code_version_lineage(monkeypatch: pytest.MonkeyPatch) -> None:
    as_of = "2025-06-01T00:00:00Z"
    monkeypatch.setenv("BESTTIME_CODE_VERSION", "  p2-test-build  ")
    monkeypatch.setenv("GITHUB_SHA", "github-sha-test")
    assert resolve_code_version("  explicit-build  ") == "explicit-build"
    assert resolve_code_version() == "p2-test-build"
    bars = _make_symmetric_bars(BTC_UM, "2025-04-26T23:55:00Z", 35 * 288 + 1)
    req = MarketRiskBriefRequest(instrument=BTC_UM, as_of_utc=as_of, horizon="24H")
    snap = build_shared_market_snapshot(req, bar_series=bars)
    brief = build_market_risk_brief(req, snap)
    sg = build_objective_stress_grid(StressGridRequest(
        snapshot_digest=snap.snapshot_digest, instrument=BTC_UM,
        as_of_utc=as_of, horizon="24H"), snap, market_brief=brief)
    rev = build_position_risk_review(PositionRiskReviewRequest(
        snapshot_digest=snap.snapshot_digest, instrument=BTC_UM, as_of_utc=as_of, horizon="24H",
        position=HypotheticalPosition(side="LONG", entry_price=60000.0, quantity_base=0.5,
                                    stop_loss_price=58000.0, take_profit_price=64000.0),
        decision_origin=DecisionOrigin.EXTERNAL_POSITION.value), snap, market_brief=brief)
    opp = evaluate_opportunity_request(OpportunityCheckRequest(
        instrument=BTC_UM, as_of_utc=as_of, horizon="24H"))
    for report in (brief, sg, rev, opp):
        assert report.code_version == "p2-test-build"
        assert report.to_dict()["code_version"] == "p2-test-build"
        assert json.loads(report.to_json())["code_version"] == "p2-test-build"
        assert report.code_version != "d1fad3df4fec30cd86d945cf28b66b4b749cfff0"
        with pytest.raises(ValueError, match="code_version"):
            replace(report, code_version="")
    monkeypatch.delenv("BESTTIME_CODE_VERSION")
    assert resolve_code_version() == "github-sha-test"
    monkeypatch.delenv("GITHUB_SHA")
    assert resolve_code_version().strip()
