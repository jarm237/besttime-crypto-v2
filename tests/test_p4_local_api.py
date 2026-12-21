"""P4: offline loopback HTTP protocol, governance, determinism and saturation tests."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
import http.client as http_client
import json
from pathlib import Path
import sqlite3
import socket
import threading
from urllib.parse import urlencode

import pytest

from pit_research import p4_local_api as api
from pit_research.p2_engine import build_shared_market_snapshot
from pit_research.risk_contract import format_utc_ms


FIXED = datetime(2026, 12, 20, 11, 0, tzinfo=timezone.utc)
MARKET = {
    "venue": "binance_um", "instrument_type": "usd_m_perpetual",
    "symbol": "BTCUSDT", "horizon": "24H",
}
POSITION = {
    **MARKET,
    "decision_origin": "HYPOTHETICAL_USER_PLAN",
    "position": {"side": "LONG", "entry_price": 60000, "quantity_base": 0.1},
}
ORIGIN = "http://127.0.0.1:5173"


@pytest.fixture
def server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Use deterministic P2 missing-data snapshots; never call an exchange or HAR-RV."""
    def snapshot(req: object, *, evidence_root: Path) -> object:
        assert evidence_root == tmp_path
        assert req.historical_replay_mode is False  # type: ignore[attr-defined]
        return build_shared_market_snapshot(req)  # type: ignore[arg-type]

    monkeypatch.setattr(api, "load_shared_market_snapshot", snapshot)
    service = api.LocalROHTTPServer(tmp_path, port=0, clock_fn=lambda: FIXED)
    thread = threading.Thread(target=service.serve_forever, daemon=True)
    thread.start()
    try:
        yield service
    finally:
        service.shutdown()
        service.server_close()
        thread.join(timeout=3)


def http(server: api.LocalROHTTPServer, method: str, path: str,
         *, data: object = None, headers: dict[str, str] | None = None):
    port = server.server_address[1]
    conn = http_client.HTTPConnection("127.0.0.1", port, timeout=7)
    h = {"Host": f"127.0.0.1:{port}", "Origin": ORIGIN}
    if headers:
        h.update(headers)
    payload = None if data is None else json.dumps(data).encode("utf-8")
    if payload is not None and "Content-Type" not in h:
        h["Content-Type"] = "application/json"
    conn.request(method, path, body=payload, headers=h)
    response = conn.getresponse()
    data_out = response.read()
    headers_out = dict(response.getheaders())
    status = response.status
    conn.close()
    return status, data_out, headers_out


def market_path(**kwargs: str) -> str:
    return "/api/v1/market-risk?" + urlencode({**MARKET, **kwargs})


def test_p4_02_05_missing_is_safe_valid_p3_bundle(server: api.LocalROHTTPServer):
    status, raw, hdr = http(server, "GET", market_path())
    assert status == 200
    assert hdr["Cache-Control"] == "no-store"
    assert raw.endswith(b"\n")
    result = json.loads(raw)
    assert result["bundle_schema_version"] == "besttime-p3-web-bundle-v1"
    assert result["as_of_utc"] == format_utc_ms(int(FIXED.timestamp() * 1000))
    assert result["live_trading"] == "DISABLED"
    assert result["opportunity_status"] == "NO_VALIDATED_OPPORTUNITY"
    assert result["display_state"] == "INSUFFICIENT_DATA"
    assert result["market_brief"]["snapshot_summary"]["reference_price"] is None
    assert result["position_review"] is None
    status2, raw2, _ = http(server, "GET", market_path(symbol="ETHUSDT"))
    assert status2 == 200
    assert json.loads(raw2)["instrument"]["symbol"] == "ETHUSDT"
    assert json.loads(raw2)["market_brief"]["snapshot_summary"]["reference_price"] is None


def test_p4_07_partial_position_200_without_inferred_costs(server: api.LocalROHTTPServer):
    status, raw, _ = http(server, "POST", "/api/v1/position-review", data=POSITION)
    assert status == 200
    result = json.loads(raw)
    assert result["position_review"] is not None
    assert result["market_brief"]["snapshot_digest"] == result["position_review"]["snapshot_digest"]
    assert result["position_review"]["decision_origin"] == "HYPOTHETICAL_USER_PLAN"
    assert result["live_trading"] == "DISABLED"


