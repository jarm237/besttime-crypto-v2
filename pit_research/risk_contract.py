"""P1-A: Immutable Typed Data Contract for Descriptive-Only Risk & Scenario Profiles.

Canonical P1 governance:
  - Product mode: RISK_INTELLIGENCE_DESCRIPTIVE_ONLY
  - Calibrated forecasts: NOT_AUTHORIZED
  - Actionable entry recommendations (BUY/SELL/HOLD): NOT_AUTHORIZED
  - Live trading: DISABLED
  - Strictly read-only: zero DB writes, zero v1 runtime/agent imports.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import math
from typing import Any


SCHEMA_VERSION = "besttime-risk-profile-p1-v1.0"
HISTORICAL_REPLAY_CUTOFF_UTC = "2026-12-01T00:00:00Z"
HISTORICAL_REPLAY_CUTOFF_MS = int(
    datetime(2026, 12, 1, 0, 0, 0, tzinfo=timezone.utc).timestamp() * 1000
)

# Predeclared symmetric shock grid (never optimized against history)
SHOCK_GRID_FRACTIONS: tuple[float, ...] = (
    -0.30,
    -0.20,
    -0.10,
    -0.05,
    0.05,
    0.10,
    0.20,
    0.30,
)

# Canonical venue-to-instrument-type bindings for known venues
KNOWN_VENUE_TYPES: dict[str, str] = {
    "binance_spot": "spot",
    "binance_um": "usd_m_perpetual",
    "binance_coinm": "coin_m_delivery",
}


class OutputStatus(str, Enum):
    VALID = "VALID"
    BASELINE_ONLY = "BASELINE_ONLY"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    NOT_AUTHORIZED = "NOT_AUTHORIZED"


class DependencyClass(str, Enum):
    REQUIRED = "REQUIRED"
    OPTIONAL = "OPTIONAL"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class InstrumentType(str, Enum):
    SPOT = "spot"
    USD_M_PERPETUAL = "usd_m_perpetual"
    COIN_M_DELIVERY = "coin_m_delivery"


class Horizon(str, Enum):
    H4 = "4H"
    H24 = "24H"
    H72 = "72H"

    @property
    def hours(self) -> int:
        return {"4H": 4, "24H": 24, "72H": 72}[self.value]

    @property
    def milliseconds(self) -> int:
        return self.hours * 3_600_000

    @property
    def four_h_blocks(self) -> int:
        return self.hours // 4


class PositionSide(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"


class MarginModel(str, Enum):
    CASH_SPOT = "cash_spot"
    ISOLATED = "isolated"
    CROSS = "cross"
    PORTFOLIO = "portfolio"


class AssessmentScope(str, Enum):
    MARKET_LINKED = "MARKET_LINKED"
    HYPOTHETICAL_SCENARIO_ONLY = "HYPOTHETICAL_SCENARIO_ONLY"
    UNAVAILABLE = "UNAVAILABLE"


class ValueRole(str, Enum):
    HISTORICAL_DESCRIPTION = "HISTORICAL_DESCRIPTION"
    MODEL_REFERENCE = "MODEL_REFERENCE"
    DETERMINISTIC_SCENARIO = "DETERMINISTIC_SCENARIO"
    OBSERVATIONAL_TELEMETRY = "OBSERVATIONAL_TELEMETRY"


# ---------------------------------------------------------------------------
# Strict Time & Numeric Validation Helpers
# ---------------------------------------------------------------------------


def parse_utc_iso_to_ms(ts: str) -> int:
    """Parse strict UTC ISO-8601 timestamp string into epoch milliseconds."""
    if not isinstance(ts, str) or not ts.strip():
        raise ValueError("Timestamp must be a non-empty UTC ISO-8601 string")
    raw = ts.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        raise ValueError(f"Timestamp must include explicit UTC timezone: {ts!r}")
    utc_dt = parsed.astimezone(timezone.utc)
    return int(round(utc_dt.timestamp() * 1000.0))


def format_utc_ms(ms: int) -> str:
    """Format epoch milliseconds as canonical UTC ISO-8601 string."""
    dt_obj = datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)
    if ms % 1000 == 0:
        return dt_obj.strftime("%Y-%m-%dT%H:%M:%SZ")
    return dt_obj.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def require_finite(value: float, field_name: str) -> float:
    """Validate that a numeric input is a real finite float (never NaN/Inf)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be numeric, got {type(value).__name__}")
    out = float(value)
    if not math.isfinite(out):
        raise ValueError(f"{field_name} must be finite, got {value!r}")
    return out


