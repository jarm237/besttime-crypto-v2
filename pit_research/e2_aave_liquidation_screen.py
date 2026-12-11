"""Gate 2 (E2) — Aave V3 Ethereum Mainnet WETH Liquidation PIT Fail-Fast Study.

Implements E2A-E2E strictly within bounded RPC limits:
  - E2A: Fixed 60-day UTC window [2026-10-12T00:00:00Z, 2026-12-11T00:00:00Z).
  - E2B: Direct `LiquidationCall` log decoding from official Aave V3 Pool Proxy
         (`0x87870Bca3F3fD6335C3F4ce8392D69350B4fA4E2`), preserving chain/block/tx/log
         provenance, finality, `receiveAToken`, and debt asset category.
  - E2C: Causal ETHUSDT Spot 1m price study (lags 12s, 36s, 60s; enter at OPEN of first
         1m bar starting >= block_timestamp + lag; horizons 5m, 15m, 1h; independent
         non-overlapping 60m event clusters; matched same-UTC-time non-event controls).
         Explicitly labeled `PIT_RECONSTRUCTED_LATENCY_SCENARIO`.
  - E2D: Hard RPC limits (<= 120 requests total, <= 300s elapsed, <= 2 retries/chunk,
         adaptive chunk sizing, zero gap tolerance -> `BLOCKED_DATA` if incomplete).
  - E2E: Economic falsification with gross/net returns (10 bps & 22 bps RT), bootstrap
         95% CIs, MAE, stratification by `receiveAToken` and debt asset, and
         `gross_edge >= 2 * friction` prioritization heuristic.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import random
import statistics
import time
from typing import Any
import zipfile

import httpx

CHAIN_ID = 1
AAVE_V3_POOL = "0x87870bca3f3fd6335c3f4ce8392d69350b4fa4e2"
LIQUIDATION_CALL_TOPIC0 = "0xe413a321e8681d831f4dbccbca790d2952b56f977908e45be37335533e005286"
WETH_ADDRESS = "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2"

# Fixed E2A 60-day UTC window: [2026-10-12T00:00:00Z, 2026-12-11T00:00:00Z)
WINDOW_START_UTC = "2026-10-12T00:00:00Z"
WINDOW_END_UTC = "2026-12-11T00:00:00Z"
WINDOW_START_TS = int(datetime(2026, 10, 12, 0, 0, 0, tzinfo=timezone.utc).timestamp())
WINDOW_END_TS = int(datetime(2026, 12, 11, 0, 0, 0, tzinfo=timezone.utc).timestamp())

OBSERVATION_LAGS_S = (12, 36, 60)
HORIZONS_MIN = (5, 15, 60)
CLUSTER_GAP_S = 3600  # 60m non-overlapping independent clusters (matches max 1h horizon)

FRICTION_VIP_BPS = 10.0     # Optimistic low-fee RT (5 bps each way)
FRICTION_RETAIL_BPS = 22.0  # Standard Binance Spot taker 20 bps RT + 2 bps slippage

KNOWN_TOKENS: dict[str, tuple[str, int, str]] = {
    "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2": ("WETH", 18, "ETH_CORRELATED"),
    "0x7f39c581f595b53c5cb19bd0b3f8da6c935e2ca0": ("wstETH", 18, "ETH_CORRELATED"),
    "0xcd5fe23c85820f7b72d0926fc9b05b43e359b7ee": ("weETH", 18, "ETH_CORRELATED"),
    "0xbe9895146f7af43049ca1c1ae358b0541ea49704": ("cbETH", 18, "ETH_CORRELATED"),
    "0xae78736cd615f374d3085123a210448e74fc6393": ("rETH", 18, "ETH_CORRELATED"),
    "0xf1c9acdc66974dfb6decb12aa385b9cd01190e38": ("osETH", 18, "ETH_CORRELATED"),
    "0x2260fac5e5542a773aa44fbcfedf7c193bc2c599": ("WBTC", 8, "BTC_CORRELATED"),
    "0xcbb7c0000ab88b473b1f5afd9ef808440eed33bf": ("cbBTC", 8, "BTC_CORRELATED"),
    "0x18084fba666a33d37592fa2633fd49a74dd93a88": ("tBTC", 18, "BTC_CORRELATED"),
    "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48": ("USDC", 6, "STABLECOIN"),
    "0xdac17f958d2ee523a2206206994597c13d831ec7": ("USDT", 6, "STABLECOIN"),
    "0x6b175474e89094c44da98b954eedeac495271d0f": ("DAI", 18, "STABLECOIN"),
    "0x40d16fc0246ad3160ccc09b8d0d3a2cd28ae6c2f": ("GHO", 18, "STABLECOIN"),
    "0x4c9edd5852cd905f086c759e8383e09bff1e68b3": ("USDe", 18, "STABLECOIN"),
    "0x9d39a5de30e57443bff2a8307a4256c8797a3497": ("sUSDe", 18, "STABLECOIN"),
    "0x6c3ea9036406852006290770bedfcaba0e23a0e8": ("PYUSD", 6, "STABLECOIN"),
    "0x5f98805a4e8be255a32880fdec7f6728c6568ba0": ("LUSD", 18, "STABLECOIN"),
    "0x8292bb45bf1ee4d140127049757c2e0ff06317ed": ("RLUSD", 18, "STABLECOIN"),
    "0xdc035d45d973e3ec169d2276ddab16f1e407384f": ("USDS", 18, "STABLECOIN"),
    "0xf939e0a03fb07f59a73314e73794be0e57ac1b4e": ("crvUSD", 18, "STABLECOIN"),
    "0x83f20f44975d03b1b09e64809b757c47f942beea": ("sDAI", 18, "STABLECOIN"),
    "0x514910771af9ca656af840dff83e8264ecf986ca": ("LINK", 18, "OTHER_TOKEN"),
    "0x7fc66500c84a76ad7e9c93437bfc5ac33e2ddae9": ("AAVE", 18, "OTHER_TOKEN"),
}


def decode_address_topic(topic_hex: str) -> str:
    clean = topic_hex.lower().removeprefix("0x")
    if len(clean) != 64:
        raise ValueError(f"Expected 32-byte topic, got {len(clean)} hex chars")
    return "0x" + clean[-40:]


def decode_liquidation_call_log(
    log: dict[str, Any],
    *,
    finalized_block: int | None = None,
) -> dict[str, Any]:
    """Decode raw Ethereum `LiquidationCall` log strictly according to Aave V3 ABI."""
    topics = log.get("topics") or []
    if len(topics) != 4 or topics[0].lower() != LIQUIDATION_CALL_TOPIC0:
        raise ValueError("Log does not match Aave V3 LiquidationCall topic signature")
    data_hex = str(log.get("data", "")).lower().removeprefix("0x")
    if len(data_hex) != 256:
        raise ValueError(f"Expected 4x32-byte LiquidationCall data, got {len(data_hex)} hex chars")

    collateral = decode_address_topic(topics[1])
    debt = decode_address_topic(topics[2])
    user = decode_address_topic(topics[3])
    debt_to_cover = int(data_hex[0:64], 16)
    liq_collateral = int(data_hex[64:128], 16)
    liquidator = "0x" + data_hex[128:192][-40:]
    receive_a_token = bool(int(data_hex[192:256], 16))

    block_num = int(log["blockNumber"], 16)
    block_ts = int(log["blockTimestamp"], 16) if log.get("blockTimestamp") is not None else None
    removed = bool(log.get("removed", False))

    col_sym, col_dec, col_cat = KNOWN_TOKENS.get(collateral, (f"UNK_{collateral[:8]}", 18, "OTHER_TOKEN"))
    debt_sym, debt_dec, debt_cat = KNOWN_TOKENS.get(debt, (f"UNK_{debt[:8]}", 18, "OTHER_TOKEN"))

    if removed:
        finality = "REMOVED_NON_CANONICAL"
    elif finalized_block is not None and block_num <= finalized_block:
        finality = "FINALIZED"
    else:
        finality = "UNFINALIZED_OR_UNKNOWN"

    return {
        "chain_id": CHAIN_ID,
        "pool_address": str(log.get("address", "")).lower(),
        "block_number": block_num,
        "block_hash": str(log["blockHash"]).lower(),
        "block_timestamp": block_ts,
        "block_utc": datetime.fromtimestamp(block_ts, tz=timezone.utc).isoformat().replace("+00:00", "Z") if block_ts is not None else None,
        "tx_hash": str(log["transactionHash"]).lower(),
        "log_index": int(log["logIndex"], 16),
        "collateral_asset": collateral,
        "collateral_symbol": col_sym,
        "collateral_amount": liq_collateral / (10 ** col_dec),
        "collateral_amount_raw": str(liq_collateral),
        "debt_asset": debt,
        "debt_symbol": debt_sym,
        "debt_category": debt_cat,
        "debt_to_cover": debt_to_cover / (10 ** debt_dec),
        "debt_to_cover_raw": str(debt_to_cover),
        "user": user,
        "liquidator": liquidator,
        "receive_a_token": receive_a_token,
        "removed": removed,
        "finality_status": finality,
    }


def causal_entry_bar_open_s(block_timestamp_s: int, lag_s: int) -> int:
    """First 1m bar open timestamp >= block_timestamp + lag (zero lookahead)."""
    if lag_s < 0:
        raise ValueError("Observation lag must be nonnegative")
    t_obs = block_timestamp_s + lag_s
    return ((t_obs + 59) // 60) * 60


class BoundedEthRpcClient:
    """Enforces E2D hard limits: <=120 requests, <=300s elapsed, <=2 retries/chunk."""

    def __init__(
        self,
        rpc_urls: tuple[str, ...] = (
            "https://rpc.mevblocker.io",
            "https://mainnet.gateway.tenderly.co",
        ),
        *,
        max_requests: int = 120,
        max_elapsed_s: float = 300.0,
        timeout_s: float = 15.0,
    ):
        self.rpc_urls = rpc_urls
        self.max_requests = max_requests
        self.max_elapsed_s = max_elapsed_s
        self.timeout_s = timeout_s
        self.started_mono = time.monotonic()
        self.requests_used = 0
        self.errors: list[dict[str, Any]] = []
        self._client = httpx.Client(timeout=timeout_s)
        self._url_idx = 0

    def close(self) -> None:
        self._client.close()

    def _check_budget(self) -> None:
        if self.requests_used >= self.max_requests:
            raise RuntimeError(f"E2D RPC request budget exhausted ({self.requests_used}/{self.max_requests})")
        if time.monotonic() - self.started_mono >= self.max_elapsed_s:
            raise RuntimeError(f"E2D RPC time budget exhausted ({self.max_elapsed_s}s)")

    def call(self, method: str, params: list[Any], *, max_retries: int = 2) -> Any:
        last_err: str | None = None
        for attempt in range(max_retries + 1):
            self._check_budget()
            url = self.rpc_urls[(self._url_idx + attempt) % len(self.rpc_urls)]
            self.requests_used += 1
            try:
                r = self._client.post(
                    url,
                    json={"jsonrpc": "2.0", "id": self.requests_used, "method": method, "params": params},
                )
                j = r.json()
                if "result" in j and j["result"] is not None:
                    self._url_idx = (self._url_idx + attempt) % len(self.rpc_urls)
                    return j["result"]
                last_err = f"{url} HTTP {r.status_code}: {j.get('error') or j}"
                self.errors.append({"req": self.requests_used, "method": method, "url": url, "error": last_err[:200]})
            except Exception as exc:
                last_err = f"{url} {type(exc).__name__}: {exc}"
                self.errors.append({"req": self.requests_used, "method": method, "url": url, "error": last_err[:200]})
        raise RuntimeError(f"RPC {method} failed after {max_retries + 1} attempts: {last_err}")

    def get_block_ts(self, block_num: int | str) -> tuple[int, int]:
        tag = block_num if isinstance(block_num, str) else hex(block_num)
        res = self.call("eth_getBlockByNumber", [tag, False], max_retries=2)
        return int(res["number"], 16), int(res["timestamp"], 16)

    def find_first_block_at_or_after(self, target_ts: int, ref_block: int, ref_ts: int) -> tuple[int, int]:
        """Exact boundary block `b` where ts(b-1) < target_ts <= ts(b) in ~4-7 calls."""
        # Estimate initial bracket tightly using PoS 12s slot timing
        est = ref_block - int((ref_ts - target_ts) / 12.0)
        b_est, t_est = self.get_block_ts(est)
        if t_est >= target_ts:
            hi, hi_ts = b_est, t_est
            step = max(20, int((t_est - target_ts) / 12.0) + 50)
            lo, lo_ts = self.get_block_ts(hi - step)
            while lo_ts >= target_ts:
                hi, hi_ts = lo, lo_ts
                step *= 2
                lo, lo_ts = self.get_block_ts(hi - step)
        else:
            lo, lo_ts = b_est, t_est
            step = max(20, int((target_ts - t_est) / 12.0) + 50)
            hi, hi_ts = self.get_block_ts(lo + step)
            while hi_ts < target_ts:
                lo, lo_ts = hi, hi_ts
                step *= 2
                hi, hi_ts = self.get_block_ts(lo + step)

        # Narrow bracket with secant-guided binary search
        while hi - lo > 1:
            if hi_ts > lo_ts:
                frac = (target_ts - lo_ts) / (hi_ts - lo_ts)
                mid = lo + max(1, min(hi - lo - 1, int(round(frac * (hi - lo)))))
            else:
                mid = (lo + hi) // 2
            mb, mt = self.get_block_ts(mid)
            if mt >= target_ts:
                hi, hi_ts = mb, mt
            else:
                lo, lo_ts = mb, mt
        return hi, hi_ts


def fetch_aave_v3_60d_logs(cache_dir: Path) -> dict[str, Any]:
    """Fetch complete contiguous 60-day Aave V3 LiquidationCall logs within E2D budget."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    raw_jsonl = cache_dir / "aave_v3_liquidation_calls_raw.jsonl"
    meta_path = cache_dir / "aave_v3_rpc_fetch_meta.json"

    if raw_jsonl.is_file() and meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if (
            meta.get("contiguous_window") == "COMPLETE"
            and meta.get("window_start_ts") == WINDOW_START_TS
            and meta.get("window_end_ts") == WINDOW_END_TS
        ):
            events = [json.loads(ln) for ln in raw_jsonl.read_text(encoding="utf-8").splitlines() if ln.strip()]
            return {"meta": meta, "events": events, "from_cache": True}

    rpc = BoundedEthRpcClient(max_requests=120, max_elapsed_s=300.0)
    missing_ranges: list[tuple[int, int]] = []
    events: list[dict[str, Any]] = []
    start_block = end_block = finalized_block = None
    start_block_ts = end_block_ts = None

    try:
        latest_block, latest_ts = rpc.get_block_ts("latest")
        finalized_block, _ = rpc.get_block_ts("finalized")
        start_block, start_block_ts = rpc.find_first_block_at_or_after(WINDOW_START_TS, latest_block, latest_ts)
        end_excl_block, end_excl_ts = rpc.find_first_block_at_or_after(WINDOW_END_TS, latest_block, latest_ts)
        end_block = end_excl_block - 1
        _, end_block_ts = rpc.get_block_ts(end_block)

        # Adaptive chunk fetching across [start_block, end_block]
        chunk_size = 10_000
        cur = start_block
        seen_keys: set[tuple[str, int]] = set()
        chunks_completed = 0

        while cur <= end_block:
            to_b = min(end_block, cur + chunk_size - 1)
            try:
                logs = rpc.call(
                    "eth_getLogs",
                    [{
                        "address": AAVE_V3_POOL,
                        "topics": [LIQUIDATION_CALL_TOPIC0],
                        "fromBlock": hex(cur),
                        "toBlock": hex(to_b),
                    }],
                    max_retries=2,
                )
                for lg in logs:
                    ev = decode_liquidation_call_log(lg, finalized_block=finalized_block)
                    key = (ev["tx_hash"], ev["log_index"])
                    if key not in seen_keys:
                        seen_keys.add(key)
                        events.append(ev)
                cur = to_b + 1
                chunks_completed += 1
            except Exception as exc:
                # If chunk failed and chunk_size > 2000, adaptively halve within budget
                if chunk_size > 2500 and rpc.requests_used < rpc.max_requests - 2:
                    chunk_size = chunk_size // 2
                    continue
                missing_ranges.append((cur, end_block))
                rpc.errors.append({"fatal_chunk": [cur, to_b], "error": str(exc)[:200]})
                break

        events.sort(key=lambda e: (e["block_number"], e["log_index"]))
        complete = (len(missing_ranges) == 0 and start_block is not None and end_block is not None)
        body = "".join(json.dumps(e, sort_keys=True) + "\n" for e in events).encode("utf-8")
        raw_jsonl.write_bytes(body)
        sha = hashlib.sha256(body).hexdigest()

        meta = {
            "chain_id": CHAIN_ID,
            "pool_address": AAVE_V3_POOL,
            "topic0": LIQUIDATION_CALL_TOPIC0,
            "window_start_utc": WINDOW_START_UTC,
            "window_end_utc": WINDOW_END_UTC,
            "window_start_ts": WINDOW_START_TS,
            "window_end_ts": WINDOW_END_TS,
            "start_block": start_block,
            "start_block_ts": start_block_ts,
            "end_block": end_block,
            "end_block_ts": end_block_ts,
            "end_excl_block": end_excl_block,
            "end_excl_ts": end_excl_ts,
            "finalized_block": finalized_block,
            "contiguous_window": "COMPLETE" if complete else "BLOCKED_DATA",
            "missing_ranges": missing_ranges,
            "rpc_requests_used": rpc.requests_used,
            "rpc_budget_max": rpc.max_requests,
            "rpc_elapsed_s": round(time.monotonic() - rpc.started_mono, 2),
            "rpc_errors_count": len(rpc.errors),
            "rpc_errors_sample": rpc.errors[:10],
            "total_liquidation_events": len(events),
            "raw_jsonl_sha256": sha,
            "fetched_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }
        meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        return {"meta": meta, "events": events, "from_cache": False}
    except Exception as exc:
        meta = {
            "contiguous_window": "BLOCKED_DATA",
            "window_start_ts": WINDOW_START_TS,
            "window_end_ts": WINDOW_END_TS,
            "start_block": start_block,
            "end_block": end_block,
            "missing_ranges": missing_ranges or ([(start_block or 0, end_block or 0)]),
            "rpc_requests_used": rpc.requests_used,
            "rpc_budget_max": rpc.max_requests,
            "rpc_elapsed_s": round(time.monotonic() - rpc.started_mono, 2),
            "rpc_errors_count": len(rpc.errors) + 1,
            "rpc_errors_sample": rpc.errors[:10] + [{"fatal": str(exc)[:200]}],
        }
        meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        return {"meta": meta, "events": events, "from_cache": False}
    finally:
        rpc.close()


# ---------------------------------------------------------------------------
# E2C Bounded Binance ETHUSDT Spot 1m Loader (Official Archive ZIPs + REST Tail)
# ---------------------------------------------------------------------------

def _normalize_binance_ts_s(raw_ts: int) -> int:
    """Handle ms (13 digits) or us (16 digits, Binance 2025+ Spot archives) -> seconds."""
    if raw_ts > 10**14:
        return raw_ts // 1_000_000
    if raw_ts > 10**11:
        return raw_ts // 1_000
    return raw_ts


def load_ethusdt_1m_bars(cache_dir: Path) -> tuple[dict[int, tuple[float, float, float, float]], dict[str, Any]]:
    """Download/verify bounded ETHUSDT Spot 1m bars for 2026-10-01 .. 2026-12-11T02:00Z."""
    kdir = cache_dir / "ethusdt_spot_1m"
    kdir.mkdir(parents=True, exist_ok=True)
    bars: dict[int, tuple[float, float, float, float]] = {}  # open_s -> (open, high, low, close)
    checksum_verified = 0
    archives_used: list[dict[str, Any]] = []

    client = httpx.Client(timeout=20.0)
    try:
        # 1) Monthly official Binance Spot archives for 2026-10 and 2026-11
        for ym in ("2026-10", "2026-11"):
            zname = f"ETHUSDT-1m-{ym}.zip"
            zpath = kdir / zname
            cpath = kdir / f"{zname}.CHECKSUM"
            base_url = f"https://data.binance.vision/data/spot/monthly/klines/ETHUSDT/1m/{zname}"
            if not zpath.is_file() or not cpath.is_file():
                r_z = client.get(base_url)
                r_z.raise_for_status()
                r_c = client.get(base_url + ".CHECKSUM")
                r_c.raise_for_status()
                zpath.write_bytes(r_z.content)
                cpath.write_bytes(r_c.content)
            expected_sha = cpath.read_text(encoding="utf-8").strip().split()[0].lower()
            actual_sha = hashlib.sha256(zpath.read_bytes()).hexdigest().lower()
            if actual_sha != expected_sha:
                raise IOError(f"Checksum mismatch for {zname}: {actual_sha} != {expected_sha}")
            checksum_verified += 1
            archives_used.append({"file": zname, "sha256": actual_sha, "checksum_verified": True})

            with zipfile.ZipFile(zpath) as zf:
                for member in zf.namelist():
                    with zf.open(member) as f:
                        for row in csv.reader(io.TextIOWrapper(f, encoding="utf-8")):
                            if not row or not row[0].isdigit():
                                continue
                            ts_s = _normalize_binance_ts_s(int(row[0]))
                            bars[ts_s] = (float(row[1]), float(row[2]), float(row[3]), float(row[4]))

        # 2) Daily official Binance Spot archives for 2026-12-01 .. 2026-12-10
        for day in range(1, 11):
            dstr = f"2026-12-{day:02d}"
            zname = f"ETHUSDT-1m-{dstr}.zip"
            zpath = kdir / zname
            cpath = kdir / f"{zname}.CHECKSUM"
            base_url = f"https://data.binance.vision/data/spot/daily/klines/ETHUSDT/1m/{zname}"
            if not zpath.is_file() or not cpath.is_file():
                r_z = client.get(base_url)
                r_z.raise_for_status()
                r_c = client.get(base_url + ".CHECKSUM")
                r_c.raise_for_status()
                zpath.write_bytes(r_z.content)
                cpath.write_bytes(r_c.content)
            expected_sha = cpath.read_text(encoding="utf-8").strip().split()[0].lower()
            actual_sha = hashlib.sha256(zpath.read_bytes()).hexdigest().lower()
            if actual_sha != expected_sha:
                raise IOError(f"Checksum mismatch for {zname}: {actual_sha} != {expected_sha}")
            checksum_verified += 1
            archives_used.append({"file": zname, "sha256": actual_sha, "checksum_verified": True})
            with zipfile.ZipFile(zpath) as zf:
                for member in zf.namelist():
                    with zf.open(member) as f:
                        for row in csv.reader(io.TextIOWrapper(f, encoding="utf-8")):
                            if not row or not row[0].isdigit():
                                continue
                            ts_s = _normalize_binance_ts_s(int(row[0]))
                            bars[ts_s] = (float(row[1]), float(row[2]), float(row[3]), float(row[4]))

        # 3) Tail buffer 2026-12-11T00:00Z .. 02:30Z (for 1h horizon after late-day events) via official public REST
        tail_path = kdir / "ETHUSDT-1m-2026-12-11-tail.json"
        if not tail_path.is_file():
            r_t = client.get(
                "https://api.binance.com/api/v3/klines",
                params={
                    "symbol": "ETHUSDT",
                    "interval": "1m",
                    "startTime": WINDOW_END_TS * 1000,
                    "endTime": (WINDOW_END_TS + 9000) * 1000,
                    "limit": 200,
                },
            )
            r_t.raise_for_status()
            tail_path.write_bytes(r_t.content)
        tail_rows = json.loads(tail_path.read_text(encoding="utf-8"))
        for k in tail_rows:
            ts_s = _normalize_binance_ts_s(int(k[0]))
            bars[ts_s] = (float(k[1]), float(k[2]), float(k[3]), float(k[4]))
    finally:
        client.close()

    # Check exact contiguous coverage over [WINDOW_START_TS, WINDOW_END_TS + 7200)
    expected_bars = (WINDOW_END_TS + 7200 - WINDOW_START_TS) // 60
    present_in_window = sum(
        1 for ts in range(WINDOW_START_TS, WINDOW_END_TS + 7200, 60) if ts in bars
    )
    meta = {
        "source": "data.binance.vision (official Spot 1m ZIP+CHECKSUM) + api.binance.com tail",
        "provenance": "HISTORICAL_NON_NATIVE_PIT_ARCHIVE",
        "checksum_verified_archives": checksum_verified,
        "total_bars_loaded": len(bars),
        "window_plus_2h_expected_bars": expected_bars,
        "window_plus_2h_present_bars": present_in_window,
        "window_plus_2h_missing_bars": expected_bars - present_in_window,
    }
    return bars, meta


# ---------------------------------------------------------------------------
# E2C/E2E Clustering, Matched Non-Event Controls & Bootstrap Evaluation
# ---------------------------------------------------------------------------

def cluster_weth_events(events: list[dict[str, Any]], gap_s: int = CLUSTER_GAP_S) -> list[dict[str, Any]]:
    """Group overlapping WETH-collateral liquidations into independent non-overlapping clusters."""
    weth = sorted(
        [
            e for e in events
            if e["collateral_asset"] == WETH_ADDRESS
            and not e["removed"]
            and e["block_timestamp"] is not None
            and WINDOW_START_TS <= e["block_timestamp"] < WINDOW_END_TS
        ],
        key=lambda e: (e["block_timestamp"], e["block_number"], e["log_index"]),
    )
    clusters: list[dict[str, Any]] = []
    for ev in weth:
        ts = int(ev["block_timestamp"])
        if not clusters or ts - clusters[-1]["end_ts"] >= gap_s:
            clusters.append({
                "cluster_id": len(clusters) + 1,
                "start_ts": ts,
                "end_ts": ts,
                "first_event": ev,
                "events": [ev],
            })
        else:
            cl = clusters[-1]
            cl["end_ts"] = ts
            cl["events"].append(ev)

    for cl in clusters:
        evs = cl["events"]
        cl["event_count"] = len(evs)
        cl["total_weth_liquidated"] = sum(float(e["collateral_amount"]) for e in evs)
        cl["any_receive_a_token_false"] = any(not e["receive_a_token"] for e in evs)
        cl["first_receive_a_token"] = bool(cl["first_event"]["receive_a_token"])
        cl["first_debt_category"] = str(cl["first_event"]["debt_category"])
        cl["first_debt_symbol"] = str(cl["first_event"]["debt_symbol"])
        cl["start_utc"] = cl["first_event"]["block_utc"]
    return clusters


def _trade_return_and_mae_bps(
    bars: dict[int, tuple[float, float, float, float]],
    entry_open_s: int,
    horizon_min: int,
) -> tuple[float, float] | None:
    """Long return from entry_open_s open to (entry_open_s + H*60) open, plus intrabar MAE in bps."""
    exit_open_s = entry_open_s + horizon_min * 60
    if entry_open_s not in bars or exit_open_s not in bars:
        return None
    entry_px = bars[entry_open_s][0]
    exit_px = bars[exit_open_s][0]
    if entry_px <= 0.0 or exit_px <= 0.0:
        return None
    min_low = entry_px
    for t in range(entry_open_s, exit_open_s, 60):
        b = bars.get(t)
        if b is None:
            return None
        if b[2] < min_low:
            min_low = b[2]
    ret_bps = ((exit_px / entry_px) - 1.0) * 10_000.0
    mae_bps = ((min_low / entry_px) - 1.0) * 10_000.0  # <= 0
    return ret_bps, mae_bps


def _bootstrap_ci(values: list[float], *, n_boot: int = 2000, seed: int = 20261211) -> tuple[float, float] | None:
    if len(values) < 2:
        return None
    rng = random.Random(seed)
    n = len(values)
    means: list[float] = []
    for _ in range(n_boot):
        s = sum(values[rng.randrange(n)] for _ in range(n))
        means.append(s / n)
    means.sort()
    lo = means[int(0.025 * (n_boot - 1))]
    hi = means[int(0.975 * (n_boot - 1))]
    return round(lo, 2), round(hi, 2)


def _summarize_sample(
    gross_list: list[float],
    ctrl_list: list[float],
    mae_list: list[float],
) -> dict[str, Any]:
    n = len(gross_list)
    if n == 0:
        return {"n_clusters": 0}
    mean_g = statistics.mean(gross_list)
    med_g = statistics.median(gross_list)
    excess = [g - c for g, c in zip(gross_list, ctrl_list)]
    mean_ctrl = statistics.mean(ctrl_list)
    mean_exc = statistics.mean(excess)
    net_vip = mean_g - FRICTION_VIP_BPS
    net_retail = mean_g - FRICTION_RETAIL_BPS
    maes_sorted = sorted(mae_list)
    p05_mae = maes_sorted[max(0, int(0.05 * (n - 1)))]
    return {
        "n_clusters": n,
        "mean_gross_bps": round(mean_g, 2),
        "median_gross_bps": round(med_g, 2),
        "gross_ci95_bps": _bootstrap_ci(gross_list),
        "matched_control_mean_bps": round(mean_ctrl, 2),
        "excess_vs_control_bps": round(mean_exc, 2),
        "excess_ci95_bps": _bootstrap_ci(excess),
        "mean_net_10bps_vip": round(net_vip, 2),
        "mean_net_22bps_retail": round(net_retail, 2),
        "win_rate_gross_pct": round(100.0 * sum(1 for x in gross_list if x > 0.0) / n, 1),
        "passes_2x_friction_vip_20bps": bool(mean_g >= 2.0 * FRICTION_VIP_BPS),
        "passes_2x_friction_retail_44bps": bool(mean_g >= 2.0 * FRICTION_RETAIL_BPS),
        "mae_mean_bps": round(statistics.mean(mae_list), 2),
        "mae_p05_bps": round(p05_mae, 2),
        "mae_worst_bps": round(maes_sorted[0], 2),
    }


def evaluate_e2_causal_study(
    events: list[dict[str, Any]],
    bars: dict[int, tuple[float, float, float, float]],
) -> dict[str, Any]:
    """Run E2C/E2E causal long-ETH reversal study across lags, horizons, and strata."""
    clusters = cluster_weth_events(events, gap_s=CLUSTER_GAP_S)
    all_weth_ts = [
        int(e["block_timestamp"]) for e in events
        if e["collateral_asset"] == WETH_ADDRESS and not e["removed"] and e["block_timestamp"] is not None
    ]

    def _is_clean_control(cand_open_s: int) -> bool:
        if not (WINDOW_START_TS <= cand_open_s < WINDOW_END_TS):
            return False
        for t in all_weth_ts:
            if abs(t - cand_open_s) <= 7200:
                return False
        return True

    def _matched_control_return(entry_open_s: int, horizon_min: int) -> float | None:
        # Same UTC time-of-day across +-1d, +-2d, +-3d, +-7d non-event days
        ctrl_rets: list[float] = []
        for d_off in (-7, -3, -2, -1, 1, 2, 3, 7):
            cand = entry_open_s + d_off * 86_400
            if not _is_clean_control(cand):
                continue
            out = _trade_return_and_mae_bps(bars, cand, horizon_min)
            if out is not None:
                ctrl_rets.append(out[0])
        return statistics.mean(ctrl_rets) if ctrl_rets else None

    grid: dict[str, dict[str, Any]] = {}
    strata: dict[str, dict[str, Any]] = {}

    for lag_s in OBSERVATION_LAGS_S:
        lag_key = f"lag_{lag_s}s"
        grid[lag_key] = {}
        for h_min in HORIZONS_MIN:
            h_key = f"h_{h_min}m"
            g_all, c_all, m_all = [], [], []
            by_atoken: dict[str, tuple[list[float], list[float], list[float]]] = {
                "receiveAToken_false": ([], [], []),
                "receiveAToken_true": ([], [], []),
            }
            by_debt: dict[str, tuple[list[float], list[float], list[float]]] = defaultdict(lambda: ([], [], []))
            by_size: dict[str, tuple[list[float], list[float], list[float]]] = {
                "cluster_weth_lt_1": ([], [], []),
                "cluster_weth_ge_1": ([], [], []),
                "cluster_weth_ge_10": ([], [], []),
            }

            for cl in clusters:
                entry_s = causal_entry_bar_open_s(cl["start_ts"], lag_s)
                res = _trade_return_and_mae_bps(bars, entry_s, h_min)
                ctrl = _matched_control_return(entry_s, h_min)
                if res is None or ctrl is None:
                    continue
                ret_bps, mae_bps = res
                g_all.append(ret_bps)
                c_all.append(ctrl)
                m_all.append(mae_bps)

                ak = "receiveAToken_true" if cl["first_receive_a_token"] else "receiveAToken_false"
                by_atoken[ak][0].append(ret_bps)
                by_atoken[ak][1].append(ctrl)
                by_atoken[ak][2].append(mae_bps)

                dk = cl["first_debt_category"]
                by_debt[dk][0].append(ret_bps)
                by_debt[dk][1].append(ctrl)
                by_debt[dk][2].append(mae_bps)

                sz = cl["total_weth_liquidated"]
                if sz < 1.0:
                    by_size["cluster_weth_lt_1"][0].append(ret_bps)
                    by_size["cluster_weth_lt_1"][1].append(ctrl)
                    by_size["cluster_weth_lt_1"][2].append(mae_bps)
                else:
                    by_size["cluster_weth_ge_1"][0].append(ret_bps)
                    by_size["cluster_weth_ge_1"][1].append(ctrl)
                    by_size["cluster_weth_ge_1"][2].append(mae_bps)
                if sz >= 10.0:
                    by_size["cluster_weth_ge_10"][0].append(ret_bps)
                    by_size["cluster_weth_ge_10"][1].append(ctrl)
                    by_size["cluster_weth_ge_10"][2].append(mae_bps)

            grid[lag_key][h_key] = _summarize_sample(g_all, c_all, m_all)
            if lag_s == 12:
                strata[h_key] = {
                    "by_receive_a_token": {k: _summarize_sample(*v) for k, v in by_atoken.items()},
                    "by_debt_category": {k: _summarize_sample(*v) for k, v in sorted(by_debt.items())},
                    "by_cluster_size_diagnostic": {k: _summarize_sample(*v) for k, v in by_size.items()},
                }

    # Event inventory summary
    col_counts: dict[str, int] = defaultdict(int)
    weth_events = [e for e in events if e["collateral_asset"] == WETH_ADDRESS and not e["removed"]]
    weth_atoken = {"false": 0, "true": 0}
    weth_debt_cat: dict[str, int] = defaultdict(int)
    for e in events:
        col_counts[e["collateral_symbol"]] += 1
    for e in weth_events:
        weth_atoken["true" if e["receive_a_token"] else "false"] += 1
        weth_debt_cat[e["debt_category"]] += 1

    # Economic verdict logic (fail-fast: require positive net_10bps AND CI95 > 0 OR gross >= 2x friction on primary)
    any_cell_passes_vip = any(
        grid[f"lag_{l}s"][f"h_{h}m"].get("passes_2x_friction_vip_20bps", False)
        and (grid[f"lag_{l}s"][f"h_{h}m"].get("gross_ci95_bps") or (-1.0, -1.0))[0] > 0.0
        for l in OBSERVATION_LAGS_S
        for h in HORIZONS_MIN
    )
    any_cell_net_pos_retail = any(
        (grid[f"lag_{l}s"][f"h_{h}m"].get("mean_net_22bps_retail") or -999.0) > 0.0
        for l in OBSERVATION_LAGS_S
        for h in HORIZONS_MIN
    )

    if len(clusters) < 10:
        econ_verdict = "INCONCLUSIVE"
    elif any_cell_passes_vip and any_cell_net_pos_retail:
        econ_verdict = "GO"
    else:
        econ_verdict = "NO_GO"

    return {
        "provenance_label": "PIT_RECONSTRUCTED_LATENCY_SCENARIO",
        "hypothesis": "Long ETHUSDT Spot 1m after observable Aave V3 WETH-collateral liquidation (short-horizon reversal)",
        "caveat_receive_a_token": "receiveAToken=false does NOT prove an executed DEX swap without swap/transfer log verification.",
        "event_summary": {
            "total_aave_v3_liquidation_events": len(events),
            "by_collateral_symbol_top10": dict(sorted(col_counts.items(), key=lambda kv: -kv[1])[:10]),
            "weth_collateral_events": len(weth_events),
            "weth_total_eth_liquidated": round(sum(float(e["collateral_amount"]) for e in weth_events), 4),
            "weth_independent_60m_clusters": len(clusters),
            "weth_by_receive_a_token": weth_atoken,
            "weth_by_debt_category": dict(sorted(weth_debt_cat.items())),
        },
        "lag_horizon_grid": grid,
        "stratification_at_lag_12s": strata,
        "economic_feasibility": econ_verdict,
    }


def run_e2_full_study(cache_dir: Path | str) -> dict[str, Any]:
    cdir = Path(cache_dir).resolve()
    fetched = fetch_aave_v3_60d_logs(cdir)
    meta = fetched["meta"]
    events = fetched["events"]

    if meta.get("contiguous_window") != "COMPLETE":
        return {
            "schema_version": "e2-aave-liquidation-screen-v1",
            "rpc_fetch": meta,
            "contiguous_window": "BLOCKED_DATA",
            "raw_event_integrity": "INCOMPLETE",
            "economic_feasibility": "BLOCKED_DATA",
        }

    # Verify raw event integrity (canonical, finalized, within exact window)
    removed_cnt = sum(1 for e in events if e.get("removed"))
    unfinalized_cnt = sum(1 for e in events if e.get("finality_status") != "FINALIZED")
    out_of_window = sum(
        1 for e in events
        if e.get("block_timestamp") is None or not (WINDOW_START_TS <= int(e["block_timestamp"]) < WINDOW_END_TS)
    )
    integrity_pass = (removed_cnt == 0 and unfinalized_cnt == 0 and out_of_window == 0)

    bars, price_meta = load_ethusdt_1m_bars(cdir)
    study = evaluate_e2_causal_study(events, bars)

    return {
        "schema_version": "e2-aave-liquidation-screen-v1",
        "rpc_fetch": meta,
        "raw_event_integrity_audit": {
            "status": "PASS" if integrity_pass else "FAIL",
            "removed_logs": removed_cnt,
            "unfinalized_logs": unfinalized_cnt,
            "out_of_window_logs": out_of_window,
        },
        "price_data": price_meta,
        "study": study,
        "contiguous_window": "COMPLETE",
        "raw_event_integrity": "PASS" if integrity_pass else "FAIL",
        "economic_feasibility": study["economic_feasibility"],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Gate 2 (E2) Aave V3 Liquidation PIT Fail-Fast Study.")
    ap.add_argument("--cache-dir", type=Path, required=True, help="Local cache dir (ignored by Git)")
    ap.add_argument("--out-json", type=Path, default=None, help="Optional JSON summary output path")
    args = ap.parse_args(argv)
    report = run_e2_full_study(args.cache_dir)
    encoded = json.dumps(report, indent=2, sort_keys=True)
    if args.out_json is not None:
        args.out_json.write_text(encoded + "\n", encoding="utf-8", newline="\n")
    print(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