@pytest.mark.parametrize(("method", "path", "data", "status"), [
    ("GET", market_path(as_of_utc="2020-01-01T00:00:00Z"), None, 400),
    ("GET", market_path(max_age_seconds="abc"), None, 400),
    ("GET", market_path(max_age_seconds="901"), None, 422),
    ("GET", market_path(max_age_seconds="0"), None, 422),
    ("GET", market_path(horizon="1H"), None, 422),
    ("GET", market_path(venue="binance_spot"), None, 422),
    ("GET", market_path() + "&symbol=ETHUSDT", None, 400),
    ("GET", "/api/v1/health?as_of_utc=2025", None, 400),
    ("GET", "/api/v1/position-review", None, 405),
    ("GET", "/api/v1/no-such-route", None, 404),
    ("POST", "/api/v1/position-review", {**POSITION, "as_of_utc": "2020-01-01T00:00:00Z"}, 400),
    ("POST", "/api/v1/position-review", {**POSITION, "position": {"side": "WAIT", "entry_price": 1}}, 422),
    ("POST", "/api/v1/position-review", {**POSITION, "position": {"side": "LONG"}}, 422),
    ("POST", "/api/v1/position-review", {**POSITION, "position": {"side": "LONG", "entry_price": True}}, 422),
    ("POST", "/api/v1/position-review", {**POSITION, "position": {"side": "LONG", "entry_price": -1}}, 422),
    ("POST", "/api/v1/position-review", {**POSITION, "decision_origin": "BOT"}, 422),
])
def test_p4_08_15_protocol_validation(server, method, path, data, status):
    code, raw, headers = http(server, method, path, data=data)
    assert code == status
    assert json.loads(raw)["error"]["code"]
    assert headers["Cache-Control"] == "no-store"
    if status == 405:
        assert "POST" in headers["Allow"]


def test_p4_09_host_origin_and_transport(server):
    code, _, _ = http(server, "GET", market_path(), headers={"Origin": "https://evil.example"})
    assert code == 403
    code, _, _ = http(server, "GET", market_path(), headers={"Host": "evil.example"})
    assert code == 403
    code, _, _ = http(server, "POST", "/api/v1/position-review",
                      headers={"Content-Type": "text/plain"}, data=POSITION)
    assert code == 415
    code, _, _ = http(server, "POST", "/api/v1/position-review",
                      headers={"Content-Length": str(api.MAX_BODY + 1)}, data=POSITION)
    assert code == 413
    code, _, _ = http(server, "POST", "/api/v1/position-review",
                      headers={"Transfer-Encoding": "chunked"}, data=POSITION)
    assert code == 400


def test_p4_09_raw_http_framing(server):
    port = server.server_address[1]
    def raw_request(lines: bytes) -> tuple[int, dict[str, str]]:
        sock = socket.create_connection(("127.0.0.1", port), timeout=7)
        try:
            sock.sendall(lines)
            response = http_client.HTTPResponse(sock)
            response.begin()
            response.read()
            code = response.status
            headers = dict(response.getheaders())
        finally:
            sock.close()
        return code, headers

    prefix = (
        b"POST /api/v1/position-review HTTP/1.1\r\n"
        + f"Host: 127.0.0.1:{port}\r\nOrigin: {ORIGIN}\r\n".encode()
        + b"Content-Type: application/json\r\n"
    )
    assert raw_request(prefix + b"\r\n")[0] == 411
    assert raw_request(prefix + b"Content-Length: -1\r\n\r\n")[0] == 400
    assert raw_request(prefix + b"Content-Length: 2\r\nContent-Length: 2\r\n\r\n")[0] == 400
    assert raw_request(prefix + b"Transfer-Encoding: chunked\r\nContent-Length: 4\r\n\r\n")[0] == 400


def test_p4_10_16_17_current_request_and_raw_determinism(server, monkeypatch):
    first = http(server, "GET", market_path())
    second = http(server, "GET", market_path())
    assert first[0] == second[0] == 200
    assert first[1] == second[1]
    at1 = json.loads(first[1])
    server.clock_fn = lambda: FIXED + timedelta(seconds=1)
    third = http(server, "GET", market_path())
    assert third[0] == 200
    at2 = json.loads(third[1])
    assert at1["as_of_utc"] != at2["as_of_utc"]
    assert at1["snapshot_digest"] != at2["snapshot_digest"]
    assert at1["request_digests"]["market_brief"] != at2["request_digests"]["market_brief"]


def test_p4_01_12_health_readonly_missing_and_503(tmp_path):
    service = api.LocalROHTTPServer(tmp_path, port=0, clock_fn=lambda: FIXED)
    thread = threading.Thread(target=service.serve_forever, daemon=True)
    thread.start()
    try:
        assert http(service, "GET", "/api/v1/health")[0] == 503
        db = tmp_path / "manifest.db"
        con = sqlite3.connect(db)
        con.execute("""
            CREATE TABLE captures (
                capture_id TEXT, stream_id TEXT, source TEXT, endpoint TEXT,
                request_params_json TEXT, response_received_ms INTEGER,
                request_started_ms INTEGER, raw_blob_path TEXT,
                raw_payload_sha256 TEXT, schema_drift_detected INTEGER,
                capture_origin TEXT, capture_status TEXT
            )
        """)
        con.commit()
        con.close()
        before = db.read_bytes()
        status, raw, _ = http(service, "GET", "/api/v1/health")
        assert status == 200
        result = json.loads(raw)
        assert result["instrument"]["symbol"] == "BTCUSDT"
        assert result["data_status"] == "MISSING"
        assert result["live_trading"] == "DISABLED"
        assert db.read_bytes() == before
    finally:
        service.shutdown()
        service.server_close()
        thread.join(timeout=3)


