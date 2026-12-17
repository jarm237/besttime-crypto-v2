"""P3.3 local-only field validation. Computes P2 reports from REAL local evidence.

No synthetic bars, no BTC-to-ETH substitution, no network, no account access,
no HAR-RV outcomes. This never declares browser acceptance automatically.
Generated files stay in git-ignored p3_field_output/ unless --out-dir changes it.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from .p2_contracts import (
    DecisionOrigin,
    MarketRiskBriefRequest,
    PositionRiskReviewRequest,
    StressGridRequest,
)
from .p2_engine import (
    build_market_risk_brief,
    build_objective_stress_grid,
    build_position_risk_review,
    build_shared_market_snapshot,
    load_shared_market_snapshot,
)
from .risk_contract import (
    CostAssumptions,
    HypotheticalPosition,
    InstrumentIdentity,
)
from .native_pit_bars import load_native_pit_bars
from .risk_geometry import load_local_historical_bars
from .web_export import build_web_bundle, write_web_bundle


BTC = InstrumentIdentity("binance_um", "usd_m_perpetual", "BTCUSDT")
ETH = InstrumentIdentity("binance_um", "usd_m_perpetual", "ETHUSDT")
ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class FieldCase:
    code: str
    status: str
    checks: dict[str, bool]
    note: str
    file: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "case": self.code,
            "status": self.status,
            "checks": self.checks,
            "note": self.note,
            "file": self.file,
        }


def _check_valid_block(report: Any, name: str) -> bool:
    return getattr(report, name).status == "VALID"


def _metric_valid(value: Any) -> bool:
    return isinstance(value, dict) and value.get("status") == "VALID" and value.get("value") is not None


def evaluate_full_case(snapshot: Any, brief: Any, stress: Any) -> dict[str, bool]:
    return {
        "closed_reference_price_fresh": snapshot.freshness_status == "FRESH" and snapshot.reference_price is not None,
        "native_price_provenance": snapshot.reference_price_provenance == "NATIVE_PIT_LAST_CLOSED_BAR_CLOSE",
        "historical_volatility_candid": brief.realized_volatility_block.status in ("VALID", "INSUFFICIENT_DATA"),
        "historical_excursion_candid": brief.historical_excursion_block.status in ("VALID", "INSUFFICIENT_DATA"),
        "symmetric_stress_valid": _check_valid_block(stress, "stress_grid_block") and len(
            stress.stress_grid_block.data.get("rows", [])
        ) == 8,
        "derivatives_context_available": _check_valid_block(brief, "derivatives_context_block"),
    }


def evaluate_partial_case(snapshot: Any, brief: Any, stress: Any) -> dict[str, bool]:
    ctx = brief.derivatives_context_block
    return {
        "real_btc_bars_available": bool(snapshot.bars) and snapshot.instrument == BTC,
        "fresh_reference_price": snapshot.freshness_status == "FRESH",
        "historical_volatility_honest": brief.realized_volatility_block.status in ("VALID", "INSUFFICIENT_DATA"),
        "historical_excursion_honest": brief.historical_excursion_block.status in ("VALID", "INSUFFICIENT_DATA"),
        "stress_still_valid": _check_valid_block(stress, "stress_grid_block"),
        "derivatives_really_missing": ctx.status == "INSUFFICIENT_DATA",
    }


def evaluate_stale_case(snapshot: Any, stress: Any) -> dict[str, bool]:
    return {
        "explicit_stale_status": snapshot.freshness_status == "STALE",
        "no_reference_price_leaked": snapshot.reference_price is None,
        "stress_fails_closed": stress.stress_grid_block.status == "INSUFFICIENT_DATA"
        and not stress.stress_grid_block.data.get("rows"),
    }


def _reports(request: MarketRiskBriefRequest, snap: Any, *, notional: float | None = None) -> tuple[Any, Any]:
    brief = build_market_risk_brief(request, snap)
    stress = build_objective_stress_grid(
        StressGridRequest(
            snapshot_digest=snap.snapshot_digest,
            instrument=request.instrument,
            as_of_utc=snap.as_of_utc,
            horizon=request.horizon,
            reference_notional=notional,
        ),
        snap,
        market_brief=brief,
    )
    return brief, stress


def _save(
    output_dir: Path,
    name: str,
    brief: Any,
    stress: Any,
    review: Any | None = None,
) -> str:
    output = output_dir / (name + ".json")
    write_web_bundle(build_web_bundle(brief, stress, review), output)
    return output.name


def _status(checks: dict[str, bool]) -> str:
    return "DATA_CHECK_PASS" if checks and all(checks.values()) else "DATA_CHECK_BLOCKED"


def _positive_optional(value: float | None, name: str) -> float | None:
    if value is not None and value <= 0:
        raise ValueError(f"{name} must be positive")
    return value


def _position_from_args(args: argparse.Namespace) -> HypotheticalPosition:
    """Preserve explicitly declared liquidation assumptions; never invent mark convention."""
    return HypotheticalPosition(
        side=args.side, entry_price=args.entry_price,
        quantity_base=args.quantity_base, stop_loss_price=args.stop_loss,
        take_profit_price=args.take_profit, margin_model="isolated",
        collateral_amount=args.collateral, collateral_currency="USDT",
        maintenance_margin_rate=args.maintenance_margin_rate,
        mark_price_convention=args.mark_price_convention,
    )


def run_field_validation(args: argparse.Namespace) -> dict[str, Any]:
    archive = args.exports_root.resolve() if args.exports_root is not None else None
    pit_root = args.pit_root.resolve() if args.pit_root is not None else None
    output_dir = args.out_dir.resolve()
    if archive is not None and not archive.is_dir():
        raise ValueError("Không tìm thấy thư mục archive. Kiểm tra --exports-root.")
    if args.mode == "native-pit":
        if pit_root is None or not (pit_root / "manifest.db").is_file():
            raise ValueError("Native-PIT cần --pit-root trỏ đến thư mục chứa manifest.db.")
    elif archive is None:
        raise ValueError("Chế độ historical cần --exports-root chứa ZIP archive.")
    # Browser-public files are NOT an acceptable destination for position scenarios.
    if output_dir == ROOT / "web" / "public" / "data" or (
        ROOT / "web" / "public" / "data"
    ) in output_dir.parents:
        raise ValueError("Không xuất báo cáo cá nhân vào web/public/data.")
    _positive_optional(args.reference_notional, "reference_notional")
    replay = args.mode == "historical"
    # Never peg operational evaluation to the last recorded capture: that
    # would make a stale collector appear fresh. Use actual current UTC.
    today_utc = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    if not replay:
        args.btc_as_of = args.btc_as_of or today_utc
        args.eth_as_of = args.eth_as_of or args.btc_as_of
    elif not args.btc_as_of:
        raise ValueError("Historical replay requires explicit --btc-as-of.")
    elif not args.eth_as_of:
        args.eth_as_of = args.btc_as_of
    output_dir.mkdir(parents=True, exist_ok=True)
    results: list[FieldCase] = []

    def make_request(instrument: InstrumentIdentity, at: str, age: int) -> MarketRiskBriefRequest:
        return MarketRiskBriefRequest(
            instrument=instrument,
            as_of_utc=at,
            horizon=args.horizon,
            max_data_age_seconds=age,
            historical_replay_mode=replay,
            lookback_days=args.lookback_days,
        )

    def from_sources(request: MarketRiskBriefRequest) -> Any:
        return load_shared_market_snapshot(
            request,
            exports_root=archive,
            evidence_root=pit_root if not replay else None,
        )

    # FT-01: one immutable BTC snapshot reused by market brief and stress.
    btc_request = make_request(BTC, args.btc_as_of, args.max_data_age_seconds)
    btc_snapshot = from_sources(btc_request)
    btc_brief, btc_stress = _reports(btc_request, btc_snapshot, notional=args.reference_notional)
    ft01 = evaluate_full_case(btc_snapshot, btc_brief, btc_stress)
    results.append(FieldCase(
        "FT-01", _status(ft01), ft01,
        "Native-PIT price and P2 telemetry checked independently. Archive is optional; missing derivatives is NOT treated as valid.",
        _save(output_dir, "FT-01-BTC-full", btc_brief, btc_stress),
    ))

    # FT-02: exact same BTC snapshot; position never inferred from account.
    pos_values = (args.entry_price, args.quantity_base, args.stop_loss, args.take_profit, args.collateral)
    if not all(v is not None for v in pos_values):
        results.append(FieldCase(
            "FT-02", "NOT_RUN", {},
            "Need explicit --entry-price --quantity-base --stop-loss --take-profit --collateral. No invented position.",
        ))
    else:
        fee_values = (
            args.entry_fee_bps, args.exit_fee_bps, args.entry_slippage_bps,
            args.sl_exit_slippage_bps, args.tp_exit_slippage_bps,
            args.half_spread_bps, args.liquidation_fee_bps,
        )
        costs = None
        if any(x is not None for x in fee_values):
            costs = CostAssumptions(
                entry_fee_rate=args.entry_fee_bps / 10_000 if args.entry_fee_bps is not None else None,
                exit_fee_rate=args.exit_fee_bps / 10_000 if args.exit_fee_bps is not None else None,
                entry_slippage_rate=args.entry_slippage_bps / 10_000 if args.entry_slippage_bps is not None else None,
                sl_exit_slippage_rate=args.sl_exit_slippage_bps / 10_000 if args.sl_exit_slippage_bps is not None else None,
                tp_exit_slippage_rate=args.tp_exit_slippage_bps / 10_000 if args.tp_exit_slippage_bps is not None else None,
                half_spread_rate=args.half_spread_bps / 10_000 if args.half_spread_bps is not None else None,
                liquidation_fee_rate=args.liquidation_fee_bps / 10_000 if args.liquidation_fee_bps is not None else None,
            )
        pos = _position_from_args(args)
        position_request = PositionRiskReviewRequest(
            snapshot_digest=btc_snapshot.snapshot_digest,
            instrument=BTC,
            as_of_utc=btc_snapshot.as_of_utc,
            horizon=args.horizon,
            position=pos,
            decision_origin=DecisionOrigin.HYPOTHETICAL_USER_PLAN.value,
            cost_assumptions=costs,
        )
        review = build_position_risk_review(position_request, btc_snapshot, market_brief=btc_brief)
        d = review.position_risk_review_block.data
        loss = d.get("modeled_loss_if_filled_at_sl", {})
        burden = d.get("execution_cost_burden", {})
        warning = d.get("liquidation_before_sl_warning", {})
        ft02 = {
            "same_btc_snapshot_as_ft01": review.snapshot_digest == btc_brief.snapshot_digest,
            "position_risk_review_valid": _check_valid_block(review, "position_risk_review_block"),
            "sl_loss_available": _metric_valid(loss.get("gross_loss_amount")),
            "complete_costs_explicit": _metric_valid(loss.get("net_loss_complete_cost_adjusted_ex_funding")),
            "cost_burden_available": burden.get("status") == "VALID",
            "liquidation_warning_evaluable": warning.get("status") == "VALID",
        }
        results.append(FieldCase(
            "FT-02", _status(ft02), ft02,
            "Position is explicitly supplied hypothetical input. Report file is local/private.",
            _save(output_dir, "FT-02-BTC-position", btc_brief, btc_stress, review),
        ))

    # FT-03 BTC: real PIT bars in native mode. Omit telemetry IN MEMORY
    # only, keeping original capture database and all blobs unchanged.
    if replay:
        assert archive is not None
        series = load_local_historical_bars(
            BTC, args.btc_as_of, exports_root=archive,
            historical_replay_mode=True, lookback_days=args.lookback_days,
        )
    else:
        assert pit_root is not None
        series = load_native_pit_bars(
            BTC, pit_root, args.btc_as_of, lookback_days=args.lookback_days,
        )
    btc_partial = build_shared_market_snapshot(
        btc_request, bar_series=series, derivatives_snapshot=None,
    )
    partial_brief, partial_stress = _reports(btc_request, btc_partial)
    ft03 = evaluate_partial_case(btc_partial, partial_brief, partial_stress)
    results.append(FieldCase(
        "FT-03", _status(ft03), ft03,
        "Controlled omission of derivatives in memory, using REAL BTC bars; not naturally missing telemetry.",
        _save(output_dir, "FT-03-BTC-partial", partial_brief, partial_stress),
    ))

    # ETH guard: never reuse BTC bars as ETH; current P1 loader may return None.
    eth_request = make_request(ETH, args.eth_as_of, args.max_data_age_seconds)
    eth_snap = from_sources(eth_request)
    eth_brief, eth_stress = _reports(eth_request, eth_snap)
    eth_checks = {
        "instrument_is_eth": eth_snap.instrument == ETH,
        "eth_not_substituted": (
            all("BTCUSDT" not in identity for identity in eth_snap.source_identities)
            and (bool(eth_snap.bars) or eth_snap.reference_price is None)
        ),
        "missing_eth_fails_closed": (
            bool(eth_snap.bars) or (
                eth_snap.freshness_status == "MISSING"
                and eth_snap.reference_price is None
                and eth_stress.stress_grid_block.status == "INSUFFICIENT_DATA"
            )
        ),
    }
    results.append(FieldCase(
        "FT-03-ETH", _status(eth_checks), eth_checks,
        "ETH may be absent in default BTC-only Native-PIT; absence is an expected safe state, not real ETH coverage.",
        _save(output_dir, "FT-03-ETH-no-proxy", eth_brief, eth_stress),
    ))

    # FT-04: only change freshness threshold, never change as-of to make data fresh.
    stale_request = make_request(BTC, args.stale_as_of or args.btc_as_of, args.stale_max_age_seconds)
    stale_snapshot = from_sources(stale_request)
    stale_brief, stale_stress = _reports(stale_request, stale_snapshot)
    ft04 = evaluate_stale_case(stale_snapshot, stale_stress)
    results.append(FieldCase(
        "FT-04", _status(ft04), ft04,
        "Explicit stale threshold without changing original as_of_utc; no price if stale.",
        _save(output_dir, "FT-04-BTC-stale", stale_brief, stale_stress),
    ))

    summary: dict[str, Any] = {
        "report_type": "P3_FIELD_VALIDATION_LOCAL_EVIDENCE",
        "result": "PENDING_BROWSER_SIGNOFF",
        "is_synthetic_data": False,
        "personal_position_input_origin": "USER_SUPPLIED_HYPOTHETICAL",
        "derivatives_omission_scope": "FT-03-BTC ONLY, IN_MEMORY, NON_DESTRUCTIVE",
        "run_mode": args.mode,
        "btc_as_of": args.btc_as_of,
        "eth_as_of": args.eth_as_of,
        "stale_as_of": args.stale_as_of or args.btc_as_of,
        "horizon": args.horizon,
        "cases": [r.as_dict() for r in results],
        "claim": "DATA_CHECK_PASS only means Python input/output checks passed; browser user sign-off is separate.",
    }
    (output_dir / "P3_FIELD_VALIDATION_RESULTS.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run four P3 web field cases against local REAL archive/Native-PIT inputs (read-only)."
    )
    parser.add_argument("--pit-root", type=Path, default=None, help="Native-PIT root containing manifest.db")
    parser.add_argument("--exports-root", type=Path, default=None, help="Optional historical archive root")
    parser.add_argument("--out-dir", type=Path, default=ROOT / "p3_field_output")
    parser.add_argument("--mode", choices=["native-pit", "historical"], default="native-pit")
    parser.add_argument("--btc-as-of", default=None, help="Optional UTC ISO8601; default current UTC in native-pit mode")
    parser.add_argument("--eth-as-of", default=None, help="Optional UTC ISO8601; defaults to BTC as-of")
    parser.add_argument("--horizon", choices=["4H", "24H", "72H"], default="24H")
    parser.add_argument("--lookback-days", type=int, default=365)
    parser.add_argument("--max-data-age-seconds", type=int, default=900)
    parser.add_argument("--stale-max-age-seconds", type=int, default=1)
    parser.add_argument("--stale-as-of", default=None, help="Optional explicit later UTC timestamp, never inferred.")
    parser.add_argument("--reference-notional", type=float, default=None)
    parser.add_argument("--side", choices=["LONG", "SHORT"], default="LONG")
    parser.add_argument("--entry-price", type=float, default=None)
    parser.add_argument("--quantity-base", type=float, default=None)
    parser.add_argument("--stop-loss", type=float, default=None)
    parser.add_argument("--take-profit", type=float, default=None)
    parser.add_argument("--collateral", type=float, default=None)
    parser.add_argument("--maintenance-margin-rate", type=float, default=None)
    parser.add_argument(
        "--mark-price-convention", type=str, default=None,
        help="Explicit hypothetical mark-price convention for liquidation modeling; never inferred.",
    )
    parser.add_argument("--entry-fee-bps", type=float, default=None)
    parser.add_argument("--exit-fee-bps", type=float, default=None)
    parser.add_argument("--entry-slippage-bps", type=float, default=None)
    parser.add_argument("--sl-exit-slippage-bps", type=float, default=None)
    parser.add_argument("--tp-exit-slippage-bps", type=float, default=None)
    parser.add_argument("--half-spread-bps", type=float, default=None)
    parser.add_argument("--liquidation-fee-bps", type=float, default=None)
    args = parser.parse_args(argv)
    try:
        result = run_field_validation(args)
    except (ValueError, OSError, RuntimeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if all(row["status"] == "DATA_CHECK_PASS" for row in result["cases"]):
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
