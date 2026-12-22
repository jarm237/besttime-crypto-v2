"""P5-C1-A pure provenance/readiness tests; synthetic bars are not Binance receipts."""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone

import pytest

from pit_research.archive_verified import BAR_MS
from pit_research.p5_c_context_contract import (
    ArchiveIntegrity, ArchivePeriodAvailability, AuditScope,
    BarProvenance, EWMA_30D_REQUIRED_BARS, SourcePresence,
    VerificationStatus, historical_lag_minutes, inspect_archive_only_window,
)

END = int(datetime(2026, 12, 21, tzinfo=timezone.utc).timestamp() * 1000)
ARCHIVE_HASH = "a" * 64
NATIVE_HASH = "b" * 64


def archive_bar(n: int, *, scope: AuditScope = AuditScope.OUTSIDE_B2_TESTED_WINDOW) -> BarProvenance:
    open_ms = END - (n + 1) * BAR_MS
    return BarProvenance(
        open_time_ms=open_ms,
        source_presence=SourcePresence.ARCHIVE_ONLY,
        verification_status=(
            VerificationStatus.AUDITED_WINDOW_NO_NATIVE
            if scope is AuditScope.IN_B2_TESTED_WINDOW else
            VerificationStatus.CHECKSUM_ONLY_OUTSIDE_AUDITED
        ),
        archive_integrity=ArchiveIntegrity.CHECKSUM_VERIFIED,
        audit_scope_status=scope,
        archive_period_availability=ArchivePeriodAvailability.PUBLISHED_VERIFIED,
        archive_zip_sha256=ARCHIVE_HASH,
    )


def native_fields(open_ms: int) -> dict:
    return {
        "native_capture_id": "verified-capture-1",
        "native_raw_sha256": NATIVE_HASH,
        "native_first_seen_ms": open_ms + BAR_MS + 1_000,
    }


def test_c1_8640_vs_8641_trailing_bars_eligible_without_any_native_injection():
    bars = tuple(archive_bar(i) for i in range(EWMA_30D_REQUIRED_BARS))
    full = inspect_archive_only_window(bars, requested_as_of_ms=END)
    assert full.status == "STRUCTURALLY_READY"
    assert full.reason_code == "NONE"
    assert full.bar_count == 8641
    assert full.trailing_contiguous_bar_count == 8641
    assert full.missing_bars == 0
    assert full.archive_as_of_ms == END
    assert full.window_end_ms == END - 1
    assert full.native_bar_count == 0
    assert full.provenance_tier == "archive_verified_only"

    fewer = inspect_archive_only_window(bars[:-1], requested_as_of_ms=END)
    assert fewer.status == "INSUFFICIENT_DATA"
    assert fewer.bar_count == 8640
    assert fewer.missing_bars == 1
    assert fewer.trailing_contiguous_bar_count == 8640


def test_c1_8641_total_rows_but_one_internal_gap_cannot_fake_30d_continuity():
    # 8640 eligible within the target window, one older outside it.
    bars = tuple(archive_bar(i) for i in range(8641) if i != 10)
    bars += (archive_bar(8641),)
    assert len(bars) == 8641
    result = inspect_archive_only_window(bars, requested_as_of_ms=END)
    assert result.bar_count == 8640
    assert result.trailing_contiguous_bar_count == 10
    assert result.status == "INSUFFICIENT_DATA"
    assert result.reason_code == "INSUFFICIENT_CONTIGUOUS_BARS"


def test_c1_13_plus_6_days_still_3169_bars_short_of_30d():
    count = (13 + 6) * 288
    result = inspect_archive_only_window(
        tuple(archive_bar(i) for i in range(count)),
        requested_as_of_ms=END,
    )
    assert result.bar_count == 5472
    assert result.missing_bars == 3169
    assert result.status == "INSUFFICIENT_DATA"


