"""P4 local, read-only HTTP adapter for the existing P2/P3 risk-report pipeline.

No trading, collector, archive substitution, HAR-RV or persistent position state.
Only the server clock defines CURRENT_REQUEST. See P4_LOCAL_RO_API_SPEC.md.
"""
from __future__ import annotations

import argparse
from dataclasses import fields
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
from pathlib import Path
import re
import socket
import sqlite3
import sys
import threading
from typing import Any, Callable
from urllib.parse import parse_qsl, urlsplit

from .native_pit_bars import load_native_pit_bars
from .p5_c2_archive_context import PinnedHistoricalCache
from .p2_contracts import (
    DecisionOrigin, MarketRiskBriefRequest, PositionRiskReviewRequest,
    StressGridRequest, resolve_code_version,
)
from .p2_engine import (
    build_market_risk_brief, build_objective_stress_grid,
    build_position_risk_review, load_shared_market_snapshot,
)
from .risk_contract import (
    CostAssumptions, HypotheticalPosition, InstrumentIdentity,
    KNOWN_VENUE_TYPES, format_utc_ms, parse_utc_iso_to_ms,
)
from .web_export import build_web_bundle, serialize_web_bundle


MAX_BODY = 16 * 1024
MAX_QUERY = 2048
MAX_AGE = 900
DEFAULT_ORIGINS = frozenset({"http://127.0.0.1:5173", "http://localhost:5173"})
HEALTH_INSTRUMENT = InstrumentIdentity("binance_um", "usd_m_perpetual", "BTCUSDT")
ROOT_PATH = "/api/v1"
PATH_METHODS = {
    ROOT_PATH + "/health": "GET",
    ROOT_PATH + "/market-risk": "GET",
    ROOT_PATH + "/position-review": "POST",
}
_MARKET_KEYS = frozenset({"venue", "instrument_type", "symbol", "horizon", "max_age_seconds"})
_POSITION_KEYS = frozenset(f.name for f in fields(HypotheticalPosition))
_COST_KEYS = frozenset(f.name for f in fields(CostAssumptions))
_POST_KEYS = _MARKET_KEYS | frozenset({"decision_origin", "position", "cost_assumptions"})


class APIError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code


def _pairs_unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise APIError(400, "DUPLICATE_FIELD")
        result[key] = value
    return result


def _reject_nonstandard_number(value: str) -> Any:
    raise APIError(400, "MALFORMED_JSON")


def _validate_numbers(value: Any) -> None:
    if isinstance(value, dict):
        for v in value.values():
            _validate_numbers(v)
    elif isinstance(value, list):
        for v in value:
            _validate_numbers(v)
    elif isinstance(value, float) and not math.isfinite(value):
        raise APIError(422, "INVALID_INPUT")


