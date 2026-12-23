"""P5-C2: immutable, operator-opt-in, pinned historical archive context cache.

Read-only startup verification, no per-request ZIP reads/hashes, no Native-PIT
or HAR-RV data access, no network or live trading. Source checksum + ZIP identity
is fingerprinted and revalidated by stat on each request; a stat match is NOT
cryptographic proof against malicious replacement with preserved metadata.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import threading
from typing import Any

from .p5_c_historical_stats import (
    calculate_archive_only_statistics, load_historical_archive_periods,
)
from .p5_c1_archive_stats_cli import (
    _assess_pinned_50d_pilot, _rehash_source_receipts,
)
from .risk_contract import Horizon, parse_utc_iso_to_ms

PINNED_CUTOFF_MS = int(datetime(2026, 12, 21, tzinfo=timezone.utc).timestamp() * 1000)
PINNED_START_MS = int(datetime(2026, 11, 1, tzinfo=timezone.utc).timestamp() * 1000)
PINNED_B2_START_MS = int(datetime(2026, 12, 8, tzinfo=timezone.utc).timestamp() * 1000)
PINNED_B2_END_MS = int(datetime(2026, 12, 21, tzinfo=timezone.utc).timestamp() * 1000)
MAX_ARCHIVE_ZIP_BYTES = 32 * 1024 * 1024
MAX_ARCHIVE_CHECKSUM_BYTES = 8192
MAX_ARCHIVE_TOTAL_BYTES = 128 * 1024 * 1024
PINNED_ARCHIVE_COUNT = 21


@dataclass(frozen=True, slots=True)
class FileFingerprint:
    path: Path
    size_bytes: int
    mtime_ns: int
    sha256: str
    kind: str

    def remains_unchanged(self, root: Path) -> bool:
        try:
            # Re-resolve to block symlink swaps and path escapes.
            resolved = self.path.resolve(strict=True)
            if not resolved.is_relative_to(root) or resolved != self.path:
                return False
            stat = resolved.stat()
            return stat.st_size == self.size_bytes and stat.st_mtime_ns == self.mtime_ns
        except (OSError, ValueError):
            return False


@dataclass(frozen=True, slots=True)
class VerifiedGeneration:
    generation_id: str
    root: Path
    sources: tuple[FileFingerprint, ...]
    stats_24h_json: str
    stats_72h_json: str
    source_count: int

    def is_current(self) -> bool:
        return all(f.remains_unchanged(self.root) for f in self.sources)

    def for_horizon(self, horizon: str) -> dict[str, Any]:
        return json.loads(self.stats_24h_json if horizon == "24H" else self.stats_72h_json)


def _error_status(error: Exception) -> tuple[str, str]:
    if isinstance(error, FileNotFoundError):
        return "UNAVAILABLE", "MISSING_ARCHIVE_PERIOD"
    message = str(error).lower()
    if "checksum" in message or "sha256" in message or "hash" in message:
        return "INVALID_ARCHIVE", "CHECKSUM_MISMATCH"
    if "feed" in message or "instrument" in message or "symbol" in message or "venue" in message:
        return "INVALID_ARCHIVE", "FEED_MISMATCH"
    return "INVALID_ARCHIVE", "ARCHIVE_SCHEMA_INVALID"


def _check_root(root: Path, pit_root: Path, har_rv_root: Path | None) -> Path:
    raw_source = root.expanduser()
    if not raw_source.exists():
        raise FileNotFoundError("ARCHIVE_ROOT_MISSING")
    source = raw_source.resolve(strict=True)
    pit = pit_root.expanduser().resolve()
    if source == pit or source.is_relative_to(pit) or pit.is_relative_to(source):
        raise ValueError("ARCHIVE_OVERLAPS_NATIVE_PIT")
    if har_rv_root is not None:
        har = har_rv_root.expanduser().resolve()
        if source == har or source.is_relative_to(har) or har.is_relative_to(source):
            raise ValueError("ARCHIVE_OVERLAPS_HAR_RV")
    if not source.is_dir():
        raise FileNotFoundError("ARCHIVE_ROOT_MISSING")
    return source


def _bounded_sources(root: Path) -> tuple[Path, ...]:
    paths: list[Path] = []
    for index, period in enumerate(
        ["2026-11"] + [f"2026-12-{day:02d}" for day in range(1, 21)]
    ):
        kind = "monthly" if index == 0 else "daily"
        name = f"BTCUSDT-5m-{period}.zip"
        for suffix, limit in (("", MAX_ARCHIVE_ZIP_BYTES), (".CHECKSUM", MAX_ARCHIVE_CHECKSUM_BYTES)):
            logical = root / kind / (name + suffix)
            file = logical.resolve(strict=True)
            # Reject even in-root symlinks: after startup a retargeted
            # logical name must never bypass the cached fingerprint.
            if file != logical or not file.is_relative_to(root) or not file.is_file():
                raise ValueError("ARCHIVE_PATH_ESCAPE_OR_NON_FILE")
            if file.stat().st_size > limit:
                raise ValueError("ARCHIVE_SIZE_LIMIT")
            paths.append(file)
    if len(paths) != PINNED_ARCHIVE_COUNT * 2:
        raise ValueError("ARCHIVE_FILE_COUNT_INVALID")
    if sum(p.stat().st_size for p in paths) > MAX_ARCHIVE_TOTAL_BYTES:
        raise ValueError("ARCHIVE_TOTAL_SIZE_LIMIT")
    return tuple(paths)


def _load_generation(root: Path) -> VerifiedGeneration:
    # Verify all 42 source files *before* parsing, with a finite source budget.
    paths = _bounded_sources(root)
    before = {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in paths}
    periods = load_historical_archive_periods(
        root, monthly_year=2026, monthly_month=11,
        daily_start=(2026, 12, 1), daily_end=(2026, 12, 20),
        archive_cutoff_ms=PINNED_CUTOFF_MS,
    )
    by_horizon = {
        h.value: calculate_archive_only_statistics(
            periods, archive_cutoff_ms=PINNED_CUTOFF_MS, horizon=h,
        ) for h in (Horizon.H24, Horizon.H72)
    }
    gate = _assess_pinned_50d_pilot(periods, by_horizon)
    if gate["verdict"] != "PASS_PINNED_50D_SOURCE_WINDOW":
        raise ValueError("ARCHIVE_PINNED_FIELD_GATE_FAILED")
    # This additional hash pass records the *companion .CHECKSUM file bytes*,
    # separately from the ZIP. It occurs ONCE during controlled cache loading.
    receipts = _rehash_source_receipts(root, periods)
    if len(receipts) != PINNED_ARCHIVE_COUNT:
        raise ValueError("ARCHIVE_RECEIPT_COUNT_INVALID")
    source_sha = {}
    for receipt in receipts:
        for rel, digest in (
            (receipt["relative_zip"], receipt["zip_sha256_rehashed"]),
            (receipt["relative_checksum"], receipt["checksum_sha256"]),
        ):
            path = (root / rel).resolve(strict=True)
            if not path.is_relative_to(root):
                raise ValueError("ARCHIVE_PATH_ESCAPE")
            source_sha[path] = digest
    if set(paths) != set(source_sha):
        raise ValueError("ARCHIVE_RECEIPT_IDENTITY_INVALID")
    after = {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in paths}
    if before != after:
        raise ValueError("ARCHIVE_CHANGED_DURING_LOAD")
    fingerprints = tuple(FileFingerprint(
        p, after[p][0], after[p][1], source_sha[p],
        "checksum" if p.name.endswith(".CHECKSUM") else "zip",
    ) for p in paths)
    # Generation identity includes BOTH ZIP and .CHECKSUM bytes and metadata.
    fingerprint_data = [(str(p.path), p.size_bytes, p.mtime_ns, p.sha256, p.kind)
                        for p in fingerprints]
    generation_id = sha256(json.dumps(fingerprint_data, sort_keys=True).encode()).hexdigest()
    return VerifiedGeneration(
        generation_id=generation_id, root=root, sources=fingerprints,
        stats_24h_json=json.dumps(by_horizon["24H"], allow_nan=False, sort_keys=True),
        stats_72h_json=json.dumps(by_horizon["72H"], allow_nan=False, sort_keys=True),
        source_count=len(receipts),
    )


class PinnedHistoricalCache:
    """Bounded startup-loaded read-only archive snapshot, with sticky invalidation.

    One server owns this object. New verified generations require explicit API
    process restart, never an HTTP request. No background worker or file writes.
    """

    def __init__(self, archive_root: Path, pit_root: Path, *,
                 har_rv_root: Path | None = None) -> None:
        self._lock = threading.Lock()
        self._generation: VerifiedGeneration | None = None
        self._root: Path | None = None
        self._status = "UNAVAILABLE"
        self._reason = "ARCHIVE_ROOT_MISSING"
        try:
            root = _check_root(Path(archive_root), Path(pit_root), har_rv_root)
            self._root = root
            self._generation = _load_generation(root)
            self._status, self._reason = "AVAILABLE", "NONE"
        except (FileNotFoundError, OSError, ValueError, TypeError) as exc:
            # No absolute paths, secret source rows or ZIP contents in API.
            self._status, self._reason = _error_status(exc)
            if "ARCHIVE_OVERLAPS" in str(exc):
                self._status, self._reason = "INVALID_ARCHIVE", "ARCHIVE_ROOT_PROTECTED"
            if "ARCHIVE_ROOT_MISSING" in str(exc):
                self._status, self._reason = "UNAVAILABLE", "ARCHIVE_ROOT_MISSING"

    def _base(self, status: str, reason: str) -> dict[str, Any]:
        return {
            "schema_version": "besttime-p5-c2-historical-context-v1",
            "status": status, "reason_code": reason,
            "assessment_kind": "RETROSPECTIVE_DESCRIPTIVE_NOT_PIT",
            "archive_cutoff_ms": PINNED_CUTOFF_MS,
            "window_start_ms": PINNED_START_MS,
            "window_end_ms": PINNED_CUTOFF_MS - 1,
            "archive_as_of_ms": None,
            "native_snapshot_as_of_ms": None,
            "native_last_closed_end_exclusive_ms": None,
            "lag_minutes_vs_native": None,
            "lag_minutes_vs_request": None,
            "provenance_tier": (
                "ARCHIVE_CHECKSUM_VERIFIED_RECONSTRUCTED"
                if status in ("AVAILABLE", "PARTIAL") else "NO_VERIFIED_ARCHIVE"
            ),
            "source_input_kind": "ARCHIVE_ONLY_RETROSPECTIVE",
            # Source presence and Native/Archive overlap status cannot be
            # inferred from checksum-verified archive input. Explicitly keep
            # these axes separate from archive file-integrity verification.
            "source_presence_counts": {},
            "source_presence_unassessed_count": (
                14_400 if status in ("AVAILABLE", "PARTIAL") else 0
            ),
            "verification_status_counts": (
                {"UNVERIFIED": 14_400}
                if status in ("AVAILABLE", "PARTIAL") else {}
            ),
            "archive_integrity_counts": (
                {"CHECKSUM_VERIFIED": 14_400}
                if status in ("AVAILABLE", "PARTIAL") else {}
            ),
            "archive_integrity": (
                "CHECKSUM_VERIFIED" if status in ("AVAILABLE", "PARTIAL") else "NOT_VERIFIED"
            ),
            "source_scope_counts": (
                {"IN_B2_TESTED_DATES": 3_744, "OUTSIDE_B2_TESTED_DATES": 10_656}
                if status in ("AVAILABLE", "PARTIAL")
                else {"IN_B2_TESTED_DATES": 0, "OUTSIDE_B2_TESTED_DATES": 0}
            ),
            "b2_per_bar_direct_match_count": None,
            "b2_per_bar_native_only_count": None,
            "historical_first_seen_utc": None,
            "source_count": 0,
            "generation_id": None,
            "horizon": None,
            "metrics": None,
            "live_trading": "DISABLED",
            "har_rv_outcomes_access": "NONE",
        }

    def context(self, *, request_as_of_ms: int, native_last_closed_utc: str | None,
                horizon: str, instrument: tuple[str, str, str]) -> dict[str, Any]:
        # Guard unsupported identities; P2 baseline remains otherwise unchanged.
        if instrument != ("binance_um", "usd_m_perpetual", "BTCUSDT") or horizon not in ("24H", "72H"):
            result = self._base("UNAVAILABLE", "UNSUPPORTED_HISTORICAL_INSTRUMENT_OR_HORIZON")
            result["horizon"] = horizon
            return result
        if request_as_of_ms < PINNED_CUTOFF_MS:
            # A fixed retrospective cache must never be served to an earlier
            # operational request clock as though future bars were available.
            result = self._base("UNAVAILABLE", "ARCHIVE_CUTOFF_AFTER_REQUEST")
            result["horizon"] = horizon
            result["native_snapshot_as_of_ms"] = request_as_of_ms
            return result

        with self._lock:
            generation = self._generation
            if self._status == "AVAILABLE" and generation is not None and not generation.is_current():
                self._status, self._reason = "INVALID_ARCHIVE", "ARCHIVE_CHANGED"
            status, reason = self._status, self._reason

        result = self._base(status, reason)
        result["horizon"] = horizon
        result["native_snapshot_as_of_ms"] = request_as_of_ms
        if status != "AVAILABLE" or generation is None:
            return result

        native_end = None
        if native_last_closed_utc:
            try:
                native_end = parse_utc_iso_to_ms(native_last_closed_utc) + 1
            except (ValueError, TypeError):
                native_end = None
        result["native_last_closed_end_exclusive_ms"] = native_end
        result["archive_as_of_ms"] = PINNED_CUTOFF_MS
        result["lag_minutes_vs_native"] = (
            None if native_end is None else (native_end - PINNED_CUTOFF_MS) / 60_000
        )
        result["lag_minutes_vs_request"] = (request_as_of_ms - PINNED_CUTOFF_MS) / 60_000
        result["generation_id"] = generation.generation_id
        result["source_count"] = generation.source_count
        stats = generation.for_horizon(horizon)
        excursion = stats["historical_excursion"]
        if excursion["status"] != "VALID":
            result["status"] = "PARTIAL"
            result["reason_code"] = "INSUFFICIENT_MATURED_WINDOWS"
        result["metrics"] = {
            "archive_input_bar_count": stats["archive_input_bar_count"],
            "metric_window_bar_count": stats["metric_window_bar_count"],
            "metric_window_missing_bars": stats["metric_window_missing_bars"],
            "trailing_contiguous_bars": stats["trailing_contiguous_bars"],
            "warmup_bar_count": stats["warmup_bar_count"],
            "pre_window_loaded_bar_count": stats["pre_window_loaded_bar_count"],
            "unused_initial_5m_return_count": (
                stats["ewma_input_sensitivity"]["full_unused_initial_5m_return_count"]
            ),
            "realized_volatility": stats["rv"],
            "ewma": stats["ewma"],
            "ewma_input_sensitivity": stats["ewma_input_sensitivity"],
            "historical_excursion": excursion,
            "source_boundary_missing_bars": stats["source_boundary_missing_bars"],
            "archive_first_open_ms": stats["archive_first_open_ms"],
            "archive_last_closed_close_ms": stats["archive_last_closed_close_ms"],
        }
        return result
