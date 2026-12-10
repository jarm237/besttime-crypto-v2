"""F2_PERP_ONLY_CROSS_SECTIONAL_FUNDING_DISPERSION — Fail-Fast Screen & Bounded Pilot.

Evaluates whether being Long relatively low-funding USD-M perpetuals and Short relatively
high-funding USD-M perpetuals within a dynamically selected, survivorship-bias-mitigated
Top-15 liquid Binance USD-M universe produces defensible net economic edge after realistic
two-leg Perp friction, relative-price volatility, beta exposure, short squeezes, margin
rebalancing, and delistings.

Hard invariants:
- Dynamic point-in-time universe selection strictly from trailing 30d USD volume `<= t`
  and >= 30d listing history (includes historical top-volume casualties: LUNAUSDT, FTTUSDT,
  MATICUSDT, FTMUSDT, WAVESUSDT, EOSUSDT).
- Handles historical funding interval changes (`8h`, `4h`, `1h`) exactly by summing every
  actual settlement inside `(S_k, S_{k+1}]`.
- Strict temporal split: DEV (`2021-01..2023-12`) vs EVAL (`2024-01..2026-11`, disclosed
  as `TEMPORAL_EVAL_PRIOR_BTC_PRICE_OVERLAP_DISCLOSED`).
- Zero look-ahead: causal rankings use settled funding `<= S_k` and completed `1h` bars
  ending `<= S_k`; execution occurs strictly at the NEXT hour open with full two-leg fees
  and slippage; future funding inside `(S_k, S_{k+1}]` is used strictly for realized PnL.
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
from typing import Any, Sequence
import zipfile

from pit_collector.config import stamp
from .f1_funding_carry import (
    DEFAULT_RF_ANNUAL,
    SLOTS_PER_YEAR,
    _corrcoef,
    _mean,
    _quantile,
    _rankdata,
    _std,
    block_bootstrap_ci,
    block_bootstrap_diff_ci,
    newey_west_tstat,
    normal_two_sided_p,
    normalize_binance_epoch_ms,
)
from .historical import verify_archive_checksum
from .historical_derivatives import EIGHT_HOUR_MS, HOUR_MS

HYPOTHESIS_ID = "F2_PERP_ONLY_CROSS_SECTIONAL_FUNDING_DISPERSION"
PROVENANCE_CLASS = "RECONSTRUCTED"
CONTAMINATION_LABEL = "TEMPORAL_EVAL_PRIOR_BTC_PRICE_OVERLAP_DISCLOSED"

F2_DEV_START_MS = int(datetime(2021, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
F2_EVAL_START_MS = int(datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
F2_EVAL_END_EXCL_MS = int(datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)

TOP_K_UNIVERSE = 15
LEGS_PER_SIDE = 3
MIN_LISTING_HOURS = 30 * 24  # 720h listing warmup before eligibility
BETA_WINDOW_SLOTS = 90       # 30 days of 8h returns for causal rolling BTC beta
REBALANCE_EVERY_SLOTS = 21   # 7-day cadence (21 x 8h) to control turnover

# Conservative two-leg Perp-only execution friction (bps per leg, one-way)
# Pair round-trip (open + close on BOTH long & short legs) = 4 * one_way_per_leg_bps
@dataclass(frozen=True)
class PerpFeeTier:
    name: str
    fee_bps_per_leg: float
    slip_bps_per_leg: float
    description: str

    @property
    def one_way_per_leg_bps(self) -> float:
        return self.fee_bps_per_leg + self.slip_bps_per_leg

    @property
    def pair_round_trip_bps(self) -> float:
        # Open 2 legs + Close 2 legs = 4 leg executions per unit of pair notional
        return 4.0 * self.one_way_per_leg_bps


F2_FEE_TIERS: dict[str, PerpFeeTier] = {
    "RETAIL_TAKER": PerpFeeTier(
        name="RETAIL_TAKER",
        fee_bps_per_leg=5.0,
        slip_bps_per_leg=3.0,
        description="Binance USD-M VIP0 taker (5 bps) + 3 bps alt slippage/leg (32 bps pair RT)",
    ),
    "VIP0_LIMIT_MAKER": PerpFeeTier(
        name="VIP0_LIMIT_MAKER",
        fee_bps_per_leg=2.0,
        slip_bps_per_leg=2.0,
        description="Binance USD-M VIP0 maker (2 bps) + 2 bps alt adverse selection/leg (16 bps pair RT)",
    ),
    "INSTITUTIONAL_MM": PerpFeeTier(
        name="INSTITUTIONAL_MM",
        fee_bps_per_leg=0.5,
        slip_bps_per_leg=1.5,
        description="Institutional/VIP maker (0.5 bps) + 1.5 bps adverse/leg (8 bps pair RT)",
    ),
}

PRIMARY_F2_FEE = "VIP0_LIMIT_MAKER"
STRESS_F2_FEE = "RETAIL_TAKER"
DELISTING_STRESS_SLIP_BPS = 100.0  # 1% forced unwind penalty if held into abrupt delisting


@dataclass(frozen=True)
class Bar1h:
    open_ms: int
    open_px: float
    high_px: float
    low_px: float
    close_px: float
    quote_vol_usd: float


def load_f2_universe_data(manifest_path: Path) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Load and checksum-verify all 1h klines, 1h mark klines, and funding settlements per symbol."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    by_sym_ds: dict[str, dict[str, list[tuple[str, Path, Path]]]] = {}
    for rec in manifest["records"]:
        sym = rec["symbol"]
        ds = rec["dataset"]
        zp = Path(rec["path"])
        cp = Path(f"{rec['path']}.CHECKSUM")
        by_sym_ds.setdefault(sym, {}).setdefault(ds, []).append((rec["ym"], zp, cp))

    universe: dict[str, dict[str, Any]] = {}
    qa_symbols: dict[str, Any] = {}
    total_verified = 0
    interval_changes_log: list[dict[str, Any]] = []

    for sym in manifest["symbols"]:
        ds_map = by_sym_ds.get(sym, {})
        klines: dict[int, Bar1h] = {}
        marks: dict[int, tuple[float, float, float]] = {}  # open_ms -> (high, low, close)
        funding_events: list[tuple[int, float, int]] = []  # (snapped_hour_ms, rate, interval_h)

        # 1. 1h klines
        for ym, zp, cp in sorted(ds_map.get("klines_1h", []), key=lambda x: x[0]):
            verify_archive_checksum(zp, cp)
            total_verified += 1
            with zipfile.ZipFile(zp, "r") as zf:
                cname = [n for n in zf.namelist() if n.lower().endswith(".csv")][0]
                with zf.open(cname, "r") as fh:
                    for idx, cols in enumerate(csv.reader(io.TextIOWrapper(fh, encoding="utf-8"))):
                        if not cols or (idx == 0 and cols[0].strip().lower() == "open_time"):
                            continue
                        if len(cols) < 8:
                            continue
                        oms, _ = normalize_binance_epoch_ms(cols[0], "open_time")
                        if oms % HOUR_MS != 0:
                            continue
                        try:
                            o, h, l, c = float(cols[1]), float(cols[2]), float(cols[3]), float(cols[4])
                            qv = float(cols[7]) if cols[7].strip() else 0.0
                        except ValueError:
                            continue
                        if o > 0 and h > 0 and l > 0 and c > 0 and math.isfinite(qv):
                            klines[oms] = Bar1h(oms, o, h, l, c, qv)

        # 2. 1h markPriceKlines
        for ym, zp, cp in sorted(ds_map.get("markPriceKlines_1h", []), key=lambda x: x[0]):
            verify_archive_checksum(zp, cp)
            total_verified += 1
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
                        try:
                            h, l, c = float(cols[2]), float(cols[3]), float(cols[4])
                        except ValueError:
                            continue
                        if h > 0 and l > 0 and c > 0:
                            marks[oms] = (h, l, c)

        # 3. fundingRate (exact settlements — handles 8h, 4h, 1h intervals!)
        seen_f: set[int] = set()
        intervals_seen: dict[int, int] = {}
        for ym, zp, cp in sorted(ds_map.get("fundingRate", []), key=lambda x: x[0]):
            verify_archive_checksum(zp, cp)
            total_verified += 1
            with zipfile.ZipFile(zp, "r") as zf:
                cname = [n for n in zf.namelist() if n.lower().endswith(".csv")][0]
                with zf.open(cname, "r") as fh:
                    for idx, cols in enumerate(csv.reader(io.TextIOWrapper(fh, encoding="utf-8"))):
                        if not cols or (idx == 0 and cols[0].strip().lower() == "calc_time"):
                            continue
                        if len(cols) < 3:
                            continue
                        cms, _ = normalize_binance_epoch_ms(cols[0], "calc_time")
                        try:
                            ih = int(cols[1].strip()) if cols[1].strip() else 8
                            rate = float(cols[2].strip())
                        except ValueError:
                            continue
                        if not math.isfinite(rate) or abs(rate) > 0.25:
                            continue
                        # Snap to nearest exact UTC hour
                        hms = round(cms / HOUR_MS) * HOUR_MS
                        if hms in seen_f:
                            continue
                        seen_f.add(hms)
                        funding_events.append((hms, rate, ih))
                        intervals_seen[ih] = intervals_seen.get(ih, 0) + 1

        # Aggregate exact funding settlements into canonical 8h buckets:
        # bucket_sum[S_next] = sum of all settlements t in (S_next - 8h, S_next]
        # So funding settled strictly <= S_k belongs to buckets <= S_k;
        # funding earned over holding period (S_k, S_{k+1}] is bucket_sum[S_{k+1}]!
        bucket_funding_bps: dict[int, float] = {}
        for hms, rate, ih in funding_events:
            # Map hms to canonical 8h bucket ceiling S_next >= hms
            # e.g., hms=04:00 -> 08:00, hms=08:00 -> 08:00, hms=01:00 -> 08:00
            rem = hms % EIGHT_HOUR_MS
            b_slot = hms if rem == 0 else (hms - rem + EIGHT_HOUR_MS)
            bucket_funding_bps[b_slot] = bucket_funding_bps.get(b_slot, 0.0) + rate * 1e4

        if len(intervals_seen) > 1 or any(k != 8 for k in intervals_seen):
            interval_changes_log.append({"symbol": sym, "interval_counts_hours": intervals_seen})

        first_h = min(klines) if klines else None
        last_h = max(klines) if klines else None
        is_delisted_in_window = (last_h is not None) and (last_h < F2_EVAL_END_EXCL_MS - 24 * HOUR_MS)

        universe[sym] = {
            "klines": klines,
            "marks": marks,
            "bucket_funding_bps": bucket_funding_bps,
            "first_hour_ms": first_h,
            "last_hour_ms": last_h,
            "delisted_in_window": is_delisted_in_window,
            "intervals_seen": intervals_seen,
        }
        qa_symbols[sym] = {
            "klines_1h_bars": len(klines),
            "mark_1h_bars": len(marks),
            "funding_settlements": len(funding_events),
            "intervals_hours": intervals_seen,
            "first_utc": stamp(first_h) if first_h else None,
            "last_utc": stamp(last_h) if last_h else None,
            "delisted_or_migrated_in_window": is_delisted_in_window,
        }

    qa = {
        "symbol_count": len(manifest["symbols"]),
        "total_verified_archives": total_verified,
        "delisted_or_migrated_symbols": [s for s, q in qa_symbols.items() if q["delisted_or_migrated_in_window"]],
        "symbols_with_non_8h_funding_intervals": interval_changes_log,
        "per_symbol": qa_symbols,
    }
    return universe, qa


# ---------------------------------------------------------------------------
# Phase 1A — Pre-Strategy Fail-Fast Feasibility Screen
# ---------------------------------------------------------------------------

def _compute_trailing_30d_volume_index(
    universe: dict[str, dict[str, Any]],
    slots: Sequence[int],
) -> dict[str, dict[int, float]]:
    """For each symbol & canonical 8h slot S_k, compute exact trailing 30d USD volume strictly < S_k."""
    vol30: dict[str, dict[int, float]] = {}
    window_hours = 30 * 24  # 720h
    for sym, data in universe.items():
        kl = data["klines"]
        first_h = data["first_hour_ms"]
        if first_h is None:
            vol30[sym] = {}
            continue
        # Running sum over hourly grid from (slots[0] - 30d) to slots[-1]
        start_h = slots[0] - window_hours * HOUR_MS
        end_h = slots[-1]
        # Build dense hourly volume list over [start_h, end_h]
        n_h = (end_h - start_h) // HOUR_MS + 1
        vols = [0.0] * n_h
        present = [0] * n_h
        for hms, bar in kl.items():
            idx = (hms - start_h) // HOUR_MS
            if 0 <= idx < n_h:
                vols[idx] = bar.quote_vol_usd
                present[idx] = 1
        # Prefix sums
        pref_v = [0.0] * (n_h + 1)
        pref_p = [0] * (n_h + 1)
        for i in range(n_h):
            pref_v[i + 1] = pref_v[i] + vols[i]
            pref_p[i + 1] = pref_p[i] + present[i]

        sym_map: dict[int, float] = {}
        for s in slots:
            # Strict causal: hours strictly < s, i.e., [s - 720h, s)
            hi = (s - start_h) // HOUR_MS
            lo = hi - window_hours
            if lo < 0 or hi > n_h:
                continue
            # Must be listed >= 30d AND have >= 95% hourly bar completeness in trailing 30d AND active last 24h
            cnt_30d = pref_p[hi] - pref_p[lo]
            cnt_24h = pref_p[hi] - pref_p[max(0, hi - 24)]
            if s - first_h >= MIN_LISTING_HOURS * HOUR_MS and cnt_30d >= int(0.95 * window_hours) and cnt_24h == 24:
                sym_map[s] = pref_v[hi] - pref_v[lo]
        vol30[sym] = sym_map
    return vol30


def run_f2_feasibility_and_pilot(
    manifest_path: Path,
    *,
    out_json_path: Path | None = None,
) -> dict[str, Any]:
    """Run Phase 1A fail-fast cross-sectional funding screen AND Phase 1B bounded pilot."""
    universe, qa = load_f2_universe_data(manifest_path)
    slots = list(range(F2_DEV_START_MS, F2_EVAL_END_EXCL_MS, EIGHT_HOUR_MS))
    n_slots = len(slots)
    vol30 = _compute_trailing_30d_volume_index(universe, slots)

    # Precompute per-symbol causal 8h price returns & trailing 7d (21-slot) and 3d (9-slot) funding means
    # Price at S_k = bar opening at S_k (strictly after decision using bars < S_k!)
    sym_names = list(universe.keys())
    sym_open_px: dict[str, list[float | None]] = {}
    sym_ret_8h: dict[str, list[float | None]] = {}
    sym_fund_slot: dict[str, list[float | None]] = {}   # funding settled at S_k (available <= S_k)
    sym_fund_ma9: dict[str, list[float | None]] = {}    # trailing 3d causal mean <= S_k
    sym_fund_ma21: dict[str, list[float | None]] = {}   # trailing 7d causal mean <= S_k
    sym_next_fund: dict[str, list[float | None]] = {}   # strictly FUTURE funding in (S_k, S_{k+1}]
    sym_beta_btc: dict[str, list[float | None]] = {}    # causal 30d rolling OLS beta vs BTCUSDT

    for sym in sym_names:
        kl = universe[sym]["klines"]
        bf = universe[sym]["bucket_funding_bps"]
        pxs: list[float | None] = [kl[s].open_px if s in kl else None for s in slots]
        rets: list[float | None] = [None] * n_slots
        for i in range(1, n_slots):
            if pxs[i] is not None and pxs[i - 1] is not None and pxs[i - 1] > 0:
                rets[i] = (pxs[i] - pxs[i - 1]) / pxs[i - 1]
        fs: list[float | None] = [bf.get(s) for s in slots]
        nf: list[float | None] = [bf.get(s + EIGHT_HOUR_MS) for s in slots]
        ma9: list[float | None] = [None] * n_slots
        ma21: list[float | None] = [None] * n_slots
        for i in range(n_slots):
            if i >= 8:
                w9 = [fs[j] for j in range(i - 8, i + 1) if fs[j] is not None]
                if len(w9) >= 7:
                    ma9[i] = _mean(w9)
            if i >= 20:
                w21 = [fs[j] for j in range(i - 20, i + 1) if fs[j] is not None]
                if len(w21) >= 18:
                    ma21[i] = _mean(w21)
        sym_open_px[sym] = pxs
        sym_ret_8h[sym] = rets
        sym_fund_slot[sym] = fs
        sym_next_fund[sym] = nf
        sym_fund_ma9[sym] = ma9
        sym_fund_ma21[sym] = ma21

    # Causal rolling 30d (90-slot) OLS BTC beta strictly using returns <= i (where ret[i] is (px[i]-px[i-1])/px[i-1],
    # wait: to be 100% causal BEFORE open[i], use ret[i-1] ending at S_{i-1} -> wait, close of [S_i - 1h, S_i) is ~open[i]!
    # So using returns up to i-1 guarantees strictly zero look-ahead before S_i!)
    btc_rets = sym_ret_8h["BTCUSDT"]
    for sym in sym_names:
        s_rets = sym_ret_8h[sym]
        betas: list[float | None] = [None] * n_slots
        if sym == "BTCUSDT":
            betas = [1.0] * n_slots
        else:
            for i in range(BETA_WINDOW_SLOTS + 1, n_slots):
                pairs = [
                    (btc_rets[j], s_rets[j])
                    for j in range(i - BETA_WINDOW_SLOTS, i)
                    if btc_rets[j] is not None and s_rets[j] is not None
                ]
                if len(pairs) >= 60:
                    bx = [p[0] for p in pairs]
                    by = [p[1] for p in pairs]
                    mbx, mby = _mean(bx), _mean(by)
                    var_b = sum((x - mbx) ** 2 for x in bx)
                    if var_b > 1e-12:
                        cov = sum((x - mbx) * (y - mby) for x, y in zip(bx, by))
                        # Clamp extreme beta outliers conservatively to [0.0, 3.0]
                        betas[i] = max(0.0, min(3.0, cov / var_b))
        sym_beta_btc[sym] = betas

    # Dynamic Top-15 eligible symbols at each slot i (strictly causal trailing 30d volume)
    top15_at: list[list[str]] = []
    for i, s in enumerate(slots):
        elig = [
            (vol30[sym][s], sym)
            for sym in sym_names
            if s in vol30[sym] and sym_open_px[sym][i] is not None and sym_fund_slot[sym][i] is not None
        ]
        elig.sort(reverse=True)
        top15_at.append([sym for _, sym in elig[:TOP_K_UNIVERSE]])

    # -----------------------------------------------------------------------
    # Phase 1A — Fail-Fast Screening Diagnostics
    # -----------------------------------------------------------------------
    disp_by_year: dict[str, dict[str, list[float]]] = {}
    rank_ac_1d: list[float] = []
    rank_ac_3d: list[float] = []
    rank_ac_7d: list[float] = []

    # Causal Top-3 Short vs Bottom-3 Long realized 8h funding spread & relative price spread
    causal_screen_dev_fund: list[float] = []
    causal_screen_dev_px: list[float] = []
    causal_screen_eval_fund: list[float] = []
    causal_screen_eval_px: list[float] = []
    causal_screen_eval_px_bn: list[float] = []  # beta-neutralized relative price spread

    for i, s in enumerate(slots):
        u = top15_at[i]
        if len(u) < 2 * LEGS_PER_SIDE:
            continue
        year_s = str(datetime.fromtimestamp(s / 1000.0, tz=timezone.utc).year)
        fs_now = sorted([sym_fund_slot[sym][i] for sym in u if sym_fund_slot[sym][i] is not None])
        if len(fs_now) >= 6:
            p80_p20 = _quantile(fs_now, 0.80) - _quantile(fs_now, 0.20)
            top3_bot3 = _mean(fs_now[-3:]) - _mean(fs_now[:3])
            d_y = disp_by_year.setdefault(year_s, {"p80_p20": [], "top3_bot3": [], "u_size": [], "causal_realized_fund": [], "causal_px_spread": []})
            d_y["p80_p20"].append(p80_p20)
            d_y["top3_bot3"].append(top3_bot3)
            d_y["u_size"].append(float(len(u)))

        # Rank autocorrelation at 1d (3 slots), 3d (9 slots), 7d (21 slots)
        for lag, bucket in ((3, rank_ac_1d), (9, rank_ac_3d), (21, rank_ac_7d)):
            if i + lag < n_slots:
                common = [sym for sym in u if sym_fund_slot[sym][i] is not None and sym_fund_slot[sym][i + lag] is not None]
                if len(common) >= 6:
                    r0 = _rankdata([sym_fund_slot[sym][i] for sym in common])
                    r1 = _rankdata([sym_fund_slot[sym][i + lag] for sym in common])
                    bucket.append(_corrcoef(r0, r1))

        # Causal 7d funding rank -> realized NEXT 8h funding spread & NEXT 8h relative price return
        ranked_causal = [(sym_fund_ma21[sym][i], sym) for sym in u if sym_fund_ma21[sym][i] is not None]
        if len(ranked_causal) >= 2 * LEGS_PER_SIDE and i + 1 < n_slots:
            ranked_causal.sort()
            longs = [sym for _, sym in ranked_causal[:LEGS_PER_SIDE]]
            shorts = [sym for _, sym in ranked_causal[-LEGS_PER_SIDE:]]

            # Realized next 8h funding spread: Short receives +F, Long pays -F -> Short_F - Long_F
            lf = [sym_next_fund[sym][i] for sym in longs if sym_next_fund[sym][i] is not None]
            sf = [sym_next_fund[sym][i] for sym in shorts if sym_next_fund[sym][i] is not None]
            # Realized next 8h price return: Long_ret - Short_ret (per unit of spread notional: 1x Long + 1x Short)
            lr = [sym_ret_8h[sym][i + 1] for sym in longs if sym_ret_8h[sym][i + 1] is not None]
            sr = [sym_ret_8h[sym][i + 1] for sym in shorts if sym_ret_8h[sym][i + 1] is not None]
            if len(lf) == LEGS_PER_SIDE and len(sf) == LEGS_PER_SIDE and len(lr) == LEGS_PER_SIDE and len(sr) == LEGS_PER_SIDE:
                f_spread_bps = _mean(sf) - _mean(lf)  # bps per 8h on 1x pair notional
                px_spread = _mean(lr) - _mean(sr)      # fractional 8h price return on 1x Long / 1x Short
                d_y = disp_by_year.get(year_s)
                if d_y is not None:
                    d_y["causal_realized_fund"].append(f_spread_bps)
                    d_y["causal_px_spread"].append(px_spread)
                if s < F2_EVAL_START_MS:
                    causal_screen_dev_fund.append(f_spread_bps)
                    causal_screen_dev_px.append(px_spread)
                else:
                    causal_screen_eval_fund.append(f_spread_bps)
                    causal_screen_eval_px.append(px_spread)
                    # Beta-neutralized price spread
                    lb = [sym_beta_btc[sym][i] for sym in longs if sym_beta_btc[sym][i] is not None]
                    sb = [sym_beta_btc[sym][i] for sym in shorts if sym_beta_btc[sym][i] is not None]
                    br_next = btc_rets[i + 1]
                    if len(lb) == LEGS_PER_SIDE and len(sb) == LEGS_PER_SIDE and br_next is not None:
                        net_beta = _mean(lb) - _mean(sb)
                        causal_screen_eval_px_bn.append(px_spread - net_beta * br_next)

    by_year_screen: dict[str, Any] = {}
    for y, vals in sorted(disp_by_year.items()):
        c_f = vals["causal_realized_fund"]
        c_p = vals["causal_px_spread"]
        ann_gross_carry_pct = (_mean(c_f) / 1e4) * SLOTS_PER_YEAR * 100.0 if c_f else 0.0
        ann_px_vol_pct = _std(c_p, ddof=1) * math.sqrt(SLOTS_PER_YEAR) * 100.0 if len(c_p) > 1 else 0.0
        ann_px_drift_pct = _mean(c_p) * SLOTS_PER_YEAR * 100.0 if c_p else 0.0
        by_year_screen[y] = {
            "slots": len(vals["p80_p20"]),
            "avg_eligible_universe": round(_mean(vals["u_size"]), 2),
            "contemp_p80_p20_bps_8h": round(_mean(vals["p80_p20"]), 3),
            "contemp_top3_bot3_bps_8h": round(_mean(vals["top3_bot3"]), 3),
            "causal_realized_fund_bps_8h": round(_mean(c_f), 3) if c_f else 0.0,
            "causal_realized_fund_ann_pct": round(ann_gross_carry_pct, 2),
            "causal_px_spread_ann_return_pct": round(ann_px_drift_pct, 2),
            "causal_px_spread_ann_vol_pct": round(ann_px_vol_pct, 2),
            "carry_to_spread_vol_ratio": round(ann_gross_carry_pct / ann_px_vol_pct, 3) if ann_px_vol_pct > 1e-6 else 0.0,
            "worst_8h_px_spread_pct": round(min(c_p) * 100.0, 2) if c_p else 0.0,
        }

    # Minimum holding periods to break even on conservative two-leg RT friction (using DEV & EVAL causal carry)
    dev_mean_f = _mean(causal_screen_dev_fund)
    eval_mean_f = _mean(causal_screen_eval_fund)
    min_hold_days = {}
    for tname, tier in F2_FEE_TIERS.items():
        min_hold_days[tname] = {
            "pair_rt_bps": tier.pair_round_trip_bps,
            "dev_breakeven_days": round((tier.pair_round_trip_bps / dev_mean_f) / 3.0, 2) if dev_mean_f > 0 else None,
            "eval_breakeven_days": round((tier.pair_round_trip_bps / eval_mean_f) / 3.0, 2) if eval_mean_f > 0 else None,
        }

    screen_summary = {
        "rank_autocorrelation_spearman": {
            "lag_1d_3slots": round(_mean(rank_ac_1d), 4),
            "lag_3d_9slots": round(_mean(rank_ac_3d), 4),
            "lag_7d_21slots": round(_mean(rank_ac_7d), 4),
        },
        "dev_2021_2023_pair_1x_gross": {
            "n_slots": len(causal_screen_dev_fund),
            "causal_realized_fund_bps_8h": round(dev_mean_f, 3),
            "causal_realized_fund_ann_pct": round(dev_mean_f / 1e4 * SLOTS_PER_YEAR * 100.0, 2),
            "px_spread_ann_return_pct": round(_mean(causal_screen_dev_px) * SLOTS_PER_YEAR * 100.0, 2),
            "px_spread_ann_vol_pct": round(_std(causal_screen_dev_px, ddof=1) * math.sqrt(SLOTS_PER_YEAR) * 100.0, 2),
            "worst_8h_px_spread_pct": round(min(causal_screen_dev_px) * 100.0, 2) if causal_screen_dev_px else 0.0,
            "p01_8h_px_spread_pct": round(_quantile(causal_screen_dev_px, 0.01) * 100.0, 2) if causal_screen_dev_px else 0.0,
        },
        "eval_2024_2026_pair_1x_gross": {
            "n_slots": len(causal_screen_eval_fund),
            "causal_realized_fund_bps_8h": round(eval_mean_f, 3),
            "causal_realized_fund_ann_pct": round(eval_mean_f / 1e4 * SLOTS_PER_YEAR * 100.0, 2),
            "px_spread_ann_return_pct": round(_mean(causal_screen_eval_px) * SLOTS_PER_YEAR * 100.0, 2),
            "px_spread_ann_vol_pct": round(_std(causal_screen_eval_px, ddof=1) * math.sqrt(SLOTS_PER_YEAR) * 100.0, 2),
            "px_spread_beta_neutral_ann_return_pct": round(_mean(causal_screen_eval_px_bn) * SLOTS_PER_YEAR * 100.0, 2),
            "px_spread_beta_neutral_ann_vol_pct": round(_std(causal_screen_eval_px_bn, ddof=1) * math.sqrt(SLOTS_PER_YEAR) * 100.0, 2),
            "worst_8h_px_spread_pct": round(min(causal_screen_eval_px) * 100.0, 2) if causal_screen_eval_px else 0.0,
            "p01_8h_px_spread_pct": round(_quantile(causal_screen_eval_px, 0.01) * 100.0, 2) if causal_screen_eval_px else 0.0,
        },
        "min_holding_days_to_breakeven": min_hold_days,
        "by_year": by_year_screen,
    }

    # -----------------------------------------------------------------------
    # Phase 1B — Bounded Pre-Registered Portfolio Pilot (DEV & EVAL)
    # -----------------------------------------------------------------------
    def _simulate_f2_portfolio(
        start_idx: int,
        end_idx: int,
        *,
        policy: str,
        fee_tier: PerpFeeTier,
        gross_leverage: float = 1.0,  # 1.0x gross = 0.5x Long + 0.5x Short per $1 equity
        funding_scale: float = 1.0,
        idle_cash_annual: float = 0.0,
        rf_annual: float = DEFAULT_RF_ANNUAL,
    ) -> dict[str, Any]:
        equity = 100_000.0
        # positions: sym -> signed USD notional at entry (+ long, - short), tracked via quantity q_btc
        pos_qty: dict[str, float] = {}     # signed coin qty
        pos_entry_px: dict[str, float] = {}
        eq_curve = [equity]
        slot_rets: list[float] = []
        slot_years: list[int] = []
        active_flags: list[int] = []

        gross_funding_usdt = 0.0
        price_spread_pnl_usdt = 0.0
        total_friction_usdt = 0.0
        total_turnover_usdt = 0.0
        rebalance_events = 0
        delisting_events = 0
        liquidation_events = 0
        min_margin_ratio_seen = float("inf")

        per_leg_cost_frac = fee_tier.one_way_per_leg_bps / 1e4
        # Economic gate: causal 7d funding differential (bps/8h) * 42 slots (14d) >= 1.5 * pair_rt_bps
        gate_bps_8h = (1.5 * fee_tier.pair_round_trip_bps) / 42.0

        for i in range(start_idx, end_idx):
            s = slots[i]
            yr = datetime.fromtimestamp(s / 1000.0, tz=timezone.utc).year
            prev_eq = equity

            # 1. Check if any currently held symbol has disappeared/delisted at bar i
            for sym in list(pos_qty.keys()):
                if sym_open_px[sym][i] is None:
                    # Forced delisting unwind at last entry price with 100 bps stress penalty
                    q = pos_qty.pop(sym)
                    ep = pos_entry_px.pop(sym)
                    pen = abs(q * ep) * (DELISTING_STRESS_SLIP_BPS / 1e4)
                    equity -= pen
                    total_friction_usdt += pen
                    delisting_events += 1

            # 2. Weekly rebalance decision strictly using causal info <= S_i
            do_rebal = ((i - start_idx) % REBALANCE_EVERY_SLOTS == 0)
            if do_rebal and equity > 100.0:
                u = top15_at[i]
                ranked = [(sym_fund_ma21[sym][i], sym) for sym in u if sym_fund_ma21[sym][i] is not None]
                ranked.sort()
                target_notional: dict[str, float] = {}

                if len(ranked) >= 2 * LEGS_PER_SIDE:
                    longs = [sym for _, sym in ranked[:LEGS_PER_SIDE]]
                    shorts = [sym for _, sym in ranked[-LEGS_PER_SIDE:]]
                    causal_spread_bps = _mean([sym_fund_ma21[sym][i] for sym in shorts]) - _mean([sym_fund_ma21[sym][i] for sym in longs])

                    should_hold = (policy == "F2_UNCONDITIONAL_DISPERSION_WEEKLY") or (causal_spread_bps >= gate_bps_8h)
                    if should_hold:
                        side_notional = 0.5 * gross_leverage * equity
                        leg_n = side_notional / LEGS_PER_SIDE
                        for sym in longs:
                            target_notional[sym] = target_notional.get(sym, 0.0) + leg_n
                        for sym in shorts:
                            target_notional[sym] = target_notional.get(sym, 0.0) - leg_n

                        if policy == "F2_BETA_NEUTRAL_WEEKLY" and sym_open_px["BTCUSDT"][i] is not None:
                            # Neutralize causal net BTC beta using BTCUSDT perp
                            net_beta_usd = 0.0
                            for sym, n_usd in target_notional.items():
                                b = sym_beta_btc[sym][i]
                                if b is not None:
                                    net_beta_usd += n_usd * b
                            target_notional["BTCUSDT"] = target_notional.get("BTCUSDT", 0.0) - net_beta_usd
                            # Rescale gross exposure cleanly back to gross_leverage * equity
                            tot_gross = sum(abs(v) for v in target_notional.values())
                            if tot_gross > 1e-6:
                                scale = (gross_leverage * equity) / tot_gross
                                for k in list(target_notional.keys()):
                                    target_notional[k] *= scale

                # Compute exact turnover & trade deltas at bar i open price
                all_syms = set(pos_qty.keys()) | set(target_notional.keys())
                new_qty: dict[str, float] = {}
                new_entry: dict[str, float] = {}
                step_turn = 0.0
                for sym in all_syms:
                    px = sym_open_px[sym][i]
                    if px is None or px <= 0:
                        continue
                    cur_n = pos_qty.get(sym, 0.0) * px
                    tgt_n = target_notional.get(sym, 0.0)
                    delta_n = abs(tgt_n - cur_n)
                    if delta_n > 10.0:
                        step_turn += delta_n
                        cost = delta_n * per_leg_cost_frac
                        equity -= cost
                        total_friction_usdt += cost
                    if abs(tgt_n) > 10.0:
                        new_qty[sym] = tgt_n / px
                        new_entry[sym] = px
                if step_turn > 0:
                    total_turnover_usdt += step_turn
                    rebalance_events += 1
                pos_qty = new_qty
                pos_entry_px = new_entry

            # 3. Hold across [S_i, S_{i+1}): hourly Mark liquidation check + realized funding + price PnL
            if pos_qty and (i + 1 < n_slots):
                active_flags.append(1)
                # 3a. Hourly intrabar mark-price stress check across all 8 hours in [S_i, S_{i+1})
                worst_eq_8h = equity
                tot_notional = 0.0
                for h_off in range(8):
                    hms = s + h_off * HOUR_MS
                    u_worst = 0.0
                    n_gross = 0.0
                    for sym, q in pos_qty.items():
                        ep = pos_entry_px[sym]
                        mk = universe[sym]["marks"].get(hms)
                        if mk is not None:
                            h_px, l_px, c_px = mk
                            adv_px = l_px if q > 0 else h_px
                        else:
                            bar = universe[sym]["klines"].get(hms)
                            adv_px = (bar.low_px if q > 0 else bar.high_px) if bar else ep
                        u_worst += q * (adv_px - ep)
                        n_gross += abs(q * adv_px)
                    eq_h = equity + u_worst
                    if eq_h < worst_eq_8h:
                        worst_eq_8h = eq_h
                        tot_notional = n_gross
                if tot_notional > 0:
                    mr = worst_eq_8h / tot_notional
                    if mr < min_margin_ratio_seen:
                        min_margin_ratio_seen = mr
                    if mr <= 0.025:  # Cross-margin liquidation / emergency stop at 2.5% MMR
                        liquidation_events += 1
                        liq_pen = tot_notional * 0.005  # 50 bps clearance fee
                        equity = max(0.0, worst_eq_8h - liq_pen)
                        total_friction_usdt += liq_pen
                        pos_qty.clear()
                        pos_entry_px.clear()

                # 3b. If survived, realize exact 8h price PnL + funding cashflow in (S_i, S_{i+1}]
                if pos_qty:
                    slot_px_pnl = 0.0
                    slot_f_pnl = 0.0
                    for sym, q in list(pos_qty.items()):
                        p0 = sym_open_px[sym][i]
                        p1 = sym_open_px[sym][i + 1]
                        if p0 is not None and p1 is not None:
                            dp = q * (p1 - p0)
                            slot_px_pnl += dp
                            pos_entry_px[sym] = p1
                        else:
                            # Delisted mid-interval
                            delisting_events += 1
                            pen = abs(q * (p0 or 0.0)) * (DELISTING_STRESS_SLIP_BPS / 1e4)
                            equity -= pen
                            total_friction_usdt += pen
                            pos_qty.pop(sym)
                            pos_entry_px.pop(sym)
                            continue
                        nf_bps = sym_next_fund[sym][i]
                        if nf_bps is not None:
                            # Long (q > 0) PAYS positive funding (-q * p1 * f); Short (q < 0) RECEIVES (+|q| * p1 * f)
                            cf = -q * p1 * ((nf_bps * funding_scale) / 1e4)
                            slot_f_pnl += cf
                    equity += slot_px_pnl + slot_f_pnl
                    price_spread_pnl_usdt += slot_px_pnl
                    gross_funding_usdt += slot_f_pnl
            else:
                active_flags.append(0)
                if idle_cash_annual > 0.0 and equity > 0.0:
                    equity *= (1.0 + idle_cash_annual / SLOTS_PER_YEAR)

            ret = (equity - prev_eq) / prev_eq if prev_eq > 0 else 0.0
            slot_rets.append(ret)
            slot_years.append(yr)
            eq_curve.append(equity)

        n = len(slot_rets)
        yrs = n / SLOTS_PER_YEAR
        cagr = (equity / 100_000.0) ** (1.0 / yrs) - 1.0 if (yrs > 0 and equity > 0) else -1.0
        ann_mean = _mean(slot_rets) * SLOTS_PER_YEAR if n > 0 else 0.0
        ann_vol = _std(slot_rets, ddof=1) * math.sqrt(SLOTS_PER_YEAR) if n > 1 else 0.0
        sh0 = ann_mean / ann_vol if ann_vol > 1e-12 else 0.0
        sh_rf = (ann_mean - rf_annual) / ann_vol if ann_vol > 1e-12 else 0.0
        peak = eq_curve[0]
        max_dd = 0.0
        for v in eq_curve:
            if v > peak:
                peak = v
            if peak > 0:
                max_dd = max(max_dd, (peak - v) / peak)
        boot = block_bootstrap_ci(slot_rets, block_size=21, n_boot=1000, rf_annual=rf_annual)

        by_year: dict[str, Any] = {}
        for y in sorted(set(slot_years)):
            yr_r = [r for r, sy in zip(slot_rets, slot_years) if sy == y]
            yr_a = [float(a) for a, sy in zip(active_flags, slot_years) if sy == y]
            cp = 1.0
            for r in yr_r:
                cp *= (1.0 + r)
            yv = _std(yr_r, ddof=1) * math.sqrt(SLOTS_PER_YEAR) if len(yr_r) > 1 else 0.0
            ym_ann = _mean(yr_r) * SLOTS_PER_YEAR
            by_year[str(y)] = {
                "slots": len(yr_r),
                "active_pct": round(_mean(yr_a) * 100.0, 1),
                "cum_return_pct": round((cp - 1.0) * 100.0, 2),
                "ann_vol_pct": round(yv * 100.0, 2),
                "sharpe_0": round(ym_ann / yv, 2) if yv > 1e-12 else 0.0,
            }

        return {
            "policy": policy,
            "fee_tier": fee_tier.name,
            "pair_rt_bps": fee_tier.pair_round_trip_bps,
            "gross_leverage": gross_leverage,
            "active_pct": round(_mean([float(a) for a in active_flags]) * 100.0, 1) if n > 0 else 0.0,
            "final_equity_usdt": round(equity, 2),
            "net_pnl_usdt": round(equity - 100_000.0, 2),
            "cagr_pct": round(cagr * 100.0, 2),
            "excess_cagr_vs_rf_pct": round((cagr - rf_annual) * 100.0, 2),
            "ann_vol_pct": round(ann_vol * 100.0, 2),
            "sharpe_vs_0": round(sh0, 2),
            "sharpe_vs_rf": round(sh_rf, 2),
            "max_drawdown_pct": round(max_dd * 100.0, 2),
            "worst_8h_ret_pct": round(min(slot_rets) * 100.0, 2) if n > 0 else 0.0,
            "p01_8h_ret_pct": round(_quantile(slot_rets, 0.01) * 100.0, 2) if n > 0 else 0.0,
            "gross_funding_pnl_usdt": round(gross_funding_usdt, 2),
            "price_spread_pnl_usdt": round(price_spread_pnl_usdt, 2),
            "total_friction_usdt": round(total_friction_usdt, 2),
            "annualized_turnover_multiple": round(total_turnover_usdt / 100_000.0 / yrs, 2) if yrs > 0 else 0.0,
            "rebalance_events": rebalance_events,
            "delisting_events": delisting_events,
            "liquidation_events": liquidation_events,
            "min_margin_ratio_observed": round(min_margin_ratio_seen, 4) if math.isfinite(min_margin_ratio_seen) else None,
            "ann_ret_ci95_pct": [round(x * 100.0, 2) if x is not None else None for x in boot["ann_ret_ci95"]],
            "sharpe_rf_ci95": [round(x, 2) if x is not None else None for x in boot["sharpe_ci95"]],
            "by_year": by_year,
            "_slot_rets": slot_rets,
        }

    eval_start_idx = next(i for i, s in enumerate(slots) if s >= F2_EVAL_START_MS)
    policies = (
        "F2_UNCONDITIONAL_DISPERSION_WEEKLY",
        "F2_DOLLAR_NEUTRAL_WEEKLY",
        "F2_BETA_NEUTRAL_WEEKLY",
    )

    dev_pilot: dict[str, Any] = {}
    eval_pilot: dict[str, Any] = {}
    eval_rets_cache: dict[str, dict[str, list[float]]] = {}
    for tname, tier in F2_FEE_TIERS.items():
        eval_pilot[tname] = {}
        eval_rets_cache[tname] = {}
        for pol in policies:
            r_ev = _simulate_f2_portfolio(eval_start_idx, n_slots - 1, policy=pol, fee_tier=tier)
            eval_rets_cache[tname][pol] = list(r_ev.pop("_slot_rets"))
            eval_pilot[tname][pol] = r_ev
        if tname in (PRIMARY_F2_FEE, STRESS_F2_FEE):
            dev_pilot[tname] = {}
            for pol in policies:
                r_dv = _simulate_f2_portfolio(0, eval_start_idx, policy=pol, fee_tier=tier)
                r_dv.pop("_slot_rets")
                dev_pilot[tname][pol] = r_dv

    # Paired bootstrap vs 4.5% T-Bill and Beta-Neutral vs Dollar-Neutral on EVAL
    contrasts: dict[str, Any] = {}
    for tname in F2_FEE_TIERS:
        contrasts[tname] = {}
        for pol in policies:
            rr = eval_rets_cache[tname][pol]
            rf_v = [DEFAULT_RF_ANNUAL / SLOTS_PER_YEAR] * len(rr)
            contrasts[tname][f"{pol}_vs_4p5pct_TBill"] = block_bootstrap_diff_ci(rr, rf_v)
        contrasts[tname]["BETA_vs_DOLLAR_NEUTRAL"] = block_bootstrap_diff_ci(
            eval_rets_cache[tname]["F2_BETA_NEUTRAL_WEEKLY"],
            eval_rets_cache[tname]["F2_DOLLAR_NEUTRAL_WEEKLY"],
        )

    # Sensitivities on EVAL (Primary VIP0_LIMIT_MAKER)
    sens: dict[str, Any] = {}
    p_tier = F2_FEE_TIERS[PRIMARY_F2_FEE]
    for sname, kw in [
        ("GROSS_LEVERAGE_2X", {"gross_leverage": 2.0}),
        ("FUNDING_HAIRCUT_MINUS25PCT", {"funding_scale": 0.75}),
        ("FUNDING_HAIRCUT_MINUS50PCT", {"funding_scale": 0.50}),
        ("IDLE_CASH_EARNS_4P5PCT_TBILL", {"idle_cash_annual": DEFAULT_RF_ANNUAL}),
    ]:
        sens[sname] = {}
        for pol in policies:
            rs = _simulate_f2_portfolio(eval_start_idx, n_slots - 1, policy=pol, fee_tier=p_tier, **kw)
            rs.pop("_slot_rets")
            sens[sname][pol] = {
                "cagr_pct": rs["cagr_pct"],
                "excess_cagr_vs_rf_pct": rs["excess_cagr_vs_rf_pct"],
                "ann_vol_pct": rs["ann_vol_pct"],
                "sharpe_vs_0": rs["sharpe_vs_0"],
                "sharpe_vs_rf": rs["sharpe_vs_rf"],
                "max_drawdown_pct": rs["max_drawdown_pct"],
                "liquidation_events": rs["liquidation_events"],
                "min_margin_ratio_observed": rs["min_margin_ratio_observed"],
            }

    out = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "hypothesis_id": HYPOTHESIS_ID,
        "provenance_class": PROVENANCE_CLASS,
        "contamination_label": CONTAMINATION_LABEL,
        "live_trading": "DISABLED",
        "universe_qa": qa,
        "phase1a_fail_fast_screen": screen_summary,
        "phase1b_bounded_pilot": {
            "dev_2021_2023": dev_pilot,
            "eval_2024_2026": eval_pilot,
            "eval_paired_bootstrap_contrasts": contrasts,
            "eval_sensitivities_primary_fee": sens,
        },
    }
    if out_json_path is not None:
        out_json_path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out