def test_p4_13_prethread_saturation_and_release(server, monkeypatch):
    entered = threading.Event()
    finish = threading.Event()
    occupied = 0
    lock = threading.Lock()

    def blocking_report(root, at, params, *, position):
        nonlocal occupied
        with lock:
            occupied += 1
            if occupied == 4:
                entered.set()
        finish.wait(timeout=3)
        return "{}\n"

    monkeypatch.setattr(api, "_report", blocking_report)
    results: list[int] = []

    def worker():
        results.append(http(server, "GET", market_path())[0])

    clients = [threading.Thread(target=worker) for _ in range(4)]
    try:
        for client in clients:
            client.start()
        assert entered.wait(timeout=5)
        assert http(server, "GET", market_path())[0] == 503
    finally:
        finish.set()
        for client in clients:
            client.join(timeout=5)
    assert results == [200] * 4
    assert http(server, "GET", market_path())[0] == 200


def test_p4_14_no_forecast_root_cli_option():
    with pytest.raises(SystemExit):
        api.main(["--pit-root", "/tmp/unavailable", "--forecast-root", "/secrets"])

def _synthetic_native_series(last_open_ms: int, *, received_lag_ms: int = 1):
    from pit_research.risk_contract import InstrumentIdentity
    from pit_research.risk_geometry import BarSeries, FIVE_MIN_MS, OhlcBar
    instrument = InstrumentIdentity('binance_um', 'usd_m_perpetual', 'BTCUSDT')
    bars = tuple(
        OhlcBar(
            open_time_ms=last_open_ms - (19 - index) * FIVE_MIN_MS,
            close_time_ms=last_open_ms - (19 - index) * FIVE_MIN_MS + FIVE_MIN_MS - 1,
            open=60000.0, high=60100.0, low=59900.0, close=60000.0,
        )
        for index in range(20)
    )
    available = tuple(bar.close_time_ms + received_lag_ms for bar in bars)
    return BarSeries(
        instrument=instrument, bar_interval_ms=FIVE_MIN_MS, bars=bars,
        source_identity='native_pit_ro(synthetic/BTCUSDT)',
        data_provenance='NATIVE_PIT_OBSERVED',
        observed_at_utc=format_utc_ms(available[-1]),
        bar_available_at_ms=available,
    )


