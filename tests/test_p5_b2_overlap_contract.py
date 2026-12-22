"""P5-B2 pure overlap decision gates; fixtures do not imply real PIT verification."""
from dataclasses import replace
from datetime import datetime, timezone

import pytest

from pit_research.archive_verified import VerifiedKline
from pit_research.p5_b2_overlap_contract import (
    NativeFirstSeenKline, audit_native_archive_overlap,
)

START = int(datetime(2026, 12, 8, tzinfo=timezone.utc).timestamp() * 1000)
STEP = 300_000
AS_OF = START + 3600_000
SHA = "a" * 64


def a_bar(n: int, *, close: float = 45100, volume: float = 0) -> VerifiedKline:
    open_time = START + STEP * n
    return VerifiedKline(
        venue="binance_um", instrument_type="usd_m_perpetual",
        symbol="BTCUSDT", interval="5m",
        open_time_ms=open_time, close_time_ms=open_time + STEP - 1,
        open=45100, high=max(close, 45100), low=min(close, 45100),
        close=close, volume=volume, quote_volume=volume * close,
        trade_count=0 if volume == 0 else 3,
        taker_buy_base_volume=0 if volume == 0 else volume/2,
        taker_buy_quote_volume=0 if volume == 0 else volume*close/2,
        raw_open_time=open_time, raw_close_time=open_time+STEP-1,
        raw_unit="ms", source_zip_sha256=SHA,
    )


def n_bar(arc: VerifiedKline, *, seen_delay_ms: int = 1000) -> NativeFirstSeenKline:
    return NativeFirstSeenKline(
        venue=arc.venue, instrument_type=arc.instrument_type,
        symbol=arc.symbol, interval=arc.interval,
        open_time_ms=arc.open_time_ms, close_time_ms=arc.close_time_ms,
        open=arc.open, high=arc.high, low=arc.low, close=arc.close,
        volume=arc.volume, quote_volume=arc.quote_volume,
        trade_count=arc.trade_count,
        taker_buy_base_volume=arc.taker_buy_base_volume,
        taker_buy_quote_volume=arc.taker_buy_quote_volume,
        received_ms=arc.close_time_ms + seen_delay_ms,
        capture_id=f"native-{arc.open_time_ms}",
        raw_payload_sha256=SHA,
    )


def test_p5_b2_exact_overlap_and_eight_hypothetical_source_transitions():
    archive = tuple(a_bar(i) for i in range(10))
    # Two two-bar inner gaps yield four direction switches.
    native = tuple(n_bar(archive[i]) for i in (0, 1, 4, 5, 8, 9))
    audit = audit_native_archive_overlap(native, archive, as_of_ms=AS_OF, min_overlap=5)
    assert audit["result"] == "EXACT_AGREEMENT_ON_OBSERVED_OVERLAP"
    assert audit["archive_total"] == 10
    assert audit["native_first_seen_total"] == 6
    assert audit["overlap_total"] == 6
    assert audit["archive_only"] == 4
    assert audit["native_only"] == 0
    assert audit["hypothetical_source_transitions"] == {
        "ARCHIVE_TO_NATIVE_PIT": 2, "NATIVE_PIT_TO_ARCHIVE": 2,
    }
    assert audit["max_hypothetical_boundary_return_error_bps"] == 0
    assert audit["per_field"]["volume"]["exact_match_count"] == 6
    assert audit["per_field"]["trade_count"]["exact_match_count"] == 6
    assert audit["archive_only_provenance"] == "RECONSTRUCTED_HISTORY_NO_VERIFIED_FIRST_SEEN"
    assert audit["native_only_gaps_policy"] == "DO_NOT_BACKFILL_INNER_NATIVE_GAPS"
    assert audit["release_gate"] == "INDEPENDENT_RAW_SOURCE_REPLAY_PENDING"
    assert audit["p2_p4_integration"] == "NOT_AUTHORIZED"
    assert audit["live_trading"] == "DISABLED"


