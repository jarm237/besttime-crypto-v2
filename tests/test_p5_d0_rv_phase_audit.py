"""Synthetic-only contract checks; never substitutes for 21 actual source ZIPs."""
from __future__ import annotations

from collections import Counter
from math import sin
from pathlib import Path
from types import SimpleNamespace

import pytest

from pit_research import p5_d0_rv_phase_audit as d0


def test_every_phase_49_strict_289_close_windows():
    for p in range(288):
        starts = d0.starts_for_phase(p)
        assert len(starts) == 49
        assert all(s >= 1 and s+288-1 < 14400 for s in starts)
        assert all(b-a == 288 for a, b in zip(starts, starts[1:]))
        used = set(i for s in starts for i in range(s, s+288))
        assert len(used) == 49*288
        assert len(set(range(1, 14400)) - used) == 287
    assert d0.starts_for_phase(0)[0] == 288
    assert d0.starts_for_phase(1)[0] == 1
    assert d0.starts_for_phase(287)[0] == 287


@pytest.mark.parametrize("missing,expected", sorted(d0.GAP_EXPECTED.items()))
def test_missing_single_bar_fails_49_gate(missing, expected):
    assert d0.missing_bar_counts(missing) == expected
    assert any(n < 49 for n in expected)


def test_boundary_and_47_core_phase_seam():
    p0 = d0.starts_for_phase(0)
    p1 = d0.starts_for_phase(1)
    p287 = d0.starts_for_phase(287)
    assert p0[0] == 288
    assert p1[1] == 289  # p0 j0 abuts p1 j1
    assert p0[1] == 576
    assert p287[1] == 575  # p0 j1 abuts p287 j1
    assert len(p0[0:47]) == len(p0[1:48]) == len(p1[1:48]) == 47


def test_numeric_invalids():
    for v in [float("nan"), float("inf"), -1.0]:
        with pytest.raises(ValueError, match="NONFINITE_OR_NEGATIVE_RV"):
            d0._finite_rv(v)


def test_archived_synthetic_288_phase_numeric_parity(tmp_path: Path, monkeypatch):
    """Smoke-test the full local-only driver with synthetic periods and no actual ZIPs."""
    bars = []
    for i in range(d0.N):
        price = 60000.0 + 1500.0 * sin(i / 50.0) + (i % 100) * 0.02
        bars.append(SimpleNamespace(
            venue="binance_um",
            instrument_type="usd_m_perpetual",
            symbol="BTCUSDT",
            interval="5m",
            open_time_ms=d0.START + i*d0.BAR_MS,
            close_time_ms=d0.START + (i+1)*d0.BAR_MS - 1,
            open=price,
            high=price * 1.001,
            low=price * 0.999,
            close=price,
            volume=0.0 if i == 100 else 1.0,
        ))
    groups = [SimpleNamespace(
        bars=tuple(bars[i:j]),
        duplicate_exact_count=0,
        missing_bar_count=0,
    ) for i, j in ([(0, 30*288)]
                   + [(30*288 + k*288, 30*288+(k+1)*288) for k in range(20)])]
    monkeypatch.setattr(d0, "load_historical_archive_periods", lambda *a, **kw: tuple(groups))
    monkeypatch.setattr(d0, "_rehash_source_receipts",
                        lambda *a, **kw: [{"period": str(i)} for i in range(21)])
    result = d0.audit_archive(tmp_path)
    assert result["archive_precheck"] == "PASS"
    assert result["overall_d0_compatibility"] == "BLOCKED_NATIVE_PIT_FIELD_PARITY"
    assert result["archive_scope"]["zero_volume_bar_count"] == 1
    assert result["phase_reference"]["all_288_exact_49"]
    assert result["numeric_parity"]["windows_compared"] == 14112
    assert result["numeric_parity"]["risk_geometry_kernel_mismatches"] == 0
    assert result["numeric_parity"]["q_direct_vs_p2_mismatches"] == 0
    assert result["numeric_parity"]["direct_bisect_oracle_mismatches"] == 0
    assert result["numeric_parity"]["p2_utc_phase0_parity"]
    assert result["numeric_parity"]["rank_probe_count"] == 14112 * 3


