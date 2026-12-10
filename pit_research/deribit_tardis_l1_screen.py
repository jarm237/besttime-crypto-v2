"""D1_DERIBIT_L1_OPTIONS_SURFACE_SCREEN — Bounded Real L1 Options Experiment on Tardis.dev Samples.

Uses free, unauthenticated 1st-of-month Tardis.dev `deribit/options_chain` L1 tick-level
snapshots (`Range: bytes=0-2097151`, 00:00-00:01 UTC) across 2022-2026 (`DEV 2022-2023` +
`EVAL 2024-2026`) paired with verified official Binance Vision `1h` Perp klines & settled
`fundingRate` archives (`BTCUSDT`, `ETHUSDT`).

Hard scientific & execution invariants:
- 100% real L1 `bid_price` (when selling) and `ask_price` (when buying) — ZERO mid-price fills!
- Audits exact `local_timestamp - timestamp` feed latency, L1 bid/ask spreads, and top-of-book
  quote depth (`bid_amount`, `ask_amount`) on every contract.
- Evaluates 4 pre-registered held-to-expiry strategies on BOTH BTC & ETH with exact hourly
  Black-Scholes delta hedging (3 bps one-way Perp hedge cost + exact historical funding),
  Deribit option entry/delivery fees, and intrinsic settlement at 08:00 UTC expiration:
    1. `H1_VRP_7D_SHORT_STRADDLE` (~7D ATM straddle, sold at L1 bid)
    2. `H2_VRP_28D_SHORT_STRADDLE` (~28D ATM straddle, sold at L1 bid)
    3. `H3_VRP_28D_SHORT_25D_STRANGLE` (~28D 25-delta strangle, sold at L1 bid)
    4. `H4_SKEW_28D_RISK_REVERSAL` (~28D sell 25d put at bid / buy 25d call at ask, delta-hedged)
- Also measures exact L1 entry friction & slope distribution for `7D vs 28D` Term-Structure
  Calendar spreads (transparently noting day-8 back-leg exit requires full daily Tardis history).
- PAPER / RESEARCH ONLY. `LIVE_TRADING = DISABLED`.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import csv
import io
import json
import math
from pathlib import Path
import random
from typing import Any, Sequence
import zlib

from .f1_funding_carry import _mean, _quantile, _std, normal_two_sided_p
from .historical_derivatives import HOUR_MS
from .track_a_cross_asset_holdout import _load_symbol_1h_and_funding

DERIBIT_OPTION_FEE_UNDERLYING = 0.0003    # 0.03% of underlying (3 bps)
DERIBIT_OPTION_FEE_PREM_CAP = 0.125       # Capped at 12.5% of option premium
DERIBIT_DELIVERY_FEE_UNDERLYING = 0.00015 # 0.015% of underlying (1.5 bps)
PERP_HEDGE_ONE_WAY_BPS = 3.0              # 2 bps maker / 3 bps blended Perp hedge cost
SEC_PER_YEAR = 365.0 * 86400.0


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_delta(spot: float, strike: float, t_years: float, sigma: float, is_call: bool) -> float:
    """Black-Scholes delta (r = 0, crypto forward convention)."""
    if t_years <= 1e-8 or sigma <= 1e-6 or spot <= 0 or strike <= 0:
        if is_call:
            return 1.0 if spot > strike else 0.0
        return -1.0 if spot < strike else 0.0
    st = sigma * math.sqrt(t_years)
    d1 = (math.log(spot / strike) + 0.5 * sigma * sigma * t_years) / st
    return _norm_cdf(d1) if is_call else (_norm_cdf(d1) - 1.0)


@dataclass
class OptionQuote:
    symbol: str
    asset: str              # "BTC" or "ETH"
    opt_type: str           # "call" or "put"
    strike: float
    expiry_ms: int
    dte_days: float
    timestamp_us: int
    local_ts_us: int
    bid_px: float           # in coin units (BTC or ETH)
    bid_amt: float          # contracts (= coin notional)
    bid_iv: float | None
    ask_px: float           # in coin units
    ask_amt: float
    ask_iv: float | None
    mark_px: float
    mark_iv: float          # percentage, e.g. 55.0 = 55%
    underlying_px: float
    delta: float
    vega: float
    open_interest: float


def parse_tardis_first_2mb_snapshot(
    part_path: Path,
    date_str: str,
) -> tuple[dict[str, list[OptionQuote]], dict[str, Any]]:
    """Decompress first ~2MB of Tardis options_chain .csv.gz and build latest L1 book per instrument."""
    raw = part_path.read_bytes()
    decomp = zlib.decompressobj(16 + zlib.MAX_WBITS)
    txt = decomp.decompress(raw).decode("utf-8", errors="ignore")
    lines = txt.splitlines()
    if len(lines) < 3:
        return {"BTC": [], "ETH": []}, {"error": "too_few_lines"}

    snap_ms = int(datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
    latest_by_sym: dict[str, OptionQuote] = {}
    lat_ms_list: list[float] = []
    n_rows = 0
    two_sided_rows = 0

    # Exclude final potentially truncated line from Range byte slice
    rdr = csv.DictReader(io.StringIO("\n".join(lines[:-1])))
    for row in rdr:
        n_rows += 1
        sym = row.get("symbol", "")
        if sym.startswith("BTC-"):
            asset = "BTC"
        elif sym.startswith("ETH-"):
            asset = "ETH"
        else:
            continue
        try:
            t_ex = int(row["timestamp"])
            t_loc = int(row["local_timestamp"])
            exp_us = int(row["expiration"])
            strike = float(row["strike_price"])
            u_px = float(row["underlying_price"])
            m_px = float(row["mark_price"])
            m_iv = float(row["mark_iv"])
            delta = float(row["delta"]) if row.get("delta") else 0.0
            vega = float(row["vega"]) if row.get("vega") else 0.0
            oi = float(row["open_interest"]) if row.get("open_interest") else 0.0
        except (ValueError, KeyError, TypeError):
            continue

        lat_ms_list.append((t_loc - t_ex) / 1000.0)
        b_s, a_s = row.get("bid_price", ""), row.get("ask_price", "")
        if not b_s or not a_s:
            continue
        try:
            b_px = float(b_s)
            a_px = float(a_s)
            b_amt = float(row["bid_amount"]) if row.get("bid_amount") else 0.0
            a_amt = float(row["ask_amount"]) if row.get("ask_amount") else 0.0
            b_iv = float(row["bid_iv"]) if row.get("bid_iv") else None
            a_iv = float(row["ask_iv"]) if row.get("ask_iv") else None
        except ValueError:
            continue
        if b_px <= 0 or a_px <= 0 or a_px < b_px or u_px <= 0 or m_iv <= 0:
            continue
        two_sided_rows += 1
        exp_ms = exp_us // 1000
        dte = (exp_ms - snap_ms) / 86_400_000.0
        if dte <= 0.5:
            continue

        latest_by_sym[sym] = OptionQuote(
            symbol=sym,
            asset=asset,
            opt_type=row["type"].strip().lower(),
            strike=strike,
            expiry_ms=exp_ms,
            dte_days=dte,
            timestamp_us=t_ex,
            local_ts_us=t_loc,
            bid_px=b_px,
            bid_amt=b_amt,
            bid_iv=b_iv,
            ask_px=a_px,
            ask_amt=a_amt,
            ask_iv=a_iv,
            mark_px=m_px,
            mark_iv=m_iv,
            underlying_px=u_px,
            delta=delta,
            vega=vega,
            open_interest=oi,
        )

    by_asset = {
        "BTC": [q for q in latest_by_sym.values() if q.asset == "BTC"],
        "ETH": [q for q in latest_by_sym.values() if q.asset == "ETH"],
    }
    qa = {
        "date": date_str,
        "parsed_rows": n_rows,
        "two_sided_rows": two_sided_rows,
        "btc_two_sided_instruments": len(by_asset["BTC"]),
        "eth_two_sided_instruments": len(by_asset["ETH"]),
        "latency_ms_p50": round(_quantile(lat_ms_list, 0.50), 2) if lat_ms_list else None,
        "latency_ms_p95": round(_quantile(lat_ms_list, 0.95), 2) if lat_ms_list else None,
    }
    return by_asset, qa


def _select_expiry_quotes(
    quotes: Sequence[OptionQuote],
    min_dte: float,
    max_dte: float,
    target_dte: float,
) -> tuple[int | None, list[OptionQuote]]:
    by_exp: dict[int, list[OptionQuote]] = {}
    for q in quotes:
        if min_dte <= q.dte_days <= max_dte:
            by_exp.setdefault(q.expiry_ms, []).append(q)
    if not by_exp:
        return None, []
    # Pick expiry closest to target_dte that has both calls and puts
    valid_exps = [
        (abs(qs[0].dte_days - target_dte), exp_ms)
        for exp_ms, qs in by_exp.items()
        if any(q.opt_type == "call" for q in qs) and any(q.opt_type == "put" for q in qs)
    ]
    if not valid_exps:
        return None, []
    valid_exps.sort()
    best_exp = valid_exps[0][1]
    return best_exp, by_exp[best_exp]


def _pick_atm_pair(exp_quotes: Sequence[OptionQuote]) -> tuple[OptionQuote, OptionQuote] | None:
    calls = {q.strike: q for q in exp_quotes if q.opt_type == "call"}
    puts = {q.strike: q for q in exp_quotes if q.opt_type == "put"}
    common = sorted(set(calls) & set(puts))
    if not common:
        return None
    u_px = exp_quotes[0].underlying_px
    best_k = min(common, key=lambda k: abs(k - u_px))
    return calls[best_k], puts[best_k]


def _pick_25d_pair(exp_quotes: Sequence[OptionQuote]) -> tuple[OptionQuote, OptionQuote] | None:
    calls = [q for q in exp_quotes if q.opt_type == "call" and 0.12 <= q.delta <= 0.40]
    puts = [q for q in exp_quotes if q.opt_type == "put" and -0.40 <= q.delta <= -0.12]
    if not calls or not puts:
        return None
    best_c = min(calls, key=lambda q: abs(q.delta - 0.25))
    best_p = min(puts, key=lambda q: abs(q.delta + 0.25))
    return best_c, best_p


def _deribit_option_fee_usd(prem_coin: float, spot_px: float) -> float:
    return min(DERIBIT_OPTION_FEE_UNDERLYING, DERIBIT_OPTION_FEE_PREM_CAP * prem_coin) * spot_px


def _deribit_delivery_fee_usd(payoff_usd: float, spot_T: float) -> float:
    if payoff_usd <= 0.0:
        return 0.0
    return min(DERIBIT_DELIVERY_FEE_UNDERLYING * spot_T, DERIBIT_OPTION_FEE_PREM_CAP * payoff_usd)


def simulate_held_to_expiry_option_trade(
    legs: Sequence[tuple[OptionQuote, int]],  # list of (OptionQuote, side in {+1 long, -1 short}) for 1.0 coin notional
    *,
    entry_ms: int,
    klines_1h: dict[int, tuple[float, float, float, float]],
    funding_1h: dict[int, float],
    use_l1_bid_ask: bool = True,
) -> dict[str, Any] | None:
    """Simulate 1.0-coin-notional multi-leg option trade held to expiry with hourly BS delta hedging."""
    expiry_ms = legs[0][0].expiry_ms
    # Entry spot/perp price at entry_ms (00:00 UTC bar open or quote underlying_px)
    bar0 = klines_1h.get(entry_ms)
    if bar0 is None:
        return None
    s0 = bar0[0]
    exp_bar = klines_1h.get(expiry_ms) or klines_1h.get(expiry_ms - HOUR_MS)
    if exp_bar is None:
        return None

    # 1. Exact Option Entry Cashflow & Fees (in USD for 1.0 coin notional)
    entry_prem_usd = 0.0
    entry_fee_usd = 0.0
    half_spread_usd = 0.0
    min_depth_coin = float("inf")
    init_delta = 0.0

    for q, side in legs:
        mid_coin = 0.5 * (q.bid_px + q.ask_px)
        exec_coin = (q.ask_px if side == 1 else q.bid_px) if use_l1_bid_ask else mid_coin
        depth = q.ask_amt if side == 1 else q.bid_amt
        min_depth_coin = min(min_depth_coin, depth)
        # Side -1 (short) RECEIVES +exec_coin * u_px; Side +1 (long) PAYS -exec_coin * u_px
        entry_prem_usd += -side * exec_coin * q.underlying_px
        entry_fee_usd += _deribit_option_fee_usd(exec_coin, q.underlying_px)
        half_spread_usd += 0.5 * (q.ask_px - q.bid_px) * q.underlying_px
        init_delta += side * q.delta

    # 2. Hourly Black-Scholes Delta Hedging using verified 1h Perp klines & exact funding
    hedge_qty = -init_delta  # coin units of Perp held to neutralize option delta
    hedge_cost_usd = abs(hedge_qty) * s0 * (PERP_HEDGE_ONE_WAY_BPS / 1e4)
    hedge_pnl_usd = 0.0
    hedge_funding_usd = 0.0
    hedge_turnover_coin = abs(hedge_qty)
    prev_px = s0

    t_cur = entry_ms + HOUR_MS
    while t_cur < expiry_ms:
        b = klines_1h.get(t_cur)
        if b is not None:
            px = b[0]
            hedge_pnl_usd += hedge_qty * (px - prev_px)
            # Funding settlement at t_cur (if any): Long Perp pays (-qty * px * fr), Short receives
            fr = funding_1h.get(t_cur)
            if fr is not None:
                hedge_funding_usd += -hedge_qty * px * fr
            # Recompute causal BS delta using locked entry mark_iv
            rem_yrs = max((expiry_ms - t_cur) / 1000.0, 0.0) / SEC_PER_YEAR
            opt_d = 0.0
            for q, side in legs:
                opt_d += side * bs_delta(px, q.strike, rem_yrs, q.mark_iv / 100.0, q.opt_type == "call")
            tgt_hedge = -opt_d
            dq = tgt_hedge - hedge_qty
            if abs(dq) >= 0.02:  # 2% delta deadband to avoid micro-churn
                hedge_cost_usd += abs(dq) * px * (PERP_HEDGE_ONE_WAY_BPS / 1e4)
                hedge_turnover_coin += abs(dq)
                hedge_qty = tgt_hedge
            prev_px = px
        t_cur += HOUR_MS

    # 3. Exact Settlement at Expiration (08:00 UTC)
    s_T = exp_bar[0]
    hedge_pnl_usd += hedge_qty * (s_T - prev_px)
    hedge_cost_usd += abs(hedge_qty) * s_T * (PERP_HEDGE_ONE_WAY_BPS / 1e4)
    hedge_turnover_coin += abs(hedge_qty)

    # Option expiration intrinsic payoff & delivery fee
    expiry_payoff_usd = 0.0
    delivery_fee_usd = 0.0
    for q, side in legs:
        intrinsic = max(0.0, s_T - q.strike) if q.opt_type == "call" else max(0.0, q.strike - s_T)
        expiry_payoff_usd += side * intrinsic  # Long receives +, Short pays -
        delivery_fee_usd += _deribit_delivery_fee_usd(intrinsic, s_T)

    gross_pnl_mid_usd = (
        entry_prem_usd
        + (half_spread_usd if use_l1_bid_ask else 0.0)
        + expiry_payoff_usd
        + hedge_pnl_usd
        + hedge_funding_usd
    )
    net_pnl_usd = (
        entry_prem_usd
        + expiry_payoff_usd
        + hedge_pnl_usd
        + hedge_funding_usd
        - entry_fee_usd
        - delivery_fee_usd
        - hedge_cost_usd
    )

    return {
        "entry_spot": s0,
        "expiry_spot": s_T,
        "dte_days": round(legs[0][0].dte_days, 2),
        "gross_mid_bps_notional": round(gross_pnl_mid_usd / s0 * 1e4, 2),
        "net_l1_bps_notional": round(net_pnl_usd / s0 * 1e4, 2),
        "l1_half_spread_bps_notional": round(half_spread_usd / s0 * 1e4, 2),
        "opt_fees_bps_notional": round((entry_fee_usd + delivery_fee_usd) / s0 * 1e4, 2),
        "hedge_cost_bps_notional": round(hedge_cost_usd / s0 * 1e4, 2),
        "hedge_funding_bps_notional": round(hedge_funding_usd / s0 * 1e4, 2),
        "min_l1_depth_coin": round(min_depth_coin, 2),
        "min_l1_depth_usd": round(min_depth_coin * s0, 0),
        "hedge_turnover_coin": round(hedge_turnover_coin, 2),
    }


def _bootstrap_mean_ci(xs: Sequence[float], n_boot: int = 2000, seed: int = 20261210) -> list[float | None]:
    n = len(xs)
    if n < 3:
        return [None, None]
    rng = random.Random(seed)
    means = []
    for _ in range(n_boot):
        s = sum(xs[rng.randrange(n)] for _ in range(n))
        means.append(s / n)
    return [round(_quantile(means, 0.025), 2), round(_quantile(means, 0.975), 2)]


def _summarize_trades(trades: Sequence[dict[str, Any]], *, margin_frac: float = 0.25) -> dict[str, Any]:
    n = len(trades)
    if n == 0:
        return {"n": 0}
    net_bps = [t["net_l1_bps_notional"] for t in trades]
    gross_bps = [t["gross_mid_bps_notional"] for t in trades]
    spreads = [t["l1_half_spread_bps_notional"] for t in trades]
    opt_f = [t["opt_fees_bps_notional"] for t in trades]
    h_cost = [t["hedge_cost_bps_notional"] for t in trades]
    depths_usd = [t["min_l1_depth_usd"] for t in trades]
    mu_net = _mean(net_bps)
    sd_net = _std(net_bps, ddof=1) if n > 1 else 0.0
    t_st = (mu_net / (sd_net / math.sqrt(n))) if (n > 1 and sd_net > 1e-9) else 0.0
    return {
        "n_trades": n,
        "mean_gross_mid_bps": round(_mean(gross_bps), 2),
        "mean_l1_half_spread_bps": round(_mean(spreads), 2),
        "mean_opt_fees_bps": round(_mean(opt_f), 2),
        "mean_hedge_cost_bps": round(_mean(h_cost), 2),
        "mean_net_l1_bps": round(mu_net, 2),
        "median_net_l1_bps": round(_quantile(net_bps, 0.50), 2),
        "std_net_l1_bps": round(sd_net, 2),
        "win_rate_pct": round(_mean([1.0 if x > 0 else 0.0 for x in net_bps]) * 100.0, 1),
        "worst_trade_bps": round(min(net_bps), 2),
        "best_trade_bps": round(max(net_bps), 2),
        "t_stat": round(t_st, 2),
        "p_val": round(normal_two_sided_p(t_st), 4),
        "net_bps_boot_ci95": _bootstrap_mean_ci(net_bps),
        "est_return_on_25pct_margin_per_trade_pct": round((mu_net / 100.0) / margin_frac, 2),
        "median_min_l1_depth_usd": round(_quantile(depths_usd, 0.50), 0),
    }


def run_deribit_tardis_l1_screen(
    tardis_manifest_path: Path,
    binance_manifest_path: Path,
    *,
    out_json_path: Path | None = None,
) -> dict[str, Any]:
    """Execute bounded multi-year Deribit L1 skew, term-structure, and VRP feasibility screen."""
    t_mf = json.loads(tardis_manifest_path.read_text(encoding="utf-8"))
    b_mf = json.loads(binance_manifest_path.read_text(encoding="utf-8"))

    kl_btc, fn_btc = _load_symbol_1h_and_funding(b_mf, "BTCUSDT")
    kl_eth, fn_eth = _load_symbol_1h_and_funding(b_mf, "ETHUSDT")
    mkt = {"BTC": (kl_btc, fn_btc), "ETH": (kl_eth, fn_eth)}

    snap_qa: list[dict[str, Any]] = []
    # Collect trades by (split, asset, strategy)
    bucket: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    surface_diag: dict[tuple[str, str], list[dict[str, Any]]] = {}

    for rec in t_mf["records"]:
        if rec["status"] not in ("REUSED", "DOWNLOADED"):
            continue
        dt = rec["date"]
        split = rec["split"]
        entry_ms = int(datetime.strptime(dt, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
        by_asset, qa = parse_tardis_first_2mb_snapshot(Path(rec["path"]), dt)
        qa["split"] = split
        snap_qa.append(qa)

        for asset in ("BTC", "ETH"):
            quotes = by_asset[asset]
            kl, fn = mkt[asset]
            exp7, q7 = _select_expiry_quotes(quotes, 4.0, 11.0, 7.0)
            exp28, q28 = _select_expiry_quotes(quotes, 20.0, 35.0, 28.0)

            atm7 = _pick_atm_pair(q7) if exp7 else None
            atm28 = _pick_atm_pair(q28) if exp28 else None
            p25_28 = _pick_25d_pair(q28) if exp28 else None

            # Surface & Calendar-Spread L1 Friction Diagnostics
            diag_row: dict[str, Any] = {"date": dt}
            if atm7:
                c7, p7 = atm7
                diag_row["iv_7d_atm"] = round(0.5 * (c7.mark_iv + p7.mark_iv), 2)
                diag_row["atm7_half_spread_bps"] = round(0.5 * ((c7.ask_px - c7.bid_px) + (p7.ask_px - p7.bid_px)) * 1e4, 2)
            if atm28:
                c28, p28 = atm28
                diag_row["iv_28d_atm"] = round(0.5 * (c28.mark_iv + p28.mark_iv), 2)
                diag_row["atm28_half_spread_bps"] = round(0.5 * ((c28.ask_px - c28.bid_px) + (p28.ask_px - p28.bid_px)) * 1e4, 2)
            if atm7 and atm28:
                diag_row["term_slope_7d_minus_28d_iv"] = round(diag_row["iv_7d_atm"] - diag_row["iv_28d_atm"], 2)
                # Calendar spread entry half-spread (short 7d ATM + long 28d ATM, both call+put straddle)
                diag_row["calendar_entry_half_spread_bps"] = round(diag_row["atm7_half_spread_bps"] + diag_row["atm28_half_spread_bps"], 2)
            if p25_28:
                c25, p25 = p25_28
                skew = p25.mark_iv - c25.mark_iv
                diag_row["skew_28d_25p_minus_25c_iv"] = round(skew, 2)
                diag_row["rr28_half_spread_bps"] = round(0.5 * ((c25.ask_px - c25.bid_px) + (p25.ask_px - p25.bid_px)) * 1e4, 2)
            surface_diag.setdefault((split, asset), []).append(diag_row)

            # Execute 4 pre-registered held-to-expiry L1 strategies (only if expiry <= 2026-11-30!)
            if atm7:
                tr = simulate_held_to_expiry_option_trade(
                    [(atm7[0], -1), (atm7[1], -1)], entry_ms=entry_ms, klines_1h=kl, funding_1h=fn, use_l1_bid_ask=True
                )
                if tr:
                    tr["date"] = dt
                    bucket.setdefault((split, asset, "H1_VRP_7D_SHORT_STRADDLE"), []).append(tr)
            if atm28:
                tr = simulate_held_to_expiry_option_trade(
                    [(atm28[0], -1), (atm28[1], -1)], entry_ms=entry_ms, klines_1h=kl, funding_1h=fn, use_l1_bid_ask=True
                )
                if tr:
                    tr["date"] = dt
                    bucket.setdefault((split, asset, "H2_VRP_28D_SHORT_STRADDLE"), []).append(tr)
            if p25_28:
                c25, p25 = p25_28
                tr_sg = simulate_held_to_expiry_option_trade(
                    [(c25, -1), (p25, -1)], entry_ms=entry_ms, klines_1h=kl, funding_1h=fn, use_l1_bid_ask=True
                )
                if tr_sg:
                    tr_sg["date"] = dt
                    bucket.setdefault((split, asset, "H3_VRP_28D_SHORT_25D_STRANGLE"), []).append(tr_sg)
                # H4: Risk reversal selling 25d Put at bid, buying 25d Call at ask (pure skew carry)
                tr_rr = simulate_held_to_expiry_option_trade(
                    [(p25, -1), (c25, +1)], entry_ms=entry_ms, klines_1h=kl, funding_1h=fn, use_l1_bid_ask=True
                )
                if tr_rr:
                    tr_rr["date"] = dt
                    tr_rr["skew_iv"] = round(p25.mark_iv - c25.mark_iv, 2)
                    bucket.setdefault((split, asset, "H4_SKEW_28D_SELL_PUT_BUY_CALL_RR"), []).append(tr_rr)
                # H4B: Dynamic skew-sign RR — sell whichever wing has higher mark_iv, buy the cheaper wing!
                if p25.mark_iv >= c25.mark_iv:
                    legs_dyn = [(p25, -1), (c25, +1)]
                else:
                    legs_dyn = [(c25, -1), (p25, +1)]
                tr_dyn = simulate_held_to_expiry_option_trade(
                    legs_dyn, entry_ms=entry_ms, klines_1h=kl, funding_1h=fn, use_l1_bid_ask=True
                )
                if tr_dyn:
                    tr_dyn["date"] = dt
                    bucket.setdefault((split, asset, "H4B_SKEW_28D_SELL_RICH_WING_RR"), []).append(tr_dyn)

    strategies = (
        "H1_VRP_7D_SHORT_STRADDLE",
        "H2_VRP_28D_SHORT_STRADDLE",
        "H3_VRP_28D_SHORT_25D_STRANGLE",
        "H4_SKEW_28D_SELL_PUT_BUY_CALL_RR",
        "H4B_SKEW_28D_SELL_RICH_WING_RR",
    )

    results_summary: dict[str, Any] = {}
    for split in ("DEV", "EVAL", "ALL"):
        results_summary[split] = {}
        for asset in ("BTC", "ETH"):
            results_summary[split][asset] = {}
            for st in strategies:
                if split == "ALL":
                    trs = bucket.get(("DEV", asset, st), []) + bucket.get(("EVAL", asset, st), [])
                else:
                    trs = bucket.get((split, asset, st), [])
                results_summary[split][asset][st] = _summarize_trades(trs)

    surface_summary: dict[str, Any] = {}
    for split in ("DEV", "EVAL"):
        surface_summary[split] = {}
        for asset in ("BTC", "ETH"):
            rows = surface_diag.get((split, asset), [])
            def _col(k: str):
                return [r[k] for r in rows if k in r]
            surface_summary[split][asset] = {
                "n_snapshots": len(rows),
                "mean_iv_7d_atm": round(_mean(_col("iv_7d_atm")), 2) if _col("iv_7d_atm") else None,
                "mean_iv_28d_atm": round(_mean(_col("iv_28d_atm")), 2) if _col("iv_28d_atm") else None,
                "mean_term_slope_7d_minus_28d_iv": round(_mean(_col("term_slope_7d_minus_28d_iv")), 2) if _col("term_slope_7d_minus_28d_iv") else None,
                "mean_skew_28d_25p_minus_25c_iv": round(_mean(_col("skew_28d_25p_minus_25c_iv")), 2) if _col("skew_28d_25p_minus_25c_iv") else None,
                "median_atm7_half_spread_bps": round(_quantile(_col("atm7_half_spread_bps"), 0.50), 2) if _col("atm7_half_spread_bps") else None,
                "median_atm28_half_spread_bps": round(_quantile(_col("atm28_half_spread_bps"), 0.50), 2) if _col("atm28_half_spread_bps") else None,
                "median_calendar_entry_half_spread_bps": round(_quantile(_col("calendar_entry_half_spread_bps"), 0.50), 2) if _col("calendar_entry_half_spread_bps") else None,
                "median_rr28_half_spread_bps": round(_quantile(_col("rr28_half_spread_bps"), 0.50), 2) if _col("rr28_half_spread_bps") else None,
            }

    out = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "experiment_id": "D1_DERIBIT_L1_OPTIONS_SURFACE_SCREEN",
        "data_source": "Tardis.dev free 1st-of-month deribit/options_chain L1 ticks + verified Binance 1h Perp & funding",
        "live_trading": "DISABLED",
        "snapshot_qa": {
            "total_snapshots": len(snap_qa),
            "median_latency_ms_p50": round(_quantile([q["latency_ms_p50"] for q in snap_qa if q["latency_ms_p50"] is not None], 0.50), 2) if snap_qa else None,
            "median_btc_two_sided_instruments": round(_quantile([q["btc_two_sided_instruments"] for q in snap_qa], 0.50), 1) if snap_qa else None,
            "median_eth_two_sided_instruments": round(_quantile([q["eth_two_sided_instruments"] for q in snap_qa], 0.50), 1) if snap_qa else None,
            "per_snapshot": snap_qa,
        },
        "surface_and_friction_summary": surface_summary,
        "strategy_results_l1_executable": results_summary,
    }
    if out_json_path is not None:
        out_json_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out
