"""P3.1 contract tests; synthetic report dictionaries, no exchange/network/DB access.

Copy to the project's tests/ alongside pit_research/web_export.py; run:
    python -m pytest -q tests/test_web_export_p3.py
"""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import sys

import pytest

# Make this standalone package self-testable before installation into the repo.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pit_research.web_export import (  # noqa: E402
    P3_BUNDLE_SCHEMA_VERSION,
    WebBundleError,
    build_web_bundle,
    serialize_web_bundle,
    write_web_bundle,
)


INSTRUMENT = {
    "venue": "binance_um", "instrument_type": "usd_m_perpetual", "symbol": "BTCUSDT"
}


def _block(status: str = "VALID", data: dict | None = None) -> dict:
    return {"status": status, "dependencies": {}, "data": data or {}, "caveats": [], "abstention_reasons": []}


def _report(part: str, *, freshness: str = "FRESH", replay: bool = True) -> dict:
    summary = {
        "snapshot_digest": "snap_canonical",
        "instrument": INSTRUMENT,
        "as_of_utc": "2026-11-30T00:00:00Z",
        "last_closed_bar_utc": "2026-11-29T23:59:59Z",
        "reference_price": 59983.7 if freshness == "FRESH" else None,
        "data_provenance": "HISTORICAL_NON_NATIVE_PIT_ARCHIVE" if replay else "NATIVE_PIT_OBSERVED",
        "freshness_status": freshness,
        "historical_replay_mode": replay,
        "coverage_ratio": 1.0,
    }
    base = {
        "schema_version": "besttime-p2-risk-intelligence-v1.0",
        "code_version": "commit-8fbe6a8",
        "request_digest": "req_" + part,
        "snapshot_digest": "snap_canonical",
        "as_of_utc": summary["as_of_utc"],
        "instrument": INSTRUMENT,
        "horizon": "24H",
        "overall_validity": "VALID" if freshness == "FRESH" else "INSUFFICIENT_DATA",
        "assessment_scope": "MARKET_LINKED" if freshness == "FRESH" else "UNAVAILABLE",
        "opportunity_status": "NO_VALIDATED_OPPORTUNITY",
        "snapshot_summary": summary,
        "caveats": [], "abstention_reasons": [],
        "governance": {
            "product_mode": "RISK_INTELLIGENCE_DESCRIPTIVE_ONLY",
            "opportunity_status": "NO_VALIDATED_OPPORTUNITY",
            "live_trading": "DISABLED", "buy_sell_hold_signal": "DISABLED",
            "har_rv_forward_outcomes_accessed": False, "db_write_performed": False,
        },
    }
    if part == "brief":
        base.update({
            "realized_volatility_block": _block(data={"realized_vol_annualized_pct": {
                "value": 54.0685, "status": "VALID", "unit": "pct_annualized"
            }}),
            "historical_excursion_block": _block(data={"distributions": {"max_up_excursion": {"p50": {"value": .011}}}}),
            "ewma_reference_block": _block(status="BASELINE_ONLY"),
            "derivatives_context_block": _block(status="INSUFFICIENT_DATA"),
        })
    elif part == "stress":
        base.update({"stress_grid_block": _block(data={"rows": [{"shock_pct": -10.0, "shocked_price": 53985.33}]}),
                     "historical_anchors_block": _block()})
    elif part == "review":
        base.update({"position_risk_review_block": _block(),
                     "side_specific_adverse_excursion_block": _block(),
                     "p1_scenario_geometry_block": _block(),
                     "decision_origin": "EXTERNAL_POSITION", "decision_origin_caveat": "User declared"})
    else:
        raise AssertionError(part)
    return base


def test_valid_bundle_without_position_is_deterministic_and_non_mutating(tmp_path: Path) -> None:
    brief, stress = _report("brief"), _report("stress")
    original = deepcopy(brief)
    result = build_web_bundle(brief, stress)
    assert result["bundle_schema_version"] == P3_BUNDLE_SCHEMA_VERSION
    assert result["display_state"] == "HISTORICAL_REPLAY"
    assert result["position_review"] is None
    assert result["request_digests"]["position_review"] is None
    assert result["market_brief"]["realized_volatility_block"]["data"] == brief["realized_volatility_block"]["data"]
    assert brief == original
    p1, p2 = tmp_path / "a.json", tmp_path / "b.json"
    write_web_bundle(result, p1)
    write_web_bundle(build_web_bundle(brief, stress), p2)
    assert p1.read_bytes() == p2.read_bytes()
    assert json.loads(serialize_web_bundle(result))["snapshot_digest"] == "snap_canonical"