# ---------------------------------------------------------------------------
# Gate 5 & Gate 6: Pure Research Contract Fail-Closed Proof (Synthetic Only)
# Note: Proves research-contract logic only; NOT a D1 runtime cache/API proof.
# ---------------------------------------------------------------------------


def _make_phase_tables(
    *,
    bad_phase: int | None = None,
    bad_count: int = 48,
    corrupt_ref: tuple[int, int, object] | None = None,
) -> dict[int, tuple[object, ...]]:
    """Build deterministic 288 x 49 positive finite reference RV tables."""
    tables: dict[int, tuple[object, ...]] = {}
    for p in range(d0.D):
        count = bad_count if p == bad_phase else 49
        # Distinct gentle phase offset so phase routing is actually verified.
        base = 0.0001 + p * 1e-7
        vals: list[object] = [base + k * 0.0001 for k in range(count)]
        if corrupt_ref is not None and corrupt_ref[0] == p:
            vals[corrupt_ref[1]] = corrupt_ref[2]
        tables[p] = tuple(vals)
    return tables


def _make_store(
    *,
    generation_id: str = "a" * 64,
    metric_fingerprint: str = d0.POLICY_C_METRIC_FINGERPRINT_SHA256,
    initial_state: str = "AVAILABLE",
    initial_reason: str | None = None,
    integrity_probe=None,
    bad_phase: int | None = None,
    bad_count: int = 48,
    corrupt_ref: tuple[int, int, float] | None = None,
) -> d0.ResearchArchiveReferenceStore:
    tables = (
        None
        if initial_state == "UNAVAILABLE"
        else _make_phase_tables(
            bad_phase=bad_phase, bad_count=bad_count, corrupt_ref=corrupt_ref
        )
    )
    return d0.ResearchArchiveReferenceStore(
        generation_id=generation_id,
        metric_fingerprint=metric_fingerprint,
        phase_tables=tables,
        cutoff_exclusive_ms=d0.CUTOFF,
        initial_state=initial_state,
        initial_reason=initial_reason,
        integrity_probe=integrity_probe,
    )


def _make_native_window(
    window_end_exclusive_ms: int,
    *,
    bar_count: int = 289,
    first_seen_delay_ms: int = 1000,
    anchor_provenance: str = "NATIVE_PIT_OBSERVED",
    skip_index: int | None = None,
    corrupt_close: tuple[int, float] | None = None,
) -> list[d0.NativeObservedBar]:
    """Build 289 consecutive closed 5m Native bars ending at window_end_exclusive_ms."""
    first_open = window_end_exclusive_ms - bar_count * d0.BAR_MS
    bars: list[d0.NativeObservedBar] = []
    for i in range(bar_count):
        if skip_index is not None and i == skip_index:
            continue
        ot = first_open + i * d0.BAR_MS
        ct = ot + d0.BAR_MS - 1
        close_px = 60000.0 * (1.0 + 0.002 * sin(i / 7.0))
        if corrupt_close is not None and i == corrupt_close[0]:
            close_px = corrupt_close[1]
        bars.append(
            d0.NativeObservedBar(
                open_time_ms=ot,
                close_time_ms=ct,
                close=close_px,
                first_seen_ms=ct + first_seen_delay_ms,
                provenance=anchor_provenance if i == 0 else "NATIVE_PIT_OBSERVED",
                request_started_ms=max(ct + 1, ct + first_seen_delay_ms - 50),
            )
        )
    return bars


