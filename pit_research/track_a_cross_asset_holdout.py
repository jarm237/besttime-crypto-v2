"""Frozen Track A v1 — Independent Cross-Asset Sealed-Holdout Decisive Experiment.

Tests the EXACT frozen `Track A v1` multi-horizon Donchian trend-following specification
(Donchian 20/55/90 daily channels strictly excluding day j, 2-day confirmation, 20% no-trade
band, 00:00 UTC decision -> 01:00 UTC hourly-open execution, exact cash conservation) with
ZERO parameter changes on the three cross-asset holdouts explicitly sealed in v1
(`LTCUSDT`, `ADAUSDT`, `XRPUSDT`), plus a 9-asset non-BTC liquid basket and 10-asset basket.

Data source: Reuses already SHA-256 verified official Binance Vision `1h` kline and
`fundingRate` archives (`2021-01-01..2026-11-30`, 90-day warmup `2021-01..2021-03`,
evaluation `2021-04-01..2026-11-30` = 5.67 years). Evaluates BOTH:
  - Spot-proxy mode (zero funding drag, conservative 30 bps / realistic 10 bps one-way fee)
  - Perp-executed mode (exact settled historical funding paid/received when long!)
  - Idle-cash sensitivity (0% USDT cash vs 4.5% USD T-bill sweep).

PAPER / RESEARCH ONLY. `LIVE_TRADING = DISABLED`.
"""
from __future__ import annotations

from datetime import datetime, timezone
import csv
import io
import json
import math
from pathlib import Path
from typing import Any, Sequence
import zipfile

from pit_collector.config import stamp
from .f1_funding_carry import (
    DEFAULT_RF_ANNUAL,
    _mean,
    _quantile,
    _std,
    normalize_binance_epoch_ms,
)
from .historical import verify_archive_checksum
from .historical_derivatives import HOUR_MS

DAY_MS = 24 * HOUR_MS
LOOKBACK_HORIZONS = (20, 55, 90)
NO_TRADE_BAND = 0.20