def test_c1_per_bar_overlap_presence_and_audit_are_separate():
    in_b2 = archive_bar(0, scope=AuditScope.IN_B2_TESTED_WINDOW)
    outside = archive_bar(1)
    paired = BarProvenance(
        open_time_ms=archive_bar(2).open_time_ms,
        source_presence=SourcePresence.BOTH,
        verification_status=VerificationStatus.OVERLAP_MATCH_VERIFIED,
        archive_integrity=ArchiveIntegrity.CHECKSUM_VERIFIED,
        audit_scope_status=AuditScope.IN_B2_TESTED_WINDOW,
        archive_period_availability=ArchivePeriodAvailability.PUBLISHED_VERIFIED,
        archive_zip_sha256=ARCHIVE_HASH,
        overlap_audit_id="b2-2026-12-08-20",
        **native_fields(archive_bar(2).open_time_ms),
    )
    result = inspect_archive_only_window((in_b2, outside, paired),
                                         requested_as_of_ms=END, required_bars=3)
    assert result.status == "STRUCTURALLY_READY"
    assert dict(result.source_presence_counts) == {"ARCHIVE_ONLY": 2, "BOTH": 1}
    assert dict(result.verification_status_counts) == {
        "AUDITED_WINDOW_NO_NATIVE": 1,
        "CHECKSUM_ONLY_OUTSIDE_AUDITED": 1,
        "OVERLAP_MATCH_VERIFIED": 1,
    }
    # Three archive inputs even though one also has native evidence.
    assert result.bar_count == 3
    assert result.native_bar_count == 0


def test_c1_verified_archive_only_b2_date_never_claims_native_first_seen():
    b = archive_bar(0, scope=AuditScope.IN_B2_TESTED_WINDOW)
    assert b.source_presence is SourcePresence.ARCHIVE_ONLY
    assert b.verification_status is VerificationStatus.AUDITED_WINDOW_NO_NATIVE
    with pytest.raises(ValueError, match="Unobserved"):
        replace(b, native_first_seen_ms=b.close_time_ms + 2)


@pytest.mark.parametrize("changes", [
    {"verification_status": VerificationStatus.OVERLAP_MATCH_VERIFIED},
    {"verification_status": VerificationStatus.NATIVE_RECEIPT_ONLY},
    {"archive_integrity": ArchiveIntegrity.NOT_APPLICABLE},
    {"archive_zip_sha256": "invalid"},
    {"native_capture_id": "fake-receipt"},
    {"open_time_ms": END - 1},
])
def test_c1_inconsistent_archive_only_source_claim_fails_closed(changes):
    with pytest.raises(ValueError):
        replace(archive_bar(0), **changes)


def test_c1_both_overlap_mismatch_blocks_historical_eligibility():
    a = archive_bar(0)
    native = native_fields(a.open_time_ms)
    conflicting = BarProvenance(
        open_time_ms=a.open_time_ms,
        source_presence=SourcePresence.BOTH,
        verification_status=VerificationStatus.OVERLAP_MISMATCH,
        archive_integrity=ArchiveIntegrity.CHECKSUM_VERIFIED,
        audit_scope_status=AuditScope.IN_B2_TESTED_WINDOW,
        archive_period_availability=ArchivePeriodAvailability.PUBLISHED_VERIFIED,
        archive_zip_sha256=ARCHIVE_HASH,
        overlap_audit_id="b2-mismatch",
        **native,
    )
    outcome = inspect_archive_only_window((conflicting,), requested_as_of_ms=END, required_bars=1)
    assert outcome.status == "INVALID_DATA"
    assert outcome.reason_code == "OVERLAP_MISMATCH"
    assert outcome.bar_count == 0


def test_c1_native_only_tail_distinguished_from_overlap_and_not_archive_input():
    open_ms = END - BAR_MS
    native_only = BarProvenance(
        open_time_ms=open_ms,
        source_presence=SourcePresence.NATIVE_ONLY,
        verification_status=VerificationStatus.NATIVE_RECEIPT_ONLY,
        archive_integrity=ArchiveIntegrity.NOT_APPLICABLE,
        audit_scope_status=AuditScope.OUTSIDE_B2_TESTED_WINDOW,
        archive_period_availability=ArchivePeriodAvailability.NOT_PUBLISHED_YET,
        **native_fields(open_ms),
    )
    result = inspect_archive_only_window((native_only,), requested_as_of_ms=END, required_bars=1)
    assert result.bar_count == 0
    assert result.status == "INSUFFICIENT_DATA"
    assert result.archive_as_of_ms is None


def test_c1_both_cannot_claim_audited_match_outside_window():
    open_ms = END - BAR_MS
    with pytest.raises(ValueError, match="Direct overlap"):
        BarProvenance(
            open_time_ms=open_ms, source_presence=SourcePresence.BOTH,
            verification_status=VerificationStatus.OVERLAP_MATCH_VERIFIED,
            archive_integrity=ArchiveIntegrity.CHECKSUM_VERIFIED,
            audit_scope_status=AuditScope.OUTSIDE_B2_TESTED_WINDOW,
            archive_period_availability=ArchivePeriodAvailability.PUBLISHED_VERIFIED,
            archive_zip_sha256=ARCHIVE_HASH,
            overlap_audit_id="fake-b2",
            **native_fields(open_ms),
        )


