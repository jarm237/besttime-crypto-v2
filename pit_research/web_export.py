"""P3.1: deterministic, read-only P2 JSON -> React web bundle adapter.

This module does *no* financial computation, market data discovery, network
access, SQLite access, or HAR-RV access. It accepts actual P2 report JSON or
P2 assessment objects with ``to_dict()``, validates their shared lineage, and
writes a static, self-contained, Vietnamese-web-ready JSON bundle.

Usage (after copying to the repository):
    python -m pit_research.web_export \
      --market-brief-json market.json \
      --stress-grid-json stress.json \
      --output web/public/data/btc-24h.json

Optional: --position-review-json review.json
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
import math
from pathlib import Path
from typing import Any, Mapping

P3_BUNDLE_SCHEMA_VERSION = "besttime-p3-web-bundle-v1"
P2_REPORT_SCHEMA_VERSION = "besttime-p2-risk-intelligence-v1.0"
OPPORTUNITY_STATUS = "NO_VALIDATED_OPPORTUNITY"

# P2 explicitly prohibits these, and P3 must not relax its output guard.
_FORBIDDEN_FIELDS = frozenset(
    {
        "recommended_side",
        "suggested_entry",
        "suggested_sl",
        "suggested_tp",
        "best_setup",
        "optimization_rank",
        "calibrated_win_probability",
        "stop_hit_probability",
        "forward_outcomes",
        "har_rv_forward_outcomes",
    }
)
_VALID_OUTPUT_STATUSES = frozenset({"VALID", "INSUFFICIENT_DATA", "BASELINE_ONLY", "NOT_AUTHORIZED"})


class WebBundleError(ValueError):
    """Raised for missing, unsafe, or mutually inconsistent P2 report JSON."""


def _check_finite_and_prohibited(value: Any, path: str = "$") -> None:
    if isinstance(value, Mapping):
        for k, v in value.items():
            if not isinstance(k, str):
                raise WebBundleError(f"{path}: JSON object keys must be strings")
            if k in _FORBIDDEN_FIELDS:
                raise WebBundleError(f"{path}.{k}: forbidden prediction/recommendation field")
            _check_finite_and_prohibited(v, f"{path}.{k}")
    elif isinstance(value, (tuple, list)):
        for index, item in enumerate(value):
            _check_finite_and_prohibited(item, f"{path}[{index}]")
    elif isinstance(value, float) and not math.isfinite(value):
        raise WebBundleError(f"{path}: NaN/Infinity are not valid report values")


def _to_plain_dict(value: Any, name: str) -> dict[str, Any]:
    if hasattr(value, "to_dict") and callable(value.to_dict):
        value = value.to_dict()
    if not isinstance(value, Mapping):
        raise WebBundleError(f"{name} must be a P2 report object or JSON mapping")
    result = deepcopy(dict(value))
    _check_finite_and_prohibited(result, name)
    return result


def _require_nonempty(report: Mapping[str, Any], key: str, name: str) -> str:
    value = report.get(key)
    if not isinstance(value, str) or not value.strip():
        raise WebBundleError(f"{name}.{key} is required and must be a non-empty string")
    return value


def _validate_report(report: dict[str, Any], name: str, blocks: tuple[str, ...]) -> None:
    if report.get("schema_version") != P2_REPORT_SCHEMA_VERSION:
        raise WebBundleError(f"{name}: unsupported/missing P2 schema_version")
    if report.get("opportunity_status") != OPPORTUNITY_STATUS:
        raise WebBundleError(f"{name}: unsupported opportunity_status")
    for field in ("code_version", "request_digest", "snapshot_digest", "as_of_utc", "horizon"):
        _require_nonempty(report, field, name)
    identity = report.get("instrument")
    if not isinstance(identity, dict) or not all(
        isinstance(identity.get(k), str) and identity[k].strip()
        for k in ("venue", "instrument_type", "symbol")
    ):
        raise WebBundleError(f"{name}: missing canonical P2 instrument identity")
    if report.get("overall_validity") not in _VALID_OUTPUT_STATUSES:
        raise WebBundleError(f"{name}: missing/unsupported overall_validity")
    summary = report.get("snapshot_summary")
    if not isinstance(summary, dict):
        raise WebBundleError(f"{name}: missing snapshot_summary")
    for field in ("snapshot_digest", "as_of_utc", "instrument"):
        if summary.get(field) != report.get(field):
            raise WebBundleError(f"{name}: snapshot_summary.{field} disagrees with report header")
    governance = report.get("governance")
    if not isinstance(governance, dict) or (
        governance.get("live_trading") != "DISABLED"
        or governance.get("buy_sell_hold_signal") != "DISABLED"
        or governance.get("har_rv_forward_outcomes_accessed") is not False
        or governance.get("db_write_performed") is not False
    ):
        raise WebBundleError(f"{name}: cannot establish read-only / no-forward-outcomes governance")
    for key in blocks:
        block = report.get(key)
        if not isinstance(block, dict) or block.get("status") not in _VALID_OUTPUT_STATUSES:
            raise WebBundleError(f"{name}.{key}: missing/unsupported P2 assessment block")
        if not isinstance(block.get("data"), dict):
            raise WebBundleError(f"{name}.{key}.data: expected source P2 data object")


def _display_state(brief: Mapping[str, Any]) -> str:
    """UI-only label. Never reinterpret financial values or claim live freshness."""
    ss = brief["snapshot_summary"]
    status = ss.get("freshness_status")
    if status == "STALE":
        return "STALE"
    if status != "FRESH" or brief.get("overall_validity") != "VALID":
        return "INSUFFICIENT_DATA"
    provenance = str(ss.get("data_provenance", "")).upper()
    # Mixed operational snapshots may include *older* archive bars, but their
    # reference price still comes strictly from Native-PIT. Do not mistake
    # the historical supplement for a historical-replay report.
    if ss.get("historical_replay_mode") is True or provenance == "HISTORICAL_NON_NATIVE_PIT_ARCHIVE":
        return "HISTORICAL_REPLAY"
    return "OBSERVED_AT_AS_OF"


def build_web_bundle(
    market_brief: Any,
    stress_grid: Any,
    position_review: Any | None = None,
) -> dict[str, Any]:
    """Combine already-computed P2 reports without recalculating any metric.

    A position review is optional. Reports from different snapshots, as-of
    times, source versions or instruments must not be silently combined.
    """
    brief = _to_plain_dict(market_brief, "market_brief")
    stress = _to_plain_dict(stress_grid, "stress_grid")
    review = _to_plain_dict(position_review, "position_review") if position_review is not None else None

    _validate_report(brief, "market_brief", (
        "realized_volatility_block", "historical_excursion_block",
        "ewma_reference_block", "derivatives_context_block",
    ))
    _validate_report(stress, "stress_grid", ("stress_grid_block", "historical_anchors_block"))
    if review is not None:
        _validate_report(review, "position_review", (
            "position_risk_review_block", "side_specific_adverse_excursion_block",
            "p1_scenario_geometry_block",
        ))
        if review.get("decision_origin") not in (
            "EXTERNAL_POSITION", "PENDING_ORDER", "HYPOTHETICAL_USER_PLAN"
        ):
            raise WebBundleError("position_review: missing external decision origin")

    for name, other in (("stress_grid", stress), ("position_review", review)):
        if other is None:
            continue
        for field in (
            "as_of_utc", "instrument", "horizon", "snapshot_digest",
            "snapshot_summary", "code_version",
        ):
            if other.get(field) != brief.get(field):
                raise WebBundleError(f"{name}.{field} does not match market_brief")

    bundle = {
        "bundle_schema_version": P3_BUNDLE_SCHEMA_VERSION,
        "as_of_utc": brief["as_of_utc"],
        "instrument": brief["instrument"],
        "horizon": brief["horizon"],
        "snapshot_digest": brief["snapshot_digest"],
        "code_version": brief["code_version"],
        "request_digests": {
            "market_brief": brief["request_digest"],
            "stress_grid": stress["request_digest"],
            "position_review": review["request_digest"] if review is not None else None,
        },
        "display_state": _display_state(brief),
        "opportunity_status": OPPORTUNITY_STATUS,
        "live_trading": "DISABLED",
        "market_brief": brief,
        "stress_grid": stress,
        "position_review": review,
    }
    _check_finite_and_prohibited(bundle, "bundle")
    return bundle


def serialize_web_bundle(bundle: Mapping[str, Any]) -> str:
    """Stable UTF-8 JSON bytes when inputs are identical (no generated_at)."""
    _check_finite_and_prohibited(bundle, "bundle")
    return json.dumps(bundle, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"


def write_web_bundle(bundle: Mapping[str, Any], output: Path) -> Path:
    """Explicit filesystem write to the requested static JSON destination only."""
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(serialize_web_bundle(bundle), encoding="utf-8", newline="\n")
    return output


def _read_json(path: Path) -> dict[str, Any]:
    with Path(path).open("r", encoding="utf-8") as file:
        value = json.load(file, parse_constant=lambda x: (_ for _ in ()).throw(
            WebBundleError(f"{path}: invalid JSON numeric constant {x}")
        ))
    if not isinstance(value, dict):
        raise WebBundleError(f"{path}: expected top-level P2 JSON object")
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Package precomputed P2 JSON files for the read-only P3 web app."
    )
    parser.add_argument("--market-brief-json", type=Path, required=True)
    parser.add_argument("--stress-grid-json", type=Path, required=True)
    parser.add_argument("--position-review-json", type=Path, default=None)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        bundle = build_web_bundle(
            _read_json(args.market_brief_json),
            _read_json(args.stress_grid_json),
            _read_json(args.position_review_json) if args.position_review_json else None,
        )
        output = write_web_bundle(bundle, args.output)
    except (WebBundleError, OSError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    print(f"P3 web bundle written: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())