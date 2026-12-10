"""Deterministic N2 Deribit DVOL & Options IV PIT and quality validation tests."""
from __future__ import annotations

from dataclasses import replace
import json
import math

import httpx
import pytest

from pit_collector.client import CaptureClient
from pit_collector.config import Stream, activate, load
from pit_collector.storage import Storage
from pit_research import (
    FEATURE_NOT_READY_COVERAGE_GAP,
    FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
    FEATURE_READY,
    build_dataset,
    compute_features_as_of,
    parse_deribit_option_name,
)

ONE_MIN_MS = 60_000
FIVE_MIN_MS = 300_000
HOUR_MS = 3_600_000
DAY_MS = 86_400_000
BASE_MS = 1_796_515_200_000  # 2026-12-06T00:00:00.000Z


def _save_raw_json(
    store: Storage,
    stream: Stream,
    config_sha: str,
    slot_ms: int,
    payload: dict,
    *,
    req_ms: int,
    recv_ms: int,
    attempt_no: int = 1,
    origin: str = "NATIVE_REALTIME",
    req_params: dict | None = None,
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
        headers={"content-type": "application/json"},
        inserted_ms=recv_ms,
        request_params=stream.resolve_params(slot_ms) if req_params is None else req_params,
    )


def _opt_entry(
    name: str,
    *,
    mark_iv: float | None = 70.0,
    bid: float | None = 0.050,
    ask: float | None = 0.052,
    underlying: float | None = 50_000.0,
    oi: float | None = 25.0,
    creation_ts: int | None = BASE_MS + 100_000,
) -> dict:
    return {
        "instrument_name": name,
        "mark_iv": mark_iv,
        "bid_price": bid,
        "ask_price": ask,
        "mark_price": 0.051 if bid and ask else None,
        "mid_price": 0.5 * (bid + ask) if bid and ask else None,
        "underlying_price": underlying,
        "underlying_index": "BTC-SYNTH",
        "open_interest": oi,
        "volume": 5.0,
        "volume_usd": 12000.0,
        "creation_timestamp": creation_ts,
        "quote_currency": "BTC",
        "base_currency": "BTC",
    }


def _make_kline(open_ms: int, close_price: float) -> list:
    return [
        open_ms, f"{close_price:.8f}", f"{close_price:.8f}", f"{close_price:.8f}",
        f"{close_price:.8f}", "10.0", open_ms + FIVE_MIN_MS - 1,
        f"{10.0 * close_price:.8f}", 50, "5.0", f"{5.0 * close_price:.8f}", "0",
    ]


# 1. DVOL JSON-RPC parsing + exact dynamic request_params retained + dvol_level / change_1h / change_1d
def test_01_dvol_jsonrpc_parsing_and_dynamic_params(tmp_path):
    root = tmp_path / "dvol_parse"
    activate(root, at_ms=BASE_MS, include_deribit=True)
    streams, config_sha = load(root)
    dvol_s = next(s for s in streams if s.stream_id == "deribit_dvol_btc")
    slot = BASE_MS + 300_000 + 45_000  # 00:05:45Z
    seen_params = {}

    def handler(request):
        seen_params.update(dict(request.url.params))
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "result": {
                    "data": [
                        [BASE_MS + 240_000, 80.0, 80.5, 79.8, 80.2],
                        [BASE_MS + 300_000, 80.2, 80.4, 80.1, 80.3],
                    ],
                    "continuation": BASE_MS + 180_000,
                },
                "usOut": (slot + 50) * 1000,
            },
        )

    with Storage(root) as store:
        with httpx.Client(transport=httpx.MockTransport(handler)) as http:
            with CaptureClient(store, config_sha, client=http, now_fn=lambda: slot + 100) as cap:
                ids = cap.capture_slot(dvol_s, slot)
        assert len(ids) == 1
        row = store.db.execute("SELECT request_params_json, capture_status FROM captures WHERE capture_id=?", (ids[0],)).fetchone()
        assert row["capture_status"] == "SUCCESS"
        saved_params = json.loads(row["request_params_json"])
        assert saved_params == {
            "currency": "BTC",
            "end_timestamp": slot,
            "resolution": "60",
            "start_timestamp": slot - 600_000,
        }
        assert seen_params["start_timestamp"] == str(slot - 600_000)
        assert seen_params["end_timestamp"] == str(slot)

    ds = build_dataset(root)
    fin = ds.as_of(slot + 100, stream_id="deribit_dvol_btc", finalized_only=True)
    assert len(fin) == 1  # 00:04:00Z finalized; 00:05:00Z closes at 00:05:59.999Z >= 00:05:45.100Z (in-progress!)
    assert fin[0].values["close"] == pytest.approx(80.2)
    assert fin[0].values["continuation"] == BASE_MS + 180_000


