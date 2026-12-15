"""P2 Read-Only CLI for Market Risk Intelligence, Objective Stress Grid & Optional Position Review.

Strictly read-only standalone CLI entry point so existing ``pit_research.market_brief``
default and P1 ``--risk-profile`` behavior remain completely untouched.

Subcommands:
  - ``market-brief``       (P2-A: position-free market risk intelligence)
  - ``stress-grid``        (P2-B: symmetric direction-neutral stress grid)
  - ``position-review``    (P2-C: optional review of externally supplied decision)
  - ``opportunity-status`` (explicit abstention -> NO_VALIDATED_OPPORTUNITY)

Zero DB writes, zero HAR-RV forward access, zero external network calls, zero trading execution.
"""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

from .p2_contracts import (
    DecisionOrigin,
    MarketRiskBriefAssessment,
    MarketRiskBriefRequest,
    OpportunityCheckRequest,
    P2_DEFAULT_SYMMETRIC_SHOCK_GRID,
    PositionRiskReviewAssessment,
    PositionRiskReviewRequest,
    StressGridAssessment,
    StressGridRequest,
)
from .p2_engine import (
    build_market_risk_brief,
    build_objective_stress_grid,
    build_position_risk_review,
    evaluate_opportunity_request,
    load_shared_market_snapshot,
)
from .risk_contract import (
    CostAssumptions,
    HypotheticalPosition,
    InstrumentIdentity,
    OutputStatus,
)


def _bps_to_rate(val: float | None) -> float | None:
    return (val / 10_000.0) if val is not None else None


def _add_common_market_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--venue", required=True, type=str)
    p.add_argument("--instrument-type", required=True, choices=["spot", "usd_m_perpetual", "coin_m_delivery"])
    p.add_argument("--symbol", required=True, type=str)
    p.add_argument("--as-of-utc", required=True, type=str)
    p.add_argument("--horizon", choices=["4H", "24H", "72H"], default="24H")
    p.add_argument("--max-data-age-seconds", type=int, default=900)
    p.add_argument("--lookback-days", type=int, default=365)
    p.add_argument("--exports-root", type=Path, default=None)
    p.add_argument("--evidence-root", type=Path, default=None)
    p.add_argument("--operational-mode", action="store_true")
    p.add_argument("--format", choices=["text", "json"], default="text")


def _add_cost_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--entry-fee-bps", type=float, default=None)
    p.add_argument("--exit-fee-bps", type=float, default=None)
    p.add_argument("--tp-exit-fee-bps", type=float, default=None)
    p.add_argument("--sl-exit-fee-bps", type=float, default=None)
    p.add_argument("--entry-slippage-bps", type=float, default=None)
    p.add_argument("--tp-exit-slippage-bps", type=float, default=None)
    p.add_argument("--sl-exit-slippage-bps", type=float, default=None)
    p.add_argument("--half-spread-bps", type=float, default=None)
    p.add_argument("--liq-fee-bps", type=float, default=None)
    p.add_argument("--funding-rate-bps-8h", type=float, default=None)
    p.add_argument("--holding-hours", type=float, default=None)


def _extract_costs(args: argparse.Namespace) -> CostAssumptions | None:
    fields = (
        args.entry_fee_bps, args.exit_fee_bps, args.tp_exit_fee_bps, args.sl_exit_fee_bps,
        args.entry_slippage_bps, args.tp_exit_slippage_bps, args.sl_exit_slippage_bps,
        args.half_spread_bps, args.liq_fee_bps, args.funding_rate_bps_8h, args.holding_hours,
    )
    if not any(v is not None for v in fields):
        return None
    return CostAssumptions(
        entry_fee_rate=_bps_to_rate(args.entry_fee_bps),
        exit_fee_rate=_bps_to_rate(args.exit_fee_bps),
        tp_exit_fee_rate=_bps_to_rate(args.tp_exit_fee_bps),
        sl_exit_fee_rate=_bps_to_rate(args.sl_exit_fee_bps),
        entry_slippage_rate=_bps_to_rate(args.entry_slippage_bps),
        tp_exit_slippage_rate=_bps_to_rate(args.tp_exit_slippage_bps),
        sl_exit_slippage_rate=_bps_to_rate(args.sl_exit_slippage_bps),
        half_spread_rate=_bps_to_rate(args.half_spread_bps),
        liquidation_fee_rate=_bps_to_rate(args.liq_fee_bps),
        holding_funding_rate_per_8h=_bps_to_rate(args.funding_rate_bps_8h),
        holding_hours=args.holding_hours,
    )