def test_policy_c_golden_metric_fingerprint_and_placeholder_distinction():
    desc_c = d0.build_metric_descriptor(d0.POLICY_C_BOUNDARY)
    desc_ph = d0.build_metric_descriptor(d0.PLACEHOLDER_BOUNDARY)
    assert len(desc_c) == 19
    assert len(desc_ph) == 19
    assert desc_c["boundary_policy"] == "UTC_PHASE_MATCHED_5M"
    assert desc_ph["boundary_policy"] == "TO_BE_SELECTED_BY_D0"
    assert d0.compute_metric_fingerprint(desc_c) == (
        "449eefbe9e5bdaa63cd258909f78ac50a691b0e417c620632d0b5cc49f2271bd"
    )
    assert d0.compute_metric_fingerprint(desc_ph) == (
        "efa0ae478c6d67607bad7bc7614ee5baac2a5b0474d1ac7015a10cf542aed56a"
    )
    assert d0.POLICY_C_METRIC_FINGERPRINT_SHA256 != d0.PLACEHOLDER_METRIC_FINGERPRINT_SHA256


def test_gate5_cutoff_boundary_matrix_and_independent_anchor_provenance():
    store = _make_store()

    # 1) T1 - 5m: first return starts at 2026-12-20T23:55Z -> OVERLAPPING_REFERENCE
    end_t1_minus_5m = d0.CUTOFF + d0.DAY_MS - d0.BAR_MS
    bars_minus = _make_native_window(end_t1_minus_5m)
    res_minus = d0.evaluate_d0_native_rv_percentile(
        archive_store=store,
        native_bars=bars_minus,
        as_of_ms=end_t1_minus_5m + 5000,
    )
    assert res_minus["status"] == "OVERLAPPING_REFERENCE"
    assert res_minus["percentile"] is None
    assert res_minus["rank_count"] is None

    # 2) Mandatory cross-cutoff probe: 2026-12-21T12:00:00Z (phase 144) -> OVERLAPPING_REFERENCE
    end_midday = d0.CUTOFF + 12 * 3_600_000
    bars_midday = _make_native_window(end_midday)
    res_midday = d0.evaluate_d0_native_rv_percentile(
        archive_store=store,
        native_bars=bars_midday,
        as_of_ms=end_midday + 5000,
    )
    assert res_midday["status"] == "OVERLAPPING_REFERENCE"
    assert res_midday["phase_id"] == 144
    assert res_midday["percentile"] is None

    # 3) T1 exact (earliest valid end-exclusive = 2026-12-22T00:00:00Z, phase 0):
    #    a) WITH independently verified Native anchor -> VALID
    end_t1 = d0.CUTOFF + d0.DAY_MS
    bars_t1_native = _make_native_window(end_t1, anchor_provenance="NATIVE_PIT_OBSERVED")
    res_t1_valid = d0.evaluate_d0_native_rv_percentile(
        archive_store=store,
        native_bars=bars_t1_native,
        as_of_ms=end_t1 + 5000,
    )
    assert res_t1_valid["status"] == "VALID"
    assert res_t1_valid["phase_id"] == 0
    assert res_t1_valid["effective_n"] == 49
    assert res_t1_valid["observation_window_end_exclusive_ms"] == end_t1
    assert res_t1_valid["d1_authorized"] is False
    assert res_t1_valid["live_trading"] == "DISABLED"
    assert res_t1_valid["har_rv_outcomes_access"] == "NONE"

    #    b) WITHOUT independent Native anchor (copied from archive) -> INCOMPATIBLE_SERIES
    bars_t1_copied = _make_native_window(end_t1, anchor_provenance="ARCHIVE_COPIED_ANCHOR")
    res_t1_copied = d0.evaluate_d0_native_rv_percentile(
        archive_store=store,
        native_bars=bars_t1_copied,
        as_of_ms=end_t1 + 5000,
    )
    assert res_t1_copied["status"] == "INCOMPATIBLE_SERIES"
    assert res_t1_copied["reason_code"] == "NON_NATIVE_PROVENANCE_SUBSTITUTION"
    assert res_t1_copied["percentile"] is None

    #    c) Missing anchor (only 288 bars starting T1) -> DISCONTINUOUS
    bars_t1_288 = _make_native_window(end_t1, bar_count=288)
    res_t1_288 = d0.evaluate_d0_native_rv_percentile(
        archive_store=store,
        native_bars=bars_t1_288,
        as_of_ms=end_t1 + 5000,
    )
    assert res_t1_288["status"] == "DISCONTINUOUS"
    assert res_t1_288["percentile"] is None

    # 4) T1 + 5m (end-exclusive = 2026-12-22T00:05:00Z, phase 1) -> VALID
    end_t1_plus_5m = end_t1 + d0.BAR_MS
    bars_plus = _make_native_window(end_t1_plus_5m)
    res_plus = d0.evaluate_d0_native_rv_percentile(
        archive_store=store,
        native_bars=bars_plus,
        as_of_ms=end_t1_plus_5m + 5000,
    )
    assert res_plus["status"] == "VALID"
    assert res_plus["phase_id"] == 1


