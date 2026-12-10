"""O1_PERP_ORDERFLOW_LIQUIDATION_IMBALANCE — Bounded Multi-Regime Order-Flow Screen.

Fail-fast empirical screening of aggressive trade-sign imbalance (`O1A_AGGRESSIVE_FLOW_MOMENTUM`)
and inferred cascade reversal (`O1B_INFERRED_CASCADE_REVERSAL`) on official Binance Vision
BTCUSDT USD-M Perpetual daily `aggTrades` archives across 6 distinct market regimes
(15 DEV days 2022-2023 + 15 EVAL days 2024-2026).

Hard scientific & execution invariants:
- Explicitly labels extreme flow + price-displacement bursts as `INFERRED_FLOW_CASCADE_PROXY`
  (NEVER claims exchange-confirmed liquidations from `aggTrades` alone).
- Strict causality: all rolling means, stds, imbalances, and displacement triggers use ONLY
  1-second aggregates `<= s`; entry occurs strictly at `s + delay` across `delay in {0,1,2,5,10}s`.
- Realistic cost & passive-fill discipline: evaluates gross edge against conservative Taker RT
  friction (`12 bps` retail / `8 bps` VIP) AND explicitly simulates adverse-selection-adjusted
  passive limit fills (a passive limit at `px[s + delay]` fills ONLY if subsequent 1s price
  retraces through the limit within 15s, measuring exact fill rate and adverse selection!).
- PAPER / RESEARCH ONLY. `LIVE_TRADING = DISABLED`.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
import json
import math
from pathlib import Path
from typing import Any, Sequence
import zipfile

from .f1_funding_carry import _mean, _quantile, _std, normal_two_sided_p
from .historical import verify_archive_checksum

HYPOTHESIS_ID = "O1_PERP_ORDERFLOW_LIQUIDATION_IMBALANCE"
PROVENANCE_CLASS = "RECONSTRUCTED_TICK_ARCHIVE"
CASCADE_LABEL = "INFERRED_FLOW_CASCADE_PROXY_NOT_CONFIRMED_LIQUIDATION"

SECONDS_PER_DAY = 86_400
DELAYS_SEC = (0, 1, 2, 5, 10)
HORIZONS_SEC = (10, 30, 60, 300, 900, 3600)

# Conservative BTCUSDT USD-M Perp round-trip friction (bps)
TAKER_RT_RETAIL_BPS = 12.0   # 5 bps fee x 2 + 2 bps spread/impact
TAKER_RT_VIP_BPS = 8.0       # 3 bps fee x 2 + 2 bps spread/impact
MAKER_RT_FEE_BPS = 4.0       # 2 bps maker fee x 2 (applied ONLY to empirically filled passive orders!)


def _aggregate_day_aggtrades_1s(
    zip_path_str: str,
    date_str: str,
) -> dict[str, Any]:
    """Stream one verified daily `BTCUSDT-aggTrades-YYYY-MM-DD.zip` into exact 1s bins and evaluate O1 signals."""
    zp = Path(zip_path_str)
    cp = Path(f"{zip_path_str}.CHECKSUM")
    verify_archive_checksum(zp, cp)

    day_start_sec = int(datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())

    last_px = [0.0] * SECONDS_PER_DAY
    min_px = [0.0] * SECONDS_PER_DAY
    max_px = [0.0] * SECONDS_PER_DAY
    buy_usd = [0.0] * SECONDS_PER_DAY
    sell_usd = [0.0] * SECONDS_PER_DAY
    n_trades_total = 0
    total_vol_usd = 0.0
    out_of_day = 0

    with zipfile.ZipFile(zp, "r") as zf:
        cname = [n for n in zf.namelist() if n.lower().endswith(".csv")][0]
        with zf.open(cname, "r") as raw_fh:
            first_line = True
            for raw_line in raw_fh:
                if first_line:
                    first_line = False
                    if raw_line.startswith(b"agg_trade_id") or raw_line.startswith(b"a"):
                        continue
                parts = raw_line.split(b",")
                if len(parts) < 7:
                    continue
                px = float(parts[1])
                qty = float(parts[2])
                ts_ms = int(parts[5])
                sec_idx = (ts_ms // 1000) - day_start_sec
                if sec_idx < 0 or sec_idx >= SECONDS_PER_DAY:
                    out_of_day += 1
                    continue
                usd = px * qty
                n_trades_total += 1
                total_vol_usd += usd

                last_px[sec_idx] = px
                if min_px[sec_idx] == 0.0 or px < min_px[sec_idx]:
                    min_px[sec_idx] = px
                if px > max_px[sec_idx]:
                    max_px[sec_idx] = px

                # is_buyer_maker == true => aggressive SELL; false => aggressive BUY
                ibm = parts[6].strip()
                if ibm == b"true" or ibm == b"True" or ibm == b"1":
                    sell_usd[sec_idx] += usd
                else:
                    buy_usd[sec_idx] += usd

    # Causal forward-fill of last_px from strictly past seconds ONLY (zero look-ahead)
    first_valid_sec = -1
    cur = 0.0
    for s in range(SECONDS_PER_DAY):
        if last_px[s] > 0.0:
            cur = last_px[s]
            if first_valid_sec < 0:
                first_valid_sec = s
        elif cur > 0.0:
            last_px[s] = cur
            min_px[s] = cur
            max_px[s] = cur

    # Build prefix sums of buy_usd and sell_usd for O(1) window queries
    pref_b = [0.0] * (SECONDS_PER_DAY + 1)
    pref_s = [0.0] * (SECONDS_PER_DAY + 1)
    for s in range(SECONDS_PER_DAY):
        pref_b[s + 1] = pref_b[s] + buy_usd[s]
        pref_s[s + 1] = pref_s[s] + sell_usd[s]

    # Precompute 10s and 60s signed & total USD flows strictly over (s - W, s]
    sf10 = [0.0] * SECONDS_PER_DAY
    tf10 = [0.0] * SECONDS_PER_DAY
    sf60 = [0.0] * SECONDS_PER_DAY
    tf60 = [0.0] * SECONDS_PER_DAY
    for s in range(10, SECONDS_PER_DAY):
        b10 = pref_b[s + 1] - pref_b[s + 1 - 10]
        sl10 = pref_s[s + 1] - pref_s[s + 1 - 10]
        sf10[s] = b10 - sl10
        tf10[s] = b10 + sl10
    for s in range(60, SECONDS_PER_DAY):
        b60 = pref_b[s + 1] - pref_b[s + 1 - 60]
        sl60 = pref_s[s + 1] - pref_s[s + 1 - 60]
        sf60[s] = b60 - sl60
        tf60[s] = b60 + sl60

    # Causal 1800s (30m) rolling mean & std of sf10 and sf60 via prefix sums over [s - 1800, s)
    W_STAT = 1800
    p_sf10 = [0.0] * (SECONDS_PER_DAY + 1)
    p_sf10_sq = [0.0] * (SECONDS_PER_DAY + 1)
    p_sf60 = [0.0] * (SECONDS_PER_DAY + 1)
    p_sf60_sq = [0.0] * (SECONDS_PER_DAY + 1)
    for s in range(SECONDS_PER_DAY):
        v10 = sf10[s]
        v60 = sf60[s]
        p_sf10[s + 1] = p_sf10[s] + v10
        p_sf10_sq[s + 1] = p_sf10_sq[s] + v10 * v10
        p_sf60[s + 1] = p_sf60[s] + v60
        p_sf60_sq[s + 1] = p_sf60_sq[s] + v60 * v60

    # Helper: evaluate non-overlapping events for a trigger function across delays & horizons
    def _eval_signal_family(
        triggers: list[tuple[int, int]],  # list of (sec_s, direction in {+1, -1})
        min_cooldown_base: int,
    ) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for H in HORIZONS_SEC:
            cd = max(H, min_cooldown_base)
            # Deduplicate triggers using strictly causal non-overlapping cooldown `cd`
            selected: list[tuple[int, int]] = []
            last_t = -10**9
            for s, d in triggers:
                if s - last_t >= cd and s + 10 + H < SECONDS_PER_DAY:
                    selected.append((s, d))
                    last_t = s

            h_res: dict[str, Any] = {"n_events": len(selected), "by_delay": {}}
            for delay in DELAYS_SEC:
                gross_bps: list[float] = []
                passive_filled_bps: list[float] = []
                passive_attempts = 0
                for s, d in selected:
                    t_in = s + delay
                    t_out = t_in + H
                    p_in = last_px[t_in]
                    p_out = last_px[t_out]
                    if p_in <= 0.0 or p_out <= 0.0:
                        continue
                    g_ret = d * (p_out - p_in) / p_in * 1e4
                    gross_bps.append(g_ret)

                    # Adverse-selection-adjusted passive limit check (wait up to 15s for touch at p_in)
                    if delay >= 1 and H >= 30:
                        passive_attempts += 1
                        filled = False
                        t_lim_end = min(t_in + 15, t_out - 1)
                        for k in range(t_in + 1, t_lim_end + 1):
                            # Long limit at p_in fills ONLY if trade prints <= p_in; Short limit if >= p_in
                            if (d == 1 and min_px[k] <= p_in) or (d == -1 and max_px[k] >= p_in):
                                filled = True
                                break
                        if filled:
                            passive_filled_bps.append(g_ret)

                h_res["by_delay"][f"delay_{delay}s"] = {
                    "gross_bps": gross_bps,
                    "passive_attempts": passive_attempts,
                    "passive_filled_bps": passive_filled_bps,
                }
            out[f"H_{H}s"] = h_res
        return out

    # Collect raw causal triggers for 3 pre-registered signal definitions:
    # 1. O1A_FLOW_MOMENTUM: |z_sf10| >= 4.0, |imb10| >= 0.60, tf10 >= $500k -> follow sign(sf10)
    # 2. O1B_INFERRED_CASCADE_REV_30BPS: |z_sf60| >= 4.0, |imb60| >= 0.50, |ret60| >= 30 bps -> fade sign(sf60)
    # 3. O1C_INFERRED_CASCADE_REV_60BPS: |z_sf60| >= 5.0, |imb60| >= 0.55, |ret60| >= 60 bps -> fade sign(sf60)
    trig_mom: list[tuple[int, int]] = []
    trig_rev30: list[tuple[int, int]] = []
    trig_rev60: list[tuple[int, int]] = []

    start_scan = max(W_STAT + 60, first_valid_sec + 60)
    for s in range(start_scan, SECONDS_PER_DAY - 20):
        # Strictly causal 30m mean & std over [s - W_STAT, s) (excluding s!)
        m10 = (p_sf10[s] - p_sf10[s - W_STAT]) / W_STAT
        v10 = max((p_sf10_sq[s] - p_sf10_sq[s - W_STAT]) / W_STAT - m10 * m10, 1e-6)
        sd10 = math.sqrt(v10)
        z10 = (sf10[s] - m10) / sd10
        if tf10[s] >= 500_000.0 and abs(z10) >= 4.0:
            imb10 = sf10[s] / tf10[s]
            if abs(imb10) >= 0.60:
                trig_mom.append((s, 1 if sf10[s] > 0 else -1))

        m60 = (p_sf60[s] - p_sf60[s - W_STAT]) / W_STAT
        v60 = max((p_sf60_sq[s] - p_sf60_sq[s - W_STAT]) / W_STAT - m60 * m60, 1e-6)
        sd60 = math.sqrt(v60)
        z60 = (sf60[s] - m60) / sd60
        if tf60[s] >= 2_000_000.0 and abs(z60) >= 4.0 and last_px[s - 60] > 0:
            imb60 = sf60[s] / tf60[s]
            ret60_bps = (last_px[s] - last_px[s - 60]) / last_px[s - 60] * 1e4
            # Require price moved in the SAME direction as aggressive flow (true cascade signature)
            same_dir = (sf60[s] > 0 and ret60_bps > 0) or (sf60[s] < 0 and ret60_bps < 0)
            if same_dir and abs(imb60) >= 0.50 and abs(ret60_bps) >= 30.0:
                trig_rev30.append((s, -1 if sf60[s] > 0 else 1))
                if abs(z60) >= 5.0 and abs(imb60) >= 0.55 and abs(ret60_bps) >= 60.0:
                    trig_rev60.append((s, -1 if sf60[s] > 0 else 1))

    return {
        "date": date_str,
        "n_trades": n_trades_total,
        "total_vol_usd": total_vol_usd,
        "out_of_day_trades": out_of_day,
        "signals": {
            "O1A_FLOW_MOMENTUM": _eval_signal_family(trig_mom, min_cooldown_base=60),
            "O1B_INFERRED_CASCADE_REV_30BPS": _eval_signal_family(trig_rev30, min_cooldown_base=300),
            "O1C_INFERRED_CASCADE_REV_60BPS": _eval_signal_family(trig_rev60, min_cooldown_base=300),
        },
    }


def _worker_day(args: tuple[str, str, str, str]) -> dict[str, Any]:
    path_str, date_str, split, regime = args
    res = _aggregate_day_aggtrades_1s(path_str, date_str)
    res["split"] = split
    res["regime"] = regime
    return res


def _summarize_bps(xs: Sequence[float]) -> dict[str, Any]:
    n = len(xs)
    if n == 0:
        return {"n": 0, "mean_bps": None, "median_bps": None, "std_bps": None, "win_rate_pct": None, "t_stat": None, "p_val": None}
    mu = _mean(xs)
    sd = _std(xs, ddof=1) if n > 1 else 0.0
    se = sd / math.sqrt(n) if n > 1 else float("nan")
    t_st = (mu / se) if (n > 1 and se > 1e-12) else 0.0
    return {
        "n": n,
        "mean_bps": round(mu, 3),
        "median_bps": round(_quantile(xs, 0.50), 3),
        "std_bps": round(sd, 3),
        "p05_bps": round(_quantile(xs, 0.05), 3),
        "win_rate_pct": round(_mean([1.0 if x > 0 else 0.0 for x in xs]) * 100.0, 2),
        "t_stat": round(t_st, 2),
        "p_val": round(normal_two_sided_p(t_st), 6),
        "net_retail_taker_bps": round(mu - TAKER_RT_RETAIL_BPS, 3),
        "net_vip_taker_bps": round(mu - TAKER_RT_VIP_BPS, 3),
    }


def run_o1_orderflow_screen(
    manifest_path: Path,
    *,
    out_json_path: Path | None = None,
    max_workers: int = 6,
) -> dict[str, Any]:
    """Execute bounded multi-regime O1 order-flow & inferred-cascade latency-decay screen."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    recs = [r for r in manifest["records"] if r["status"] != "404"]
    tasks = [(r["path"], r["date"], r["split"], r["regime"]) for r in recs]

    day_results: list[dict[str, Any]] = []
    with ProcessPoolExecutor(max_workers=max_workers) as ex:
        for res in ex.map(_worker_day, tasks):
            day_results.append(res)

    # Aggregate by split (DEV vs EVAL) and by individual regime
    sig_names = ("O1A_FLOW_MOMENTUM", "O1B_INFERRED_CASCADE_REV_30BPS", "O1C_INFERRED_CASCADE_REV_60BPS")

    def _agg_subset(sub_days: list[dict[str, Any]]) -> dict[str, Any]:
        out_s: dict[str, Any] = {}
        for sname in sig_names:
            out_s[sname] = {}
            for H in HORIZONS_SEC:
                hk = f"H_{H}s"
                out_s[sname][hk] = {}
                for delay in DELAYS_SEC:
                    dk = f"delay_{delay}s"
                    gross: list[float] = []
                    p_att = 0
                    p_fill: list[float] = []
                    for dr in sub_days:
                        cell = dr["signals"][sname][hk]["by_delay"][dk]
                        gross.extend(cell["gross_bps"])
                        p_att += cell["passive_attempts"]
                        p_fill.extend(cell["passive_filled_bps"])
                    entry = _summarize_bps(gross)
                    if p_att > 0:
                        pf_mu = _mean(p_fill) if p_fill else None
                        entry["passive_limit_15s"] = {
                            "attempts": p_att,
                            "filled": len(p_fill),
                            "fill_rate_pct": round(len(p_fill) / p_att * 100.0, 1),
                            "filled_gross_mean_bps": round(pf_mu, 3) if pf_mu is not None else None,
                            "filled_net_maker_4bps": round(pf_mu - MAKER_RT_FEE_BPS, 3) if pf_mu is not None else None,
                        }
                    out_s[sname][hk][dk] = entry
        return out_s

    dev_days = [d for d in day_results if d["split"] == "DEV"]
    eval_days = [d for d in day_results if d["split"] == "EVAL"]
    by_regime: dict[str, Any] = {}
    for reg in sorted({d["regime"] for d in day_results}):
        sub = [d for d in day_results if d["regime"] == reg]
        by_regime[reg] = {
            "days": len(sub),
            "total_trades": sum(d["n_trades"] for d in sub),
            "total_vol_usd_bn": round(sum(d["total_vol_usd"] for d in sub) / 1e9, 2),
            "signals_delay_1s_H60s_H300s_H900s": {
                sn: {
                    hk: _agg_subset(sub)[sn][hk]["delay_1s"]
                    for hk in ("H_60s", "H_300s", "H_900s")
                }
                for sn in sig_names
            },
        }

    output = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "hypothesis_id": HYPOTHESIS_ID,
        "provenance_class": PROVENANCE_CLASS,
        "cascade_classification_caveat": CASCADE_LABEL,
        "live_trading": "DISABLED",
        "dataset_qa": {
            "total_verified_days": len(day_results),
            "dev_days": len(dev_days),
            "eval_days": len(eval_days),
            "total_agg_trades_processed": sum(d["n_trades"] for d in day_results),
            "total_volume_usd_bn": round(sum(d["total_vol_usd"] for d in day_results) / 1e9, 2),
            "out_of_day_trades_skipped": sum(d["out_of_day_trades"] for d in day_results),
        },
        "friction_benchmarks_bps": {
            "retail_taker_rt_bps": TAKER_RT_RETAIL_BPS,
            "vip_taker_rt_bps": TAKER_RT_VIP_BPS,
            "maker_rt_fee_bps_filled_only": MAKER_RT_FEE_BPS,
        },
        "dev_15d_screen": _agg_subset(dev_days),
        "eval_15d_screen": _agg_subset(eval_days),
        "by_regime_delay_1s": by_regime,
    }
    if out_json_path is not None:
        out_json_path.write_text(json.dumps(output, indent=2), encoding="utf-8")
    return output