def render_market_risk_brief_text(res: MarketRiskBriefAssessment) -> str:
    d = res.to_dict()
    ss = d["snapshot_summary"]
    lines = [
        f"=== P2-A Market Risk Intelligence ({d['as_of_utc']}) ===",
        f"Instrument: {res.instrument.canonical_key} | Horizon: {d['horizon']} | Overall: {d['overall_validity']} | Scope: {d['assessment_scope']}",
        f"Opportunity: {d['opportunity_status']} | Snapshot: {d['snapshot_digest'][:20]}... | Freshness: {ss['freshness_status']} | RefPrice: {ss['reference_price']}",
    ]
    rv = d["realized_volatility_block"]
    lines.append(f"\n[Realized Volatility] status={rv['status']}")
    if rv["status"] == OutputStatus.VALID.value:
        pct = (rv["data"].get("historical_rv_percentile_context") or {}).get("current_rv_percentile_rank") or {}
        lines.append(
            f"  AnnVol={rv['data']['realized_vol_annualized_pct']['value']}% | "
            f"RV_Percentile={pct.get('value')}%"
        )
    exc = d["historical_excursion_block"]
    lines.append(f"\n[Historical Up/Down Excursions] status={exc['status']}")
    if exc["status"] == OutputStatus.VALID.value:
        up = exc["data"]["distributions"]["max_up_excursion"]
        dn = exc["data"]["distributions"]["max_down_excursion"]
        lines.append(f"  Window: {exc['data']['historical_period_start_utc']}..{exc['data']['historical_period_end_utc']} (n_nonov={exc['data']['effective_non_overlapping_count']})")
        lines.append(f"  Upward:   P50={up['p50']['value']*100:.2f}% P75={up['p75']['value']*100:.2f}% P90={up['p90']['value']*100:.2f}% P95={up['p95']['value']*100:.2f}%")
        lines.append(f"  Downward: P50={dn['p50']['value']*100:.2f}% P75={dn['p75']['value']*100:.2f}% P90={dn['p90']['value']*100:.2f}% P95={dn['p95']['value']*100:.2f}%")
    ew = d["ewma_reference_block"]
    lines.append(f"\n[EWMA Reference] status={ew['status']}")
    if ew["status"] == OutputStatus.BASELINE_ONLY.value:
        lines.append(f"  EWMA AnnVol [BASELINE_ONLY]: {ew['data']['ewma_annualized_vol_pct_reference']['value']}%")
    dc = d["derivatives_context_block"]
    lines.append(f"\n[Derivatives Telemetry] status={dc['status']}")
    if dc["status"] == OutputStatus.VALID.value and "latest_funding_bps_per_8h" in dc["data"]:
        lines.append(f"  Funding: {dc['data']['latest_funding_bps_per_8h']['value']} bps/8h")
    return "\n".join(lines)


def render_stress_grid_text(res: StressGridAssessment) -> str:
    d = res.to_dict()
    lines = [
        f"=== P2-B Objective Stress Grid ({d['as_of_utc']}) ===",
        f"Instrument: {res.instrument.canonical_key} | Horizon: {d['horizon']} | Overall: {d['overall_validity']} | Opportunity: {d['opportunity_status']}",
        f"Snapshot: {d['snapshot_digest'][:20]}... | RefPrice: {d['snapshot_summary']['reference_price']}",
    ]
    sg = d["stress_grid_block"]
    if sg["status"] == OutputStatus.VALID.value:
        for row in sg["data"]["rows"]:
            ex = row["historical_exceedance"]
            ex_txt = (
                f"{ex['numerator']}/{ex['denominator']} ({ex['frequency']*100:.1f}%)"
                if ex.get("status") == OutputStatus.VALID.value else "N/A"
            )
            hl = row["hypothetical_long"]
            hs = row["hypothetical_short"]
            pnl_txt = ""
            if hl and hs:
                if hs.get("status") == OutputStatus.INSUFFICIENT_DATA.value and "gross_pnl_quote" in hl:
                    pnl_txt = f" | HypLong={hl['gross_pnl_quote']:+.2f} HypShort=UNSUPPORTED(cash_spot)"
                elif "gross_pnl_quote" in hl and "gross_pnl_quote" in hs:
                    pnl_txt = f" | HypLong={hl['gross_pnl_quote']:+.2f} HypShort={hs['gross_pnl_quote']:+.2f}"
                elif "gross_pnl_btc" in hl and "gross_pnl_btc" in hs:
                    pnl_txt = f" | HypLong={hl['gross_pnl_btc']:+.6f}BTC HypShort={hs['gross_pnl_btc']:+.6f}BTC"
            lines.append(f"  {row['shock_pct']:+6.1f}% -> {row['shocked_price']:>10.2f} | HistExceed={ex_txt}{pnl_txt}")
        lines.append(f"  Liquidation Summary: {sg['data']['liquidation_summary']['status']}")
    else:
        lines.append(f"  Status: {sg['status']} ({sg['data'].get('reason', 'n/a')})")
    return "\n".join(lines)