def test_gate5_inclusive_exclusive_1ms_and_freshness_boundaries():
    store = _make_store()
    # Last bar opens 2026-12-21T23:55:00.000Z, closes 2026-12-21T23:59:59.999Z,
    # end-exclusive = 2026-12-22T00:00:00.000Z (phase 0).
    end_midnight = d0.CUTOFF + d0.DAY_MS
    bars = _make_native_window(end_midnight, first_seen_delay_ms=1)
    last_close = bars[-1].close_time_ms
    assert last_close == end_midnight - 1

    # At exact inclusive close 23:59:59.999Z: close_time_ms >= as_of_ms -> STALE_NATIVE
    res_at_inclusive = d0.evaluate_d0_native_rv_percentile(
        archive_store=store,
        native_bars=bars,
        as_of_ms=last_close,
    )
    assert res_at_inclusive["status"] == "STALE_NATIVE"
    assert res_at_inclusive["percentile"] is None

    # At exact 00:00:00.000Z (+1 ms): strictly closed & first_seen == as_of -> VALID, phase 0
    res_at_exclusive = d0.evaluate_d0_native_rv_percentile(
        archive_store=store,
        native_bars=bars,
        as_of_ms=end_midnight,
    )
    assert res_at_exclusive["status"] == "VALID"
    assert res_at_exclusive["phase_id"] == 0

    # Exact 900s freshness boundary: 900_000 ms VALID vs 900_001 ms STALE_NATIVE
    res_900s = d0.evaluate_d0_native_rv_percentile(
        archive_store=store,
        native_bars=bars,
        as_of_ms=last_close + 900_000,
        max_age_seconds=900,
    )
    assert res_900s["status"] == "VALID"

    res_900s_plus_1ms = d0.evaluate_d0_native_rv_percentile(
        archive_store=store,
        native_bars=bars,
        as_of_ms=last_close + 900_001,
        max_age_seconds=900,
    )
    assert res_900s_plus_1ms["status"] == "STALE_NATIVE"
    assert res_900s_plus_1ms["percentile"] is None

    # Phase 287 check: last bar ends exclusive at 23:55:00.000Z (closes 23:54:59.999Z)
    end_2355 = end_midnight + d0.DAY_MS - d0.BAR_MS
    bars_287 = _make_native_window(end_2355, first_seen_delay_ms=1)
    res_287 = d0.evaluate_d0_native_rv_percentile(
        archive_store=store,
        native_bars=bars_287,
        as_of_ms=end_2355,
    )
    assert res_287["status"] == "VALID"
    assert res_287["phase_id"] == 287


def test_gate6_unavailable_preserved_and_pre_cutoff_clock():
    # UNAVAILABLE archive must remain UNAVAILABLE, never rewritten to INVALID_ARCHIVE
    unavail_store = _make_store(
        initial_state="UNAVAILABLE", initial_reason="ARCHIVE_ROOT_MISSING"
    )
    end_t1 = d0.CUTOFF + d0.DAY_MS
    bars = _make_native_window(end_t1)
    res = d0.evaluate_d0_native_rv_percentile(
        archive_store=unavail_store,
        native_bars=bars,
        as_of_ms=end_t1 + 1_200_000,  # also stale Native; UNAVAILABLE still preserved
    )
    assert res["status"] == "UNAVAILABLE"
    assert res["reason_code"] == "ARCHIVE_ROOT_MISSING"
    assert res["percentile"] is None

    # Pre-cutoff as_of_ms -> UNAVAILABLE / ARCHIVE_CUTOFF_AFTER_REQUEST
    valid_store = _make_store()
    res_pre = d0.evaluate_d0_native_rv_percentile(
        archive_store=valid_store,
        native_bars=bars,
        as_of_ms=d0.CUTOFF - 1,
    )
    assert res_pre["status"] == "UNAVAILABLE"
    assert res_pre["reason_code"] == "ARCHIVE_CUTOFF_AFTER_REQUEST"
    assert res_pre["percentile"] is None


