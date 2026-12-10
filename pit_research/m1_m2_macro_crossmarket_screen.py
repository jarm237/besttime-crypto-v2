"""M1 (FOMC Macro Events) & M2 (US Equity Close -> BTC Overnight Lead-Lag & Session) Bounded Screen.

Two genuinely independent, non-recycled economic hypotheses tested strictly on free, officially
timestamped historical PIT data (2020-01-01 through 2026-11-30 UTC):
  - M1_FOMC_SCHEDULED_EVENT_BTC_DRIFT_AND_REACTION:
      Official Federal Reserve FOMC scheduled meeting calendar (federalreserve.gov, 2020-2026,
      exact 14:00 America/New_York -> UTC with DST) paired with verified Binance 5m BTCUSDT klines.
      Tests pre-FOMC 24h drift [-24h, -5m] and post-FOMC [+5m, +4h] / [+5m, +24h] reaction vs
      matched non-event Wednesday controls net of 10-12 bps Perp RT friction.
  - M2_US_EQUITY_CLOSE_TO_BTC_OVERNIGHT_AND_SESSION:
      Official FRED daily SP500, NASDAQCOM, and VIXCLS closes (16:00 ET, decision strictly at
      21:05 UTC DST-safe) paired with verified Binance 5m BTCUSDT klines.
      Tests (M2A) cross-market equity/divergence -> overnight BTC [21:05Z -> next 13:00Z] & +24h
      predictability and net trading returns, and (M2B) US institutional session [13:00Z..21:00Z]
      vs non-US session [21:00Z..13:00Z] seasonality net of realistic switching costs.

Strict temporal split: DEV (2020-2023) vs locked EVAL (2024-2026).
PAPER / RESEARCH ONLY. `LIVE_TRADING = DISABLED`.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import csv
import json
import math
from pathlib import Path
import random
import re
from typing import Any, Sequence

from .baselines import _fit_ols_deterministic
from .dataset import FIVE_MIN_MS
from .f1_funding_carry import (
    _corrcoef,
    _mean,
    _quantile,
    _std,
    load_5m_kline_zip_series,
    newey_west_tstat,
    normal_two_sided_p,
)
from .historical_derivatives import HOUR_MS

PERP_RT_VIP0_BPS = 10.0     # Conservative 5 bps one-way (maker+taker blended + spread)
PERP_RT_RETAIL_BPS = 12.0   # Retail 5 bps taker x 2 + 2 bps spread


def _is_us_edt(d: date) -> bool:
    """Exact US federal DST rule (2007+): 2nd Sunday of March <= d < 1st Sunday of November."""
    # Find 2nd Sunday of March
    mar1 = date(d.year, 3, 1)
    first_sun_mar = mar1 + timedelta(days=(6 - mar1.weekday()) % 7)
    dst_start = first_sun_mar + timedelta(days=7)
    # Find 1st Sunday of November
    nov1 = date(d.year, 11, 1)
    dst_end = nov1 + timedelta(days=(6 - nov1.weekday()) % 7)
    return dst_start <= d < dst_end

MONTH_MAP = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def parse_official_fomc_scheduled_dates(
    fomc_calendars_html: str,
    fomc_2020_html: str | None = None,
) -> list[date]:
    """Extract official scheduled FOMC statement release dates (second day of 2-day meeting) for 2020-2026.

    Excludes unscheduled emergency meetings (e.g., March 3 & March 15, 2020) strictly so every
    timestamp represents a pre-scheduled, true-PIT calendar event known months in advance.
    """
    dates: set[date] = set()

    # 1. Parse 2021-2026 from fomccalendars.htm: panels have 'YYYY FOMC Meetings' and row month/date blocks
    year_blocks = re.split(r"(?=<div[^>]*class=\"panel panel-default\"[^>]*>)", fomc_calendars_html)
    for blk in year_blocks:
        ym = re.search(r"(\d{4})\s+FOMC Meetings", blk)
        if not ym:
            continue
        yr = int(ym.group(1))
        if yr < 2020 or yr > 2026:
            continue
        # Match each fomc-meeting row
        rows = re.findall(
            r'fomc-meeting__month[^>]*><strong>([^<]+)</strong>.*?fomc-meeting__date[^>]*>([^<]+)<',
            blk,
            flags=re.S,
        )
        for m_str, d_str in rows:
            if "unscheduled" in d_str.lower() or "cancelled" in d_str.lower():
                continue
            m_clean = m_str.strip().lower()
            # Handle split-month meetings like "Apr/May" or "Jan/Feb" -> statement is on second month!
            if "/" in m_clean:
                m_second = m_clean.split("/")[-1].strip()
                month_num = MONTH_MAP.get(m_second)
            else:
                month_num = MONTH_MAP.get(m_clean)
            if not month_num:
                continue
            nums = [int(x) for x in re.findall(r"\d+", d_str)]
            if not nums:
                continue
            day_num = nums[-1]  # Statement is released on the final (2nd) day of the meeting at 14:00 ET
            try:
                dt = date(yr, month_num, day_num)
                if dt <= date(2026, 11, 30):
                    dates.add(dt)
            except ValueError:
                continue

    # 2. Parse 2020 scheduled meetings from fomchistorical2020.htm (excluding unscheduled March 3 & 15)
    if fomc_2020_html:
        # Matches headings like "January 28-29 Meeting - 2020" or "April 28-29 Meeting - 2020"
        for m_name, d_range in re.findall(
            r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}-\d{1,2})\s+Meeting\s*-\s*2020",
            fomc_2020_html,
        ):
            month_num = MONTH_MAP[m_name.lower()]
            day_end = int(d_range.split("-")[-1])
            dates.add(date(2020, month_num, day_end))

    return sorted(dates)


def fomc_release_utc_ms(d: date) -> int:
    """Convert official 14:00 America/New_York FOMC statement release time to exact UTC ms (DST-aware)."""
    utc_hour = 18 if _is_us_edt(d) else 19
    return int(datetime(d.year, d.month, d.day, utc_hour, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)


def load_fred_daily_series(csv_path: Path) -> dict[date, float]:
    out: dict[date, float] = {}
    with csv_path.open("r", encoding="utf-8") as fh:
        rdr = csv.reader(fh)
        next(rdr, None)
        for row in rdr:
            if len(row) < 2 or not row[1].strip() or row[1].strip() == ".":
                continue
            try:
                out[date.fromisoformat(row[0].strip())] = float(row[1].strip())
            except ValueError:
                continue
    return out


def _boot_mean_ci(xs: Sequence[float], n_boot: int = 2000, seed: int = 20261210) -> list[float | None]:
    n = len(xs)
    if n < 5:
        return [None, None]
    rng = random.Random(seed)
    means = [sum(xs[rng.randrange(n)] for _ in range(n)) / n for _ in range(n_boot)]
    return [round(_quantile(means, 0.025), 2), round(_quantile(means, 0.975), 2)]


def _summarize_event_bps(xs: Sequence[float], rt_cost_bps: float = PERP_RT_VIP0_BPS) -> dict[str, Any]:
    n = len(xs)
    if n == 0:
        return {"n": 0}
    mu = _mean(xs)
    sd = _std(xs, ddof=1) if n > 1 else 0.0
    t_st = (mu / (sd / math.sqrt(n))) if (n > 1 and sd > 1e-12) else 0.0
    return {
        "n": n,
        "mean_gross_bps": round(mu, 2),
        "median_gross_bps": round(_quantile(xs, 0.50), 2),
        "std_bps": round(sd, 2),
        "win_rate_pct": round(_mean([1.0 if x > 0 else 0.0 for x in xs]) * 100.0, 1),
        "t_stat_gross": round(t_st, 2),
        "p_val_gross": round(normal_two_sided_p(t_st), 4),
        "gross_ci95_bps": _boot_mean_ci(xs),
        "mean_net_10bps": round(mu - rt_cost_bps, 2),
        "mean_net_12bps": round(mu - PERP_RT_RETAIL_BPS, 2),
    }


def run_m1_fomc_experiment(
    fomc_dates: Sequence[date],
    btc_5m: dict[int, Any],
) -> dict[str, Any]:
    """Run M1A (Pre-FOMC 24h drift) and M1B (Post-FOMC 5m reaction continuation) vs Wednesday controls."""
    fomc_set = set(fomc_dates)
    # Build matched non-event Wednesday controls across 2020-01-01..2026-11-30
    ctrl_dates: list[date] = []
    cur = date(2020, 1, 1)
    while cur <= date(2026, 11, 28):
        if cur.weekday() == 2 and cur not in fomc_set:  # Wednesday, non-FOMC
            ctrl_dates.append(cur)
        cur += timedelta(days=1)

    def _eval_dates(d_list: Sequence[date]) -> dict[str, Any]:
        pre_24h: list[float] = []
        pre_6h: list[float] = []
        post_4h_cont: list[float] = []
        post_24h_cont: list[float] = []
        post_4h_cont_big: list[float] = []  # |r_init| >= 25 bps
        post_24h_cont_big: list[float] = []
        abs_init_5m: list[float] = []

        for d in d_list:
            t_rel = fomc_release_utc_ms(d)
            b_m24 = btc_5m.get(t_rel - 24 * HOUR_MS)
            b_m6 = btc_5m.get(t_rel - 6 * HOUR_MS)
            b_m5 = btc_5m.get(t_rel - FIVE_MIN_MS)
            b_0 = btc_5m.get(t_rel)
            b_p5 = btc_5m.get(t_rel + FIVE_MIN_MS)
            b_p4h = btc_5m.get(t_rel + 4 * HOUR_MS)
            b_p24h = btc_5m.get(t_rel + 24 * HOUR_MS)

            if b_m24 and b_m5:
                pre_24h.append((b_m5.open_px - b_m24.open_px) / b_m24.open_px * 1e4)
            if b_m6 and b_m5:
                pre_6h.append((b_m5.open_px - b_m6.open_px) / b_m6.open_px * 1e4)
            if b_0 and b_p5 and b_p4h and b_p24h:
                # Causal initial 5m bar [t_rel, t_rel + 5m) completed BEFORE t_rel + 5m open!
                r_init = (b_0.close_px - b_0.open_px) / b_0.open_px * 1e4
                abs_init_5m.append(abs(r_init))
                sgn = 1.0 if r_init >= 0 else -1.0
                r_4h = (b_p4h.open_px - b_p5.open_px) / b_p5.open_px * 1e4
                r_24h = (b_p24h.open_px - b_p5.open_px) / b_p5.open_px * 1e4
                post_4h_cont.append(sgn * r_4h)
                post_24h_cont.append(sgn * r_24h)
                if abs(r_init) >= 25.0:
                    post_4h_cont_big.append(sgn * r_4h)
                    post_24h_cont_big.append(sgn * r_24h)

        return {
            "mean_abs_init_5m_move_bps": round(_mean(abs_init_5m), 2) if abs_init_5m else None,
            "M1A_pre_fomc_24h_drift": _summarize_event_bps(pre_24h),
            "M1A_pre_fomc_6h_drift": _summarize_event_bps(pre_6h),
            "M1B_post_4h_continuation_all": _summarize_event_bps(post_4h_cont),
            "M1B_post_24h_continuation_all": _summarize_event_bps(post_24h_cont),
            "M1B_post_4h_continuation_ge25bps": _summarize_event_bps(post_4h_cont_big),
            "M1B_post_24h_continuation_ge25bps": _summarize_event_bps(post_24h_cont_big),
        }

    dev_fomc = [d for d in fomc_dates if d.year <= 2023]
    eval_fomc = [d for d in fomc_dates if d.year >= 2024]
    dev_ctrl = [d for d in ctrl_dates if d.year <= 2023]
    eval_ctrl = [d for d in ctrl_dates if d.year >= 2024]

    return {
        "n_scheduled_fomc_total": len(fomc_dates),
        "n_dev_2020_2023": len(dev_fomc),
        "n_eval_2024_2026": len(eval_fomc),
        "first_fomc": dev_fomc[0].isoformat() if dev_fomc else None,
        "last_fomc": eval_fomc[-1].isoformat() if eval_fomc else None,
        "DEV_fomc": _eval_dates(dev_fomc),
        "DEV_non_fomc_wed_control": _eval_dates(dev_ctrl),
        "EVAL_fomc": _eval_dates(eval_fomc),
        "EVAL_non_fomc_wed_control": _eval_dates(eval_ctrl),
    }


def run_m2_equity_leadlag_and_session(
    sp500: dict[date, float],
    nasdaq: dict[date, float],
    vix: dict[date, float],
    btc_5m: dict[int, Any],
) -> dict[str, Any]:
    """Run M2A (US Equity Close -> Overnight BTC Lead-Lag) and M2B (US vs Non-US Session Structure)."""
    common_dates = sorted(set(sp500) & set(nasdaq) & set(vix))
    rows: list[dict[str, Any]] = []
    for i in range(1, len(common_dates)):
        d_prev = common_dates[i - 1]
        d = common_dates[i]
        # Only normal consecutive/weekend trading days (gap <= 4 days)
        if (d - d_prev).days > 4:
            continue
        r_sp = (sp500[d] - sp500[d_prev]) / sp500[d_prev] * 1e4
        r_nq = (nasdaq[d] - nasdaq[d_prev]) / nasdaq[d_prev] * 1e4
        d_vx = vix[d] - vix[d_prev]

        # Decision strictly at 21:05 UTC (DST-safe AFTER 16:00 ET equity close on every day of year!)
        t_dec = int(datetime(d.year, d.month, d.day, 21, 5, tzinfo=timezone.utc).timestamp() * 1000)
        t_us_open = int(datetime(d.year, d.month, d.day, 13, 0, tzinfo=timezone.utc).timestamp() * 1000)
        t_next_us = t_us_open + 24 * HOUR_MS  # Next day 13:00 UTC (end of non-US overnight session)
        t_plus24 = t_dec + 24 * HOUR_MS

        b_us0 = btc_5m.get(t_us_open)
        b_dec = btc_5m.get(t_dec)
        b_nxt = btc_5m.get(t_next_us)
        b_24 = btc_5m.get(t_plus24)
        if not (b_us0 and b_dec and b_nxt and b_24):
            continue

        # Strictly causal BTC US-session return [13:00Z -> 21:00Z] (known before 21:05Z!)
        r_btc_us = (b_dec.open_px - b_us0.open_px) / b_us0.open_px * 1e4
        # Strictly FUTURE overnight BTC return [21:05Z -> next day 13:00Z] & +24h [21:05Z -> +24h]
        r_btc_ovn = (b_nxt.open_px - b_dec.open_px) / b_dec.open_px * 1e4
        r_btc_24h = (b_24.open_px - b_dec.open_px) / b_dec.open_px * 1e4
        # Equity-vs-BTC divergence during US session: NASDAQ move minus BTC US-session move
        div_nq_btc = r_nq - r_btc_us

        rows.append({
            "date": d.isoformat(),
            "split": "DEV" if d.year <= 2023 else "EVAL",
            "r_sp": r_sp,
            "r_nq": r_nq,
            "d_vx": d_vx,
            "r_btc_us": r_btc_us,
            "div_nq_btc": div_nq_btc,
            "r_btc_ovn": r_btc_ovn,
            "r_btc_24h": r_btc_24h,
        })

    dev = [r for r in rows if r["split"] == "DEV"]
    ev = [r for r in rows if r["split"] == "EVAL"]

    # 1. M2A Predictive OLS (DEV -> locked EVAL) for overnight [21:05Z -> 13:00Z] & +24h
    pred_out: dict[str, Any] = {}
    for target_col in ("r_btc_ovn", "r_btc_24h"):
        y_dev = [r[target_col] for r in dev]
        y_ev = [r[target_col] for r in ev]
        dev_mu = _mean(y_dev)
        sse_mean = sum((y - dev_mu) ** 2 for y in y_ev)
        sse_zero = sum(y * y for y in y_ev)
        pred_out[target_col] = {}
        for mname, cols in [
            ("NASDAQ_ONLY", ["r_nq"]),
            ("SP500_ONLY", ["r_sp"]),
            ("EQUITY_BTC_DIVERGENCE", ["r_nq", "r_btc_us"]),
            ("MULTI_MACRO_CLOSE", ["r_nq", "r_sp", "d_vx", "r_btc_us"]),
        ]:
            X_dev = [[r[c] for c in cols] for r in dev]
            X_ev = [[r[c] for c in cols] for r in ev]
            beta = _fit_ols_deterministic(X_dev, y_dev, ridge_alpha=1e-6)
            ic, ws = float(beta[0]), [float(w) for w in beta[1:]]
            yhat = [ic + sum(w * x for w, x in zip(ws, xr)) for xr in X_ev]
            sse_m = sum((y - yh) ** 2 for y, yh in zip(y_ev, yhat))
            # Directional strategy following sign(yhat) on every day AND only when |yhat| >= 15 bps
            all_dir = [(1.0 if yh >= 0 else -1.0) * y for yh, y in zip(yhat, y_ev)]
            filt_dir = [(1.0 if yh >= 0 else -1.0) * y for yh, y in zip(yhat, y_ev) if abs(yh) >= 15.0]
            pred_out[target_col][mname] = {
                "n_dev": len(dev),
                "n_eval": len(ev),
                "dev_coefs": {c: round(w, 4) for c, w in zip(cols, ws)},
                "oos_r2_vs_dev_mean": round(1.0 - sse_m / sse_mean, 5) if sse_mean > 0 else None,
                "oos_r2_vs_zero": round(1.0 - sse_m / sse_zero, 5) if sse_zero > 0 else None,
                "oos_corr": round(_corrcoef(yhat, y_ev), 4),
                "all_days_dir_strategy": _summarize_event_bps(all_dir),
                "filtered_ge15bps_dir_strategy": _summarize_event_bps(filt_dir),
            }

    # 2. M2A Simple Threshold Economic Rule (|r_nq| >= 100 bps [1%] -> follow / fade overnight!)
    thresh_out = {}
    for split_name, sub in (("DEV", dev), ("EVAL", ev)):
        follow_1pct = [(1.0 if r["r_nq"] > 0 else -1.0) * r["r_btc_ovn"] for r in sub if abs(r["r_nq"]) >= 100.0]
        follow_1pct_24h = [(1.0 if r["r_nq"] > 0 else -1.0) * r["r_btc_24h"] for r in sub if abs(r["r_nq"]) >= 100.0]
        catchup_200 = [(1.0 if r["div_nq_btc"] > 0 else -1.0) * r["r_btc_ovn"] for r in sub if abs(r["div_nq_btc"]) >= 200.0]
        thresh_out[split_name] = {
            "follow_nasdaq_ge1pct_overnight": _summarize_event_bps(follow_1pct),
            "follow_nasdaq_ge1pct_24h": _summarize_event_bps(follow_1pct_24h),
            "trade_nq_btc_divergence_ge2pct_overnight": _summarize_event_bps(catchup_200),
        }

    # 3. M2B Institutional Session Seasonality across ALL calendar days (2020-2026, 365d/yr):
    # Compare US hours [13:00Z -> 21:00Z] vs Non-US hours [21:00Z -> 13:00Z]
    sess_out: dict[str, Any] = {}
    for split_name, y_lo, y_hi in (("DEV_2020_2023", 2020, 2023), ("EVAL_2024_2026", 2024, 2026)):
        us_rets, non_us_rets, full_24h = [], [], []
        d_cur = date(y_lo, 1, 1)
        d_end = date(y_hi, 12, 31) if y_hi < 2026 else date(2026, 11, 29)
        while d_cur <= d_end:
            t13 = int(datetime(d_cur.year, d_cur.month, d_cur.day, 13, 0, tzinfo=timezone.utc).timestamp() * 1000)
            t21 = t13 + 8 * HOUR_MS
            t13_next = t13 + 24 * HOUR_MS
            b13, b21, b13n = btc_5m.get(t13), btc_5m.get(t21), btc_5m.get(t13_next)
            if b13 and b21 and b13n:
                us_rets.append((b21.open_px - b13.open_px) / b13.open_px * 1e4)
                non_us_rets.append((b13n.open_px - b21.open_px) / b21.open_px * 1e4)
                full_24h.append((b13n.open_px - b13.open_px) / b13.open_px * 1e4)
            d_cur += timedelta(days=1)
        sess_out[split_name] = {
            "n_days": len(us_rets),
            "US_session_13_21UTC": _summarize_event_bps(us_rets, rt_cost_bps=PERP_RT_VIP0_BPS),
            "NonUS_session_21_13UTC": _summarize_event_bps(non_us_rets, rt_cost_bps=PERP_RT_VIP0_BPS),
            "Full_24h_BH_reference": _summarize_event_bps(full_24h, rt_cost_bps=0.0),
        }

    return {
        "M2A_predictive_eval_ols": pred_out,
        "M2A_threshold_rules": thresh_out,
        "M2B_utc_session_seasonality": sess_out,
    }


def run_m1_m2_screen(
    f1_manifest_path: Path,
    macro_dir: Path,
    *,
    out_json_path: Path | None = None,
) -> dict[str, Any]:
    mf = json.loads(f1_manifest_path.read_text(encoding="utf-8"))
    perp_zips = [(r["ym"], Path(r["path"]), Path(f"{r['path']}.CHECKSUM")) for r in mf["records"] if r["dataset"] == "um_kline_5m"]
    btc_5m, btc_qa = load_5m_kline_zip_series(perp_zips, dataset_name="um_kline_5m")

    fomc_html = (macro_dir / "fomc_calendars_raw.html").read_text(encoding="utf-8", errors="ignore")
    fomc_2020_html = (macro_dir / "fomc_2020_raw.html").read_text(encoding="utf-8", errors="ignore")
    fomc_dates = parse_official_fomc_scheduled_dates(fomc_html, fomc_2020_html)

    sp500 = load_fred_daily_series(macro_dir / "fred_SP500.csv")
    nasdaq = load_fred_daily_series(macro_dir / "fred_NASDAQCOM.csv")
    vix = load_fred_daily_series(macro_dir / "fred_VIXCLS.csv")

    m1_res = run_m1_fomc_experiment(fomc_dates, btc_5m)
    m2_res = run_m2_equity_leadlag_and_session(sp500, nasdaq, vix, btc_5m)

    out = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "live_trading": "DISABLED",
        "btc_5m_qa": btc_qa,
        "M1_FOMC_SCHEDULED_EVENT": m1_res,
        "M2_US_EQUITY_LEADLAG_AND_SESSION": m2_res,
    }
    if out_json_path is not None:
        out_json_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out
