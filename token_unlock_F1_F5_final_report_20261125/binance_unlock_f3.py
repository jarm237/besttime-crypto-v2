#!/usr/bin/env python3
"""Read-only Binance USD-M historical market feasibility audit for token unlocks.

Standard-library only; no private API, orders, strategy optimization, or live trading.
Events with only YYYY-MM-DD are conservatively anchored at 00:00 UTC NEXT DAY
for *hypothetical decision windows*, NOT presented as exact event timestamps.

This script is a diagnostic data extract, NOT an economically valid backtest.
"""
from __future__ import annotations

import argparse
import collections
import csv
import datetime as dt
import hashlib
import json
import math
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

UTC = dt.timezone.utc
HOUR_MS = 3_600_000
DAY_MS = 24 * HOUR_MS
DEFAULT_EVENTS = [
    {"symbol": "STRKUSDT", "event": "schedule_revision", "date_utc": "2024-02-22", "source": "https://unchainedcrypto.com/starkware-revises-strk-token-unlock-schedule-amid-controversy/"},
    {"symbol": "STRKUSDT", "event": "post_revision_initial_unlock", "date_utc": "2024-04-15", "source": "https://www.starknet.io/"},
    {"symbol": "WLDUSDT", "event": "schedule_revision", "date_utc": "2024-07-16", "source": "https://world.org/blog/announcements/extended-lock-up-for-tfh-team-and-investors"},
    {"symbol": "WLDUSDT", "event": "scheduled_unlock_start", "date_utc": "2024-07-24", "source": "https://world.org/blog/announcements/extended-lock-up-for-tfh-team-and-investors"},
    {"symbol": "ARBUSDT", "event": "initial_team_investor_unlock", "date_utc": "2024-03-16", "source": "https://docs.arbitrum.foundation/token-supply"},
]


def utc_iso(ms):
    return dt.datetime.fromtimestamp(ms / 1000, tz=UTC).isoformat().replace("+00:00", "Z")


def parse_utc(value):
    d = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if d.tzinfo is None:
        raise ValueError(f"Explicit UTC offset required: {value}")
    return int(d.astimezone(UTC).timestamp() * 1000)


def event_anchor(event, buffer_minutes):
    if "timestamp_utc" in event and event["timestamp_utc"]:
        # Explicit source timestamp is user-provided, not independently proven by this script.
        raw = parse_utc(event["timestamp_utc"])
        safe = raw + int(buffer_minutes * 60_000)
        # Entry at the next complete 1-hour candle open, not mid-candle.
        anchor = math.ceil(safe / HOUR_MS) * HOUR_MS
        return anchor, "EXACT_UTC_DECLARED_WITH_BUFFER", raw
    raw_date = dt.date.fromisoformat(event["date_utc"])
    # Never trade on the same date without a trustworthy intraday publication time.
    next_midnight = dt.datetime.combine(raw_date + dt.timedelta(days=1), dt.time(), tzinfo=UTC)
    nominal = dt.datetime.combine(raw_date, dt.time(), tzinfo=UTC)
    return int(next_midnight.timestamp() * 1000), "DATE_ONLY_NEXT_UTC_DAY", int(nominal.timestamp() * 1000)


def fnum(v):
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (ValueError, TypeError):
        return None


class BinancePublic:
    def __init__(self, base, timeout, pause, retries=3):
        parsed = urllib.parse.urlsplit(base)
        if parsed.scheme != "https" or not parsed.hostname:
            raise ValueError("--base-url must be an HTTPS URL")
        self.base = base.rstrip("/")
        self.timeout = timeout
        self.pause = pause
        self.retries = retries
        self.calls = 0

    def get(self, path, params=None):
        url = self.base + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        last_error = None
        for attempt in range(self.retries + 1):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "besttime-crypto-f3-public-research/1.0", "Accept": "application/json"})
                with urllib.request.urlopen(req, timeout=self.timeout) as response:
                    result = json.load(response)
                    self.calls += 1
                    time.sleep(self.pause)
                    if isinstance(result, dict) and "code" in result and int(result["code"]) < 0:
                        raise RuntimeError(f"Binance API error for {path}: {result}")
                    return result
            except urllib.error.HTTPError as exc:
                payload = exc.read(600).decode("utf-8", "replace")
                last_error = f"HTTP {exc.code} {path}: {payload}"
                # 403/451 may be access/geographic restrictions; do not bypass.
                if exc.code not in (418, 429, 500, 502, 503, 504) or attempt == self.retries:
                    raise RuntimeError(last_error) from exc
                retry_after = exc.headers.get("Retry-After")
                delay = int(retry_after) if retry_after and retry_after.isdigit() else min(20, 2**attempt + 1)
                time.sleep(delay)
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
                last_error = f"Request error {path}: {exc}"
                if attempt == self.retries:
                    raise RuntimeError(last_error) from exc
                time.sleep(min(8, 2**attempt + 1))
        raise RuntimeError(last_error)


