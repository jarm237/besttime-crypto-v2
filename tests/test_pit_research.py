"""Deterministic PIT, provenance, revision, and feature-factory validation tests (N1)."""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from pit_collector.config import activate, load
from pit_collector.storage import Storage
from pit_research import (
    FEATURE_NOT_READY_COVERAGE_GAP,
    FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
    FEATURE_READY,
    build_dataset,
    compute_features_as_of,
    export_dataset_sample,
)

FIVE_MIN_MS = 300_000
HOUR_MS = 3_600_000
EIGHT_HOUR_MS = 8 * HOUR_MS
BASE_MS = 1_796_400_000_000  # 2026-12-04T16:00:00.000Z (multiple of 8h & 5m)


def _save_json(
    store: Storage,
    stream,
    config_sha: str,
    slot_ms: int,
    payload,
    *,
    req_ms: int,
    recv_ms: int,
    attempt_no: int = 1,
    origin: str = "NATIVE_REALTIME",
    inserted_ms: int | None = None,
) -> str:
    body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return store.save(
        stream,
        config_sha,
        slot_ms,
        attempt_no,
        origin,
        "SUCCESS",
        body=body,
        parsed=payload,
        request_started_ms=req_ms,
        response_received_ms=recv_ms,
        rtt_ms=float(max(1, recv_ms - req_ms)),
        http_status=200,
        headers={},
        inserted_ms=recv_ms if inserted_ms is None else inserted_ms,
    )


def _make_kline(open_ms: int, close_price: float, open_price: float | None = None) -> list:
    o = close_price if open_price is None else open_price
    return [
        open_ms,
        f"{o:.8f}",
        f"{max(o, close_price):.8f}",
        f"{min(o, close_price):.8f}",
        f"{close_price:.8f}",
        "10.00000000",
        open_ms + FIVE_MIN_MS - 1,
        f"{10.0 * close_price:.8f}",
        100,
        "5.00000000",
        f"{5.0 * close_price:.8f}",
        "0",
    ]