def test_p4_02_fresh_native_bar_anchors_stress(server, monkeypatch):
    from pit_research.risk_geometry import FIVE_MIN_MS
    at_ms = int(FIXED.timestamp() * 1000)
    last_open = (at_ms // FIVE_MIN_MS - 1) * FIVE_MIN_MS
    bars = _synthetic_native_series(last_open)
    monkeypatch.setattr(api, 'load_shared_market_snapshot',
                        lambda req, *, evidence_root: build_shared_market_snapshot(req, bar_series=bars))
    status, raw, _ = http(server, 'GET', market_path())
    assert status == 200
    report = json.loads(raw)
    summary = report['market_brief']['snapshot_summary']
    assert summary['freshness_status'] == 'FRESH'
    assert summary['reference_price'] == 60000.0
    assert summary['reference_price_provenance'] == 'NATIVE_PIT_LAST_CLOSED_BAR_CLOSE'
    assert report['stress_grid']['snapshot_digest'] == report['market_brief']['snapshot_digest']
    assert report['live_trading'] == 'DISABLED'


def test_p4_03_exact_900s_fresh_then_one_millisecond_stale(server, monkeypatch):
    from pit_research.risk_geometry import FIVE_MIN_MS
    at0 = datetime(2026, 12, 20, 10, 59, 59, 999000, tzinfo=timezone.utc)
    at0_ms = int(at0.timestamp() * 1000)
    last_open = (at0_ms // FIVE_MIN_MS - 3) * FIVE_MIN_MS
    series = _synthetic_native_series(last_open)
    monkeypatch.setattr(api, 'load_shared_market_snapshot',
                        lambda req, *, evidence_root: build_shared_market_snapshot(req, bar_series=series))
    server.clock_fn = lambda: at0
    fresh = json.loads(http(server, 'GET', market_path())[1])
    assert fresh['market_brief']['snapshot_summary']['freshness_status'] == 'FRESH'
    assert fresh['market_brief']['snapshot_summary']['reference_price'] == 60000.0
    server.clock_fn = lambda: at0 + timedelta(milliseconds=1)
    stale = json.loads(http(server, 'GET', market_path())[1])
    assert stale['market_brief']['snapshot_summary']['freshness_status'] == 'STALE'
    assert stale['market_brief']['snapshot_summary']['reference_price'] is None
    assert stale['display_state'] == 'STALE'


def test_p4_04_post_as_of_capture_is_not_a_price(server, monkeypatch):
    from pit_research.risk_geometry import FIVE_MIN_MS
    at_ms = int(FIXED.timestamp() * 1000)
    last_open = (at_ms // FIVE_MIN_MS - 1) * FIVE_MIN_MS
    series = _synthetic_native_series(last_open, received_lag_ms=20 * FIVE_MIN_MS)
    monkeypatch.setattr(api, 'load_shared_market_snapshot',
                        lambda req, *, evidence_root: build_shared_market_snapshot(req, bar_series=series))
    status, raw, _ = http(server, 'GET', market_path())
    assert status == 200
    report = json.loads(raw)
    assert report['market_brief']['snapshot_summary']['reference_price'] is None
    assert report['market_brief']['snapshot_summary']['freshness_status'] == 'STALE' or report['market_brief']['snapshot_summary']['freshness_status'] == 'MISSING'

def test_p4_13_windows_overload_503_graceful_close_no_rst(server):
    """Exercise unread GET/POST requests against a saturated accept loop.

    On Windows, closing the socket immediately after the 503 can produce
    WSAECONNABORTED/10053 rather than a readable HTTP response.
    """
    held = 0
    try:
        for _ in range(4):
            assert server._slots.acquire(blocking=False)
            held += 1

        def rejected_request(index: int, method: str) -> tuple[int, dict[str, str]]:
            if method == "POST":
                status, _, headers = http(
                    server, "POST", "/api/v1/position-review",
                    data={"unread_payload": "z" * (2048 + index)},
                )
            else:
                status, _, headers = http(server, "GET", market_path())
            return status, headers

        # Four worker slots are pre-occupied. Accept four further connections
        # simultaneously, without overflowing the OS backlog intentionally.
        for method in ("GET", "POST"):
            for _ in range(3):
                with ThreadPoolExecutor(max_workers=4) as pool:
                    results = list(pool.map(
                        lambda index: rejected_request(index, method), range(4)
                    ))
                assert all(status == 503 for status, _ in results)
                assert all(headers.get("Retry-After") == "1" for _, headers in results)
    finally:
        for _ in range(held):
            server._slots.release()

    status, _, _ = http(server, "GET", market_path())
    assert status == 200

def test_p4_position_complete_execution_costs_and_liquidation_contract(server):
    """P4 HTTP POST forwards every explicitly declared cost to existing P2."""
    data = {
        **POSITION,
        "position": {
            "side": "LONG", "entry_price": 60000,
            "quantity_base": 0.01, "stop_loss_price": 57000,
            "take_profit_price": 66000, "margin_model": "isolated",
            "collateral_amount": 150, "collateral_currency": "USDT",
            "maintenance_margin_rate": 0.004,
            "mark_price_convention": "USER_SUPPLIED_MARK_PRICE",
        },
        "cost_assumptions": {
            "entry_fee_rate": 0.0004,
            "sl_exit_fee_rate": 0.0004,
            "tp_exit_fee_rate": 0.0004,
            "entry_slippage_rate": 0.0002,
            "sl_exit_slippage_rate": 0.0003,
            "tp_exit_slippage_rate": 0.0003,
            "half_spread_rate": 0.0001,
            "liquidation_fee_rate": 0.0004,
        },
    }
    status, raw, _ = http(server, "POST", "/api/v1/position-review", data=data)
    assert status == 200
    bundle = json.loads(raw)
    result = bundle["position_review"]["position_risk_review_block"]["data"]
    burden = result["execution_cost_burden"]
    assert burden["cost_completeness"] == "COMPLETE_EXPLICIT_COSTS"
    assert burden["complete_cost_adjusted_status"] == "VALID"
    assert burden["declared_rates_bps"]["entry_fee_bps"] == 4.0
    assert burden["declared_rates_bps"]["sl_exit_slippage_bps"] == 3.0
    assert burden["declared_rates_bps"]["half_spread_bps"] == 1.0
    loss = result["modeled_loss_if_filled_at_sl"]
    assert loss["net_loss_complete_cost_adjusted_ex_funding"]["status"] == "VALID"
    assert result["liquidation_boundary"]["status"] == "VALID"
    assert bundle["live_trading"] == "DISABLED"