WARMUP_START_MS = int(datetime(2021, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
EVAL_START_MS = int(datetime(2021, 4, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
EVAL_END_EXCL_MS = int(datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)

SEALED_HOLDOUT_3 = ("LTCUSDT", "ADAUSDT", "XRPUSDT")
NON_BTC_LIQUID_9 = (
    "ETHUSDT",
    "SOLUSDT",
    "BNBUSDT",
    "XRPUSDT",
    "ADAUSDT",
    "LTCUSDT",
    "DOGEUSDT",
    "LINKUSDT",
    "AVAXUSDT",
)
LIQUID_10_WITH_BTC = ("BTCUSDT",) + NON_BTC_LIQUID_9
ALL_TEST_SYMBOLS = LIQUID_10_WITH_BTC


def _load_symbol_1h_and_funding(
    manifest: dict[str, Any],
    symbol: str,
) -> tuple[dict[int, tuple[float, float, float, float]], dict[int, float]]:
    """Load verified 1h OHLC and exact hourly funding settlements for `symbol`."""
    klines: dict[int, tuple[float, float, float, float]] = {}
    funding_by_hour: dict[int, float] = {}

    for rec in manifest["records"]:
        if rec["symbol"] != symbol:
            continue
        zp = Path(rec["path"])
        cp = Path(f"{rec['path']}.CHECKSUM")
        if rec["dataset"] == "klines_1h":
            verify_archive_checksum(zp, cp)
            with zipfile.ZipFile(zp, "r") as zf:
                cname = [n for n in zf.namelist() if n.lower().endswith(".csv")][0]
                with zf.open(cname, "r") as fh:
                    for idx, cols in enumerate(csv.reader(io.TextIOWrapper(fh, encoding="utf-8"))):
                        if not cols or (idx == 0 and cols[0].strip().lower() == "open_time"):
                            continue
                        if len(cols) < 5:
                            continue
                        oms, _ = normalize_binance_epoch_ms(cols[0], "open_time")
                        if oms % HOUR_MS != 0:
                            continue
                        o, h, l, c = float(cols[1]), float(cols[2]), float(cols[3]), float(cols[4])
                        if o > 0 and h > 0 and l > 0 and c > 0:
                            klines[oms] = (o, h, l, c)
        elif rec["dataset"] == "fundingRate":
            verify_archive_checksum(zp, cp)
            with zipfile.ZipFile(zp, "r") as zf:
                cname = [n for n in zf.namelist() if n.lower().endswith(".csv")][0]
                with zf.open(cname, "r") as fh:
                    for idx, cols in enumerate(csv.reader(io.TextIOWrapper(fh, encoding="utf-8"))):
                        if not cols or (idx == 0 and cols[0].strip().lower() == "calc_time"):
                            continue
                        if len(cols) < 3:
                            continue
                        cms, _ = normalize_binance_epoch_ms(cols[0], "calc_time")
                        rate = float(cols[2].strip())
                        hms = round(cms / HOUR_MS) * HOUR_MS
                        if math.isfinite(rate) and abs(rate) <= 0.25:
                            funding_by_hour[hms] = rate
    return klines, funding_by_hour


def build_daily_ohlc_and_track_a_signals(
    klines_1h: dict[int, tuple[float, float, float, float]],
    *,
    start_ms: int = WARMUP_START_MS,
    end_excl_ms: int = EVAL_END_EXCL_MS,
) -> dict[int, float]:
    """Compute EXACT frozen Track A v1 approved target exposure at each UTC day D 00:00 UTC.

    Daily candle j covers [day_ms, day_ms + 24h) and closes at day_ms + 23:59:59.999 UTC.
    Decision timestamp is `decision_ms = day_ms + DAY_MS` (next day 00:00 UTC).
    Donchian lookback N uses strictly [j - N : j] (excluding day j itself!).
    """
    days = list(range(start_ms, end_excl_ms, DAY_MS))
    daily_h: list[float] = []
    daily_l: list[float] = []
    daily_c: list[float] = []
    daily_ms: list[int] = []

    for d_ms in days:
        hs: list[float] = []
        ls: list[float] = []
        last_c: float | None = None
        for h_off in range(24):
            bar = klines_1h.get(d_ms + h_off * HOUR_MS)
            if bar is not None:
                hs.append(bar[1])
                ls.append(bar[2])
                last_c = bar[3]
        if last_c is not None:
            daily_ms.append(d_ms)
            daily_h.append(max(hs))
            daily_l.append(min(ls))
            daily_c.append(last_c)

    signals: dict[int, float] = {}
    state_20 = 0
    state_55 = 0
    state_90 = 0
    prev_raw = 0.0
    approved = 0.0

    for j in range(len(daily_ms)):
        decision_ms = daily_ms[j] + DAY_MS
        c = daily_c[j]
        if j < max(LOOKBACK_HORIZONS):
            if j >= 20:
                if c > max(daily_h[j - 20 : j]):
                    state_20 = 1
                elif c < min(daily_l[j - 20 : j]):
                    state_20 = 0
            if j >= 55:
                if c > max(daily_h[j - 55 : j]):
                    state_55 = 1
                elif c < min(daily_l[j - 55 : j]):
                    state_55 = 0
            signals[decision_ms] = 0.0
            continue

        if c > max(daily_h[j - 20 : j]):
            state_20 = 1
        elif c < min(daily_l[j - 20 : j]):
            state_20 = 0

        if c > max(daily_h[j - 55 : j]):
            state_55 = 1
        elif c < min(daily_l[j - 55 : j]):
            state_55 = 0

        if c > max(daily_h[j - 90 : j]):
            state_90 = 1
        elif c < min(daily_l[j - 90 : j]):
            state_90 = 0

        raw_exp = (state_20 + state_55 + state_90) / 3.0
        confirmed = abs(raw_exp - prev_raw) < 1e-6
        if confirmed:
            approved = raw_exp
        signals[decision_ms] = approved
        prev_raw = raw_exp

    return signals


def _solve_post_fee_equity(v_pre: float, cur_val: float, target_w: float, fee_rate: float) -> float:
    """Exact cash-conserving post-fee equity matching S5/Track A v1 accounting.

    Given pre-trade equity V_pre and current asset value A_pre:
      - If buying (target_w * V_post > A_pre): V_post = (V_pre + fee_rate * A_pre) / (1 + fee_rate * target_w)
      - If selling (target_w * V_post < A_pre): V_post = (V_pre - fee_rate * A_pre) / (1 - fee_rate * target_w)
    """
    if fee_rate <= 0.0:
        return v_pre
    v_buy = (v_pre + fee_rate * cur_val) / (1.0 + fee_rate * target_w)
    if target_w * v_buy >= cur_val - 1e-9:
        return v_buy
    v_sell = (v_pre - fee_rate * cur_val) / (1.0 - fee_rate * target_w)
    return v_sell


def simulate_single_asset_daily(
    klines_1h: dict[int, tuple[float, float, float, float]],
    funding_by_hour: dict[int, float],
    signals: dict[int, float],
    *,
    policy: str,                  # "TRACK_A_V1", "BUY_AND_HOLD", "STATIC_50_50", "MATCHED_EXPOSURE_BH"
    fee_bps: float = 30.0,
    include_perp_funding: bool = False,
    idle_cash_annual: float = 0.0,
    matched_weight: float = 0.50,
    eval_start_ms: int = EVAL_START_MS,
    eval_end_excl_ms: int = EVAL_END_EXCL_MS,
) -> dict[str, Any]:
    """Simulate exact 00:00Z decision -> 01:00Z hourly-open execution over daily evaluation steps."""
    days = list(range(eval_start_ms, eval_end_excl_ms, DAY_MS))
    fee_rate = fee_bps / 1e4
    cash = 10_000.0
    qty = 0.0
    total_fees = 0.0
    total_turnover_ratio = 0.0
    num_trades = 0
    total_funding_paid = 0.0

    daily_equities: list[float] = [cash]
    daily_returns: list[float] = []
    daily_weights: list[float] = []
    daily_years: list[int] = []

    for idx, d_ms in enumerate(days):
        exec_ms = d_ms + HOUR_MS  # Strictly 01:00 UTC hourly open!
        bar = klines_1h.get(exec_ms)
        if bar is None:
            # HOLD_DATA_GAP: no fabricated bar, mark unchanged
            daily_returns.append(0.0)
            daily_weights.append(daily_weights[-1] if daily_weights else 0.0)
            daily_years.append(datetime.fromtimestamp(d_ms / 1000.0, tz=timezone.utc).year)
            daily_equities.append(daily_equities[-1])
            continue

        px = bar[0]  # 01:00 UTC OPEN price
        prev_eq = daily_equities[-1]

        # Pre-trade MTM equity at 01:00 UTC open
        v_pre = cash + qty * px
        cur_w = (qty * px / v_pre) if v_pre > 0 else 0.0

        # Target weight strictly from 00:00 UTC causal signal
        if policy == "TRACK_A_V1":
            tgt_w = signals.get(d_ms, 0.0)
            band = NO_TRADE_BAND
        elif policy == "BUY_AND_HOLD":
            tgt_w = 1.0
            band = 0.0 if idx == 0 else 2.0  # Buy once at inception, never rebalance
        elif policy == "STATIC_50_50":
            tgt_w = 0.50
            band = 0.0 if idx == 0 else 0.05  # 5% drift band matching standard 50/50 rebalanced
        elif policy == "MATCHED_EXPOSURE_BH":
            tgt_w = matched_weight
            band = 0.0 if idx == 0 else 0.05
        else:
            raise ValueError(policy)

        if abs(tgt_w - cur_w) >= band and v_pre > 1e-6:
            # Note: on idx==0 if tgt_w==0 (e.g. Track A starts in cash), abs(0-0)=0 -> no trade
            if abs(tgt_w - cur_w) > 1e-9:
                v_post = _solve_post_fee_equity(v_pre, qty * px, tgt_w, fee_rate)
                target_val = tgt_w * v_post
                traded_notional = abs(target_val - qty * px)
                fee = traded_notional * fee_rate
                qty = target_val / px
                cash = v_post - target_val
                total_fees += fee
                total_turnover_ratio += traded_notional / v_pre
                num_trades += 1

        # Hold across [d_ms + 01:00, d_ms + 25:00): accrue funding (if perp mode) + idle cash yield
        if include_perp_funding and qty > 0.0:
            for h_off in range(1, 25):
                hms = d_ms + h_off * HOUR_MS
                fr = funding_by_hour.get(hms)
                if fr is not None:
                    hb = klines_1h.get(hms)
                    f_px = hb[0] if hb is not None else px
                    # Long Perp PAYS positive funding (-qty * f_px * fr)
                    cf = -qty * f_px * fr
                    cash += cf
                    total_funding_paid += cf

        if idle_cash_annual > 0.0 and cash > 0.0:
            cash *= (1.0 + idle_cash_annual / 365.0)

        # Next day 01:00 UTC MTM mark (or current day 23:00 close on final day)
        next_bar = klines_1h.get(d_ms + DAY_MS + HOUR_MS)
        mark_px = next_bar[0] if next_bar is not None else (klines_1h.get(d_ms + 23 * HOUR_MS, bar)[3])
        eq_end = cash + qty * mark_px
        ret = (eq_end - prev_eq) / prev_eq if prev_eq > 0 else 0.0
        w_active = (qty * px / (cash + qty * px)) if (cash + qty * px) > 0 else 0.0

        daily_returns.append(ret)
        daily_weights.append(w_active)
        daily_years.append(datetime.fromtimestamp(d_ms / 1000.0, tz=timezone.utc).year)
        daily_equities.append(eq_end)

    return _summarize_daily_series(
        name=policy,
        daily_returns=daily_returns,
        daily_weights=daily_weights,
        daily_years=daily_years,
        total_fees=total_fees,
        total_turnover_ratio=total_turnover_ratio,
        num_trades=num_trades,
        total_funding_pnl=total_funding_paid,
    )


def _block_bootstrap_daily(
    rets_a: Sequence[float],
    rets_b: Sequence[float] | None = None,
    *,
    block_size: int = 14,
    n_boot: int = 1000,
    seed: int = 20261210,
    rf_annual: float = DEFAULT_RF_ANNUAL,
) -> dict[str, Any]:
    import random

    n = len(rets_a) if rets_b is None else min(len(rets_a), len(rets_b))
    if n < block_size:
        return {}
    rng = random.Random(seed)
    n_blocks = int(math.ceil(n / block_size))
    m_eff = n_blocks * block_size
    sqrt_yr = math.sqrt(365.0)
    rf_d = rf_annual / 365.0

    a = [float(rets_a[i]) for i in range(n)]
    ext_a = a + a[:block_size]
    asum, asq = [0.0] * n, [0.0] * n
    ca, ca2 = sum(ext_a[:block_size]), sum(v * v for v in ext_a[:block_size])
    for i in range(n):
        asum[i], asq[i] = ca, ca2
        ca += ext_a[i + block_size] - ext_a[i]
        ca2 += ext_a[i + block_size] ** 2 - ext_a[i] ** 2

    if rets_b is None:
        ann_s, sh_s = [], []
        for _ in range(n_boot):
            sa = qa = 0.0
            for _b in range(n_blocks):
                st = rng.randrange(n)
                sa += asum[st]
                qa += asq[st]
            ma = sa / m_eff
            va = max((qa - m_eff * ma * ma) / max(m_eff - 1, 1), 0.0)
            sda = math.sqrt(va)
            ann_s.append(ma * 365.0)
            sh_s.append(((ma - rf_d) / sda * sqrt_yr) if sda > 1e-12 else 0.0)
        return {
            "ann_ret_ci95_pct": [round(_quantile(ann_s, 0.025) * 100.0, 2), round(_quantile(ann_s, 0.975) * 100.0, 2)],
            "sharpe_rf_ci95": [round(_quantile(sh_s, 0.025), 3), round(_quantile(sh_s, 0.975), 3)],
        }

    b = [float(rets_b[i]) for i in range(n)]
    ext_b = b + b[:block_size]
    bsum, bsq = [0.0] * n, [0.0] * n
    cb, cb2 = sum(ext_b[:block_size]), sum(v * v for v in ext_b[:block_size])
    for i in range(n):
        bsum[i], bsq[i] = cb, cb2
        cb += ext_b[i + block_size] - ext_b[i]
        cb2 += ext_b[i + block_size] ** 2 - ext_b[i] ** 2

    ann_d, sh_d = [], []
    for _ in range(n_boot):
        sa = qa = sb = qb = 0.0
        for _b in range(n_blocks):
            st = rng.randrange(n)
            sa += asum[st]
            qa += asq[st]
            sb += bsum[st]
            qb += bsq[st]
        ma, mb = sa / m_eff, sb / m_eff
        va = max((qa - m_eff * ma * ma) / max(m_eff - 1, 1), 0.0)
        vb = max((qb - m_eff * mb * mb) / max(m_eff - 1, 1), 0.0)
        sda, sdb = math.sqrt(va), math.sqrt(vb)
        ann_d.append((ma - mb) * 365.0)
        sha = (ma / sda * sqrt_yr) if sda > 1e-12 else 0.0
        shb = (mb / sdb * sqrt_yr) if sdb > 1e-12 else 0.0
        sh_d.append(sha - shb)
    return {
        "ann_diff_ci95_pct": [round(_quantile(ann_d, 0.025) * 100.0, 2), round(_quantile(ann_d, 0.975) * 100.0, 2)],
        "sharpe_diff_ci95": [round(_quantile(sh_d, 0.025), 3), round(_quantile(sh_d, 0.975), 3)],
    }


def _summarize_daily_series(
    *,
    name: str,
    daily_returns: list[float],
    daily_weights: list[float],
    daily_years: list[int],
    total_fees: float = 0.0,
    total_turnover_ratio: float = 0.0,
    num_trades: int = 0,
    total_funding_pnl: float = 0.0,
    rf_annual: float = DEFAULT_RF_ANNUAL,
) -> dict[str, Any]:
    n = len(daily_returns)
    yrs = n / 365.0
    eq = [10_000.0]
    for r in daily_returns:
        eq.append(eq[-1] * (1.0 + r))
    final_eq = eq[-1]
    cagr = (final_eq / 10_000.0) ** (1.0 / yrs) - 1.0 if (yrs > 0 and final_eq > 0) else -1.0
    ann_mean = _mean(daily_returns) * 365.0 if n > 0 else 0.0
    ann_vol = _std(daily_returns, ddof=1) * math.sqrt(365.0) if n > 1 else 0.0
    sh0 = (ann_mean / ann_vol) if ann_vol > 1e-12 else 0.0
    sh_rf = ((ann_mean - rf_annual) / ann_vol) if ann_vol > 1e-12 else 0.0

    peak = eq[0]
    max_dd = 0.0
    for v in eq:
        if v > peak:
            peak = v
        if peak > 0:
            max_dd = max(max_dd, (peak - v) / peak)
    calmar = (cagr / max_dd) if max_dd > 1e-9 else 0.0

    by_year: dict[str, Any] = {}
    for y in sorted(set(daily_years)):
        yr_r = [r for r, sy in zip(daily_returns, daily_years) if sy == y]
        cp = 1.0
        pk = 1.0
        ydd = 0.0
        for r in yr_r:
            cp *= (1.0 + r)
            if cp > pk:
                pk = cp
            ydd = max(ydd, (pk - cp) / pk)
        by_year[str(y)] = {"cum_ret_pct": round((cp - 1.0) * 100.0, 2), "max_dd_pct": round(ydd * 100.0, 2)}

    boot = _block_bootstrap_daily(daily_returns, block_size=14, n_boot=1000, rf_annual=rf_annual)
    return {
        "name": name,
        "days": n,
        "years": round(yrs, 3),
        "final_equity": round(final_eq, 2),
        "cum_return_pct": round((final_eq / 10_000.0 - 1.0) * 100.0, 2),
        "cagr_pct": round(cagr * 100.0, 2),
        "excess_cagr_vs_rf_pct": round((cagr - rf_annual) * 100.0, 2),
        "ann_vol_pct": round(ann_vol * 100.0, 2),
        "sharpe_vs_0": round(sh0, 3),
        "sharpe_vs_rf": round(sh_rf, 3),
        "max_drawdown_pct": round(max_dd * 100.0, 2),
        "calmar": round(calmar, 3),
        "avg_exposure_pct": round(_mean(daily_weights) * 100.0, 2) if n > 0 else 0.0,
        "annualized_turnover": round(total_turnover_ratio / yrs, 2) if yrs > 0 else 0.0,
        "num_trades": num_trades,
        "total_fees_usd": round(total_fees, 2),
        "total_funding_pnl_usd": round(total_funding_pnl, 2),
        "bootstrap_ci95": boot,
        "by_year": by_year,
        "_daily_returns": daily_returns,
        "_daily_weights": daily_weights,
        "_daily_years": daily_years,
    }


def _combine_equal_weight_sleeves(
    sleeve_results: Sequence[dict[str, Any]],
    *,
    name: str,
) -> dict[str, Any]:
    """Equal-capital independent sleeves (no cross-sleeve rebalance churn, exact capital-weighted NAV)."""
    k = len(sleeve_results)
    n = len(sleeve_results[0]["_daily_returns"])
    years = sleeve_results[0]["_daily_years"]
    # Track exact sum of independent $10k/k sleeve NAVs (zero extra cross-asset turnover)
    sleeve_navs = [10_000.0 / k] * k
    port_rets: list[float] = []
    port_weights: list[float] = []
    for d in range(n):
        prev_tot = sum(sleeve_navs)
        w_num = 0.0
        for s_idx, sr in enumerate(sleeve_results):
            w_num += sleeve_navs[s_idx] * sr["_daily_weights"][d]
            sleeve_navs[s_idx] *= (1.0 + sr["_daily_returns"][d])
        new_tot = sum(sleeve_navs)
        port_rets.append((new_tot - prev_tot) / prev_tot if prev_tot > 0 else 0.0)
        port_weights.append(w_num / prev_tot if prev_tot > 0 else 0.0)

    return _summarize_daily_series(
        name=name,
        daily_returns=port_rets,
        daily_weights=port_weights,
        daily_years=years,
        total_fees=sum(sr["total_fees_usd"] for sr in sleeve_results) / k,
        total_turnover_ratio=_mean([sr["annualized_turnover"] * sr["years"] for sr in sleeve_results]),
        num_trades=sum(sr["num_trades"] for sr in sleeve_results),
        total_funding_pnl=sum(sr["total_funding_pnl_usd"] for sr in sleeve_results) / k,
    )


def run_track_a_cross_asset_holdout(
    manifest_path: Path,
    *,
    out_json_path: Path | None = None,
) -> dict[str, Any]:
    """Run exact frozen Track A v1 on sealed cross-asset holdouts and diversified baskets."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    asset_data: dict[str, tuple[dict[int, tuple[float, float, float, float]], dict[int, float], dict[int, float]]] = {}
    for sym in ALL_TEST_SYMBOLS:
        kl, fn = _load_symbol_1h_and_funding(manifest, sym)
        sigs = build_daily_ohlc_and_track_a_signals(kl)
        asset_data[sym] = (kl, fn, sigs)

    def _run_suite(fee_bps: float, include_perp_funding: bool, idle_cash_annual: float) -> dict[str, Any]:
        per_asset: dict[str, Any] = {}
        raw_sleeves: dict[str, dict[str, Any]] = {"TRACK_A_V1": {}, "BUY_AND_HOLD": {}, "STATIC_50_50": {}, "MATCHED_EXPOSURE_BH": {}}

        for sym in ALL_TEST_SYMBOLS:
            kl, fn, sigs = asset_data[sym]
            ta = simulate_single_asset_daily(
                kl, fn, sigs, policy="TRACK_A_V1", fee_bps=fee_bps,
                include_perp_funding=include_perp_funding, idle_cash_annual=idle_cash_annual,
            )
            bh = simulate_single_asset_daily(
                kl, fn, sigs, policy="BUY_AND_HOLD", fee_bps=fee_bps,
                include_perp_funding=include_perp_funding, idle_cash_annual=idle_cash_annual,
            )
            s50 = simulate_single_asset_daily(
                kl, fn, sigs, policy="STATIC_50_50", fee_bps=fee_bps,
                include_perp_funding=include_perp_funding, idle_cash_annual=idle_cash_annual,
            )
            m_bh = simulate_single_asset_daily(
                kl, fn, sigs, policy="MATCHED_EXPOSURE_BH", fee_bps=fee_bps,
                include_perp_funding=include_perp_funding, idle_cash_annual=idle_cash_annual,
                matched_weight=ta["avg_exposure_pct"] / 100.0,
            )
            raw_sleeves["TRACK_A_V1"][sym] = ta
            raw_sleeves["BUY_AND_HOLD"][sym] = bh
            raw_sleeves["STATIC_50_50"][sym] = s50
            raw_sleeves["MATCHED_EXPOSURE_BH"][sym] = m_bh

            per_asset[sym] = {
                "TRACK_A_V1": {k: v for k, v in ta.items() if not k.startswith("_")},
                "BUY_AND_HOLD": {k: v for k, v in bh.items() if not k.startswith("_")},
                "STATIC_50_50": {k: v for k, v in s50.items() if not k.startswith("_")},
                "MATCHED_EXPOSURE_BH": {k: v for k, v in m_bh.items() if not k.startswith("_")},
                "contrasts": {
                    "TA_vs_BH": _block_bootstrap_daily(ta["_daily_returns"], bh["_daily_returns"]),
                    "TA_vs_STATIC50": _block_bootstrap_daily(ta["_daily_returns"], s50["_daily_returns"]),
                    "TA_vs_MATCHED_BH": _block_bootstrap_daily(ta["_daily_returns"], m_bh["_daily_returns"]),
                },
            }

        baskets_out: dict[str, Any] = {}
        for bname, syms in [
            ("SEALED_HOLDOUT_3", SEALED_HOLDOUT_3),
            ("NON_BTC_LIQUID_9", NON_BTC_LIQUID_9),
            ("LIQUID_10_WITH_BTC", LIQUID_10_WITH_BTC),
        ]:
            p_ta = _combine_equal_weight_sleeves([raw_sleeves["TRACK_A_V1"][s] for s in syms], name=f"{bname}_TRACK_A_V1")
            p_bh = _combine_equal_weight_sleeves([raw_sleeves["BUY_AND_HOLD"][s] for s in syms], name=f"{bname}_BUY_AND_HOLD")
            p_50 = _combine_equal_weight_sleeves([raw_sleeves["STATIC_50_50"][s] for s in syms], name=f"{bname}_STATIC_50_50")
            p_mbh = _combine_equal_weight_sleeves([raw_sleeves["MATCHED_EXPOSURE_BH"][s] for s in syms], name=f"{bname}_MATCHED_BH")
            rf_v = [DEFAULT_RF_ANNUAL / 365.0] * len(p_ta["_daily_returns"])

            baskets_out[bname] = {
                "symbols": list(syms),
                "TRACK_A_V1": {k: v for k, v in p_ta.items() if not k.startswith("_")},
                "BUY_AND_HOLD": {k: v for k, v in p_bh.items() if not k.startswith("_")},
                "STATIC_50_50": {k: v for k, v in p_50.items() if not k.startswith("_")},
                "MATCHED_EXPOSURE_BH": {k: v for k, v in p_mbh.items() if not k.startswith("_")},
                "contrasts": {
                    "TA_vs_BH": _block_bootstrap_daily(p_ta["_daily_returns"], p_bh["_daily_returns"]),
                    "TA_vs_STATIC50": _block_bootstrap_daily(p_ta["_daily_returns"], p_50["_daily_returns"]),
                    "TA_vs_MATCHED_BH": _block_bootstrap_daily(p_ta["_daily_returns"], p_mbh["_daily_returns"]),
                    "TA_vs_4p5pct_TBill": _block_bootstrap_daily(p_ta["_daily_returns"], rf_v),
                },
            }

        return {"per_asset": per_asset, "baskets": baskets_out}

    scenarios = {
        "PRIMARY_SPOT_30BPS_IDLE0": _run_suite(fee_bps=30.0, include_perp_funding=False, idle_cash_annual=0.0),
        "REALISTIC_SPOT_10BPS_IDLE0": _run_suite(fee_bps=10.0, include_perp_funding=False, idle_cash_annual=0.0),
        "PERP_10BPS_WITH_FUNDING_IDLE0": _run_suite(fee_bps=10.0, include_perp_funding=True, idle_cash_annual=0.0),
        "SPOT_30BPS_IDLE_4P5PCT_TBILL": _run_suite(fee_bps=30.0, include_perp_funding=False, idle_cash_annual=DEFAULT_RF_ANNUAL),
    }

    output = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "experiment_id": "TRACK_A_V1_CROSS_ASSET_SEALED_HOLDOUT",
        "strategy_rule": "EXACT_FROZEN_TRACK_A_V1_DONCHIAN_20_55_90_2D_CONFIRM_20PCT_BAND",
        "eval_window": {"warmup_start": stamp(WARMUP_START_MS), "eval_start": stamp(EVAL_START_MS), "eval_end_excl": stamp(EVAL_END_EXCL_MS)},
        "holdout_provenance": {
            "SEALED_HOLDOUT_3": "EXPLICITLY_SEALED_V1_CROSS_ASSET_HOLDOUTS_LTC_ADA_XRP_FIRST_EVALUATION",
            "NON_BTC_LIQUID_9": "MIXED_CROSS_ASSET_CONTAMINATION_DISCLOSED_ETH_SOL_BNB_PREV_SEEN_IN_V1_F2",
            "BTCUSDT": "CONSUMED_REFERENCE_CONTROL",
        },
        "live_trading": "DISABLED",
        "scenarios": scenarios,
    }
    if out_json_path is not None:
        out_json_path.write_text(json.dumps(output, indent=2), encoding="utf-8")
    return output