# 2. HTTP 200 with JSON-RPC application error
def test_02_http_200_with_jsonrpc_error_not_marked_success(tmp_path):
    root = tmp_path / "jsonrpc_err"
    activate(root, at_ms=BASE_MS, include_deribit=True)
    streams, config_sha = load(root)
    dvol_s = next(s for s in streams if s.stream_id == "deribit_dvol_btc")
    slot = BASE_MS + 300_000 + 45_000
    calls = []

    def handler_terminal(request):
        calls.append(request)
        return httpx.Response(
            200,
            json={"jsonrpc": "2.0", "error": {"code": -32602, "message": "Invalid params"}},
        )

    with Storage(root) as store:
        with httpx.Client(transport=httpx.MockTransport(handler_terminal)) as http:
            with CaptureClient(store, config_sha, client=http, sleeper=lambda _: None, now_fn=lambda: slot + 50) as cap:
                ids = cap.capture_slot(dvol_s, slot)
        assert len(ids) == 1
        assert len(calls) == 1  # Non-retryable RPC error must not retry.
        row = store.db.execute(
            "SELECT capture_status, http_status, error_class, raw_payload_sha256 FROM captures WHERE capture_id=?",
            (ids[0],),
        ).fetchone()
        assert row["capture_status"] == "HTTP_ERROR"
        assert row["http_status"] == 200
        assert row["error_class"] == "JSONRPC_-32602"
        assert row["raw_payload_sha256"] is not None  # Raw response body preserved!


# 3. DVOL first-seen and candle revisions (cursor continuation change != revision; OHLC change == revision)
def test_03_dvol_first_seen_and_candle_revisions(tmp_path):
    root = tmp_path / "dvol_rev"
    activate(root, at_ms=BASE_MS, include_deribit=True)
    streams, config_sha = load(root)
    dvol_s = next(s for s in streams if s.stream_id == "deribit_dvol_btc")

    c_open = BASE_MS + 60_000  # 00:01:00Z, closes 00:01:59.999Z
    recv1 = BASE_MS + 300_000 + 45_100
    recv2 = BASE_MS + 600_000 + 45_100
    recv3 = BASE_MS + 900_000 + 45_100

    with Storage(root) as store:
        _save_raw_json(
            store, dvol_s, config_sha, BASE_MS + 345_000,
            {"jsonrpc": "2.0", "result": {"data": [[c_open, 75.0, 75.5, 74.9, 75.2]], "continuation": 111}},
            req_ms=recv1 - 50, recv_ms=recv1,
        )
        # Same OHLC with DIFFERENT continuation -> DUPLICATE_OBSERVATION, rev 0
        _save_raw_json(
            store, dvol_s, config_sha, BASE_MS + 645_000,
            {"jsonrpc": "2.0", "result": {"data": [[c_open, 75.0, 75.5, 74.9, 75.2]], "continuation": 222}},
            req_ms=recv2 - 50, recv_ms=recv2,
        )
        # Revised close 75.2 -> 75.8 -> PAYLOAD_REVISION, rev 1, same first_seen_at!
        _save_raw_json(
            store, dvol_s, config_sha, BASE_MS + 945_000,
            {"jsonrpc": "2.0", "result": {"data": [[c_open, 75.0, 75.8, 74.9, 75.8]], "continuation": None}},
            req_ms=recv3 - 50, recv_ms=recv3,
        )

    ds = build_dataset(root)
    recs = [r for r in ds.records if r.observation_key == f"deribit_dvol_btc:BTC:60:{c_open}"]
    assert len(recs) == 3
    assert recs[0].first_seen_at == recv1 and recs[0].revision_number == 0
    assert recs[1].first_seen_at == recv1 and recs[1].revision_number == 0 and "DUPLICATE_OBSERVATION" in recs[1].data_quality_flags
    assert recs[2].first_seen_at == recv1 and recs[2].revision_number == 1 and "PAYLOAD_REVISION" in recs[2].data_quality_flags
    assert compute_features_as_of(ds, recv2).features["dvol_level"].value == pytest.approx(75.2)
    assert compute_features_as_of(ds, recv3).features["dvol_level"].value == pytest.approx(75.8)


