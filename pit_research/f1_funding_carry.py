"""F1_BTC_SPOT_PERP_FUNDING_CARRY — Independent Historical Funding/Basis Pilot.

Pre-registered, fail-fast economic evaluation of a delta-neutral BTC Spot + USD-M Perpetual
funding/basis cash-and-carry strategy on verified official Binance historical archives
(2020-01-01 through 2026-11-30 UTC).

Scientific & PIT invariants:
- Strict temporal split: DEV (2020-01..2023-12) for predictor fitting and calibration ONLY;
  EVAL (2024-01..2026-11) evaluated once with frozen rules (zero threshold optimization on EVAL).
- Provenance classification: `HISTORICAL_RECONSTRUCTED_OFFICIAL_ARCHIVE` (official Binance Vision
  SHA-256 checksum verified; NOT native live PIT, and lacks historical L1/L2 bid/ask order books).
- Contamination disclosure: 2024-2026 Perp 5m price series was inspected in prior C4 volatility
  research; 2024-2026 Spot 5m and Funding Rate archives are newly audited for F1 carry.
  Therefore EVAL is labeled `TEMPORAL_EVAL_PRIOR_PRICE_OVERLAP_DISCLOSED`, never pristine OOS.
- Zero look-ahead:
  * Decision timestamp `t_k = S_k + 5m` after canonical 8h settlement `S_k in {00:00, 08:00, 16:00}Z`.
  * Features use ONLY settled funding `<= S_k` (and `<= S_{k-1}` under `LAG_15M` sensitivity)
    and completed 5m bars closing `< S_k` (`[S_k - 5m, S_k)`).
  * Execution occurs strictly on the NEXT 5m bar OPEN `[S_k + 5m, S_k + 10m)` with explicit
    one-way fee + half-spread/slippage applied to both Spot and Perp legs.
  * Future funding payment `F_{k+1}` at `S_{k+1}` is used ONLY for realized cashflow accounting.
- Realistic separate-wallet collateral, margin, 5m mark-price liquidation check, dynamic
  rebalancing with full friction, and risk-free USD opportunity-cost comparison.
- PAPER / RESEARCH ONLY. `LIVE_TRADING = DISABLED`.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import csv
import hashlib
import io
import json
import math
from pathlib import Path
import random
from typing import Any, Sequence
import zipfile

from pit_collector.config import stamp
from .baselines import _fit_ols_deterministic
from .dataset import FIVE_MIN_MS
from .historical import (
    MIN_VALID_EPOCH_MS,
    MAX_VALID_EPOCH_MS,
    month_bounds_utc_ms,
    verify_archive_checksum,
)
from .historical_derivatives import EIGHT_HOUR_MS

# ---------------------------------------------------------------------------
# Pre-registered constants & provenance metadata
# ---------------------------------------------------------------------------

HYPOTHESIS_ID = "F1_BTC_SPOT_PERP_FUNDING_CARRY"
PROVENANCE_CLASS = "RECONSTRUCTED"
CONTAMINATION_LABEL = "TEMPORAL_EVAL_PRIOR_PRICE_OVERLAP_DISCLOSED"

DEV_START_MS = int(datetime(2020, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
DEV_END_EXCL_MS = int(datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
EVAL_START_MS = DEV_END_EXCL_MS
EVAL_END_EXCL_MS = int(datetime(2026, 12, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)

SLOTS_PER_DAY = 3
SLOTS_PER_YEAR = 365.0 * SLOTS_PER_DAY  # 1,095 8h settlements / year

# Pre-registered fee & slippage tiers (bps per leg, one-way)
# Round-trip (entry + exit on both Spot and Perp) = 2 * (spot_fee + perp_fee + spot_slip + perp_slip)
@dataclass(frozen=True)
class FeeScenario:
    name: str
    spot_fee_bps: float
    perp_fee_bps: float
    spot_slip_bps: float
    perp_slip_bps: float
    description: str

    @property
    def one_way_total_bps(self) -> float:
        return self.spot_fee_bps + self.perp_fee_bps + self.spot_slip_bps + self.perp_slip_bps

    @property
    def round_trip_total_bps(self) -> float:
        return 2.0 * self.one_way_total_bps


FEE_SCENARIOS: dict[str, FeeScenario] = {
    "RETAIL_TAKER": FeeScenario(
        name="RETAIL_TAKER",
        spot_fee_bps=10.0,
        perp_fee_bps=5.0,
        spot_slip_bps=2.5,
        perp_slip_bps=2.5,
        description="Binance VIP0 taker on Spot (10 bps) + Perp (5 bps) + 2.5 bps/leg half-spread/slippage (40 bps RT)",
    ),
    "VIP0_LIMIT_BNB": FeeScenario(
        name="VIP0_LIMIT_BNB",
        spot_fee_bps=7.5,
        perp_fee_bps=2.0,
        spot_slip_bps=1.5,
        perp_slip_bps=1.5,
        description="Binance VIP0 BNB Spot (7.5 bps) + Perp maker (2.0 bps) + 1.5 bps/leg spread/adverse (25 bps RT)",
    ),
    "VIP_MAKER": FeeScenario(
        name="VIP_MAKER",
        spot_fee_bps=4.0,
        perp_fee_bps=1.5,
        spot_slip_bps=0.75,
        perp_slip_bps=0.75,
        description="Binance VIP maker Spot (4.0 bps) + Perp (1.5 bps) + 0.75 bps/leg adverse (14 bps RT)",
    ),
    "INSTITUTIONAL_MM": FeeScenario(
        name="INSTITUTIONAL_MM",
        spot_fee_bps=1.5,
        perp_fee_bps=0.0,
        spot_slip_bps=0.75,
        perp_slip_bps=0.75,
        description="Institutional/MM Spot (1.5 bps) + Perp (0.0 bps) + 0.75 bps/leg adverse (6 bps RT)",
    ),
}

PRIMARY_FEE_SCENARIO = "VIP0_LIMIT_BNB"
STRESS_FEE_SCENARIO = "RETAIL_TAKER"
PRIMARY_MARGIN_RATIO = 0.35        # $1.00 Spot + $0.35 Perp collateral => 74.07% notional/capital, 2.86x Perp lev
REBALANCE_LOW_MARGIN = 0.15        # Rebalance if Perp margin ratio drops below 15% (rally stress)
REBALANCE_HIGH_MARGIN = 0.60       # Rebalance if Perp margin ratio rises above 60% (crash excess)
MAINTENANCE_MARGIN_RATE = 0.01     # Conservative 1.0% MMR (Binance Tier 1 is 0.4%, Tier 2 is 0.5%, Tier 3 is 1.0%)
LIQUIDATION_FEE_BPS = 50.0         # Binance insurance-fund clearance fee
EMERGENCY_SPOT_SLIP_BPS = 10.0     # Forced Spot unwind slippage after liquidation
DEFAULT_RF_ANNUAL = 0.045          # 4.5% annualized USD T-bill opportunity-cost hurdle


# ---------------------------------------------------------------------------
# Timestamp normalization & strict archive loaders (handles Binance 2025 us switch)
# ---------------------------------------------------------------------------

def normalize_binance_epoch_ms(raw: str, field_name: str = "ts") -> tuple[int, str]:
    """Parse Binance integer epoch timestamp into UTC milliseconds with explicit unit audit.

    Binance Spot Vision archives switched from 13-digit milliseconds to 16-digit microseconds
    in January 2025. We detect the unit deterministically, audit counts, and fail closed on any
    out-of-range value.
    """
    val = int(raw.strip())
    if MIN_VALID_EPOCH_MS <= val <= MAX_VALID_EPOCH_MS:
        return val, "ms"
    if MIN_VALID_EPOCH_MS * 1000 <= val <= MAX_VALID_EPOCH_MS * 1000:
        return val // 1000, "us"
    raise ValueError(f"Epoch {field_name}={val} out of valid ms/us bounds")


@dataclass(frozen=True)
class Bar5m:
    open_ms: int
    close_ms: int
    open_px: float
    high_px: float
    low_px: float
    close_px: float
    volume: float


def load_5m_kline_zip_series(
    zip_paths: Sequence[tuple[str, Path, Path]],
    *,
    dataset_name: str,
    allow_non_positive_close: bool = False,
) -> tuple[dict[int, Bar5m], dict[str, Any]]:
    """Load verified monthly Binance 5m kline ZIPs (Spot, UM Perp, Mark, Index, or Premium)."""
    bars: dict[int, Bar5m] = {}
    unit_counts = {"ms": 0, "us": 0}
    raw_rows = 0
    dup_exact = 0
    misaligned = 0
    bad_close_time = 0
    invalid_px = 0
    months_loaded: list[str] = []

    for ym, zp, cp in sorted(zip_paths, key=lambda x: x[0]):
        verify_archive_checksum(zp, cp)
        months_loaded.append(ym)
        with zipfile.ZipFile(zp, "r") as zf:
            cname = [n for n in zf.namelist() if n.lower().endswith(".csv")][0]
            with zf.open(cname, "r") as raw_fh:
                for idx, cols in enumerate(csv.reader(io.TextIOWrapper(raw_fh, encoding="utf-8"))):
                    if not cols:
                        continue
                    if idx == 0 and cols[0].strip().lower() == "open_time":
                        continue
                    if len(cols) < 7:
                        raise ValueError(f"Malformed 5m row {idx} in {zp.name}")
                    raw_rows += 1
                    open_ms, u_open = normalize_binance_epoch_ms(cols[0], "open_time")
                    close_ms, _ = normalize_binance_epoch_ms(cols[6], "close_time")
                    unit_counts[u_open] += 1
                    if open_ms % FIVE_MIN_MS != 0:
                        misaligned += 1
                        continue
                    if close_ms != open_ms + FIVE_MIN_MS - 1:
                        bad_close_time += 1
                        continue
                    try:
                        o_px = float(cols[1])
                        h_px = float(cols[2])
                        l_px = float(cols[3])
                        c_px = float(cols[4])
                        vol = float(cols[5]) if cols[5].strip() else 0.0
                    except ValueError:
                        invalid_px += 1
                        continue
                    if not all(math.isfinite(x) for x in (o_px, h_px, l_px, c_px)):
                        invalid_px += 1
                        continue
                    if not allow_non_positive_close and (o_px <= 0 or h_px <= 0 or l_px <= 0 or c_px <= 0):
                        invalid_px += 1
                        continue
                    bar = Bar5m(open_ms, close_ms, o_px, h_px, l_px, c_px, vol)
                    if open_ms in bars:
                        dup_exact += 1
                        continue
                    bars[open_ms] = bar

    qa = {
        "dataset": dataset_name,
        "archive_count": len(months_loaded),
        "first_month": months_loaded[0] if months_loaded else None,
        "last_month": months_loaded[-1] if months_loaded else None,
        "raw_rows": raw_rows,
        "unique_valid_bars": len(bars),
        "timestamp_unit_counts": unit_counts,
        "duplicate_count": dup_exact,
        "misaligned_count": misaligned,
        "bad_close_time_count": bad_close_time,
        "invalid_price_count": invalid_px,
        "first_bar_utc": stamp(min(bars)) if bars else None,
        "last_bar_utc": stamp(max(bars)) if bars else None,
    }
    return bars, qa


def load_funding_zip_series(
    zip_paths: Sequence[tuple[str, Path, Path]],
) -> tuple[dict[int, tuple[int, float, int]], dict[str, Any]]:
    """Load verified monthly Binance USD-M `fundingRate` ZIPs."""
    by_slot: dict[int, tuple[int, float, int]] = {}
    raw_rows = 0
    dup_exact = 0
    non_8h = 0
    invalid_val = 0
    drift_violations = 0
    max_jitter_ms = 0
    months_loaded: list[str] = []

    for ym, zp, cp in sorted(zip_paths, key=lambda x: x[0]):
        verify_archive_checksum(zp, cp)
        months_loaded.append(ym)
        with zipfile.ZipFile(zp, "r") as zf:
            cname = [n for n in zf.namelist() if n.lower().endswith(".csv")][0]
            with zf.open(cname, "r") as raw_fh:
                for idx, cols in enumerate(csv.reader(io.TextIOWrapper(raw_fh, encoding="utf-8"))):
                    if not cols:
                        continue
                    if idx == 0 and cols[0].strip().lower() == "calc_time":
                        continue
                    if len(cols) < 3:
                        raise ValueError(f"Malformed fundingRate row {idx} in {zp.name}")
                    raw_rows += 1
                    calc_ms, _ = normalize_binance_epoch_ms(cols[0], "calc_time")
                    try:
                        interval_h = int(cols[1].strip()) if cols[1].strip() else 8
                        rate = float(cols[2].strip())
                    except ValueError:
                        invalid_val += 1
                        continue
                    if not math.isfinite(rate) or abs(rate) > 0.25:
                        invalid_val += 1
                        continue
                    if interval_h != 8:
                        non_8h += 1
                    slot_ms = round(calc_ms / EIGHT_HOUR_MS) * EIGHT_HOUR_MS
                    jitter = calc_ms - slot_ms
                    if abs(jitter) > max_jitter_ms:
                        max_jitter_ms = abs(jitter)
                    if jitter < -5_000 or jitter > 60_000:
                        drift_violations += 1
                        continue
                    if slot_ms in by_slot:
                        dup_exact += 1
                        continue
                    by_slot[slot_ms] = (calc_ms, rate, interval_h)

    rates_bps = [v[1] * 1e4 for v in by_slot.values()]
    qa = {
        "dataset": "fundingRate",
        "archive_count": len(months_loaded),
        "first_month": months_loaded[0] if months_loaded else None,
        "last_month": months_loaded[-1] if months_loaded else None,
        "raw_rows": raw_rows,
        "unique_valid_settlements": len(by_slot),
        "duplicate_count": dup_exact,
        "non_8h_interval_count": non_8h,
        "invalid_value_count": invalid_val,
        "drift_violation_count": drift_violations,
        "max_abs_jitter_ms": max_jitter_ms,
        "first_slot_utc": stamp(min(by_slot)) if by_slot else None,
        "last_slot_utc": stamp(max(by_slot)) if by_slot else None,
        "min_rate_bps": float(min(rates_bps)) if rates_bps else None,
        "max_rate_bps": float(max(rates_bps)) if rates_bps else None,
        "pct_positive_all": _mean([1.0 if r > 0 else 0.0 for r in rates_bps]) if rates_bps else None,
        "pct_negative_all": _mean([1.0 if r < 0 else 0.0 for r in rates_bps]) if rates_bps else None,
    }
    return by_slot, qa


# ---------------------------------------------------------------------------
# Causal 8-hour panel builder (zero look-ahead)
# ---------------------------------------------------------------------------

@dataclass
class FundingSlotRow:
    slot_ms: int                    # Canonical 8h settlement S_k (e.g. 00:00, 08:00, 16:00 UTC)
    decision_ms: int                # S_k + 5m (causal decision time)
    exec_bar_open_ms: int           # S_k + 5m (execution bar [S_k + 5m, S_k + 10m))
    split: str                      # "DEV" or "EVAL"
    year: int
    # Strictly settled funding AT S_k (available by S_k + 5m; lagged to S_{k-1} under LAG_15M)
    funding_settled_bps: float | None
    # Strictly FUTURE funding settled at S_{k+1} = S_k + 8h (used ONLY for realized PnL & targets)
    next_funding_bps: float | None
    # Causal pre-decision signal bar [S_k - 5m, S_k) closing at S_k - 1ms (5m cushion before decision)
    sig_spot_close: float | None
    sig_perp_close: float | None
    sig_mark_close: float | None
    sig_premium_bps: float | None
    # Execution bar OPEN at [S_k + 5m, S_k + 10m) — strictly AFTER decision
    exec_spot_open: float | None
    exec_perp_open: float | None
    exec_mark_open: float | None
    # Mark price at S_{k+1} settlement for exact funding cashflow valuation
    next_settle_mark_px: float | None
    # Intraperiod 5m worst Mark HIGH over [S_k + 5m, S_{k+1} + 5m) for short-Perp liquidation check
    intraperiod_mark_high: float | None
    intraperiod_mark_high_source: str
    # Causal features (computed sequentially from past only)
    f_last_bps: float | None = None
    f_lag1_bps: float | None = None
    f_ema3_bps: float | None = None
    f_ema9_bps: float | None = None
    f_ema21_bps: float | None = None
    f_ema3_lag1_bps: float | None = None
    f_ema9_lag1_bps: float | None = None
    f_ema21_lag1_bps: float | None = None
    basis_bps: float | None = None
    basis_ema9_bps: float | None = None
    # Future realized cumulative funding targets (bps) for H in {1, 3, 9, 21}
    target_f_1: float | None = None
    target_f_3: float | None = None
    target_f_9: float | None = None
    target_f_21: float | None = None


def build_causal_8h_panel(
    funding_by_slot: dict[int, tuple[int, float, int]],
    spot_bars: dict[int, Bar5m],
    perp_bars: dict[int, Bar5m],
    mark_bars: dict[int, Bar5m],
    premium_bars: dict[int, Bar5m],
    *,
    start_ms: int = DEV_START_MS,
    end_excl_ms: int = EVAL_END_EXCL_MS,
) -> tuple[list[FundingSlotRow], dict[str, Any]]:
    """Build strictly causal 8-hour panel over [start_ms, end_excl_ms)."""
    slots = list(range(start_ms, end_excl_ms, EIGHT_HOUR_MS))
    rows: list[FundingSlotRow] = []

    ema3: float | None = None
    ema9: float | None = None
    ema21: float | None = None
    b_ema9: float | None = None
    prev_f: float | None = None
    prev_ema3: float | None = None
    prev_ema9: float | None = None
    prev_ema21: float | None = None

    a3 = 2.0 / (3.0 + 1.0)
    a9 = 2.0 / (9.0 + 1.0)
    a21 = 2.0 / (21.0 + 1.0)

    missing_funding = 0
    missing_exec_spot = 0
    missing_exec_perp = 0
    missing_mark_intraperiod = 0

    for slot_ms in slots:
        dec_ms = slot_ms + FIVE_MIN_MS
        sig_bar_open = slot_ms - FIVE_MIN_MS  # [S_k - 5m, S_k) closes at S_k - 1ms
        exec_bar_open = dec_ms                # [S_k + 5m, S_k + 10m) opens at decision time
        next_slot_ms = slot_ms + EIGHT_HOUR_MS

        f_cur_rec = funding_by_slot.get(slot_ms)
        f_cur_bps = f_cur_rec[1] * 1e4 if f_cur_rec is not None else None
        if f_cur_bps is None:
            missing_funding += 1

        f_next_rec = funding_by_slot.get(next_slot_ms)
        f_next_bps = f_next_rec[1] * 1e4 if f_next_rec is not None else None

        sb_sig = spot_bars.get(sig_bar_open)
        pb_sig = perp_bars.get(sig_bar_open)
        mb_sig = mark_bars.get(sig_bar_open)
        pr_sig = premium_bars.get(sig_bar_open)

        sb_ex = spot_bars.get(exec_bar_open)
        pb_ex = perp_bars.get(exec_bar_open)
        mb_ex = mark_bars.get(exec_bar_open)
        if sb_ex is None:
            missing_exec_spot += 1
        if pb_ex is None:
            missing_exec_perp += 1

        # Next settlement mark price: bar closing at S_{k+1} - 1ms or opening at S_{k+1}
        mb_next = mark_bars.get(next_slot_ms - FIVE_MIN_MS) or perp_bars.get(next_slot_ms - FIVE_MIN_MS)
        next_settle_mark = mb_next.close_px if mb_next is not None else (pb_ex.open_px if pb_ex else None)

        # Intraperiod 5m Mark HIGH across [S_k + 5m, S_{k+1} + 5m) for exact liquidation audit
        max_h: float | None = None
        h_src = "mark"
        t_cur = exec_bar_open
        t_end = next_slot_ms + FIVE_MIN_MS
        while t_cur < t_end:
            mb = mark_bars.get(t_cur)
            if mb is not None:
                if max_h is None or mb.high_px > max_h:
                    max_h = mb.high_px
            else:
                pb = perp_bars.get(t_cur)
                if pb is not None:
                    h_src = "perp_fallback"
                    if max_h is None or pb.high_px > max_h:
                        max_h = pb.high_px
            t_cur += FIVE_MIN_MS
        if max_h is None:
            missing_mark_intraperiod += 1

        basis_bps = None
        if sb_sig is not None and pb_sig is not None and sb_sig.close_px > 0:
            basis_bps = (pb_sig.close_px - sb_sig.close_px) / sb_sig.close_px * 1e4
            b_ema9 = basis_bps if b_ema9 is None else (a9 * basis_bps + (1.0 - a9) * b_ema9)

        # Capture lagged-1 funding state (for LAG_15M sensitivity where S_k funding is not yet used)
        lag1_f = prev_f
        lag1_ema3 = prev_ema3
        lag1_ema9 = prev_ema9
        lag1_ema21 = prev_ema21

        # Update causal EMAs using strictly settled F_k (at S_k <= t_k - 5m)
        if f_cur_bps is not None:
            ema3 = f_cur_bps if ema3 is None else (a3 * f_cur_bps + (1.0 - a3) * ema3)
            ema9 = f_cur_bps if ema9 is None else (a9 * f_cur_bps + (1.0 - a9) * ema9)
            ema21 = f_cur_bps if ema21 is None else (a21 * f_cur_bps + (1.0 - a21) * ema21)
            prev_f = f_cur_bps
            prev_ema3 = ema3
            prev_ema9 = ema9
            prev_ema21 = ema21

        split = "DEV" if slot_ms < EVAL_START_MS else "EVAL"
        year = datetime.fromtimestamp(slot_ms / 1000.0, tz=timezone.utc).year

        rows.append(
            FundingSlotRow(
                slot_ms=slot_ms,
                decision_ms=dec_ms,
                exec_bar_open_ms=exec_bar_open,
                split=split,
                year=year,
                funding_settled_bps=f_cur_bps,
                next_funding_bps=f_next_bps,
                sig_spot_close=sb_sig.close_px if sb_sig else None,
                sig_perp_close=pb_sig.close_px if pb_sig else None,
                sig_mark_close=mb_sig.close_px if mb_sig else None,
                sig_premium_bps=(pr_sig.close_px * 1e4) if pr_sig else None,
                exec_spot_open=sb_ex.open_px if sb_ex else None,
                exec_perp_open=pb_ex.open_px if pb_ex else None,
                exec_mark_open=mb_ex.open_px if mb_ex else None,
                next_settle_mark_px=next_settle_mark,
                intraperiod_mark_high=max_h,
                intraperiod_mark_high_source=h_src,
                f_last_bps=f_cur_bps,
                f_lag1_bps=lag1_f,
                f_ema3_bps=ema3,
                f_ema9_bps=ema9,
                f_ema21_bps=ema21,
                f_ema3_lag1_bps=lag1_ema3,
                f_ema9_lag1_bps=lag1_ema9,
                f_ema21_lag1_bps=lag1_ema21,
                basis_bps=basis_bps,
                basis_ema9_bps=b_ema9,
            )
        )

    # Populate strictly future cumulative funding targets (H=1,3,9,21 settlements ahead)
    n = len(rows)
    for i in range(n):
        for H, attr in ((1, "target_f_1"), (3, "target_f_3"), (9, "target_f_9"), (21, "target_f_21")):
            if i + H < n:
                vals = [rows[i + j].funding_settled_bps for j in range(1, H + 1)]
                if all(v is not None for v in vals):
                    setattr(rows[i], attr, float(sum(vals)))

    summary = {
        "total_8h_slots": n,
        "dev_slots": sum(1 for r in rows if r.split == "DEV"),
        "eval_slots": sum(1 for r in rows if r.split == "EVAL"),
        "missing_funding_slots": missing_funding,
        "missing_exec_spot_slots": missing_exec_spot,
        "missing_exec_perp_slots": missing_exec_perp,
        "missing_intraperiod_mark_slots": missing_mark_intraperiod,
        "eligible_exec_slots_dev": sum(
            1 for r in rows if r.split == "DEV" and r.exec_spot_open is not None and r.exec_perp_open is not None and r.next_funding_bps is not None
        ),
        "eligible_exec_slots_eval": sum(
            1 for r in rows if r.split == "EVAL" and r.exec_spot_open is not None and r.exec_perp_open is not None and r.next_funding_bps is not None
        ),
    }
    return rows, summary


# ---------------------------------------------------------------------------
# Pure-Python statistical helpers (Newey-West HAC & stationary block bootstrap)
# ---------------------------------------------------------------------------

def _mean(xs: Sequence[float]) -> float:
    return (sum(xs) / len(xs)) if xs else 0.0


def _std(xs: Sequence[float], ddof: int = 1) -> float:
    n = len(xs)
    if n <= ddof:
        return 0.0
    mu = sum(xs) / n
    var = sum((x - mu) ** 2 for x in xs) / (n - ddof)
    return math.sqrt(max(var, 0.0))


def _quantile(xs: Sequence[float], q: float) -> float:
    if not xs:
        return float("nan")
    s = sorted(xs)
    pos = q * (len(s) - 1)
    lo = int(math.floor(pos))
    hi = min(len(s) - 1, lo + 1)
    frac = pos - lo
    return s[lo] * (1.0 - frac) + s[hi] * frac


def _corrcoef(xs: Sequence[float], ys: Sequence[float]) -> float:
    n = len(xs)
    if n < 2:
        return 0.0
    mx = sum(xs) / n
    my = sum(ys) / n
    num = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    dx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    dy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if dx <= 1e-12 or dy <= 1e-12:
        return 0.0
    return num / (dx * dy)


def _rankdata(xs: Sequence[float]) -> list[float]:
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    for r, idx in enumerate(order):
        ranks[idx] = float(r)
    return ranks


def newey_west_tstat(x: Sequence[float], max_lag: int) -> tuple[float, float, float]:
    """Return (mean, hac_se, t_stat) with Bartlett kernel up to max_lag."""
    arr = [float(v) for v in x if math.isfinite(v)]
    n = len(arr)
    if n < 5:
        return float("nan"), float("nan"), float("nan")
    mu = sum(arr) / n
    d = [v - mu for v in arr]
    gamma0 = sum(v * v for v in d) / n
    lrv = gamma0
    L = min(max_lag, n - 1)
    for lag in range(1, L + 1):
        w = 1.0 - lag / (L + 1.0)
        gam = sum(d[i] * d[i - lag] for i in range(lag, n)) / n
        lrv += 2.0 * w * gam
    lrv = max(lrv, 1e-18)
    se = math.sqrt(lrv / n)
    t_stat = mu / se if se > 0 else 0.0
    return mu, se, t_stat


def normal_two_sided_p(t_stat: float) -> float:
    if not math.isfinite(t_stat):
        return float("nan")
    return float(math.erfc(abs(t_stat) / math.sqrt(2.0)))


def block_bootstrap_ci(
    returns_8h: Sequence[float],
    *,
    block_size: int = 21,
    n_boot: int = 1000,
    seed: int = 20261210,
    rf_annual: float = 0.0,
) -> dict[str, Any]:
    """Deterministic circular block bootstrap 95% CI for annualized return and Sharpe."""
    arr = [float(v) for v in returns_8h]
    n = len(arr)
    if n < block_size:
        return {"ann_ret_ci95": [None, None], "sharpe_ci95": [None, None]}
    rng = random.Random(seed)
    n_blocks = int(math.ceil(n / block_size))
    rf_slot = rf_annual / SLOTS_PER_YEAR
    # Precompute block sums & sum-of-squares for O(n_blocks) per bootstrap draw!
    ext = arr + arr[:block_size]
    b_sum = [0.0] * n
    b_sq = [0.0] * n
    cur_s = sum(ext[:block_size])
    cur_q = sum(v * v for v in ext[:block_size])
    for i in range(n):
        b_sum[i] = cur_s
        b_sq[i] = cur_q
        cur_s += ext[i + block_size] - ext[i]
        cur_q += ext[i + block_size] ** 2 - ext[i] ** 2

    ann_rets: list[float] = []
    sharpes: list[float] = []
    m_eff = n_blocks * block_size
    sqrt_yr = math.sqrt(SLOTS_PER_YEAR)
    for _ in range(n_boot):
        s = 0.0
        q = 0.0
        for _b in range(n_blocks):
            st = rng.randrange(n)
            s += b_sum[st]
            q += b_sq[st]
        mean_r = s / m_eff
        var_r = max((q - m_eff * mean_r * mean_r) / max(m_eff - 1, 1), 0.0)
        std_r = math.sqrt(var_r)
        ann_rets.append(mean_r * SLOTS_PER_YEAR)
        sharpes.append(((mean_r - rf_slot) / std_r * sqrt_yr) if std_r > 1e-12 else 0.0)

    return {
        "ann_ret_ci95": [_quantile(ann_rets, 0.025), _quantile(ann_rets, 0.975)],
        "sharpe_ci95": [_quantile(sharpes, 0.025), _quantile(sharpes, 0.975)],
    }


def block_bootstrap_diff_ci(
    ret_a: Sequence[float],
    ret_b: Sequence[float],
    *,
    block_size: int = 21,
    n_boot: int = 1000,
    seed: int = 20261211,
) -> dict[str, Any]:
    """Paired circular block-bootstrap 95% CI for (ret_a - ret_b) annualized return & Sharpe diff."""
    n = min(len(ret_a), len(ret_b))
    if n < block_size:
        return {"ann_diff_ci95": [None, None], "sharpe_diff_ci95": [None, None]}
    a = [float(ret_a[i]) for i in range(n)]
    b = [float(ret_b[i]) for i in range(n)]
    rng = random.Random(seed)
    n_blocks = int(math.ceil(n / block_size))
    ext_a = a + a[:block_size]
    ext_b = b + b[:block_size]

    asum, asq, bsum, bsq = [0.0] * n, [0.0] * n, [0.0] * n, [0.0] * n
    ca = sum(ext_a[:block_size])
    ca2 = sum(v * v for v in ext_a[:block_size])
    cb = sum(ext_b[:block_size])
    cb2 = sum(v * v for v in ext_b[:block_size])
    for i in range(n):
        asum[i], asq[i], bsum[i], bsq[i] = ca, ca2, cb, cb2
        ca += ext_a[i + block_size] - ext_a[i]
        ca2 += ext_a[i + block_size] ** 2 - ext_a[i] ** 2
        cb += ext_b[i + block_size] - ext_b[i]
        cb2 += ext_b[i + block_size] ** 2 - ext_b[i] ** 2

    ann_d: list[float] = []
    sh_d: list[float] = []
    m_eff = n_blocks * block_size
    sqrt_yr = math.sqrt(SLOTS_PER_YEAR)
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
        std_a, std_b = math.sqrt(va), math.sqrt(vb)
        ann_d.append((ma - mb) * SLOTS_PER_YEAR)
        sha = (ma / std_a * sqrt_yr) if std_a > 1e-12 else 0.0
        shb = (mb / std_b * sqrt_yr) if std_b > 1e-12 else 0.0
        sh_d.append(sha - shb)

    return {
        "ann_diff_ci95": [_quantile(ann_d, 0.025), _quantile(ann_d, 0.975)],
        "sharpe_diff_ci95": [_quantile(sh_d, 0.025), _quantile(sh_d, 0.975)],
    }


# ---------------------------------------------------------------------------
# Phase 2/3 — Predictive Carry Model Fitting (DEV only) & EVAL Assessment
# ---------------------------------------------------------------------------

def fit_and_evaluate_funding_predictors(
    rows: Sequence[FundingSlotRow],
    *,
    use_lag1_funding: bool = False,
) -> tuple[dict[str, Any], dict[int, tuple[float, list[float], list[str]]]]:
    """Fit linear predictors strictly on DEV (2020-2023), evaluate frozen on EVAL (2024-2026).

    Returns:
      report: detailed OOS R^2, correlation, rank IC, DM HAC t-stat across H in {1, 3, 9, 21}.
      fitted_composite_models: H -> (intercept, coefs, feature_names) for M_FUNDING_PLUS_BASIS.
    """
    if use_lag1_funding:
        f_specs = {
            "M_AR1": ["f_lag1_bps"],
            "M_FUNDING_EMA": ["f_ema3_lag1_bps", "f_ema9_lag1_bps", "f_ema21_lag1_bps"],
            "M_FUNDING_PLUS_BASIS": [
                "f_ema3_lag1_bps",
                "f_ema9_lag1_bps",
                "f_ema21_lag1_bps",
                "basis_bps",
                "basis_ema9_bps",
            ],
        }
        persist_attr = "f_lag1_bps"
    else:
        f_specs = {
            "M_AR1": ["f_last_bps"],
            "M_FUNDING_EMA": ["f_ema3_bps", "f_ema9_bps", "f_ema21_bps"],
            "M_FUNDING_PLUS_BASIS": [
                "f_ema3_bps",
                "f_ema9_bps",
                "f_ema21_bps",
                "basis_bps",
                "basis_ema9_bps",
            ],
        }
        persist_attr = "f_last_bps"

    results: dict[str, Any] = {}
    fitted_composite: dict[int, tuple[float, list[float], list[str]]] = {}

    for H in (1, 3, 9, 21):
        t_attr = f"target_f_{H}"
        # Use matched rows where ALL candidate features + target are valid
        all_cols = f_specs["M_FUNDING_PLUS_BASIS"] + [persist_attr]

        def _extract(split_name: str):
            sub = [
                r for r in rows
                if r.split == split_name
                and getattr(r, t_attr) is not None
                and all(getattr(r, c) is not None for c in all_cols)
            ]
            return sub

        dev_rows = _extract("DEV")
        eval_rows = _extract("EVAL")
        y_dev = [float(getattr(r, t_attr)) for r in dev_rows]
        y_eval = [float(getattr(r, t_attr)) for r in eval_rows]
        dev_mean = _mean(y_dev)
        persist_eval = [H * float(getattr(r, persist_attr)) for r in eval_rows]

        se_mean_vec = [(y - dev_mean) ** 2 for y in y_eval]
        sse_mean = sum(se_mean_vec)
        sse_zero = sum(y * y for y in y_eval)
        se_persist_vec = [(y - p) ** 2 for y, p in zip(y_eval, persist_eval)]

        h_out: dict[str, Any] = {
            "horizon_slots": H,
            "horizon_hours": H * 8,
            "n_dev": len(dev_rows),
            "n_eval": len(eval_rows),
            "dev_mean_target_bps": dev_mean,
            "eval_mean_target_bps": _mean(y_eval),
            "eval_std_target_bps": _std(y_eval, ddof=1),
            "models": {},
        }

        for m_name, cols in f_specs.items():
            X_dev = [[float(getattr(r, c)) for c in cols] for r in dev_rows]
            X_eval = [[float(getattr(r, c)) for c in cols] for r in eval_rows]
            beta = _fit_ols_deterministic(X_dev, y_dev, ridge_alpha=1e-8)
            intercept, coefs = float(beta[0]), [float(w) for w in beta[1:]]
            yhat_eval = [intercept + sum(w * x for w, x in zip(coefs, row_x)) for row_x in X_eval]

            se_m = [(y - yh) ** 2 for y, yh in zip(y_eval, yhat_eval)]
            sse_m = sum(se_m)
            r2_vs_dev_mean = 1.0 - sse_m / sse_mean if sse_mean > 0 else float("nan")
            r2_vs_zero = 1.0 - sse_m / sse_zero if sse_zero > 0 else float("nan")
            corr = _corrcoef(yhat_eval, y_eval)
            rank_ic = _corrcoef(_rankdata(yhat_eval), _rankdata(y_eval))
            sign_acc = _mean([
                1.0 if ((yh > 0 and y > 0) or (yh < 0 and y < 0) or (yh == 0 and y == 0)) else 0.0
                for yh, y in zip(yhat_eval, y_eval)
            ])
            mae = _mean([abs(y - yh) for y, yh in zip(y_eval, yhat_eval)])
            rmse = math.sqrt(_mean(se_m))

            # DM test vs DEV constant mean (positive diff means model beats constant mean)
            dm_mean_mu, _, dm_mean_t = newey_west_tstat(
                [a - b for a, b in zip(se_mean_vec, se_m)], max_lag=max(H, 3)
            )
            # DM test vs naive persistence H * f_last
            dm_per_mu, _, dm_per_t = newey_west_tstat(
                [a - b for a, b in zip(se_persist_vec, se_m)], max_lag=max(H, 3)
            )

            h_out["models"][m_name] = {
                "features": cols,
                "dev_intercept": float(intercept),
                "dev_coefs": {c: float(w) for c, w in zip(cols, coefs)},
                "oos_r2_vs_dev_mean": r2_vs_dev_mean,
                "oos_r2_vs_zero": r2_vs_zero,
                "pearson_corr": corr,
                "spearman_rank_ic": rank_ic,
                "sign_accuracy": sign_acc,
                "mae_bps": mae,
                "rmse_bps": rmse,
                "dm_vs_dev_mean_tstat": dm_mean_t,
                "dm_vs_dev_mean_pval": normal_two_sided_p(dm_mean_t),
                "dm_vs_naive_persist_tstat": dm_per_t,
                "dm_vs_naive_persist_pval": normal_two_sided_p(dm_per_t),
            }
            if m_name == "M_FUNDING_PLUS_BASIS":
                fitted_composite[H] = (float(intercept), [float(w) for w in coefs], list(cols))

        results[f"H{H}_{H*8}h"] = h_out

    return results, fitted_composite


# ---------------------------------------------------------------------------
# Phase 3 — Portfolio-Level Cash-and-Carry Simulation Engine
# ---------------------------------------------------------------------------

def _predict_linear(row: FundingSlotRow, model: tuple[float, list[float], list[str]]) -> float | None:
    intercept, coefs, cols = model
    acc = intercept
    for w, c in zip(coefs, cols):
        v = getattr(row, c)
        if v is None or not math.isfinite(v):
            return None
        acc += w * v
    return acc


def simulate_carry_policy(
    rows: Sequence[FundingSlotRow],
    *,
    policy_name: str,
    fee: FeeScenario,
    initial_capital: float = 100_000.0,
    margin_target: float = PRIMARY_MARGIN_RATIO,
    rebalance_low: float = REBALANCE_LOW_MARGIN,
    rebalance_high: float = REBALANCE_HIGH_MARGIN,
    mmr: float = MAINTENANCE_MARGIN_RATE,
    rf_annual: float = DEFAULT_RF_ANNUAL,
    idle_cash_annual: float = 0.0,
    funding_scale: float = 1.0,
    use_lag1_funding: bool = False,
    composite_model_21: tuple[float, list[float], list[str]] | None = None,
) -> dict[str, Any]:
    """Simulate exact separate-wallet Spot+Perp funding carry over `rows`.

    All state transitions occur strictly at decision time `t_k = S_k + 5m`, executing on the
    NEXT 5m bar open `[S_k + 5m, S_k + 10m)` with explicit Spot+Perp fees and half-spreads.
    """
    cash_usdt = float(initial_capital)
    q_spot = 0.0             # BTC held in Spot wallet
    spot_avg_entry = 0.0
    q_perp = 0.0             # Short BTC quantity in USD-M Perp wallet (q_perp == q_spot when open)
    perp_entry_px = 0.0
    perp_margin = 0.0        # USDT collateral in USD-M wallet
    in_position = False
    slots_held = 0

    # Accounting accumulators
    gross_funding_usdt = 0.0
    funding_received_usdt = 0.0
    funding_paid_usdt = 0.0
    total_fees_usdt = 0.0
    total_slippage_usdt = 0.0
    liquidation_penalty_usdt = 0.0
    rebalance_count = 0
    rebalance_notional_usdt = 0.0
    trade_entries = 0
    trade_exits = 0
    margin_failures = 0
    min_margin_ratio_seen = float("inf")
    skipped_missing_exec = 0
    total_turnover_notional_usdt = 0.0
    active_slots = 0

    # Equity curve & per-slot returns
    equity_curve: list[float] = [float(initial_capital)]
    slot_returns: list[float] = []
    slot_years: list[int] = []
    slot_funding_signs: list[int] = []
    slot_active_flags: list[int] = []
    trade_pnls: list[float] = []
    trade_start_equity = float(initial_capital)

    rt_bps = fee.round_trip_total_bps
    f_ema3_attr = "f_ema3_lag1_bps" if use_lag1_funding else "f_ema3_bps"
    f_ema9_attr = "f_ema9_lag1_bps" if use_lag1_funding else "f_ema9_bps"

    # Pre-registered policy thresholds (deterministic economic formulas — ZERO EVAL tuning)
    b2_enter_bps = max(1.0, rt_bps / 21.0)
    b2_exit_bps = 0.0

    def _mtm_equity(spot_px: float, perp_px: float) -> float:
        if not in_position:
            return cash_usdt
        spot_val = q_spot * spot_px
        perp_upnl = q_perp * (perp_entry_px - perp_px)
        return cash_usdt + spot_val + perp_margin + perp_upnl

    def _open_position(spot_px: float, perp_px: float) -> None:
        nonlocal cash_usdt, q_spot, spot_avg_entry, q_perp, perp_entry_px, perp_margin
        nonlocal in_position, slots_held, total_fees_usdt, total_slippage_usdt
        nonlocal trade_entries, total_turnover_notional_usdt, trade_start_equity

        equity_before = cash_usdt
        if equity_before <= 100.0:
            return
        trade_start_equity = equity_before
        # Exact qty so Spot cost + Perp margin + entry fees/slippage == equity_before (zero cash overdraft)
        unit_cost = (
            spot_px * (1.0 + (fee.spot_fee_bps + fee.spot_slip_bps) / 1e4)
            + perp_px * (margin_target + (fee.perp_fee_bps + fee.perp_slip_bps) / 1e4)
        )
        qty = equity_before / unit_cost

        spot_notional = qty * spot_px
        perp_notional = qty * perp_px

        spot_fee = spot_notional * (fee.spot_fee_bps / 1e4)
        perp_fee = perp_notional * (fee.perp_fee_bps / 1e4)
        spot_slip = spot_notional * (fee.spot_slip_bps / 1e4)
        perp_slip = perp_notional * (fee.perp_slip_bps / 1e4)

        total_fees_usdt += spot_fee + perp_fee
        total_slippage_usdt += spot_slip + perp_slip
        total_turnover_notional_usdt += spot_notional + perp_notional

        margin_alloc = perp_notional * margin_target
        cash_needed = spot_notional + margin_alloc + spot_fee + perp_fee + spot_slip + perp_slip
        cash_usdt -= cash_needed

        q_spot = qty
        spot_avg_entry = spot_px
        q_perp = qty
        perp_entry_px = perp_px
        perp_margin = margin_alloc
        in_position = True
        slots_held = 0
        trade_entries += 1

    def _close_position(spot_px: float, perp_px: float, *, forced_liq: bool = False) -> None:
        nonlocal cash_usdt, q_spot, spot_avg_entry, q_perp, perp_entry_px, perp_margin
        nonlocal in_position, slots_held, total_fees_usdt, total_slippage_usdt
        nonlocal liquidation_penalty_usdt, trade_exits, total_turnover_notional_usdt

        if not in_position:
            return
        spot_notional = q_spot * spot_px
        perp_notional = q_perp * perp_px

        if forced_liq:
            liq_pen = perp_notional * (LIQUIDATION_FEE_BPS / 1e4)
            spot_fee = spot_notional * (FEE_SCENARIOS["RETAIL_TAKER"].spot_fee_bps / 1e4)
            spot_slip = spot_notional * (EMERGENCY_SPOT_SLIP_BPS / 1e4)
            perp_fee = 0.0
            perp_slip = 0.0
            liquidation_penalty_usdt += liq_pen
        else:
            liq_pen = 0.0
            spot_fee = spot_notional * (fee.spot_fee_bps / 1e4)
            perp_fee = perp_notional * (fee.perp_fee_bps / 1e4)
            spot_slip = spot_notional * (fee.spot_slip_bps / 1e4)
            perp_slip = perp_notional * (fee.perp_slip_bps / 1e4)

        total_fees_usdt += spot_fee + perp_fee
        total_slippage_usdt += spot_slip + perp_slip
        total_turnover_notional_usdt += spot_notional + perp_notional

        perp_pnl = q_perp * (perp_entry_px - perp_px)
        perp_remaining = max(0.0, perp_margin + perp_pnl - perp_fee - perp_slip - liq_pen)
        spot_proceeds = spot_notional - spot_fee - spot_slip
        cash_usdt += spot_proceeds + perp_remaining

        q_spot = 0.0
        spot_avg_entry = 0.0
        q_perp = 0.0
        perp_entry_px = 0.0
        perp_margin = 0.0
        in_position = False
        slots_held = 0
        trade_exits += 1
        trade_pnls.append(cash_usdt - trade_start_equity)

    def _rebalance_margin(spot_px: float, perp_px: float) -> None:
        nonlocal cash_usdt, q_spot, q_perp, perp_entry_px, perp_margin
        nonlocal total_fees_usdt, total_slippage_usdt, rebalance_count
        nonlocal rebalance_notional_usdt, total_turnover_notional_usdt

        if not in_position or q_perp <= 0:
            return
        # Realize current Perp uPnL into margin, compute total portfolio equity, resize to exact margin_target
        perp_upnl = q_perp * (perp_entry_px - perp_px)
        perp_eq = perp_margin + perp_upnl
        total_eq = cash_usdt + q_spot * spot_px + perp_eq
        if total_eq <= 100.0:
            _close_position(spot_px, perp_px, forced_liq=False)
            return

        target_notional = total_eq / (1.0 + margin_target)
        target_q = target_notional / spot_px
        dq = abs(target_q - q_spot)
        if dq * spot_px < 50.0:
            # Transfer cash internally without trading if qty change is tiny
            perp_margin = perp_eq
            perp_entry_px = perp_px
            return

        d_spot_notional = dq * spot_px
        d_perp_notional = dq * perp_px
        f_cost = d_spot_notional * (fee.spot_fee_bps / 1e4) + d_perp_notional * (fee.perp_fee_bps / 1e4)
        s_cost = d_spot_notional * (fee.spot_slip_bps / 1e4) + d_perp_notional * (fee.perp_slip_bps / 1e4)
        total_fees_usdt += f_cost
        total_slippage_usdt += s_cost
        rebalance_notional_usdt += d_spot_notional + d_perp_notional
        total_turnover_notional_usdt += d_spot_notional + d_perp_notional
        rebalance_count += 1

        # Recompute post-cost balanced allocation with exact dollar conservation
        net_eq = total_eq - f_cost - s_cost
        new_q = net_eq / (spot_px + perp_px * margin_target)
        q_spot = new_q
        q_perp = new_q
        perp_entry_px = perp_px
        perp_margin = new_q * perp_px * margin_target
        cash_usdt = max(0.0, net_eq - new_q * spot_px - perp_margin)

    # --- Special contextual benchmark: B3_DIRECTIONAL_BTC_MATCHED ---
    if policy_name == "B3_DIRECTIONAL_BTC_MATCHED":
        # Hold 1/(1+margin_target) in Spot BTC and margin_target/(1+margin_target) in USDT cash
        btc_qty = 0.0
        cash_part = float(initial_capital)
        entered = False
        prev_eq = float(initial_capital)
        for idx, r in enumerate(rows):
            if r.exec_spot_open is None:
                slot_returns.append(0.0)
                slot_years.append(r.year)
                slot_funding_signs.append(1 if (r.next_funding_bps or 0.0) >= 0 else -1)
                slot_active_flags.append(1 if entered else 0)
                equity_curve.append(prev_eq)
                continue
            if not entered:
                alloc = cash_part / (1.0 + margin_target)
                f_c = alloc * (fee.spot_fee_bps / 1e4)
                s_c = alloc * (fee.spot_slip_bps / 1e4)
                total_fees_usdt += f_c
                total_slippage_usdt += s_c
                total_turnover_notional_usdt += alloc
                btc_qty = (alloc - f_c - s_c) / r.exec_spot_open
                cash_part -= alloc
                entered = True
                trade_entries = 1
            next_spot = rows[idx + 1].exec_spot_open if (idx + 1 < len(rows) and rows[idx + 1].exec_spot_open) else r.exec_spot_open
            cur_eq = cash_part + btc_qty * next_spot
            ret = (cur_eq - prev_eq) / prev_eq if prev_eq > 0 else 0.0
            slot_returns.append(ret)
            slot_years.append(r.year)
            slot_funding_signs.append(1 if (r.next_funding_bps or 0.0) >= 0 else -1)
            slot_active_flags.append(1)
            equity_curve.append(cur_eq)
            prev_eq = cur_eq
            active_slots += 1
        return _summarize_simulation(
            policy_name=policy_name,
            fee=fee,
            initial_capital=initial_capital,
            margin_target=margin_target,
            rf_annual=rf_annual,
            equity_curve=equity_curve,
            slot_returns=slot_returns,
            slot_years=slot_years,
            slot_funding_signs=slot_funding_signs,
            slot_active_flags=slot_active_flags,
            gross_funding_usdt=0.0,
            funding_received_usdt=0.0,
            funding_paid_usdt=0.0,
            total_fees_usdt=total_fees_usdt,
            total_slippage_usdt=total_slippage_usdt,
            liquidation_penalty_usdt=0.0,
            trade_entries=trade_entries,
            trade_exits=0,
            rebalance_count=0,
            rebalance_notional_usdt=0.0,
            total_turnover_notional_usdt=total_turnover_notional_usdt,
            margin_failures=0,
            min_margin_ratio_seen=1.0,
            skipped_missing_exec=0,
            trade_pnls=[],
        )

    # --- Main Cash-and-Carry Simulation Loop ---
    prev_eq = float(initial_capital)
    n_rows = len(rows)
    for idx, r in enumerate(rows):
        can_exec = (r.exec_spot_open is not None) and (r.exec_perp_open is not None)
        if not can_exec:
            skipped_missing_exec += 1

        # 1. Decision at t_k = S_k + 5m using strictly causal features <= S_k
        want_open = False
        if policy_name == "B0_CASH":
            want_open = False
        elif policy_name == "B1_UNCONDITIONAL_CARRY":
            want_open = True
        elif policy_name == "B2_SIMPLE_FUNDING_THRESHOLD":
            f9 = getattr(r, f_ema9_attr)
            if f9 is not None:
                if not in_position:
                    want_open = f9 >= b2_enter_bps
                else:
                    want_open = f9 > b2_exit_bps
            else:
                want_open = in_position
        elif policy_name == "F1_CARRY_REGIME_BASIS":
            assert composite_model_21 is not None
            pred_21 = _predict_linear(r, composite_model_21)
            f3 = getattr(r, f_ema3_attr)
            f9 = getattr(r, f_ema9_attr)
            basis = r.basis_bps
            if pred_21 is not None and f3 is not None and f9 is not None and basis is not None:
                exp_7d_edge_bps = pred_21 + 0.5 * basis
                if not in_position:
                    want_open = (exp_7d_edge_bps >= 1.5 * rt_bps) and (f3 > 0.0)
                else:
                    # Hysteresis + 48h (6-slot) min hold to prevent churn
                    if slots_held < 6:
                        want_open = True
                    else:
                        want_open = not (pred_21 < 0.0 and f9 < 0.25)
            else:
                want_open = in_position
        else:
            raise ValueError(f"Unknown policy_name: {policy_name}")

        # 2. Execute entry/exit strictly at [S_k + 5m, S_k + 10m) OPEN
        if can_exec:
            assert r.exec_spot_open is not None and r.exec_perp_open is not None
            if want_open and not in_position:
                _open_position(r.exec_spot_open, r.exec_perp_open)
            elif (not want_open) and in_position:
                _close_position(r.exec_spot_open, r.exec_perp_open, forced_liq=False)

        # 3. Hold across [t_k, t_{k+1}): check 5m Mark HIGH liquidation, settle F_{k+1}, check rebalance
        if in_position:
            active_slots += 1
            slots_held += 1
            # 3a. Exact 5m Mark-Price intrabar liquidation check
            if r.intraperiod_mark_high is not None and r.intraperiod_mark_high > 0:
                worst_perp_eq = perp_margin + q_perp * (perp_entry_px - r.intraperiod_mark_high)
                worst_mr = worst_perp_eq / (q_perp * r.intraperiod_mark_high)
                if worst_mr < min_margin_ratio_seen:
                    min_margin_ratio_seen = worst_mr
                if worst_mr <= mmr:
                    margin_failures += 1
                    _close_position(r.intraperiod_mark_high, r.intraperiod_mark_high, forced_liq=True)

            # 3b. If survived to S_{k+1}, settle strictly future funding F_{k+1}
            if in_position and r.next_funding_bps is not None and r.next_settle_mark_px is not None:
                f_rate = (r.next_funding_bps * funding_scale) / 1e4
                # Short Perp receives +Q * P_mark * f_rate when f_rate > 0; pays when f_rate < 0
                cf = q_perp * r.next_settle_mark_px * f_rate
                perp_margin += cf
                gross_funding_usdt += cf
                if cf >= 0:
                    funding_received_usdt += cf
                else:
                    funding_paid_usdt += cf  # negative value

            # 3c. End-of-slot MTM & margin rebalance check at t_{k+1}
            next_row = rows[idx + 1] if (idx + 1 < n_rows) else None
            mtm_spot = (next_row.exec_spot_open if (next_row and next_row.exec_spot_open) else r.exec_spot_open)
            mtm_perp = (next_row.exec_perp_open if (next_row and next_row.exec_perp_open) else r.exec_perp_open)
            if in_position and mtm_spot is not None and mtm_perp is not None:
                perp_eq = perp_margin + q_perp * (perp_entry_px - mtm_perp)
                cur_mr = perp_eq / (q_perp * mtm_perp)
                if cur_mr < min_margin_ratio_seen:
                    min_margin_ratio_seen = cur_mr
                if cur_mr < rebalance_low or cur_mr > rebalance_high:
                    _rebalance_margin(mtm_spot, mtm_perp)
            cur_eq = _mtm_equity(mtm_spot or spot_avg_entry, mtm_perp or perp_entry_px)
        else:
            if idle_cash_annual > 0.0:
                cash_usdt *= (1.0 + idle_cash_annual / SLOTS_PER_YEAR)
            cur_eq = cash_usdt

        ret = (cur_eq - prev_eq) / prev_eq if prev_eq > 0 else 0.0
        slot_returns.append(ret)
        slot_years.append(r.year)
        slot_funding_signs.append(1 if (r.next_funding_bps or 0.0) >= 0 else -1)
        slot_active_flags.append(1 if in_position else 0)
        equity_curve.append(cur_eq)
        prev_eq = cur_eq

    # Close any open position cleanly at final slot for realized trade accounting?
    # Note: Keep MTM end equity (avoid forcing an artificial exit fee on B1_UNCONDITIONAL if still held,
    # OR report both MTM and liquidation-to-cash net equity explicitly!)
    final_spot = next((r.exec_spot_open for r in reversed(rows) if r.exec_spot_open is not None), None)
    final_perp = next((r.exec_perp_open for r in reversed(rows) if r.exec_perp_open is not None), None)
    exit_cost_if_closed = 0.0
    if in_position and final_spot is not None and final_perp is not None:
        exit_cost_if_closed = q_spot * final_spot * ((fee.spot_fee_bps + fee.spot_slip_bps) / 1e4) + q_perp * final_perp * ((fee.perp_fee_bps + fee.perp_slip_bps) / 1e4)

    summary = _summarize_simulation(
        policy_name=policy_name,
        fee=fee,
        initial_capital=initial_capital,
        margin_target=margin_target,
        rf_annual=rf_annual,
        equity_curve=equity_curve,
        slot_returns=slot_returns,
        slot_years=slot_years,
        slot_funding_signs=slot_funding_signs,
        slot_active_flags=slot_active_flags,
        gross_funding_usdt=gross_funding_usdt,
        funding_received_usdt=funding_received_usdt,
        funding_paid_usdt=funding_paid_usdt,
        total_fees_usdt=total_fees_usdt,
        total_slippage_usdt=total_slippage_usdt,
        liquidation_penalty_usdt=liquidation_penalty_usdt,
        trade_entries=trade_entries,
        trade_exits=trade_exits,
        rebalance_count=rebalance_count,
        rebalance_notional_usdt=rebalance_notional_usdt,
        total_turnover_notional_usdt=total_turnover_notional_usdt,
        margin_failures=margin_failures,
        min_margin_ratio_seen=(min_margin_ratio_seen if math.isfinite(min_margin_ratio_seen) else None),
        skipped_missing_exec=skipped_missing_exec,
        trade_pnls=trade_pnls,
    )
    summary["open_position_exit_cost_if_unwound_usdt"] = float(exit_cost_if_closed)
    summary["net_pnl_after_final_unwind_usdt"] = float(equity_curve[-1] - initial_capital - exit_cost_if_closed)
    return summary


def _summarize_simulation(
    *,
    policy_name: str,
    fee: FeeScenario,
    initial_capital: float,
    margin_target: float,
    rf_annual: float,
    equity_curve: list[float],
    slot_returns: list[float],
    slot_years: list[int],
    slot_funding_signs: list[int],
    slot_active_flags: list[int],
    gross_funding_usdt: float,
    funding_received_usdt: float,
    funding_paid_usdt: float,
    total_fees_usdt: float,
    total_slippage_usdt: float,
    liquidation_penalty_usdt: float,
    trade_entries: int,
    trade_exits: int,
    rebalance_count: int,
    rebalance_notional_usdt: float,
    total_turnover_notional_usdt: float,
    margin_failures: int,
    min_margin_ratio_seen: float | None,
    skipped_missing_exec: int,
    trade_pnls: list[float],
) -> dict[str, Any]:
    eq = [float(x) for x in equity_curve]
    rets = [float(x) for x in slot_returns]
    n = len(rets)
    years_elapsed = n / SLOTS_PER_YEAR

    final_eq = eq[-1]
    net_pnl = final_eq - initial_capital
    total_ret = net_pnl / initial_capital
    cagr = (final_eq / initial_capital) ** (1.0 / years_elapsed) - 1.0 if (years_elapsed > 0 and final_eq > 0) else -1.0
    ann_mean_ret = _mean(rets) * SLOTS_PER_YEAR if n > 0 else 0.0
    ann_vol = _std(rets, ddof=1) * math.sqrt(SLOTS_PER_YEAR) if n > 1 else 0.0
    sharpe_0 = (ann_mean_ret / ann_vol) if ann_vol > 1e-12 else 0.0
    sharpe_rf = ((ann_mean_ret - rf_annual) / ann_vol) if ann_vol > 1e-12 else 0.0

    # Max drawdown
    peak = eq[0]
    max_dd = 0.0
    for v in eq:
        if v > peak:
            peak = v
        if peak > 0:
            d = (peak - v) / peak
            if d > max_dd:
                max_dd = d

    # Basis / price MTM residual PnL = Net PnL - Gross Funding + Fees + Slippage + Liquidation Penalty
    basis_mtm_pnl = net_pnl - gross_funding_usdt + total_fees_usdt + total_slippage_usdt + liquidation_penalty_usdt
    total_friction = total_fees_usdt + total_slippage_usdt + liquidation_penalty_usdt

    # Tail loss stats (8h slot & rolling 7d = 21 slots)
    worst_8h_ret = min(rets) if n > 0 else 0.0
    p01_8h_ret = _quantile(rets, 0.01) if n > 0 else 0.0
    worst_7d_ret = 0.0
    if n >= 21:
        worst_7d_ret = min(
            (eq[i] / eq[i - 21] - 1.0) if eq[i - 21] > 0 else 0.0
            for i in range(21, len(eq))
        )

    # Breakdown by year
    by_year: dict[str, Any] = {}
    for y in sorted(set(slot_years)):
        yr_rets = [r for r, sy in zip(rets, slot_years) if sy == y]
        yr_act = [float(a) for a, sy in zip(slot_active_flags, slot_years) if sy == y]
        cum_prod = 1.0
        for r in yr_rets:
            cum_prod *= (1.0 + r)
        yr_cum = cum_prod - 1.0
        yr_vol = _std(yr_rets, ddof=1) * math.sqrt(SLOTS_PER_YEAR) if len(yr_rets) > 1 else 0.0
        yr_mean_ann = _mean(yr_rets) * SLOTS_PER_YEAR
        by_year[str(y)] = {
            "slots": len(yr_rets),
            "active_pct": _mean(yr_act) * 100.0,
            "cum_return_pct": yr_cum * 100.0,
            "ann_return_pct": yr_mean_ann * 100.0,
            "ann_vol_pct": yr_vol * 100.0,
            "sharpe_0": (yr_mean_ann / yr_vol) if yr_vol > 1e-12 else 0.0,
            "excess_vs_rf_pct": (yr_mean_ann - rf_annual) * 100.0,
        }

    # Breakdown by realized funding sign regime
    by_regime: dict[str, Any] = {}
    for label, sign_val in (("POSITIVE_FUNDING_SLOTS", 1), ("NEGATIVE_FUNDING_SLOTS", -1)):
        rr = [r for r, s in zip(rets, slot_funding_signs) if s == sign_val]
        aa = [float(a) for a, s in zip(slot_active_flags, slot_funding_signs) if s == sign_val]
        if rr:
            cp = 1.0
            for r in rr:
                cp *= (1.0 + r)
            by_regime[label] = {
                "slots": len(rr),
                "active_pct": _mean(aa) * 100.0,
                "mean_8h_ret_bps": _mean(rr) * 1e4,
                "cum_return_pct": (cp - 1.0) * 100.0,
            }

    boot = block_bootstrap_ci(rets, block_size=21, n_boot=1000, rf_annual=rf_annual)

    return {
        "policy": policy_name,
        "fee_scenario": fee.name,
        "round_trip_cost_bps": fee.round_trip_total_bps,
        "margin_target": margin_target,
        "capital_utilization_notional_per_equity": 1.0 / (1.0 + margin_target),
        "rf_hurdle_annual_pct": rf_annual * 100.0,
        "n_slots": n,
        "years_elapsed": years_elapsed,
        "active_exposure_pct": _mean([float(a) for a in slot_active_flags]) * 100.0 if n > 0 else 0.0,
        "initial_capital_usdt": initial_capital,
        "final_equity_usdt": final_eq,
        "net_pnl_usdt": net_pnl,
        "total_return_pct": total_ret * 100.0,
        "cagr_pct": cagr * 100.0,
        "ann_mean_return_pct": ann_mean_ret * 100.0,
        "excess_cagr_over_rf_pct": (cagr - rf_annual) * 100.0,
        "ann_vol_pct": ann_vol * 100.0,
        "sharpe_vs_0": sharpe_0,
        "sharpe_vs_rf": sharpe_rf,
        "max_drawdown_pct": max_dd * 100.0,
        "worst_8h_return_pct": worst_8h_ret * 100.0,
        "p01_8h_return_pct": p01_8h_ret * 100.0,
        "worst_7d_return_pct": worst_7d_ret * 100.0,
        "gross_funding_pnl_usdt": gross_funding_usdt,
        "funding_received_usdt": funding_received_usdt,
        "funding_paid_usdt": funding_paid_usdt,
        "basis_and_mtm_pnl_usdt": basis_mtm_pnl,
        "total_fees_usdt": total_fees_usdt,
        "total_slippage_usdt": total_slippage_usdt,
        "liquidation_penalty_usdt": liquidation_penalty_usdt,
        "total_friction_usdt": total_friction,
        "friction_drag_pct_of_gross_funding": (total_friction / gross_funding_usdt * 100.0) if gross_funding_usdt > 0 else None,
        "trade_entries": trade_entries,
        "trade_exits": trade_exits,
        "rebalance_count": rebalance_count,
        "rebalance_notional_usdt": rebalance_notional_usdt,
        "total_turnover_notional_usdt": total_turnover_notional_usdt,
        "annualized_turnover_multiple": (total_turnover_notional_usdt / initial_capital / years_elapsed) if years_elapsed > 0 else 0.0,
        "margin_failures": margin_failures,
        "min_margin_ratio_observed": min_margin_ratio_seen,
        "skipped_missing_exec_slots": skipped_missing_exec,
        "bootstrap_ci95": {
            "ann_ret_pct_ci95": [x * 100.0 if x is not None else None for x in boot["ann_ret_ci95"]],
            "sharpe_vs_rf_ci95": boot["sharpe_ci95"],
        },
        "by_year": by_year,
        "by_funding_regime": by_regime,
        "_slot_returns": slot_returns,  # stripped before JSON dump
    }


# ---------------------------------------------------------------------------
# Phase 5 — Read-Only Diagnostic for Optional Next Hypothesis (Basis Reversion)
# ---------------------------------------------------------------------------

def assess_basis_reversion_feasibility_dev(
    rows: Sequence[FundingSlotRow],
) -> dict[str, Any]:
    """Read-only DEV-only (2020-2023) diagnostic of Spot-Perp basis mean-reversion vs fees."""
    dev_basis = [float(r.basis_bps) for r in rows if r.split == "DEV" and r.basis_bps is not None]
    if len(dev_basis) < 50:
        return {"feasible_to_explore": False, "reason": "insufficient_dev_basis"}
    mu = _mean(dev_basis)
    sd = _std(dev_basis, ddof=1)
    # AR(1) on 8h basis: b_{t+1} - mu = phi * (b_t - mu) + e
    num = sum((dev_basis[i] - mu) * (dev_basis[i + 1] - mu) for i in range(len(dev_basis) - 1))
    den = sum((dev_basis[i] - mu) ** 2 for i in range(len(dev_basis) - 1))
    phi = (num / den) if den > 0 else 0.0
    half_life_slots = (-math.log(2.0) / math.log(phi)) if (0.0 < phi < 1.0) else float("inf")
    q05 = _quantile(dev_basis, 0.05)
    q50 = _quantile(dev_basis, 0.50)
    q95 = _quantile(dev_basis, 0.95)
    # Gross 1-step (8h) basis reversion amplitude from top/bottom 5% tail
    top5_1 = [-(dev_basis[i + 1] - dev_basis[i]) for i in range(len(dev_basis) - 1) if dev_basis[i] >= q95]
    bot5_1 = [(dev_basis[i + 1] - dev_basis[i]) for i in range(len(dev_basis) - 1) if dev_basis[i] <= q05]
    mean_rev_from_top5 = _mean(top5_1) if top5_1 else 0.0
    mean_rev_from_bot5 = _mean(bot5_1) if bot5_1 else 0.0
    # 3-step (24h) reversion
    top5_3 = [-(dev_basis[i + 3] - dev_basis[i]) for i in range(len(dev_basis) - 3) if dev_basis[i] >= q95]
    bot5_3 = [(dev_basis[i + 3] - dev_basis[i]) for i in range(len(dev_basis) - 3) if dev_basis[i] <= q05]
    rev_24h_top5 = _mean(top5_3) if top5_3 else 0.0
    rev_24h_bot5 = _mean(bot5_3) if bot5_3 else 0.0

    return {
        "population": "DEV_ONLY_2020_2023",
        "n_dev_basis": int(len(dev_basis)),
        "mean_basis_bps": mu,
        "std_basis_bps": sd,
        "q05_basis_bps": q05,
        "q50_basis_bps": q50,
        "q95_basis_bps": q95,
        "ar1_phi_8h": phi,
        "half_life_8h_slots": half_life_slots,
        "half_life_hours": half_life_slots * 8.0 if math.isfinite(half_life_slots) else None,
        "tail_q95_reversion_8h_bps": mean_rev_from_top5,
        "tail_q05_reversion_8h_bps": mean_rev_from_bot5,
        "tail_q95_reversion_24h_bps": rev_24h_top5,
        "tail_q05_reversion_24h_bps": rev_24h_bot5,
        "retail_taker_rt_cost_bps": FEE_SCENARIOS["RETAIL_TAKER"].round_trip_total_bps,
        "vip0_bnb_rt_cost_bps": FEE_SCENARIOS["VIP0_LIMIT_BNB"].round_trip_total_bps,
        "vip_maker_rt_cost_bps": FEE_SCENARIOS["VIP_MAKER"].round_trip_total_bps,
    }


# ---------------------------------------------------------------------------
# End-to-end F1 Pilot Runner
# ---------------------------------------------------------------------------

def run_f1_pilot(
    manifest_path: Path,
    *,
    out_json_path: Path | None = None,
) -> dict[str, Any]:
    """Execute full Phase 1–5 F1_BTC_SPOT_PERP_FUNDING_CARRY pilot from verified manifest."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    by_ds: dict[str, list[tuple[str, Path, Path]]] = {}
    for rec in manifest["records"]:
        zp = Path(rec["path"])
        cp = Path(f"{rec['path']}.CHECKSUM")
        by_ds.setdefault(rec["dataset"], []).append((rec["ym"], zp, cp))

    spot_bars, spot_qa = load_5m_kline_zip_series(by_ds["spot_kline_5m"], dataset_name="spot_kline_5m")
    perp_bars, perp_qa = load_5m_kline_zip_series(by_ds["um_kline_5m"], dataset_name="um_kline_5m")
    mark_bars, mark_qa = load_5m_kline_zip_series(by_ds.get("markPriceKlines", []), dataset_name="markPriceKlines")
    prem_bars, prem_qa = load_5m_kline_zip_series(
        by_ds.get("premiumIndexKlines", []), dataset_name="premiumIndexKlines", allow_non_positive_close=True
    )
    funding_by_slot, funding_qa = load_funding_zip_series(by_ds["fundingRate"])

    rows, panel_summary = build_causal_8h_panel(
        funding_by_slot, spot_bars, perp_bars, mark_bars, prem_bars
    )
    dev_rows = [r for r in rows if r.split == "DEV"]
    eval_rows = [r for r in rows if r.split == "EVAL"]

    # Phase 2/3 Predictive test (both primary 5m lag and strict LAG_15M lag-1 settlement)
    pred_5m, comp_models_5m = fit_and_evaluate_funding_predictors(rows, use_lag1_funding=False)
    pred_lag1, comp_models_lag1 = fit_and_evaluate_funding_predictors(rows, use_lag1_funding=True)

    # Phase 3/4 Economic evaluation — Primary Fee Tier (`VIP0_LIMIT_BNB`, 25 bps RT) + Stress (`RETAIL_TAKER`, 40 bps RT)
    # Run on BOTH DEV (calibration reference) and EVAL (locked temporal test)
    policies = (
        "B0_CASH",
        "B1_UNCONDITIONAL_CARRY",
        "B2_SIMPLE_FUNDING_THRESHOLD",
        "F1_CARRY_REGIME_BASIS",
        "B3_DIRECTIONAL_BTC_MATCHED",
    )

    eval_by_fee: dict[str, dict[str, Any]] = {}
    dev_by_fee: dict[str, dict[str, Any]] = {}
    eval_raw_rets: dict[str, dict[str, list[float]]] = {}

    for fname, fobj in FEE_SCENARIOS.items():
        eval_by_fee[fname] = {}
        dev_by_fee[fname] = {}
        eval_raw_rets[fname] = {}
        for pol in policies:
            res_ev = simulate_carry_policy(
                eval_rows,
                policy_name=pol,
                fee=fobj,
                margin_target=PRIMARY_MARGIN_RATIO,
                rf_annual=DEFAULT_RF_ANNUAL,
                composite_model_21=comp_models_5m[21],
            )
            eval_raw_rets[fname][pol] = list(res_ev.pop("_slot_returns"))
            eval_by_fee[fname][pol] = res_ev

            if fname in (PRIMARY_FEE_SCENARIO, STRESS_FEE_SCENARIO):
                res_dv = simulate_carry_policy(
                    dev_rows,
                    policy_name=pol,
                    fee=fobj,
                    margin_target=PRIMARY_MARGIN_RATIO,
                    rf_annual=DEFAULT_RF_ANNUAL,
                    composite_model_21=comp_models_5m[21],
                )
                res_dv.pop("_slot_returns")
                dev_by_fee[fname][pol] = res_dv

    # Paired bootstrap contrasts on EVAL (Primary & Retail Taker)
    paired_contrasts: dict[str, Any] = {}
    for fname in (PRIMARY_FEE_SCENARIO, STRESS_FEE_SCENARIO, "VIP_MAKER", "INSTITUTIONAL_MM"):
        r_b1 = eval_raw_rets[fname]["B1_UNCONDITIONAL_CARRY"]
        r_b2 = eval_raw_rets[fname]["B2_SIMPLE_FUNDING_THRESHOLD"]
        r_f1 = eval_raw_rets[fname]["F1_CARRY_REGIME_BASIS"]
        rf_vec = [DEFAULT_RF_ANNUAL / SLOTS_PER_YEAR] * len(r_b1)
        paired_contrasts[fname] = {
            "F1_vs_B1_unconditional": block_bootstrap_diff_ci(r_f1, r_b1),
            "B2_vs_B1_unconditional": block_bootstrap_diff_ci(r_b2, r_b1),
            "F1_vs_B2_threshold": block_bootstrap_diff_ci(r_f1, r_b2),
            "B1_vs_4p5pct_TBill": block_bootstrap_diff_ci(r_b1, rf_vec),
            "B2_vs_4p5pct_TBill": block_bootstrap_diff_ci(r_b2, rf_vec),
            "F1_vs_4p5pct_TBill": block_bootstrap_diff_ci(r_f1, rf_vec),
        }

    # Sensitivity matrix on EVAL (Primary fee tier): Margin ratio, Funding reversal shock, LAG_15M, MMR=2.5%
    sensitivities: dict[str, Any] = {}
    prim_fee = FEE_SCENARIOS[PRIMARY_FEE_SCENARIO]
    for label, kwargs in [
        ("MARGIN_20PCT", {"margin_target": 0.20, "rebalance_low": 0.08, "rebalance_high": 0.40}),
        ("MARGIN_50PCT", {"margin_target": 0.50, "rebalance_low": 0.25, "rebalance_high": 0.80}),
        ("MMR_STRESS_2P5PCT", {"mmr": 0.025}),
        ("FUNDING_HAIRCUT_MINUS25PCT", {"funding_scale": 0.75}),
        ("FUNDING_HAIRCUT_MINUS50PCT", {"funding_scale": 0.50}),
        ("LAG_15M_PREV_SETTLEMENT", {"use_lag1_funding": True, "composite_model_21": comp_models_lag1[21]}),
        ("IDLE_CASH_EARNS_4P5PCT_TBILL", {"idle_cash_annual": DEFAULT_RF_ANNUAL}),
    ]:
        sensitivities[label] = {}
        for pol in ("B1_UNCONDITIONAL_CARRY", "B2_SIMPLE_FUNDING_THRESHOLD", "F1_CARRY_REGIME_BASIS"):
            kw = dict(
                policy_name=pol,
                fee=prim_fee,
                margin_target=PRIMARY_MARGIN_RATIO,
                rf_annual=DEFAULT_RF_ANNUAL,
                composite_model_21=comp_models_5m[21],
            )
            kw.update(kwargs)
            res_s = simulate_carry_policy(eval_rows, **kw)
            res_s.pop("_slot_returns")
            sensitivities[label][pol] = {
                "cagr_pct": res_s["cagr_pct"],
                "excess_cagr_over_rf_pct": res_s["excess_cagr_over_rf_pct"],
                "sharpe_vs_0": res_s["sharpe_vs_0"],
                "sharpe_vs_rf": res_s["sharpe_vs_rf"],
                "max_drawdown_pct": res_s["max_drawdown_pct"],
                "margin_failures": res_s["margin_failures"],
                "min_margin_ratio_observed": res_s["min_margin_ratio_observed"],
                "rebalance_count": res_s["rebalance_count"],
                "active_exposure_pct": res_s["active_exposure_pct"],
            }

    # Phase 5: Read-only DEV basis-reversion diagnostic
    phase5_basis_diag = assess_basis_reversion_feasibility_dev(rows)

    output = {
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "hypothesis_id": HYPOTHESIS_ID,
        "provenance_class": PROVENANCE_CLASS,
        "contamination_label": CONTAMINATION_LABEL,
        "live_trading": "DISABLED",
        "splits": {
            "DEV": {"start_utc": stamp(DEV_START_MS), "end_excl_utc": stamp(DEV_END_EXCL_MS)},
            "EVAL": {"start_utc": stamp(EVAL_START_MS), "end_excl_utc": stamp(EVAL_END_EXCL_MS)},
        },
        "data_qa": {
            "spot_kline_5m": spot_qa,
            "um_kline_5m": perp_qa,
            "markPriceKlines": mark_qa,
            "premiumIndexKlines": prem_qa,
            "fundingRate": funding_qa,
            "panel_summary": panel_summary,
        },
        "predictive_evaluation_eval": {
            "primary_5m_causal": pred_5m,
            "sensitivity_lag15m_prev_settlement": pred_lag1,
        },
        "economic_evaluation": {
            "dev_reference": dev_by_fee,
            "eval_locked": eval_by_fee,
            "eval_paired_bootstrap_contrasts": paired_contrasts,
            "eval_sensitivities_primary_fee": sensitivities,
        },
        "phase5_basis_reversion_dev_diagnostic": phase5_basis_diag,
    }

    if out_json_path is not None:
        out_json_path.write_text(json.dumps(output, indent=2), encoding="utf-8")
    return output
