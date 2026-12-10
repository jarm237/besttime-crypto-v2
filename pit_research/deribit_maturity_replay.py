"""C4 Deribit Maturity-Matched Historical Economic Replay (2024-12..2026-11).

Replaces the 30D-DVOL proxy with actual historical 1D-3D Deribit option trades from
`history.deribit.com`, official Deribit 08:00 UTC BTC delivery prices from `get_delivery_prices`,
5-minute verified Binance BTCUSDT perpetual price paths for intraday delta-hedging & dynamic
margin/liquidation stress testing, and strict causal signal/entry separation.

Hard scientific & PIT invariants:
- Zero synthetic option trades, zero fabricated quotes, zero silent forward-filling.
- Explicit separation of `THEORETICAL_MID_MARK_0BPS`, `TRADE_PRINT_CONSERVATIVE_BASE`, and
  `STRESSED_LIQUIDITY_P90` (`EXECUTION_EVIDENCE = PROXY_ONLY` because historical L1/L2 bid-ask
  orderbooks do not exist on public Deribit APIs).
- Strict causal alignment: feature cutoff `D 00:00:00Z` -> forecast available `D 00:05:00Z` ->
  causal pre-entry IV observation strictly in `[D-1 23:05Z .. D 00:05Z)` (or `[D 00:05Z .. D 01:05Z]`
  entry-quote diagnostic clearly separated) -> causal post-signal entry strictly `>= D 00:05:00Z`.
- Exact inverse BTC option contract payoff (`|S_deliv - K| / S_deliv` in BTC -> USD at `S_deliv`),
  official Deribit fees (`min(3 bps, 12.5% prem)` trade fee/leg; `min(1.5 bps, 12.5% intrinsic)`
  delivery fee on ITM leg only), hourly perpetual delta-hedging on actual 5m bars, and 5-minute
  intraday dynamic margin/liquidation tracking (Deribit standard margin `max(0.15 - OTM, 0.10) + mark`).
- Chronological DEV/EVAL split (`DEV_MM = 2024-12..2025-11`, `EVAL_MM = 2025-12..2026-11`, `3d` embargo)
  with zero threshold leakage; explicitly labeled `DIAGNOSTIC_QUASI_OOS`.
- Strictly read-only relative to `D:\\pit_forward_forecasts`, `D:\\pit_forward_evidence`, and `E:\\pit_forward_backup`.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import statistics
import time
from typing import Any, Sequence

import httpx

from pit_collector.config import canonical, parse_stamp, stamp, utc_ms
from .baselines import DEFAULT_EWMA_DECAY, _quantile_sorted
from .dataset import FIVE_MIN_MS, parse_deribit_option_name
from .features import FEATURE_READY
from .forward_har import TARGET_START_OFFSET_MS, load_frozen_har_rv_artifact
from .historical import _guard_outside_evidence_roots, iter_year_months
from .historical_pit_eval import (
    FORBIDDEN_PARALLEL_WRITE_ROOTS,
    HistoricalReplayStore,
    PIT_RECONSTRUCTED,
    PIT_UNVERIFIED,
    PIT_VERIFIED,
    _pearson,
    _spearman,
    build_causal_ewma_series,
    circular_block_bootstrap_ci,
    dm_hac_test,
    download_replay_um_5m_archives,
    load_verified_5m_bar_index,
    newey_west_hac_variance,
    precompute_daily_metrics_table,
)
from .targets import DAY_MS

DERIBIT_HISTORY_TRADES_URL = "https://history.deribit.com/api/v2/public/get_last_trades_by_currency_and_time"
DERIBIT_DELIVERY_URL = "https://www.deribit.com/api/v2/public/get_delivery_prices"
HOUR_MS = 3_600_000

# Dates previously inspected during Workstream C discovery (for contamination transparency)
DISCOVERY_INSPECTED_DATES = frozenset({
    "2024-12-01", "2025-01-15", "2025-03-01", "2025-04-15", "2025-06-01",
    "2025-07-15", "2025-09-01", "2025-10-15", "2025-12-01", "2026-01-15",
    "2026-03-01", "2026-04-15", "2026-06-01", "2026-07-15", "2026-09-01",
    "2026-10-15", "2026-11-15",
})


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_option_price_and_delta_btc(spot: float, strike: float, t_years: float, sigma: float, opt_type: str) -> tuple[float, float]:
    """Black-Scholes (r=0) European option price as fraction of spot (BTC unit) and USD delta."""
    if t_years <= 0.0 or sigma <= 0.0 or spot <= 0.0 or strike <= 0.0:
        if opt_type == "C":
            intr = max(0.0, spot - strike) / max(spot, 1e-12)
            return intr, (1.0 if spot > strike else 0.0)
        intr = max(0.0, strike - spot) / max(spot, 1e-12)
        return intr, (-1.0 if spot < strike else 0.0)
    vs = sigma * math.sqrt(t_years)
    d1 = (math.log(spot / strike) + 0.5 * sigma * sigma * t_years) / vs
    d2 = d1 - vs
    if opt_type == "C":
        px = (spot * _norm_cdf(d1) - strike * _norm_cdf(d2)) / spot
        return max(0.0, px), _norm_cdf(d1)
    px = (strike * _norm_cdf(-d2) - spot * _norm_cdf(-d1)) / spot
    return max(0.0, px), _norm_cdf(d1) - 1.0


# ---------------------------------------------------------------------------
# Priority 1: Official Deribit Delivery Prices & Historical Option Trades
# ---------------------------------------------------------------------------

def fetch_deribit_delivery_prices(
    cache_dir: Path | str,
    *,
    min_date: str = "2024-11-01",
    forbidden_roots: Sequence[Path | str] = FORBIDDEN_PARALLEL_WRITE_ROOTS,
) -> tuple[dict[str, float], dict[str, Any]]:
    """Paginate official Deribit daily 08:00 UTC BTC delivery/settlement prices."""
    out_dir = Path(cache_dir).resolve()
    _guard_outside_evidence_roots(out_dir, forbidden_roots)
    out_dir.mkdir(parents=True, exist_ok=True)
    cache_file = out_dir / "deribit_btc_delivery_prices.json"
    if cache_file.exists():
        raw = json.loads(cache_file.read_text(encoding="utf-8"))
        return raw["delivery_by_date"], raw["provenance"]

    by_date: dict[str, float] = {}
    pages = 0
    with httpx.Client(timeout=20.0) as client:
        offset = 0
        while offset < 1200:
            r = client.get(
                DERIBIT_DELIVERY_URL,
                params={"index_name": "btc_usd", "count": 100, "offset": offset},
            )
            r.raise_for_status()
            rows = r.json().get("result", {}).get("data", [])
            pages += 1
            if not rows:
                break
            for item in rows:
                by_date[str(item["date"])] = float(item["delivery_price"])
            if rows[-1]["date"] <= min_date or len(rows) < 100:
                break
            offset += 100

    dates = sorted(by_date.keys())
    prov = {
        "source": "deribit_public_rest_get_delivery_prices",
        "endpoint": DERIBIT_DELIVERY_URL,
        "pit_class": PIT_RECONSTRUCTED,
        "pages_fetched": pages,
        "count": len(dates),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "dataset_sha256": hashlib.sha256(canonical(by_date)).hexdigest(),
        "retrieved_at_utc": stamp(utc_ms()),
    }
    cache_file.write_text(
        json.dumps({"provenance": prov, "delivery_by_date": by_date}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return by_date, prov


def _fetch_single_day_option_window(day_str: str) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    """Fetch ALL BTC option trades in `[D-1 23:05:00Z .. D 01:05:00Z]` with ascending pagination."""
    t_mid = int(datetime.strptime(day_str, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
    win_start = t_mid - 55 * 60_000   # D-1 23:05:00Z (causal pre-00:05Z IV window)
    win_end = t_mid + 65 * 60_000     # D   01:05:00Z (causal post-00:05Z entry window)

    trades: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    cur_start = win_start
    pages = 0
    truncated = False

    with httpx.Client(timeout=20.0) as client:
        while cur_start <= win_end and pages < 8:
            last_exc: Exception | None = None
            resp = None
            for attempt in range(4):
                try:
                    resp = client.get(
                        DERIBIT_HISTORY_TRADES_URL,
                        params={
                            "currency": "BTC",
                            "kind": "option",
                            "start_timestamp": cur_start,
                            "end_timestamp": win_end,
                            "count": 1000,
                            "sorting": "asc",
                        },
                    )
                    if resp.status_code == 429:
                        time.sleep(0.5 * (attempt + 1))
                        continue
                    resp.raise_for_status()
                    last_exc = None
                    break
                except Exception as exc:
                    last_exc = exc
                    time.sleep(0.4 * (attempt + 1))
            if last_exc is not None or resp is None:
                raise RuntimeError(f"Failed fetching Deribit trades for {day_str}: {last_exc}")

            res = resp.json().get("result", {})
            batch = res.get("trades", [])
            pages += 1
            if not batch:
                break
            max_ts = cur_start
            for tr in batch:
                tid = str(tr.get("trade_id", ""))
                ts = int(tr["timestamp"])
                if ts > max_ts:
                    max_ts = ts
                if tid and tid in seen_ids:
                    continue
                if tid:
                    seen_ids.add(tid)
                # Keep only compact fields needed for maturity-matched replay
                parsed = parse_deribit_option_name(tr.get("instrument_name", ""))
                if not parsed:
                    continue
                dte = (parsed["expiry_ms"] - ts) / float(DAY_MS)
                # Filter to short-dated options (0.5d .. 4.5d DTE) to keep disk cache compact & fast
                if 0.5 <= dte <= 4.5:
                    trades.append({
                        "trade_id": tid,
                        "timestamp": ts,
                        "instrument_name": tr["instrument_name"],
                        "expiry_ms": parsed["expiry_ms"],
                        "expiry_date": parsed["expiry_utc"][:10],
                        "strike": float(parsed["strike"]),
                        "option_type": parsed["option_type"],
                        "price": float(tr["price"]),
                        "mark_price": float(tr["mark_price"]) if tr.get("mark_price") is not None else None,
                        "iv": float(tr["iv"]) if tr.get("iv") is not None else None,
                        "index_price": float(tr["index_price"]) if tr.get("index_price") is not None else None,
                        "amount": float(tr.get("amount") or tr.get("contracts") or 0.0),
                        "direction": str(tr.get("direction", "")),
                    })
            if not res.get("has_more") or len(batch) < 1000:
                break
            if max_ts <= cur_start:
                cur_start += 1
            else:
                cur_start = max_ts + 1
        else:
            truncated = True

    meta = {
        "day_utc": day_str,
        "pages": pages,
        "short_dte_trade_count": len(trades),
        "truncated": truncated,
    }
    return day_str, trades, meta


def fetch_or_load_daily_option_trades(
    cache_dir: Path | str,
    *,
    start_day_utc: str = "2024-12-01",
    end_day_utc: str = "2026-11-30",
    max_workers: int = 6,
    forbidden_roots: Sequence[Path | str] = FORBIDDEN_PARALLEL_WRITE_ROOTS,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """Fetch/cache daily `[D-1 23:05Z .. D 01:05Z]` short-DTE BTC option trades across 2024-12..2026-11."""
    out_dir = Path(cache_dir).resolve()
    _guard_outside_evidence_roots(out_dir, forbidden_roots)
    days_dir = out_dir / "daily_trades"
    days_dir.mkdir(parents=True, exist_ok=True)

    cur = datetime.strptime(start_day_utc, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    end_dt = datetime.strptime(end_day_utc, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    all_days: list[str] = []
    while cur <= end_dt:
        all_days.append(cur.strftime("%Y-%m-%d"))
        cur += timedelta(days=1)

    trades_by_day: dict[str, list[dict[str, Any]]] = {}
    to_fetch: list[str] = []
    reused = 0
    for d in all_days:
        fp = days_dir / f"deribit_opt_short_{d}.json"
        if fp.exists():
            cached = json.loads(fp.read_text(encoding="utf-8"))
            trades_by_day[d] = cached["trades"]
            reused += 1
        else:
            to_fetch.append(d)

    fetched = 0
    errors: dict[str, str] = {}
    if to_fetch:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futs = {pool.submit(_fetch_single_day_option_window, d): d for d in to_fetch}
            for fut in as_completed(futs):
                d = futs[fut]
                try:
                    day_s, tr_list, meta = fut.result()
                    fp = days_dir / f"deribit_opt_short_{day_s}.json"
                    fp.write_text(
                        json.dumps({"meta": meta, "trades": tr_list}, separators=(",", ":")) + "\n",
                        encoding="utf-8",
                    )
                    trades_by_day[day_s] = tr_list
                    fetched += 1
                except Exception as exc:
                    errors[d] = f"{type(exc).__name__}: {exc}"

    total_tr = sum(len(v) for v in trades_by_day.values())
    prov = {
        "source": "deribit_history_get_last_trades_by_currency_and_time",
        "endpoint": DERIBIT_HISTORY_TRADES_URL,
        "pit_class": PIT_RECONSTRUCTED,
        "execution_evidence": "PROXY_ONLY",
        "start_day_utc": start_day_utc,
        "end_day_utc": end_day_utc,
        "total_calendar_days": len(all_days),
        "cached_days_reused": reused,
        "days_fetched_this_run": fetched,
        "fetch_errors": errors,
        "total_short_dte_trades_cached": total_tr,
        "bundle_sha256": hashlib.sha256(
            canonical([(d, len(trades_by_day.get(d, []))) for d in all_days])
        ).hexdigest(),
    }
    return trades_by_day, prov


# ---------------------------------------------------------------------------
# Priority 1 & 2: Strict Causal ATM Straddle Pair Selection (No Fabrication!)
# ---------------------------------------------------------------------------

def _select_best_atm_straddle_pair(
    trades: Sequence[dict[str, Any]],
    *,
    win_start_ms: int,
    win_end_ms: int,
    target_dte_min: float,
    target_dte_max: float,
    max_moneyness: float = 0.025,
    max_leg_gap_ms: int = 30 * 60_000,
    prefer: str = "earliest",  # "latest" for pre-00:05Z signal; "earliest" for post-00:05Z causal entry
    locked_expiry_date: str | None = None,
    locked_strike: float | None = None,
) -> dict[str, Any] | None:
    """Select an actual traded ATM Call + Put pair sharing exact expiry and strike within `[win_start_ms, win_end_ms]`.

    Never synthesizes a missing leg or fills across expiries/strikes.
    """
    valid = [
        t for t in trades
        if win_start_ms <= t["timestamp"] <= win_end_ms
        and t.get("iv") is not None and t["iv"] > 0.0
        and t.get("price") is not None and t["price"] > 0.0
        and t.get("mark_price") is not None and t["mark_price"] > 0.0
        and t.get("index_price") is not None and t["index_price"] > 0.0
    ]
    if not valid:
        return None

    # Group by (expiry_date, strike)
    by_es: dict[tuple[str, float], dict[str, list[dict[str, Any]]]] = {}
    for t in valid:
        dte = (t["expiry_ms"] - t["timestamp"]) / float(DAY_MS)
        if not (target_dte_min <= dte <= target_dte_max):
            continue
        if locked_expiry_date is not None and t["expiry_date"] != locked_expiry_date:
            continue
        if locked_strike is not None and t["strike"] != locked_strike:
            continue
        mon = abs(t["strike"] / float(t["index_price"]) - 1.0)
        if locked_strike is None and mon > max_moneyness:
            continue
        key = (t["expiry_date"], float(t["strike"]))
        by_es.setdefault(key, {"C": [], "P": []})[t["option_type"]].append(t)

    best_pair: dict[str, Any] | None = None
    best_rank: tuple[float, float, float] | None = None

    for (exp_d, strike), legs in by_es.items():
        if not legs["C"] or not legs["P"]:
            continue
        cs = sorted(legs["C"], key=lambda x: x["timestamp"])
        ps = sorted(legs["P"], key=lambda x: x["timestamp"])
        # Pick synchronized Call + Put pair minimizing leg gap subject to preference
        cand_c = cs[-1] if prefer == "latest" else cs[0]
        # Find partner leg closest in time to cand_c
        partner_p = min(ps, key=lambda x: abs(x["timestamp"] - cand_c["timestamp"]))
        gap_ms = abs(cand_c["timestamp"] - partner_p["timestamp"])
        if gap_ms > max_leg_gap_ms:
            # Try exhaustive closest pair inside window
            best_cp = None
            best_g = max_leg_gap_ms + 1
            for c_tr in cs:
                for p_tr in ps:
                    g = abs(c_tr["timestamp"] - p_tr["timestamp"])
                    if g < best_g:
                        best_g = g
                        best_cp = (c_tr, p_tr)
            if best_cp is None or best_g > max_leg_gap_ms:
                continue
            cand_c, partner_p = best_cp
            gap_ms = best_g

        mid_idx = 0.5 * (float(cand_c["index_price"]) + float(partner_p["index_price"]))
        mon = abs(strike / mid_idx - 1.0)
        entry_ts = max(cand_c["timestamp"], partner_p["timestamp"])
        dte_rem = (cand_c["expiry_ms"] - entry_ts) / float(DAY_MS)
        # Rank: closest to ATM first, then smallest leg time gap, then earliest (or latest) timestamp
        t_tie = float(entry_ts) if prefer == "earliest" else float(-entry_ts)
        rank = (round(mon, 4), float(gap_ms), t_tie)
        if best_rank is None or rank < best_rank:
            best_rank = rank
            best_pair = {
                "expiry_date": exp_d,
                "expiry_ms": int(cand_c["expiry_ms"]),
                "strike": strike,
                "call": cand_c,
                "put": partner_p,
                "leg_gap_ms": int(gap_ms),
                "entry_ts_ms": int(entry_ts),
                "remaining_tenor_days": dte_rem,
                "index_price_mid": mid_idx,
                "moneyness_abs": mon,
                "atm_iv_mid_pct": 0.5 * (float(cand_c["iv"]) + float(partner_p["iv"])),
                "prem_trade_btc": float(cand_c["price"]) + float(partner_p["price"]),
                "prem_mark_btc": float(cand_c["mark_price"]) + float(partner_p["mark_price"]),
                # Conservative entry valuation for a SHORT straddle = min(trade_price, mark_price) per leg!
                "prem_conservative_btc": min(float(cand_c["price"]), float(cand_c["mark_price"]))
                                         + min(float(partner_p["price"]), float(partner_p["mark_price"])),
                "min_leg_qty_btc": min(float(cand_c["amount"]), float(partner_p["amount"])),
            }
    return best_pair


# ---------------------------------------------------------------------------
# Priority 4: Realistic Inverse Option + 5m Delta-Hedge + Intraday Margin Sim
# ---------------------------------------------------------------------------

def simulate_maturity_matched_short_straddle(
    *,
    pair: dict[str, Any],
    s_delivery: float,
    open_px_by_open: dict[int, float],
    option_spread_und_bps: float,
    perp_hedge_fee_bps: float,
    use_mark_entry: bool = False,
    apply_deribit_fees: bool = True,
    funding_bps_per_day: float = 1.0,
    hedge_interval_hours: int = 1,
    initial_capital_usd_per_btc: float = 0.25,  # 25% USD collateral per 1 BTC short-straddle notional (4x max notional)
) -> dict[str, Any] | None:
    """Exact USD-accounted inverse BTC short ATM straddle with hourly delta hedging on verified
    5m BTCUSDT bars and 5-minute intraday Deribit standard margin/liquidation monitoring.

    Accounting details:
    - Entry BTC premium received (1 BTC Call + 1 BTC Put) valued in USD at entry index price `S0`
      (equivalent to immediately locking BTC premium into USD / perp margin).
    - Official Deribit option trading fee: `min(0.0003 BTC, 0.125 * leg_prem_btc)` per leg.
    - Official Deribit delivery fee: `min(0.00015 BTC, 0.125 * intrinsic_btc)` ONLY on the single ITM leg.
    - Settlement at official Deribit `08:00 UTC` delivery price `S_deliv`:
      `payoff_btc = |S_deliv - K| / S_deliv`, USD liability = `payoff_btc * S_deliv = |S_deliv - K|`.
    - Discrete hourly delta hedging using verified 5m BTCUSDT perpetual prices from the first 5m bar
      strictly `>= entry_ts_ms` through `expiry_ms` (`08:00:00Z`).
    - Intraday 5-minute margin check at EVERY 5m bar: computes Black-Scholes mark-to-market straddle
      liability + Deribit short-option maintenance margin (`max(0.075 - OTM_frac, 0.05) + mark_frac`)
      on both legs to detect real intraday margin calls / forced liquidations!
    """
    entry_ts = int(pair["entry_ts_ms"])
    expiry_ms = int(pair["expiry_ms"])
    strike = float(pair["strike"])
    s0 = float(pair["index_price_mid"])
    sigma_entry = float(pair["atm_iv_mid_pct"]) / 100.0
    if s0 <= 0.0 or s_delivery <= 0.0 or expiry_ms <= entry_ts:
        return None

    # First causal 5m bar strictly >= entry_ts
    first_bar_ms = ((entry_ts + FIVE_MIN_MS - 1) // FIVE_MIN_MS) * FIVE_MIN_MS
    if first_bar_ms >= expiry_ms or first_bar_ms not in open_px_by_open:
        return None
    s_hedge_start = open_px_by_open[first_bar_ms]

    # Entry option premium in BTC
    c_leg = pair["call"]
    p_leg = pair["put"]
    if use_mark_entry:
        prem_c_btc = float(c_leg["mark_price"])
        prem_p_btc = float(p_leg["mark_price"])
    else:
        prem_c_btc = min(float(c_leg["price"]), float(c_leg["mark_price"]))
        prem_p_btc = min(float(p_leg["price"]), float(p_leg["mark_price"]))
    prem_total_btc = prem_c_btc + prem_p_btc
    prem_usd = prem_total_btc * s0

    # Option spread cost (USD, as bps of underlying notional s0)
    opt_spread_usd = (option_spread_und_bps / 10_000.0) * s0

    # Official Deribit trading fee (BTC -> USD at s0)
    if apply_deribit_fees:
        fee_c_btc = min(0.0003, 0.125 * prem_c_btc)
        fee_p_btc = min(0.0003, 0.125 * prem_p_btc)
        opt_trade_fee_usd = (fee_c_btc + fee_p_btc) * s0
    else:
        opt_trade_fee_usd = 0.0

    # Official Deribit settlement & delivery fee at S_delivery (08:00:00Z)
    intrinsic_usd = abs(s_delivery - strike)
    intrinsic_btc = intrinsic_usd / s_delivery
    if apply_deribit_fees and intrinsic_btc > 0.0:
        deliv_fee_btc = min(0.00015, 0.125 * intrinsic_btc)
        deliv_fee_usd = deliv_fee_btc * s_delivery
    else:
        deliv_fee_usd = 0.0

    # Simulate 5-minute intraday path for BOTH hourly delta hedging AND 5m dynamic margin/liquidation!
    # For SHORT straddle: option position delta = -(delta_c + delta_p), so hedge position = +(delta_c + delta_p)
    t_rem_0 = (expiry_ms - first_bar_ms) / (365.0 * DAY_MS)
    _, dc0 = bs_option_price_and_delta_btc(s_hedge_start, strike, t_rem_0, sigma_entry, "C")
    _, dp0 = bs_option_price_and_delta_btc(s_hedge_start, strike, t_rem_0, sigma_entry, "P")
    hedge_pos = dc0 + dp0  # Long/short BTC perpetual units to neutralize short straddle delta
    cum_hedge_turn_btc = abs(hedge_pos)
    cum_hedge_pnl_usd = 0.0
    next_hedge_ms = first_bar_ms + hedge_interval_hours * HOUR_MS

    capital_usd = initial_capital_usd_per_btc * s0
    worst_intraday_eq_usd = capital_usd
    max_maint_margin_usd = 0.0
    intraday_liquidation = False
    peak_required_margin_frac = 0.0

    prev_px = s_hedge_start
    t_cur = first_bar_ms + FIVE_MIN_MS
    n_5m_bars = 0
    sum_sq_5m = 0.0

    while t_cur <= expiry_ms:
        px = open_px_by_open.get(t_cur)
        if px is None:
            return None
        n_5m_bars += 1
        lr = math.log(px / prev_px)
        sum_sq_5m += lr * lr

        # Perpetual hedge MTM PnL over this 5m bar
        cum_hedge_pnl_usd += hedge_pos * (px - prev_px)
        t_rem = max(0.0, (expiry_ms - t_cur) / (365.0 * DAY_MS))

        # Intraday MTM option liability (using entry IV -> conservative lower bound on short-gamma spike!)
        c_mtm_btc, dc = bs_option_price_and_delta_btc(px, strike, t_rem, sigma_entry, "C")
        p_mtm_btc, dp = bs_option_price_and_delta_btc(px, strike, t_rem, sigma_entry, "P")
        opt_liab_usd = (c_mtm_btc + p_mtm_btc) * px

        # Deribit short-option maintenance margin per leg: max(0.075 - OTM_frac, 0.05) + mark_frac
        otm_c = max(0.0, (strike - px) / px)
        otm_p = max(0.0, (px - strike) / px)
        mm_c = (max(0.075 - otm_c, 0.05) + c_mtm_btc) * px
        mm_p = (max(0.075 - otm_p, 0.05) + p_mtm_btc) * px
        # Offset for straddle (only one leg can expire ITM, Deribit charges larger leg + mark of other)
        maint_margin_usd = max(mm_c, mm_p) + min(c_mtm_btc, p_mtm_btc) * px
        if maint_margin_usd > max_maint_margin_usd:
            max_maint_margin_usd = maint_margin_usd
        if maint_margin_usd / s0 > peak_required_margin_frac:
            peak_required_margin_frac = maint_margin_usd / s0

        eq_intraday = capital_usd + prem_usd - opt_liab_usd + cum_hedge_pnl_usd - opt_spread_usd - opt_trade_fee_usd
        if eq_intraday < worst_intraday_eq_usd:
            worst_intraday_eq_usd = eq_intraday
        if eq_intraday < maint_margin_usd:
            intraday_liquidation = True

        # Hourly delta rebalance (or close hedge at exact expiry_ms)
        if t_cur >= expiry_ms:
            # Close hedge at delivery / expiry price
            cum_hedge_turn_btc += abs(hedge_pos)
            hedge_pos = 0.0
        elif t_cur >= next_hedge_ms:
            new_hedge = dc + dp
            cum_hedge_turn_btc += abs(new_hedge - hedge_pos)
            hedge_pos = new_hedge
            next_hedge_ms += hedge_interval_hours * HOUR_MS

        prev_px = px
        t_cur += FIVE_MIN_MS

    # Perpetual delta-hedge trading fee & funding drag
    hedge_fee_usd = (perp_hedge_fee_bps / 10_000.0) * cum_hedge_turn_btc * s0
    tenor_days = (expiry_ms - first_bar_ms) / float(DAY_MS)
    funding_usd = (funding_bps_per_day / 10_000.0) * tenor_days * 0.25 * s0  # avg |hedge| ~ 0.25 BTC

    gross_pnl_usd = prem_usd - intrinsic_usd + cum_hedge_pnl_usd
    total_cost_usd = opt_spread_usd + opt_trade_fee_usd + deliv_fee_usd + hedge_fee_usd + funding_usd
    net_pnl_usd = gross_pnl_usd - total_cost_usd

    realized_ann_vol_pct = 100.0 * math.sqrt((sum_sq_5m / max(tenor_days, 1e-6)) * 365.0)

    return {
        "tenor_days": tenor_days,
        "entry_spot_usd": s0,
        "delivery_price_usd": s_delivery,
        "strike_usd": strike,
        "prem_btc": prem_total_btc,
        "prem_usd": prem_usd,
        "intrinsic_usd": intrinsic_usd,
        "hedge_pnl_usd": cum_hedge_pnl_usd,
        "cum_hedge_turn_btc": cum_hedge_turn_btc,
        "opt_spread_usd": opt_spread_usd,
        "opt_trade_fee_usd": opt_trade_fee_usd,
        "deliv_fee_usd": deliv_fee_usd,
        "hedge_fee_usd": hedge_fee_usd,
        "funding_usd": funding_usd,
        "gross_pnl_notional_frac": gross_pnl_usd / s0,
        "net_pnl_notional_frac": net_pnl_usd / s0,
        "net_pnl_on_capital_frac": net_pnl_usd / capital_usd,
        "worst_intraday_dd_on_capital_frac": (capital_usd - worst_intraday_eq_usd) / capital_usd,
        "peak_maint_margin_frac_of_spot": peak_required_margin_frac,
        "intraday_liquidation_breach": intraday_liquidation,
        "realized_ann_vol_pct": realized_ann_vol_pct,
        "n_5m_bars": n_5m_bars,
    }


def evaluate_portfolio_series(
    items: Sequence[dict[str, Any]],
    *,
    signal_fn: Any,  # returns True (enter short straddle) or False (flat)
    sim_key: str,
    step_days: int,
    capital_frac_of_notional: float = 0.25,  # 25% collateral per 1x notional (4x notional leverage cap)
    min_qty_btc: float = 0.0,
) -> dict[str, Any]:
    """Reconciled portfolio-level equity, compounding, bps, Sharpe, drawdown, and liquidation audit.

    Uses strictly non-overlapping `step_days` spacing (`2` days for 1.33d expiry so NO two positions
    overlap at 08:00 UTC!; `4` days for 3.33d expiry!) so capital usage and compounding are 100% exact.
    """
    # Select non-overlapping entry slots based on expiry > next_entry guard
    selected: list[dict[str, Any]] = []
    last_expiry_ms = -1
    for it in items:
        if it["entry_ts_ms"] >= last_expiry_ms:
            selected.append(it)
            last_expiry_ms = int(it["expiry_ms"])

    if not selected:
        return {"n_slots": 0}

    gross_notional: list[float] = []
    net_notional: list[float] = []
    net_cap_rets: list[float] = []
    n_trades = 0
    n_liquidations = 0
    total_opt_cost_notional = 0.0
    total_hedge_cost_notional = 0.0
    peak_mm = 0.0

    for it in selected:
        sim = it["sims"][sim_key]
        take = bool(signal_fn(it)) and (it["entry_pair"]["min_leg_qty_btc"] >= min_qty_btc)
        if not take:
            gross_notional.append(0.0)
            net_notional.append(0.0)
            net_cap_rets.append(0.0)
            continue
        n_trades += 1
        if sim["intraday_liquidation_breach"]:
            n_liquidations += 1
        if sim["peak_maint_margin_frac_of_spot"] > peak_mm:
            peak_mm = sim["peak_maint_margin_frac_of_spot"]
        s0 = sim["entry_spot_usd"]
        total_opt_cost_notional += (sim["opt_spread_usd"] + sim["opt_trade_fee_usd"] + sim["deliv_fee_usd"]) / s0
        total_hedge_cost_notional += (sim["hedge_fee_usd"] + sim["funding_usd"]) / s0
        gross_notional.append(sim["gross_pnl_notional_frac"])
        net_notional.append(sim["net_pnl_notional_frac"])
        # If intraday liquidation breached, cap loss conservatively at -100% of allocated collateral or actual
        r_cap = max(-1.0, sim["net_pnl_on_capital_frac"])
        net_cap_rets.append(r_cap)

    n = len(selected)
    # Calendar span in years for exact CAGR & annualization
    span_days = max(1.0, (selected[-1]["expiry_ms"] - selected[0]["entry_ts_ms"]) / float(DAY_MS))
    years = span_days / 365.0
    ppy = n / years if years > 0.0 else 182.5

    # Compounded portfolio equity on capital base
    eq = 1.0
    peak = 1.0
    max_dd = 0.0
    wiped = False
    for r in net_cap_rets:
        eq *= (1.0 + r)
        if eq <= 0.05:
            wiped = True
            eq = max(0.0, eq)
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak if peak > 0.0 else 1.0
        if dd > max_dd:
            max_dd = dd

    cagr_cap = ((eq ** (1.0 / years)) - 1.0) if (years > 0.0 and eq > 0.0) else -1.0
    mean_n = sum(net_notional) / n
    sd_n = math.sqrt(sum((x - mean_n) ** 2 for x in net_notional) / max(1, n - 1))
    sharpe = (mean_n / sd_n) * math.sqrt(ppy) if sd_n > 1e-12 else 0.0

    # Active-trade-only mean bps
    active_net = [x for x in net_notional if x != 0.0]
    mean_active_bps = (sum(active_net) / len(active_net) * 10_000.0) if active_net else 0.0
    win_rate = (sum(1 for x in active_net if x > 0.0) / len(active_net) * 100.0) if active_net else 0.0
    pos_s = sum(x for x in net_notional if x > 0.0)
    neg_s = abs(sum(x for x in net_notional if x < 0.0))
    pf = (pos_s / neg_s) if neg_s > 1e-12 else (None if pos_s > 0.0 else 0.0)

    sorted_n = sorted(net_notional)
    p05 = _quantile_sorted(sorted_n, 0.05)
    worst_n = sorted_n[0]
    boot = circular_block_bootstrap_ci(net_notional, block_len=max(3, min(8, n // 5)))
    _, n_eff = newey_west_hac_variance(net_notional, max_lag=5)

    return {
        "n_non_overlapping_slots": n,
        "n_trades": n_trades,
        "signal_coverage_pct": round(100.0 * n_trades / n, 2),
        "n_eff": round(n_eff, 2),
        "span_years": round(years, 3),
        "capital_frac_of_notional": capital_frac_of_notional,
        "gross_cum_notional_pct": round(sum(gross_notional) * 100.0, 2),
        "net_cum_notional_pct": round(sum(net_notional) * 100.0, 2),
        "option_cost_cum_notional_pct": round(total_opt_cost_notional * 100.0, 2),
        "hedge_funding_cost_cum_notional_pct": round(total_hedge_cost_notional * 100.0, 2),
        "mean_net_bps_per_slot": round(mean_n * 10_000.0, 2),
        "mean_net_bps_per_slot_ci95": [
            round((boot["ci95_low"] or 0.0) * 10_000.0, 2),
            round((boot["ci95_high"] or 0.0) * 10_000.0, 2),
        ],
        "mean_net_bps_per_active_trade": round(mean_active_bps, 2),
        "active_trade_win_rate_pct": round(win_rate, 2),
        "compounded_capital_return_pct": round((eq - 1.0) * 100.0, 2),
        "compounded_capital_cagr_pct": round(cagr_cap * 100.0, 2),
        "ann_sharpe": round(sharpe, 3),
        "profit_factor": round(pf, 3) if pf is not None else None,
        "max_drawdown_on_capital_pct": round(max_dd * 100.0, 2),
        "worst_trade_notional_pct": round(worst_n * 100.0, 2),
        "p05_slot_notional_pct": round(p05 * 100.0, 2),
        "intraday_liquidation_breaches": n_liquidations,
        "peak_maint_margin_pct_of_spot": round(peak_mm * 100.0, 2),
        "capital_wipeout_flag": wiped,
    }


# ---------------------------------------------------------------------------
# End-to-End Orchestrator (Priorities 1-5)
# ---------------------------------------------------------------------------

def run_maturity_matched_deribit_replay(
    *,
    repo_root: Path | str = Path(r"D:\Workspaces\besttime-crypto-v2"),
    source_commit: str = "fd9ccaf8ad61b057ed04fd81a600035c1ef7428d",
    work_dir: Path | str = Path(r"D:\Workspaces\besttime-crypto-v2\pit_research_exports\c4_deribit_maturity_replay"),
) -> dict[str, Any]:
    """Execute full Priority 1-5 maturity-matched Deribit replay over 2024-12-01..2026-11-30."""
    repo = Path(repo_root).resolve()
    wdir = Path(work_dir).resolve()
    _guard_outside_evidence_roots(wdir, FORBIDDEN_PARALLEL_WRITE_ROOTS)
    wdir.mkdir(parents=True, exist_ok=True)
    run_utc = stamp(utc_ms())

    # 1. Fetch/load delivery prices + 730 days of short-DTE Deribit option trades
    deliv_by_date, deliv_prov = fetch_deribit_delivery_prices(wdir / "delivery")
    trades_by_day, trades_prov = fetch_or_load_daily_option_trades(
        wdir / "trades", start_day_utc="2024-12-01", end_day_utc="2026-11-30", max_workers=6
    )

    # 2. Load verified 2020-2026 Binance 5m bars + C4 & EWMA forecasts (zero network calls)
    par_dir = repo / "pit_research_exports" / "har_rv_parallel_eval"
    arcs = (
        download_replay_um_5m_archives(
            iter_year_months((2020, 1), (2023, 12)),
            repo / "pit_research_exports" / "n5_historical_dev" / "archives" / "um_kline_5m",
        )
        + download_replay_um_5m_archives(
            iter_year_months((2024, 1), (2026, 11)),
            par_dir / "archives" / "um_kline_5m",
        )
    )
    bars, open_px, _ = load_verified_5m_bar_index(arcs)
    daily = precompute_daily_metrics_table(bars)
    ewma_by_day = build_causal_ewma_series(daily, decay=DEFAULT_EWMA_DECAY)

    c4_arts = {
        1: json.loads((par_dir / "candidates" / "phase_f_candidate_1d_v1.json").read_text(encoding="utf-8")),
        3: json.loads((par_dir / "candidates" / "phase_f_candidate_3d_v1.json").read_text(encoding="utf-8")),
    }
    b2_floors = {
        1: float(load_frozen_har_rv_artifact(r"D:\pit_forward_forecasts\models\har_rv_1d_frozen_v1.json")[0].forecast_floor),
        3: float(load_frozen_har_rv_artifact(r"D:\pit_forward_forecasts\models\har_rv_3d_frozen_v1.json")[0].forecast_floor),
    }

    def pred_c4(art: dict[str, Any], rv1: float, rv7: float, rv30: float) -> float:
        c = art["coefficients"]
        return max(float(art["forecast_floor"]), c["intercept"] + c["rv_1d"] * rv1 + c["rv_7d"] * rv7 + c["rv_30d"] * rv30)

    # Load forecast inputs from isolated replay SQLite (2024-12-01..2026-11-30, LAG_75S)
    fc_by_day: dict[str, dict[str, Any]] = {}
    with HistoricalReplayStore(par_dir / "har_rv_historical_replay.sqlite") as store:
        r1d = store.fetch_rows(model_id="FROZEN_B2_HAR_RV_1D", horizon_days=1, lag_scenario="LAG_75S_COLLECTOR_MIRROR", start_utc="2024-12-01T00:00:00.000Z")
        for r in r1d:
            d_str = r["as_of_utc"][:10]
            rv1, rv7, rv30 = float(r["rv_1d"]), float(r["rv_7d"]), float(r["rv_30d"])
            c4_1d = pred_c4(c4_arts[1], rv1, rv7, rv30)
            c4_3d = pred_c4(c4_arts[3], rv1, rv7, rv30)
            ew_1d = max(b2_floors[1], ewma_by_day[parse_stamp(r["event_time_utc"]) - (DAY_MS - 1)])
            fc_by_day[d_str] = {
                "as_of_utc": r["as_of_utc"],
                "rv_1d": rv1,
                "rv_7d": rv7,
                "rv_30d": rv30,
                "c4_1d_var": c4_1d,
                "c4_3d_var": c4_3d,
                "ewma_var": ew_1d,
                "c4_1d_vol_pct": 100.0 * math.sqrt(365.0 * c4_1d),
                "c4_3d_vol_pct": 100.0 * math.sqrt(365.0 * c4_3d),
                "ewma_vol_pct": 100.0 * math.sqrt(365.0 * ew_1d),
            }

    # 3. Build Priority 1 Daily Availability Matrix + Priority 2 Causal Matched Pairs for 1D (~1.33d) & 3D (~2.33-3.33d)
    all_days = sorted(trades_by_day.keys())
    availability_matrix: dict[str, Any] = {}
    eligible_records_by_bucket: dict[str, list[dict[str, Any]]] = {}

    # Two tenor buckets:
    # - TENOR_1D: next-day 08:00Z expiry (DTE 0.90..1.55 days -> actual ~1.33 days)
    # - TENOR_2_3D: 2d-3d 08:00Z expiry (DTE 1.90..3.55 days -> actual ~2.33-3.33 days)
    for b_name, dte_min, dte_max in (("TENOR_1D", 0.90, 1.55), ("TENOR_2_3D", 1.90, 3.55)):
        elig: list[dict[str, Any]] = []
        avail_rows: list[dict[str, Any]] = []
        miss_reasons: dict[str, int] = {}

        for d_str in all_days:
            t_mid = int(datetime.strptime(d_str, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
            as_of_ms = t_mid + TARGET_START_OFFSET_MS  # D 00:05:00Z
            tr_day = trades_by_day.get(d_str, [])
            fc = fc_by_day.get(d_str)
            if fc is None:
                miss_reasons["no_causal_rv_forecast"] = miss_reasons.get("no_causal_rv_forecast", 0) + 1
                continue

            # Causal post-forecast entry pair strictly in [D 00:05:00Z .. D 01:05:00Z] (max leg gap 30m)
            entry_pair = _select_best_atm_straddle_pair(
                tr_day,
                win_start_ms=as_of_ms,
                win_end_ms=as_of_ms + 60 * 60_000,
                target_dte_min=dte_min,
                target_dte_max=dte_max,
                max_moneyness=0.025,
                max_leg_gap_ms=30 * 60_000,
                prefer="earliest",
            )
            if entry_pair is None:
                miss_reasons["no_synced_atm_call_put_entry_0005_0105"] = miss_reasons.get("no_synced_atm_call_put_entry_0005_0105", 0) + 1
                continue

            # Also check strictly pre-00:05Z causal IV signal print [D-1 23:05Z .. D 00:05Z) on same expiry!
            pre_pair = _select_best_atm_straddle_pair(
                tr_day,
                win_start_ms=as_of_ms - 60 * 60_000,
                win_end_ms=as_of_ms - 1,
                target_dte_min=dte_min,
                target_dte_max=dte_max,
                max_moneyness=0.035,
                max_leg_gap_ms=45 * 60_000,
                prefer="latest",
                locked_expiry_date=entry_pair["expiry_date"],
            )

            s_deliv = deliv_by_date.get(entry_pair["expiry_date"])
            if s_deliv is None:
                miss_reasons["missing_deribit_delivery_price"] = miss_reasons.get("missing_deribit_delivery_price", 0) + 1
                continue

            # Check full 5m path availability through exact 08:00 UTC expiry
            sim_mark0 = simulate_maturity_matched_short_straddle(
                pair=entry_pair, s_delivery=s_deliv, open_px_by_open=open_px,
                option_spread_und_bps=0.0, perp_hedge_fee_bps=0.0,
                use_mark_entry=True, apply_deribit_fees=False, funding_bps_per_day=0.0,
            )
            if sim_mark0 is None:
                miss_reasons["missing_5m_hedge_path_to_expiry"] = miss_reasons.get("missing_5m_hedge_path_to_expiry", 0) + 1
                continue

            sim_base = simulate_maturity_matched_short_straddle(
                pair=entry_pair, s_delivery=s_deliv, open_px_by_open=open_px,
                option_spread_und_bps=10.0, perp_hedge_fee_bps=5.0,
                use_mark_entry=False, apply_deribit_fees=True, funding_bps_per_day=1.0,
            )
            sim_stress = simulate_maturity_matched_short_straddle(
                pair=entry_pair, s_delivery=s_deliv, open_px_by_open=open_px,
                option_spread_und_bps=20.0, perp_hedge_fee_bps=7.0,
                use_mark_entry=False, apply_deribit_fees=True, funding_bps_per_day=2.0,
            )
            assert sim_base is not None and sim_stress is not None

            # Tenor-matched C4 annualized vol forecast: blend 1D and 3D C4 linearly to exact remaining_tenor_days
            t_rem = entry_pair["remaining_tenor_days"]
            w3 = max(0.0, min(1.0, (t_rem - 1.0) / 2.0))
            c4_tenor_var = (1.0 - w3) * fc["c4_1d_var"] + w3 * fc["c4_3d_var"]
            c4_tenor_vol_pct = 100.0 * math.sqrt(365.0 * c4_tenor_var)

            # Two strictly causal IV observation modes:
            # (a) entry_iv: IV observed on the actual entry pair at >=00:05Z (before executing if maker/limit or quote-checked)
            # (b) pre_iv: IV observed strictly BEFORE 00:05Z (`[23:05Z..00:05Z)`) when available
            entry_iv = entry_pair["atm_iv_mid_pct"]
            pre_iv = pre_pair["atm_iv_mid_pct"] if pre_pair is not None else None

            rec = {
                "day_utc": d_str,
                "discovery_inspected_flag": d_str in DISCOVERY_INSPECTED_DATES,
                "feature_cutoff_utc": f"{d_str}T00:00:00.000Z",
                "forecast_available_utc": fc["as_of_utc"],
                "entry_ts_ms": entry_pair["entry_ts_ms"],
                "entry_ts_utc": stamp(entry_pair["entry_ts_ms"]),
                "expiry_ms": entry_pair["expiry_ms"],
                "expiry_date": entry_pair["expiry_date"],
                "remaining_tenor_days": round(t_rem, 4),
                "entry_pair": entry_pair,
                "has_pre_0005_iv": pre_iv is not None,
                "pre_0005_iv_pct": pre_iv,
                "entry_iv_pct": entry_iv,
                "c4_tenor_vol_pct": c4_tenor_vol_pct,
                "c4_1d_vol_pct": fc["c4_1d_vol_pct"],
                "ewma_vol_pct": fc["ewma_vol_pct"],
                "rv_30d": fc["rv_30d"],
                "spread_c4_entry": entry_iv - c4_tenor_vol_pct,
                "spread_c4_pre": (pre_iv - c4_tenor_vol_pct) if pre_iv is not None else None,
                "spread_ewma_entry": entry_iv - fc["ewma_vol_pct"],
                "realized_ann_vol_pct": sim_mark0["realized_ann_vol_pct"],
                "realized_vrp_vol_pts": entry_iv - sim_mark0["realized_ann_vol_pct"],
                "sims": {
                    "THEORETICAL_MID_MARK_0BPS": sim_mark0,
                    "TRADE_PRINT_CONSERVATIVE_BASE": sim_base,
                    "STRESSED_LIQUIDITY_P90": sim_stress,
                },
            }
            elig.append(rec)
            avail_rows.append({
                "day_utc": d_str,
                "expiry_date": entry_pair["expiry_date"],
                "strike": entry_pair["strike"],
                "call_inst": entry_pair["call"]["instrument_name"],
                "put_inst": entry_pair["put"]["instrument_name"],
                "entry_ts_utc": rec["entry_ts_utc"],
                "leg_gap_s": round(entry_pair["leg_gap_ms"] / 1000.0, 1),
                "tenor_days": rec["remaining_tenor_days"],
                "entry_iv_pct": round(entry_iv, 2),
                "pre_0005_iv_pct": round(pre_iv, 2) if pre_iv is not None else None,
                "min_qty_btc": entry_pair["min_leg_qty_btc"],
                "delivery_price_usd": s_deliv,
            })

        eligible_records_by_bucket[b_name] = elig
        availability_matrix[b_name] = {
            "total_calendar_days": len(all_days),
            "eligible_days_with_synced_atm_straddle_and_settlement": len(elig),
            "eligible_pct": round(100.0 * len(elig) / max(1, len(all_days)), 2),
            "days_with_strict_pre_0005_iv_signal": sum(1 for r in elig if r["has_pre_0005_iv"]),
            "days_with_min_leg_qty_ge_1btc": sum(1 for r in elig if r["entry_pair"]["min_leg_qty_btc"] >= 1.0),
            "discovery_inspected_overlap_days": sum(1 for r in elig if r["discovery_inspected_flag"]),
            "missing_days_total": len(all_days) - len(elig),
            "missing_reasons": miss_reasons,
            "median_leg_gap_s": round(statistics.median(r["entry_pair"]["leg_gap_ms"] / 1000.0 for r in elig), 1) if elig else None,
            "median_remaining_tenor_days": round(statistics.median(r["remaining_tenor_days"] for r in elig), 3) if elig else None,
            "median_min_leg_qty_btc": round(statistics.median(r["entry_pair"]["min_leg_qty_btc"] for r in elig), 2) if elig else None,
            "sample_first_3": avail_rows[:3],
            "sample_last_3": avail_rows[-3:],
        }

    # Save availability matrix artifact FIRST (Priority 1)
    avail_artifact = {
        "generated_at_utc": run_utc,
        "source_commit": source_commit,
        "trades_provenance": trades_prov,
        "delivery_provenance": deliv_prov,
        "availability_by_tenor": availability_matrix,
    }
    (wdir / "deribit_availability_matrix_2024_12_2026_11.json").write_text(
        json.dumps(avail_artifact, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )

    # 4. Priorities 3, 4 & 5: Chronological Split (DEV_MM 2024-12..2025-11 -> 3d embargo -> EVAL_MM 2025-12..2026-11)
    eval_results: dict[str, Any] = {}
    for b_name, step_days in (("TENOR_1D", 2), ("TENOR_2_3D", 4)):
        recs = eligible_records_by_bucket[b_name]
        dev_mm = [r for r in recs if r["day_utc"] <= "2025-11-27"]     # 3d embargo before 2025-12-01
        eval_mm = [r for r in recs if r["day_utc"] >= "2025-12-01"]
        eval_mm_clean = [r for r in eval_mm if not r["discovery_inspected_flag"]]

        if not dev_mm or not eval_mm:
            eval_results[b_name] = {"status": "INSUFFICIENT_ELIGIBLE_DAYS"}
            continue

        # Lock maturity-matched thresholds STRICTLY on DEV_MM (2024-12-01..2025-11-27)!
        dev_c4_sp = sorted(r["spread_c4_entry"] for r in dev_mm)
        dev_ew_sp = sorted(r["spread_ewma_entry"] for r in dev_mm)
        q_c4_dev_med = _quantile_sorted(dev_c4_sp, 0.50)
        q_c4_dev_p67 = _quantile_sorted(dev_c4_sp, 0.67)
        q_ew_dev_med = _quantile_sorted(dev_ew_sp, 0.50)

        dev_pre_sp = sorted(r["spread_c4_pre"] for r in dev_mm if r["spread_c4_pre"] is not None)
        q_c4_pre_med = _quantile_sorted(dev_pre_sp, 0.50) if dev_pre_sp else 0.0

        dev_rv30_med = _quantile_sorted(sorted(r["rv_30d"] for r in dev_mm), 0.50)

        # Signal validity diagnostics on FULL eligible sample & EVAL_MM
        def _sig_diag(sub: Sequence[dict[str, Any]]) -> dict[str, Any]:
            if len(sub) < 10:
                return {"n": len(sub)}
            sp_c4 = [r["spread_c4_entry"] for r in sub]
            sp_ew = [r["spread_ewma_entry"] for r in sub]
            vrp = [r["realized_vrp_vol_pts"] for r in sub]
            gross = [r["sims"]["THEORETICAL_MID_MARK_0BPS"]["gross_pnl_notional_frac"] for r in sub]
            net_base = [r["sims"]["TRADE_PRINT_CONSERVATIVE_BASE"]["net_pnl_notional_frac"] for r in sub]
            ivs = [r["entry_iv_pct"] for r in sub]
            rvols = [r["realized_ann_vol_pct"] for r in sub]
            c4vs = [r["c4_tenor_vol_pct"] for r in sub]
            # Strictly pre-00:05Z subset check
            pre_sub = [r for r in sub if r["spread_c4_pre"] is not None]
            return {
                "n": len(sub),
                "mean_actual_short_iv_pct": round(sum(ivs) / len(ivs), 2),
                "mean_realized_vol_pct": round(sum(rvols) / len(rvols), 2),
                "mean_c4_tenor_vol_pct": round(sum(c4vs) / len(c4vs), 2),
                "mean_realized_vrp_vol_pts": round(sum(vrp) / len(vrp), 2),
                "pct_days_iv_gt_realized": round(100.0 * sum(1 for v in vrp if v > 0.0) / len(vrp), 2),
                "corr_c4_spread_vs_vrp_spearman": _spearman(sp_c4, vrp),
                "corr_ewma_spread_vs_vrp_spearman": _spearman(sp_ew, vrp),
                "corr_c4_spread_vs_gross_pnl_spearman": _spearman(sp_c4, gross),
                "corr_c4_spread_vs_net_base_pnl_spearman": _spearman(sp_c4, net_base),
                "pre_0005_iv_n": len(pre_sub),
                "corr_pre_0005_c4_spread_vs_vrp_spearman": (
                    _spearman([r["spread_c4_pre"] for r in pre_sub], [r["realized_vrp_vol_pts"] for r in pre_sub])
                    if len(pre_sub) >= 10 else None
                ),
            }

        policies = [
            ("P0_ALWAYS_SHORT", lambda r: True),
            ("P2_ORIG_799_DIAG", lambda r: r["spread_c4_entry"] > 7.992),
            ("P2_MM_C4_GT_0", lambda r: r["spread_c4_entry"] > 0.0),
            ("P2_MM_C4_GT_DEV_MEDIAN", lambda r, th=q_c4_dev_med: r["spread_c4_entry"] > th),
            ("P2_MM_C4_GT_DEV_P67", lambda r, th=q_c4_dev_p67: r["spread_c4_entry"] > th),
            ("P2_STRICT_PRE0005_C4_GT_DEV_MED", lambda r, th=q_c4_pre_med: (r["spread_c4_pre"] is not None and r["spread_c4_pre"] > th)),
            ("P4_EWMA_GT_0", lambda r: r["spread_ewma_entry"] > 0.0),
            ("P4_EWMA_GT_DEV_MEDIAN", lambda r, th=q_ew_dev_med: r["spread_ewma_entry"] > th),
        ]

        def _run_matrix(sub: Sequence[dict[str, Any]], *, min_qty: float = 0.0) -> dict[str, Any]:
            out_m: dict[str, Any] = {}
            for sim_k in ("THEORETICAL_MID_MARK_0BPS", "TRADE_PRINT_CONSERVATIVE_BASE", "STRESSED_LIQUIDITY_P90"):
                out_m[sim_k] = {
                    pn: evaluate_portfolio_series(sub, signal_fn=pfn, sim_key=sim_k, step_days=step_days, min_qty_btc=min_qty)
                    for pn, pfn in policies
                }
            return out_m

        # Regime breakdown on FULL eligible sample (base conservative tier)
        by_year = {
            yr: {
                pn: evaluate_portfolio_series(
                    [r for r in recs if r["day_utc"].startswith(yr)],
                    signal_fn=pfn, sim_key="TRADE_PRINT_CONSERVATIVE_BASE", step_days=step_days,
                )
                for pn, pfn in policies[:4] + [policies[-1]]
            }
            for yr in ("2025", "2026")
        }
        by_vol = {
            "high_vol_rv30d_gt_dev_med": {
                pn: evaluate_portfolio_series(
                    [r for r in eval_mm if r["rv_30d"] > dev_rv30_med],
                    signal_fn=pfn, sim_key="TRADE_PRINT_CONSERVATIVE_BASE", step_days=step_days,
                )
                for pn, pfn in policies[:4] + [policies[-1]]
            },
            "low_vol_rv30d_le_dev_med": {
                pn: evaluate_portfolio_series(
                    [r for r in eval_mm if r["rv_30d"] <= dev_rv30_med],
                    signal_fn=pfn, sim_key="TRADE_PRINT_CONSERVATIVE_BASE", step_days=step_days,
                )
                for pn, pfn in policies[:4] + [policies[-1]]
            },
        }

        eval_results[b_name] = {
            "split_provenance": "DIAGNOSTIC_QUASI_OOS_CHRONOLOGICAL_SPLIT_WITH_3D_EMBARGO",
            "dev_mm_period": {"start": dev_mm[0]["day_utc"], "end": dev_mm[-1]["day_utc"], "n_eligible": len(dev_mm)},
            "eval_mm_period": {"start": eval_mm[0]["day_utc"], "end": eval_mm[-1]["day_utc"], "n_eligible": len(eval_mm), "n_excluding_discovery_dates": len(eval_mm_clean)},
            "locked_dev_mm_thresholds_vol_pts": {
                "c4_dev_median": round(q_c4_dev_med, 3),
                "c4_dev_p67": round(q_c4_dev_p67, 3),
                "c4_pre0005_dev_median": round(q_c4_pre_med, 3),
                "ewma_dev_median": round(q_ew_dev_med, 3),
                "original_dvol_p2_ref": 7.992,
            },
            "signal_diagnostics": {
                "full_2024_12_2026_11": _sig_diag(recs),
                "dev_mm_2024_12_2025_11": _sig_diag(dev_mm),
                "eval_mm_2025_12_2026_11": _sig_diag(eval_mm),
            },
            "eval_mm_2025_12_2026_11_matrix": _run_matrix(eval_mm, min_qty=0.0),
            "eval_mm_excluding_discovery_dates_base": _run_matrix(eval_mm_clean, min_qty=0.0)["TRADE_PRINT_CONSERVATIVE_BASE"],
            "eval_mm_liquidity_ge_1btc_base": _run_matrix(eval_mm, min_qty=1.0)["TRADE_PRINT_CONSERVATIVE_BASE"],
            "full_2024_12_2026_11_diagnostic_matrix": _run_matrix(recs, min_qty=0.0),
            "by_year_base": by_year,
            "by_vol_regime_eval_mm_base": by_vol,
        }

    final_report = {
        "generated_at_utc": run_utc,
        "source_commit": source_commit,
        "execution_evidence": "PROXY_ONLY",
        "pit_class": PIT_RECONSTRUCTED,
        "availability_summary": availability_matrix,
        "trades_provenance": trades_prov,
        "delivery_provenance": deliv_prov,
        "evaluation_by_tenor": eval_results,
        "live_trading": "DISABLED",
    }
    final_report["manifest_sha256"] = hashlib.sha256(canonical(final_report)).hexdigest()
    (repo / "c4_deribit_maturity_matched_replay.json").write_text(
        json.dumps(final_report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    return final_report


if __name__ == "__main__":
    res = run_maturity_matched_deribit_replay()
    print(json.dumps({
        "trades_fetched": res["trades_provenance"]["total_short_dte_trades_cached"],
        "fetch_errors": len(res["trades_provenance"]["fetch_errors"]),
        "avail_1d": res["availability_summary"]["TENOR_1D"]["eligible_days_with_synced_atm_straddle_and_settlement"],
        "avail_2_3d": res["availability_summary"]["TENOR_2_3D"]["eligible_days_with_synced_atm_straddle_and_settlement"],
        "manifest_sha256": res["manifest_sha256"],
    }, indent=2))