def _strict_dataclass_data(value: Any, allowed: frozenset[str], required: frozenset[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise APIError(422, "INVALID_INPUT")
    if not required <= value.keys() or value.keys() - allowed:
        raise APIError(422, "INVALID_INPUT")
    text_fields = frozenset({
        "side", "margin_model", "collateral_currency", "mark_price_convention",
    })
    for key, item in value.items():
        if key in text_fields:
            if item is not None and not isinstance(item, str):
                raise APIError(422, "INVALID_INPUT")
        elif item is not None:
            if isinstance(item, bool) or not isinstance(item, (int, float)) or not math.isfinite(item):
                raise APIError(422, "INVALID_INPUT")
    return value


def _age(value: Any) -> int:
    if isinstance(value, bool):
        raise APIError(422, "INVALID_INPUT")
    if isinstance(value, str):
        if not re.fullmatch(r"-?[0-9]+", value):
            raise APIError(400, "MALFORMED_QUERY")
        n = int(value)
    elif type(value) is int:
        n = value
    else:
        raise APIError(422, "INVALID_INPUT")
    if not 1 <= n <= MAX_AGE:
        raise APIError(422, "INVALID_INPUT")
    return n


def _instrument(params: dict[str, Any]) -> tuple[InstrumentIdentity, str, int]:
    for key in ("venue", "instrument_type", "symbol", "horizon"):
        if not isinstance(params.get(key), str) or not params[key]:
            raise APIError(422, "INVALID_INPUT")
    if params["venue"] not in KNOWN_VENUE_TYPES:
        raise APIError(422, "INVALID_INPUT")
    try:
        instrument = InstrumentIdentity(
            params["venue"], params["instrument_type"], params["symbol"]
        )
    except ValueError as exc:
        raise APIError(422, "INVALID_INPUT") from exc
    if params["horizon"] not in {"4H", "24H", "72H"}:
        raise APIError(422, "INVALID_INPUT")
    return instrument, params["horizon"], _age(params.get("max_age_seconds", 900))


def _clock_ms(clock_fn: Callable[[], datetime]) -> int:
    at = clock_fn()
    if not isinstance(at, datetime) or at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("clock_fn must return an aware datetime")
    return int(at.timestamp() * 1000)


def _read_health(root: Path, at: str) -> dict[str, Any]:
    db_path = (root / "manifest.db").resolve()
    if not db_path.is_file():
        raise FileNotFoundError("Native-PIT manifest unavailable")
    # Explicit autocommit/manual SQL transaction works on Python 3.11+.
    options: dict[str, Any] = {"uri": True, "timeout": 2.0}
    if sys.version_info >= (3, 12):
        options["autocommit"] = True
    else:
        options["isolation_level"] = None
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", **options)
    try:
        conn.execute("PRAGMA busy_timeout=2000")
        conn.execute("PRAGMA query_only=ON")
        conn.execute("BEGIN DEFERRED")
        conn.execute("SELECT 1 FROM captures LIMIT 1").fetchone()
    finally:
        try:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
        finally:
            conn.close()

    bars = load_native_pit_bars(HEALTH_INSTRUMENT, root, at, lookback_days=2)
    last = bars.bars[-1] if bars is not None else None
    last_closed = format_utc_ms(last.close_time_ms) if last is not None else None
    age = max(0, (parse_utc_iso_to_ms(at) - last.close_time_ms) / 1000) if last else None
    data_status = "MISSING" if last is None else ("FRESH" if age <= MAX_AGE else "STALE")
    return {
        "schema_version": "besttime-p4-health-v1",
        "service_status": "OK",
        "data_status": data_status,
        "instrument": {
            "venue": HEALTH_INSTRUMENT.venue,
            "instrument_type": HEALTH_INSTRUMENT.instrument_type,
            "symbol": HEALTH_INSTRUMENT.symbol,
        },
        "latest_capture_received_utc": bars.observed_at_utc if bars else None,
        "last_closed_bar_utc": last_closed,
        "bar_age_seconds": age,
        "max_age_seconds": MAX_AGE,
        "code_version": resolve_code_version(),
        "live_trading": "DISABLED",
        "har_rv_forward_access": "BLINDED_NO_OUTCOME_READ",
    }


def _report(root: Path, at: str, params: dict[str, Any], *, position: bool,
            historical_cache: PinnedHistoricalCache | None = None) -> str:
    instrument, horizon, max_age = _instrument(params)
    req = MarketRiskBriefRequest(
        instrument=instrument, as_of_utc=at, horizon=horizon,
        max_data_age_seconds=max_age, historical_replay_mode=False,
    )
    # Validate user position before querying potentially unavailable local data.
    entered_position = None
    costs = None
    if position:
        if params.get("decision_origin") not in {d.value for d in DecisionOrigin}:
            raise APIError(422, "INVALID_INPUT")
        position_params = _strict_dataclass_data(
            params.get("position"), _POSITION_KEYS, frozenset({"side", "entry_price"})
        )
        costs_data = params.get("cost_assumptions")
        try:
            if costs_data is not None:
                costs = CostAssumptions(**_strict_dataclass_data(
                    costs_data, _COST_KEYS, frozenset()
                ))
            entered_position = HypotheticalPosition(**position_params)
        except (TypeError, ValueError) as exc:
            raise APIError(422, "INVALID_INPUT") from exc

    try:
        snapshot = load_shared_market_snapshot(req, evidence_root=root)
    except (ValueError, TypeError) as exc:
        # Malformed/corrupt Native-PIT evidence is a source failure, not 422.
        raise APIError(503, "SOURCE_UNAVAILABLE") from exc
    brief = build_market_risk_brief(req, snapshot)
    stress = build_objective_stress_grid(
        StressGridRequest(
            snapshot_digest=snapshot.snapshot_digest, instrument=instrument,
            as_of_utc=snapshot.as_of_utc, horizon=horizon,
        ),
        snapshot, market_brief=brief,
    )
    review = None
    if position:
        assert entered_position is not None
        try:
            review_req = PositionRiskReviewRequest(
                snapshot_digest=snapshot.snapshot_digest, instrument=instrument,
                as_of_utc=snapshot.as_of_utc, horizon=horizon,
                position=entered_position, decision_origin=params["decision_origin"],
                cost_assumptions=costs,
            )
        except (TypeError, ValueError) as exc:
            raise APIError(422, "INVALID_INPUT") from exc
        review = build_position_risk_review(review_req, snapshot, market_brief=brief)
    bundle = build_web_bundle(brief, stress, review)
    # Additive opt-in: no field in the existing P2/P3 report is replaced.
    if historical_cache is not None:
        bundle["historical_context"] = historical_cache.context(
            request_as_of_ms=parse_utc_iso_to_ms(at),
            native_last_closed_utc=bundle["market_brief"]["snapshot_summary"].get("last_closed_bar_utc"),
            horizon=horizon,
            instrument=(instrument.venue, instrument.instrument_type, instrument.symbol),
        )
    return serialize_web_bundle(bundle)


class LocalROHTTPServer(ThreadingHTTPServer):
    """Admission bounded *before* ThreadingMixIn spawns a worker."""
    request_queue_size = 8
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self, pit_root: Path, *, port: int = 8765,
        origins: frozenset[str] = DEFAULT_ORIGINS,
        clock_fn: Callable[[], datetime] | None = None,
        historical_archive_root: Path | None = None,
        har_rv_root: Path | None = None,
    ) -> None:
        self.pit_root = Path(pit_root).resolve()
        # Startup-only validation and cache generation, *never* request-path ZIP IO.
        self.historical_cache = (
            PinnedHistoricalCache(historical_archive_root, self.pit_root, har_rv_root=har_rv_root)
            if historical_archive_root is not None else None
        )
        self.origins = frozenset(origins)
        if any(not (x.startswith("http://localhost:") or
                    x.startswith("http://127.0.0.1:")) for x in self.origins):
            raise ValueError("Only exact local origins allowed")
        self.clock_fn = clock_fn or (lambda: datetime.now(timezone.utc))
        self._slots = threading.BoundedSemaphore(4)
        super().__init__(("127.0.0.1", port), LocalROHandler)

    @staticmethod
    def _reject_over_capacity(request: socket.socket) -> None:
        """Best-effort graceful 503 close without an unbounded accept-loop wait.

        On Windows, closing while request bytes remain unread can cause Winsock
        to send RST, losing the already-written 503. Half-close the send side
        and drain *only the immediately pending* request bytes within strict
        time and byte limits. This is not a promise to consume hostile/slow
        uploads or to deliver a response after a TCP backlog overflow.
        """
        try:
            request.settimeout(0.25)
            request.sendall(
                b"HTTP/1.1 503 Service Unavailable\r\n"
                b"Content-Length: 0\r\nRetry-After: 1\r\n"
                b"Cache-Control: no-store\r\nConnection: close\r\n\r\n"
            )
            try:
                request.shutdown(socket.SHUT_WR)
            except OSError:
                pass
            # Keep rejected sockets off the worker pool. At most ~75ms
            # blocking in the accept thread; no unbounded drain of request
            # bodies or waiting for a peer's FIN (HTTP keep-alive clients).
            request.settimeout(0.075)
            remaining = 64 * 1024
            while remaining > 0:
                try:
                    part = request.recv(min(4096, remaining))
                except (socket.timeout, BlockingIOError):
                    break
                if not part:
                    break
                remaining -= len(part)
        except OSError:
            # Peers may close early. Rejection does not consume a worker slot.
            pass
        finally:
            request.close()

    def process_request(self, request: socket.socket, client_address: Any) -> None:
        if not self._slots.acquire(blocking=False):
            self._reject_over_capacity(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            # Caller owns the permit if a worker could not start.
            self._slots.release()
            self.shutdown_request(request)
            raise

    def process_request_thread(self, request: socket.socket, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


class LocalROHandler(BaseHTTPRequestHandler):
    server: LocalROHTTPServer
    protocol_version = "HTTP/1.1"

    def setup(self) -> None:
        super().setup()
        self.connection.settimeout(5.0)

    def log_message(self, *_args: Any) -> None:
        # Avoid logging URL query, browser position, filesystem paths or payload.
        return

    def _send(self, code: int, body: str, *, origin: str | None = None,
              allow: str | None = None, retry: bool = False) -> None:
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Vary", "Origin")
        self.send_header("Connection", "close")
        if origin is not None and origin in self.server.origins:
            self.send_header("Access-Control-Allow-Origin", origin)
        if allow is not None:
            self.send_header("Allow", allow)
        if retry:
            self.send_header("Retry-After", "1")
        self.end_headers()
        self.wfile.write(data)
        self.close_connection = True

    def _fail(self, error: APIError, origin: str | None = None,
              *, allow: str | None = None) -> None:
        body = json.dumps({"error": {"code": error.code, "message": "Yêu cầu không thể xử lý."}},
                          ensure_ascii=False)
        self._send(error.status, body, origin=origin, allow=allow,
                   retry=error.status == 503)

    def _preflight(self) -> str | None:
        hosts = self.headers.get_all("Host") or []
        if len(hosts) != 1 or not hosts[0].strip():
            raise APIError(400, "MALFORMED_HOST")
        if any(c.isspace() or c in "/\\@" for c in hosts[0]):
            raise APIError(400, "MALFORMED_HOST")
        port = self.server.server_address[1]
        if hosts[0] not in {f"127.0.0.1:{port}", f"localhost:{port}"}:
            raise APIError(403, "FORBIDDEN_HOST")
        origins = self.headers.get_all("Origin") or []
        if len(origins) > 1:
            raise APIError(403, "FORBIDDEN_ORIGIN")
        origin = origins[0] if origins else None
        if origin is not None and origin not in self.server.origins:
            raise APIError(403, "FORBIDDEN_ORIGIN")
        if self.command == "POST" and origin is None:
            raise APIError(403, "FORBIDDEN_ORIGIN")
        return origin

    def _read_json(self) -> dict[str, Any]:
        if self.headers.get_all("Transfer-Encoding"):
            raise APIError(400, "AMBIGUOUS_FRAMING")
        lengths = self.headers.get_all("Content-Length") or []
        if not lengths:
            raise APIError(411, "LENGTH_REQUIRED")
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]+", lengths[0]) or len(lengths[0]) > 8:
            raise APIError(400, "AMBIGUOUS_FRAMING")
        length = int(lengths[0])
        if length > MAX_BODY:
            raise APIError(413, "PAYLOAD_TOO_LARGE")
        media = self.headers.get("Content-Type", "").lower().replace(" ", "")
        if media not in {"application/json", "application/json;charset=utf-8"}:
            raise APIError(415, "UNSUPPORTED_MEDIA_TYPE")
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise APIError(400, "MALFORMED_JSON")
        try:
            obj = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs_unique,
                             parse_constant=_reject_nonstandard_number)
        except (UnicodeError, ValueError, TypeError) as exc:
            raise APIError(400, "MALFORMED_JSON") from exc
        if not isinstance(obj, dict):
            raise APIError(400, "MALFORMED_JSON")
        _validate_numbers(obj)
        if set(obj) - _POST_KEYS:
            raise APIError(400, "UNKNOWN_PARAMETER")
        return obj

    def _query(self, query: str) -> dict[str, Any]:
        if len(query) > MAX_QUERY:
            raise APIError(400, "MALFORMED_QUERY")
        try:
            result = _pairs_unique(parse_qsl(query, keep_blank_values=True,
                                              strict_parsing=True, max_num_fields=20))
        except ValueError as exc:
            raise APIError(400, "MALFORMED_QUERY") from exc
        return result

    def _dispatch(self) -> None:
        origin: str | None = None
        try:
            # Capture once before any parsing, SQL or zstd work: CURRENT_REQUEST.
            at = format_utc_ms(_clock_ms(self.server.clock_fn))
            origin = self._preflight()
            if len(self.path) > MAX_QUERY + 64:
                raise APIError(400, "MALFORMED_QUERY")
            route = urlsplit(self.path)
            if route.path not in PATH_METHODS:
                raise APIError(404, "NOT_FOUND")
            wanted = PATH_METHODS[route.path]
            if self.command == "OPTIONS":
                if origin is None or self.headers.get("Access-Control-Request-Method") != wanted:
                    raise APIError(403, "FORBIDDEN_ORIGIN")
                self.send_response(204)
                self.send_header("Content-Length", "0")
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Methods", wanted + ", OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Vary", "Origin")
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                return
            if self.command != wanted:
                raise APIError(405, "METHOD_NOT_ALLOWED")
            params = self._query(route.query)
            if wanted == "POST":
                if params:
                    raise APIError(400, "UNKNOWN_PARAMETER")
                params = self._read_json()
            elif route.path.endswith("/health") and params:
                raise APIError(400, "UNKNOWN_PARAMETER")
            elif set(params) - _MARKET_KEYS:
                raise APIError(400, "UNKNOWN_PARAMETER")
            if route.path.endswith("/health"):
                payload = json.dumps(_read_health(self.server.pit_root, at),
                                     ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n"
            else:
                if self.server.historical_cache is None:
                    # Preserve exact pre-P5-C2 calling contract for opt-out,
                    # including existing P4 monkeypatch/protocol consumers.
                    payload = _report(
                        self.server.pit_root, at, params, position=(wanted == "POST"),
                    )
                else:
                    payload = _report(
                        self.server.pit_root, at, params, position=(wanted == "POST"),
                        historical_cache=self.server.historical_cache,
                    )
            self._send(200, payload, origin=origin)
        except APIError as exc:
            allow = None
            if exc.status == 405:
                route = urlsplit(self.path).path
                allow = PATH_METHODS.get(route, "") + ", OPTIONS"
            self._fail(exc, origin, allow=allow)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            # Client disconnected or hit the finite socket timeout. No second
            # response must be attempted after a partial write.
            self.close_connection = True
        except (sqlite3.Error, OSError):
            self._fail(APIError(503, "SOURCE_UNAVAILABLE"), origin)
        except ValueError:
            self._fail(APIError(500, "INTERNAL_ERROR"), origin)
        except Exception:
            self._fail(APIError(500, "INTERNAL_ERROR"), origin)

    def do_GET(self) -> None:
        self._dispatch()

    def do_POST(self) -> None:
        self._dispatch()

    def do_OPTIONS(self) -> None:
        self._dispatch()

    def do_HEAD(self) -> None:
        self._dispatch()

    def do_PUT(self) -> None:
        self._dispatch()

    def do_DELETE(self) -> None:
        self._dispatch()

    def do_PATCH(self) -> None:
        self._dispatch()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Local-only P4 read-only risk API")
    parser.add_argument("--pit-root", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--historical-archive-root", type=Path, default=None,
                        help="Optional local 21-ZIP pinned Nov01-Dec20 archive tree; startup-only")
    parser.add_argument("--har-rv-root", type=Path, default=None,
                        help="Optional protected HAR-RV root exclusion check; never read")
    args = parser.parse_args(argv)
    if not 1 <= args.port <= 65535:
        parser.error("--port must be in 1..65535 (0 reserved for offline tests)")
    server = LocalROHTTPServer(
        args.pit_root, port=args.port,
        historical_archive_root=args.historical_archive_root,
        har_rv_root=args.har_rv_root,
    )
    try:
        print(f"Besttime P4 local read-only API: http://127.0.0.1:{server.server_address[1]}")
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
