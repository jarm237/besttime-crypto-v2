"""Explicit immutable activation, allowlisted streams, and deterministic UTC slots."""
from __future__ import annotations
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any

VERSION = "pit-collector-1.0.1"
UTC = timezone.utc


def canonical(obj: Any) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")


def utc_ms() -> int:
    return int(datetime.now(UTC).timestamp() * 1000)


def stamp(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_stamp(s: str) -> int:
    dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("UTC aware activation timestamp required")
    return int(dt.timestamp() * 1000)


@dataclass(frozen=True)
class Stream:
    stream_id: str
    source: str
    host: str
    path: str
    params: dict[str, str | int]
    cadence_s: int
    offset_s: int
    active_from_utc: str | None = None
    grace_s: int = 120
    retry_budget_s: int = 45
    max_attempts: int = 3
    timeout_s: float = 8.0

    def validate(self, require_activation: bool = True) -> None:
        if self.source not in ("binance_um", "binance_spot", "deribit"):
            raise ValueError("Unexpected source")
        if self.host not in ("https://fapi.binance.com", "https://api.binance.com", "https://www.deribit.com"):
            raise ValueError("Host not on public market-data allowlist")
        expected_host = {
            "binance_um": "https://fapi.binance.com",
            "binance_spot": "https://api.binance.com",
            "deribit": "https://www.deribit.com",
        }[self.source]
        if self.host != expected_host:
            raise ValueError("Source/host pairing is not authorized")
        if self.host == "https://fapi.binance.com" and not (
            self.path.startswith("/fapi/v1/") or self.path == "/futures/data/openInterestHist"
        ):
            raise ValueError("Futures path not on allowlist")
        if self.host == "https://api.binance.com" and self.path != "/api/v3/klines":
            raise ValueError("Spot path not on allowlist")
        if self.host == "https://www.deribit.com" and self.path not in DERIBIT_APPROVED_PATHS:
            raise ValueError("Deribit path not on public read-only allowlist")
        if self.path not in APPROVED_PATHS:
            raise ValueError("Path outside explicit read-only market data allowlist")
        if not all(isinstance(k, str) and isinstance(v, (str, int)) for k, v in self.params.items()):
            raise ValueError("Request params must be primitives")
        if self.cadence_s not in (300, 900, 3600) or not (0 <= self.offset_s < self.cadence_s):
            raise ValueError("Bad cadence/offset")
        if self.max_attempts < 1 or self.max_attempts > 3:
            raise ValueError("Retry bound invalid")
        if self.retry_budget_s < 0 or self.grace_s <= self.retry_budget_s + self.timeout_s:
            raise ValueError("Grace must exceed retry budget plus timeout")
        if require_activation and not self.active_from_utc:
            raise ValueError(f"{self.stream_id} needs an explicit active_from_utc")
        if self.active_from_utc is not None:
            parse_stamp(self.active_from_utc)

    def resolve_params(self, slot_ms: int) -> dict[str, str | int]:
        """Resolve exact GET query parameters for a scheduled slot."""
        if self.path == "/api/v2/public/get_volatility_index_data":
            window_ms = int(self.params.get("window_s", 600)) * 1000
            return {
                "currency": self.params["currency"],
                "end_timestamp": slot_ms,
                "resolution": self.params["resolution"],
                "start_timestamp": slot_ms - window_ms,
            }
        return dict(self.params)

    @property
    def activation_ms(self) -> int:
        if not self.active_from_utc:
            raise ValueError("Activation required")
        return parse_stamp(self.active_from_utc)

    @property
    def cadence_ms(self) -> int:
        return self.cadence_s * 1000

    @property
    def offset_ms(self) -> int:
        return self.offset_s * 1000

    @property
    def grace_ms(self) -> int:
        return self.grace_s * 1000

    @property
    def retry_budget_ms(self) -> int:
        return self.retry_budget_s * 1000

    def slot_at_or_before(self, now_ms: int) -> int:
        """Scheduled slot is planned fire time (UTC grid + offset), NOT bare grid."""
        return ((now_ms - self.offset_ms) // self.cadence_ms) * self.cadence_ms + self.offset_ms

    def expected_slots(self, start_ms: int, end_ms: int):
        """Inclusive start and end for planned UTC slots, respecting activation."""
        start_ms = max(start_ms, self.activation_ms)
        first = self.slot_at_or_before(start_ms)
        if first < start_ms:
            first += self.cadence_ms
        while first <= end_ms:
            yield first
            first += self.cadence_ms


DERIBIT_APPROVED_PATHS = frozenset({
    "/api/v2/public/get_volatility_index_data",
    "/api/v2/public/get_book_summary_by_currency",
})

APPROVED_PATHS = frozenset({
    "/fapi/v1/openInterest", "/futures/data/openInterestHist", "/fapi/v1/premiumIndex",
    "/fapi/v1/fundingRate", "/fapi/v1/fundingInfo", "/fapi/v1/exchangeInfo",
    "/api/v3/klines", "/fapi/v1/klines", "/fapi/v1/time",
}) | DERIBIT_APPROVED_PATHS


def deribit_defaults() -> tuple[Stream, ...]:
    """Two public read-only Deribit BTC options/DVOL streams (N2)."""
    D = "https://www.deribit.com"
    return (
        Stream(
            "deribit_dvol_btc", "deribit", D, "/api/v2/public/get_volatility_index_data",
            {"currency": "BTC", "resolution": "60", "window_s": 600}, 300, 45, grace_s=120,
        ),
        Stream(
            "deribit_opt_summary_btc", "deribit", D, "/api/v2/public/get_book_summary_by_currency",
            {"currency": "BTC", "kind": "option"}, 900, 100, grace_s=120,
        ),
    )


def defaults() -> tuple[Stream, ...]:
    """No activation in source tree: operator activates once for real environment."""
    U = "https://fapi.binance.com"
    S = "https://api.binance.com"
    def s(id, host, path, params, cadence, offset, grace=120):
        return Stream(id, "binance_spot" if host == S else "binance_um", host,
                      path, params, cadence, offset, grace_s=grace)
    return (
        s("um_oi_now", U, "/fapi/v1/openInterest", {"symbol":"BTCUSDT"}, 300, 8),
        s("um_oi_hist5", U, "/futures/data/openInterestHist", {"symbol":"BTCUSDT","period":"5m","limit":3}, 300, 20),
        s("um_premium", U, "/fapi/v1/premiumIndex", {"symbol":"BTCUSDT"}, 300, 35),
        s("um_funding_settled", U, "/fapi/v1/fundingRate", {"symbol":"BTCUSDT","limit":20}, 3600, 180),
        s("um_funding_config", U, "/fapi/v1/fundingInfo", {}, 3600, 300),
        s("um_exchange_info", U, "/fapi/v1/exchangeInfo", {}, 3600, 420),
        s("spot_kline_5m", S, "/api/v3/klines", {"symbol":"BTCUSDT","interval":"5m","limit":15}, 3600, 65),
        s("um_kline_5m", U, "/fapi/v1/klines", {"symbol":"BTCUSDT","interval":"5m","limit":15}, 3600, 75),
        s("um_clock", U, "/fapi/v1/time", {}, 3600, 0),
    )


def to_payload(streams: tuple[Stream, ...] | list[Stream]) -> dict:
    return {"version": VERSION, "slot_semantics":"UTC_GRID_PLUS_OFFSET_PLANNED_FIRE", "streams":[asdict(s) for s in streams]}


def activate(root: Path, at_ms: int | None = None, *, include_deribit: bool = False) -> Path:
    """Explicit one-time activation; never infer activation from SQLite history."""
    root.mkdir(parents=True, exist_ok=True)
    path = root / "streams.json"
    if path.exists():
        raise FileExistsError("streams.json already exists; refuse to reset activation")
    moment = stamp(utc_ms() if at_ms is None else at_ms)
    base = defaults() + deribit_defaults() if include_deribit else defaults()
    streams = [replace(s, active_from_utc=moment) for s in base]
    data = to_payload(streams)
    encoded = canonical(data)
    payload = encoded + b"\n"
    digest = hashlib.sha256(encoded).hexdigest()
    with path.open("xb") as f:
        f.write(payload)
        f.flush()
        import os
        os.fsync(f.fileno())
    snapshots = root / "configs"
    snapshots.mkdir(parents=True, exist_ok=True)
    snapshot = snapshots / f"{digest}.json"
    try:
        with snapshot.open("xb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
    except FileExistsError:
        if snapshot.read_bytes() != payload:
            raise ValueError("Configuration provenance corrupted during activation")
    return path


def load(root: Path) -> tuple[tuple[Stream, ...], str]:
    """Persist a versioned config snapshot for per-capture hash provenance."""
    path = root / "streams.json"
    data = json.loads(path.read_text("utf-8"))
    if data.get("version") != VERSION or data.get("slot_semantics") != "UTC_GRID_PLUS_OFFSET_PLANNED_FIRE":
        raise ValueError("Unexpected collector config version")
    streams = tuple(Stream(**x) for x in data["streams"])
    if len({s.stream_id for s in streams}) != len(streams) or len(streams) not in (9, 11):
        raise ValueError("Expected 9 (Binance N1) or 11 (Binance+Deribit N2) unique streams")
    stream_ids = {s.stream_id for s in streams}
    n1_ids = {s.stream_id for s in defaults()}
    n2_ids = n1_ids | {s.stream_id for s in deribit_defaults()}
    if stream_ids not in (n1_ids, n2_ids):
        raise ValueError("Activated stream identities do not match the N1 or N2 registry")
    for s in streams:
        s.validate()
    digest = hashlib.sha256(canonical(data)).hexdigest()
    snapshots = root / "configs"
    snapshots.mkdir(parents=True, exist_ok=True)
    snapshot = snapshots / f"{digest}.json"
    if not snapshot.exists():
        existing = list(snapshots.glob("*.json"))
        if existing:
            raise ValueError(
                "Activated streams.json changed; a controlled config migration is required"
            )
        # Compatibility for evidence roots activated by the original 1.0.1 build:
        # establish the immutable baseline on their first load.
        with snapshot.open("xb") as f:
            f.write(canonical(data) + b"\n")
            f.flush()
            import os
            os.fsync(f.fileno())
    elif hashlib.sha256(canonical(json.loads(snapshot.read_bytes()))).hexdigest() != digest:
        raise ValueError("Configuration provenance corrupted")
    return streams, digest
