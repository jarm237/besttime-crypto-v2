"""P2 Phase 1: Immutable Typed Contracts for Market Risk Intelligence & Optional Position Review.

Preserves all P1 contracts in ``pit_research.risk_contract`` untouched while introducing
immutable P2 request/snapshot/assessment schemas:
  - ``MarketRiskBriefRequest`` (position-free market risk intelligence)
  - ``SharedMarketSnapshot`` (constructed once per request and reused across all outputs)
  - ``StressGridRequest`` (direction-neutral symmetric price stress & optional Long/Short columns)
  - ``PositionRiskReviewRequest`` (optional review of externally supplied decisions)
  - ``OpportunityCheckRequest`` / ``OpportunityCheckAssessment`` (explicit NO_VALIDATED_OPPORTUNITY response)

Governance invariants enforced at contract construction & serialization:
  - Zero NaN / Infinity in JSON output.
  - Zero forbidden recommendation/probability keys anywhere in structured outputs:
    ``recommended_side``, ``suggested_entry``, ``best_setup``, ``optimization_rank``,
    ``calibrated_win_probability``, ``stop_hit_probability``.
  - Missing or stale reference prices are NEVER substituted with unverified prices.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from enum import Enum
from importlib import metadata
import os
from pathlib import Path
import subprocess
import hashlib
import json
import math
from types import MappingProxyType
from typing import Any

from .risk_contract import (
    AssessmentBlock,
    AssessmentScope,
    CostAssumptions,
    HISTORICAL_REPLAY_CUTOFF_MS,
    HISTORICAL_REPLAY_CUTOFF_UTC,
    Horizon,
    HypotheticalPosition,
    InstrumentIdentity,
    MarginModel,
    OutputStatus,
    assert_no_nan_or_inf,
    parse_utc_iso_to_ms,
    require_finite,
)

P2_SCHEMA_VERSION = "besttime-p2-risk-intelligence-v1.0"
OPPORTUNITY_STATUS_NO_VALIDATED = "NO_VALIDATED_OPPORTUNITY"


def resolve_code_version(explicit_version: str | None = None) -> str:
    """Prefer explicit, BESTTIME_CODE_VERSION, GITHUB_SHA, git HEAD, package version."""
    if explicit_version is not None:
        if not isinstance(explicit_version, str):
            raise ValueError("explicit_version must be str or None")
        if explicit_version.strip():
            return explicit_version.strip()
    for name in ("BESTTIME_CODE_VERSION", "GITHUB_SHA"):
        version = os.environ.get(name, "").strip()
        if version:
            return version
    root = Path(__file__).resolve().parents[1]
    try:
        result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root,
                                capture_output=True, text=True, check=True, timeout=2)
        if result.stdout.strip():
            return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        version = metadata.version("besttime-pit-collector").strip()
        if version:
            return "package:" + version
    except metadata.PackageNotFoundError:
        pass
    try:
        import tomllib
        project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
        version = project.get("version", "")
        if isinstance(version, str) and version.strip():
            return "package:" + version.strip()
    except (OSError, ValueError, KeyError):
        pass
    return "package:unknown-version"

# Minimum symmetric stress grid required by P2-B (strictly direction-neutral)
P2_DEFAULT_SYMMETRIC_SHOCK_GRID: tuple[float, ...] = (
    -0.10,
    -0.05,
    -0.02,
    -0.01,
    0.01,
    0.02,
    0.05,
    0.10,
)

# Forbidden keys that MUST NEVER appear anywhere in P2 structured outputs
FORBIDDEN_OUTPUT_KEYS: frozenset[str] = frozenset({
    "recommended_side",
    "suggested_entry",
    "best_setup",
    "optimization_rank",
    "calibrated_win_probability",
    "stop_hit_probability",
})


class DecisionOrigin(str, Enum):
    """User-declared source of an externally supplied position/plan (not verified alpha)."""

    EXTERNAL_POSITION = "EXTERNAL_POSITION"
    PENDING_ORDER = "PENDING_ORDER"
    HYPOTHETICAL_USER_PLAN = "HYPOTHETICAL_USER_PLAN"


class FreshnessStatus(str, Enum):
    FRESH = "FRESH"
    STALE = "STALE"
    MISSING = "MISSING"


class P2SemanticLabel(str, Enum):
    HISTORICAL_DESCRIPTIVE = "HISTORICAL_DESCRIPTIVE"
    OBSERVATIONAL_TELEMETRY = "OBSERVATIONAL_TELEMETRY"
    DETERMINISTIC_GEOMETRY = "DETERMINISTIC_GEOMETRY"
    BASELINE_ONLY = "BASELINE_ONLY"
    HISTORICAL_EXCURSION_EXCEEDANCE = "HISTORICAL_EXCURSION_EXCEEDANCE"
    MODELED_LOSS_IF_FILLED_AT_SL = "MODELED_LOSS_IF_FILLED_AT_SL"
    NO_VALIDATED_OPPORTUNITY = "NO_VALIDATED_OPPORTUNITY"


def _deep_freeze(obj: Any) -> Any:
    """Recursively freeze nested mappings/sequences into immutable MappingProxyType/tuple."""
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, Mapping):
        return MappingProxyType({str(k): _deep_freeze(v) for k, v in obj.items()})
    if isinstance(obj, (list, tuple)):
        return tuple(_deep_freeze(v) for v in obj)
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ValueError(f"Non-finite float encountered while freezing P2 object: {obj!r}")
        return 0.0 if obj == 0.0 else obj
    return obj


def _normalize_for_json(obj: Any) -> Any:
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, Mapping):
        return {str(k): _normalize_for_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_normalize_for_json(v) for v in obj]
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ValueError(f"Non-finite float encountered in P2 output: {obj!r}")
        return 0.0 if obj == 0.0 else obj
    return obj


def _canonicalize_for_hash(obj: Any) -> Any:
    """Canonicalize equivalent numeric inputs (e.g. 10000 vs 10000.0, -0.0 vs 0) before hashing."""
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, Mapping):
        return {str(k): _canonicalize_for_hash(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_canonicalize_for_hash(v) for v in obj]
    if isinstance(obj, bool):
        return obj
    if isinstance(obj, (int, float)):
        fv = float(obj)
        if not math.isfinite(fv):
            raise ValueError(f"Non-finite numeric value cannot be hashed: {obj!r}")
        if fv == 0.0:
            return 0
        if fv.is_integer():
            return int(fv)
        return fv
    return obj


def assert_no_forbidden_keys(obj: Any, path: str = "$") -> None:
    """Recursively reject any forbidden recommendation/probability/ranking key."""
    if isinstance(obj, Mapping):
        for k, v in obj.items():
            ks = str(k)
            if ks in FORBIDDEN_OUTPUT_KEYS:
                raise ValueError(f"Forbidden output key {ks!r} detected at {path}.{ks}")
            assert_no_forbidden_keys(v, f"{path}.{ks}")
    elif isinstance(obj, (list, tuple)):
        for idx, v in enumerate(obj):
            assert_no_forbidden_keys(v, f"{path}[{idx}]")


def canonical_sha256(payload: Any, *, prefix: str = "") -> str:
    """Deterministic SHA-256 over canonically normalized JSON representation."""
    norm = _canonicalize_for_hash(payload)
    assert_no_nan_or_inf(norm)
    encoded = json.dumps(norm, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    return f"{prefix}{digest}" if prefix else digest


def validate_symmetric_shock_grid(grid: tuple[float, ...]) -> tuple[float, ...]:
    """Validate that a stress shock grid is non-empty, finite, non-zero, sorted, and strictly symmetric."""
    if not isinstance(grid, tuple) or not grid:
        raise ValueError("shock_grid must be a non-empty tuple of finite non-zero shock fractions")
    cleaned: list[float] = []
    for raw in grid:
        v = require_finite(raw, "shock_grid element")
        if v == 0.0:
            raise ValueError("shock_grid must not contain 0.0")
        if v <= -1.0:
            raise ValueError(f"shock_grid element must be > -1.0 (positive price), got {v}")
        cleaned.append(round(v, 8))
    if len(set(cleaned)) != len(cleaned):
        raise ValueError("shock_grid must not contain duplicate values")
    if cleaned != sorted(cleaned):
        raise ValueError("shock_grid must be sorted in ascending order")
    neg = sorted(-x for x in cleaned if x < 0.0)
    pos = sorted(x for x in cleaned if x > 0.0)
    if len(neg) != len(pos) or any(abs(a - b) > 1e-9 for a, b in zip(neg, pos)):
        raise ValueError(f"shock_grid must be strictly symmetric around 0, got {grid!r}")
    return tuple(cleaned)


# ---------------------------------------------------------------------------
# Phase 1 Requests & Shared Market Snapshot
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class MarketRiskBriefRequest:
    """Position-free request for P2-A Market Risk Intelligence."""

    instrument: InstrumentIdentity
    as_of_utc: str
    horizon: str
    max_data_age_seconds: int = 900
    historical_replay_mode: bool = True
    lookback_days: int = 365

    def __post_init__(self) -> None:
        if not isinstance(self.instrument, InstrumentIdentity):
            raise ValueError("instrument must be an InstrumentIdentity")
        as_of_ms = parse_utc_iso_to_ms(self.as_of_utc)
        if self.horizon not in {h.value for h in Horizon}:
            raise ValueError(f"horizon must be 4H, 24H, or 72H, got {self.horizon!r}")
        if isinstance(self.max_data_age_seconds, bool) or not isinstance(self.max_data_age_seconds, int):
            raise ValueError("max_data_age_seconds must be an integer")
        if self.max_data_age_seconds <= 0:
            raise ValueError("max_data_age_seconds must be > 0")
        if isinstance(self.lookback_days, bool) or not isinstance(self.lookback_days, int) or self.lookback_days <= 0:
            raise ValueError("lookback_days must be a positive integer")
        if self.historical_replay_mode and as_of_ms >= HISTORICAL_REPLAY_CUTOFF_MS:
            raise ValueError(
                f"Historical replay as_of_utc ({self.as_of_utc}) must be strictly before "
                f"{HISTORICAL_REPLAY_CUTOFF_UTC}"
            )

    @property
    def as_of_ms(self) -> int:
        return parse_utc_iso_to_ms(self.as_of_utc)

    @property
    def horizon_enum(self) -> Horizon:
        return Horizon(self.horizon)

    @property
    def request_digest(self) -> str:
        return canonical_sha256(asdict(self), prefix="req_mrb_")


@dataclass(frozen=True)
class SharedMarketSnapshot:
    """Immutable single-source market snapshot built once per request and reused by P2-A/B/C.

    Invariant: If observed price data is missing or stale (``freshness_status != FRESH``),
    ``reference_price`` MUST be ``None`` — unverified or stale prices must never be used
    as an active market reference price.
    """

    instrument: InstrumentIdentity
    as_of_utc: str
    last_closed_bar_utc: str | None
    reference_price: float | None
    reference_price_provenance: str
    bar_interval_ms: int | None
    bars: tuple[Any, ...]  # tuple[OhlcBar, ...] — kept untyped here to avoid circular imports
    bar_availability_utc: tuple[str, ...]
    publication_lag_ms: int
    derivatives_context: Mapping[str, Any]
    latest_funding_rate_per_8h: float | None
    funding_is_stale: bool | None
    source_identities: tuple[str, ...]
    data_provenance: str
    coverage_ratio: float
    missing_bars: int
    is_stale: bool
    max_data_age_seconds: int
    freshness_status: str
    historical_replay_mode: bool
    snapshot_digest: str
    rejected_future_or_incomplete_bars: int = 0
    rejected_post_cutoff_bars: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.instrument, InstrumentIdentity):
            raise ValueError("instrument must be an InstrumentIdentity")
        parse_utc_iso_to_ms(self.as_of_utc)
        if self.last_closed_bar_utc is not None:
            parse_utc_iso_to_ms(self.last_closed_bar_utc)
        if self.freshness_status not in {f.value for f in FreshnessStatus}:
            raise ValueError(f"Invalid freshness_status: {self.freshness_status!r}")
        if len(self.bars) != len(self.bar_availability_utc):
            raise ValueError("bars and bar_availability_utc must have identical length")
        if self.freshness_status != FreshnessStatus.FRESH.value and self.reference_price is not None:
            raise ValueError(
                "Missing or stale snapshot must not expose an unverified/stale reference_price"
            )
        if self.reference_price is not None:
            rp = require_finite(self.reference_price, "reference_price")
            if rp <= 0.0:
                raise ValueError("reference_price must be > 0")
        if self.latest_funding_rate_per_8h is not None:
            require_finite(self.latest_funding_rate_per_8h, "latest_funding_rate_per_8h")
        cov = require_finite(self.coverage_ratio, "coverage_ratio")
        if cov < 0.0 or cov > 1.0:
            raise ValueError("coverage_ratio must be in [0, 1]")
        if not self.snapshot_digest:
            raise ValueError("snapshot_digest must be non-empty")
        plain_deriv = _normalize_for_json(self.derivatives_context)
        assert_no_nan_or_inf(plain_deriv, "SharedMarketSnapshot.derivatives_context")
        assert_no_forbidden_keys(plain_deriv, "SharedMarketSnapshot.derivatives_context")
        # Deeply freeze derivatives_context and sequence fields to guarantee snapshot immutability
        object.__setattr__(self, "derivatives_context", _deep_freeze(plain_deriv))
        object.__setattr__(self, "bars", tuple(self.bars))
        object.__setattr__(self, "bar_availability_utc", tuple(self.bar_availability_utc))
        object.__setattr__(self, "source_identities", tuple(self.source_identities))

    def summary_dict(self) -> dict[str, Any]:
        """Serializable metadata summary (excluding raw bar arrays for compact JSON outputs)."""
        return {
            "snapshot_digest": self.snapshot_digest,
            "instrument": {
                "venue": self.instrument.venue,
                "instrument_type": self.instrument.instrument_type,
                "symbol": self.instrument.symbol,
            },
            "as_of_utc": self.as_of_utc,
            "last_closed_bar_utc": self.last_closed_bar_utc,
            "reference_price": self.reference_price,
            "reference_price_provenance": self.reference_price_provenance,
            "bar_interval_ms": self.bar_interval_ms,
            "closed_bars_loaded": len(self.bars),
            "first_bar_available_utc": self.bar_availability_utc[0] if self.bar_availability_utc else None,
            "last_bar_available_utc": self.bar_availability_utc[-1] if self.bar_availability_utc else None,
            "source_identities": list(self.source_identities),
            "data_provenance": self.data_provenance,
            "coverage_ratio": self.coverage_ratio,
            "missing_bars": self.missing_bars,
            "is_stale": self.is_stale,
            "max_data_age_seconds": self.max_data_age_seconds,
            "freshness_status": self.freshness_status,
            "historical_replay_mode": self.historical_replay_mode,
            "rejected_future_or_incomplete_bars": self.rejected_future_or_incomplete_bars,
            "rejected_post_cutoff_bars": self.rejected_post_cutoff_bars,
        }


@dataclass(frozen=True)
class StressGridRequest:
    """Direction-neutral P2-B stress grid request anchored to a SharedMarketSnapshot."""

    snapshot_digest: str
    instrument: InstrumentIdentity
    as_of_utc: str
    horizon: str
    shock_grid: tuple[float, ...] = P2_DEFAULT_SYMMETRIC_SHOCK_GRID
    reference_notional: float | None = None
    collateral_amount: float | None = None
    collateral_currency: str | None = None
    margin_model: str = MarginModel.ISOLATED.value
    maintenance_margin_rate: float | None = None
    fee_reserve_amount: float | None = None
    contract_size_usd: float | None = None
    mark_price_convention: str | None = None
    cost_assumptions: CostAssumptions | None = None
    include_historical_anchors: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.snapshot_digest, str) or not self.snapshot_digest.strip():
            raise ValueError("snapshot_digest must be a non-empty string")
        if not isinstance(self.instrument, InstrumentIdentity):
            raise ValueError("instrument must be an InstrumentIdentity")
        parse_utc_iso_to_ms(self.as_of_utc)
        if self.horizon not in {h.value for h in Horizon}:
            raise ValueError(f"horizon must be 4H, 24H, or 72H, got {self.horizon!r}")
        validate_symmetric_shock_grid(self.shock_grid)
        if self.margin_model not in {m.value for m in MarginModel}:
            raise ValueError(f"Invalid margin_model: {self.margin_model!r}")
        for fname in ("reference_notional", "contract_size_usd"):
            v = getattr(self, fname)
            if v is not None:
                fv = require_finite(v, fname)
                if fv <= 0.0:
                    raise ValueError(f"{fname} must be > 0, got {fv}")
        for fname in ("collateral_amount", "maintenance_margin_rate", "fee_reserve_amount"):
            v = getattr(self, fname)
            if v is not None:
                fv = require_finite(v, fname)
                if fv < 0.0:
                    raise ValueError(f"{fname} must be >= 0, got {fv}")
        # Fix 5: Reject inverse COIN-M reference_notional that rounds to zero contracts
        if (
            self.instrument.instrument_type == "coin_m_delivery"
            and self.reference_notional is not None
            and self.contract_size_usd is not None
            and math.floor(self.reference_notional / self.contract_size_usd) < 1
        ):
            raise ValueError(
                f"Inverse COIN-M reference_notional={self.reference_notional} rounds to 0 contracts "
                f"under contract_size_usd={self.contract_size_usd}"
            )

    @property
    def request_digest(self) -> str:
        return canonical_sha256(asdict(self), prefix="req_sg_")


@dataclass(frozen=True)
class PositionRiskReviewRequest:
    """Optional P2-C review of an externally supplied position/plan."""

    snapshot_digest: str
    instrument: InstrumentIdentity
    as_of_utc: str
    horizon: str
    position: HypotheticalPosition
    decision_origin: str
    max_loss_budget: float | None = None
    risk_budget_currency: str | None = None
    cost_assumptions: CostAssumptions | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.snapshot_digest, str) or not self.snapshot_digest.strip():
            raise ValueError("snapshot_digest must be a non-empty string")
        if not isinstance(self.instrument, InstrumentIdentity):
            raise ValueError("instrument must be an InstrumentIdentity")
        parse_utc_iso_to_ms(self.as_of_utc)
        if self.horizon not in {h.value for h in Horizon}:
            raise ValueError(f"horizon must be 4H, 24H, or 72H, got {self.horizon!r}")
        if not isinstance(self.position, HypotheticalPosition):
            raise ValueError("position must be a P1 HypotheticalPosition")
        if self.decision_origin not in {d.value for d in DecisionOrigin}:
            raise ValueError(
                f"decision_origin must be one of {[d.value for d in DecisionOrigin]}, "
                f"got {self.decision_origin!r}"
            )
        if self.max_loss_budget is not None:
            mb = require_finite(self.max_loss_budget, "max_loss_budget")
            if mb <= 0.0:
                raise ValueError("max_loss_budget must be > 0")
            if not self.risk_budget_currency or not self.risk_budget_currency.strip():
                raise ValueError("risk_budget_currency is required when max_loss_budget is supplied")
        # Fix 5: Reject inverse COIN-M position quantity that rounds to zero contracts
        if (
            self.instrument.instrument_type == "coin_m_delivery"
            and self.position.contract_size_usd is not None
        ):
            csz = self.position.contract_size_usd
            if self.position.notional_usd is not None:
                if math.floor(self.position.notional_usd / csz) < 1:
                    raise ValueError(
                        f"Inverse COIN-M notional_usd={self.position.notional_usd} rounds to 0 contracts "
                        f"under contract_size_usd={csz}"
                    )
            elif self.position.collateral_amount is not None:
                if math.floor((self.position.collateral_amount * self.position.entry_price) / csz) < 1:
                    raise ValueError(
                        f"Inverse COIN-M collateral_amount={self.position.collateral_amount} at "
                        f"entry_price={self.position.entry_price} rounds to 0 contracts under contract_size_usd={csz}"
                    )

    @property
    def request_digest(self) -> str:
        return canonical_sha256(asdict(self), prefix="req_prr_")


@dataclass(frozen=True)
class OpportunityCheckRequest:
    """Explicit structured query for trade direction/entry eligibility (always abstains in P2)."""

    instrument: InstrumentIdentity
    as_of_utc: str
    horizon: str
    query_type: str = "TRADE_DIRECTION_OR_ENTRY_INQUIRY"

    def __post_init__(self) -> None:
        if not isinstance(self.instrument, InstrumentIdentity):
            raise ValueError("instrument must be an InstrumentIdentity")
        parse_utc_iso_to_ms(self.as_of_utc)
        if self.horizon not in {h.value for h in Horizon}:
            raise ValueError(f"horizon must be 4H, 24H, or 72H, got {self.horizon!r}")
        if not isinstance(self.query_type, str) or not self.query_type.strip():
            raise ValueError("query_type must be non-empty")

    @property
    def request_digest(self) -> str:
        return canonical_sha256(asdict(self), prefix="req_opp_")


# ---------------------------------------------------------------------------
# Phase 1 Immutable Assessment Outputs
# ---------------------------------------------------------------------------


def _default_p2_governance() -> dict[str, Any]:
    return {
        "product_mode": "RISK_INTELLIGENCE_DESCRIPTIVE_ONLY",
        "opportunity_status": OPPORTUNITY_STATUS_NO_VALIDATED,
        "calibrated_forecasts": OutputStatus.NOT_AUTHORIZED.value,
        "actionable_entry_recommendations": OutputStatus.NOT_AUTHORIZED.value,
        "buy_sell_hold_signal": "DISABLED",
        "live_trading": "DISABLED",
        "har_rv_forward_outcomes_accessed": False,
        "db_write_performed": False,
    }


@dataclass(frozen=True)
class MarketRiskBriefAssessment:
    """P2-A output: Standalone position-free market risk intelligence."""

    schema_version: str
    code_version: str
    request_digest: str
    snapshot_digest: str
    as_of_utc: str
    instrument: InstrumentIdentity
    horizon: str
    overall_validity: str
    assessment_scope: str
    opportunity_status: str
    snapshot_summary: dict[str, Any]
    realized_volatility_block: AssessmentBlock
    historical_excursion_block: AssessmentBlock
    ewma_reference_block: AssessmentBlock
    derivatives_context_block: AssessmentBlock
    caveats: tuple[str, ...]
    abstention_reasons: tuple[str, ...]
    governance: dict[str, Any] = field(default_factory=_default_p2_governance)

    def __post_init__(self) -> None:
        if not isinstance(self.code_version, str) or not self.code_version.strip():
            raise ValueError("code_version must be a non-empty string")
        if self.overall_validity not in {s.value for s in OutputStatus}:
            raise ValueError(f"Invalid overall_validity: {self.overall_validity!r}")
        if self.assessment_scope not in {s.value for s in AssessmentScope}:
            raise ValueError(f"Invalid assessment_scope: {self.assessment_scope!r}")
        if self.opportunity_status != OPPORTUNITY_STATUS_NO_VALIDATED:
            raise ValueError("P2 opportunity_status must be NO_VALIDATED_OPPORTUNITY")
        d = self.to_dict()
        assert_no_nan_or_inf(d)
        assert_no_forbidden_keys(d)

    def to_dict(self) -> dict[str, Any]:
        raw = _normalize_for_json(asdict(self))
        assert_no_nan_or_inf(raw)
        assert_no_forbidden_keys(raw)
        return raw

    def to_json(self, *, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, sort_keys=True, allow_nan=False)


@dataclass(frozen=True)
class StressGridAssessment:
    """P2-B output: Symmetric, direction-neutral price stress grid & optional Long/Short columns."""

    schema_version: str
    code_version: str
    request_digest: str
    snapshot_digest: str
    as_of_utc: str
    instrument: InstrumentIdentity
    horizon: str
    overall_validity: str
    assessment_scope: str
    opportunity_status: str
    snapshot_summary: dict[str, Any]
    stress_grid_block: AssessmentBlock
    historical_anchors_block: AssessmentBlock
    caveats: tuple[str, ...]
    abstention_reasons: tuple[str, ...]
    governance: dict[str, Any] = field(default_factory=_default_p2_governance)

    def __post_init__(self) -> None:
        if not isinstance(self.code_version, str) or not self.code_version.strip():
            raise ValueError("code_version must be a non-empty string")
        if self.overall_validity not in {s.value for s in OutputStatus}:
            raise ValueError(f"Invalid overall_validity: {self.overall_validity!r}")
        if self.assessment_scope not in {s.value for s in AssessmentScope}:
            raise ValueError(f"Invalid assessment_scope: {self.assessment_scope!r}")
        if self.opportunity_status != OPPORTUNITY_STATUS_NO_VALIDATED:
            raise ValueError("P2 opportunity_status must be NO_VALIDATED_OPPORTUNITY")
        d = self.to_dict()
        assert_no_nan_or_inf(d)
        assert_no_forbidden_keys(d)

    def to_dict(self) -> dict[str, Any]:
        raw = _normalize_for_json(asdict(self))
        assert_no_nan_or_inf(raw)
        assert_no_forbidden_keys(raw)
        return raw

    def to_json(self, *, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, sort_keys=True, allow_nan=False)


@dataclass(frozen=True)
class PositionRiskReviewAssessment:
    """P2-C output: Optional risk review of an externally supplied decision."""

    schema_version: str
    code_version: str
    request_digest: str
    snapshot_digest: str
    as_of_utc: str
    instrument: InstrumentIdentity
    horizon: str
    decision_origin: str
    decision_origin_caveat: str
    overall_validity: str
    assessment_scope: str
    opportunity_status: str
    snapshot_summary: dict[str, Any]
    position_risk_review_block: AssessmentBlock
    side_specific_adverse_excursion_block: AssessmentBlock
    p1_scenario_geometry_block: AssessmentBlock
    caveats: tuple[str, ...]
    abstention_reasons: tuple[str, ...]
    governance: dict[str, Any] = field(default_factory=_default_p2_governance)

    def __post_init__(self) -> None:
        if not isinstance(self.code_version, str) or not self.code_version.strip():
            raise ValueError("code_version must be a non-empty string")
        if self.decision_origin not in {d.value for d in DecisionOrigin}:
            raise ValueError(f"Invalid decision_origin: {self.decision_origin!r}")
        if self.overall_validity not in {s.value for s in OutputStatus}:
            raise ValueError(f"Invalid overall_validity: {self.overall_validity!r}")
        if self.assessment_scope not in {s.value for s in AssessmentScope}:
            raise ValueError(f"Invalid assessment_scope: {self.assessment_scope!r}")
        if self.opportunity_status != OPPORTUNITY_STATUS_NO_VALIDATED:
            raise ValueError("P2 opportunity_status must be NO_VALIDATED_OPPORTUNITY")
        d = self.to_dict()
        assert_no_nan_or_inf(d)
        assert_no_forbidden_keys(d)

    def to_dict(self) -> dict[str, Any]:
        raw = _normalize_for_json(asdict(self))
        assert_no_nan_or_inf(raw)
        assert_no_forbidden_keys(raw)
        return raw

    def to_json(self, *, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, sort_keys=True, allow_nan=False)


@dataclass(frozen=True)
class OpportunityCheckAssessment:
    """Explicit abstention response for any trade direction / entry / setup inquiry."""

    schema_version: str
    code_version: str
    request_digest: str
    as_of_utc: str
    instrument: InstrumentIdentity
    horizon: str
    query_type: str
    opportunity_status: str
    abstention_reason: str
    caveats: tuple[str, ...]
    governance: dict[str, Any] = field(default_factory=_default_p2_governance)

    def __post_init__(self) -> None:
        if not isinstance(self.code_version, str) or not self.code_version.strip():
            raise ValueError("code_version must be a non-empty string")
        if self.opportunity_status != OPPORTUNITY_STATUS_NO_VALIDATED:
            raise ValueError("OpportunityCheckAssessment must return NO_VALIDATED_OPPORTUNITY")
        d = self.to_dict()
        assert_no_nan_or_inf(d)
        assert_no_forbidden_keys(d)

    def to_dict(self) -> dict[str, Any]:
        raw = _normalize_for_json(asdict(self))
        assert_no_nan_or_inf(raw)
        assert_no_forbidden_keys(raw)
        return raw

    def to_json(self, *, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, sort_keys=True, allow_nan=False)