def test_availability_boundary_uses_observed_at_not_exchange_event_time(tmp_path):
    """Data is invisible until response_received_ms even when exchange_event_time is earlier."""
    root = tmp_path / "avail"
    activate(root, at_ms=BASE_MS)
    streams, config_sha = load(root)
    oi_hist = next(s for s in streams if s.stream_id == "um_oi_hist5")
    spot = next(s for s in streams if s.stream_id == "spot_kline_5m")
    exchange_info = next(s for s in streams if s.stream_id == "um_exchange_info")

    with Storage(root) as store:
        # OI bar timestamp is BASE_MS + 5m, but HTTP response arrives at BASE_MS + 5m + 25s.
        oi_ts = BASE_MS + FIVE_MIN_MS
        oi_recv = oi_ts + 25_000
        _save_json(
            store, oi_hist, config_sha, oi_ts + 20_000,
            [{"symbol": "BTCUSDT", "sumOpenInterest": "1000.0", "sumOpenInterestValue": "50000000.0", "timestamp": oi_ts}],
            req_ms=oi_recv - 100, recv_ms=oi_recv,
        )
        # Spot kline: bar1 finalized (close < req_ms), bar2 still in-progress (close >= req_ms).
        k_req = BASE_MS + HOUR_MS + 65_000
        k_recv = k_req + 150
        _save_json(
            store, spot, config_sha, BASE_MS + HOUR_MS + 65_000,
            [_make_kline(BASE_MS + HOUR_MS - FIVE_MIN_MS, 50000.0), _make_kline(BASE_MS + HOUR_MS, 50100.0)],
            req_ms=k_req, recv_ms=k_recv,
        )
        # exchangeInfo is a current metadata snapshot. Its cached serverTime may
        # predate activation, but that does not make the snapshot historical lookback.
        exchange_req = BASE_MS + HOUR_MS + 421_000
        exchange_recv = exchange_req + 150
        _save_json(
            store, exchange_info, config_sha, BASE_MS + HOUR_MS + 420_000,
            {
                "serverTime": BASE_MS - HOUR_MS,
                "symbols": [{"symbol": "BTCUSDT", "status": "TRADING", "filters": []}],
            },
            req_ms=exchange_req, recv_ms=exchange_recv,
        )

    ds = build_dataset(root)
    # After exchange_event_time (oi_ts) but 1ms before observed_at (oi_recv): MUST NOT be visible.
    assert ds.as_of(oi_recv - 1, stream_id="um_oi_hist5") == []
    assert compute_features_as_of(ds, oi_recv - 1).features["oi_hist5_level_btc"].value is None

    # Exactly at observed_at: visible!
    vis = ds.as_of(oi_recv, stream_id="um_oi_hist5")
    assert len(vis) == 1
    assert vis[0].first_seen_at == oi_recv
    assert compute_features_as_of(ds, oi_recv).features["oi_hist5_level_btc"].value == pytest.approx(1000.0)

    # In-progress bar is excluded from finalized as_of view and only finalized bar appears at k_recv.
    assert ds.as_of(k_recv - 1, stream_id="spot_kline_5m") == []
    spot_vis = ds.as_of(k_recv, stream_id="spot_kline_5m", finalized_only=True)
    assert len(spot_vis) == 1
    assert spot_vis[0].values["open_time_ms"] == BASE_MS + HOUR_MS - FIVE_MIN_MS
    all_spot = ds.as_of(k_recv, stream_id="spot_kline_5m", finalized_only=False)
    assert any("IN_PROGRESS_BAR" in r.data_quality_flags for r in all_spot)
    exchange_rec = ds.as_of(exchange_recv, stream_id="um_exchange_info")[0]
    assert "PRE_ACTIVATION_LOOKBACK" not in exchange_rec.data_quality_flags


def test_first_seen_and_payload_semantic_revisions_preserved_append_only(tmp_path):
    """Identical item inside different HTTP responses is a duplicate; changed item creates revision 1."""
    root = tmp_path / "revisions"
    activate(root, at_ms=BASE_MS)
    streams, config_sha = load(root)
    oi_hist = next(s for s in streams if s.stream_id == "um_oi_hist5")

    t1 = BASE_MS + FIVE_MIN_MS
    t2 = BASE_MS + 2 * FIVE_MIN_MS
    recv1 = t1 + 20_000
    recv2 = t2 + 20_000
    recv3 = t2 + FIVE_MIN_MS + 20_000

    with Storage(root) as store:
        # Capture 1: t1 observed first time with value 100.0
        _save_json(
            store, oi_hist, config_sha, t1 + 20_000,
            [{"symbol": "BTCUSDT", "sumOpenInterest": "100.0", "sumOpenInterestValue": "5000000.0", "timestamp": t1}],
            req_ms=recv1 - 100, recv_ms=recv1,
        )
        # Capture 2: DIFFERENT full HTTP payload (includes t2), but t1 has IDENTICAL semantic payload.
        _save_json(
            store, oi_hist, config_sha, t2 + 20_000,
            [
                {"symbol": "BTCUSDT", "sumOpenInterest": "100.0", "sumOpenInterestValue": "5000000.0", "timestamp": t1},
                {"symbol": "BTCUSDT", "sumOpenInterest": "105.0", "sumOpenInterestValue": "5250000.0", "timestamp": t2},
            ],
            req_ms=recv2 - 100, recv_ms=recv2,
        )
        # Capture 3: t1 revised to 101.5!
        _save_json(
            store, oi_hist, config_sha, t2 + FIVE_MIN_MS + 20_000,
            [
                {"symbol": "BTCUSDT", "sumOpenInterest": "101.5", "sumOpenInterestValue": "5075000.0", "timestamp": t1},
                {"symbol": "BTCUSDT", "sumOpenInterest": "105.0", "sumOpenInterestValue": "5250000.0", "timestamp": t2},
            ],
            req_ms=recv3 - 100, recv_ms=recv3,
        )

    ds = build_dataset(root)
    t1_all = [r for r in ds.records if r.observation_key == f"um_oi_hist5:BTCUSDT:{t1}"]
    assert len(t1_all) == 3
    # Record 0: first seen
    assert t1_all[0].first_seen_at == recv1 and t1_all[0].revision_number == 0
    assert "DUPLICATE_OBSERVATION" not in t1_all[0].data_quality_flags
    # Record 1: same semantic value inside different HTTP response -> duplicate, not revision!
    assert t1_all[1].first_seen_at == recv1 and t1_all[1].revision_number == 0
    assert "DUPLICATE_OBSERVATION" in t1_all[1].data_quality_flags
    assert "PAYLOAD_REVISION" not in t1_all[1].data_quality_flags
    # Record 2: revised value -> revision 1, original first_seen_at preserved!
    assert t1_all[2].first_seen_at == recv1 and t1_all[2].revision_number == 1
    assert "PAYLOAD_REVISION" in t1_all[2].data_quality_flags

    # PIT query before revision sees 100.0; after revision sees 101.5 (never mutating historical view).
    before_rev = ds.as_of(recv2, stream_id="um_oi_hist5", latest_revision_only=True)
    after_rev = ds.as_of(recv3, stream_id="um_oi_hist5", latest_revision_only=True)
    assert next(r for r in before_rev if r.exchange_event_time == t1).values["sum_open_interest"] == 100.0
    assert next(r for r in after_rev if r.exchange_event_time == t1).values["sum_open_interest"] == 101.5


