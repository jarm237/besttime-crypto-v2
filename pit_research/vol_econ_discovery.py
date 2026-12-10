"""Workstream C & D: Historical Volatility-Economic Discovery (Deribit DVOL + C4 IV-vs-RV).

Strictly read-only empirical discovery & pre-registered feasibility engine:
- Inspects & classifies Deribit historical DVOL (`PIT_RECONSTRUCTED`), live native-PIT option
  chain spreads (`PIT_VERIFIED`), historical option trades (`PIT_RECONSTRUCTED`, partial retention),
  and missing historical L1/L2 option bid/ask orderbooks (`UNVERIFIED`).
- Evaluates `C4_WLS_QLIKE_HAR` vs Deribit `DVOL` implied variance, Frozen `B2_Pure_HAR_RV`, and
  causal `EWMA (0.94)` across `1D` and `3D` horizons (`2021-04..2023-12` DEV calibration locked
  BEFORE single-shot `2024-01..2026-11` diagnostic evaluation — ZERO policy selection on 2024-2026).
- Runs a transparent, explicitly labeled `SYNTHETIC_BS_STRADDLE_DVOL_PROXY_NOT_ACTUAL_OPTION_QUOTES`
  5m-path discrete delta-hedged ATM straddle friction/tail-risk feasibility test anchored directly
  to real `PIT_VERIFIED` Deribit ATM spreads, official Deribit option/delivery fees, perpetual
  delta-hedging costs, and 20% short-option margin tail risk.
- Zero live trading, zero mutation of live collector or forward ledgers.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import statistics
from typing import Any, Sequence

import httpx

from pit_collector.config import canonical, parse_stamp, stamp, utc_ms
from .baselines import DEFAULT_EWMA_DECAY, _fit_ols_deterministic, _quantile_sorted, qlike_loss
from .dataset import FIVE_MIN_MS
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
    compute_rv_metrics,
    dm_hac_test,
    download_replay_um_5m_archives,
    load_verified_5m_bar_index,
    newey_west_hac_variance,
    precompute_daily_metrics_table,
)
from .targets import DAY_MS

DERIBIT_DVOL_URL = "https://www.deribit.com/api/v2/public/get_volatility_index_data"
DERIBIT_HISTORY_TRADES_URL = "https://history.deribit.com/api/v2/public/get_last_trades_by_currency_and_time"
DERIBIT_DELIVERY_URL = "https://www.deribit.com/api/v2/public/get_delivery_prices"

HOUR_MS = 3_600_000


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_atm_straddle_price_btc(spot: float, strike: float, t_years: float, sigma: float) -> tuple[float, float]:
    """Black-Scholes (r=0) ATM straddle price as fraction of spot (BTC-margined unit) and net delta."""
    if t_years <= 0.0 or sigma <= 0.0 or spot <= 0.0 or strike <= 0.0:
        intrinsic = abs(spot - strike) / max(spot, 1e-12)
        delta = 1.0 if spot > strike else (-1.0 if spot < strike else 0.0)
        return intrinsic, delta
    vol_sqrt_t = sigma * math.sqrt(t_years)
    d1 = (math.log(spot / strike) + 0.5 * sigma * sigma * t_years) / vol_sqrt_t
    d2 = d1 - vol_sqrt_t
    c_usd = spot * _norm_cdf(d1) - strike * _norm_cdf(d2)
    p_usd = strike * _norm_cdf(-d2) - spot * _norm_cdf(-d1)
    straddle_frac = (c_usd + p_usd) / spot
    straddle_delta = 2.0 * _norm_cdf(d1) - 1.0  # Call delta + Put delta = N(d1) + (N(d1)-1)
    return straddle_frac, straddle_delta


def fetch_deribit_dvol_1d_span(
    cache_dir: Path | str,
    *,
    start_utc: str = "2021-03-25",
    end_utc: str = "2026-12-01",
    forbidden_roots: Sequence[Path | str] = FORBIDDEN_PARALLEL_WRITE_ROOTS,
) -> tuple[dict[int, dict[str, Any]], dict[str, Any]]:
    """Fetch/cache Deribit 1D BTC DVOL OHLC candles across 2021-03..2026-12 (content-hashed, PIT_RECONSTRUCTED)."""
    out_dir = Path(cache_dir).resolve()
    _guard_outside_evidence_roots(out_dir, forbidden_roots)
    out_dir.mkdir(parents=True, exist_ok=True)

    cache_file = out_dir / f"deribit_dvol_1d_{start_utc}_{end_utc}.json"
    if cache_file.exists():
        cached = json.loads(cache_file.read_text(encoding="utf-8"))
        candles = {int(k): v for k, v in cached["candles_by_start_ms"].items()}
        return candles, cached["provenance"]

    start_ms = int(datetime.strptime(start_utc, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
    end_ms = int(datetime.strptime(end_utc, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)

    by_start: dict[int, dict[str, Any]] = {}
    chunk_digests: list[dict[str, Any]] = []
    cur = start_ms
    chunk_days = 365
    with httpx.Client(timeout=20.0) as client:
        while cur < end_ms:
            nxt = min(end_ms, cur + chunk_days * DAY_MS)
            r = client.get(
                DERIBIT_DVOL_URL,
                params={
                    "currency": "BTC",
                    "start_timestamp": cur,
                    "end_timestamp": nxt,
                    "resolution": "1D",
                },
            )
            r.raise_for_status()
            body = r.content
            payload = r.json()
            if "error" in payload:
                raise RuntimeError(f"Deribit JSON-RPC error: {payload['error']}")
            rows = payload.get("result", {}).get("data", [])
            chunk_digests.append({
                "start_utc": stamp(cur),
                "end_utc": stamp(nxt),
                "rows": len(rows),
                "raw_body_sha256": hashlib.sha256(body).hexdigest(),
                "retrieved_at_utc": stamp(utc_ms()),
            })
            for row in rows:
                ts = int(row[0])
                if ts % DAY_MS != 0:
                    continue
                by_start[ts] = {
                    "candle_start_ms": ts,
                    "candle_end_ms": ts + DAY_MS,
                    "open": float(row[1]),
                    "high": float(row[2]),
                    "low": float(row[3]),
                    "close": float(row[4]),
                }
            cur = nxt

    sorted_keys = sorted(by_start.keys())
    expected_days = ((sorted_keys[-1] - sorted_keys[0]) // DAY_MS) + 1 if sorted_keys else 0
    missing_days = expected_days - len(sorted_keys)
    prov = {
        "source": "deribit_public_rest_get_volatility_index_data",
        "endpoint": DERIBIT_DVOL_URL,
        "resolution": "1D",
        "pit_class": PIT_RECONSTRUCTED,
        "integrity_class": "RETRIEVED_RESPONSE_CONTENT_HASH_NOT_EXCHANGE_SIGNED",
        "first_candle_utc": stamp(sorted_keys[0]) if sorted_keys else None,
        "last_candle_utc": stamp(sorted_keys[-1]) if sorted_keys else None,
        "valid_candle_count": len(sorted_keys),
        "missing_day_count": missing_days,
        "dataset_sha256": hashlib.sha256(canonical([by_start[k] for k in sorted_keys])).hexdigest(),
        "chunks": chunk_digests,
    }
    cache_file.write_text(
        json.dumps({"provenance": prov, "candles_by_start_ms": {str(k): by_start[k] for k in sorted_keys}}, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return by_start, prov


def sample_historical_option_trade_slippage(cache_dir: Path | str) -> dict[str, Any]:
    """Sample real historical Deribit option trades on `history.deribit.com` across 2025-2026 to measure
    empirical trade-vs-mark slippage and verify retention boundaries (read-only public GET).
    """
    out_dir = Path(cache_dir).resolve()
    out_file = out_dir / "deribit_historical_trade_slippage_sample.json"
    if out_file.exists():
        return json.loads(out_file.read_text(encoding="utf-8"))

    probe_dates = [
        "2024-06-01", "2024-12-01", "2025-03-01", "2025-06-01", "2025-09-01",
        "2025-12-01", "2026-03-01", "2026-06-01", "2026-09-01", "2026-11-15",
    ]
    rel_slips: list[float] = []
    und_slips_bps: list[float] = []
    by_date: dict[str, Any] = {}

    with httpx.Client(timeout=15.0) as client:
        for ds in probe_dates:
            t0 = int(datetime.strptime(ds, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
            r = client.get(
                DERIBIT_HISTORY_TRADES_URL,
                params={
                    "currency": "BTC",
                    "kind": "option",
                    "start_timestamp": t0,
                    "end_timestamp": t0 + 3 * HOUR_MS,
                    "count": 200,
                },
            )
            trades = r.json().get("result", {}).get("trades", []) if r.status_code == 200 else []
            d_rel = []
            d_ubps = []
            for tr in trades:
                px = tr.get("price")
                mk = tr.get("mark_price")
                if px and mk and float(mk) > 0.002:  # Filter deep-OTM dust (<20 bps mark)
                    rel = abs(float(px) - float(mk)) / float(mk)
                    ubps = abs(float(px) - float(mk)) * 10_000.0
                    d_rel.append(rel * 100.0)
                    d_ubps.append(ubps)
                    rel_slips.append(rel * 100.0)
                    und_slips_bps.append(ubps)
            by_date[ds] = {
                "trades_returned": len(trades),
                "non_dust_trades": len(d_rel),
                "median_abs_trade_minus_mark_pct": round(statistics.median(d_rel), 3) if d_rel else None,
                "median_abs_trade_minus_mark_und_bps": round(statistics.median(d_ubps), 2) if d_ubps else None,
            }

    summary = {
        "pit_class": PIT_RECONSTRUCTED,
        "note": "Trade prints only (no historical L1/L2 bid/ask orderbook quotes); 2024 probes test retention cutoff.",
        "by_date": by_date,
        "pooled_non_dust_trades": len(rel_slips),
        "pooled_median_trade_vs_mark_pct": round(statistics.median(rel_slips), 3) if rel_slips else None,
        "pooled_p90_trade_vs_mark_pct": round(sorted(rel_slips)[int(0.9 * (len(rel_slips) - 1))], 3) if rel_slips else None,
        "pooled_median_trade_vs_mark_und_bps": round(statistics.median(und_slips_bps), 2) if und_slips_bps else None,
    }
    out_file.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
    return summary


def simulate_5m_delta_hedged_straddle(
    open_px_by_open: dict[int, float],
    *,
    entry_ms: int,
    horizon_days: int,
    dvol_pct: float,
    hedge_interval_hours: int = 1,
) -> dict[str, Any] | None:
    """Simulate a 1-unit BTC notional ATM straddle priced at DVOL (`r=0`) and discretely delta-hedged
    on the actual verified BTCUSDT 5m price path over `[entry_ms .. entry_ms + horizon_days * DAY_MS]`.

    Returns exact gross PnL (as fraction of initial BTC spot notional), cumulative delta turnover,
    and intrinsic payoff — strictly labeled SYNTHETIC_BS_STRADDLE_DVOL_PROXY_NOT_ACTUAL_OPTION_QUOTES.
    """
    s0 = open_px_by_open.get(entry_ms)
    expiry_ms = entry_ms + horizon_days * DAY_MS
    s_end = open_px_by_open.get(expiry_ms)
    if not s0 or not s_end or dvol_pct <= 0.0:
        return None

    sigma = dvol_pct / 100.0
    t_total_yr = horizon_days / 365.0
    prem_frac, delta_prev = bs_atm_straddle_price_btc(s0, s0, t_total_yr, sigma)
    # Initial delta of ATM straddle is ~0 (tiny positive N(d1)-0.5 ~ 0.01)
    hedge_pos = -delta_prev  # For LONG straddle, short delta_prev of perpetual
    cum_hedge_turn = abs(hedge_pos)
    hedge_pnl_long_frac = 0.0

    step_ms = hedge_interval_hours * HOUR_MS
    n_steps = (horizon_days * 24) // hedge_interval_hours
    prev_px = s0
    for step in range(1, n_steps + 1):
        t_ms = entry_ms + step * step_ms
        px = open_px_by_open.get(t_ms)
        if not px:
            return None
        # Mark-to-market perpetual hedge PnL over (prev_px -> px) as fraction of initial notional s0
        hedge_pnl_long_frac += hedge_pos * ((px - prev_px) / s0)
        rem_yr = max(0.0, (expiry_ms - t_ms) / (365.0 * DAY_MS))
        if step < n_steps:
            _, new_delta = bs_atm_straddle_price_btc(px, s0, rem_yr, sigma)
            new_hedge = -new_delta
            cum_hedge_turn += abs(new_hedge - hedge_pos)
            hedge_pos = new_hedge
        else:
            # Close remaining hedge at expiry
            cum_hedge_turn += abs(hedge_pos)
            hedge_pos = 0.0
        prev_px = px

    payoff_frac = abs(s_end - s0) / s0
    # Gross PnL of LONG delta-hedged ATM straddle (as fraction of underlying notional)
    long_gross_frac = payoff_frac - prem_frac + hedge_pnl_long_frac
    # Gross PnL of SHORT delta-hedged ATM straddle = exact negative
    short_gross_frac = -long_gross_frac
    return {
        "prem_frac": prem_frac,
        "payoff_frac": payoff_frac,
        "long_gross_frac": long_gross_frac,
        "short_gross_frac": short_gross_frac,
        "cum_hedge_turnover": cum_hedge_turn,
    }


def evaluate_straddle_policy(
    records: Sequence[dict[str, Any]],
    *,
    horizon_days: int,
    direction_fn: Any,  # returns -1 (short vol), +1 (long vol), or 0 (flat)
    option_friction_und_bps: float,
    perp_hedge_fee_bps: float,
    margin_ratio: float = 0.20,  # 20% initial margin (5x notional) for short-option capital base
) -> dict[str, Any]:
    """Evaluate non-overlapping 1D or 3D synthetic delta-hedged ATM straddle strategy net of
    option spread + Deribit option/delivery fees + perpetual delta-hedging costs + margin tail risk.
    """
    step = horizon_days
    sel = [records[i] for i in range(0, len(records), step)]
    if not sel:
        return {"n_slots": 0}

    opt_cost = option_friction_und_bps / 10_000.0
    hedge_rate = perp_hedge_fee_bps / 10_000.0
    ppy = 365.0 / float(horizon_days)

    gross_notional_rets: list[float] = []
    net_notional_rets: list[float] = []
    net_margin_rets: list[float] = []
    n_short = 0
    n_long = 0
    n_flat = 0
    total_opt_cost = 0.0
    total_hedge_cost = 0.0

    for r in sel:
        sig = int(direction_fn(r))
        if sig == 0:
            n_flat += 1
            gross_notional_rets.append(0.0)
            net_notional_rets.append(0.0)
            net_margin_rets.append(0.0)
            continue
        if sig == -1:
            n_short += 1
            g = float(r["straddle"]["short_gross_frac"])
        else:
            n_long += 1
            g = float(r["straddle"]["long_gross_frac"])
        h_cost = hedge_rate * float(r["straddle"]["cum_hedge_turnover"])
        net_n = g - opt_cost - h_cost
        total_opt_cost += opt_cost
        total_hedge_cost += h_cost
        gross_notional_rets.append(g)
        net_notional_rets.append(net_n)
        # Return on 20% margin capital (capped at -100% wipeout on margin!)
        net_margin_rets.append(max(-1.0, net_n / margin_ratio))

    n = len(net_notional_rets)
    n_trades = n_short + n_long
    mean_g = sum(gross_notional_rets) / n
    mean_net = sum(net_notional_rets) / n
    var_net = sum((x - mean_net) ** 2 for x in net_notional_rets) / max(1, n - 1)
    sd_net = math.sqrt(max(var_net, 0.0))
    sharpe = (mean_net / sd_net) * math.sqrt(ppy) if sd_net > 1e-12 else 0.0

    # Equity curve on margin capital (20% initial margin)
    eq_m = 1.0
    peak_m = 1.0
    max_dd_m = 0.0
    margin_wipeout = False
    for rm in net_margin_rets:
        eq_m *= (1.0 + rm)
        if eq_m <= 0.05:
            margin_wipeout = True
            eq_m = max(0.0, eq_m)
        if eq_m > peak_m:
            peak_m = eq_m
        dd = (peak_m - eq_m) / peak_m if peak_m > 0.0 else 1.0
        if dd > max_dd_m:
            max_dd_m = dd

    # Uncompounded cumulative notional PnL + tail-risk metrics
    sorted_net = sorted(net_notional_rets)
    p01_notional = _quantile_sorted(sorted_net, 0.01)
    tail_1pct = [x for x in sorted_net if x <= p01_notional]
    cvar99_notional = sum(tail_1pct) / len(tail_1pct) if tail_1pct else sorted_net[0]
    worst_notional = sorted_net[0]
    worst_margin = min(net_margin_rets)

    pos_s = sum(x for x in net_notional_rets if x > 0.0)
    neg_s = abs(sum(x for x in net_notional_rets if x < 0.0))
    pf = (pos_s / neg_s) if neg_s > 1e-12 else (None if pos_s > 0.0 else 0.0)

    boot = circular_block_bootstrap_ci(net_notional_rets, block_len=(10 if horizon_days == 1 else 5))
    _, n_eff = newey_west_hac_variance(net_notional_rets, max_lag=5)

    return {
        "n_slots": n,
        "n_trades": n_trades,
        "n_short": n_short,
        "n_long": n_long,
        "n_flat": n_flat,
        "n_eff": round(n_eff, 2),
        "option_friction_und_bps": option_friction_und_bps,
        "perp_hedge_fee_bps": perp_hedge_fee_bps,
        "margin_ratio": margin_ratio,
        "gross_cum_notional_pct": round(sum(gross_notional_rets) * 100.0, 2),
        "net_cum_notional_pct": round(sum(net_notional_rets) * 100.0, 2),
        "mean_net_bps_per_slot": round(mean_net * 10_000.0, 2),
        "mean_net_bps_ci95": [
            round((boot["ci95_low"] or 0.0) * 10_000.0, 2),
            round((boot["ci95_high"] or 0.0) * 10_000.0, 2),
        ],
        "option_cost_cum_pct": round(total_opt_cost * 100.0, 2),
        "hedge_cost_cum_pct": round(total_hedge_cost * 100.0, 2),
        "ann_sharpe": round(sharpe, 3),
        "profit_factor": round(pf, 3) if pf is not None else None,
        "worst_period_notional_pct": round(worst_notional * 100.0, 2),
        "cvar99_notional_pct": round(cvar99_notional * 100.0, 2),
        "worst_period_on_20pct_margin_pct": round(worst_margin * 100.0, 2),
        "max_drawdown_on_20pct_margin_pct": round(max_dd_m * 100.0, 2),
        "margin_wipeout_flag": margin_wipeout,
    }


def run_vol_econ_discovery(
    *,
    repo_root: Path | str = Path(r"D:\Workspaces\besttime-crypto-v2"),
    source_commit: str = "fd9ccaf8ad61b057ed04fd81a600035c1ef7428d",
    work_dir: Path | str = Path(r"D:\Workspaces\besttime-crypto-v2\pit_research_exports\c4_vol_econ_discovery"),
) -> dict[str, Any]:
    """Execute Workstreams C & D end-to-end: Deribit DVOL + C4 IV-vs-RV discovery + pre-registered
    synthetic ATM straddle friction/delta-hedge/tail-risk feasibility test."""
    repo = Path(repo_root).resolve()
    wdir = Path(work_dir).resolve()
    _guard_outside_evidence_roots(wdir, FORBIDDEN_PARALLEL_WRITE_ROOTS)
    wdir.mkdir(parents=True, exist_ok=True)

    run_utc = stamp(utc_ms())

    # 1. Fetch/verify Deribit 1D DVOL (2021-03-25..2026-12-01) & sample historical option trade slippage
    dvol_by_start, dvol_prov = fetch_deribit_dvol_1d_span(wdir / "raw_dvol")
    trade_slip_sample = sample_historical_option_trade_slippage(wdir)
    live_chain_audit_p = wdir / "deribit_chain_audit.json"
    live_chain_audit = json.loads(live_chain_audit_p.read_text(encoding="utf-8")) if live_chain_audit_p.exists() else None

    # 2. Load verified 2020-2026 5m archives (cached, 83/83 SHA-256 verified)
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

    def predict_c4(art: dict[str, Any], rv1: float, rv7: float, rv30: float) -> float:
        c = art["coefficients"]
        return max(float(art["forecast_floor"]), c["intercept"] + c["rv_1d"] * rv1 + c["rv_7d"] * rv7 + c["rv_30d"] * rv30)

    # 3. Build matched IV-vs-RV + 5m delta-hedged straddle records for 2021-04-01..2026-11-30
    # Split: DEV calibration = 2021-04-01..2023-12-31 (ZERO 2024-2026 policy tuning!)
    #        Post-Lock Eval  = 2024-01-01..2026-11-30 (DIAGNOSTIC_QUASI_OOS)
    horizons_out: dict[str, Any] = {}
    with HistoricalReplayStore(par_dir / "har_rv_historical_replay.sqlite") as store:
        for h in (1, 3):
            hac_lag = 5 if h == 1 else 8
            block_len = 10 if h == 1 else 15
            art = c4_arts[h]
            fl_c4 = float(art["forecast_floor"])
            fl_b2 = b2_floors[h]

            replay_rows = [
                r for r in store.fetch_rows(model_id=f"FROZEN_B2_HAR_RV_{h}D", horizon_days=h, lag_scenario="LAG_75S_COLLECTOR_MIRROR")
                if r["target_mature"] == 1 and r["target_status"] == FEATURE_READY and r["realized_rv"] is not None
                and r["as_of_utc"] >= "2021-04-01T00:00:00.000Z"
            ]

            matched: list[dict[str, Any]] = []
            for r in replay_rows:
                as_of_ms = parse_stamp(r["as_of_utc"])
                # Strictly causal DVOL candle: D-1 00:00Z..D 00:00Z (closes at D 00:00Z <= 00:05Z - 75s)
                dvol_day_start = (as_of_ms // DAY_MS) * DAY_MS - DAY_MS
                dvol_ent = dvol_by_start.get(dvol_day_start)
                if dvol_ent is None or dvol_ent["candle_end_ms"] + 75_000 > as_of_ms:
                    continue
                dvol_pct = float(dvol_ent["close"])
                dvol_daily_var = ((dvol_pct / 100.0) ** 2) / 365.0

                rv1, rv7, rv30 = float(r["rv_1d"]), float(r["rv_7d"]), float(r["rv_30d"])
                c4_hat = predict_c4(art, rv1, rv7, rv30)
                b2_hat = float(r["rv_hat"])
                ew_hat = max(fl_b2, ewma_by_day[parse_stamp(r["event_time_utc"]) - (DAY_MS - 1)])
                realized_rv = float(r["realized_rv"])

                strad = simulate_5m_delta_hedged_straddle(
                    open_px, entry_ms=as_of_ms, horizon_days=h, dvol_pct=dvol_pct, hedge_interval_hours=1
                )
                if strad is None:
                    continue

                c4_vol_pct = 100.0 * math.sqrt(365.0 * c4_hat)
                b2_vol_pct = 100.0 * math.sqrt(365.0 * b2_hat)
                ew_vol_pct = 100.0 * math.sqrt(365.0 * ew_hat)
                real_vol_pct = 100.0 * math.sqrt(365.0 * realized_rv)

                matched.append({
                    "as_of_utc": r["as_of_utc"],
                    "day_utc": r["as_of_utc"][:10],
                    "dvol_pct": dvol_pct,
                    "dvol_daily_var": dvol_daily_var,
                    "c4_hat": c4_hat,
                    "b2_hat": b2_hat,
                    "ew_hat": ew_hat,
                    "rv_1d": rv1,
                    "realized_rv": realized_rv,
                    "c4_vol_pct": c4_vol_pct,
                    "b2_vol_pct": b2_vol_pct,
                    "ew_vol_pct": ew_vol_pct,
                    "real_vol_pct": real_vol_pct,
                    "spread_dvol_minus_c4_vol": dvol_pct - c4_vol_pct,
                    "spread_dvol_minus_b2_vol": dvol_pct - b2_vol_pct,
                    "spread_dvol_minus_ew_vol": dvol_pct - ew_vol_pct,
                    "realized_vrp_vol": dvol_pct - real_vol_pct,
                    "straddle": strad,
                })

            dev = [x for x in matched if x["day_utc"] <= "2023-12-31"]
            evl = [x for x in matched if x["day_utc"] >= "2024-01-01"]

            # Lock pre-registered thresholds STRICTLY from 2021-04..2023-12 DEV!
            dev_c4_spreads = sorted(x["spread_dvol_minus_c4_vol"] for x in dev)
            dev_ew_spreads = sorted(x["spread_dvol_minus_ew_vol"] for x in dev)
            q_short_c4 = _quantile_sorted(dev_c4_spreads, 0.50)  # DEV median spread (short vol when IV rich)
            q_hi_c4 = _quantile_sorted(dev_c4_spreads, 0.67)     # DEV top tertile -> short vol
            q_lo_c4 = _quantile_sorted(dev_c4_spreads, 0.15)     # DEV bottom 15% -> long vol (IV cheap)
            q_short_ew = _quantile_sorted(dev_ew_spreads, 0.50)

            # A. Predictive comparison on 2024-2026: C4 vs DVOL^2 vs Frozen B2 vs EWMA
            ys = [x["realized_rv"] for x in evl]
            prevs = [x["rv_1d"] for x in evl]
            m_c4 = compute_rv_metrics(ys, [x["c4_hat"] for x in evl], prevs, forecast_floor=fl_c4, horizon_days=h)
            m_dvol = compute_rv_metrics(ys, [x["dvol_daily_var"] for x in evl], prevs, forecast_floor=fl_c4, horizon_days=h)
            m_b2 = compute_rv_metrics(ys, [x["b2_hat"] for x in evl], prevs, forecast_floor=fl_b2, horizon_days=h)
            m_ew = compute_rv_metrics(ys, [x["ew_hat"] for x in evl], prevs, forecast_floor=fl_b2, horizon_days=h)

            d_c4_dvol = [a - b for a, b in zip(m_c4["_qlike_vec"], m_dvol["_qlike_vec"])]
            d_dvol_b2 = [a - b for a, b in zip(m_dvol["_qlike_vec"], m_b2["_qlike_vec"])]

            # Does C4's causal spread (DVOL - C4_vol_hat) predict realized VRP (DVOL - realized_vol) and short-straddle gross PnL?
            sp_c4 = [x["spread_dvol_minus_c4_vol"] for x in evl]
            vrp_y = [x["realized_vrp_vol"] for x in evl]
            s_pnl = [x["straddle"]["short_gross_frac"] for x in evl]
            b_vrp = _fit_ols_deterministic([[v] for v in sp_c4], vrp_y)

            # B. Executable Straddle Feasibility Matrix (0 bps frictionless, 17.5 bps median PIT_VERIFIED + 5 bps hedge, 35 bps stressed + 7 bps hedge)
            # Median PIT_VERIFIED live ATM spread = 10 bps/leg -> half-spread on 2 legs = 10 bps + 6 bps Deribit option taker + 1.5 bps delivery = 17.5 bps!
            friction_scenarios = [
                ("FRICTIONLESS_0BPS", 0.0, 0.0),
                ("DERIBIT_MEDIAN_PIT_VERIFIED", 17.5, 5.0),
                ("DERIBIT_STRESSED_P90", 35.0, 7.0),
            ]
            policies = [
                ("P0_ALWAYS_SHORT_STRADDLE", lambda r: -1),
                ("P1_C4_SHORT_POSITIVE_SPREAD", lambda r: -1 if r["spread_dvol_minus_c4_vol"] > 0.0 else 0),
                ("P2_C4_SHORT_ABOVE_DEV_MEDIAN", lambda r, th=q_short_c4: -1 if r["spread_dvol_minus_c4_vol"] > th else 0),
                ("P3_C4_TWO_SIDED_DEV_TERTILES", lambda r, hi=q_hi_c4, lo=q_lo_c4: (-1 if r["spread_dvol_minus_c4_vol"] > hi else (1 if r["spread_dvol_minus_c4_vol"] < lo else 0))),
                ("P4_EWMA_SHORT_ABOVE_DEV_MEDIAN", lambda r, th=q_short_ew: -1 if r["spread_dvol_minus_ew_vol"] > th else 0),
            ]

            econ_matrix: dict[str, Any] = {}
            for sc_name, opt_bps, hdg_bps in friction_scenarios:
                econ_matrix[sc_name] = {
                    p_name: evaluate_straddle_policy(
                        evl, horizon_days=h, direction_fn=p_fn,
                        option_friction_und_bps=opt_bps, perp_hedge_fee_bps=hdg_bps, margin_ratio=0.20,
                    )
                    for p_name, p_fn in policies
                }

            horizons_out[f"{h}d"] = {
                "dev_calibration_period": {"start": dev[0]["day_utc"], "end": dev[-1]["day_utc"], "n": len(dev)},
                "eval_period": {"start": evl[0]["day_utc"], "end": evl[-1]["day_utc"], "n": len(evl)},
                "locked_dev_thresholds_vol_pts": {
                    "c4_spread_dev_median": round(q_short_c4, 3),
                    "c4_spread_dev_p67": round(q_hi_c4, 3),
                    "c4_spread_dev_p15": round(q_lo_c4, 3),
                    "ewma_spread_dev_median": round(q_short_ew, 3),
                },
                "predictive_vs_dvol_2024_2026": {
                    "c4_qlike": m_c4["qlike"],
                    "dvol_implied_qlike": m_dvol["qlike"],
                    "frozen_b2_qlike": m_b2["qlike"],
                    "ewma_094_qlike": m_ew["qlike"],
                    "c4_vs_dvol_dqlike": sum(d_c4_dvol) / len(d_c4_dvol),
                    "c4_vs_dvol_ci95": [
                        circular_block_bootstrap_ci(d_c4_dvol, block_len=block_len)["ci95_low"],
                        circular_block_bootstrap_ci(d_c4_dvol, block_len=block_len)["ci95_high"],
                    ],
                    "c4_vs_dvol_dm": dm_hac_test(m_c4["_qlike_vec"], m_dvol["_qlike_vec"], max_lag=hac_lag),
                    "dvol_vs_b2_dqlike": sum(d_dvol_b2) / len(d_dvol_b2),
                    "dvol_vs_b2_dm": dm_hac_test(m_dvol["_qlike_vec"], m_b2["_qlike_vec"], max_lag=hac_lag),
                },
                "vrp_signal_diagnostics_2024_2026": {
                    "mean_dvol_pct": round(sum(x["dvol_pct"] for x in evl) / len(evl), 2),
                    "mean_realized_vol_pct": round(sum(x["real_vol_pct"] for x in evl) / len(evl), 2),
                    "mean_c4_vol_pct": round(sum(x["c4_vol_pct"] for x in evl) / len(evl), 2),
                    "mean_realized_vrp_vol_pts": round(sum(vrp_y) / len(vrp_y), 2),
                    "pct_days_dvol_gt_realized": round(100.0 * sum(1 for v in vrp_y if v > 0.0) / len(vrp_y), 2),
                    "corr_c4_spread_vs_realized_vrp_pearson": _pearson(sp_c4, vrp_y),
                    "corr_c4_spread_vs_realized_vrp_spearman": _spearman(sp_c4, vrp_y),
                    "corr_c4_spread_vs_short_straddle_gross_spearman": _spearman(sp_c4, s_pnl),
                    "ols_realized_vrp_on_c4_spread": {"intercept": b_vrp[0], "slope": b_vrp[1]},
                },
                "synthetic_straddle_feasibility_2024_2026": {
                    "provenance_disclosure": "SYNTHETIC_BS_STRADDLE_DVOL_PROXY_NOT_ACTUAL_OPTION_QUOTES",
                    "matrix": econ_matrix,
                },
            }

    report = {
        "generated_at_utc": run_utc,
        "source_commit": source_commit,
        "options_historical_data_classification": "PARTIAL",
        "pit_source_classification": {
            "deribit_dvol_1d_2021_2026": PIT_RECONSTRUCTED,
            "binance_vision_um_kline_5m_2020_2026": PIT_RECONSTRUCTED,
            "deribit_history_option_trades_2025_2026": PIT_RECONSTRUCTED,
            "deribit_live_option_chain_20261208_20261210": PIT_VERIFIED,
            "deribit_historical_l1_l2_bid_ask_2021_2026": PIT_UNVERIFIED,
        },
        "dvol_provenance": dvol_prov,
        "historical_trade_slippage_sample": trade_slip_sample,
        "live_pit_verified_chain_spreads": live_chain_audit.get("live_pit_verified_option_chain") if live_chain_audit else None,
        "horizons": horizons_out,
        "live_trading": "DISABLED",
    }
    report["manifest_sha256"] = hashlib.sha256(canonical(report)).hexdigest()
    (repo / "c4_volatility_economic_discovery.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    return report


if __name__ == "__main__":
    res = run_vol_econ_discovery()
    print(json.dumps({
        "dvol_candles": res["dvol_provenance"]["valid_candle_count"],
        "dvol_missing": res["dvol_provenance"]["missing_day_count"],
        "manifest_sha256": res["manifest_sha256"],
    }, indent=2))