def clean_float(value: float | None, digits: int = 6) -> float | None:
    """Round a finite float without emitting NaN/Infinity; None passes through."""
    if value is None:
        return None
    val = float(value)
    if not math.isfinite(val):
        return None
    rounded = round(val, digits)
    return 0.0 if rounded == 0.0 else rounded


def assert_no_nan_or_inf(obj: Any, path: str = "$") -> None:
    """Recursively verify that no NaN or Infinity exists in any serialized structure."""
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ValueError(f"Non-finite float at {path}: {obj!r}")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            assert_no_nan_or_inf(v, f"{path}.{k}")
    elif isinstance(obj, (list, tuple)):
        for i, v in enumerate(obj):
            assert_no_nan_or_inf(v, f"{path}[{i}]")


def _enum_safe_dict(obj: Any) -> Any:
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, dict):
        return {str(k): _enum_safe_dict(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_enum_safe_dict(v) for v in obj]
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ValueError(f"Non-finite float encountered during serialization: {obj!r}")
        return obj
    return obj


# ---------------------------------------------------------------------------
# Core Immutable Contracts
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class InstrumentIdentity:
    """Strict, non-interchangeable market instrument identity."""

    venue: str
    instrument_type: str
    symbol: str

    def __post_init__(self) -> None:
        if not isinstance(self.venue, str) or not self.venue.strip():
            raise ValueError("venue must be a non-empty string")
        if not isinstance(self.symbol, str) or not self.symbol.strip():
            raise ValueError("symbol must be a non-empty string")
        valid_types = {t.value for t in InstrumentType}
        if self.instrument_type not in valid_types:
            raise ValueError(
                f"instrument_type must be one of {sorted(valid_types)}, got {self.instrument_type!r}"
            )
        expected_type = KNOWN_VENUE_TYPES.get(self.venue)
        if expected_type is not None and self.instrument_type != expected_type:
            raise ValueError(
                f"Venue {self.venue!r} requires instrument_type={expected_type!r}, "
                f"got {self.instrument_type!r}"
            )

    @property
    def canonical_key(self) -> str:
        return f"{self.venue}/{self.instrument_type}/{self.symbol}"

    def matches(self, other: InstrumentIdentity) -> bool:
        return (
            isinstance(other, InstrumentIdentity)
            and self.venue == other.venue
            and self.instrument_type == other.instrument_type
            and self.symbol == other.symbol
        )


@dataclass(frozen=True)
class ObservationProvenance:
    """Point-in-time provenance metadata preserved for every input observation."""

    instrument: InstrumentIdentity
    observed_at_utc: str | None
    available_at_utc: str | None
    source_identity: str
    data_provenance: str
    last_closed_bar_utc: str | None
    is_stale: bool | None
    coverage_ratio: float | None
    missing_bars: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.source_identity, str) or not self.source_identity.strip():
            raise ValueError("source_identity must be non-empty")
        if not isinstance(self.data_provenance, str) or not self.data_provenance.strip():
            raise ValueError("data_provenance must be non-empty")
        if self.observed_at_utc is not None:
            parse_utc_iso_to_ms(self.observed_at_utc)
        if self.available_at_utc is not None:
            parse_utc_iso_to_ms(self.available_at_utc)
        if self.last_closed_bar_utc is not None:
            parse_utc_iso_to_ms(self.last_closed_bar_utc)
        if self.coverage_ratio is not None:
            cov = require_finite(self.coverage_ratio, "coverage_ratio")
            if cov < 0.0 or cov > 1.0:
                raise ValueError(f"coverage_ratio must be in [0, 1], got {cov}")