def test_delayed_publication_and_out_of_order_captures(tmp_path):
    """Delayed OI publication sets DELAYED_PUBLICATION; out-of-order inserts still resolve true first_seen_at."""
    root = tmp_path / "delayed_ooo"
    activate(root, at_ms=BASE_MS)
    streams, config_sha = load(root)
    oi_hist = next(s for s in streams if s.stream_id == "um_oi_hist5")

    t1 = BASE_MS + FIVE_MIN_MS
    early_recv = t1 + 320_000  # 320s delayed publication (> 60s threshold)
    late_recv = t1 + 620_000

    with Storage(root) as store:
        # Insert the LATER response into SQLite BEFORE the EARLIER response (out-of-order insertion).
        _save_json(
            store, oi_hist, config_sha, t1 + 2 * FIVE_MIN_MS + 20_000,
            [{"symbol": "BTCUSDT", "sumOpenInterest": "205.0", "sumOpenInterestValue": "10250000.0", "timestamp": t1}],
            req_ms=late_recv - 100, recv_ms=late_recv, inserted_ms=late_recv,
        )
        _save_json(
            store, oi_hist, config_sha, t1 + FIVE_MIN_MS + 20_000,
            [{"symbol": "BTCUSDT", "sumOpenInterest": "200.0", "sumOpenInterestValue": "10000000.0", "timestamp": t1}],
            req_ms=early_recv - 100, recv_ms=early_recv, origin="NATIVE_LATE", inserted_ms=late_recv + 1_000,
        )

    ds = build_dataset(root)
    recs = [r for r in ds.records if r.observation_key == f"um_oi_hist5:BTCUSDT:{t1}"]
    assert len(recs) == 2
    assert recs[0].observed_at == early_recv
    assert recs[0].first_seen_at == early_recv
    assert recs[0].revision_number == 0
    assert "DELAYED_PUBLICATION" in recs[0].data_quality_flags
    assert "NATIVE_LATE" in recs[0].data_quality_flags
    assert recs[1].observed_at == late_recv
    assert recs[1].first_seen_at == early_recv
    assert recs[1].revision_number == 1
    assert "PAYLOAD_REVISION" in recs[1].data_quality_flags

    snap = compute_features_as_of(ds, early_recv)
    assert snap.features["oi_hist5_first_seen_lag_s"].value == pytest.approx(320.0)


