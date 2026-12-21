"""P4: offline loopback HTTP protocol, governance, determinism and saturation tests."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import http.client as http_client
import json
from pathlib import Path
import sqlite3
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
        conn = http_client.HTTPConnection("127.0.0.1", port, timeout=7)
        conn.connect()
        conn.sock.sendall(lines)
        response = conn.getresponse()
        response.read()
        code = response.status
        headers = dict(response.getheaders())
        conn.close()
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