def test_gate6_sticky_invalidation_across_sequential_evaluations():
    """Multi-call proof: once invalidated, store NEVER reverts to cached references."""
    healthy = [True]
    store = _make_store(integrity_probe=lambda: healthy[0])
    end_t1 = d0.CUTOFF + d0.DAY_MS
    bars = _make_native_window(end_t1)
    as_of = end_t1 + 5000

    # Call 1: healthy archive -> VALID with computed percentile
    r1 = d0.evaluate_d0_native_rv_percentile(
        archive_store=store, native_bars=bars, as_of_ms=as_of
    )
    assert r1["status"] == "VALID"
    assert r1["percentile"] is not None
    assert r1["rank_count"] is not None

    # Call 2: archive changes on disk -> INVALID_ARCHIVE / ARCHIVE_CHANGED
    healthy[0] = False
    r2 = d0.evaluate_d0_native_rv_percentile(
        archive_store=store, native_bars=bars, as_of_ms=as_of
    )
    assert r2["status"] == "INVALID_ARCHIVE"
    assert r2["reason_code"] == "ARCHIVE_CHANGED"
    assert r2["percentile"] is None
    assert r2["rank_count"] is None
    assert r2["generation_id"] is None

    # Call 3: probe flips back to True (e.g. file/mtime restored) -> MUST STAY INVALID_ARCHIVE
    healthy[0] = True
    r3 = d0.evaluate_d0_native_rv_percentile(
        archive_store=store, native_bars=bars, as_of_ms=as_of
    )
    assert r3["status"] == "INVALID_ARCHIVE"
    assert r3["reason_code"] == "ARCHIVE_CHANGED"
    assert r3["percentile"] is None
    assert r3["rank_count"] is None
    assert store.get_phase_references(0) is None