@dataclass(frozen=True)
class QuantifiedMetric:
    """Self-describing numeric metric with unit, horizon, coverage, role, and status."""

    value: float | None
    unit: str
    horizon: str
    coverage: str
    value_role: str
    status: str = OutputStatus.VALID.value
    caveats: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.value is not None:
            require_finite(self.value, "QuantifiedMetric.value")
        valid_roles = {r.value for r in ValueRole}
        if self.value_role not in valid_roles:
            raise ValueError(f"Invalid value_role: {self.value_role!r}")
        valid_statuses = {s.value for s in OutputStatus}
        if self.status not in valid_statuses:
            raise ValueError(f"Invalid status: {self.status!r}")


@dataclass(frozen=True)
class CostAssumptions:
    """Explicit trading friction assumptions; None means unavailable (never silently zero)."""

    entry_fee_rate: float | None = None
    exit_fee_rate: float | None = None
    tp_exit_fee_rate: float | None = None
    sl_exit_fee_rate: float | None = None
    entry_slippage_rate: float | None = None
    tp_exit_slippage_rate: float | None = None
    sl_exit_slippage_rate: float | None = None
    half_spread_rate: float | None = None
    holding_funding_rate_per_8h: float | None = None
    holding_hours: float | None = None
    liquidation_fee_rate: float | None = None

    def __post_init__(self) -> None:
        non_neg_fields = (
            "entry_fee_rate",
            "exit_fee_rate",
            "tp_exit_fee_rate",
            "sl_exit_fee_rate",
            "entry_slippage_rate",
            "tp_exit_slippage_rate",
            "sl_exit_slippage_rate",
            "half_spread_rate",
            "holding_hours",
            "liquidation_fee_rate",
        )
        for fname in non_neg_fields:
            v = getattr(self, fname)
            if v is not None:
                fv = require_finite(v, fname)
                if fv < 0.0:
                    raise ValueError(f"{fname} must be >= 0, got {fv}")
        if self.holding_funding_rate_per_8h is not None:
            require_finite(self.holding_funding_rate_per_8h, "holding_funding_rate_per_8h")

    @property
    def resolved_tp_exit_fee_rate(self) -> float | None:
        return self.tp_exit_fee_rate if self.tp_exit_fee_rate is not None else self.exit_fee_rate

    @property
    def resolved_sl_exit_fee_rate(self) -> float | None:
        return self.sl_exit_fee_rate if self.sl_exit_fee_rate is not None else self.exit_fee_rate

    def has_branch_execution_costs(self) -> bool:
        """True when both entry and branch exit fee rates are explicitly supplied."""
        return (
            self.entry_fee_rate is not None
            and self.resolved_tp_exit_fee_rate is not None
            and self.resolved_sl_exit_fee_rate is not None
        )


@dataclass(frozen=True)
class HypotheticalPosition:
    """User-supplied hypothetical position for deterministic geometry (not a recommendation)."""

    side: str
    entry_price: float
    quantity_base: float | None = None
    notional_usd: float | None = None
    stop_loss_price: float | None = None
    take_profit_price: float | None = None
    margin_model: str = MarginModel.ISOLATED.value
    leverage: float | None = None
    collateral_currency: str | None = None
    collateral_amount: float | None = None
    maintenance_margin_rate: float | None = None
    fee_reserve_amount: float | None = None
    contract_size_usd: float | None = None
    mark_price_convention: str | None = None
    account_equity_total: float | None = None

    def __post_init__(self) -> None:
        if self.side not in {s.value for s in PositionSide}:
            raise ValueError(f"side must be LONG or SHORT, got {self.side!r}")
        ep = require_finite(self.entry_price, "entry_price")
        if ep <= 0.0:
            raise ValueError(f"entry_price must be > 0, got {ep}")
        if self.margin_model not in {m.value for m in MarginModel}:
            raise ValueError(f"Invalid margin_model: {self.margin_model!r}")
        for fname in (
            "quantity_base",
            "notional_usd",
            "stop_loss_price",
            "take_profit_price",
            "leverage",
            "contract_size_usd",
        ):
            v = getattr(self, fname)
            if v is not None:
                fv = require_finite(v, fname)
                if fv <= 0.0:
                    raise ValueError(f"{fname} must be > 0, got {fv}")
        for fname in (
            "collateral_amount",
            "maintenance_margin_rate",
            "fee_reserve_amount",
            "account_equity_total",
        ):
            v = getattr(self, fname)
            if v is not None:
                fv = require_finite(v, fname)
                if fv < 0.0:
                    raise ValueError(f"{fname} must be >= 0, got {fv}")


