"""Fail-Fast 14D-30D Long-Tenor Feasibility Screen & Non-Trading C4 Risk Applications.

Strictly read-only research module reusing existing verified 2020-2026 Binance 5m archives,
2021-2026 Deribit 1D DVOL, and live PIT_VERIFIED Deribit option chain spread statistics.
Zero large new downloads, zero live trading, zero mutation of frozen B2 / C4 shadow / collector.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Sequence

from pit_collector.config import canonical, parse_stamp, stamp, utc_ms
from .baselines import DEFAULT_EWMA_DECAY, _quantile_sorted, qlike_loss
from .dataset import FIVE_MIN_MS
from .features import FEATURE_READY
from .forward_har import TARGET_START_OFFSET_MS, load_frozen_har_rv_artifact
from .historical import _guard_outside_evidence_roots, iter_year_months
from .historical_pit_eval import (
    FORBIDDEN_PARALLEL_WRITE_ROOTS,
    HistoricalReplayStore,
    PIT_RECONSTRUCTED,
    PIT_VERIFIED,
    PhaseFCandidateRow,
    WLSQlikeHARModel,
    bootstrap_sharpe_diff,
    build_causal_ewma_series,
    circular_block_bootstrap_ci,
    compute_rolling_target_rv,
    compute_rv_metrics,
    dm_hac_test,
    download_replay_um_5m_archives,
    evaluate_vol_target_strategy,
    load_verified_5m_bar_index,
    newey_west_hac_variance,
    precompute_daily_metrics_table,
)
from .targets import DAY_MS
from .vol_econ_discovery import bs_atm_straddle_price_btc, fetch_deribit_dvol_1d_span, simulate_5m_delta_hedged_straddle


# ---------------------------------------------------------------------------
# Statistical Helpers for Tail Risk (Pinball, FZ0 ES, Kupiec, ROC-AUC, PR-AUC)
# ---------------------------------------------------------------------------

def pinball_loss(y: float, q_hat: float, alpha: float) -> float:
    diff = y - q_hat
    return alpha * diff if diff >= 0.0 else (alpha - 1.0) * diff


def fz0_var_es_loss(y: float, var_hat: float, es_hat: float, alpha: float) -> float:
    """Strictly consistent Fissler-Ziegel (2016) zero-homogeneous joint VaR/ES loss (negative tail)."""
    # Requires es_hat < 0 (lower tail loss); clip safely to avoid log(<=0)
    e = min(es_hat, -1e-6)
    hit = 1.0 if y <= var_hat else 0.0
    return (hit * (var_hat - y)) / (alpha * (-e)) + (var_hat / e) + math.log(-e) - 1.0


def kupiec_pof_pvalue(n: int, breaches: int, alpha: float) -> float:
    """Kupiec (1995) Proportion-of-Failures likelihood ratio test p-value (chi2_1 = erfc(sqrt(LR/2)))."""
    if n <= 0:
        return 1.0
    p_hat = breaches / float(n)
    if p_hat <= 0.0:
        lr = -2.0 * (n * math.log(1.0 - alpha))
    elif p_hat >= 1.0:
        lr = -2.0 * (n * math.log(alpha))
    else:
        ll_null = breaches * math.log(alpha) + (n - breaches) * math.log(1.0 - alpha)
        ll_alt = breaches * math.log(p_hat) + (n - breaches) * math.log(1.0 - p_hat)
        lr = max(0.0, -2.0 * (ll_null - ll_alt))
    return math.erfc(math.sqrt(lr / 2.0))


def roc_and_pr_auc(y_bin: Sequence[int], scores: Sequence[float]) -> tuple[float | None, float | None]:
    """Exact rank-based ROC-AUC and Average Precision (PR-AUC) for binary stress events."""
    n = len(y_bin)
    n_pos = sum(y_bin)
    n_neg = n - n_pos
    if n_pos == 0 or n_neg == 0:
        return None, None
    pairs = sorted(zip(scores, y_bin), key=lambda x: x[0], reverse=True)
    tp = 0
    fp = 0
    roc_area = 0.0
    pr_sum = 0.0
    prev_fp = 0
    prev_tp = 0
    i = 0
    while i < n:
        j = i
        while j + 1 < n and pairs[j + 1][0] == pairs[i][0]:
            j += 1
        pos_g = sum(pairs[k][1] for k in range(i, j + 1))
        neg_g = (j - i + 1) - pos_g
        tp += pos_g
        fp += neg_g
        # Trapezoidal ROC step
        roc_area += (fp - prev_fp) * 0.5 * (tp + prev_tp)
        if pos_g > 0:
            pr_sum += pos_g * (tp / float(tp + fp))
        prev_tp, prev_fp = tp, fp
        i = j + 1
    return roc_area / float(n_pos * n_neg), pr_sum / float(n_pos)


def evaluate_circuit_breaker(
    *,
    dates_utc: Sequence[str],
    vol_hats: Sequence[float],
    fwd_returns: Sequence[float],
    enter_high_vol_th: float,
    exit_low_vol_th: float,
    reduced_weight: float = 0.5,
    cooldown_days: int = 3,
    friction_bps: float = 10.0,
) -> dict[str, Any]:
    """Low-turnover volatility-regime circuit breaker with hysteresis cooldown.

    Stays 1.0 (100% invested) in normal regime; drops to `reduced_weight` when `vol_hat > enter_high_vol_th`;
    returns to 1.0 only after `vol_hat < exit_low_vol_th` for `cooldown_days` consecutive days.
    """
    n = len(dates_utc)
    if n == 0:
        return {"n": 0}
    cost_rate = friction_bps / 10_000.0
    in_stress = False
    calm_streak = 0
    w_prev_drifted = 0.0
    net_rets: list[float] = []
    weights: list[float] = []
    turnovers: list[float] = []
    fee_drags: list[float] = []
    regime_switches = 0

    for vh, r_asset in zip(vol_hats, fwd_returns):
        if not in_stress:
            if vh > enter_high_vol_th:
                in_stress = True
                calm_streak = 0
                regime_switches += 1
        else:
            if vh < exit_low_vol_th:
                calm_streak += 1
                if calm_streak >= cooldown_days:
                    in_stress = False
                    calm_streak = 0
                    regime_switches += 1
            else:
                calm_streak = 0

        w_t = reduced_weight if in_stress else 1.0
        turn = abs(w_t - w_prev_drifted)
        fee = cost_rate * turn
        g_ret = w_t * r_asset
        n_ret = g_ret - fee
        net_rets.append(n_ret)
        weights.append(w_t)
        turnovers.append(turn)
        fee_drags.append(fee)
        denom = 1.0 + g_ret
        w_prev_drifted = (w_t * (1.0 + r_asset) / denom) if denom > 1e-9 else 0.0

    years = n / 365.0
    eq = 1.0
    peak = 1.0
    max_dd = 0.0
    for nr in net_rets:
        eq *= (1.0 + nr)
        if eq > peak:
            peak = eq
        dd = (peak - eq) / peak if peak > 0.0 else 0.0
        if dd > max_dd:
            max_dd = dd

    mean_n = sum(net_rets) / n
    sd_n = math.sqrt(sum((x - mean_n) ** 2 for x in net_rets) / max(1, n - 1))
    ann_vol = sd_n * math.sqrt(365.0)
    ann_ret = mean_n * 365.0
    cagr = (eq ** (1.0 / years) - 1.0) if (years > 0.0 and eq > 0.0) else -1.0
    sharpe = (ann_ret / ann_vol) if ann_vol > 1e-12 else 0.0

    sorted_r = sorted(net_rets)
    p01 = _quantile_sorted(sorted_r, 0.01)
    tail = [x for x in sorted_r if x <= p01]
    cvar99 = sum(tail) / len(tail) if tail else sorted_r[0]
    avg_w = sum(weights) / n

    return {
        "n_days": n,
        "regime_switches": regime_switches,
        "pct_days_in_stress": round(100.0 * sum(1 for w in weights if w < 0.999) / n, 2),
        "avg_exposure": round(avg_w, 4),
        "net_cagr_pct": round(cagr * 100.0, 2),
        "ann_vol_pct": round(ann_vol * 100.0, 2),
        "sharpe": round(sharpe, 3),
        "max_drawdown_pct": round(max_dd * 100.0, 2),
        "cvar99_daily_pct": round(cvar99 * 100.0, 2),
        "worst_day_pct": round(sorted_r[0] * 100.0, 2),
        "ann_turnover": round(sum(turnovers) / years, 2),
        "total_fee_drag_pct": round(sum(fee_drags) * 100.0, 2),
        "fko_gamma4_ann_pct": round((ann_ret - 2.0 * (ann_vol ** 2)) * 100.0, 2),
        "_net_rets": net_rets,
    }


# ---------------------------------------------------------------------------
# End-to-End Fail-Fast Screen Runner (Sections B & C)
# ---------------------------------------------------------------------------

def run_fail_fast_screen(
    *,
    repo_root: Path | str = Path(r"D:\Workspaces\besttime-crypto-v2"),
    source_commit: str = "fd9ccaf8ad61b057ed04fd81a600035c1ef7428d",
    work_dir: Path | str = Path(r"D:\Workspaces\besttime-crypto-v2\pit_research_exports\c4_fail_fast_screen"),
) -> dict[str, Any]:
    repo = Path(repo_root).resolve()
    wdir = Path(work_dir).resolve()
    _guard_outside_evidence_roots(wdir, FORBIDDEN_PARALLEL_WRITE_ROOTS)
    wdir.mkdir(parents=True, exist_ok=True)
    run_utc = stamp(utc_ms())

    # 1. Reuse existing verified 2020-2026 Binance 5m archives + cached 2021-2026 Deribit 1D DVOL (zero downloads!)
    par_dir = repo / "pit_research_exports" / "har_rv_parallel_eval"
    disc_dir = repo / "pit_research_exports" / "c4_vol_econ_discovery"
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
    dvol_by_start, _ = fetch_deribit_dvol_1d_span(disc_dir / "raw_dvol")

    # Load frozen C4 1D/3D and Frozen B2 1D/3D
    c4_1d_art = json.loads((par_dir / "candidates" / "phase_f_candidate_1d_v1.json").read_text(encoding="utf-8"))
    c4_3d_art = json.loads((par_dir / "candidates" / "phase_f_candidate_3d_v1.json").read_text(encoding="utf-8"))
    b2_1d_m, _ = load_frozen_har_rv_artifact(r"D:\pit_forward_forecasts\models\har_rv_1d_frozen_v1.json")
    b2_3d_m, _ = load_frozen_har_rv_artifact(r"D:\pit_forward_forecasts\models\har_rv_3d_frozen_v1.json")

    def pred_lin(coefs: dict[str, float], floor: float, rv1: float, rv7: float, rv30: float) -> float:
        return max(floor, coefs["intercept"] + coefs["rv_1d"] * rv1 + coefs["rv_7d"] * rv7 + coefs["rv_30d"] * rv30)

    # Load live/12-date long-tenor chain probe if present
    chain_probe_p = wdir / "long_tenor_chain_probe.json"
    chain_probe = json.loads(chain_probe_p.read_text(encoding="utf-8")) if chain_probe_p.exists() else None

    # -----------------------------------------------------------------------
    # SECTION B: 14D & 30D Horizon-Matched Predictive & Break-Even Cost Screen
    # -----------------------------------------------------------------------
    latest_close = max(int(b.values["close_time_ms"]) for b in bars.values())
    limit_ms = latest_close + 60_000
    cutoff_2024_ms = int(datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)

    # Precompute daily decision records for 2020-02-01 .. 2026-11-30
    cur = datetime(2020, 2, 1, tzinfo=timezone.utc)
    end_dt = datetime(2026, 11, 30, tzinfo=timezone.utc)
    base_days: list[dict[str, Any]] = []
    while cur <= end_dt:
        d_str = cur.strftime("%Y-%m-%d")
        c_ms = int(cur.timestamp() * 1000)
        as_of_ms = c_ms + TARGET_START_OFFSET_MS
        prev_d = c_ms - DAY_MS
        rvs = [daily[prev_d - k * DAY_MS]["rv"] for k in range(30) if (prev_d - k * DAY_MS) in daily]
        if len(rvs) == 30:
            rv1 = rvs[0]
            rv7 = sum(rvs[:7]) / 7.0
            rv30 = sum(rvs[:30]) / 30.0
            ew = ewma_by_day[prev_d]
            dvol_ent = dvol_by_start.get(prev_d)
            dvol_pct = float(dvol_ent["close"]) if dvol_ent else None
            base_days.append({
                "day_utc": d_str,
                "as_of_ms": as_of_ms,
                "rv_1d": rv1,
                "rv_7d": rv7,
                "rv_30d": rv30,
                "ewma": ew,
                "dvol_pct": dvol_pct,
                "c4_1d": pred_lin(c4_1d_art["coefficients"], float(c4_1d_art["forecast_floor"]), rv1, rv7, rv30),
                "c4_3d": pred_lin(c4_3d_art["coefficients"], float(c4_3d_art["forecast_floor"]), rv1, rv7, rv30),
                "b2_1d": pred_lin(b2_1d_m.coefficients, float(b2_1d_m.forecast_floor), rv1, rv7, rv30),
                "b2_3d": pred_lin(b2_3d_m.coefficients, float(b2_3d_m.forecast_floor), rv1, rv7, rv30),
            })
        cur += timedelta(days=1)

    # Fast prefix-sum exact rolling target RV over daily_table (wait: verify target uses 00:05Z rolling vs exact compute_rolling_target_rv!)
    # Use exact compute_rolling_target_rv on `bars` for 100% parity with N5/N6!
    # Optimize by computing 1-day rolling RV starting at `D 00:05:00Z` once per day D, then averaging 14 or 30 consecutive days!
    roll_1d_rv: dict[int, float] = {}
    for bd in base_days:
        t0 = bd["as_of_ms"]
        val, mat, st = compute_rolling_target_rv(bars, target_start_ms=t0, horizon_days=1, horizon_end_limit_ms=limit_ms)
        if mat and st == FEATURE_READY and val is not None and val > 0.0:
            roll_1d_rv[t0] = val

    long_tenor_screen: dict[str, Any] = {}
    for h_days in (14, 30):
        hac_lag = int(1.5 * h_days)
        block_len = h_days + 7
        pf_rows: list[PhaseFCandidateRow] = []
        meta_by_day: dict[str, dict[str, Any]] = {}

        for bd in base_days:
            t0 = bd["as_of_ms"]
            t_end = t0 + h_days * DAY_MS - 1
            if t_end + 60_000 > limit_ms:
                continue
            vals = [roll_1d_rv.get(t0 + k * DAY_MS) for k in range(h_days)]
            if any(v is None for v in vals):
                continue
            y_h = sum(float(v) for v in vals) / float(h_days)
            pf_rows.append(
                PhaseFCandidateRow(
                    day_utc=bd["day_utc"],
                    as_of_ms=t0,
                    target_start_ms=t0,
                    target_end_ms=t_end,
                    horizon_days=h_days,
                    features={"rv_1d": bd["rv_1d"], "rv_7d": bd["rv_7d"], "rv_30d": bd["rv_30d"]},
                    target_rv=y_h,
                    fwd_return=None,
                )
            )
            meta_by_day[bd["day_utc"]] = {**bd, "target_rv": y_h}

        # Strict purged train <= 2023-12-31 (target_end < 2024-01-01T00:00:00Z)
        tr_h = [r for r in pf_rows if r.target_end_ms < cutoff_2024_ms]
        ev_h = [r for r in pf_rows if r.day_utc >= "2024-01-01" and meta_by_day[r.day_utc]["dvol_pct"] is not None]

        c4_h = WLSQlikeHARModel(f"C4_WLS_QLIKE_HAR_{h_days}D", ("rv_1d", "rv_7d", "rv_30d"), ridge_alpha=0.0).fit(tr_h)
        fl = c4_h.forecast_floor

        ys = [r.target_rv for r in ev_h]
        prevs = [r.features["rv_1d"] for r in ev_h]
        p_c4h = [c4_h.predict_one(r.features) for r in ev_h]
        p_dvol = [((meta_by_day[r.day_utc]["dvol_pct"] / 100.0) ** 2) / 365.0 for r in ev_h]
        p_ewma = [max(fl, meta_by_day[r.day_utc]["ewma"]) for r in ev_h]
        p_rv30 = [max(fl, r.features["rv_30d"]) for r in ev_h]
        p_c4_1d = [meta_by_day[r.day_utc]["c4_1d"] for r in ev_h]
        p_c4_3d = [meta_by_day[r.day_utc]["c4_3d"] for r in ev_h]

        m_c4h = compute_rv_metrics(ys, p_c4h, prevs, forecast_floor=fl, horizon_days=3)
        m_dvol = compute_rv_metrics(ys, p_dvol, prevs, forecast_floor=fl, horizon_days=3)
        m_ew = compute_rv_metrics(ys, p_ewma, prevs, forecast_floor=fl, horizon_days=3)
        m_r30 = compute_rv_metrics(ys, p_rv30, prevs, forecast_floor=fl, horizon_days=3)
        m_c1 = compute_rv_metrics(ys, p_c4_1d, prevs, forecast_floor=fl, horizon_days=3)
        m_c3 = compute_rv_metrics(ys, p_c4_3d, prevs, forecast_floor=fl, horizon_days=3)

        # Measure real cumulative delta-hedge turnover & straddle vega across non-overlapping H-day cycles in 2024-2026
        hedge_turns: list[float] = []
        prems_btc: list[float] = []
        short_gross_list: list[float] = []
        worst_short_cycle = 0.0
        for idx in range(0, len(ev_h), h_days):
            r = ev_h[idx]
            dv = float(meta_by_day[r.day_utc]["dvol_pct"])
            sim = simulate_5m_delta_hedged_straddle(
                open_px, entry_ms=r.as_of_ms, horizon_days=h_days, dvol_pct=dv, hedge_interval_hours=4
            )
            if sim is not None:
                hedge_turns.append(sim["cum_hedge_turnover"])
                prems_btc.append(sim["prem_frac"])
                short_gross_list.append(sim["short_gross_frac"])
                if sim["short_gross_frac"] < worst_short_cycle:
                    worst_short_cycle = sim["short_gross_frac"]

        avg_turn = sum(hedge_turns) / len(hedge_turns) if hedge_turns else 0.0
        avg_prem_bps = (sum(prems_btc) / len(prems_btc) * 10_000.0) if prems_btc else 0.0
        avg_dvol_pct = sum(float(meta_by_day[r.day_utc]["dvol_pct"]) for r in ev_h) / len(ev_h)
        # Straddle vega per 1 vol point (1% IV change) in bps of underlying: prem_bps / dvol_pct
        vega_bps_per_volpt = avg_prem_bps / max(avg_dvol_pct, 1.0)

        # Conservative cost floor per H-day cycle (in bps of underlying):
        # - Live PIT_VERIFIED 10-20 DTE spread: read from probe if available, else conservative 15 bps/leg -> 15 bps half-spread for 2 legs
        if chain_probe and h_days == 14 and chain_probe["live_pit_verified_long_tenor"]["dte_10_20d"]["n_atm_quotes"] > 0:
            live_leg_spr = chain_probe["live_pit_verified_long_tenor"]["dte_10_20d"]["median_spread_bps_of_und"]
        else:
            live_leg_spr = 15.0  # Conservative 15 bps/leg for 30D (live 20-45d bucket has 0 quotes on Dec 8-10!)
        opt_half_spread_2legs_bps = live_leg_spr  # 2 legs * (leg_spread / 2) = 1 * leg_spread
        deribit_fees_bps = 6.0 + 1.5  # 2 * 3 bps trading + 1.5 bps ITM delivery
        hedge_4h_fee_bps = 5.0 * avg_turn  # 5 bps perp taker on 4h delta rebalances
        funding_bps = 1.0 * h_days * 0.25
        total_cons_cost_bps = opt_half_spread_2legs_bps + deribit_fees_bps + hedge_4h_fee_bps + funding_bps
        breakeven_vol_pts = total_cons_cost_bps / max(vega_bps_per_volpt, 0.1)

        long_tenor_screen[f"{h_days}d"] = {
            "n_train_purged": len(tr_h),
            "n_eval_2024_2026": len(ev_h),
            "c4_horizon_matched_coeffs": c4_h.coefficients,
            "qlike_2024_2026": {
                "c4_horizon_matched": round(m_c4h["qlike"], 6),
                "deribit_30d_dvol_implied": round(m_dvol["qlike"], 6),
                "ewma_094": round(m_ew["qlike"], 6),
                "trailing_30d_rv": round(m_r30["qlike"], 6),
                "naive_reuse_c4_1d": round(m_c1["qlike"], 6),
                "naive_reuse_c4_3d": round(m_c3["qlike"], 6),
            },
            "c4_h_vs_dvol_dm_hac": dm_hac_test(m_c4h["_qlike_vec"], m_dvol["_qlike_vec"], max_lag=hac_lag),
            "c4_h_vs_dvol_boot_ci": circular_block_bootstrap_ci(
                [a - b for a, b in zip(m_c4h["_qlike_vec"], m_dvol["_qlike_vec"])], block_len=block_len
            ),
            "c4_h_vs_ewma_dm_hac": dm_hac_test(m_c4h["_qlike_vec"], m_ew["_qlike_vec"], max_lag=hac_lag),
            "c4_h_vs_rv30_dm_hac": dm_hac_test(m_c4h["_qlike_vec"], m_r30["_qlike_vec"], max_lag=hac_lag),
            "c4_h_vs_naive_c4_1d_dm_hac": dm_hac_test(m_c4h["_qlike_vec"], m_c1["_qlike_vec"], max_lag=hac_lag),
            "cost_and_breakeven_model": {
                "n_non_overlapping_cycles": len(hedge_turns),
                "avg_straddle_prem_bps_of_und": round(avg_prem_bps, 1),
                "vega_bps_per_1_vol_pt": round(vega_bps_per_volpt, 2),
                "avg_4h_delta_hedge_turnover_btc": round(avg_turn, 2),
                "opt_half_spread_2legs_bps": round(opt_half_spread_2legs_bps, 1),
                "deribit_trade_plus_delivery_fees_bps": round(deribit_fees_bps, 1),
                "perp_4h_hedge_fee_bps": round(hedge_4h_fee_bps, 1),
                "funding_drag_bps": round(funding_bps, 1),
                "total_conservative_cost_bps_per_cycle": round(total_cons_cost_bps, 1),
                "breakeven_vol_pts_required": round(breakeven_vol_pts, 2),
                "mean_passive_short_gross_bps_per_cycle": round(sum(short_gross_list) / len(short_gross_list) * 10_000.0, 1) if short_gross_list else None,
                "worst_cycle_short_gross_notional_pct": round(worst_short_cycle * 100.0, 2),
                "implied_min_survival_collateral_pct_of_spot": round(max(25.0, abs(worst_short_cycle) * 100.0 * 2.5), 1),
            },
        }

    # -----------------------------------------------------------------------
    # SECTION C: Non-Trading C4 Risk Applications (DEV 2020-2023 -> EVAL 2024-2026)
    # -----------------------------------------------------------------------
    # Build exact 1D causal forward return & realized RV dataset for 2020-02..2026-11
    risk_rows: list[dict[str, Any]] = []
    for bd in base_days:
        t0 = bd["as_of_ms"]
        rv_next = roll_1d_rv.get(t0)
        e_px = open_px.get(t0)
        x_px = open_px.get(t0 + DAY_MS)
        if rv_next is None or not e_px or not x_px:
            continue
        ret_1d = x_px / e_px - 1.0
        risk_rows.append({
            **bd,
            "realized_rv_1d": rv_next,
            "fwd_ret_1d": ret_1d,
            "abs_ret_1d": abs(ret_1d),
        })

    r_dev = [x for x in risk_rows if x["day_utc"] <= "2023-12-30"]
    r_eval = [x for x in risk_rows if x["day_utc"] >= "2024-01-01"]

    # --- R1: Parametric 1D Tail-Risk VaR (5% & 1%) & Expected Shortfall (DEV calibrated -> 2024-2026 eval) ---
    var_models = {
        "C4_WLS_QLIKE_HAR": lambda x: math.sqrt(x["c4_1d"]),
        "EWMA_094": lambda x: math.sqrt(x["ewma"]),
        "FROZEN_B2_HAR_RV": lambda x: math.sqrt(x["b2_1d"]),
        "UNCONDITIONAL_DEV": lambda x: 1.0,
    }
    r1_var_es: dict[str, Any] = {}
    for alpha in (0.05, 0.01):
        a_key = f"alpha_{int(alpha * 100)}pct"
        pinball_vecs: dict[str, list[float]] = {}
        fz0_vecs: dict[str, list[float]] = {}
        m_out: dict[str, Any] = {}

        for mname, sfn in var_models.items():
            # Calibrate standardized residual lower quantile & ES multiplier strictly on 2020-2023 DEV!
            z_dev = sorted(x["fwd_ret_1d"] / max(sfn(x), 1e-6) for x in r_dev)
            q_dev = _quantile_sorted(z_dev, alpha)
            tail_z = [z for z in z_dev if z <= q_dev]
            es_mult_dev = sum(tail_z) / len(tail_z) if tail_z else q_dev

            pb_v: list[float] = []
            fz_v: list[float] = []
            breaches = 0
            consec_breaches = 0
            prev_hit = False
            var_buffers: list[float] = []
            for x in r_eval:
                sig = max(sfn(x), 1e-6)
                v_hat = q_dev * sig
                e_hat = es_mult_dev * sig
                y = x["fwd_ret_1d"]
                pb_v.append(pinball_loss(y, v_hat, alpha))
                fz_v.append(fz0_var_es_loss(y, v_hat, e_hat, alpha))
                hit = (y <= v_hat)
                if hit:
                    breaches += 1
                    if prev_hit:
                        consec_breaches += 1
                prev_hit = hit
                var_buffers.append(abs(v_hat))

            pinball_vecs[mname] = pb_v
            fz0_vecs[mname] = fz_v
            n_ev = len(r_eval)
            m_out[mname] = {
                "n": n_ev,
                "dev_q_mult": round(q_dev, 4),
                "breach_count": breaches,
                "breach_rate_pct": round(100.0 * breaches / n_ev, 2),
                "target_rate_pct": round(100.0 * alpha, 2),
                "kupiec_p_value": round(kupiec_pof_pvalue(n_ev, breaches, alpha), 4),
                "clustered_consecutive_breaches": consec_breaches,
                "mean_required_var_buffer_pct": round(100.0 * sum(var_buffers) / n_ev, 3),
                "pinball_loss": sum(pb_v) / n_ev,
                "fz0_joint_var_es_loss": sum(fz_v) / n_ev,
            }

        r1_var_es[a_key] = {
            "models": m_out,
            "c4_vs_ewma_pinball_dm": dm_hac_test(pinball_vecs["C4_WLS_QLIKE_HAR"], pinball_vecs["EWMA_094"], max_lag=5),
            "c4_vs_ewma_fz0_dm": dm_hac_test(fz0_vecs["C4_WLS_QLIKE_HAR"], fz0_vecs["EWMA_094"], max_lag=5),
            "c4_vs_uncond_pinball_dm": dm_hac_test(pinball_vecs["C4_WLS_QLIKE_HAR"], pinball_vecs["UNCONDITIONAL_DEV"], max_lag=5),
            "c4_vs_b2_pinball_dm": dm_hac_test(pinball_vecs["C4_WLS_QLIKE_HAR"], pinball_vecs["FROZEN_B2_HAR_RV"], max_lag=5),
        }

    # --- R2: Low-Turnover Hysteresis Volatility Circuit Breaker (DEV p90 enter / p80 exit, 3d cooldown, 10 bps) ---
    e_dates = [x["day_utc"] for x in r_eval]
    e_rets = [x["fwd_ret_1d"] for x in r_eval]
    r2_cb: dict[str, Any] = {}
    for mname, key in (("C4_WLS_QLIKE_HAR", "c4_1d"), ("EWMA_094", "ewma"), ("FROZEN_B2_HAR_RV", "b2_1d")):
        dev_vols = sorted(math.sqrt(x[key]) for x in r_dev)
        th_hi = _quantile_sorted(dev_vols, 0.90)
        th_lo = _quantile_sorted(dev_vols, 0.80)
        ev_vols = [math.sqrt(x[key]) for x in r_eval]
        cb_half = evaluate_circuit_breaker(
            dates_utc=e_dates, vol_hats=ev_vols, fwd_returns=e_rets,
            enter_high_vol_th=th_hi, exit_low_vol_th=th_lo, reduced_weight=0.5, cooldown_days=3, friction_bps=10.0,
        )
        cb_flat = evaluate_circuit_breaker(
            dates_utc=e_dates, vol_hats=ev_vols, fwd_returns=e_rets,
            enter_high_vol_th=th_hi, exit_low_vol_th=th_lo, reduced_weight=0.0, cooldown_days=3, friction_bps=10.0,
        )
        r2_cb[mname] = {
            "dev_enter_p90_ann_pct": round(th_hi * math.sqrt(365.0) * 100.0, 2),
            "dev_exit_p80_ann_pct": round(th_lo * math.sqrt(365.0) * 100.0, 2),
            "cut_to_50pct": {k: v for k, v in cb_half.items() if not k.startswith("_")},
            "cut_to_0pct": {k: v for k, v in cb_flat.items() if not k.startswith("_")},
            "_rets_50": cb_half["_net_rets"],
            "_rets_0": cb_flat["_net_rets"],
        }

    # Matched-Exposure Static B&H for C4 cut_to_50pct & Buy-and-Hold 100%
    bh_100 = evaluate_vol_target_strategy(
        dates_utc=e_dates, rv_hats=[1.0] * len(e_dates), fwd_returns=e_rets,
        sigma_target_daily=1.0, horizon_days=1, friction_bps=10.0, static_weight=1.0,
    )
    bh_matched_c4_50 = evaluate_vol_target_strategy(
        dates_utc=e_dates, rv_hats=[1.0] * len(e_dates), fwd_returns=e_rets,
        sigma_target_daily=1.0, horizon_days=1, friction_bps=10.0,
        static_weight=r2_cb["C4_WLS_QLIKE_HAR"]["cut_to_50pct"]["avg_exposure"],
    )
    r2_summary = {
        "models": {k: {kk: vv for kk, vv in v.items() if not kk.startswith("_")} for k, v in r2_cb.items()},
        "buy_and_hold_100pct": {
            "net_cagr_pct": round(bh_100["net_cagr"] * 100.0, 2),
            "ann_vol_pct": round(bh_100["ann_vol"] * 100.0, 2),
            "sharpe": round(bh_100["sharpe"], 3),
            "max_drawdown_pct": round(bh_100["max_drawdown"] * 100.0, 2),
        },
        "matched_exposure_bh_for_c4_50pct": {
            "avg_exposure": round(bh_matched_c4_50["avg_exposure"], 4),
            "net_cagr_pct": round(bh_matched_c4_50["net_cagr"] * 100.0, 2),
            "ann_vol_pct": round(bh_matched_c4_50["ann_vol"] * 100.0, 2),
            "sharpe": round(bh_matched_c4_50["sharpe"], 3),
            "max_drawdown_pct": round(bh_matched_c4_50["max_drawdown"] * 100.0, 2),
        },
        "sharpe_diff_c4_50_vs_matched_bh": bootstrap_sharpe_diff(
            r2_cb["C4_WLS_QLIKE_HAR"]["_rets_50"], bh_matched_c4_50["_net_rets"], periods_per_year=365.0, block_len=10
        ),
        "sharpe_diff_c4_50_vs_ewma_50": bootstrap_sharpe_diff(
            r2_cb["C4_WLS_QLIKE_HAR"]["_rets_50"], r2_cb["EWMA_094"]["_rets_50"], periods_per_year=365.0, block_len=10
        ),
    }

    # --- R3: Extreme Stress-Regime Early Warning (Top-5% RV & Top-5% |return| events, threshold locked on DEV!) ---
    dev_rv_p95 = _quantile_sorted(sorted(x["realized_rv_1d"] for x in r_dev), 0.95)
    dev_absr_p95 = _quantile_sorted(sorted(x["abs_ret_1d"] for x in r_dev), 0.95)
    y_rv_stress = [1 if x["realized_rv_1d"] > dev_rv_p95 else 0 for x in r_eval]
    y_ret_stress = [1 if x["abs_ret_1d"] > dev_absr_p95 else 0 for x in r_eval]

    r3_warn: dict[str, Any] = {
        "dev_rv_p95_threshold": dev_rv_p95,
        "dev_abs_ret_p95_threshold": dev_absr_p95,
        "eval_rv_stress_events": sum(y_rv_stress),
        "eval_abs_ret_stress_events": sum(y_ret_stress),
        "models": {},
    }
    for mname, key in (("C4_WLS_QLIKE_HAR", "c4_1d"), ("EWMA_094", "ewma"), ("FROZEN_B2_HAR_RV", "b2_1d"), ("LAST_RV_PERSISTENCE", "rv_1d")):
        sc = [x[key] for x in r_eval]
        roc_rv, pr_rv = roc_and_pr_auc(y_rv_stress, sc)
        roc_r, pr_r = roc_and_pr_auc(y_ret_stress, sc)
        r3_warn["models"][mname] = {
            "rv_stress_roc_auc": round(roc_rv, 4) if roc_rv is not None else None,
            "rv_stress_pr_auc": round(pr_rv, 4) if pr_rv is not None else None,
            "abs_ret_stress_roc_auc": round(roc_r, 4) if roc_r is not None else None,
            "abs_ret_stress_pr_auc": round(pr_r, 4) if pr_r is not None else None,
        }

    out = {
        "generated_at_utc": run_utc,
        "source_commit": source_commit,
        "evaluation_provenance": "DIAGNOSTIC_QUASI_OOS_PIT_RECONSTRUCTED_ZERO_NEW_LARGE_DOWNLOADS",
        "section_b_long_tenor_chain_probe": chain_probe,
        "section_b_long_tenor_14d_30d_screen": long_tenor_screen,
        "section_c_non_trading_risk_applications": {
            "dev_period": {"start": r_dev[0]["day_utc"], "end": r_dev[-1]["day_utc"], "n": len(r_dev)},
            "eval_period": {"start": r_eval[0]["day_utc"], "end": r_eval[-1]["day_utc"], "n": len(r_eval)},
            "r1_parametric_var_es": r1_var_es,
            "r2_low_turnover_circuit_breaker": r2_summary,
            "r3_stress_regime_early_warning": r3_warn,
        },
        "live_trading": "DISABLED",
    }
    out["manifest_sha256"] = hashlib.sha256(canonical(out)).hexdigest()
    (repo / "c4_fail_fast_14d_30d_and_risk_screen.json").write_text(
        json.dumps(out, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    return out


if __name__ == "__main__":
    res = run_fail_fast_screen()
    print(json.dumps({"manifest_sha256": res["manifest_sha256"]}, indent=2))