def test_missing_5m_candles_flagged_as_coverage_gap_never_interpolated(tmp_path):
    """Missing candles inside a 24h span yield FEATURE_NOT_READY_COVERAGE_GAP while intact 1h stays READY."""
    root = tmp_path / "missing_candles"
    activate(root, at_ms=BASE_MS)
    streams, config_sha = load(root)
    spot = next(s for s in streams if s.stream_id == "spot_kline_5m")

    # Build 295 bars (24h + 35m), dropping 3 bars in the middle (indices 100, 101, 102).
    missing_idx = {100, 101, 102}
    all_bars = []
    price = 50_000.0
    for i in range(295):
        price *= 1.0005 if i % 2 == 0 else 0.9996
        if i not in missing_idx:
            all_bars.append(_make_kline(BASE_MS + i * FIVE_MIN_MS, price))

    capture_recv = BASE_MS + 296 * FIVE_MIN_MS
    with Storage(root) as store:
        _save_json(
            store, spot, config_sha, BASE_MS + 296 * FIVE_MIN_MS,
            all_bars, req_ms=capture_recv - 100, recv_ms=capture_recv,
        )

    ds = build_dataset(root)
    gaps = ds.missing_5m_candle_intervals("spot_kline_5m", capture_recv)
    assert len(gaps) == 1
    assert gaps[0]["missing_bar_count"] == 3
    assert gaps[0]["start_open_ms"] == BASE_MS + 100 * FIVE_MIN_MS
    assert gaps[0]["end_open_ms"] == BASE_MS + 102 * FIVE_MIN_MS

    snap = compute_features_as_of(ds, capture_recv)
    # Last 1h (bars 282..294) is intact -> READY
    assert snap.features["spot_rv_1h"].status == FEATURE_READY
    assert snap.features["spot_rv_1h"].value is not None and snap.features["spot_rv_1h"].value > 0
    # 1d window spans bar 6..294 which includes missing bars 100..102 -> COVERAGE_GAP (value MUST be None)
    assert snap.features["spot_rv_1d"].status == FEATURE_NOT_READY_COVERAGE_GAP
    assert snap.features["spot_rv_1d"].value is None
    assert snap.features["spot_rv_1d"].missing_count == 3
    # 7d window exceeds history span -> INSUFFICIENT_HISTORY
    assert snap.features["spot_rv_7d"].status == FEATURE_NOT_READY_INSUFFICIENT_HISTORY
    assert snap.features["spot_rv_7d"].value is None

    # A newer unresolved failed capture makes otherwise-valid trailing features
    # stale and therefore unavailable, even before a later overlap reveals bars.
    missed_slot = BASE_MS + 296 * FIVE_MIN_MS + HOUR_MS
    with Storage(root) as store:
        store.save(
            spot, config_sha, missed_slot, 0, "GAP_RECONCILED", "MISSING_CAPTURE",
            inserted_ms=missed_slot + spot.grace_ms + spot.retry_budget_ms + 1,
        )
    ds_with_trailing_gap = build_dataset(root)
    gap_snap = compute_features_as_of(
        ds_with_trailing_gap,
        missed_slot + spot.grace_ms + spot.retry_budget_ms + 1,
    )
    assert gap_snap.features["spot_rv_1h"].status == FEATURE_NOT_READY_COVERAGE_GAP
    assert gap_snap.features["spot_rv_1h"].value is None