def test_gate6_simultaneous_multi_fault_priority_order():
    """Verify exact deterministic 6-level priority:
    1. INVALID_ARCHIVE > 2. INCOMPATIBLE_SERIES > 3. STALE_NATIVE
    > 4. DISCONTINUOUS > 5. OVERLAPPING_REFERENCE > 6. VALID
    """
    end_overlap = d0.CUTOFF + 12 * 3_600_000
    gapped_overlap_bars = _make_native_window(end_overlap, skip_index=100)
    stale_as_of = end_overlap + 2_000_000
    fresh_as_of = end_overlap + 5000

    # Priority 1 beats 2+3+4+5 (INVALID_ARCHIVE + wrong symbol + stale + gap + overlap)
    bad_store = _make_store(initial_state="INVALID_ARCHIVE", initial_reason="ARCHIVE_CHANGED")
    r_p1 = d0.evaluate_d0_native_rv_percentile(
        archive_store=bad_store,
        native_bars=gapped_overlap_bars,
        as_of_ms=stale_as_of,
        symbol="ETHUSDT",
    )
    assert r_p1["status"] == "INVALID_ARCHIVE"
    assert r_p1["percentile"] is None

    # Reduced-n archive (48 instead of 49) also triggers Priority 1 INVALID_ARCHIVE
    short_ref_store = _make_store(bad_phase=144, bad_count=48)
    r_p1_n48 = d0.evaluate_d0_native_rv_percentile(
        archive_store=short_ref_store,
        native_bars=gapped_overlap_bars,
        as_of_ms=stale_as_of,
        symbol="ETHUSDT",
    )
    assert r_p1_n48["status"] == "INVALID_ARCHIVE"
    assert r_p1_n48["reason_code"] == "REFERENCE_WINDOW_COVERAGE_FAILED"

    valid_store = _make_store()

    # Priority 2 beats 3+4+5 (wrong symbol / horizon / fingerprint + stale + gap + overlap)
    r_p2 = d0.evaluate_d0_native_rv_percentile(
        archive_store=valid_store,
        native_bars=gapped_overlap_bars,
        as_of_ms=stale_as_of,
        symbol="ETHUSDT",
        horizon="72H",
    )
    assert r_p2["status"] == "INCOMPATIBLE_SERIES"
    assert r_p2["percentile"] is None

    # Priority 2 with placeholder metric_fingerprint beats 3+4+5
    r_p2_fp = d0.evaluate_d0_native_rv_percentile(
        archive_store=valid_store,
        native_bars=gapped_overlap_bars,
        as_of_ms=stale_as_of,
        expected_metric_fingerprint=d0.PLACEHOLDER_METRIC_FINGERPRINT_SHA256,
    )
    assert r_p2_fp["status"] == "INCOMPATIBLE_SERIES"
    assert r_p2_fp["reason_code"] == "METRIC_FINGERPRINT_MISMATCH"

    # Priority 3 beats 4+5 (stale + gap + overlap)
    r_p3 = d0.evaluate_d0_native_rv_percentile(
        archive_store=valid_store,
        native_bars=gapped_overlap_bars,
        as_of_ms=stale_as_of,
    )
    assert r_p3["status"] == "STALE_NATIVE"
    assert r_p3["percentile"] is None

    # Priority 4 beats 5 (fresh + gap + overlap)
    r_p4 = d0.evaluate_d0_native_rv_percentile(
        archive_store=valid_store,
        native_bars=gapped_overlap_bars,
        as_of_ms=fresh_as_of,
    )
    assert r_p4["status"] == "DISCONTINUOUS"
    assert r_p4["percentile"] is None

    # Priority 5 when 1..4 pass (fresh + 289 contiguous + overlap)
    full_overlap_bars = _make_native_window(end_overlap)
    r_p5 = d0.evaluate_d0_native_rv_percentile(
        archive_store=valid_store,
        native_bars=full_overlap_bars,
        as_of_ms=fresh_as_of,
    )
    assert r_p5["status"] == "OVERLAPPING_REFERENCE"
    assert r_p5["percentile"] is None


@pytest.mark.parametrize("bad_rv", [float("nan"), float("inf"), float("-inf"), -1e-9])
def test_gate6_nonfinite_and_negative_rv_rejected_before_bisect(bad_rv):
    end_t1 = d0.CUTOFF + d0.DAY_MS
    bars = _make_native_window(end_t1)
    as_of = end_t1 + 5000

    # Bad current raw RV -> DISCONTINUOUS (never reaches bisect_right)
    store = _make_store()
    res_curr = d0.evaluate_d0_native_rv_percentile(
        archive_store=store,
        native_bars=bars,
        as_of_ms=as_of,
        override_current_raw_rv=bad_rv,
    )
    assert res_curr["status"] == "DISCONTINUOUS"
    assert res_curr["reason_code"] == "NONFINITE_OR_NEGATIVE_CURRENT_RV"
    assert res_curr["percentile"] is None
    assert res_curr["rank_count"] is None

    # Bad archive reference RV -> INVALID_ARCHIVE (Priority 1, never reaches bisect_right)
    bad_ref_store = _make_store(corrupt_ref=(0, 10, bad_rv))
    res_ref = d0.evaluate_d0_native_rv_percentile(
        archive_store=bad_ref_store,
        native_bars=bars,
        as_of_ms=as_of,
    )
    assert res_ref["status"] == "INVALID_ARCHIVE"
    assert res_ref["reason_code"] == "INVALID_REFERENCE_RV"
    assert res_ref["percentile"] is None
    assert res_ref["rank_count"] is None