def fetch_first_perp_kline(api, symbol):
    rows = api.get("/fapi/v1/klines", {"symbol": symbol, "interval": "1h", "startTime": 0, "limit": 1})
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"No first historical 1h Perpetual candle available for {symbol}")
    return rows[0]


def fetch_funding(api, symbol, start_ms, end_ms):
    cursor = start_ms
    found = {}
    while cursor < end_ms:
        rows = api.get("/fapi/v1/fundingRate", {"symbol": symbol, "startTime": cursor, "endTime": end_ms - 1, "limit": 1000})
        if not isinstance(rows, list):
            raise RuntimeError(f"fundingRate did not return a list for {symbol}")
        if not rows:
            break
        for row in rows:
            t = int(row["fundingTime"])
            if start_ms <= t < end_ms:
                found[t] = {"fundingTime": t, "fundingRate": row["fundingRate"], "markPrice": row.get("markPrice")}
        last = max(int(row["fundingTime"]) for row in rows)
        if last < cursor:
            raise RuntimeError("Funding pagination failed to advance")
        cursor = last + 1
        if len(rows) < 1000:
            break
    return [found[k] for k in sorted(found)]


def fetch_klines(api, symbol, start_ms, end_ms):
    cursor = start_ms
    found = {}
    while cursor < end_ms:
        rows = api.get("/fapi/v1/klines", {"symbol": symbol, "interval": "1h", "startTime": cursor, "endTime": end_ms - 1, "limit": 1500})
        if not isinstance(rows, list):
            raise RuntimeError(f"klines did not return a list for {symbol}")
        if not rows:
            break
        for row in rows:
            t = int(row[0])
            if start_ms <= t < end_ms:
                found[t] = {"openTime": t, "open": row[1], "high": row[2], "low": row[3], "close": row[4], "volume": row[5], "quoteVolume": row[7] if len(row) > 7 else None}
        last = max(int(row[0]) for row in rows)
        if last < cursor:
            raise RuntimeError("Kline pagination failed to advance")
        cursor = last + HOUR_MS
        if len(rows) < 1500:
            break
    return [found[k] for k in sorted(found)]


def interval_summary(funding_rows):
    times = [r["fundingTime"] for r in funding_rows]
    deltas = [(b - a) / HOUR_MS for a, b in zip(times, times[1:])]
    counts = collections.Counter(round(x, 4) for x in deltas)
    return {"observed_intervals_hours": dict(sorted(counts.items())), "number_intervals": len(deltas), "max_gap_hours": max(deltas) if deltas else None, "nonstandard_intervals_hours": sorted({x for x in counts if x not in (1, 2, 4, 8)})}


def window_metrics(funding, klines, start, end, *, short_mae=True):
    selected_k = [r for r in klines if start <= r["openTime"] < end]
    selected_f = [r for r in funding if start < r["fundingTime"] < end]
    first = selected_k[0] if selected_k else None
    expected = max(0, math.ceil((end - start) / HOUR_MS))
    kline_coverage = len(selected_k) / expected if expected else None
    rates = [fnum(r["fundingRate"]) for r in selected_f]
    if any(r is None for r in rates):
        raise RuntimeError("Funding rate data contains missing or invalid numeric values")
    sum_rates = sum(rates) if selected_f else None
    mark_prices = [fnum(r.get("markPrice")) for r in selected_f]
    if first:
        entry_price = fnum(first["open"])
    else:
        entry_price = None
    # Holding fixed qty of 1/entry_price: approximate USDT funding PnL per initial USDT notional.
    # Does not represent attainable trading returns, margin, slippage, fills, or realized PnL.
    marked = None
    if entry_price and entry_price > 0 and selected_f and all(x is not None and x > 0 for x in mark_prices):
        marked = sum(r * p / entry_price for r, p in zip(rates, mark_prices)) * 10_000
    highs = [fnum(r["high"]) for r in selected_k]
    lows = [fnum(r["low"]) for r in selected_k]
    max_adverse_bps = None
    max_favorable_bps = None
    if entry_price and entry_price > 0 and highs and lows and all(x is not None for x in highs + lows):
        max_adverse_bps = max(0.0, (max(highs) / entry_price - 1) * 10_000)
        max_favorable_bps = max(0.0, (1 - min(lows) / entry_price) * 10_000)
    return {
        "funding_settlements": len(selected_f),
        "funding_sum_raw_bps": (sum_rates * 10_000) if sum_rates is not None else None,
        "short_funding_fixed_qty_mark_adjusted_bps": marked,
        "kline_hours": len(selected_k),
        "expected_kline_hours": expected,
        "kline_coverage_ratio": kline_coverage,
        "hypothetical_entry_price": entry_price,
        "short_mae_bps": max_adverse_bps if short_mae else None,
        "short_mfe_bps": max_favorable_bps if short_mae else None,
        "data_quality": "NO_KLINES" if not selected_k else ("INCOMPLETE_KLINES" if kline_coverage is not None and kline_coverage < .99 else ("NO_FUNDING_SETTLEMENTS" if not selected_f else "FUNDING_GAPS_NOT_RULED_OUT")),
    }