def test_restart_duplicates_and_backfilled_excluded_from_native_pit(tmp_path):
    """BACKFILLED never counts as native-PIT; duplicate restarts never double-count returns or RV."""
    root = tmp_path / "backfill_dup"
    activate(root, at_ms=BASE_MS)
    streams, config_sha = load(root)
    perp = next(s for s in streams if s.stream_id == "um_kline_5m")

    bars = [_make_kline(BASE_MS + i * FIVE_MIN_MS, 50_000.0 * (1.001 ** i)) for i in range(13)]
    recv1 = BASE_MS + 14 * FIVE_MIN_MS
    recv2 = recv1 + 5_000

    with Storage(root) as store:
        # Backfilled extra bars earlier than BASE_MS: MUST NOT pollute native-PIT history!
        bf_bars = [_make_kline(BASE_MS - (i + 1) * FIVE_MIN_MS, 49_000.0) for i in range(300)]
        _save_json(
            store, perp, config_sha, BASE_MS - HOUR_MS, bf_bars,
            req_ms=recv1 - 1_000, recv_ms=recv1 - 500, origin="BACKFILLED",
        )
        # Native capture + identical duplicate after restart
        _save_json(store, perp, config_sha, recv1, bars, req_ms=recv1 - 100, recv_ms=recv1, attempt_no=1)
        _save_json(store, perp, config_sha, recv1, bars, req_ms=recv2 - 100, recv_ms=recv2, attempt_no=2)

    ds_native = build_dataset(root, include_backfilled=False)
    snap = compute_features_as_of(ds_native, recv2)
    # 1h RV must match exact theoretical 12 * (ln(1.001))^2 (not doubled by duplicate capture!)
    expected_rv_1h = 12 * (math.log(1.001) ** 2)
    assert snap.features["perp_rv_1h"].status == FEATURE_READY
    assert snap.features["perp_rv_1h"].value == pytest.approx(expected_rv_1h, rel=1e-6)
    # Backfilled 300 bars MUST NOT make perp_rv_1d READY!
    assert snap.features["perp_rv_1d"].status == FEATURE_NOT_READY_INSUFFICIENT_HISTORY
    assert snap.features["perp_rv_1d"].value is None

    # Even when include_backfilled=True, as_of(native_only=True) and compute_features_as_of exclude BACKFILLED!
    ds_all = build_dataset(root, include_backfilled=True)
    assert any("BACKFILLED_NOT_NATIVE_PIT" in r.data_quality_flags for r in ds_all.records)
    assert compute_features_as_of(ds_all, recv2).features["perp_rv_1d"].status == FEATURE_NOT_READY_INSUFFICIENT_HISTORY