# 4. In-progress DVOL candle exclusion
def test_04_in_progress_dvol_candle_excluded(tmp_path):
    root = tmp_path / "dvol_inprog"
    activate(root, at_ms=BASE_MS, include_deribit=True)
    streams, config_sha = load(root)
    dvol_s = next(s for s in streams if s.stream_id == "deribit_dvol_btc")

    req_ms = BASE_MS + 120_000 + 15_000  # 00:02:15Z
    recv_ms = req_ms + 80
    with Storage(root) as store:
        _save_raw_json(
            store, dvol_s, config_sha, BASE_MS + 120_000,
            {
                "jsonrpc": "2.0",
                "result": {
                    "data": [
                        [BASE_MS + 60_000, 70.0, 70.1, 69.9, 70.0],   # closes 00:01:59.999Z < req_ms (FINAL)
                        [BASE_MS + 120_000, 70.0, 72.0, 70.0, 72.0],  # closes 00:02:59.999Z >= req_ms (IN PROGRESS)
                    ],
                    "continuation": None,
                },
            },
            req_ms=req_ms, recv_ms=recv_ms,
        )

    ds = build_dataset(root)
    snap = compute_features_as_of(ds, recv_ms)
    assert snap.features["dvol_level"].value == pytest.approx(70.0)
    raw_all = ds.as_of(recv_ms, stream_id="deribit_dvol_btc", finalized_only=False)
    assert len(raw_all) == 2
    assert any("IN_PROGRESS_BAR" in r.data_quality_flags for r in raw_all)


# 5. Option expiry / strike / type parsing & malformed rejection
def test_05_option_instrument_parsing():
    p1 = parse_deribit_option_name("BTC-13DEC26-50000-C")
    assert p1 is not None
    assert p1["currency"] == "BTC"
    assert p1["strike"] == 50000.0
    assert p1["option_type"] == "C"
    assert p1["expiry_utc"] == "2026-12-13T08:00:00.000Z"

    p2 = parse_deribit_option_name("BTC-9DEC26-42500d5-P")
    assert p2 is not None and p2["strike"] == 42500.5 and p2["option_type"] == "P"

    for bad in ("BTC-PERPETUAL", "BTC-31FEB26-50000-C", "BTC-13DEC26-0-C", "BTC-13DEC26-50000-X", "BADFORMAT", None):
        assert parse_deribit_option_name(bad) is None