@dataclass(frozen=True)
class RiskProfileRequest:
    """Immutable request for a read-only descriptive risk & scenario profile."""

    instrument: InstrumentIdentity
    as_of_utc: str
    horizon: str
    max_data_age_seconds: int = 900
    hypothetical_position: HypotheticalPosition | None = None
    cost_assumptions: CostAssumptions | None = None
    historical_replay_mode: bool = True

    def __post_init__(self) -> None:
        if not isinstance(self.instrument, InstrumentIdentity):
            raise ValueError("instrument must be an InstrumentIdentity")
        as_of_ms = parse_utc_iso_to_ms(self.as_of_utc)
        valid_horizons = {h.value for h in Horizon}
        if self.horizon not in valid_horizons:
            raise ValueError(f"horizon must be one of {sorted(valid_horizons)}, got {self.horizon!r}")
        if isinstance(self.max_data_age_seconds, bool) or not isinstance(self.max_data_age_seconds, int):
            raise ValueError("max_data_age_seconds must be an integer")
        if self.max_data_age_seconds <= 0:
            raise ValueError(f"max_data_age_seconds must be > 0, got {self.max_data_age_seconds}")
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


@dataclass(frozen=True)
class AssessmentBlock:
    """Independently validated output section with explicit dependency map."""

    status: str
    dependencies: dict[str, str]
    data: dict[str, Any] = field(default_factory=dict)
    caveats: tuple[str, ...] = ()
    abstention_reasons: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        valid_statuses = {s.value for s in OutputStatus}
        if self.status not in valid_statuses:
            raise ValueError(f"Invalid block status: {self.status!r}")
        valid_deps = {d.value for d in DependencyClass}
        for dep_name, dep_cls in self.dependencies.items():
            if dep_cls not in valid_deps:
                raise ValueError(f"Invalid dependency class for {dep_name!r}: {dep_cls!r}")
        assert_no_nan_or_inf(self.data, "AssessmentBlock.data")


@dataclass(frozen=True)
class RiskProfileAssessment:
    """Immutable top-level P1 Descriptive-Only Risk & Scenario Profile assessment."""

    schema_version: str
    assessment_id: str
    as_of_utc: str
    instrument: InstrumentIdentity
    horizon: str
    overall_validity: str
    assessment_scope: str
    pit_data_health: AssessmentBlock
    historical_volatility_excursion: AssessmentBlock
    derivatives_context: AssessmentBlock
    deterministic_scenario_geometry: AssessmentBlock
    caveats: tuple[str, ...]
    abstention_reasons: tuple[str, ...]
    provenance: dict[str, Any]
    governance: dict[str, Any] = field(
        default_factory=lambda: {
            "product_mode": "RISK_INTELLIGENCE_DESCRIPTIVE_ONLY",
            "calibrated_forecasts": OutputStatus.NOT_AUTHORIZED.value,
            "actionable_entry_recommendations": OutputStatus.NOT_AUTHORIZED.value,
            "buy_sell_hold_signal": "DISABLED",
            "live_trading": "DISABLED",
            "har_rv_forward_outcomes_accessed": False,
        }
    )

    def __post_init__(self) -> None:
        valid_statuses = {s.value for s in OutputStatus}
        if self.overall_validity not in valid_statuses:
            raise ValueError(f"Invalid overall_validity: {self.overall_validity!r}")
        valid_scopes = {s.value for s in AssessmentScope}
        if self.assessment_scope not in valid_scopes:
            raise ValueError(f"Invalid assessment_scope: {self.assessment_scope!r}")
        assert_no_nan_or_inf(self.to_dict())

    def to_dict(self) -> dict[str, Any]:
        raw = _enum_safe_dict(asdict(self))
        assert_no_nan_or_inf(raw)
        return raw

    def to_json(self, *, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), indent=indent, sort_keys=True, allow_nan=False)


def compute_assessment_id(
    request: RiskProfileRequest,
    provenance_tag: str = "",
) -> str:
    """Deterministic SHA-256 prefix identifying a specific risk profile evaluation."""
    payload = _enum_safe_dict(asdict(request))
    payload["_provenance_tag"] = provenance_tag
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return "rp1_" + hashlib.sha256(encoded).hexdigest()[:16]