def render_position_review_text(res: PositionRiskReviewAssessment) -> str:
    d = res.to_dict()
    pr = d["position_risk_review_block"]["data"]
    ml = pr["modeled_loss_if_filled_at_sl"]
    adv = d["side_specific_adverse_excursion_block"]
    lines = [
        f"=== P2-C Optional Position Risk Review ({d['as_of_utc']}) ===",
        f"Instrument: {res.instrument.canonical_key} | Horizon: {d['horizon']} | Origin: {d['decision_origin']} (user-declared)",
        f"Overall: {d['overall_validity']} | Scope: {d['assessment_scope']} | Opportunity: {d['opportunity_status']}",
        f"MODELED_LOSS_IF_FILLED_AT_SL: gross={ml['gross_loss_amount']['value']} | net_ex_funding={ml['net_loss_ex_funding_amount']['value']} | net_funding_adj={ml['net_loss_funding_adjusted_amount']['value']} ({ml['gross_loss_amount']['unit']})",
        f"Risk Budget: {pr['risk_budget_utilization'].get('status')} | Liquidation-Before-SL Warning: {pr['liquidation_before_sl_warning'].get('warning_triggered')} ({pr['liquidation_before_sl_warning'].get('status')})",
        f"Side-Specific Adverse Excursion ({adv['data'].get('adverse_direction')}): status={adv['status']}",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Strictly read-only P2 Market Risk Intelligence CLI.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_mb = sub.add_parser("market-brief", help="P2-A position-free Market Risk Intelligence")
    _add_common_market_args(p_mb)

    p_sg = sub.add_parser("stress-grid", help="P2-B symmetric direction-neutral Stress Grid")
    _add_common_market_args(p_sg)
    p_sg.add_argument("--reference-notional", type=float, default=None)
    p_sg.add_argument("--collateral-amount", type=float, default=None)
    p_sg.add_argument("--collateral-currency", type=str, default=None)
    p_sg.add_argument("--margin-model", choices=["cash_spot", "isolated", "cross", "portfolio"], default="isolated")
    p_sg.add_argument("--mmr", type=float, default=None)
    p_sg.add_argument("--fee-reserve", type=float, default=None)
    p_sg.add_argument("--contract-size-usd", type=float, default=None)
    p_sg.add_argument("--mark-price-convention", type=str, default=None)
    _add_cost_args(p_sg)

    p_pr = sub.add_parser("position-review", help="P2-C optional Position Risk Review")
    _add_common_market_args(p_pr)
    p_pr.add_argument("--decision-origin", required=True, choices=[d.value for d in DecisionOrigin])
    p_pr.add_argument("--side", required=True, choices=["LONG", "SHORT"])
    p_pr.add_argument("--entry-price", required=True, type=float)
    p_pr.add_argument("--quantity-base", type=float, default=None)
    p_pr.add_argument("--notional-usd", type=float, default=None)
    p_pr.add_argument("--stop-loss", type=float, default=None)
    p_pr.add_argument("--take-profit", type=float, default=None)
    p_pr.add_argument("--margin-model", choices=["cash_spot", "isolated", "cross", "portfolio"], default="isolated")
    p_pr.add_argument("--leverage", type=float, default=None)
    p_pr.add_argument("--collateral-currency", type=str, default=None)
    p_pr.add_argument("--collateral-amount", type=float, default=None)
    p_pr.add_argument("--mmr", type=float, default=None)
    p_pr.add_argument("--fee-reserve", type=float, default=None)
    p_pr.add_argument("--contract-size-usd", type=float, default=None)
    p_pr.add_argument("--mark-price-convention", type=str, default=None)
    p_pr.add_argument("--max-loss-budget", type=float, default=None)
    p_pr.add_argument("--risk-budget-currency", type=str, default=None)
    _add_cost_args(p_pr)

    p_opp = sub.add_parser("opportunity-status", help="Explicit trade direction/entry inquiry -> NO_VALIDATED_OPPORTUNITY")
    p_opp.add_argument("--venue", required=True, type=str)
    p_opp.add_argument("--instrument-type", required=True, choices=["spot", "usd_m_perpetual", "coin_m_delivery"])
    p_opp.add_argument("--symbol", required=True, type=str)
    p_opp.add_argument("--as-of-utc", required=True, type=str)
    p_opp.add_argument("--horizon", choices=["4H", "24H", "72H"], default="24H")
    p_opp.add_argument("--format", choices=["text", "json"], default="text")

    args = ap.parse_args(argv)
    inst = InstrumentIdentity(venue=args.venue, instrument_type=args.instrument_type, symbol=args.symbol)

    if args.cmd == "opportunity-status":
        res = evaluate_opportunity_request(
            OpportunityCheckRequest(instrument=inst, as_of_utc=args.as_of_utc, horizon=args.horizon)
        )
        print(res.to_json() if args.format == "json" else f"{res.opportunity_status}: {res.abstention_reason}")
        return 0

    mreq = MarketRiskBriefRequest(
        instrument=inst,
        as_of_utc=args.as_of_utc,
        horizon=args.horizon,
        max_data_age_seconds=args.max_data_age_seconds,
        historical_replay_mode=not args.operational_mode,
        lookback_days=args.lookback_days,
    )
    snap = load_shared_market_snapshot(mreq, exports_root=args.exports_root, evidence_root=args.evidence_root)
    brief = build_market_risk_brief(mreq, snap)

    if args.cmd == "market-brief":
        print(brief.to_json() if args.format == "json" else render_market_risk_brief_text(brief))
        return 0

    if args.cmd == "stress-grid":
        sg_req = StressGridRequest(
            snapshot_digest=snap.snapshot_digest,
            instrument=inst,
            as_of_utc=snap.as_of_utc,
            horizon=args.horizon,
            shock_grid=P2_DEFAULT_SYMMETRIC_SHOCK_GRID,
            reference_notional=args.reference_notional,
            collateral_amount=args.collateral_amount,
            collateral_currency=args.collateral_currency,
            margin_model=args.margin_model,
            maintenance_margin_rate=args.mmr,
            fee_reserve_amount=args.fee_reserve,
            contract_size_usd=args.contract_size_usd,
            mark_price_convention=args.mark_price_convention,
            cost_assumptions=_extract_costs(args),
        )
        sg = build_objective_stress_grid(sg_req, snap, market_brief=brief)
        print(sg.to_json() if args.format == "json" else render_stress_grid_text(sg))
        return 0

    if args.cmd == "position-review":
        pos = HypotheticalPosition(
            side=args.side,
            entry_price=args.entry_price,
            quantity_base=args.quantity_base,
            notional_usd=args.notional_usd,
            stop_loss_price=args.stop_loss,
            take_profit_price=args.take_profit,
            margin_model=args.margin_model,
            leverage=args.leverage,
            collateral_currency=args.collateral_currency,
            collateral_amount=args.collateral_amount,
            maintenance_margin_rate=args.mmr,
            fee_reserve_amount=args.fee_reserve,
            contract_size_usd=args.contract_size_usd,
            mark_price_convention=args.mark_price_convention,
        )
        pr_req = PositionRiskReviewRequest(
            snapshot_digest=snap.snapshot_digest,
            instrument=inst,
            as_of_utc=snap.as_of_utc,
            horizon=args.horizon,
            position=pos,
            decision_origin=args.decision_origin,
            max_loss_budget=args.max_loss_budget,
            risk_budget_currency=args.risk_budget_currency,
            cost_assumptions=_extract_costs(args),
        )
        rev = build_position_risk_review(pr_req, snap, market_brief=brief)
        print(rev.to_json() if args.format == "json" else render_position_review_text(rev))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