def test_gate6_invalid_close_price_and_ecdf_ties_and_extremes():
    end_t1 = d0.CUTOFF + d0.DAY_MS
    as_of = end_t1 + 5000
    store = _make_store()

    # Non-positive / NaN close -> DISCONTINUOUS
    for bad_px in (0.0, -10.0, float("nan"), float("inf")):
        bars_bad = _make_native_window(end_t1, corrupt_close=(50, bad_px))
        res_bad = d0.evaluate_d0_native_rv_percentile(
            archive_store=store, native_bars=bars_bad, as_of_ms=as_of
        )
        assert res_bad["status"] == "DISCONTINUOUS"
        assert res_bad["reason_code"] == "INVALID_CLOSE_PRICE"

    # Exact ECDF tie, below min (rank 0), at max (rank 49 -> 100%)
    bars_ok = _make_native_window(end_t1)
    refs_p0 = sorted(store.get_phase_references(0))

    r_low = d0.evaluate_d0_native_rv_percentile(
        archive_store=store, native_bars=bars_ok, as_of_ms=as_of,
        override_current_raw_rv=refs_p0[0] / 2.0,
    )
    assert r_low["status"] == "VALID"
    assert r_low["rank_count"] == 0
    assert r_low["percentile"] == 0

    r_tie = d0.evaluate_d0_native_rv_percentile(
        archive_store=store, native_bars=bars_ok, as_of_ms=as_of,
        override_current_raw_rv=refs_p0[24],
    )
    assert r_tie["status"] == "VALID"
    assert r_tie["rank_count"] == 25
    assert r_tie["percentile"] == round(100.0 * 25 / 49)

    r_max = d0.evaluate_d0_native_rv_percentile(
        archive_store=store, native_bars=bars_ok, as_of_ms=as_of,
        override_current_raw_rv=refs_p0[-1],
    )
    assert r_max["status"] == "VALID"
    assert r_max["rank_count"] == 49
    assert r_max["percentile"] == 100


def test_gate6_native_capture_finality_request_started_ms_enforced():
    """P1 fix: request_started_ms must be int with close_time_ms < request_started_ms <= first_seen_ms."""
    end_t1 = d0.CUTOFF + d0.DAY_MS
    as_of = end_t1 + 5000
    store = _make_store()
    base_bars = _make_native_window(end_t1)

    # Latest bar unfinalized: request_started_ms == close_time_ms, None, or > first_seen_ms
    last = base_bars[-1]
    for bad_started in (last.close_time_ms, last.close_time_ms - 10, None, last.first_seen_ms + 1):
        mutated = list(base_bars[:-1]) + [
            d0.NativeObservedBar(
                open_time_ms=last.open_time_ms,
                close_time_ms=last.close_time_ms,
                close=last.close,
                first_seen_ms=last.first_seen_ms,
                provenance=last.provenance,
                request_started_ms=bad_started,
            )
        ]
        res = d0.evaluate_d0_native_rv_percentile(
            archive_store=store, native_bars=mutated, as_of_ms=as_of
        )
        assert res["status"] == "STALE_NATIVE"
        assert res["reason_code"] == "LATEST_NATIVE_BAR_UNFINALIZED_CAPTURE"
        assert res["percentile"] is None
        assert res["rank_count"] is None

    # Interior bar (and anchor bar 0) unfinalized while latest bar is finalized -> DISCONTINUOUS
    for idx in (0, 120):
        target = base_bars[idx]
        for bad_started in (target.close_time_ms, None, target.first_seen_ms + 1):
            mutated = list(base_bars)
            mutated[idx] = d0.NativeObservedBar(
                open_time_ms=target.open_time_ms,
                close_time_ms=target.close_time_ms,
                close=target.close,
                first_seen_ms=target.first_seen_ms,
                provenance=target.provenance,
                request_started_ms=bad_started,
            )
            res = d0.evaluate_d0_native_rv_percentile(
                archive_store=store, native_bars=mutated, as_of_ms=as_of
            )
            assert res["status"] == "DISCONTINUOUS"
            assert res["reason_code"] == "UNFINALIZED_NATIVE_CAPTURE"
            assert res["percentile"] is None
            assert res["rank_count"] is None