# 6. Missing or malformed mark_iv preserved raw but excluded from IV selection
def test_06_missing_or_malformed_mark_iv_preserved_and_rejected(tmp_path):
    root = tmp_path / "bad_iv"
    activate(root, at_ms=BASE_MS, include_deribit=True)
    streams, config_sha = load(root)
    opt_s = next(s for s in streams if s.stream_id == "deribit_opt_summary_btc")
    recv_ms = BASE_MS + 100_000

    with Storage(root) as store:
        _save_raw_json(
            store, opt_s, config_sha, BASE_MS + 100_000,
            {
                "jsonrpc": "2.0",
                "result": [
                    _opt_entry("BTC-13DEC26-50000-C", mark_iv=None, creation_ts=recv_ms - 500),
                    _opt_entry("BTC-13DEC26-50000-P", mark_iv=-10.0, creation_ts=recv_ms - 500),
                    _opt_entry("BTC-BAD-NAME", mark_iv=75.0, creation_ts=recv_ms - 500),
                ],
            },
            req_ms=recv_ms - 50, recv_ms=recv_ms,
        )

    ds = build_dataset(root)
    recs = ds.as_of(recv_ms, stream_id="deribit_opt_summary_btc")
    assert len(recs) == 3  # All raw records kept!
    assert any("MISSING_OR_INVALID_MARK_IV" in r.data_quality_flags for r in recs)
    assert any("MALFORMED_INSTRUMENT_ID" in r.data_quality_flags for r in recs)

    snap = compute_features_as_of(ds, recv_ms)
    assert snap.features["atm_iv_7d"].status == FEATURE_NOT_READY_COVERAGE_GAP
    assert snap.features["atm_iv_7d"].value is None


# 7. ATM selection, liquidity filtering, term spread, skew proxy, and lineage
def test_07_atm_selection_liquidity_rejection_skew_and_lineage(tmp_path):
    root = tmp_path / "atm_select"
    activate(root, at_ms=BASE_MS, include_deribit=True)
    streams, config_sha = load(root)
    opt_s = next(s for s in streams if s.stream_id == "deribit_opt_summary_btc")
    recv_ms = BASE_MS + 100_000  # 2026-12-06T00:01:40Z -> 13DEC26 = 7.33d, 5JAN27 = 30.33d

    items = [
        # Illiquid / invalid quotes at exact 50000 strike (MUST be rejected!)
        _opt_entry("BTC-13DEC26-50000-C", mark_iv=99.0, bid=0.06, ask=0.05, oi=50.0, creation_ts=recv_ms - 500),  # crossed!
        _opt_entry("BTC-13DEC26-50000-P", mark_iv=99.0, bid=0.01, ask=0.05, oi=50.0, creation_ts=recv_ms - 500),  # wide spread!
        # Valid liquid ATM pair at 51000 (~+2% log moneyness) for 7d expiry
        _opt_entry("BTC-13DEC26-51000-C", mark_iv=64.0, bid=0.050, ask=0.052, oi=20.0, creation_ts=recv_ms - 500),
        _opt_entry("BTC-13DEC26-51000-P", mark_iv=66.0, bid=0.050, ask=0.052, oi=20.0, creation_ts=recv_ms - 500),
        # Comparable liquid OTM Put (46000, lm=-0.083) & OTM Call (54000, lm=+0.077) in SAME 7d expiry
        _opt_entry("BTC-13DEC26-46000-P", mark_iv=72.0, bid=0.020, ask=0.021, oi=15.0, creation_ts=recv_ms - 500),
        _opt_entry("BTC-13DEC26-54000-C", mark_iv=61.0, bid=0.020, ask=0.021, oi=15.0, creation_ts=recv_ms - 500),
        # Valid liquid ATM pair for 30d expiry (5JAN27 = 30.33d)
        _opt_entry("BTC-5JAN27-50000-C", mark_iv=70.0, bid=0.080, ask=0.082, oi=40.0, creation_ts=recv_ms - 500),
        _opt_entry("BTC-5JAN27-50000-P", mark_iv=72.0, bid=0.080, ask=0.082, oi=40.0, creation_ts=recv_ms - 500),
        # Stale quote (>10m old) at 30d 50000? Not needed; add zero-OI rejected option
        _opt_entry("BTC-5JAN27-49000-C", mark_iv=99.0, bid=0.080, ask=0.082, oi=0.0, creation_ts=recv_ms - 500),
        # Freshness cannot be established without creation_timestamp; reject even if otherwise liquid.
        _opt_entry("BTC-13DEC26-50500-C", mark_iv=10.0, bid=0.050, ask=0.052, oi=100.0, creation_ts=None),
        _opt_entry("BTC-13DEC26-50500-P", mark_iv=10.0, bid=0.050, ask=0.052, oi=100.0, creation_ts=recv_ms + 1),
    ]
    with Storage(root) as store:
        _save_raw_json(store, opt_s, config_sha, BASE_MS + 100_000, {"jsonrpc": "2.0", "result": items}, req_ms=recv_ms - 50, recv_ms=recv_ms)

    ds = build_dataset(root)
    snap = compute_features_as_of(ds, recv_ms)
    assert snap.features["atm_iv_7d"].status == FEATURE_READY
    assert snap.features["atm_iv_7d"].value == pytest.approx(65.0)
    assert snap.features["atm_iv_7d"].lineage == ("BTC-13DEC26-51000-C", "BTC-13DEC26-51000-P")

    assert snap.features["atm_iv_30d"].status == FEATURE_READY
    assert snap.features["atm_iv_30d"].value == pytest.approx(71.0)
    assert snap.features["atm_iv_30d"].lineage == ("BTC-5JAN27-50000-C", "BTC-5JAN27-50000-P")

    assert snap.features["iv_term_spread_30d_7d"].status == FEATURE_READY
    assert snap.features["iv_term_spread_30d_7d"].value == pytest.approx(6.0)

    assert snap.features["iv_skew_proxy"].status == FEATURE_READY
    assert snap.features["iv_skew_proxy"].value == pytest.approx(11.0)  # 72.0 - 61.0
    assert snap.features["iv_skew_proxy"].lineage == ("BTC-13DEC26-46000-P", "BTC-13DEC26-54000-C")