def safe_name(s):
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in s)


def dump_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    contents = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    path.write_text(contents, encoding="utf-8")
    return hashlib.sha256(contents.encode("utf-8")).hexdigest()


def self_test():
    a = {"date_utc":"2024-02-22"}
    ts, precision, _ = event_anchor(a, 60)
    assert utc_iso(ts) == "2024-02-23T00:00:00Z"
    assert precision == "DATE_ONLY_NEXT_UTC_DAY"
    exact = {"timestamp_utc":"2024-02-22T14:20:00Z"}
    ts2, _, _ = event_anchor(exact, 60)
    assert utc_iso(ts2) == "2024-02-22T16:00:00Z"
    fund = [
        {"fundingTime": HOUR_MS, "fundingRate": "0.0001", "markPrice":"100"},
        {"fundingTime": 5*HOUR_MS, "fundingRate": "-0.0002", "markPrice":"120"},
    ]
    candle = [{"openTime":i*HOUR_MS, "open":"100", "high":"110", "low":"90", "close":"100"} for i in range(8)]
    r = window_metrics(fund, candle, 0, 8*HOUR_MS)
    assert r["funding_settlements"] == 2
    assert abs(r["funding_sum_raw_bps"] - (-1.0)) < 1e-8
    assert abs(r["short_funding_fixed_qty_mark_adjusted_bps"] - (-1.4)) < 1e-8
    assert abs(r["short_mae_bps"]-1000) < 1e-8
    assert interval_summary(fund)["observed_intervals_hours"] == {4.0: 1}
    print("SELF-TEST PASS: date-only cutoff, exact timestamp cutoff, dynamic interval, short funding sign, MAE")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--events", type=Path, help="Optional JSON array of events: symbol, event, date_utc or timestamp_utc, source")
    p.add_argument("--out", type=Path, default=Path("f3_binance_output"))
    p.add_argument("--base-url", default="https://fapi.binance.com")
    p.add_argument("--timeout", type=int, default=20)
    p.add_argument("--pause", type=float, default=0.18, help="Seconds between public requests")
    p.add_argument("--buffer-minutes", type=int, default=60, help="For explicitly provided UTC publication timestamps")
    p.add_argument("--self-test", action="store_true", help="Run internal fixture tests without network access")
    args = p.parse_args()
    if args.self_test:
        self_test()
        return 0
    events = json.loads(args.events.read_text(encoding="utf-8")) if args.events else DEFAULT_EVENTS
    if not isinstance(events, list) or not events:
        p.error("Events must be a nonempty JSON array")
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    api = BinancePublic(args.base_url, args.timeout, args.pause)
    try:
        exchange = api.get("/fapi/v1/exchangeInfo")
    except Exception as e:
        print(f"Cannot fetch PUBLIC Binance exchangeInfo: {e}", file=sys.stderr)
        print("No trade data has been accessed; possible local/network or regional restriction.", file=sys.stderr)
        return 2
    syminfo = {x.get("symbol"): x for x in exchange.get("symbols", [])}
    grouped = collections.defaultdict(list)
    for event in events:
        symbol = event["symbol"].upper()
        if not symbol.endswith("USDT"):
            p.error("Only explicit USD-M *USDT* symbols are supported")
        anchor, precision, original = event_anchor(event, args.buffer_minutes)
        grouped[symbol].append((event, anchor, precision, original))
    rows = []
    source_hashes = {}
    for symbol, evs in grouped.items():
        print(f"Retrieving {symbol}: {len(evs)} event(s)...", flush=True)
        start = min(e[1] for e in evs) - 7*DAY_MS - HOUR_MS
        end = max(e[1] for e in evs) + 7*DAY_MS + HOUR_MS
        try:
            first = fetch_first_perp_kline(api, symbol)
            first_ms = int(first[0]); first_open = fnum(first[1])
            funding = fetch_funding(api, symbol, start, end)
            klines = fetch_klines(api, symbol, start, end)
        except Exception as e:
            print(f"DATA ERROR {symbol}: {e}", file=sys.stderr)
            rows.extend({"symbol": symbol, "event": e[0]["event"], "status": "DATA_ERROR", "error": str(e)} for e in evs)
            continue
        # Immutable audit files; store exact normalized API fields without implying full provenance.
        source_hashes[f"{symbol}_funding"] = dump_json(out / "raw" / f"{symbol}_funding.json", funding)
        source_hashes[f"{symbol}_klines"] = dump_json(out / "raw" / f"{symbol}_klines.json", klines)
        info = syminfo.get(symbol, {})
        on_board_ms = info.get("onboardDate")
        source_hashes[f"{symbol}_metadata"] = dump_json(out / "raw" / f"{symbol}_meta.json", {"first_historical_1h_kline": first, "exchangeInfo_symbol_at_request_time": info})
        inter = interval_summary(funding)
        for event, anchor, precision, nominal in evs:
            windows = {
                "72h_before": (anchor-72*HOUR_MS, anchor),
                "72h_after": (anchor, anchor+72*HOUR_MS),
                "7d_before": (anchor-7*DAY_MS, anchor),
                "7d_after": (anchor, anchor+7*DAY_MS),
            }
            result = {
                "symbol": symbol, "event": event["event"], "date_utc": event.get("date_utc", ""),
                "original_timestamp_or_date_utc": utc_iso(nominal),
                "event_time_precision": precision, "safe_analysis_anchor_utc": utc_iso(anchor),
                "event_source": event.get("source", ""),
                "first_perp_1h_candle_utc": utc_iso(first_ms),
                "first_perp_1h_open": first_open,
                "current_exchangeInfo_onboard_utc": utc_iso(int(on_board_ms)) if on_board_ms is not None else None,
                "days_since_first_perp_candle_at_anchor": round((anchor-first_ms)/DAY_MS, 3),
                "funding_interval_counts_hours": inter["observed_intervals_hours"],
                "max_funding_gap_hours": inter["max_gap_hours"],
                "funding_nonstandard_intervals": inter["nonstandard_intervals_hours"],
                "warning": "DATE_ONLY_T_PLUS_1_NOT_EVENT_REACTION" if precision == "DATE_ONLY_NEXT_UTC_DAY" else "EXACT_TIME_IS_USER_DECLARED_NOT_SOURCE_VERIFIED",
                "status": "DESCRIPTIVE_NOT_PIT_CERTIFIED",
            }
            for name, (s, e) in windows.items():
                result[name] = window_metrics(funding, klines, s, e)
            rows.append(result)
            print(f"  {event['event']}: {precision}; anchor={utc_iso(anchor)}; first_perp={utc_iso(first_ms)}; funding intervals={inter['observed_intervals_hours']}")
    source_hashes["summary_json"] = dump_json(out/"results.json", rows)
    # Human-friendly CSV, flatten 4 window result sets and serialize complex metadata as JSON.
    flattened = []
    for row in rows:
        v = {}
        for k, val in row.items():
            if k in ("72h_before", "72h_after", "7d_before", "7d_after"):
                v.update({f"{k}_{a}": b for a, b in val.items()})
            else:
                v[k] = json.dumps(val, ensure_ascii=False) if isinstance(val, (dict,list)) else val
        flattened.append(v)
    columns = sorted({key for r in flattened for key in r})
    with (out/"results.csv").open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        writer.writerows(flattened)
    dump_json(out / "sha256_manifest.json", {"created_utc": dt.datetime.now(UTC).isoformat(), "endpoint_base_url": api.base, "requests": api.calls, "artifacts": source_hashes})
    print(f"Saved: {out/'results.csv'}, {out/'results.json'}, {out/'raw'}, {out/'sha256_manifest.json'}")
    print("IMPORTANT: DATE_ONLY uses next-day anchor; funding data can have gaps; 1h MAE is a descriptive approximation. Not a valid profitable-short backtest.")
    return 0 if rows and all(r.get("status") != "DATA_ERROR" for r in rows) else 3


if __name__ == "__main__":
    sys.exit(main())