def test_position_review_is_optional_and_has_separate_request_digest() -> None:
    bundle = build_web_bundle(_report("brief"), _report("stress"), _report("review"))
    assert bundle["request_digests"] == {
        "market_brief": "req_brief", "stress_grid": "req_stress", "position_review": "req_review"
    }
    assert bundle["position_review"]["decision_origin"] == "EXTERNAL_POSITION"


def test_rejects_mixed_snapshots_versions_time_or_instruments() -> None:
    for key, value in (
        ("snapshot_digest", "snap_another"),
        ("code_version", "different-code-version"),
        ("as_of_utc", "2026-12-01T00:00:00Z"),
        ("horizon", "4H"),
        ("instrument", {**INSTRUMENT, "symbol": "ETHUSDT"}),
    ):
        altered = _report("stress")
        altered[key] = value
        if key in ("snapshot_digest", "as_of_utc", "instrument"):
            altered["snapshot_summary"][key] = value
        with pytest.raises(WebBundleError):
            build_web_bundle(_report("brief"), altered)


def test_historical_fresh_does_not_mean_live_and_stale_fails_closed() -> None:
    replay = build_web_bundle(_report("brief"), _report("stress"))
    assert replay["display_state"] == "HISTORICAL_REPLAY"
    now = build_web_bundle(_report("brief", replay=False), _report("stress", replay=False))
    assert now["display_state"] == "OBSERVED_AT_AS_OF"
    stale = build_web_bundle(_report("brief", freshness="STALE"), _report("stress", freshness="STALE"))
    assert stale["display_state"] == "STALE"
    assert stale["market_brief"]["snapshot_summary"]["reference_price"] is None


def test_rejects_unsafe_governance_signal_keys_nonfinite_and_forward_results() -> None:
    for k, v in (("live_trading", "ENABLED"), ("har_rv_forward_outcomes_accessed", True)):
        bad = _report("brief")
        bad["governance"][k] = v
        with pytest.raises(WebBundleError):
            build_web_bundle(bad, _report("stress"))
    for key, val in (("recommended_side", "LONG"), ("calibrated_win_probability", .9), ("forward_outcomes", {"qlike": .01})):
        bad = _report("brief")
        bad["realized_volatility_block"]["data"][key] = val
        with pytest.raises(WebBundleError):
            build_web_bundle(bad, _report("stress"))
    bad = _report("stress")
    bad["stress_grid_block"]["data"]["broken"] = float("nan")
    with pytest.raises(WebBundleError):
        build_web_bundle(_report("brief"), bad)


def test_rejects_missing_block_or_missing_source_lineage() -> None:
    for key in ("code_version", "request_digest", "snapshot_digest"):
        bad = _report("brief")
        bad[key] = ""
        with pytest.raises(WebBundleError):
            build_web_bundle(bad, _report("stress"))
    bad = _report("brief")
    del bad["historical_excursion_block"]
    with pytest.raises(WebBundleError):
        build_web_bundle(bad, _report("stress"))

def test_native_with_historical_supplement_is_not_mislabelled_replay() -> None:
    brief = _report("brief", replay=False)
    stress = _report("stress", replay=False)
    for report in (brief, stress):
        report["snapshot_summary"]["data_provenance"] = (
            "NATIVE_PIT_WITH_HISTORICAL_NON_NATIVE_PIT_ARCHIVE"
        )
        report["snapshot_summary"]["reference_price_provenance"] = (
            "NATIVE_PIT_LAST_CLOSED_BAR_CLOSE"
        )
    bundle = build_web_bundle(brief, stress)
    assert bundle["display_state"] == "OBSERVED_AT_AS_OF"
    assert bundle["market_brief"]["snapshot_summary"]["data_provenance"].startswith("NATIVE_PIT")


def test_mixed_snapshot_still_fails_closed_when_stale() -> None:
    brief = _report("brief", replay=False, freshness="STALE")
    stress = _report("stress", replay=False, freshness="STALE")
    for report in (brief, stress):
        report["snapshot_summary"]["data_provenance"] = (
            "NATIVE_PIT_WITH_HISTORICAL_NON_NATIVE_PIT_ARCHIVE"
        )
    assert build_web_bundle(brief, stress)["display_state"] == "STALE"