# 8 & 9. Mixed-source as-of join without lookahead + IV pct->dec & 365d annualization contract
def test_08_09_mixed_source_as_of_and_variance_spread_annualization(tmp_path):
    root = tmp_path / "mixed_vrp"
    activate(root, at_ms=BASE_MS, include_deribit=True)
    streams, config_sha = load(root)
    perp_s = next(s for s in streams if s.stream_id == "um_kline_5m")
    dvol_s = next(s for s in streams if s.stream_id == "deribit_dvol_btc")
    opt_s = next(s for s in streams if s.stream_id == "deribit_opt_summary_btc")

    # 289 contiguous finalized 5m perp bars ending at BASE_MS + DAY_MS - 1 -> exact perp_rv_1d
    bars = [_make_kline(BASE_MS + (i - 1) * FIVE_MIN_MS, 50_000.0 * (math.exp(0.001) ** i)) for i in range(289)]
    t_perp_obs = BASE_MS + DAY_MS + 75_000
    t_dvol_obs = BASE_MS + DAY_MS + 100_000  # DVOL arrives 25s AFTER perp klines
    t_opt_obs = BASE_MS + DAY_MS + 200_000   # Options arrive later (with earlier creation_timestamp!)

    # 61 contiguous 1m DVOL bars for dvol_change_1h
    dvol_data = [[t_dvol_obs - (62 - i) * ONE_MIN_MS, 80.0 + 0.1 * i, 80.0 + 0.1 * i, 80.0 + 0.1 * i, 80.0 + 0.1 * i] for i in range(61)]
    # Last finalized candle close is 80.0 + 6.0 = 86.0; 1h earlier is 80.0 -> change_1h = +6.0

    with Storage(root) as store:
        _save_raw_json(store, perp_s, config_sha, t_perp_obs, bars, req_ms=t_perp_obs - 50, recv_ms=t_perp_obs)
        _save_raw_json(
            store, dvol_s, config_sha, t_dvol_obs,
            {"jsonrpc": "2.0", "result": {"data": dvol_data, "continuation": None}},
            req_ms=t_dvol_obs - 50, recv_ms=t_dvol_obs,
        )
        # Option snapshot has creation_timestamp BEFORE t_dvol_obs, but observed_at = t_opt_obs!
        _save_raw_json(
            store, opt_s, config_sha, t_opt_obs,
            {"jsonrpc": "2.0", "result": [_opt_entry("BTC-14DEC26-50000-C", mark_iv=75.0, creation_ts=t_dvol_obs - 10_000)]},
            req_ms=t_opt_obs - 50, recv_ms=t_opt_obs,
        )

    ds = build_dataset(root)
    # At t_perp_obs (before DVOL observed): perp_rv_1d READY, dvol_level & variance spread NOT_READY!
    snap_early = compute_features_as_of(ds, t_perp_obs)
    assert snap_early.features["perp_rv_1d"].status == FEATURE_READY
    assert snap_early.features["dvol_level"].status == FEATURE_NOT_READY_INSUFFICIENT_HISTORY
    assert snap_early.features["iv2_minus_lagged_rv_1d"].status == FEATURE_NOT_READY_INSUFFICIENT_HISTORY

    # At t_dvol_obs (after DVOL observed, BEFORE options observed):
    # Options MUST still be invisible despite creation_timestamp < t_dvol_obs!
    snap_mid = compute_features_as_of(ds, t_dvol_obs)
    assert snap_mid.features["atm_iv_7d"].status == FEATURE_NOT_READY_INSUFFICIENT_HISTORY
    assert snap_mid.features["dvol_level"].value == pytest.approx(86.0)
    assert snap_mid.features["dvol_change_1h"].value == pytest.approx(6.0)
    assert snap_mid.features["dvol_change_1d"].status == FEATURE_NOT_READY_INSUFFICIENT_HISTORY

    expected_rv_1d = 288 * (0.001 ** 2)
    expected_spread = (86.0 / 100.0) ** 2 - (expected_rv_1d * 365.0)
    vs = snap_mid.features["iv2_minus_lagged_rv_1d"]
    assert vs.status == FEATURE_READY
    assert vs.value == pytest.approx(expected_spread, rel=1e-5)
    assert "descriptive variance-spread proxy only" in vs.detail