if __name__ == "__main__":
    import time

    t0 = time.time()
    manifest = Path(r"D:\Workspaces\besttime-crypto-v2\pit_research_exports\o1_orderflow_screen\o1_aggtrades_manifest.json")
    out_json = Path(r"D:\Workspaces\besttime-crypto-v2\o1_orderflow_screen.json")
    res = run_o1_orderflow_screen(manifest, out_json_path=out_json, max_workers=6)
    print(f"O1 Screen Elapsed: {time.time()-t0:.1f}s")
    print("DATASET QA:", res["dataset_qa"])
    for split_name in ("dev_15d_screen", "eval_15d_screen"):
        print(f"\n=== {split_name.upper()} ===")
        for sname, hmap in res[split_name].items():
            print(f"\n  [{sname}]")
            for hk in ("H_10s", "H_30s", "H_60s", "H_300s", "H_900s", "H_3600s"):
                d0 = hmap[hk]["delay_0s"]
                d1 = hmap[hk]["delay_1s"]
                d5 = hmap[hk]["delay_5s"]
                p1 = d1.get("passive_limit_15s", {})
                p_str = (
                    f" | Pass15s fill={p1.get('fill_rate_pct')}% gross={p1.get('filled_gross_mean_bps')} net4={p1.get('filled_net_maker_4bps')}"
                    if p1 else ""
                )
                print(
                    f"    {hk:7s} (n={d1['n']:4d}) | d0={str(d0['mean_bps']):>7s} | "
                    f"d1={str(d1['mean_bps']):>7s} (t={str(d1['t_stat']):>5s}, win={str(d1['win_rate_pct']):>5s}%, "
                    f"net12={str(d1.get('net_retail_taker_bps')):>7s}, net8={str(d1.get('net_vip_taker_bps')):>7s}) | "
                    f"d5={str(d5['mean_bps']):>7s}{p_str}"
                )