def test_long_horizon_synthetic_lookback_and_no_future_data_access(tmp_path):
    """Synthetic 8-day fixture proves 7d RV & 7d funding become READY and future captures cannot leak backward."""
    root = tmp_path / "long_horizon"
    activate(root, at_ms=BASE_MS)
    streams, config_sha = load(root)
    perp = next(s for s in streams if s.stream_id == "um_kline_5m")
    spot = next(s for s in streams if s.stream_id == "spot_kline_5m")
    fund = next(s for s in streams if s.stream_id == "um_funding_settled")
    prem = next(s for s in streams if s.stream_id == "um_premium")

    # Generate 2020 consecutive 5m bars (> 7d = 2016 returns) in one clean synthetic capture + 22 8h settlements.
    n_bars = 2020
    perp_bars = []
    spot_bars = []
    p = 60_000.0
    for i in range(n_bars):
        # Alternating small moves + periodic jump so BV < RV and JV > 0, RS+ > 0, RS- > 0.
        step = 1.002 if i % 10 == 0 else (0.9992 if i % 2 == 0 else 1.0004)
        p *= step
        perp_bars.append(_make_kline(BASE_MS + i * FIVE_MIN_MS, p * 1.0005))
        spot_bars.append(_make_kline(BASE_MS + i * FIVE_MIN_MS, p))

    t_decision = BASE_MS + (n_bars + 1) * FIVE_MIN_MS
    t_future = t_decision + HOUR_MS

    settlements = [
        {
            "symbol": "BTCUSDT",
            "fundingTime": BASE_MS + (i + 1) * EIGHT_HOUR_MS,
            "fundingRate": f"{0.0001 + (0.00002 if i % 2 == 0 else -0.00001):.8f}",
            "markPrice": "60000.0",
            "rateType": "Regular",
        }
        for i in range(21)
    ]

    with Storage(root) as store:
        _save_json(store, perp, config_sha, t_decision, perp_bars, req_ms=t_decision - 50, recv_ms=t_decision)
        _save_json(store, spot, config_sha, t_decision, spot_bars, req_ms=t_decision - 50, recv_ms=t_decision)
        _save_json(store, fund, config_sha, t_decision, settlements, req_ms=t_decision - 50, recv_ms=t_decision)
        _save_json(
            store, prem, config_sha, t_decision,
            {
                "symbol": "BTCUSDT", "markPrice": "60030.0", "indexPrice": "60000.0",
                "estimatedSettlePrice": "60010.0", "lastFundingRate": "0.00012000",
                "interestRate": "0.00010000", "nextFundingTime": t_decision + EIGHT_HOUR_MS,
                "time": t_decision - 1000,
            },
            req_ms=t_decision - 50, recv_ms=t_decision,
        )

    ds_before = build_dataset(root)
    snap_before = compute_features_as_of(ds_before, t_decision)

    # Verify 7d RV, 1d HAR-RS/CJ/Q components, 7d funding, and basis are READY with valid math.
    assert snap_before.features["perp_rv_7d"].status == FEATURE_READY
    assert snap_before.features["spot_rv_7d"].status == FEATURE_READY
    assert snap_before.features["funding_settled_avg_7d"].status == FEATURE_READY
    assert snap_before.features["perp_rs_pos_1d"].value + snap_before.features["perp_rs_neg_1d"].value == pytest.approx(
        snap_before.features["perp_rv_1d"].value, rel=1e-9
    )
    assert snap_before.features["perp_bv_1d"].value > 0
    assert snap_before.features["perp_jv_1d"].value >= 0
    assert snap_before.features["perp_rq_1d"].value > 0
    assert snap_before.features["perp_spot_kline_basis_bps"].value == pytest.approx(10_000.0 * math.log(1.0005), rel=1e-5)

    # Now append FUTURE captures observed at t_future > t_decision (massive shock!) and re-evaluate at t_decision.
    with Storage(root) as store:
        shock_bar = [_make_kline(BASE_MS + n_bars * FIVE_MIN_MS, p * 1.50)]
        _save_json(store, perp, config_sha, t_future, shock_bar, req_ms=t_future - 50, recv_ms=t_future)
        _save_json(
            store, prem, config_sha, t_future,
            {
                "symbol": "BTCUSDT", "markPrice": "90000.0", "indexPrice": "60000.0",
                "estimatedSettlePrice": "90000.0", "lastFundingRate": "0.00500000",
                "interestRate": "0.00010000", "nextFundingTime": t_future + EIGHT_HOUR_MS,
                "time": t_future - 1000,
            },
            req_ms=t_future - 50, recv_ms=t_future,
        )

    ds_after = build_dataset(root)
    snap_after = compute_features_as_of(ds_after, t_decision)
    # Zero future-data leakage: snapshot at t_decision must be bit-for-bit identical!
    assert snap_after.to_dict() == snap_before.to_dict()

    # Exporting inside evidence_root MUST fail closed.
    with pytest.raises(ValueError, match="outside all raw evidence roots"):
        export_dataset_sample(ds_after, root / "bad_export")

    other_evidence_root = tmp_path / "other_evidence"
    activate(other_evidence_root, at_ms=BASE_MS)
    with Storage(other_evidence_root):
        pass
    with pytest.raises(ValueError, match="outside all raw evidence roots"):
        export_dataset_sample(ds_after, other_evidence_root / "derived")