# 10. Historical replay & BACKFILLED exclusion (never backdate availability to candle timestamp)
def test_10_historical_dvol_replay_and_backfill_exclusion(tmp_path):
    root = tmp_path / "dvol_bf"
    activate(root, at_ms=BASE_MS, include_deribit=True)
    streams, config_sha = load(root)
    dvol_s = next(s for s in streams if s.stream_id == "deribit_dvol_btc")

    # Backfilled 1,445 historical 1m candles + 1 native candle at BASE_MS + 5m
    bf_candles = [[BASE_MS - (1445 - i) * ONE_MIN_MS, 70.0, 70.0, 70.0, 70.0] for i in range(1445)]
    recv_native = BASE_MS + 345_000
    with Storage(root) as store:
        _save_raw_json(
            store, dvol_s, config_sha, BASE_MS - HOUR_MS,
            {"jsonrpc": "2.0", "result": {"data": bf_candles, "continuation": None}},
            req_ms=recv_native - 500, recv_ms=recv_native - 400, origin="BACKFILLED",
        )
        _save_raw_json(
            store, dvol_s, config_sha, recv_native,
            {"jsonrpc": "2.0", "result": {"data": [[BASE_MS + 60_000, 71.0, 71.0, 71.0, 71.0]], "continuation": None}},
            req_ms=recv_native - 50, recv_ms=recv_native, origin="NATIVE_REALTIME",
        )

    ds = build_dataset(root, include_backfilled=True)
    # Historical candle from BASE_MS + 60s MUST NOT be visible before recv_native!
    assert ds.as_of(recv_native - 1, stream_id="deribit_dvol_btc", native_only=True) == []
    # Backfilled 1,445 candles MUST NOT make dvol_change_1d READY!
    snap = compute_features_as_of(ds, recv_native)
    assert snap.features["dvol_level"].value == pytest.approx(71.0)
    assert snap.features["dvol_change_1d"].status == FEATURE_NOT_READY_INSUFFICIENT_HISTORY