def test_c1_lag_uses_both_distinct_clocks_and_can_be_negative_vs_native():
    assert historical_lag_minutes(
        archive_as_of_ms=END, native_snapshot_as_of_ms=END + 60 * 60_000,
        native_last_closed_end_exclusive_ms=END + 30 * 60_000,
    ) == (30, 60)
    assert historical_lag_minutes(
        archive_as_of_ms=END, native_snapshot_as_of_ms=END + 60 * 60_000,
        native_last_closed_end_exclusive_ms=END - 30 * 60_000,
    ) == (-30, 60)
    assert historical_lag_minutes(
        archive_as_of_ms=END, native_snapshot_as_of_ms=END + 60 * 60_000,
        native_last_closed_end_exclusive_ms=None,
    ) == (None, 60)
    with pytest.raises(ValueError, match="cannot exceed"):
        historical_lag_minutes(
            archive_as_of_ms=END + BAR_MS,
            native_snapshot_as_of_ms=END,
            native_last_closed_end_exclusive_ms=None,
        )


def test_c1_refuses_duplicate_keys_and_nonaligned_archive_asof():
    a = archive_bar(0)
    with pytest.raises(ValueError, match="Duplicate"):
        inspect_archive_only_window((a, a), requested_as_of_ms=END, required_bars=1)
    with pytest.raises(ValueError, match="aligned"):
        inspect_archive_only_window((a,), requested_as_of_ms=END + 1, required_bars=1)



def test_c1_count_snapshots_are_immutable_tuples_and_not_metric_validity():
    result = inspect_archive_only_window(
        (archive_bar(0),), requested_as_of_ms=END, required_bars=1,
    )
    assert result.status == "STRUCTURALLY_READY"
    assert isinstance(result.source_presence_counts, tuple)
    with pytest.raises((AttributeError, TypeError)):
        result.source_presence_counts[0] = ("ARCHIVE_ONLY", 999)
    assert result.assessment_kind == "RETROSPECTIVE_DESCRIPTIVE_NOT_PIT"



def test_c1_complete_30d_utc_bridge_includes_dec1_and_nov20_anchor():
    """Exact 8,641 opens for a trailing 30D ending at 2026-12-20 23:55Z."""
    from datetime import timedelta

    cutoff = datetime(2026, 12, 21, tzinfo=timezone.utc)
    earliest = cutoff - timedelta(minutes=5 * EWMA_30D_REQUIRED_BARS)
    assert earliest == datetime(2026, 11, 20, 23, 55, tzinfo=timezone.utc)
    assert (cutoff - timedelta(minutes=5)) == datetime(
        2026, 12, 20, 23, 55, tzinfo=timezone.utc,
    )

    # This fixture asserts structural chronology only. It does not invent
    # Native-PIT overlap receipts or imply Dec 2–7 was already downloaded.
    bars = tuple(archive_bar(i) for i in range(EWMA_30D_REQUIRED_BARS))
    result = inspect_archive_only_window(bars, requested_as_of_ms=END)
    assert result.status == "STRUCTURALLY_READY"
    assert result.window_start_ms == int(earliest.timestamp() * 1000)
    assert result.bar_count == 8641
    assert result.archive_as_of_ms == END

    day1_start = int(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp() * 1000)
    day2_start = day1_start + 288 * BAR_MS
    assert sum(day1_start <= b.open_time_ms < day2_start for b in bars) == 288

    # Missing just the bridge day keeps even verified November and Dec 2–20
    # from forming a valid trailing 30-day series.
    absent_bridge = tuple(
        b for b in bars if not day1_start <= b.open_time_ms < day2_start
    )
    broken = inspect_archive_only_window(absent_bridge, requested_as_of_ms=END)
    assert broken.bar_count == 8641 - 288
    assert broken.missing_bars == 288
    assert broken.trailing_contiguous_bar_count == 19 * 288
    assert broken.status == "INSUFFICIENT_DATA"


def test_c1_50d_archive_input_does_not_change_selected_30d_readiness():
    """More pre-window bars are separate EWMA warmup input, not 30D bars."""
    full50 = tuple(archive_bar(i) for i in range(50 * 288))
    result = inspect_archive_only_window(full50, requested_as_of_ms=END)
    assert len(full50) == 14_400
    assert result.bar_count == EWMA_30D_REQUIRED_BARS
    assert result.window_start_ms == int(datetime(
        2026, 11, 20, 23, 55, tzinfo=timezone.utc,
    ).timestamp() * 1000)
    assert result.status == "STRUCTURALLY_READY"
