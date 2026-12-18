"""P2 Phases 2-4: Pure Deterministic Market Risk Intelligence, Stress Grid & Position Review Engine.

Reuses existing audited P1 pure kernels (``risk_geometry``, ``coinm_math``) without modifying
P1 schemas or introducing new databases, workers, agents, or external API calls.

Capabilities:
  - ``build_shared_market_snapshot`` / ``load_shared_market_snapshot`` (constructed once, reused everywhere)
  - P2-A: ``build_market_risk_brief`` (position-free market risk intelligence)
  - P2-B: ``build_objective_stress_grid`` (symmetric direction-neutral stress & optional Long/Short columns)
  - P2-C: ``build_position_risk_review`` (optional risk review of externally supplied decisions)
  - Explicit inquiry: ``evaluate_opportunity_request`` (always returns ``NO_VALIDATED_OPPORTUNITY``)

Governance:
  - Strictly read-only: ZERO DB writes, ZERO HAR-RV forward outcome reads, ZERO v1 imports,
    ZERO Slow Carry imports, ZERO trade direction/entry/sizing recommendations.
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any, Sequence

from .p2_contracts import (
    DecisionOrigin,
    FreshnessStatus,
    MarketRiskBriefAssessment,
    MarketRiskBriefRequest,
    OPPORTUNITY_STATUS_NO_VALIDATED,
    OpportunityCheckAssessment,
    OpportunityCheckRequest,
    P2_SCHEMA_VERSION,
    P2SemanticLabel,
    PositionRiskReviewAssessment,
    PositionRiskReviewRequest,
    SharedMarketSnapshot,
    StressGridAssessment,
    StressGridRequest,
    _normalize_for_json,
    canonical_sha256,
    resolve_code_version,
)
from .native_pit_bars import load_native_pit_bars
from .risk_contract import (
    AssessmentBlock,
    AssessmentScope,
    CostAssumptions,
    DependencyClass,
    HISTORICAL_REPLAY_CUTOFF_MS,
    Horizon,
    HypotheticalPosition,
    InstrumentIdentity,
    InstrumentType,
    MarginModel,
    OutputStatus,
    PositionSide,
    RiskProfileRequest,
    ValueRole,
    clean_float,
    format_utc_ms,
    parse_utc_iso_to_ms,
    require_finite,
)
from .risk_geometry import (
    BarSeries,
    DAY_MS,
    DEFAULT_MIN_NON_OVERLAPPING_EXCURSION_OBS,
    DerivativesSnapshot,
    FIVE_MIN_MS,
    InstrumentMismatchError,
    OhlcBar,
    _metric,
    _quantile_linear,
    compute_ewma_reference,
    compute_realized_volatility,
    compute_scenario_geometry,
    compute_window_excursions,
    load_local_historical_bars,
    load_local_historical_funding,
    load_native_pit_snapshot,
    validate_and_filter_bars,
)


class SnapshotMismatchError(ValueError):
    """Raised when a P2 request does not match the provided SharedMarketSnapshot identity."""


# ---------------------------------------------------------------------------
# Internal Helpers: Matured Non-Overlapping Window Extraction
# ---------------------------------------------------------------------------


def _extract_matured_non_overlapping_windows(
    bars: Sequence[OhlcBar],
    bar_interval_ms: int,
    horizon: Horizon,
    as_of_ms: int,
    *,
    publication_lag_ms: int = 0,
) -> dict[str, Any]:
    """Extract strictly matured non-overlapping UTC-anchored windows (`start + H <= as_of_ms`).

    Returns raw per-window RV and all 4 excursion series so P2-A, P2-B, and P2-C share
    identical, reproducible window statistics without recomputing divergent grids.
    """
    h_ms = horizon.milliseconds
    if bar_interval_ms <= 0 or h_ms % bar_interval_ms != 0:
        return {
            "n_nonov": 0,
            "skipped": 0,
            "sub_bars": 0,
            "rvs": [],
            "abs_terminal_return": [],
            "max_up_excursion": [],
            "max_down_excursion": [],
            "max_abs_excursion": [],
            "window_starts": [],
            "reason": f"Bar interval {bar_interval_ms}ms does not evenly divide {horizon.value}",
        }
    n_sub = h_ms // bar_interval_ms
    if len(bars) < n_sub + 1:
        return {
            "n_nonov": 0,
            "skipped": 0,
            "sub_bars": n_sub,
            "rvs": [],
            "abs_terminal_return": [],
            "max_up_excursion": [],
            "max_down_excursion": [],
            "max_abs_excursion": [],
            "window_starts": [],
            "reason": f"Fewer than {n_sub + 1} closed bars available for {horizon.value}",
        }

    by_ot = {b.open_time_ms: i for i, b in enumerate(bars)}
    first_ot = bars[0].open_time_ms
    last_ot = bars[-1].open_time_ms
    anchor_start = ((first_ot + bar_interval_ms + h_ms - 1) // h_ms) * h_ms

    rvs: list[float] = []
    abs_term: list[float] = []
    max_up: list[float] = []
    max_dn: list[float] = []
    max_abs: list[float] = []
    starts: list[int] = []
    skipped = 0

    t_start = anchor_start
    while t_start + h_ms <= as_of_ms:
        prev_idx = by_ot.get(t_start - bar_interval_ms)
        start_idx = by_ot.get(t_start)
        end_idx = by_ot.get(t_start + h_ms - bar_interval_ms)
        if (
            prev_idx is not None
            and start_idx is not None
            and end_idx is not None
            and end_idx - start_idx == n_sub - 1
        ):
            last_bar = bars[end_idx]
            if last_bar.close_time_ms + publication_lag_ms <= as_of_ms:
                p_start = bars[prev_idx].close
                w_bars = bars[start_idx : end_idx + 1]
                exc = compute_window_excursions(p_start, w_bars)
                # Compute window RV using exact contiguous close-to-close log returns
                rv_w = 0.0
                prev_c = p_start
                for wb in w_bars:
                    r = math.log(wb.close / prev_c)
                    rv_w += r * r
                    prev_c = wb.close
                rvs.append(rv_w)
                abs_term.append(exc["abs_terminal_return"])
                max_up.append(exc["max_up_excursion"])
                max_dn.append(exc["max_down_excursion"])
                max_abs.append(exc["max_abs_excursion"])
                starts.append(t_start)
            else:
                skipped += 1
        elif t_start <= last_ot:
            skipped += 1
        t_start += h_ms

    return {
        "n_nonov": len(starts),
        "skipped": skipped,
        "sub_bars": n_sub,
        "rvs": rvs,
        "abs_terminal_return": abs_term,
        "max_up_excursion": max_up,
        "max_down_excursion": max_dn,
        "max_abs_excursion": max_abs,
        "window_starts": starts,
        "reason": None,
    }


def _classify_execution_costs(
    costs: CostAssumptions | None,
    *,
    include_tp_branch: bool = True,
) -> dict[str, Any]:
    """Fix 4: Explicitly distinguish missing slippage/spread vs explicit zero vs complete costs.

    Never silently equates missing slippage (`None`) to an explicit zero-slippage model.
    """
    if costs is None or not costs.has_branch_execution_costs():
        missing_fees: list[str] = []
        if costs is None or costs.entry_fee_rate is None:
            missing_fees.append("entry_fee_rate")
        if costs is None or costs.resolved_sl_exit_fee_rate is None:
            missing_fees.append("sl_exit_fee_rate")
        if include_tp_branch and (costs is None or costs.resolved_tp_exit_fee_rate is None):
            missing_fees.append("tp_exit_fee_rate")
        return {
            "has_fee_assumptions": False,
            "cost_completeness": "UNAVAILABLE",
            "complete_cost_adjusted_status": OutputStatus.INSUFFICIENT_DATA.value,
            "fee_only_available": False,
            "explicit_zero_slippage": False,
            "missing_cost_components": missing_fees,
            "caveats": ["EXECUTION_COST_ASSUMPTIONS_UNAVAILABLE"],
        }

    missing_exec: list[str] = []
    if costs.entry_slippage_rate is None:
        missing_exec.append("entry_slippage_rate")
    if costs.sl_exit_slippage_rate is None:
        missing_exec.append("sl_exit_slippage_rate")
    if include_tp_branch and costs.tp_exit_slippage_rate is None:
        missing_exec.append("tp_exit_slippage_rate")
    if costs.half_spread_rate is None:
        missing_exec.append("half_spread_rate")

    if missing_exec:
        return {
            "has_fee_assumptions": True,
            "cost_completeness": "FEE_ONLY_MISSING_SLIPPAGE_OR_SPREAD",
            "complete_cost_adjusted_status": OutputStatus.INSUFFICIENT_DATA.value,
            "fee_only_available": True,
            "explicit_zero_slippage": False,
            "missing_cost_components": missing_exec,
            "caveats": [
                "MISSING_SLIPPAGE_OR_SPREAD_NOT_MODELED_AS_ZERO",
                "NET_RESULT_REFLECTS_EXPLICIT_FEES_AND_SUPPLIED_COMPONENTS_ONLY",
            ],
        }

    slip_vals = [costs.entry_slippage_rate, costs.sl_exit_slippage_rate]
    if include_tp_branch:
        slip_vals.append(costs.tp_exit_slippage_rate)
    all_zero_slip = all(v == 0.0 for v in slip_vals)
    if all_zero_slip:
        return {
            "has_fee_assumptions": True,
            "cost_completeness": "COMPLETE_WITH_EXPLICIT_ZERO_SLIPPAGE",
            "complete_cost_adjusted_status": OutputStatus.VALID.value,
            "fee_only_available": True,
            "explicit_zero_slippage": True,
            "missing_cost_components": [],
            "caveats": ["EXPLICIT_ZERO_SLIPPAGE_USER_ASSUMPTION"],
        }

    return {
        "has_fee_assumptions": True,
        "cost_completeness": "COMPLETE_EXPLICIT_COSTS",
        "complete_cost_adjusted_status": OutputStatus.VALID.value,
        "fee_only_available": True,
        "explicit_zero_slippage": False,
        "missing_cost_components": [],
        "caveats": ["COMPLETE_EXPLICIT_EXECUTION_COSTS_MODELED"],
    }


def _build_derivatives_context_dict(
    instrument: InstrumentIdentity,
    as_of_ms: int,
    max_data_age_seconds: int,
    historical_replay_mode: bool,
    derivatives_snapshot: DerivativesSnapshot | None,
) -> tuple[dict[str, Any], float | None, bool | None]:
    """Build causally filtered derivatives telemetry dictionary for SharedMarketSnapshot.

    Fix 5: Rejects non-finite snapshot values and preserves valid independent OI, basis,
    and DVOL telemetry even when funding observations are missing or stale.
    """
    if derivatives_snapshot is not None and not derivatives_snapshot.instrument.matches(instrument):
        raise InstrumentMismatchError(
            f"DerivativesSnapshot instrument {derivatives_snapshot.instrument.canonical_key!r} "
            f"does not match requested instrument {instrument.canonical_key!r}."
        )

    # Fix 5: Reject non-finite telemetry inputs explicitly
    if derivatives_snapshot is not None:
        for fname in ("mark_price", "index_price", "open_interest_base", "dvol_30d_pct"):
            val = getattr(derivatives_snapshot, fname)
            if val is not None:
                require_finite(val, f"DerivativesSnapshot.{fname}")

    # Raw mark/index/OI/DVOL require availability, not merely observation time.
    snap_avail_ok = False
    missing_availability_timestamp = False
    if derivatives_snapshot is not None:
        ts_str = derivatives_snapshot.available_at_utc
        if isinstance(ts_str, str) and ts_str.strip():
            snap_ms = parse_utc_iso_to_ms(ts_str.strip())
            snap_avail_ok = (
                snap_ms <= as_of_ms
                and (not historical_replay_mode or snap_ms < HISTORICAL_REPLAY_CUTOFF_MS)
            )
        else:
            missing_availability_timestamp = True
    availability_caveats = ("MISSING_AVAILABILITY_TIMESTAMP",) if missing_availability_timestamp else ()

    snap_mark = derivatives_snapshot.mark_price if (derivatives_snapshot and snap_avail_ok) else None
    snap_index = derivatives_snapshot.index_price if (derivatives_snapshot and snap_avail_ok) else None
    snap_oi = derivatives_snapshot.open_interest_base if (derivatives_snapshot and snap_avail_ok) else None
    snap_dvol = derivatives_snapshot.dvol_30d_pct if (derivatives_snapshot and snap_avail_ok) else None

    basis_bps = None
    if snap_mark is not None and snap_index is not None and snap_index > 0:
        basis_bps = ((snap_mark / snap_index) - 1.0) * 10_000.0

    if instrument.instrument_type != InstrumentType.USD_M_PERPETUAL.value:
        has_snap = derivatives_snapshot is not None and snap_avail_ok
        return (
            {
                "status": OutputStatus.VALID.value if has_snap else OutputStatus.INSUFFICIENT_DATA.value,
                "semantic_label": P2SemanticLabel.OBSERVATIONAL_TELEMETRY.value,
                "funding_applicability": DependencyClass.NOT_APPLICABLE.value,
                "raw_telemetry_availability_status": (
                    OutputStatus.VALID.value if snap_avail_ok else OutputStatus.INSUFFICIENT_DATA.value
                ),
                "availability_caveats": list(availability_caveats),
                "mark_price": clean_float(snap_mark, 4),
                "index_price": clean_float(snap_index, 4),
                "mark_index_basis_bps": _metric(
                    basis_bps,
                    unit="bps",
                    horizon="point_in_time",
                    coverage=derivatives_snapshot.source_identity if derivatives_snapshot else "none",
                    value_role=ValueRole.OBSERVATIONAL_TELEMETRY,
                    status=OutputStatus.VALID if basis_bps is not None else OutputStatus.INSUFFICIENT_DATA,
                    caveats=availability_caveats,
                    digits=3,
                ),
                "source_identity": derivatives_snapshot.source_identity if derivatives_snapshot else None,
                "data_provenance": derivatives_snapshot.data_provenance if derivatives_snapshot else None,
                "note": "Perpetual funding is NOT_APPLICABLE for Spot / COIN-M delivery instruments.",
            },
            None,
            None,
        )

    if derivatives_snapshot is None:
        return (
            {
                "status": OutputStatus.INSUFFICIENT_DATA.value,
                "semantic_label": P2SemanticLabel.OBSERVATIONAL_TELEMETRY.value,
                "reason": "No derivatives/funding snapshot available for requested USD-M instrument.",
            },
            None,
            None,
        )

    # Independent OI, basis, and DVOL telemetry blocks (preserved even if funding is absent!)
    basis_metric = _metric(
        basis_bps,
        unit="bps",
        horizon="point_in_time",
        coverage=derivatives_snapshot.source_identity,
        value_role=ValueRole.OBSERVATIONAL_TELEMETRY,
        status=OutputStatus.VALID if basis_bps is not None else OutputStatus.INSUFFICIENT_DATA,
        caveats=availability_caveats,
        digits=3,
    )
    oi_metric = _metric(
        snap_oi,
        unit="base_asset",
        horizon="point_in_time",
        coverage=derivatives_snapshot.source_identity,
        value_role=ValueRole.OBSERVATIONAL_TELEMETRY,
        status=OutputStatus.VALID if snap_oi is not None else OutputStatus.INSUFFICIENT_DATA,
        caveats=availability_caveats,
        digits=4,
    )
    dvol_metric = _metric(
        snap_dvol,
        unit="pct_annualized_30d_iv",
        horizon="30D",
        coverage=derivatives_snapshot.source_identity,
        value_role=ValueRole.OBSERVATIONAL_TELEMETRY,
        status=OutputStatus.VALID if snap_dvol is not None else OutputStatus.INSUFFICIENT_DATA,
        caveats=("30D_IV_INDEX_DO_NOT_EQUATE_TO_1D_OR_3D_RV",) + availability_caveats,
        digits=3,
    )

    eligible_funding = [
        f
        for f in derivatives_snapshot.funding_observations
        if f.instrument.matches(instrument)
        and f.available_at_ms <= as_of_ms
        and (not historical_replay_mode or f.funding_time_ms < HISTORICAL_REPLAY_CUTOFF_MS)
    ]
    eligible_funding.sort(key=lambda f: f.funding_time_ms)
    if not eligible_funding:
        avail_fields = [
            name
            for name, m in (
                ("mark_index_basis_bps", basis_metric),
                ("open_interest_base", oi_metric),
                ("dvol_30d_pct", dvol_metric),
            )
            if m["status"] == OutputStatus.VALID.value
        ]
        return (
            {
                "status": OutputStatus.INSUFFICIENT_DATA.value,
                "funding_status": OutputStatus.INSUFFICIENT_DATA.value,
                "partial_telemetry_available": bool(avail_fields),
                "available_telemetry_fields": avail_fields,
                "raw_telemetry_availability_status": (
                    OutputStatus.VALID.value if snap_avail_ok else OutputStatus.INSUFFICIENT_DATA.value
                ),
                "availability_caveats": list(availability_caveats),
                "semantic_label": P2SemanticLabel.OBSERVATIONAL_TELEMETRY.value,
                "reason": "No causally available funding observations at as_of_utc.",
                "latest_funding_rate_per_8h": _metric(
                    None,
                    unit="fraction_per_8h",
                    horizon="8H",
                    coverage="missing_funding_observations",
                    value_role=ValueRole.OBSERVATIONAL_TELEMETRY,
                    status=OutputStatus.INSUFFICIENT_DATA,
                ),
                "latest_funding_bps_per_8h": _metric(
                    None,
                    unit="bps_per_8h",
                    horizon="8H",
                    coverage="missing_funding_observations",
                    value_role=ValueRole.OBSERVATIONAL_TELEMETRY,
                    status=OutputStatus.INSUFFICIENT_DATA,
                ),
                "funding_is_stale": True,
                "mark_price": clean_float(snap_mark, 4),
                "index_price": clean_float(snap_index, 4),
                "mark_index_basis_bps": basis_metric,
                "open_interest_base": oi_metric,
                "dvol_30d_pct": dvol_metric,
                "provenance": {
                    "source_identity": derivatives_snapshot.source_identity,
                    "data_provenance": derivatives_snapshot.data_provenance,
                    "observed_at_utc": derivatives_snapshot.observed_at_utc if snap_avail_ok else None,
                    "available_at_utc": derivatives_snapshot.available_at_utc if snap_avail_ok else None,
                },
            },
            None,
            True,
        )

    latest_f = eligible_funding[-1]
    settled_max_age_ms = max(max_data_age_seconds * 1000, (8 * 3600 + 900) * 1000)
    f_age_ms = as_of_ms - latest_f.available_at_ms
    funding_is_stale = (
        derivatives_snapshot.is_stale
        if derivatives_snapshot.is_stale is not None
        else (f_age_ms > settled_max_age_ms)
    )
    d_status = OutputStatus.INSUFFICIENT_DATA if funding_is_stale else OutputStatus.VALID

    return (
        {
            "status": d_status.value,
            "funding_status": d_status.value,
            "raw_telemetry_availability_status": (
                OutputStatus.VALID.value if snap_avail_ok else OutputStatus.INSUFFICIENT_DATA.value
            ),
            "availability_caveats": list(availability_caveats),
            "semantic_label": P2SemanticLabel.OBSERVATIONAL_TELEMETRY.value,
            "latest_funding_rate_per_8h": _metric(
                latest_f.funding_rate_per_8h,
                unit="fraction_per_8h",
                horizon="8H",
                coverage=f"n_obs={len(eligible_funding)}; latest={format_utc_ms(latest_f.funding_time_ms)}",
                value_role=ValueRole.OBSERVATIONAL_TELEMETRY,
                status=d_status,
                caveats=("OBSERVED_FUNDING_NOT_GUARANTEED_FUTURE_FUNDING",),
                digits=8,
            ),
            "latest_funding_bps_per_8h": _metric(
                latest_f.funding_rate_per_8h * 10_000.0,
                unit="bps_per_8h",
                horizon="8H",
                coverage=f"latest={format_utc_ms(latest_f.funding_time_ms)}",
                value_role=ValueRole.OBSERVATIONAL_TELEMETRY,
                status=d_status,
                digits=4,
            ),
            "funding_is_stale": funding_is_stale,
            "funding_age_seconds": clean_float(f_age_ms / 1000.0, 2),
            "mark_index_basis_bps": basis_metric,
            "open_interest_base": oi_metric,
            "dvol_30d_pct": dvol_metric,
            "provenance": {
                "source_identity": derivatives_snapshot.source_identity,
                "data_provenance": derivatives_snapshot.data_provenance,
                "observed_at_utc": (
                    derivatives_snapshot.observed_at_utc
                    if snap_avail_ok
                    else format_utc_ms(latest_f.funding_time_ms)
                ),
                "available_at_utc": format_utc_ms(latest_f.available_at_ms),
            },
        },
        latest_f.funding_rate_per_8h,
        funding_is_stale,
    )


def _assert_snapshot_matches(
    snapshot: SharedMarketSnapshot,
    *,
    snapshot_digest: str | None,
    instrument: InstrumentIdentity,
    as_of_utc: str,
) -> None:
    if snapshot_digest is not None and snapshot.snapshot_digest != snapshot_digest:
        raise SnapshotMismatchError(
            f"Requested snapshot_digest {snapshot_digest!r} does not match "
            f"SharedMarketSnapshot digest {snapshot.snapshot_digest!r}"
        )
    if not snapshot.instrument.matches(instrument):
        raise SnapshotMismatchError(
            f"Snapshot instrument {snapshot.instrument.canonical_key!r} does not match "
            f"requested instrument {instrument.canonical_key!r}"
        )
    if parse_utc_iso_to_ms(snapshot.as_of_utc) != parse_utc_iso_to_ms(as_of_utc):
        raise SnapshotMismatchError(
            f"Snapshot as_of_utc {snapshot.as_of_utc!r} does not match requested {as_of_utc!r}"
        )


# ---------------------------------------------------------------------------
# Phase 1 Builder: SharedMarketSnapshot (Constructed Once, Reused Everywhere)
# ---------------------------------------------------------------------------


def build_shared_market_snapshot(
    request: MarketRiskBriefRequest,
    *,
    bar_series: BarSeries | None = None,
    derivatives_snapshot: DerivativesSnapshot | None = None,
) -> SharedMarketSnapshot:
    """Build an immutable SharedMarketSnapshot once per request with reproducible digest."""
    as_of_ms = request.as_of_ms
    as_of_canon = format_utc_ms(as_of_ms)

    # Reuse P1 causal bar filter strictly (enforces instrument match, closed bars, replay cutoff)
    p1_probe = RiskProfileRequest(
        instrument=request.instrument,
        as_of_utc=as_of_canon,
        horizon=request.horizon,
        max_data_age_seconds=request.max_data_age_seconds,
        historical_replay_mode=request.historical_replay_mode,
    )
    filtered = validate_and_filter_bars(bar_series, p1_probe) if bar_series is not None else None

    deriv_ctx, latest_fr, funding_stale = _build_derivatives_context_dict(
        request.instrument,
        as_of_ms,
        request.max_data_age_seconds,
        request.historical_replay_mode,
        derivatives_snapshot,
    )

    sources: list[str] = []
    if bar_series is not None:
        sources.append(bar_series.source_identity)
    if derivatives_snapshot is not None:
        sources.append(derivatives_snapshot.source_identity)

    if filtered is None or not filtered.bars or bar_series is None:
        freshness = FreshnessStatus.MISSING.value
        ref_price = None
        ref_prov = "MISSING_OBSERVED_PRICE"
        bars_t: tuple[OhlcBar, ...] = ()
        avail_t: tuple[str, ...] = ()
        bar_int = bar_series.bar_interval_ms if bar_series is not None else None
        pub_lag = bar_series.publication_lag_ms if bar_series is not None else 0
        last_bar_utc = None
        cov_ratio = 0.0
        miss_bars = 0
        is_stale = True
        data_prov = bar_series.data_provenance if bar_series is not None else "NO_MARKET_DATA_AVAILABLE"
        rej_fut = filtered.rejected_future_or_incomplete if filtered else 0
        rej_cut = filtered.rejected_post_cutoff if filtered else 0
    else:
        bars_t = filtered.bars
        pub_lag = bar_series.publication_lag_ms
        if bar_series.bar_available_at_ms is not None:
            first_seen = {
                b.open_time_ms: received
                for b, received in zip(bar_series.bars, bar_series.bar_available_at_ms)
            }
            avail_t = tuple(format_utc_ms(first_seen[b.open_time_ms]) for b in bars_t)
        else:
            avail_t = tuple(format_utc_ms(b.close_time_ms + pub_lag) for b in bars_t)
        bar_int = bar_series.bar_interval_ms
        last_bar_utc = filtered.provenance.last_closed_bar_utc
        cov_ratio = float(filtered.provenance.coverage_ratio or 0.0)
        miss_bars = filtered.missing_bars
        is_stale = bool(filtered.is_stale)
        data_prov = bar_series.data_provenance
        rej_fut = filtered.rejected_future_or_incomplete
        rej_cut = filtered.rejected_post_cutoff
        if is_stale:
            freshness = FreshnessStatus.STALE.value
            ref_price = None
            ref_prov = "STALE_OBSERVED_PRICE_WITHHELD"
        else:
            freshness = FreshnessStatus.FRESH.value
            ref_price = clean_float(filtered.last_close_price, 6)
            ref_prov = (
                "NATIVE_PIT_LAST_CLOSED_BAR_CLOSE"
                if data_prov.startswith("NATIVE_PIT")
                else "OBSERVED_LAST_CLOSED_BAR_CLOSE"
            )

    # Reproducible digest over canonical snapshot content (bars hashed deterministically)
    bar_digest = canonical_sha256(
        [(b.open_time_ms, b.close_time_ms, b.open, b.high, b.low, b.close) for b in bars_t]
    )
    snap_digest = canonical_sha256(
        {
            "instrument": request.instrument.canonical_key,
            "as_of_utc": as_of_canon,
            "last_closed_bar_utc": last_bar_utc,
            "reference_price": ref_price,
            "reference_price_provenance": ref_prov,
            "bar_interval_ms": bar_int,
            "bar_count": len(bars_t),
            "bars_sha256": bar_digest,
            "publication_lag_ms": pub_lag,
            "derivatives_context": deriv_ctx,
            "latest_funding_rate_per_8h": latest_fr,
            "funding_is_stale": funding_stale,
            "source_identities": sources,
            "data_provenance": data_prov,
            "coverage_ratio": cov_ratio,
            "missing_bars": miss_bars,
            "max_data_age_seconds": request.max_data_age_seconds,
            "freshness_status": freshness,
            "historical_replay_mode": request.historical_replay_mode,
        },
        prefix="snap_",
    )

    return SharedMarketSnapshot(
        instrument=request.instrument,
        as_of_utc=as_of_canon,
        last_closed_bar_utc=last_bar_utc,
        reference_price=ref_price,
        reference_price_provenance=ref_prov,
        bar_interval_ms=bar_int,
        bars=bars_t,
        bar_availability_utc=avail_t,
        publication_lag_ms=pub_lag,
        derivatives_context=deriv_ctx,
        latest_funding_rate_per_8h=latest_fr,
        funding_is_stale=funding_stale,
        source_identities=tuple(sources),
        data_provenance=data_prov,
        coverage_ratio=cov_ratio,
        missing_bars=miss_bars,
        is_stale=is_stale,
        max_data_age_seconds=request.max_data_age_seconds,
        freshness_status=freshness,
        historical_replay_mode=request.historical_replay_mode,
        snapshot_digest=snap_digest,
        rejected_future_or_incomplete_bars=rej_fut,
        rejected_post_cutoff_bars=rej_cut,
    )


def load_shared_market_snapshot(
    request: MarketRiskBriefRequest,
    *,
    exports_root: Path | None = None,
    evidence_root: Path | None = None,
) -> SharedMarketSnapshot:
    """As-of snapshot from Native-PIT first (operational), archives only for history.

    Operational reference_price can ONLY come from previously received, closed,
    exact-instrument native bars. An archive never substitutes if that source
    is absent/stale. Historical replay retains the original archive-only path.
    """
    bar_series: BarSeries | None = None
    deriv_snap: DerivativesSnapshot | None = None
    if request.historical_replay_mode:
        if exports_root is not None:
            bar_series = load_local_historical_bars(
                request.instrument, request.as_of_utc,
                exports_root=exports_root, historical_replay_mode=True,
                lookback_days=request.lookback_days,
            )
            deriv_snap = load_local_historical_funding(
                request.instrument, request.as_of_utc,
                exports_root=exports_root, historical_replay_mode=True,
            )
    elif evidence_root is not None:
        native_bars = load_native_pit_bars(
            request.instrument, evidence_root, request.as_of_utc,
            lookback_days=request.lookback_days,
        )
        bar_series = native_bars
        # Archives are history ONLY, never an operational reference-price source.
        # If native bars exist, supplement strictly BEFORE the first native bar.
        # The mixed provenance label must retain the archive origin visibly.
        if native_bars is not None and exports_root is not None:
            archive = load_local_historical_bars(
                request.instrument, request.as_of_utc,
                exports_root=exports_root, historical_replay_mode=False,
                lookback_days=request.lookback_days,
            )
            if archive is not None:
                earliest_native_open = native_bars.bars[0].open_time_ms
                previous_archive = tuple(
                    b for b in archive.bars
                    if b.close_time_ms < earliest_native_open
                )
                if previous_archive:
                    bar_series = BarSeries(
                        instrument=request.instrument,
                        bar_interval_ms=native_bars.bar_interval_ms,
                        bars=previous_archive + native_bars.bars,
                        source_identity=(
                            native_bars.source_identity + " + " + archive.source_identity
                        ),
                        data_provenance="NATIVE_PIT_WITH_HISTORICAL_NON_NATIVE_PIT_ARCHIVE",
                        publication_lag_ms=0,
                        observed_at_utc=native_bars.observed_at_utc,
                        bar_available_at_ms=(
                            tuple(b.close_time_ms + archive.publication_lag_ms
                                  for b in previous_archive)
                            + (
                                native_bars.bar_available_at_ms
                                or tuple(b.close_time_ms for b in native_bars.bars)
                            )
                        ),
                    )
        deriv_snap = load_native_pit_snapshot(
            request.instrument, evidence_root, request.as_of_utc,
        )
    # Operational call without evidence_root intentionally returns no market
    # reference price, even if an archive root was supplied.

    return build_shared_market_snapshot(
        request, bar_series=bar_series, derivatives_snapshot=deriv_snap,
    )


# ---------------------------------------------------------------------------
# Phase 2 — P2-A: Market Risk Intelligence (No Position Required)
# ---------------------------------------------------------------------------


def build_market_risk_brief(
    request: MarketRiskBriefRequest,
    snapshot: SharedMarketSnapshot,
    *,
    min_observations: int = DEFAULT_MIN_NON_OVERLAPPING_EXCURSION_OBS,
) -> MarketRiskBriefAssessment:
    """P2-A: Standalone position-free market risk intelligence from SharedMarketSnapshot."""
    _assert_snapshot_matches(
        snapshot,
        snapshot_digest=None,
        instrument=request.instrument,
        as_of_utc=request.as_of_utc,
    )
    h_enum = request.horizon_enum
    as_of_ms = request.as_of_ms
    bars = snapshot.bars
    bar_int = snapshot.bar_interval_ms or FIVE_MIN_MS

    # 1) Matured non-overlapping windows for RV percentile & P50/P75/P90/P95 excursions
    win = _extract_matured_non_overlapping_windows(
        bars, bar_int, h_enum, as_of_ms, publication_lag_ms=snapshot.publication_lag_ms
    )
    n_nonov = win["n_nonov"]

    # 2) Realized Volatility + Historical RV Percentile Context
    rv_deps = {
        "shared_market_snapshot": DependencyClass.REQUIRED.value,
        "closed_historical_bars": DependencyClass.REQUIRED.value,
    }
    if not bars or snapshot.bar_interval_ms is None:
        rv_block = AssessmentBlock(
            status=OutputStatus.INSUFFICIENT_DATA.value,
            dependencies=rv_deps,
            data={
                "semantic_label": P2SemanticLabel.HISTORICAL_DESCRIPTIVE.value,
                "reason": "No closed historical bars available for requested instrument.",
            },
            abstention_reasons=("MISSING_CLOSED_HISTORICAL_BARS",),
        )
    else:
        rv_core = compute_realized_volatility(
            bars,
            bar_int,
            h_enum,
            coverage_label=f"coverage_ratio={snapshot.coverage_ratio}",
        )
        rv_curr = (rv_core.get("realized_variance_horizon") or {}).get("value")
        if rv_core.get("status") == OutputStatus.VALID.value and rv_curr is not None and n_nonov >= min_observations:
            s_rvs = sorted(win["rvs"])
            le_count = sum(1 for v in s_rvs if v <= rv_curr)
            pct_rank = (le_count / len(s_rvs)) * 100.0
            p_start = format_utc_ms(win["window_starts"][0])
            p_end = format_utc_ms(win["window_starts"][-1] + h_enum.milliseconds)
            rv_cov = f"effective_non_overlapping_n={n_nonov}; window={p_start}..{p_end}"
            rv_pct_ctx: dict[str, Any] = {
                "status": OutputStatus.VALID.value,
                "semantic_label": P2SemanticLabel.HISTORICAL_DESCRIPTIVE.value,
                "effective_non_overlapping_count": n_nonov,
                "observation_window_start_utc": p_start,
                "observation_window_end_utc": p_end,
                "current_rv_percentile_rank": _metric(
                    pct_rank,
                    unit="percentile_0_to_100",
                    horizon=h_enum.value,
                    coverage=rv_cov,
                    value_role=ValueRole.HISTORICAL_DESCRIPTION,
                    caveats=("HISTORICAL_DESCRIPTIVE_NOT_CALIBRATED_FORECAST",),
                    digits=2,
                ),
                "historical_rv_percentiles": {
                    "p50": _metric(_quantile_linear(s_rvs, 0.50), unit="variance_per_horizon", horizon=h_enum.value, coverage=rv_cov, value_role=ValueRole.HISTORICAL_DESCRIPTION, digits=8),
                    "p75": _metric(_quantile_linear(s_rvs, 0.75), unit="variance_per_horizon", horizon=h_enum.value, coverage=rv_cov, value_role=ValueRole.HISTORICAL_DESCRIPTION, digits=8),
                    "p90": _metric(_quantile_linear(s_rvs, 0.90), unit="variance_per_horizon", horizon=h_enum.value, coverage=rv_cov, value_role=ValueRole.HISTORICAL_DESCRIPTION, digits=8),
                    "p95": _metric(_quantile_linear(s_rvs, 0.95), unit="variance_per_horizon", horizon=h_enum.value, coverage=rv_cov, value_role=ValueRole.HISTORICAL_DESCRIPTION, digits=8),
                },
            }
        else:
            rv_pct_ctx = {
                "status": OutputStatus.INSUFFICIENT_DATA.value,
                "semantic_label": P2SemanticLabel.HISTORICAL_DESCRIPTIVE.value,
                "effective_non_overlapping_count": n_nonov,
                "reason": f"Need >= {min_observations} matured non-overlapping windows for RV percentile context (got {n_nonov}).",
            }
        rv_core["semantic_label"] = P2SemanticLabel.HISTORICAL_DESCRIPTIVE.value
        rv_core["historical_rv_percentile_context"] = rv_pct_ctx
        rv_block = AssessmentBlock(
            status=rv_core.get("status", OutputStatus.INSUFFICIENT_DATA.value),
            dependencies=rv_deps,
            data=rv_core,
            caveats=("HISTORICAL_DESCRIPTIVE_NOT_CALIBRATED_FORECAST",),
            abstention_reasons=() if rv_core.get("status") == OutputStatus.VALID.value else ("INSUFFICIENT_CONTIGUOUS_RV_HISTORY",),
        )

    # 3) Separate Historical Up/Down (plus Terminal & Max-Abs) Excursions: P50 / P75 / P90 / P95
    exc_deps = {
        "shared_market_snapshot": DependencyClass.REQUIRED.value,
        "matured_non_overlapping_windows": DependencyClass.REQUIRED.value,
    }
    if n_nonov < min_observations:
        exc_block = AssessmentBlock(
            status=OutputStatus.INSUFFICIENT_DATA.value,
            dependencies=exc_deps,
            data={
                "semantic_label": P2SemanticLabel.HISTORICAL_DESCRIPTIVE.value,
                "effective_non_overlapping_count": n_nonov,
                "skipped_incomplete_windows": win["skipped"],
                "bar_granularity_seconds": bar_int // 1000 if snapshot.bar_interval_ms else None,
                "provenance_label": snapshot.data_provenance,
                "reason": (
                    win["reason"]
                    or f"Insufficient strictly matured non-overlapping windows for {h_enum.value}: got {n_nonov}, require >= {min_observations}"
                ),
            },
            caveats=("NO_SYNTHETIC_HISTORICAL_PERCENTILES",),
            abstention_reasons=("INSUFFICIENT_MATURED_EXCURSION_WINDOWS",),
        )
    else:
        tot_att = n_nonov + win["skipped"]
        w_cov = n_nonov / tot_att if tot_att > 0 else 0.0
        p_start = format_utc_ms(win["window_starts"][0])
        p_end = format_utc_ms(win["window_starts"][-1] + h_enum.milliseconds)
        lookback_d = round((win["window_starts"][-1] + h_enum.milliseconds - win["window_starts"][0]) / float(DAY_MS), 2)
        cov_str = f"effective_non_overlapping_n={n_nonov}; window_coverage={w_cov:.4f}; {bar_int // 1000}s bars"
        exc_caveats = (
            "HISTORICAL_DESCRIPTIVE_NOT_CALIBRATED_FORECAST",
            "OHLC_CANNOT_ORDER_SAME_BAR_DUAL_BARRIERS",
        )
        distributions: dict[str, Any] = {}
        for mname in ("max_up_excursion", "max_down_excursion", "abs_terminal_return", "max_abs_excursion"):
            s_vals = sorted(win[mname])
            distributions[mname] = {
                "p50": _metric(_quantile_linear(s_vals, 0.50), unit="fraction_return", horizon=h_enum.value, coverage=cov_str, value_role=ValueRole.HISTORICAL_DESCRIPTION, caveats=exc_caveats),
                "p75": _metric(_quantile_linear(s_vals, 0.75), unit="fraction_return", horizon=h_enum.value, coverage=cov_str, value_role=ValueRole.HISTORICAL_DESCRIPTION, caveats=exc_caveats),
                "p90": _metric(_quantile_linear(s_vals, 0.90), unit="fraction_return", horizon=h_enum.value, coverage=cov_str, value_role=ValueRole.HISTORICAL_DESCRIPTION, caveats=exc_caveats),
                "p95": _metric(_quantile_linear(s_vals, 0.95), unit="fraction_return", horizon=h_enum.value, coverage=cov_str, value_role=ValueRole.HISTORICAL_DESCRIPTION, caveats=exc_caveats),
                "mean": _metric(sum(s_vals) / len(s_vals), unit="fraction_return", horizon=h_enum.value, coverage=cov_str, value_role=ValueRole.HISTORICAL_DESCRIPTION, caveats=exc_caveats),
            }
        exc_block = AssessmentBlock(
            status=OutputStatus.VALID.value,
            dependencies=exc_deps,
            data={
                "semantic_label": P2SemanticLabel.HISTORICAL_DESCRIPTIVE.value,
                "effective_non_overlapping_count": n_nonov,
                "skipped_incomplete_windows": win["skipped"],
                "window_coverage_ratio": round(w_cov, 6),
                "bar_granularity_seconds": bar_int // 1000,
                "sub_bars_per_horizon": win["sub_bars"],
                "lookback_days": lookback_d,
                "historical_period_start_utc": p_start,
                "historical_period_end_utc": p_end,
                "provenance_label": snapshot.data_provenance,
                "distributions": distributions,
            },
            caveats=exc_caveats,
        )

    # 4) Authorized EWMA Baseline Reference (strictly 24H/72H BTCUSDT USD-M only; BASELINE_ONLY)
    ewma_raw = compute_ewma_reference(request.instrument, h_enum, bars, bar_int)
    ewma_status = ewma_raw.get("status", OutputStatus.NOT_AUTHORIZED.value)
    ewma_block = AssessmentBlock(
        status=ewma_status,
        dependencies={
            "shared_market_snapshot": DependencyClass.REQUIRED.value,
            "ewma_p0_authorization": DependencyClass.REQUIRED.value,
        },
        data=ewma_raw,
        caveats=tuple(ewma_raw.get("caveats", ())),
        abstention_reasons=() if ewma_status == OutputStatus.BASELINE_ONLY.value else (f"EWMA_{ewma_status}",),
    )

    # 5) Derivatives Context Block (deep detached plain copy from immutable snapshot)
    d_ctx = _normalize_for_json(snapshot.derivatives_context)
    d_status = d_ctx.get("status", OutputStatus.INSUFFICIENT_DATA.value)
    deriv_block = AssessmentBlock(
        status=d_status,
        dependencies={
            "instrument_identity": DependencyClass.REQUIRED.value,
            "derivatives_telemetry": (
                DependencyClass.OPTIONAL.value
                if request.instrument.instrument_type == InstrumentType.USD_M_PERPETUAL.value
                else DependencyClass.NOT_APPLICABLE.value
            ),
        },
        data=d_ctx,
        caveats=("OBSERVED_TELEMETRY_NOT_GUARANTEED_FUTURE_RATES",),
        abstention_reasons=() if d_status == OutputStatus.VALID.value else ("DERIVATIVES_CONTEXT_UNAVAILABLE_OR_STALE",),
    )

    is_fresh = snapshot.freshness_status == FreshnessStatus.FRESH.value and snapshot.reference_price is not None
    overall = OutputStatus.VALID if is_fresh else OutputStatus.INSUFFICIENT_DATA
    scope = AssessmentScope.MARKET_LINKED if is_fresh else AssessmentScope.UNAVAILABLE
    top_abst = () if is_fresh else (f"OBSERVED_MARKET_PRICE_{snapshot.freshness_status}",)

    return MarketRiskBriefAssessment(
        schema_version=P2_SCHEMA_VERSION,
        code_version=resolve_code_version(),
        request_digest=request.request_digest,
        snapshot_digest=snapshot.snapshot_digest,
        as_of_utc=snapshot.as_of_utc,
        instrument=request.instrument,
        horizon=request.horizon,
        overall_validity=overall.value,
        assessment_scope=scope.value,
        opportunity_status=OPPORTUNITY_STATUS_NO_VALIDATED,
        snapshot_summary=snapshot.summary_dict(),
        realized_volatility_block=rv_block,
        historical_excursion_block=exc_block,
        ewma_reference_block=ewma_block,
        derivatives_context_block=deriv_block,
        caveats=(
            "HISTORICAL_DESCRIPTIVE_RISK_INTELLIGENCE_ONLY",
            "NO_CALIBRATED_FUTURE_FORECAST",
            "NO_VALIDATED_OPPORTUNITY",
        ),
        abstention_reasons=top_abst,
    )


# ---------------------------------------------------------------------------
# Phase 3 — P2-B: Objective Direction-Neutral Stress Grid
# ---------------------------------------------------------------------------


def build_objective_stress_grid(
    request: StressGridRequest,
    snapshot: SharedMarketSnapshot,
    *,
    market_brief: MarketRiskBriefAssessment | None = None,
    min_observations: int = DEFAULT_MIN_NON_OVERLAPPING_EXCURSION_OBS,
) -> StressGridAssessment:
    """P2-B: Symmetric, direction-neutral price stress grid from SharedMarketSnapshot."""
    _assert_snapshot_matches(
        snapshot,
        snapshot_digest=request.snapshot_digest,
        instrument=request.instrument,
        as_of_utc=request.as_of_utc,
    )
    h_enum = Horizon(request.horizon)
    as_of_ms = parse_utc_iso_to_ms(snapshot.as_of_utc)
    ref_price = snapshot.reference_price

    # Extract strictly matured non-overlapping same-instrument/same-horizon excursions
    bar_int = snapshot.bar_interval_ms or FIVE_MIN_MS
    win = _extract_matured_non_overlapping_windows(
        snapshot.bars, bar_int, h_enum, as_of_ms, publication_lag_ms=snapshot.publication_lag_ms
    )
    n_nonov = win["n_nonov"]
    has_hist = n_nonov >= min_observations
    obs_start = format_utc_ms(win["window_starts"][0]) if has_hist else None
    obs_end = format_utc_ms(win["window_starts"][-1] + h_enum.milliseconds) if has_hist else None

    sg_deps = {
        "shared_market_snapshot": DependencyClass.REQUIRED.value,
        "observed_reference_price": DependencyClass.REQUIRED.value,
        "historical_excursion_exceedance": DependencyClass.OPTIONAL.value,
        "reference_notional_hypothetical_columns": DependencyClass.OPTIONAL.value,
        "margin_liquidation_assumptions": DependencyClass.OPTIONAL.value,
    }

    if ref_price is None or snapshot.freshness_status != FreshnessStatus.FRESH.value:
        sg_block = AssessmentBlock(
            status=OutputStatus.INSUFFICIENT_DATA.value,
            dependencies=sg_deps,
            data={
                "semantic_label": P2SemanticLabel.DETERMINISTIC_GEOMETRY.value,
                "reason": (
                    f"Observed reference price is {snapshot.freshness_status}; "
                    "cannot anchor objective stress grid without a fresh verified market price."
                ),
                "rows": [],
            },
            abstention_reasons=(f"OBSERVED_REFERENCE_PRICE_{snapshot.freshness_status}",),
        )
        anch_block = AssessmentBlock(
            status=OutputStatus.INSUFFICIENT_DATA.value,
            dependencies={"observed_reference_price": DependencyClass.REQUIRED.value},
            data={"reason": "No fresh reference price for historical excursion price anchors."},
            abstention_reasons=("NO_FRESH_REFERENCE_PRICE",),
        )
        return StressGridAssessment(
            schema_version=P2_SCHEMA_VERSION,
            code_version=resolve_code_version(),
            request_digest=request.request_digest,
            snapshot_digest=snapshot.snapshot_digest,
            as_of_utc=snapshot.as_of_utc,
            instrument=request.instrument,
            horizon=request.horizon,
            overall_validity=OutputStatus.INSUFFICIENT_DATA.value,
            assessment_scope=AssessmentScope.UNAVAILABLE.value,
            opportunity_status=OPPORTUNITY_STATUS_NO_VALIDATED,
            snapshot_summary=snapshot.summary_dict(),
            stress_grid_block=sg_block,
            historical_anchors_block=anch_block,
            caveats=("MISSING_OR_STALE_REFERENCE_PRICE_NO_SUBSTITUTION",),
            abstention_reasons=(f"OBSERVED_REFERENCE_PRICE_{snapshot.freshness_status}",),
        )

    is_inverse = request.instrument.instrument_type == InstrumentType.COIN_M_DELIVERY.value
    is_spot_cash = (
        request.instrument.instrument_type == InstrumentType.SPOT.value
        and request.margin_model == MarginModel.CASH_SPOT.value
    )
    costs = request.cost_assumptions
    cost_sem = _classify_execution_costs(costs, include_tp_branch=False)
    has_exec_costs = bool(cost_sem["has_fee_assumptions"])
    entry_fee = (costs.entry_fee_rate or 0.0) if has_exec_costs and costs else 0.0
    exit_fee = (costs.resolved_sl_exit_fee_rate or 0.0) if has_exec_costs and costs else 0.0
    entry_slip = (costs.entry_slippage_rate or 0.0) if costs else 0.0
    exit_slip = (costs.sl_exit_slippage_rate or 0.0) if costs else 0.0
    half_spread = (costs.half_spread_rate or 0.0) if costs else 0.0

    # Fix 2 & Fix 3: Liquidation summary status computed strictly from actual per-side P1 results
    liq_summary: dict[str, Any]
    if request.reference_notional is None:
        liq_summary = {
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "reason": "No reference_notional supplied; stress grid reports objective price levels only.",
        }
    elif is_spot_cash:
        pos_long = HypotheticalPosition(
            side=PositionSide.LONG.value,
            entry_price=ref_price,
            quantity_base=request.reference_notional / ref_price,
            margin_model=MarginModel.CASH_SPOT.value,
            collateral_amount=request.collateral_amount,
            collateral_currency=request.collateral_currency,
        )
        p1_long = RiskProfileRequest(
            instrument=request.instrument,
            as_of_utc=snapshot.as_of_utc,
            horizon=request.horizon,
            hypothetical_position=pos_long,
            cost_assumptions=costs,
            historical_replay_mode=snapshot.historical_replay_mode,
        )
        long_liq = compute_scenario_geometry(p1_long, observed_market_price_available=True).data.get("liquidation_boundary")
        short_liq = {
            "label": "ESTIMATED_LIQUIDATION_BOUNDARY",
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "reason": "SPOT_CASH_SHORT_UNSUPPORTED_WITHOUT_EXPLICIT_BORROW_OR_MARGIN_CONTRACT",
            "caveats": ["SPOT_CASH_ACCOUNT_CANNOT_SHORT_WITHOUT_BORROW_CONTRACT"],
        }
        liq_summary = {
            "status": long_liq.get("status", OutputStatus.INSUFFICIENT_DATA.value) if isinstance(long_liq, dict) else OutputStatus.INSUFFICIENT_DATA.value,
            "direction_selection": "SPOT_CASH_LONG_ONLY_SHORT_SUPPRESSED",
            "hypothetical_long_liquidation": long_liq,
            "hypothetical_short_liquidation": short_liq,
        }
    else:
        # Delegate symmetrically to P1 compute_scenario_geometry for BOTH Long and Short;
        # derive overall status strictly from the actual per-side P1 results (covers isolated/cross/portfolio!)
        liq_by_side: dict[str, Any] = {}
        for side in (PositionSide.LONG.value, PositionSide.SHORT.value):
            pos = HypotheticalPosition(
                side=side,
                entry_price=ref_price,
                quantity_base=(None if is_inverse else request.reference_notional / ref_price),
                notional_usd=(request.reference_notional if is_inverse else None),
                margin_model=request.margin_model,
                collateral_amount=request.collateral_amount,
                collateral_currency=request.collateral_currency,
                maintenance_margin_rate=request.maintenance_margin_rate,
                fee_reserve_amount=request.fee_reserve_amount,
                contract_size_usd=request.contract_size_usd,
                mark_price_convention=request.mark_price_convention,
            )
            p1_req = RiskProfileRequest(
                instrument=request.instrument,
                as_of_utc=snapshot.as_of_utc,
                horizon=request.horizon,
                hypothetical_position=pos,
                cost_assumptions=costs,
                historical_replay_mode=snapshot.historical_replay_mode,
            )
            liq_by_side[side.lower()] = compute_scenario_geometry(
                p1_req, observed_market_price_available=True
            ).data.get("liquidation_boundary")

        long_res = liq_by_side["long"] or {"status": OutputStatus.INSUFFICIENT_DATA.value}
        short_res = liq_by_side["short"] or {"status": OutputStatus.INSUFFICIENT_DATA.value}
        both_valid = (
            long_res.get("status") == OutputStatus.VALID.value
            and short_res.get("status") == OutputStatus.VALID.value
        )
        agg_missing: list[str] = []
        agg_reasons: list[str] = []
        for s_lbl, res_obj in (("long", long_res), ("short", short_res)):
            if res_obj.get("status") != OutputStatus.VALID.value:
                for m_spec in res_obj.get("missing_specifications") or ():
                    if m_spec not in agg_missing:
                        agg_missing.append(m_spec)
                if res_obj.get("reason"):
                    agg_reasons.append(f"{s_lbl}:{res_obj['reason']}")
        liq_summary = {
            "status": OutputStatus.VALID.value if both_valid else OutputStatus.INSUFFICIENT_DATA.value,
            "margin_model": request.margin_model,
            "direction_selection": "SYMMETRIC_BOTH_SIDES_NONE_SELECTED",
            "hypothetical_long_liquidation": long_res,
            "hypothetical_short_liquidation": short_res,
            "missing_specifications": agg_missing,
            "branch_reasons": agg_reasons,
        }

    # Build symmetric shock rows
    rows: list[dict[str, Any]] = []
    for s_frac in request.shock_grid:
        p_shock = ref_price * (1.0 + s_frac)
        direction = "UPWARD" if s_frac > 0.0 else "DOWNWARD"
        abs_s = abs(s_frac)
        if has_hist:
            series = win["max_up_excursion"] if s_frac > 0.0 else win["max_down_excursion"]
            num = sum(1 for v in series if v >= abs_s)
            exc_info: dict[str, Any] = {
                "status": OutputStatus.VALID.value,
                "semantic_label": P2SemanticLabel.HISTORICAL_EXCURSION_EXCEEDANCE.value,
                "direction": direction,
                "numerator": num,
                "denominator": n_nonov,
                "frequency": clean_float(num / n_nonov, 6),
                "observation_window_start_utc": obs_start,
                "observation_window_end_utc": obs_end,
                "caveats": [
                    "NOT_STOP_HIT_OR_TRADE_PROBABILITY",
                    "HISTORICAL_DESCRIPTIVE_FREQUENCY_ONLY",
                ],
            }
        else:
            exc_info = {
                "status": OutputStatus.INSUFFICIENT_DATA.value,
                "semantic_label": P2SemanticLabel.HISTORICAL_EXCURSION_EXCEEDANCE.value,
                "direction": direction,
                "reason": f"Insufficient matured windows ({n_nonov} < {min_observations}).",
            }

        hyp_long = None
        hyp_short = None
        if request.reference_notional is not None:
            notional = request.reference_notional
            if is_inverse:
                q_usd = notional
                if request.contract_size_usd is not None:
                    q_usd = float(math.floor(notional / request.contract_size_usd)) * request.contract_size_usd
                    if q_usd <= 0.0:
                        raise ValueError("Inverse COIN-M reference_notional rounds to 0 contracts")
                e_cost_btc = (q_usd / ref_price) * (entry_fee + entry_slip + half_spread) if has_exec_costs else 0.0
                x_cost_btc = (q_usd / p_shock) * (exit_fee + exit_slip + half_spread) if has_exec_costs else 0.0
                for side_sign, target in ((1.0, "long"), (-1.0, "short")):
                    gp_btc = side_sign * q_usd * (1.0 / ref_price - 1.0 / p_shock)
                    np_btc = (gp_btc - e_cost_btc - x_cost_btc) if has_exec_costs else None
                    eq_btc = (request.collateral_amount + gp_btc) if request.collateral_amount is not None else None
                    col_obj = {
                        "status": OutputStatus.VALID.value,
                        "semantic_label": P2SemanticLabel.DETERMINISTIC_GEOMETRY.value,
                        "hypothetical_assumption": "SYMMETRIC_REFERENCE_NOTIONAL_EXAMPLE",
                        "notional_usd": clean_float(q_usd, 4),
                        "gross_pnl_btc": clean_float(gp_btc, 8),
                        "gross_pnl_usd_equiv": clean_float(gp_btc * p_shock, 4),
                        "net_pnl_btc": clean_float(np_btc, 8),
                        "cost_completeness": cost_sem["cost_completeness"],
                        "equity_btc_gross": clean_float(eq_btc, 8),
                    }
                    if target == "long":
                        hyp_long = col_obj
                    else:
                        hyp_short = col_obj
            else:
                qty_base = notional / ref_price
                e_cost_q = notional * (entry_fee + entry_slip + half_spread) if has_exec_costs else 0.0
                x_cost_q = (qty_base * p_shock) * (exit_fee + exit_slip + half_spread) if has_exec_costs else 0.0
                for side_sign, target in ((1.0, "long"), (-1.0, "short")):
                    if target == "short" and is_spot_cash:
                        hyp_short = {
                            "status": OutputStatus.INSUFFICIENT_DATA.value,
                            "semantic_label": P2SemanticLabel.DETERMINISTIC_GEOMETRY.value,
                            "reason": "SPOT_CASH_SHORT_UNSUPPORTED_WITHOUT_EXPLICIT_BORROW_OR_MARGIN_CONTRACT",
                            "caveats": ["SPOT_CASH_ACCOUNT_CANNOT_SHORT_WITHOUT_BORROW_CONTRACT"],
                        }
                        continue
                    gp_q = side_sign * qty_base * (p_shock - ref_price)
                    np_q = (gp_q - e_cost_q - x_cost_q) if has_exec_costs else None
                    eq_q = (request.collateral_amount + gp_q) if request.collateral_amount is not None else None
                    col_obj = {
                        "status": OutputStatus.VALID.value,
                        "semantic_label": P2SemanticLabel.DETERMINISTIC_GEOMETRY.value,
                        "hypothetical_assumption": (
                            "SPOT_CASH_LONG_EXAMPLE" if is_spot_cash else "SYMMETRIC_REFERENCE_NOTIONAL_EXAMPLE"
                        ),
                        "reference_notional_quote": clean_float(notional, 4),
                        "quantity_base": clean_float(qty_base, 8),
                        "gross_pnl_quote": clean_float(gp_q, 4),
                        "net_pnl_ex_funding_quote": clean_float(np_q, 4),
                        "cost_completeness": cost_sem["cost_completeness"],
                        "equity_quote_gross": clean_float(eq_q, 4),
                    }
                    if target == "long":
                        hyp_long = col_obj
                    else:
                        hyp_short = col_obj

        rows.append({
            "shock_fraction": s_frac,
            "shock_pct": round(s_frac * 100.0, 2),
            "direction": direction,
            "shocked_price": clean_float(p_shock, 4),
            "historical_exceedance": exc_info,
            "hypothetical_long": hyp_long,
            "hypothetical_short": hyp_short,
        })

    sg_block = AssessmentBlock(
        status=OutputStatus.VALID.value,
        dependencies=sg_deps,
        data={
            "semantic_label": P2SemanticLabel.DETERMINISTIC_GEOMETRY.value,
            "direction_neutral": True,
            "reference_price": ref_price,
            "reference_price_provenance": snapshot.reference_price_provenance,
            "reference_notional_supplied": request.reference_notional,
            "execution_cost_semantics": cost_sem,
            "rows": rows,
            "liquidation_summary": liq_summary,
        },
        caveats=(
            "SYMMETRIC_DIRECTION_NEUTRAL_STRESS_GRID",
            "HISTORICAL_EXCURSION_EXCEEDANCE_IS_NOT_STOP_HIT_PROBABILITY",
        ),
    )

    # Historical excursion anchors (same instrument, same horizon)
    if not request.include_historical_anchors:
        anch_block = AssessmentBlock(
            status=OutputStatus.INSUFFICIENT_DATA.value,
            dependencies={"include_historical_anchors": DependencyClass.OPTIONAL.value},
            data={"reason": "Historical excursion anchors disabled by request."},
        )
    elif not has_hist:
        anch_block = AssessmentBlock(
            status=OutputStatus.INSUFFICIENT_DATA.value,
            dependencies={"matured_non_overlapping_windows": DependencyClass.REQUIRED.value},
            data={
                "semantic_label": P2SemanticLabel.HISTORICAL_DESCRIPTIVE.value,
                "effective_non_overlapping_count": n_nonov,
                "reason": f"Insufficient same-instrument matured windows ({n_nonov} < {min_observations}).",
            },
            abstention_reasons=("INSUFFICIENT_MATURED_EXCURSION_WINDOWS",),
        )
    else:
        s_up = sorted(win["max_up_excursion"])
        s_dn = sorted(win["max_down_excursion"])
        anchors: dict[str, Any] = {"upward": {}, "downward": {}}
        for lbl, q in (("p50", 0.50), ("p75", 0.75), ("p90", 0.90), ("p95", 0.95)):
            u_f = _quantile_linear(s_up, q)
            d_f = _quantile_linear(s_dn, q)
            anchors["upward"][lbl] = {
                "excursion_fraction": clean_float(u_f, 6),
                "anchored_price": clean_float(ref_price * (1.0 + u_f), 4),
            }
            anchors["downward"][lbl] = {
                "excursion_fraction": clean_float(d_f, 6),
                "anchored_price": clean_float(ref_price * (1.0 - d_f), 4),
            }
        anch_block = AssessmentBlock(
            status=OutputStatus.VALID.value,
            dependencies={"matured_non_overlapping_windows": DependencyClass.REQUIRED.value},
            data={
                "semantic_label": P2SemanticLabel.HISTORICAL_DESCRIPTIVE.value,
                "instrument_key": request.instrument.canonical_key,
                "horizon": request.horizon,
                "effective_non_overlapping_count": n_nonov,
                "observation_window_start_utc": obs_start,
                "observation_window_end_utc": obs_end,
                "anchors": anchors,
            },
            caveats=("HISTORICAL_DESCRIPTIVE_ANCHORS_NOT_PRICE_TARGETS",),
        )

    return StressGridAssessment(
        schema_version=P2_SCHEMA_VERSION,
        code_version=resolve_code_version(),
        request_digest=request.request_digest,
        snapshot_digest=snapshot.snapshot_digest,
        as_of_utc=snapshot.as_of_utc,
        instrument=request.instrument,
        horizon=request.horizon,
        overall_validity=OutputStatus.VALID.value,
        assessment_scope=AssessmentScope.MARKET_LINKED.value,
        opportunity_status=OPPORTUNITY_STATUS_NO_VALIDATED,
        snapshot_summary=snapshot.summary_dict(),
        stress_grid_block=sg_block,
        historical_anchors_block=anch_block,
        caveats=(
            "DIRECTION_NEUTRAL_STRESS_GRID_NO_DIRECTION_SELECTED",
            "NO_VALIDATED_OPPORTUNITY",
        ),
        abstention_reasons=(),
    )


# ---------------------------------------------------------------------------
# Phase 4 — P2-C: Optional Position Risk Review (Reusing P1 Geometry)
# ---------------------------------------------------------------------------


def _currency_matches_payoff_unit(budget_currency: str, is_inverse: bool) -> bool:
    cur = budget_currency.strip().upper()
    if is_inverse:
        return cur == "BTC"
    return cur in {"USD", "USDT", "USDC", "BUSD", "QUOTE"}


def build_position_risk_review(
    request: PositionRiskReviewRequest,
    snapshot: SharedMarketSnapshot,
    *,
    market_brief: MarketRiskBriefAssessment | None = None,
    min_observations: int = DEFAULT_MIN_NON_OVERLAPPING_EXCURSION_OBS,
) -> PositionRiskReviewAssessment:
    """P2-C: Optional deterministic & side-specific risk review of an externally supplied decision."""
    _assert_snapshot_matches(
        snapshot,
        snapshot_digest=request.snapshot_digest,
        instrument=request.instrument,
        as_of_utc=request.as_of_utc,
    )
    h_enum = Horizon(request.horizon)
    as_of_ms = parse_utc_iso_to_ms(snapshot.as_of_utc)
    pos = request.position
    is_inverse = request.instrument.instrument_type == InstrumentType.COIN_M_DELIVERY.value
    is_long = pos.side == PositionSide.LONG.value
    has_market_price = snapshot.freshness_status == FreshnessStatus.FRESH.value and snapshot.reference_price is not None

    # Reuse existing P1 scenario geometry engine directly (zero duplicated payoff math)
    p1_req = RiskProfileRequest(
        instrument=request.instrument,
        as_of_utc=snapshot.as_of_utc,
        horizon=request.horizon,
        max_data_age_seconds=snapshot.max_data_age_seconds,
        hypothetical_position=pos,
        cost_assumptions=request.cost_assumptions,
        historical_replay_mode=snapshot.historical_replay_mode,
    )
    hist_exc_for_p1 = (
        market_brief.historical_excursion_block.data
        if (market_brief is not None and market_brief.historical_excursion_block.status == OutputStatus.VALID.value)
        else None
    )
    p1_geom = compute_scenario_geometry(
        p1_req,
        historical_excursion_block=hist_exc_for_p1,
        observed_funding_rate_per_8h=snapshot.latest_funding_rate_per_8h,
        observed_funding_is_stale=snapshot.funding_is_stale,
        observed_market_price_available=has_market_price,
    )

    # Side-specific historical adverse excursion (LONG -> DOWNWARD, SHORT -> UPWARD)
    bar_int = snapshot.bar_interval_ms or FIVE_MIN_MS
    win = _extract_matured_non_overlapping_windows(
        snapshot.bars, bar_int, h_enum, as_of_ms, publication_lag_ms=snapshot.publication_lag_ms
    )
    n_nonov = win["n_nonov"]
    adverse_dir = "DOWNWARD" if is_long else "UPWARD"
    sl = pos.stop_loss_price
    sl_valid = sl is not None and ((is_long and sl < pos.entry_price) or ((not is_long) and sl > pos.entry_price))
    sl_dist_frac = abs(pos.entry_price - sl) / pos.entry_price if (sl_valid and sl is not None) else None

    if n_nonov >= min_observations:
        adv_series = win["max_down_excursion"] if is_long else win["max_up_excursion"]
        s_adv = sorted(adv_series)
        obs_start = format_utc_ms(win["window_starts"][0])
        obs_end = format_utc_ms(win["window_starts"][-1] + h_enum.milliseconds)
        cov_str = f"effective_non_overlapping_n={n_nonov}; adverse_direction={adverse_dir}; window={obs_start}..{obs_end}"
        pcts = {
            "p50": _metric(_quantile_linear(s_adv, 0.50), unit="fraction_return", horizon=h_enum.value, coverage=cov_str, value_role=ValueRole.HISTORICAL_DESCRIPTION),
            "p75": _metric(_quantile_linear(s_adv, 0.75), unit="fraction_return", horizon=h_enum.value, coverage=cov_str, value_role=ValueRole.HISTORICAL_DESCRIPTION),
            "p90": _metric(_quantile_linear(s_adv, 0.90), unit="fraction_return", horizon=h_enum.value, coverage=cov_str, value_role=ValueRole.HISTORICAL_DESCRIPTION),
            "p95": _metric(_quantile_linear(s_adv, 0.95), unit="fraction_return", horizon=h_enum.value, coverage=cov_str, value_role=ValueRole.HISTORICAL_DESCRIPTION),
        }
        if sl_dist_frac is not None:
            num = sum(1 for v in adv_series if v >= sl_dist_frac)
            sl_exc: dict[str, Any] = {
                "status": OutputStatus.VALID.value,
                "semantic_label": P2SemanticLabel.HISTORICAL_EXCURSION_EXCEEDANCE.value,
                "adverse_direction": adverse_dir,
                "sl_distance_fraction": clean_float(sl_dist_frac, 6),
                "numerator": num,
                "denominator": n_nonov,
                "frequency": clean_float(num / n_nonov, 6),
                "observation_window_start_utc": obs_start,
                "observation_window_end_utc": obs_end,
                "sl_to_hist_adverse_p50_ratio": clean_float(sl_dist_frac / pcts["p50"]["value"], 4) if pcts["p50"]["value"] else None,
                "sl_to_hist_adverse_p90_ratio": clean_float(sl_dist_frac / pcts["p90"]["value"], 4) if pcts["p90"]["value"] else None,
                "caveats": ["NOT_STOP_HIT_OR_TRADE_PROBABILITY"],
            }
        else:
            sl_exc = {
                "status": OutputStatus.INSUFFICIENT_DATA.value,
                "semantic_label": P2SemanticLabel.HISTORICAL_EXCURSION_EXCEEDANCE.value,
                "reason": "No valid stop_loss_price supplied.",
            }
        adverse_block = AssessmentBlock(
            status=OutputStatus.VALID.value,
            dependencies={
                "shared_market_snapshot": DependencyClass.REQUIRED.value,
                "position_side": DependencyClass.REQUIRED.value,
                "stop_loss_price": DependencyClass.OPTIONAL.value,
            },
            data={
                "semantic_label": P2SemanticLabel.HISTORICAL_DESCRIPTIVE.value,
                "position_side": pos.side,
                "adverse_direction": adverse_dir,
                "effective_non_overlapping_count": n_nonov,
                "observation_window_start_utc": obs_start,
                "observation_window_end_utc": obs_end,
                "historical_adverse_percentiles": pcts,
                "sl_exceedance": sl_exc,
            },
            caveats=(
                "SIDE_SPECIFIC_HISTORICAL_ADVERSE_EXCURSION_ONLY",
                "NOT_STOP_HIT_OR_TRADE_PROBABILITY",
            ),
        )
    else:
        adverse_block = AssessmentBlock(
            status=OutputStatus.INSUFFICIENT_DATA.value,
            dependencies={
                "shared_market_snapshot": DependencyClass.REQUIRED.value,
                "position_side": DependencyClass.REQUIRED.value,
            },
            data={
                "semantic_label": P2SemanticLabel.HISTORICAL_DESCRIPTIVE.value,
                "position_side": pos.side,
                "adverse_direction": adverse_dir,
                "effective_non_overlapping_count": n_nonov,
                "reason": f"Insufficient same-instrument matured windows ({n_nonov} < {min_observations}).",
            },
            abstention_reasons=("INSUFFICIENT_MATURED_ADVERSE_EXCURSION_WINDOWS",),
        )

    # Extract P2-C review metrics strictly from P1 geometry (zero recomputation drift)
    gdata = p1_geom.data
    unit_loss = "btc" if is_inverse else "quote_currency"
    liq = gdata.get("liquidation_boundary") or {"status": OutputStatus.INSUFFICIENT_DATA.value}
    funding_sec = gdata.get("funding_and_holding_costs") or {"status": OutputStatus.INSUFFICIENT_DATA.value}
    rr = gdata.get("risk_reward_geometry") or {}
    be = gdata.get("break_even_win_rate") or {}

    # 1) MODELED_LOSS_IF_FILLED_AT_SL (works even if TP is omitted, as long as SL is valid!)
    gross_loss_val: float | None = None
    net_loss_ex_f_val: float | None = None
    net_loss_f_adj_val: float | None = None
    entry_cost_val: float | None = None
    sl_cost_val: float | None = None
    tp_cost_val: float | None = None

    costs = request.cost_assumptions
    cost_sem = _classify_execution_costs(costs, include_tp_branch=(pos.take_profit_price is not None))
    has_exec_costs = bool(cost_sem["has_fee_assumptions"])
    spot_cash_short_unsupported = (
        request.instrument.instrument_type == InstrumentType.SPOT.value
        and pos.margin_model == MarginModel.CASH_SPOT.value
        and not is_long
    )

    if not spot_cash_short_unsupported and p1_geom.status == OutputStatus.VALID.value and sl_valid and sl is not None:
        ps = gdata["position_summary"]
        side_sign = 1.0 if is_long else -1.0
        entry_fee = (costs.entry_fee_rate or 0.0) if has_exec_costs and costs else 0.0
        sl_fee = (costs.resolved_sl_exit_fee_rate or 0.0) if has_exec_costs and costs else 0.0
        tp_fee = (costs.resolved_tp_exit_fee_rate or 0.0) if has_exec_costs and costs else 0.0
        entry_slip = (costs.entry_slippage_rate or 0.0) if costs else 0.0
        sl_slip = (costs.sl_exit_slippage_rate or 0.0) if costs else 0.0
        tp_slip = (costs.tp_exit_slippage_rate or 0.0) if costs else 0.0
        half_sp = (costs.half_spread_rate or 0.0) if costs else 0.0

        if is_inverse:
            q_usd = float(ps["notional_usd"])
            gross_loss_val = -side_sign * q_usd * (1.0 / pos.entry_price - 1.0 / sl)
            if has_exec_costs:
                entry_cost_val = (q_usd / pos.entry_price) * (entry_fee + entry_slip + half_sp)
                sl_cost_val = entry_cost_val + (q_usd / sl) * (sl_fee + sl_slip + half_sp)
                net_loss_ex_f_val = gross_loss_val + sl_cost_val
                net_loss_f_adj_val = net_loss_ex_f_val
                if pos.take_profit_price is not None:
                    tp_cost_val = entry_cost_val + (q_usd / pos.take_profit_price) * (tp_fee + tp_slip + half_sp)
        else:
            qty = float(ps["quantity_base"])
            entry_notional = qty * pos.entry_price
            gross_loss_val = -side_sign * qty * (sl - pos.entry_price)
            if has_exec_costs:
                entry_cost_val = entry_notional * (entry_fee + entry_slip + half_sp)
                sl_cost_val = entry_cost_val + (qty * sl) * (sl_fee + sl_slip + half_sp)
                net_loss_ex_f_val = gross_loss_val + sl_cost_val
                if pos.take_profit_price is not None:
                    tp_cost_val = entry_cost_val + (qty * pos.take_profit_price) * (tp_fee + tp_slip + half_sp)
                if request.instrument.instrument_type == InstrumentType.USD_M_PERPETUAL.value:
                    if funding_sec.get("status") == OutputStatus.VALID.value:
                        f_frac = float(funding_sec.get("signed_cost_fraction_of_entry_notional", 0.0))
                        net_loss_f_adj_val = net_loss_ex_f_val + (entry_notional * f_frac)
                else:
                    net_loss_f_adj_val = net_loss_ex_f_val

    net_cost_caveats = tuple(["INCLUDES_EXPLICIT_ENTRY_AND_SL_EXIT_COSTS_ONLY"] + list(cost_sem["caveats"]))
    complete_cost_ok = cost_sem["complete_cost_adjusted_status"] == OutputStatus.VALID.value
    modeled_sl_loss: dict[str, Any] = {
        "semantic_label": P2SemanticLabel.MODELED_LOSS_IF_FILLED_AT_SL.value,
        "status": OutputStatus.VALID.value if gross_loss_val is not None else OutputStatus.INSUFFICIENT_DATA.value,
        "execution_cost_semantics": cost_sem,
        "gross_loss_amount": _metric(
            gross_loss_val,
            unit=unit_loss,
            horizon=request.horizon,
            coverage="deterministic_from_inputs",
            value_role=ValueRole.DETERMINISTIC_SCENARIO,
            status=OutputStatus.VALID if gross_loss_val is not None else OutputStatus.INSUFFICIENT_DATA,
            caveats=("ASSUMES_EXACT_FILL_AT_SL_IGNORES_UNMODELED_GAP_RISK",),
            digits=8 if is_inverse else 4,
        ),
        "net_loss_ex_funding_amount": _metric(
            net_loss_ex_f_val,
            unit=unit_loss,
            horizon=request.horizon,
            coverage=cost_sem["cost_completeness"],
            value_role=ValueRole.DETERMINISTIC_SCENARIO,
            status=OutputStatus.VALID if net_loss_ex_f_val is not None else OutputStatus.INSUFFICIENT_DATA,
            caveats=net_cost_caveats,
            digits=8 if is_inverse else 4,
        ),
        "net_loss_complete_cost_adjusted_ex_funding": _metric(
            net_loss_ex_f_val if complete_cost_ok else None,
            unit=unit_loss,
            horizon=request.horizon,
            coverage=cost_sem["cost_completeness"],
            value_role=ValueRole.DETERMINISTIC_SCENARIO,
            status=(
                OutputStatus.VALID
                if (net_loss_ex_f_val is not None and complete_cost_ok)
                else OutputStatus.INSUFFICIENT_DATA
            ),
            caveats=net_cost_caveats,
            digits=8 if is_inverse else 4,
        ),
        "net_loss_funding_adjusted_amount": _metric(
            net_loss_f_adj_val,
            unit=unit_loss,
            horizon=request.horizon,
            coverage=cost_sem["cost_completeness"],
            value_role=ValueRole.DETERMINISTIC_SCENARIO,
            status=OutputStatus.VALID if net_loss_f_adj_val is not None else OutputStatus.INSUFFICIENT_DATA,
            caveats=("FUNDING_SENSITIVITY_NOT_GUARANTEED_FUTURE_FUNDING",) + tuple(cost_sem["caveats"]),
            digits=8 if is_inverse else 4,
        ),
    }

    # 2) Risk-budget utilization
    if request.max_loss_budget is None:
        budget_sec: dict[str, Any] = {
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "reason": "No max_loss_budget supplied by user.",
        }
    elif gross_loss_val is None:
        budget_sec = {
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "reason": "No valid modeled SL loss available to compare against max_loss_budget.",
        }
    elif not _currency_matches_payoff_unit(request.risk_budget_currency or "", is_inverse):
        budget_sec = {
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "reason": (
                f"risk_budget_currency={request.risk_budget_currency!r} does not match "
                f"position payoff unit {unit_loss!r}; cross-currency conversion not invented."
            ),
        }
    else:
        g_util = gross_loss_val / request.max_loss_budget
        n_util = (net_loss_ex_f_val / request.max_loss_budget) if net_loss_ex_f_val is not None else None
        budget_sec = {
            "status": OutputStatus.VALID.value,
            "semantic_label": P2SemanticLabel.DETERMINISTIC_GEOMETRY.value,
            "max_loss_budget": clean_float(request.max_loss_budget, 6),
            "risk_budget_currency": request.risk_budget_currency,
            "gross_utilization_ratio": _metric(
                g_util, unit="ratio_of_budget", horizon=request.horizon,
                coverage="deterministic_from_inputs", value_role=ValueRole.DETERMINISTIC_SCENARIO, digits=4,
            ),
            "net_ex_funding_utilization_ratio": _metric(
                n_util, unit="ratio_of_budget", horizon=request.horizon,
                coverage="deterministic_from_inputs", value_role=ValueRole.DETERMINISTIC_SCENARIO,
                status=OutputStatus.VALID if n_util is not None else OutputStatus.INSUFFICIENT_DATA, digits=4,
            ),
            "exceeds_budget_gross": g_util > 1.0,
            "exceeds_budget_net_ex_funding": (n_util > 1.0) if n_util is not None else None,
        }

    # P3 FT-02 presentation metadata: Python owns all conversions and the
    # SL-entry/exit cost split. Missing inputs remain None, never implicit 0.
    declared_rates_bps: dict[str, float | None] = {
        "entry_fee_bps": clean_float(costs.entry_fee_rate * 10_000, 6) if costs and costs.entry_fee_rate is not None else None,
        "sl_exit_fee_bps": clean_float(costs.resolved_sl_exit_fee_rate * 10_000, 6) if costs and costs.resolved_sl_exit_fee_rate is not None else None,
        "tp_exit_fee_bps": clean_float(costs.resolved_tp_exit_fee_rate * 10_000, 6) if costs and costs.resolved_tp_exit_fee_rate is not None else None,
        "entry_slippage_bps": clean_float(costs.entry_slippage_rate * 10_000, 6) if costs and costs.entry_slippage_rate is not None else None,
        "sl_exit_slippage_bps": clean_float(costs.sl_exit_slippage_rate * 10_000, 6) if costs and costs.sl_exit_slippage_rate is not None else None,
        "tp_exit_slippage_bps": clean_float(costs.tp_exit_slippage_rate * 10_000, 6) if costs and costs.tp_exit_slippage_rate is not None else None,
        "half_spread_bps": clean_float(costs.half_spread_rate * 10_000, 6) if costs and costs.half_spread_rate is not None else None,
    }

    # 3) Execution-cost burden (Fix 4: explicit fee-only vs explicit-zero vs complete semantics)
    if has_exec_costs and sl_cost_val is not None and gross_loss_val is not None and gross_loss_val > 0.0:
        gross_tp_gain = (be.get("gross_gain_at_tp") or {}).get("value") if isinstance(be, dict) else None
        cost_burden: dict[str, Any] = {
            "status": OutputStatus.VALID.value,
            "complete_cost_adjusted_status": cost_sem["complete_cost_adjusted_status"],
            "cost_completeness": cost_sem["cost_completeness"],
            "explicit_zero_slippage": cost_sem["explicit_zero_slippage"],
            "missing_cost_components": cost_sem["missing_cost_components"],
            "caveats": cost_sem["caveats"],
            "semantic_label": P2SemanticLabel.DETERMINISTIC_GEOMETRY.value,
            "unit": unit_loss,
            "declared_rates_bps": declared_rates_bps,
            "entry_cost": clean_float(entry_cost_val, 8 if is_inverse else 4),
            "sl_exit_cost": clean_float(sl_cost_val - entry_cost_val, 8 if is_inverse else 4),
            "sl_branch_total_cost": clean_float(sl_cost_val, 8 if is_inverse else 4),
            "tp_branch_total_cost": clean_float(tp_cost_val, 8 if is_inverse else 4),
            "sl_cost_pct_of_gross_sl_loss": clean_float((sl_cost_val / gross_loss_val) * 100.0, 4),
            "tp_cost_pct_of_gross_tp_gain": (
                clean_float((tp_cost_val / gross_tp_gain) * 100.0, 4)
                if (tp_cost_val is not None and gross_tp_gain and gross_tp_gain > 0.0)
                else None
            ),
        }
    else:
        cost_burden = {
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "complete_cost_adjusted_status": OutputStatus.INSUFFICIENT_DATA.value,
            "cost_completeness": cost_sem["cost_completeness"],
            "missing_cost_components": cost_sem["missing_cost_components"],
            "declared_rates_bps": declared_rates_bps,
            "reason": "Explicit execution cost assumptions or valid SL distance unavailable.",
        }

    # 4) Conditional liquidation-before-SL warning
    if liq.get("immediately_below_maintenance_at_entry"):
        liq_warn: dict[str, Any] = {
            "status": OutputStatus.VALID.value,
            "warning_triggered": True,
            "reason": "IMMEDIATELY_BELOW_MAINTENANCE_MARGIN_AT_ENTRY",
            "caveats": ["CONDITIONAL_ESTIMATE_NOT_EXCHANGE_EXACT"],
        }
    elif liq.get("status") != OutputStatus.VALID.value or not sl_valid or sl is None:
        liq_warn = {
            "status": OutputStatus.INSUFFICIENT_DATA.value,
            "warning_triggered": None,
            "reason": "Requires both valid ESTIMATED_LIQUIDATION_BOUNDARY and valid stop_loss_price.",
        }
    elif liq.get("boundary_exists_in_positive_price_space") is False:
        liq_warn = {
            "status": OutputStatus.VALID.value,
            "warning_triggered": False,
            "reason": "NO_FINITE_LIQUIDATION_BOUNDARY_IN_MODELED_PRICE_RANGE",
            "caveats": ["CONDITIONAL_ESTIMATE_NOT_EXCHANGE_EXACT"],
        }
    else:
        p_liq = (liq.get("estimated_liquidation_price") or {}).get("value")
        if p_liq is None:
            liq_warn = {
                "status": OutputStatus.INSUFFICIENT_DATA.value,
                "warning_triggered": None,
                "reason": "Liquidation price unavailable.",
            }
        else:
            triggered = (p_liq >= sl) if is_long else (p_liq <= sl)
            liq_warn = {
                "status": OutputStatus.VALID.value,
                "warning_triggered": triggered,
                "estimated_liquidation_price": p_liq,
                "stop_loss_price": sl,
                "reason": (
                    "ESTIMATED_LIQUIDATION_TRIGGERED_BEFORE_OR_AT_SL"
                    if triggered
                    else "SL_REACHED_BEFORE_ESTIMATED_LIQUIDATION_BOUNDARY"
                ),
                "caveats": ["CONDITIONAL_ESTIMATE_NOT_EXCHANGE_EXACT"],
            }

    if spot_cash_short_unsupported:
        review_block = AssessmentBlock(
            status=OutputStatus.INSUFFICIENT_DATA.value,
            dependencies={
                "position": DependencyClass.REQUIRED.value,
                "decision_origin": DependencyClass.REQUIRED.value,
                "spot_borrow_or_margin_contract": DependencyClass.REQUIRED.value,
            },
            data={
                "semantic_label": P2SemanticLabel.DETERMINISTIC_GEOMETRY.value,
                "decision_origin": request.decision_origin,
                "reason": "SPOT_CASH_SHORT_UNSUPPORTED_WITHOUT_EXPLICIT_BORROW_OR_MARGIN_CONTRACT",
                "modeled_loss_if_filled_at_sl": {
                    "semantic_label": P2SemanticLabel.MODELED_LOSS_IF_FILLED_AT_SL.value,
                    "status": OutputStatus.INSUFFICIENT_DATA.value,
                },
                "liquidation_boundary": {
                    "label": "ESTIMATED_LIQUIDATION_BOUNDARY",
                    "status": OutputStatus.INSUFFICIENT_DATA.value,
                    "reason": "SPOT_CASH_SHORT_UNSUPPORTED_WITHOUT_EXPLICIT_BORROW_OR_MARGIN_CONTRACT",
                },
                "liquidation_before_sl_warning": {
                    "status": OutputStatus.INSUFFICIENT_DATA.value,
                    "warning_triggered": None,
                },
            },
            caveats=("SPOT_CASH_ACCOUNT_CANNOT_SHORT_WITHOUT_BORROW_CONTRACT",),
            abstention_reasons=("SPOT_CASH_SHORT_UNSUPPORTED_WITHOUT_EXPLICIT_BORROW_OR_MARGIN_CONTRACT",),
        )
    else:
        review_block = AssessmentBlock(
            status=p1_geom.status,
            dependencies={
                "position": DependencyClass.REQUIRED.value,
                "decision_origin": DependencyClass.REQUIRED.value,
                "cost_assumptions": DependencyClass.OPTIONAL.value,
                "max_loss_budget": DependencyClass.OPTIONAL.value,
                "funding_sensitivity": (
                    DependencyClass.OPTIONAL.value
                    if request.instrument.instrument_type == InstrumentType.USD_M_PERPETUAL.value
                    else DependencyClass.NOT_APPLICABLE.value
                ),
                "liquidation_assumptions": DependencyClass.OPTIONAL.value,
            },
            data={
                "semantic_label": P2SemanticLabel.DETERMINISTIC_GEOMETRY.value,
                "decision_origin": request.decision_origin,
                "modeled_loss_if_filled_at_sl": modeled_sl_loss,
                "risk_budget_utilization": budget_sec,
                "execution_cost_burden": cost_burden,
                "funding_adjusted_sensitivity": funding_sec,
                "liquidation_boundary": liq,
                "liquidation_before_sl_warning": liq_warn,
                "break_even_win_rate": be,
                "risk_reward_geometry": rr,
            },
            caveats=(
                "USER_DECLARED_DECISION_ORIGIN_NOT_VERIFIED_ALPHA",
                "NO_ENTRY_SL_OR_TP_GENERATION_OR_OPTIMIZATION",
            ),
            abstention_reasons=p1_geom.abstention_reasons,
        )

    if has_market_price:
        overall = OutputStatus.VALID
        scope = AssessmentScope.MARKET_LINKED
        top_abst: tuple[str, ...] = ()
        top_cavs = (
            "OPTIONAL_POSITION_REVIEW_ON_EXTERNALLY_SUPPLIED_DECISION",
            "NO_VALIDATED_OPPORTUNITY",
        )
    elif p1_geom.status == OutputStatus.VALID.value:
        overall = OutputStatus.INSUFFICIENT_DATA
        scope = AssessmentScope.HYPOTHETICAL_SCENARIO_ONLY
        top_abst = ("MISSING_OR_STALE_OBSERVED_MARKET_PRICE_HYPOTHETICAL_SCENARIO_ONLY",)
        top_cavs = (
            "HYPOTHETICAL_SCENARIO_ONLY_NO_OBSERVED_MARKET_PRICE",
            "OPTIONAL_POSITION_REVIEW_ON_EXTERNALLY_SUPPLIED_DECISION",
            "NO_VALIDATED_OPPORTUNITY",
        )
    else:
        overall = OutputStatus.INSUFFICIENT_DATA
        scope = AssessmentScope.UNAVAILABLE
        top_abst = ("NO_VALID_OBSERVED_MARKET_PRICE_OR_POSITION_INPUT",)
        top_cavs = ("NO_VALIDATED_OPPORTUNITY",)

    return PositionRiskReviewAssessment(
        schema_version=P2_SCHEMA_VERSION,
        code_version=resolve_code_version(),
        request_digest=request.request_digest,
        snapshot_digest=snapshot.snapshot_digest,
        as_of_utc=snapshot.as_of_utc,
        instrument=request.instrument,
        horizon=request.horizon,
        decision_origin=request.decision_origin,
        decision_origin_caveat=(
            "decision_origin records a user-declared source only; it does NOT establish "
            "independently verified alpha, expected value, or trading eligibility."
        ),
        overall_validity=overall.value,
        assessment_scope=scope.value,
        opportunity_status=OPPORTUNITY_STATUS_NO_VALIDATED,
        snapshot_summary=snapshot.summary_dict(),
        position_risk_review_block=review_block,
        side_specific_adverse_excursion_block=adverse_block,
        p1_scenario_geometry_block=p1_geom,
        caveats=top_cavs,
        abstention_reasons=top_abst,
    )


# ---------------------------------------------------------------------------
# Phase 5 — Explicit Opportunity Inquiry Operation (No Trading Agent)
# ---------------------------------------------------------------------------


def evaluate_opportunity_request(request: OpportunityCheckRequest) -> OpportunityCheckAssessment:
    """Explicit supported operation for trade direction/entry queries: always abstains cleanly."""
    return OpportunityCheckAssessment(
        schema_version=P2_SCHEMA_VERSION,
        code_version=resolve_code_version(),
        request_digest=request.request_digest,
        as_of_utc=format_utc_ms(parse_utc_iso_to_ms(request.as_of_utc)),
        instrument=request.instrument,
        horizon=request.horizon,
        query_type=request.query_type,
        opportunity_status=OPPORTUNITY_STATUS_NO_VALIDATED,
        abstention_reason=(
            "No validated alpha candidate exists in besttime-crypto-v2. Trade direction, "
            "entry price, stop-loss, take-profit, and sizing recommendations are NOT_AUTHORIZED."
        ),
        caveats=(
            "NO_VALIDATED_OPPORTUNITY",
            "ACTIONABLE_ENTRY_RECOMMENDATIONS_NOT_AUTHORIZED",
            "LIVE_TRADING_DISABLED",
        ),
    )