@pytest.mark.parametrize("bad_gid", [None, "", "   ", "not-a-sha256", "g" * 64, "a" * 63])
def test_gate6_missing_or_invalid_archive_generation_id_fails_closed(bad_gid):
    """P2 fix: AVAILABLE store with missing or malformed generation_id must fail INVALID_ARCHIVE."""
    end_t1 = d0.CUTOFF + d0.DAY_MS
    bars = _make_native_window(end_t1)
    store = _make_store(generation_id=bad_gid)
    res = d0.evaluate_d0_native_rv_percentile(
        archive_store=store, native_bars=bars, as_of_ms=end_t1 + 5000
    )
    assert res["status"] == "INVALID_ARCHIVE"
    assert res["reason_code"] == "INVALID_ARCHIVE_GENERATION_ID"
    assert res["generation_id"] is None
    assert res["percentile"] is None
    assert res["rank_count"] is None


def test_gate6_extreme_close_ratio_underflow_and_overflow_fail_closed():
    """P2 fix: extreme valid positive closes causing division underflow/overflow return DISCONTINUOUS."""
    end_t1 = d0.CUTOFF + d0.DAY_MS
    as_of = end_t1 + 5000
    store = _make_store()

    # Exact underflow counterexample: 5e-324 / 60000.0 -> 0.0 -> math.log(0.0) ValueError
    bars_underflow = _make_native_window(end_t1, corrupt_close=(100, 5e-324))
    res_under = d0.evaluate_d0_native_rv_percentile(
        archive_store=store, native_bars=bars_underflow, as_of_ms=as_of
    )
    assert res_under["status"] == "DISCONTINUOUS"
    assert res_under["reason_code"] == "NUMERIC_DOMAIN_OR_OVERFLOW_ERROR"
    assert res_under["percentile"] is None
    assert res_under["rank_count"] is None

    # Extreme overflow: 1e308 / 1e-308 -> inf -> non-finite log return / RV
    bars_overflow = _make_native_window(end_t1, corrupt_close=(99, 1e-308))
    bars_overflow[100] = d0.NativeObservedBar(
        open_time_ms=bars_overflow[100].open_time_ms,
        close_time_ms=bars_overflow[100].close_time_ms,
        close=1e308,
        first_seen_ms=bars_overflow[100].first_seen_ms,
        provenance=bars_overflow[100].provenance,
        request_started_ms=bars_overflow[100].request_started_ms,
    )
    res_over = d0.evaluate_d0_native_rv_percentile(
        archive_store=store, native_bars=bars_overflow, as_of_ms=as_of
    )
    assert res_over["status"] == "DISCONTINUOUS"
    assert res_over["reason_code"] in (
        "NUMERIC_DOMAIN_OR_OVERFLOW_ERROR",
        "NONFINITE_OR_NEGATIVE_CURRENT_RV",
    )
    assert res_over["percentile"] is None
    assert res_over["rank_count"] is None


@pytest.mark.parametrize("bad_ref_val", [True, False, "0.001", "1", None])
def test_gate6_bool_and_string_archive_reference_rejected_without_coercion(bad_ref_val):
    """P2 fix: bool/str/None phase references must NOT be coerced by float() in store init."""
    end_t1 = d0.CUTOFF + d0.DAY_MS
    bars = _make_native_window(end_t1)
    bad_store = _make_store(corrupt_ref=(0, 5, bad_ref_val))
    res = d0.evaluate_d0_native_rv_percentile(
        archive_store=bad_store,
        native_bars=bars,
        as_of_ms=end_t1 + 5000,
    )
    assert res["status"] == "INVALID_ARCHIVE"
    assert res["reason_code"] == "INVALID_REFERENCE_RV"
    assert res["percentile"] is None
    assert res["rank_count"] is None
    assert bad_store.get_phase_references(0) is None
