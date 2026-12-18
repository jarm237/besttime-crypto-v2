"""Regression checks for P3 field-result predicates, not substitute for a local field run."""
from __future__ import annotations

from types import SimpleNamespace

from pit_research.p3_field_validation import (
    BTC,
    _status,
    evaluate_full_case,
    evaluate_partial_case,
    evaluate_stale_case,
    _position_from_args,
)


def _block(status: str, data: dict | None = None) -> SimpleNamespace:
    return SimpleNamespace(status=status, data=data or {})


def test_field_check_keeps_history_optional_but_requires_derivatives() -> None:
    snapshot = SimpleNamespace(
        instrument=BTC, freshness_status="FRESH",
        reference_price=60000.0, reference_price_provenance="NATIVE_PIT_LAST_CLOSED_BAR_CLOSE", bars=(object(),),
    )
    brief = SimpleNamespace(
        realized_volatility_block=_block("VALID"),
        historical_excursion_block=_block("VALID"),
        derivatives_context_block=_block("VALID", {
            "latest_funding_rate_per_8h": {"status": "VALID", "value": 0.001}
        }),
    )
    stress = SimpleNamespace(stress_grid_block=_block("VALID", {
        "rows": [{} for _ in range(8)]
    }))
    assert _status(evaluate_full_case(snapshot, brief, stress)) == "DATA_CHECK_PASS"
    brief.derivatives_context_block.status = "INSUFFICIENT_DATA"
    assert _status(evaluate_full_case(snapshot, brief, stress)) == "DATA_CHECK_BLOCKED"
    brief.derivatives_context_block.status = "VALID"
    brief.historical_excursion_block.status = "INSUFFICIENT_DATA"
    assert _status(evaluate_full_case(snapshot, brief, stress)) == "DATA_CHECK_PASS"


def test_partial_check_keeps_historical_bars_when_derivatives_missing() -> None:
    snapshot = SimpleNamespace(
        instrument=BTC, freshness_status="FRESH", bars=(object(),),
    )
    brief = SimpleNamespace(
        realized_volatility_block=_block("VALID"),
        historical_excursion_block=_block("VALID"),
        derivatives_context_block=_block("INSUFFICIENT_DATA"),
    )
    stress = SimpleNamespace(stress_grid_block=_block("VALID"))
    assert _status(evaluate_partial_case(snapshot, brief, stress)) == "DATA_CHECK_PASS"
    brief.historical_excursion_block.status = "INSUFFICIENT_DATA"
    assert _status(evaluate_partial_case(snapshot, brief, stress)) == "DATA_CHECK_PASS"
    brief.derivatives_context_block.status = "VALID"
    assert _status(evaluate_partial_case(snapshot, brief, stress)) == "DATA_CHECK_BLOCKED"


def test_stale_check_distinguishes_missing_from_stale_and_withholds_price() -> None:
    stress = SimpleNamespace(stress_grid_block=_block("INSUFFICIENT_DATA", {"rows": []}))
    stale = SimpleNamespace(freshness_status="STALE", reference_price=None)
    assert _status(evaluate_stale_case(stale, stress)) == "DATA_CHECK_PASS"
    missing = SimpleNamespace(freshness_status="MISSING", reference_price=None)
    assert _status(evaluate_stale_case(missing, stress)) == "DATA_CHECK_BLOCKED"
    stale.reference_price = 60000.0
    assert _status(evaluate_stale_case(stale, stress)) == "DATA_CHECK_BLOCKED"


def test_ft02_mark_convention_is_explicit_and_never_inferred() -> None:
    args = SimpleNamespace(
        side="LONG", entry_price=60000.0, quantity_base=0.1,
        stop_loss=58000.0, take_profit=64000.0,
        collateral=1000.0, maintenance_margin_rate=0.004,
        mark_price_convention="USER_ASSUMED_MARK_PRICE_FOR_SCENARIO",
    )
    pos = _position_from_args(args)
    assert pos.mark_price_convention == "USER_ASSUMED_MARK_PRICE_FOR_SCENARIO"
    assert pos.stop_loss_price == 58000.0
    assert pos.maintenance_margin_rate == 0.004
    args.mark_price_convention = None
    assert _position_from_args(args).mark_price_convention is None
