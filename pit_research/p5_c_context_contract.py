"""P5-C1-A pure retrospective provenance and archive-window readiness.

No files, SQLite, HTTP, P2/P4 adapter, HAR-RV or trading side effects.
The outer verified-archive loader must authenticate and parse actual prices.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from enum import Enum
import re

from .archive_verified import BAR_MS

EWMA_30D_REQUIRED_BARS = 8_641
SHA256_PATTERN = re.compile(r"^[a-f0-9]{64}$")


class SourcePresence(str, Enum):
    BOTH = "BOTH"
    ARCHIVE_ONLY = "ARCHIVE_ONLY"
    NATIVE_ONLY = "NATIVE_ONLY"
    MISSING = "MISSING"


class VerificationStatus(str, Enum):
    OVERLAP_MATCH_VERIFIED = "OVERLAP_MATCH_VERIFIED"
    OVERLAP_MISMATCH = "OVERLAP_MISMATCH"
    AUDITED_WINDOW_NO_NATIVE = "AUDITED_WINDOW_NO_NATIVE"
    CHECKSUM_ONLY_OUTSIDE_AUDITED = "CHECKSUM_ONLY_OUTSIDE_AUDITED"
    NATIVE_RECEIPT_ONLY = "NATIVE_RECEIPT_ONLY"
    UNVERIFIED = "UNVERIFIED"


class ArchiveIntegrity(str, Enum):
    NOT_APPLICABLE = "NOT_APPLICABLE"
    CHECKSUM_VERIFIED = "CHECKSUM_VERIFIED"
    NOT_VERIFIED = "NOT_VERIFIED"


class AuditScope(str, Enum):
    IN_B2_TESTED_WINDOW = "IN_B2_TESTED_WINDOW"
    OUTSIDE_B2_TESTED_WINDOW = "OUTSIDE_B2_TESTED_WINDOW"
    NO_MATCHING_AUDIT_RECEIPT = "NO_MATCHING_AUDIT_RECEIPT"


class ArchivePeriodAvailability(str, Enum):
    PUBLISHED_VERIFIED = "PUBLISHED_VERIFIED"
    NOT_PUBLISHED_YET = "NOT_PUBLISHED_YET"
    NOT_DOWNLOADED = "NOT_DOWNLOADED"
    INVALID = "INVALID"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"


@dataclass(frozen=True, slots=True)
class BarProvenance:
    """Per-candle evidence; archive historical first-seen is not representable."""

    open_time_ms: int
    source_presence: SourcePresence
    verification_status: VerificationStatus
    archive_integrity: ArchiveIntegrity
    audit_scope_status: AuditScope
    archive_period_availability: ArchivePeriodAvailability
    archive_zip_sha256: str | None = None
    native_raw_sha256: str | None = None
    native_capture_id: str | None = None
    native_first_seen_ms: int | None = None
    overlap_audit_id: str | None = None

    @property
    def close_time_ms(self) -> int:
        return self.open_time_ms + BAR_MS - 1

    @property
    def eligible_archive_input(self) -> bool:
        return (
            self.source_presence in (SourcePresence.BOTH, SourcePresence.ARCHIVE_ONLY)
            and self.archive_integrity is ArchiveIntegrity.CHECKSUM_VERIFIED
            and self.verification_status is not VerificationStatus.OVERLAP_MISMATCH
        )

    def __post_init__(self) -> None:
        if type(self.open_time_ms) is not int or self.open_time_ms < 0 or self.open_time_ms % BAR_MS:
            raise ValueError("Invalid 5m open time")
        for name, enum_cls in (
            ("source_presence", SourcePresence),
            ("verification_status", VerificationStatus),
            ("archive_integrity", ArchiveIntegrity),
            ("audit_scope_status", AuditScope),
            ("archive_period_availability", ArchivePeriodAvailability),
        ):
            if not isinstance(getattr(self, name), enum_cls):
                raise ValueError(f"{name} must use the contract enum")

        native = self.source_presence in (SourcePresence.BOTH, SourcePresence.NATIVE_ONLY)
        archive = self.source_presence in (SourcePresence.BOTH, SourcePresence.ARCHIVE_ONLY)
        if native:
            if (
                not self.native_capture_id
                or not self.native_raw_sha256
                or not SHA256_PATTERN.fullmatch(self.native_raw_sha256)
                or type(self.native_first_seen_ms) is not int
                or self.native_first_seen_ms <= self.close_time_ms
            ):
                raise ValueError("Native bar requires valid first-seen capture receipt")
        elif any(x is not None for x in (
            self.native_capture_id, self.native_raw_sha256, self.native_first_seen_ms
        )):
            raise ValueError("Unobserved bar cannot contain Native-PIT receipt")

        if archive:
            if (
                self.archive_integrity is not ArchiveIntegrity.CHECKSUM_VERIFIED
                or not self.archive_zip_sha256
                or not SHA256_PATTERN.fullmatch(self.archive_zip_sha256)
                or self.archive_period_availability is not ArchivePeriodAvailability.PUBLISHED_VERIFIED
            ):
                raise ValueError("Archive bar needs verified ZIP SHA and source identity")
        elif self.archive_zip_sha256 is not None or self.archive_integrity is not ArchiveIntegrity.NOT_APPLICABLE:
            raise ValueError("No archive source may claim checksum verification")

        if self.source_presence is SourcePresence.BOTH:
            allowed = {
                VerificationStatus.OVERLAP_MATCH_VERIFIED,
                VerificationStatus.OVERLAP_MISMATCH,
                VerificationStatus.UNVERIFIED,
            }
        elif self.source_presence is SourcePresence.ARCHIVE_ONLY:
            expected = {
                AuditScope.IN_B2_TESTED_WINDOW: VerificationStatus.AUDITED_WINDOW_NO_NATIVE,
                AuditScope.OUTSIDE_B2_TESTED_WINDOW: VerificationStatus.CHECKSUM_ONLY_OUTSIDE_AUDITED,
                AuditScope.NO_MATCHING_AUDIT_RECEIPT: VerificationStatus.UNVERIFIED,
            }[self.audit_scope_status]
            allowed = {expected}
        elif self.source_presence is SourcePresence.NATIVE_ONLY:
            allowed = {VerificationStatus.NATIVE_RECEIPT_ONLY}
        else:
            allowed = {VerificationStatus.UNVERIFIED}
        if self.verification_status not in allowed:
            raise ValueError("Presence and verification status disagree")
        if self.verification_status in (
            VerificationStatus.OVERLAP_MATCH_VERIFIED, VerificationStatus.OVERLAP_MISMATCH
        ):
            if self.audit_scope_status is not AuditScope.IN_B2_TESTED_WINDOW or not self.overlap_audit_id:
                raise ValueError("Direct overlap requires matching test scope and audit receipt")
        elif self.overlap_audit_id is not None:
            raise ValueError("Unmatched bar cannot claim direct overlap receipt")


@dataclass(frozen=True, slots=True)
class ArchiveWindowReadiness:
    requested_as_of_ms: int
    window_start_ms: int
    window_end_ms: int | None
    archive_as_of_ms: int | None
    required_bars: int
    bar_count: int
    missing_bars: int
    trailing_contiguous_bar_count: int
    source_presence_counts: tuple[tuple[str, int], ...]
    verification_status_counts: tuple[tuple[str, int], ...]
    status: str
    reason_code: str
    native_bar_count: int = 0
    provenance_tier: str = "archive_verified_only"
    assessment_kind: str = "RETROSPECTIVE_DESCRIPTIVE_NOT_PIT"


def inspect_archive_only_window(
    bars: tuple[BarProvenance, ...], *, requested_as_of_ms: int,
    required_bars: int = EWMA_30D_REQUIRED_BARS,
) -> ArchiveWindowReadiness:
    """Inspect exact trailing 5m slots, never fill missing native/archive bars."""
    if type(requested_as_of_ms) is not int or requested_as_of_ms <= 0 or requested_as_of_ms % BAR_MS:
        raise ValueError("Archive as-of must be exclusive and aligned to 5m")
    if type(required_bars) is not int or not 1 <= required_bars <= 100_000:
        raise ValueError("Invalid required_bars")
    window_start = requested_as_of_ms - required_bars * BAR_MS
    selected = {}
    for bar in bars:
        if window_start <= bar.open_time_ms < requested_as_of_ms:
            if bar.open_time_ms in selected:
                raise ValueError("Duplicate 5m bar key")
            selected[bar.open_time_ms] = bar
    conflicts = any(
        bar.verification_status is VerificationStatus.OVERLAP_MISMATCH
        for bar in selected.values()
    )
    eligible = {t: b for t, b in selected.items() if b.eligible_archive_input}
    trailing = 0
    cursor = requested_as_of_ms - BAR_MS
    while cursor in eligible:
        trailing += 1
        cursor -= BAR_MS
    latest = max(eligible) + BAR_MS - 1 if eligible else None
    count = len(eligible)
    if conflicts:
        status, reason = "INVALID_DATA", "OVERLAP_MISMATCH"
    elif trailing != required_bars:
        status, reason = "INSUFFICIENT_DATA", "INSUFFICIENT_CONTIGUOUS_BARS"
    else:
        status, reason = "STRUCTURALLY_READY", "NONE"
    return ArchiveWindowReadiness(
        requested_as_of_ms=requested_as_of_ms,
        window_start_ms=window_start,
        window_end_ms=latest,
        archive_as_of_ms=None if latest is None else latest + 1,
        required_bars=required_bars, bar_count=count,
        missing_bars=required_bars - count,
        trailing_contiguous_bar_count=trailing,
        source_presence_counts=tuple(sorted(Counter(
            b.source_presence.value for b in eligible.values()
        ).items())),
        verification_status_counts=tuple(sorted(Counter(
            b.verification_status.value for b in eligible.values()
        ).items())),
        status=status, reason_code=reason,
    )


def historical_lag_minutes(
    *, archive_as_of_ms: int | None, native_snapshot_as_of_ms: int,
    native_last_closed_end_exclusive_ms: int | None,
) -> tuple[float | None, float | None]:
    """Return (lag vs observed native last close, lag vs request), not freshness."""
    if type(native_snapshot_as_of_ms) is not int or native_snapshot_as_of_ms <= 0:
        raise ValueError("Invalid native snapshot time")
    if archive_as_of_ms is None:
        return None, None
    if (
        type(archive_as_of_ms) is not int
        or archive_as_of_ms <= 0
        or archive_as_of_ms > native_snapshot_as_of_ms
    ):
        raise ValueError("Archive cutoff cannot exceed request as-of")
    if native_last_closed_end_exclusive_ms is not None and (
        type(native_last_closed_end_exclusive_ms) is not int
        or native_last_closed_end_exclusive_ms <= 0
        or native_last_closed_end_exclusive_ms > native_snapshot_as_of_ms
    ):
        raise ValueError("Invalid native last-close time")
    lag_native = (
        None if native_last_closed_end_exclusive_ms is None else
        (native_last_closed_end_exclusive_ms - archive_as_of_ms) / 60_000
    )
    return lag_native, (native_snapshot_as_of_ms - archive_as_of_ms) / 60_000