def test_p5_b2_detects_price_basis_and_volume_mismatch():
    arc = a_bar(0, close=45150, volume=5.0)
    native = replace(n_bar(arc), close=45151, high=45151, volume=5.5)
    result = audit_native_archive_overlap((native,), (arc,), as_of_ms=AS_OF, min_overlap=1)
    assert result["result"] == "SOURCE_MISMATCH"
    assert result["per_field"]["close"]["mismatch_count"] == 1
    assert result["per_field"]["close"]["max_relative_error_bps"] > 0
    assert result["per_field"]["volume"]["mismatch_count"] == 1
    assert result["per_field"]["volume"]["max_abs_error"] == .5


def test_p5_b2_sparse_overlap_does_not_claim_source_equivalence():
    arc = tuple(a_bar(i) for i in range(10))
    n = (n_bar(arc[0]),)
    result = audit_native_archive_overlap(n, arc, as_of_ms=AS_OF, min_overlap=5)
    assert result["result"] == "INSUFFICIENT_OVERLAP_EVIDENCE"


def test_p5_b2_boundary_return_discrepancy_is_reported_separately():
    arc = (a_bar(0, close=45100), a_bar(1, close=45150), a_bar(2, close=45200))
    native = (n_bar(arc[0]), replace(n_bar(arc[1]), close=45180, high=45180))
    result = audit_native_archive_overlap(native, arc, as_of_ms=AS_OF, min_overlap=2)
    assert result["result"] == "SOURCE_MISMATCH"
    assert result["max_hypothetical_boundary_return_error_bps"] > 0
    assert result["max_hypothetical_any_step_return_error_bps"] > 0


def test_p5_b2_sources_do_not_share_bars_and_returns_none_for_no_boundary():
    arc = tuple(a_bar(i) for i in range(2))
    result = audit_native_archive_overlap((), arc, as_of_ms=AS_OF, min_overlap=1)
    assert result["overlap_total"] == 0
    assert result["result"] == "INSUFFICIENT_OVERLAP_EVIDENCE"
    assert result["max_hypothetical_boundary_return_error_bps"] is None


@pytest.mark.parametrize("change,message", [
    ({"venue": "binance_spot"}, "exact USD-M"),
    ({"instrument_type": "spot"}, "exact USD-M"),
    ({"close_time_ms": START + STEP}, "Off-grid"),
    ({"open_time_ms": START + 1}, "Off-grid"),
    ({"raw_payload_sha256": "b" * 63}, "receipt invalid"),
    ({"received_ms": START + STEP - 1}, "receipt invalid"),
    ({"capture_origin": "ARCHIVE"}, "receipt invalid"),
])
def test_p5_b2_native_identity_and_causality_fail_closed(change, message):
    arc = a_bar(0)
    native = replace(n_bar(arc), **change)
    with pytest.raises(ValueError, match=message):
        audit_native_archive_overlap((native,), (arc,), as_of_ms=AS_OF)


def test_p5_b2_duplicate_native_and_archive_first_seen_refused():
    arc = a_bar(0)
    native = n_bar(arc)
    with pytest.raises(ValueError, match="Duplicate"):
        audit_native_archive_overlap((native, native), (arc,), as_of_ms=AS_OF)
    with pytest.raises(ValueError, match="Duplicate"):
        audit_native_archive_overlap((native,), (arc, arc), as_of_ms=AS_OF)


def test_p5_b2_close_asof_cutoff_one_ms():
    arc = a_bar(0)
    native = n_bar(arc)
    # Inclusive close timestamp must be strictly earlier than the cutoff.
    with pytest.raises(ValueError, match="unclosed"):
        audit_native_archive_overlap((native,), (arc,), as_of_ms=arc.close_time_ms)
    audit_native_archive_overlap((native,), (arc,), as_of_ms=AS_OF)


def test_p5_b2_zero_volume_relative_delta_undefined_not_falsely_zero():
    arc = a_bar(0, volume=0)
    n = replace(n_bar(arc), volume=1)
    result = audit_native_archive_overlap((n,), (arc,), as_of_ms=AS_OF, min_overlap=1)
    assert result["result"] == "SOURCE_MISMATCH"
    assert result["per_field"]["volume"]["mismatch_count"] == 1
    assert result["per_field"]["volume"]["max_abs_error"] == 1