# 11. Existing N1 9-stream root compatibility & N2 11-stream configuration immutability
def test_11_n1_and_n2_config_immutability(tmp_path):
    n1_root = tmp_path / "n1"
    activate(n1_root, at_ms=BASE_MS, include_deribit=False)
    n1_streams, _ = load(n1_root)
    assert len(n1_streams) == 9

    n2_root = tmp_path / "n2"
    activate(n2_root, at_ms=BASE_MS, include_deribit=True)
    n2_streams, _ = load(n2_root)
    assert len(n2_streams) == 11
    assert {"deribit_dvol_btc", "deribit_opt_summary_btc"} <= {s.stream_id for s in n2_streams}

    # Mutating N2 streams.json without migration must fail closed.
    cfg = json.loads((n2_root / "streams.json").read_text("utf-8"))
    cfg["streams"][-1]["cadence_s"] = 300
    (n2_root / "streams.json").write_text(json.dumps(cfg), encoding="utf-8")
    with pytest.raises(ValueError, match="migration"):
        load(n2_root)


# 12. Read-only Deribit allowlist & independent per-host cooldown
def test_12_deribit_allowlist_and_independent_host_cooldown(tmp_path):
    # Private/order Deribit endpoints must be rejected by Stream.validate().
    bad_priv = Stream(
        "bad_priv", "deribit", "https://www.deribit.com", "/api/v2/private/buy",
        {"instrument_name": "BTC-PERPETUAL"}, 300, 0, active_from_utc="2026-12-06T00:00:00Z",
    )
    with pytest.raises(ValueError, match="allowlist"):
        bad_priv.validate()

    mismatched_host = replace(
        bad_priv,
        stream_id="bad_pairing",
        path="/api/v2/public/get_volatility_index_data",
        source="binance_um",
    )
    with pytest.raises(ValueError, match="Source/host"):
        mismatched_host.validate()

    root = tmp_path / "cooldown"
    activate(root, at_ms=BASE_MS, include_deribit=True)
    streams, config_sha = load(root)
    dvol_s = next(s for s in streams if s.stream_id == "deribit_dvol_btc")
    oi_s = next(s for s in streams if s.stream_id == "um_oi_now")
    slot_d = BASE_MS + 345_000
    slot_b = BASE_MS + 308_000
    now_ms = BASE_MS + 346_000
    hosts_hit = []

    def handler(request):
        hosts_hit.append(request.url.host)
        if request.url.host == "www.deribit.com":
            return httpx.Response(429, content=b'{"error":"rate_limit"}', headers={"retry-after": "120"})
        return httpx.Response(200, json={"symbol": "BTCUSDT", "openInterest": "100.0", "time": now_ms})

    with Storage(root) as store:
        with httpx.Client(transport=httpx.MockTransport(handler)) as http:
            with CaptureClient(store, config_sha, client=http, sleeper=lambda _: None, now_fn=lambda: now_ms) as cap:
                cap.capture_slot(dvol_s, slot_d)
                # Deribit is now in cooldown (retry-after=120s > remaining budget), so second call skips!
                assert cap.capture_slot(dvol_s, slot_d) == []
                # Binance Futures host MUST remain unaffected by Deribit cooldown!
                b_ids = cap.capture_slot(oi_s, slot_b)
                assert len(b_ids) == 1

    assert hosts_hit == ["www.deribit.com", "fapi.binance.com"]
