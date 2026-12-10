"""Bounded public GET requests, preserving every attempt including network failures."""
from __future__ import annotations
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import random
import time
from typing import Any

import httpx

from .config import Stream, utc_ms
from .storage import Storage

RETRYABLE = frozenset({429, 500, 502, 503, 504})
DERIBIT_RETRYABLE_RPC_CODES = frozenset({10028, 10040, 11050, 13028})


def _retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except (ValueError, TypeError):
        try:
            return max(0.0, (parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds())
        except (TypeError, ValueError, OverflowError):
            return None


def _retry_deadline_ms(value: str | None, received_ms: int) -> int | None:
    """Resolve Retry-After to an absolute UTC deadline for restart recovery."""
    if not value:
        return None
    try:
        return received_ms + int(max(0.0, float(value)) * 1000)
    except (ValueError, TypeError):
        try:
            return int(parsedate_to_datetime(value).timestamp() * 1000)
        except (TypeError, ValueError, OverflowError):
            return None


class CaptureClient:
    def __init__(self, store: Storage, config_sha: str, client: httpx.Client | None = None,
                 sleeper=time.sleep, random_unit=random.random, now_fn=utc_ms):
        self.store = store
        self.config_sha = config_sha
        self.client = client or httpx.Client(follow_redirects=False, headers={"Accept-Encoding":"identity"})
        self.owned = client is None
        self.sleeper = sleeper
        self.random_unit = random_unit
        self.now_fn = now_fn
        self.cooldown_until_by_host: dict[str, int] = {}
        self._restore_cooldowns()

    def _restore_cooldowns(self) -> None:
        """Recover host-wide 418/429 Retry-After state after process restart."""
        now = self.now_fn()
        host_by_source = {
            "binance_um": "https://fapi.binance.com",
            "binance_spot": "https://api.binance.com",
            "deribit": "https://www.deribit.com",
        }
        query = """SELECT source,http_status,response_received_ms,response_headers_json
            FROM captures WHERE http_status IN (418,429)
              AND response_received_ms IS NOT NULL
            ORDER BY response_received_ms DESC"""
        for row in self.store.db.execute(query):
            host = host_by_source.get(row["source"])
            if host is None:
                continue
            try:
                headers = json.loads(row["response_headers_json"] or "{}")
            except (json.JSONDecodeError, TypeError):
                headers = {}
            deadline = _retry_deadline_ms(headers.get("retry-after"), row["response_received_ms"])
            if row["http_status"] == 418:
                deadline = max(deadline or 0, row["response_received_ms"] + 60 * 60 * 1000)
            if deadline is not None and deadline > now:
                self.cooldown_until_by_host[host] = max(
                    deadline, self.cooldown_until_by_host.get(host, 0)
                )

    def close(self):
        if self.owned:
            self.client.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def capture_slot(self, stream: Stream, slot_ms: int, *, origin_override: str | None = None,
                     allow_expired: bool = False, stop_requested=None) -> list[str]:
        stream.validate()
        now = self.now_fn()
        if now < stream.activation_ms and not allow_expired:
            return []
        if now > slot_ms + stream.grace_ms and not allow_expired:
            return []
        if self.store.ontime_success(stream, slot_ms):
            return []
        if now < self.cooldown_until_by_host.get(stream.host, 0):
            return []
        attempt = self.store.next_attempt(stream.stream_id, slot_ms)
        out = []
        req_params = stream.resolve_params(slot_ms)
        # Retry is bounded by max_attempts AND a single wall-clock retry budget.
        started_budget = time.monotonic()
        while attempt <= stream.max_attempts:
            if stop_requested is not None and stop_requested():
                break
            # If the caller began before expiration, a slow in-flight response is kept as late.
            started = self.now_fn()
            if not allow_expired and started > slot_ms + stream.grace_ms:
                break
            if time.monotonic() - started_budget > stream.retry_budget_s:
                break
            status = "NETWORK_ERROR"
            body = None
            parsed: Any = None
            headers = None
            http_status = None
            err = None
            rpc_error_code = None
            mono_start = time.monotonic()
            try:
                response = self.client.get(
                    stream.host + stream.path,
                    params=req_params,
                    timeout=httpx.Timeout(stream.timeout_s),
                    follow_redirects=False,
                )
                body = response.content  # client-decoded body, BEFORE JSON decoding
                http_status = response.status_code
                headers = dict(response.headers)
                if 200 <= response.status_code < 300:
                    try:
                        parsed = json.loads(body)
                        status = "SUCCESS"
                    except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
                        status = "DECODE_ERROR"
                        err = "JsonDecodeError"
                    if stream.stream_id == "um_clock" and status == "SUCCESS" and (
                            not isinstance(parsed, dict) or
                            type(parsed.get("serverTime")) is not int):
                        status = "DECODE_ERROR"
                        err = "MissingServerTime"
                    if stream.source == "deribit" and status == "SUCCESS":
                        if not isinstance(parsed, dict):
                            status = "DECODE_ERROR"
                            err = "ExpectedJsonRpcObject"
                        elif parsed.get("error") is not None:
                            err_obj = parsed["error"]
                            rpc_error_code = err_obj.get("code") if isinstance(err_obj, dict) else None
                            status = "HTTP_ERROR"
                            err = f"JSONRPC_{rpc_error_code}" if rpc_error_code is not None else "JSONRPC_ERROR"
                        elif "result" not in parsed:
                            status = "DECODE_ERROR"
                            err = "MissingJsonRpcResult"
                        elif stream.stream_id == "deribit_dvol_btc" and (
                            not isinstance(parsed["result"], dict)
                            or not isinstance(parsed["result"].get("data"), list)
                        ):
                            status = "DECODE_ERROR"
                            err = "MalformedDvolResult"
                        elif stream.stream_id == "deribit_opt_summary_btc" and not isinstance(parsed["result"], list):
                            status = "DECODE_ERROR"
                            err = "MalformedOptionSummaryResult"
                else:
                    status = "HTTP_ERROR"
                    err = f"HTTP_{response.status_code}"
            except httpx.TimeoutException as exc:
                status, err = "TIMEOUT", type(exc).__name__
            except httpx.RequestError as exc:
                status, err = "NETWORK_ERROR", type(exc).__name__
            received = self.now_fn()
            rtt = max(0.0, (time.monotonic() - mono_start) * 1000)
            origin = origin_override or (
                "NATIVE_REALTIME" if received <= slot_ms + stream.grace_ms else "NATIVE_LATE")
            ident = self.store.save(
                stream, self.config_sha, slot_ms, attempt, origin, status, body=body, parsed=parsed,
                request_started_ms=started, response_received_ms=received, rtt_ms=rtt,
                http_status=http_status, headers=headers, error_class=err, inserted_ms=received,
                request_params=req_params,
            )
            out.append(ident)
            if status == "SUCCESS":
                break
            if stop_requested is not None and stop_requested():
                break
            if http_status == 418:
                self.cooldown_until_by_host[stream.host] = max(received + 60*60*1000,
                    received + int((_retry_after((headers or {}).get("retry-after")) or 0)*1000))
                break
            retry = (
                status in ("TIMEOUT", "NETWORK_ERROR")
                or http_status in RETRYABLE
                or rpc_error_code in DERIBIT_RETRYABLE_RPC_CODES
            )
            if not retry or attempt >= stream.max_attempts:
                break
            elapsed = time.monotonic() - started_budget
            remaining = stream.retry_budget_s - elapsed
            if not allow_expired:
                remaining = min(remaining, (slot_ms + stream.grace_ms - received)/1000)
            pause = _retry_after((headers or {}).get("retry-after"))
            if pause is None:
                pause = min(4.0, (2 ** (attempt-1)) + self.random_unit())
            if pause >= remaining or remaining <= 0:
                if (http_status == 429 or rpc_error_code == 10028) and pause > 0:
                    self.cooldown_until_by_host[stream.host] = received + int(pause * 1000)
                break
            self.sleeper(pause)
            attempt += 1
        return out
