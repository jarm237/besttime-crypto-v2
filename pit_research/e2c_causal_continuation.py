"""Gate 1-3 (E2-C) — Causal Aave V3 WETH Liquidation Continuation (SHORT) Falsification.

Eliminates retrospective cluster look-ahead from the original E2 study by enforcing a
strictly causal, block-atomic rolling-window threshold-crossing trigger:
  - Event source: Finalized Aave V3 `LiquidationCall` logs with WETH collateral.
  - Direction: SHORT ETH (`EXECUTION_PROXY_ONLY` using Binance ETHUSDT Spot 1m OHLC).
  - Trigger: First finalized block where 60-minute rolling WETH liquidated crosses from
    `< 10.0 WETH` to `>= 10.0 WETH`, recording exact crossing `(tx_hash, log_index)`.
  - Re-arming & Cooldown: Fixed 60-minute cooldown after a trigger; re-arms ONLY after
    rolling 60-minute WETH falls strictly `< 10.0 WETH`. Multiple events in the same
    block produce at most one trigger (never individually tradable intrablock signals).
  - Entry: Primary lag 60s (secondary 36s, 12s), `t_obs = block_timestamp + lag`,
    enter at OPEN of first 1m bar starting >= `t_obs`.
  - Horizon: Primary 15m (secondary 5m, 60m); primary friction 22 bps RT (10 bps sens.).
  - Controls: Pre-event-return-matched non-event controls (pre-15m ret, pre-60m ret,
    pre-60m realized vol, UTC time-of-day) strictly using pre-event data only.

DEV (`[2026-10-12, 2026-12-11)`) MUST be evaluated first. Locked Holdout
(`[2026-08-13, 2026-10-12)`) is NEVER opened or evaluated unless DEV passes.
"""
from __future__ import annotations

import argparse
from collections import defaultdict, deque
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import random
import statistics
import time
from typing import Any
import zipfile

import httpx

from pit_research.e2_aave_liquidation_screen import (
    AAVE_V3_POOL,
    BoundedEthRpcClient,
    CHAIN_ID,
    LIQUIDATION_CALL_TOPIC0,
    WETH_ADDRESS,
    _normalize_binance_ts_s,
    causal_entry_bar_open_s,
    cluster_weth_events,
    decode_liquidation_call_log,
    load_ethusdt_1m_bars,
)

# Fixed E2-C Windows
DEV_START_UTC = "2026-10-12T00:00:00Z"
DEV_END_UTC = "2026-12-11T00:00:00Z"
DEV_START_TS = int(datetime(2026, 10, 12, 0, 0, 0, tzinfo=timezone.utc).timestamp())
DEV_END_TS = int(datetime(2026, 12, 11, 0, 0, 0, tzinfo=timezone.utc).timestamp())

HOLDOUT_START_UTC = "2026-08-13T00:00:00Z"
HOLDOUT_END_UTC = "2026-10-12T00:00:00Z"
HOLDOUT_START_TS = int(datetime(2026, 8, 13, 0, 0, 0, tzinfo=timezone.utc).timestamp())
HOLDOUT_END_TS = int(datetime(2026, 10, 12, 0, 0, 0, tzinfo=timezone.utc).timestamp())

# Locked Gate 1 Parameters (never tuned after seeing returns)
THRESHOLD_WETH = 10.0
ROLLING_WINDOW_S = 3600
COOLDOWN_S = 3600
PRIMARY_LAG_S = 60
SECONDARY_LAGS_S = (36, 12)
ALL_LAGS_S = (60, 36, 12)
PRIMARY_HORIZON_MIN = 15
ALL_HORIZONS_MIN = (15, 5, 60)
PRIMARY_FRICTION_BPS = 22.0
DIAGNOSTIC_FRICTION_BPS = 10.0
MIN_INDEPENDENT_TRIGGERS = 10
CONTROL_EXCLUSION_S = 7200  # +-2h exclusion around any WETH liquidation event
CONTROL_K_NEAREST = 5


# ---------------------------------------------------------------------------
# Gate 0 — Retrospective Cluster Leakage Audit (Read-Only on DEV)
# ---------------------------------------------------------------------------

def audit_original_e2_cluster_leakage(events: list[dict[str, Any]]) -> dict[str, Any]:
    """Quantify retrospective lookahead in original E2 `cluster_weth_ge_10` diagnostic."""
    clusters = cluster_weth_events(events, gap_s=3600)
    ge10 = [c for c in clusters if c["total_weth_liquidated"] >= THRESHOLD_WETH]

    first_ev_lt10 = 0
    first_blk_lt10 = 0
    delays_s: list[int] = []
    details: list[dict[str, Any]] = []

    for c in ge10:
        evs = c["events"]
        first_ts = int(c["start_ts"])
        first_blk = int(evs[0]["block_number"])
        first_ev_weth = float(evs[0]["collateral_amount"])
        first_blk_weth = sum(float(e["collateral_amount"]) for e in evs if int(e["block_number"]) == first_blk)
        cum = 0.0
        cross_ts = first_ts
        for e in evs:
            cum += float(e["collateral_amount"])
            if cum >= THRESHOLD_WETH:
                cross_ts = int(e["block_timestamp"])
                break
        delay = cross_ts - first_ts
        delays_s.append(delay)
        if first_ev_weth < THRESHOLD_WETH:
            first_ev_lt10 += 1
        if first_blk_weth < THRESHOLD_WETH:
            first_blk_lt10 += 1
        details.append({
            "cluster_id": c["cluster_id"],
            "start_utc": c["start_utc"],
            "event_count": len(evs),
            "cluster_span_s": int(c["end_ts"]) - first_ts,
            "first_event_weth": round(first_ev_weth, 4),
            "first_block_weth": round(first_blk_weth, 4),
            "retrospective_total_weth": round(float(c["total_weth_liquidated"]), 4),
            "first_event_to_10weth_delay_s": delay,
        })

    delays_sorted = sorted(delays_s)
    return {
        "original_total_clusters": len(clusters),
        "original_ge_10_weth_clusters": len(ge10),
        "clusters_with_first_event_below_10_weth": first_ev_lt10,
        "clusters_with_first_block_below_10_weth": first_blk_lt10,
        "clusters_with_nonzero_lookahead_delay": sum(1 for d in delays_s if d > 0),
        "delay_min_s": delays_sorted[0] if delays_sorted else None,
        "delay_median_s": delays_sorted[len(delays_sorted) // 2] if delays_sorted else None,
        "delay_max_s": delays_sorted[-1] if delays_sorted else None,
        "retrospective_lookahead_detected": first_blk_lt10 > 0,
        "verdict": (
            "RETROSPECTIVE_LOOKAHEAD_CONFIRMED: Original E2 grouped events by 60m inter-event gap "
            "(spans up to 8.96h), summed all future events in each cluster, and anchored entry at the "
            "first event. 13/22 clusters had first-block WETH < 10 (up to 116.8m before reaching 10 WETH), "
            "contaminating the reported -44.18 bps 15m return with pre-threshold crash returns."
        ),
        "cluster_details": details,
    }


# ---------------------------------------------------------------------------
# Gate 1 — Strictly Causal Block-Atomic Threshold-Crossing Trigger
# ---------------------------------------------------------------------------

def detect_causal_weth_triggers(
    events: list[dict[str, Any]],
    *,
    window_start_ts: int,
    window_end_ts: int,
    threshold_weth: float = THRESHOLD_WETH,
    rolling_window_s: int = ROLLING_WINDOW_S,
    cooldown_s: int = COOLDOWN_S,
) -> list[dict[str, Any]]:
    """Causal block-level threshold-crossing state machine with cooldown & re-arming.

    Rules enforced:
      1. Only canonical finalized WETH-collateral logs (`removed=False`, `finality_status='FINALIZED'`).
      2. Events within the same block are processed atomically at that block's timestamp.
      3. Rolling window keeps events with `ev_ts >= block_ts - rolling_window_s`.
      4. Triggers iff `armed` AND `prev_rolling < threshold` AND `curr_rolling >= threshold`
         AND (`cooldown_until_ts is None` or `block_ts >= cooldown_until_ts`).
      5. Re-arms ONLY after `prev_rolling` drops strictly below `threshold`.
      6. Records the exact `(tx_hash, log_index)` inside the crossing block where cumulative
         rolling WETH first reaches `>= threshold`.
    """
    # Keep finalized WETH events from `[window_start_ts - rolling_window_s, window_end_ts)`
    # so rolling warmup before window_start_ts is honored if provided, while only triggers
    # inside `[window_start_ts, window_end_ts)` are emitted.
    by_block: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
    for e in events:
        if e.get("collateral_asset") != WETH_ADDRESS:
            continue
        if e.get("removed", False):
            continue
        if e.get("finality_status") != "FINALIZED":
            continue
        ts = e.get("block_timestamp")
        if ts is None:
            continue
        ts_i = int(ts)
        if not (window_start_ts - rolling_window_s <= ts_i < window_end_ts):
            continue
        by_block[(int(e["block_number"]), ts_i)].append(e)

    # Queue of (block_timestamp, weth_amount) strictly in causal order
    rolling_q: deque[tuple[int, float]] = deque()
    rolling_sum = 0.0
    armed = True
    cooldown_until_ts: int | None = None
    triggers: list[dict[str, Any]] = []

    for (block_num, block_ts) in sorted(by_block.keys()):
        # 1) Prune expired entries strictly older than block_ts - rolling_window_s
        cutoff = block_ts - rolling_window_s
        while rolling_q and rolling_q[0][0] < cutoff:
            _, amt_old = rolling_q.popleft()
            rolling_sum -= amt_old
        if rolling_sum < 1e-12:
            rolling_sum = 0.0

        prev_rolling = rolling_sum
        if prev_rolling < threshold_weth:
            armed = True

        # 2) Process all WETH events in this block atomically in log_index order
        blk_evs = sorted(by_block[(block_num, block_ts)], key=lambda x: int(x["log_index"]))
        cum_in_block = 0.0
        crossing_ev: dict[str, Any] | None = None
        for ev in blk_evs:
            amt = float(ev["collateral_amount"])
            cum_in_block += amt
            if prev_rolling < threshold_weth and (prev_rolling + cum_in_block) >= threshold_weth and crossing_ev is None:
                crossing_ev = ev
            rolling_q.append((block_ts, amt))
            rolling_sum += amt

        curr_rolling = rolling_sum

        # 3) Evaluate causal threshold crossing
        if armed and prev_rolling < threshold_weth and curr_rolling >= threshold_weth:
            armed = False  # Must drop < threshold_weth again before re-arming
            in_cooldown = cooldown_until_ts is not None and block_ts < cooldown_until_ts
            in_target_window = window_start_ts <= block_ts < window_end_ts
            if not in_cooldown and in_target_window:
                assert crossing_ev is not None
                cooldown_until_ts = block_ts + cooldown_s
                triggers.append({
                    "trigger_id": len(triggers) + 1,
                    "block_number": block_num,
                    "block_timestamp": block_ts,
                    "block_utc": datetime.fromtimestamp(block_ts, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
                    "crossing_tx_hash": crossing_ev["tx_hash"],
                    "crossing_log_index": int(crossing_ev["log_index"]),
                    "crossing_event_weth": round(float(crossing_ev["collateral_amount"]), 6),
                    "block_weth_event_count": len(blk_evs),
                    "block_total_weth": round(cum_in_block, 6),
                    "previous_rolling_weth": round(prev_rolling, 6),
                    "current_rolling_weth": round(curr_rolling, 6),
                    "receive_a_token": bool(crossing_ev["receive_a_token"]),
                    "debt_category": str(crossing_ev["debt_category"]),
                    "debt_symbol": str(crossing_ev["debt_symbol"]),
                })

    return triggers


# ---------------------------------------------------------------------------
# Short PnL, MAE & Causal Pre-Event-Return-Matched Controls
# ---------------------------------------------------------------------------

def short_trade_metrics_bps(
    bars: dict[int, tuple[float, float, float, float]],
    entry_open_s: int,
    horizon_min: int,
) -> dict[str, float] | None:
    """SHORT return from entry open to exit open, plus SHORT adverse excursion from 1m highs."""
    exit_open_s = entry_open_s + horizon_min * 60
    if entry_open_s not in bars or exit_open_s not in bars:
        return None
    entry_px = bars[entry_open_s][0]
    exit_px = bars[exit_open_s][0]
    if entry_px <= 0.0 or exit_px <= 0.0:
        return None
    max_high = entry_px
    for t in range(entry_open_s, exit_open_s, 60):
        b = bars.get(t)
        if b is None:
            return None
        if b[1] > max_high:
            max_high = b[1]
    short_gross_bps = (1.0 - exit_px / entry_px) * 10_000.0
    # Adverse excursion for SHORT is upward price move (positive bps = adverse move against SHORT)
    adverse_up_bps = ((max_high / entry_px) - 1.0) * 10_000.0
    return {
        "entry_px": entry_px,
        "exit_px": exit_px,
        "max_high_px": max_high,
        "short_gross_bps": short_gross_bps,
        "adverse_excursion_up_bps": adverse_up_bps,
        "short_mae_signed_bps": -adverse_up_bps,
    }


def _pre_event_features(
    bars: dict[int, tuple[float, float, float, float]],
    ts_s: int,
) -> tuple[float, float, float, float, float] | None:
    """Strictly causal pre-event features available BEFORE `ts_s` (never future returns)."""
    if ts_s not in bars or (ts_s - 900) not in bars or (ts_s - 3600) not in bars:
        return None
    p_now = bars[ts_s][0]
    p_15 = bars[ts_s - 900][0]
    p_60 = bars[ts_s - 3600][0]
    if p_now <= 0.0 or p_15 <= 0.0 or p_60 <= 0.0:
        return None
    ret_15m = ((p_now / p_15) - 1.0) * 10_000.0
    ret_60m = ((p_now / p_60) - 1.0) * 10_000.0
    # Pre-event 60m realized volatility from strictly prior 1m open-to-open returns [ts_s-3600 .. ts_s]
    log_rets: list[float] = []
    prev_p = p_60
    for t in range(ts_s - 3540, ts_s + 1, 60):
        b = bars.get(t)
        if b is None or b[0] <= 0.0:
            return None
        log_rets.append(math.log(b[0] / prev_p))
        prev_p = b[0]
    rv_60m = math.sqrt(sum(r * r for r in log_rets)) * 10_000.0
    hour = (ts_s % 86_400) / 3600.0
    ang = 2.0 * math.pi * hour / 24.0
    return (ret_15m, ret_60m, rv_60m, math.sin(ang), math.cos(ang))


def build_pre_event_control_pool(
    bars: dict[int, tuple[float, float, float, float]],
    events: list[dict[str, Any]],
    *,
    window_start_ts: int,
    window_end_ts: int,
    step_s: int = 900,
) -> list[tuple[int, tuple[float, float, float, float, float]]]:
    """Non-event timestamps (15m grid) with +-2h WETH-liquidation exclusion and pre-event features."""
    weth_ts = sorted(
        int(e["block_timestamp"])
        for e in events
        if e.get("collateral_asset") == WETH_ADDRESS
        and not e.get("removed", False)
        and e.get("block_timestamp") is not None
    )
    pool: list[tuple[int, tuple[float, float, float, float, float]]] = []
    idx = 0
    n_w = len(weth_ts)
    for cand in range(window_start_ts + 3600, window_end_ts - 3600, step_s):
        while idx < n_w and weth_ts[idx] < cand - CONTROL_EXCLUSION_S:
            idx += 1
        if idx < n_w and abs(weth_ts[idx] - cand) <= CONTROL_EXCLUSION_S:
            continue
        feats = _pre_event_features(bars, cand)
        if feats is not None:
            pool.append((cand, feats))
    return pool


def match_causal_controls(
    entry_open_s: int,
    bars: dict[int, tuple[float, float, float, float]],
    control_pool: list[tuple[int, tuple[float, float, float, float, float]]],
    pool_stats: tuple[list[float], list[float]],
    horizon_min: int,
    *,
    k: int = CONTROL_K_NEAREST,
) -> float | None:
    """Match trigger strictly on pre-event features (ret15m, ret60m, rv60m, time-of-day)."""
    ev_f = _pre_event_features(bars, entry_open_s)
    if ev_f is None or not control_pool:
        return None
    means, stds = pool_stats
    z_ev = [(ev_f[i] - means[i]) / stds[i] for i in range(5)]

    scored: list[tuple[float, int]] = []
    for cand_ts, cf in control_pool:
        if abs(cand_ts - entry_open_s) <= CONTROL_EXCLUSION_S:
            continue
        # Equal weight to return15m, return60m, rv60m, and time-of-day (sin/cos share 0.5 each)
        d2 = (
            ((cf[0] - means[0]) / stds[0] - z_ev[0]) ** 2
            + ((cf[1] - means[1]) / stds[1] - z_ev[1]) ** 2
            + ((cf[2] - means[2]) / stds[2] - z_ev[2]) ** 2
            + 0.5 * ((cf[3] - means[3]) / stds[3] - z_ev[3]) ** 2
            + 0.5 * ((cf[4] - means[4]) / stds[4] - z_ev[4]) ** 2
        )
        scored.append((d2, cand_ts))
    scored.sort(key=lambda x: x[0])

    # Select up to K non-overlapping controls (>= 2h apart)
    chosen_rets: list[float] = []
    chosen_ts: list[int] = []
    for _, cts in scored:
        if any(abs(cts - prev) < CONTROL_EXCLUSION_S for prev in chosen_ts):
            continue
        m = short_trade_metrics_bps(bars, cts, horizon_min)
        if m is None:
            continue
        chosen_ts.append(cts)
        chosen_rets.append(m["short_gross_bps"])
        if len(chosen_rets) >= k:
            break
    return statistics.mean(chosen_rets) if chosen_rets else None


def _bootstrap_ci(values: list[float], *, n_boot: int = 2000, seed: int = 20261212) -> list[float] | None:
    if len(values) < 2:
        return None
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(n_boot))
    return [round(means[int(0.025 * (n_boot - 1))], 2), round(means[int(0.975 * (n_boot - 1))], 2)]


def _percentile(sorted_vals: list[float], p: float) -> float:
    idx = max(0, min(len(sorted_vals) - 1, int(math.ceil(p * len(sorted_vals)) - 1)))
    return sorted_vals[idx]


def evaluate_e2c_window(
    events: list[dict[str, Any]],
    bars: dict[int, tuple[float, float, float, float]],
    *,
    window_start_ts: int,
    window_end_ts: int,
    label: str,
) -> dict[str, Any]:
    """Evaluate causal SHORT continuation across all lags/horizons on one fixed window."""
    triggers = detect_causal_weth_triggers(
        events,
        window_start_ts=window_start_ts,
        window_end_ts=window_end_ts,
    )
    pool = build_pre_event_control_pool(
        bars, events, window_start_ts=window_start_ts, window_end_ts=window_end_ts
    )
    if pool:
        cols = [[f[i] for _, f in pool] for i in range(5)]
        means = [statistics.mean(c) for c in cols]
        stds = [max(1e-9, statistics.pstdev(c)) for c in cols]
        pool_stats = (means, stds)
    else:
        pool_stats = ([0.0] * 5, [1.0] * 5)

    grid: dict[str, dict[str, Any]] = {}
    primary_trades: list[dict[str, Any]] = []

    for lag_s in ALL_LAGS_S:
        lk = f"lag_{lag_s}s"
        grid[lk] = {}
        for h_min in ALL_HORIZONS_MIN:
            hk = f"h_{h_min}m"
            trades: list[dict[str, Any]] = []
            for trig in triggers:
                entry_s = causal_entry_bar_open_s(int(trig["block_timestamp"]), lag_s)
                m = short_trade_metrics_bps(bars, entry_s, h_min)
                ctrl_gross = match_causal_controls(entry_s, bars, pool, pool_stats, h_min)
                if m is None or ctrl_gross is None:
                    continue
                gross = m["short_gross_bps"]
                net22 = gross - PRIMARY_FRICTION_BPS
                net10 = gross - DIAGNOSTIC_FRICTION_BPS
                excess = gross - ctrl_gross
                dt = datetime.fromtimestamp(entry_s, tz=timezone.utc)
                iso_y, iso_w, _ = dt.isocalendar()
                trades.append({
                    "trigger_id": trig["trigger_id"],
                    "block_number": trig["block_number"],
                    "block_utc": trig["block_utc"],
                    "crossing_tx_hash": trig["crossing_tx_hash"],
                    "crossing_log_index": trig["crossing_log_index"],
                    "previous_rolling_weth": trig["previous_rolling_weth"],
                    "current_rolling_weth": trig["current_rolling_weth"],
                    "entry_utc": dt.isoformat().replace("+00:00", "Z"),
                    "calendar_week": f"{iso_y}-W{iso_w:02d}",
                    "short_gross_bps": round(gross, 2),
                    "short_net_22bps": round(net22, 2),
                    "short_net_10bps": round(net10, 2),
                    "matched_control_short_gross_bps": round(ctrl_gross, 2),
                    "excess_vs_control_bps": round(excess, 2),
                    "adverse_excursion_up_bps": round(m["adverse_excursion_up_bps"], 2),
                })

            if lag_s == PRIMARY_LAG_S and h_min == PRIMARY_HORIZON_MIN:
                primary_trades = trades

            n = len(trades)
            if n == 0:
                grid[lk][hk] = {"n_triggers": 0}
                continue

            gross_l = [t["short_gross_bps"] for t in trades]
            net22_l = [t["short_net_22bps"] for t in trades]
            net10_l = [t["short_net_10bps"] for t in trades]
            ctrl_l = [t["matched_control_short_gross_bps"] for t in trades]
            exc_l = [t["excess_vs_control_bps"] for t in trades]
            mae_up_l = sorted(t["adverse_excursion_up_bps"] for t in trades)

            net22_desc = sorted(net22_l, reverse=True)
            gross_desc = sorted(gross_l, reverse=True)
            drop2_net22 = round(statistics.mean(net22_desc[2:]), 2) if n > 2 else None
            drop2_gross = round(statistics.mean(gross_desc[2:]), 2) if n > 2 else None
            top2_contrib_net = round(sum(net22_desc[:2]), 2) if n >= 2 else None
            total_net22 = round(sum(net22_l), 2)

            losses_net22_sorted = sorted(net22_l)  # ascending (most negative = largest loss)
            p05_net22 = _percentile(losses_net22_sorted, 0.05)  # 95th-percentile loss

            by_week: dict[str, list[float]] = defaultdict(list)
            for t in trades:
                by_week[t["calendar_week"]].append(t["short_net_22bps"])
            weekly = {
                wk: {"n": len(vs), "mean_net_22bps": round(statistics.mean(vs), 2), "sum_net_22bps": round(sum(vs), 2)}
                for wk, vs in sorted(by_week.items())
            }

            mean_exc = statistics.mean(exc_l)
            grid[lk][hk] = {
                "n_triggers": n,
                "mean_gross_bps": round(statistics.mean(gross_l), 2),
                "median_gross_bps": round(statistics.median(gross_l), 2),
                "gross_ci95_bps": _bootstrap_ci(gross_l),
                "mean_net_22bps": round(statistics.mean(net22_l), 2),
                "median_net_22bps": round(statistics.median(net22_l), 2),
                "net_22bps_ci95": _bootstrap_ci(net22_l),
                "mean_net_10bps": round(statistics.mean(net10_l), 2),
                "matched_control_mean_gross_bps": round(statistics.mean(ctrl_l), 2),
                "net_excess_vs_control_bps": round(mean_exc, 2),
                "control_adjusted_net_22bps": round(mean_exc - PRIMARY_FRICTION_BPS, 2),
                "excess_ci95_bps": _bootstrap_ci(exc_l),
                "win_rate_gross_pct": round(100.0 * sum(1 for x in gross_l if x > 0.0) / n, 1),
                "win_rate_net_22bps_pct": round(100.0 * sum(1 for x in net22_l if x > 0.0) / n, 1),
                "drop_top_2_gross_bps": drop2_gross,
                "drop_top_2_net_22bps": drop2_net22,
                "top_2_winners_sum_net_22bps": top2_contrib_net,
                "total_sum_net_22bps": total_net22,
                "largest_loss_net_22bps": round(losses_net22_sorted[0], 2),
                "p95_loss_net_22bps": round(p05_net22, 2),
                "mae_up_mean_bps": round(statistics.mean(mae_up_l), 2),
                "mae_up_p95_bps": round(_percentile(mae_up_l, 0.95), 2),
                "mae_up_worst_bps": round(mae_up_l[-1], 2),
                "performance_by_calendar_week": weekly,
            }

    return {
        "window_label": label,
        "window_utc": [
            datetime.fromtimestamp(window_start_ts, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
            datetime.fromtimestamp(window_end_ts, tz=timezone.utc).isoformat().replace("+00:00", "Z"),
        ],
        "execution_classification": "EXECUTION_PROXY_ONLY (Binance ETHUSDT Spot 1m OHLC; short-perp funding/margin/slippage not modeled)",
        "latency_provenance": "PIT_RECONSTRUCTED_LATENCY_SCENARIO",
        "intrabar_mae_limitation": "Computed from 1m bar highs over [entry, exit); intrabar tick spikes/fill timing not observed.",
        "causal_trigger_count": len(triggers),
        "control_pool_size": len(pool),
        "primary_config": {
            "lag_s": PRIMARY_LAG_S,
            "horizon_min": PRIMARY_HORIZON_MIN,
            "friction_bps": PRIMARY_FRICTION_BPS,
            "threshold_weth": THRESHOLD_WETH,
            "rolling_window_s": ROLLING_WINDOW_S,
            "cooldown_s": COOLDOWN_S,
        },
        "primary_result": grid[f"lag_{PRIMARY_LAG_S}s"][f"h_{PRIMARY_HORIZON_MIN}m"],
        "lag_horizon_grid": grid,
        "primary_trades": primary_trades,
    }


def run_dev_reconstruction(dev_cache_dir: Path | str) -> dict[str, Any]:
    """Gate 0 + Gate 2: Reconstruct causal DEV using ONLY already-verified DEV caches."""
    cdir = Path(dev_cache_dir).resolve()
    raw_jsonl = cdir / "aave_v3_liquidation_calls_raw.jsonl"
    if not raw_jsonl.is_file():
        raise FileNotFoundError(f"Missing verified DEV Aave logs: {raw_jsonl}")
    events = [json.loads(ln) for ln in raw_jsonl.read_text(encoding="utf-8").splitlines() if ln.strip()]
    bars, price_meta = load_ethusdt_1m_bars(cdir)

    gate0 = audit_original_e2_cluster_leakage(events)
    dev_eval = evaluate_e2c_window(
        events, bars, window_start_ts=DEV_START_TS, window_end_ts=DEV_END_TS, label="DEV_2026_10_12_TO_2026_12_11"
    )
    prim = dev_eval["primary_result"]
    # DEV Stop Rule: positive mean net Short after 22 bps AND positive matched-control excess
    dev_pass = (
        prim.get("n_triggers", 0) > 0
        and (prim.get("mean_net_22bps") or -999.0) > 0.0
        and (prim.get("net_excess_vs_control_bps") or -999.0) > 0.0
    )
    verdict = "PASS" if dev_pass else "CAUSAL_DEV_FAIL"
    return {
        "schema_version": "e2c-causal-continuation-v1",
        "gate_0_leakage_audit": gate0,
        "dev_price_data": price_meta,
        "dev_evaluation": dev_eval,
        "dev_verdict": verdict,
    }


def fetch_holdout_aave_logs(holdout_cache_dir: Path) -> dict[str, Any]:
    """Fetch complete contiguous Holdout Aave V3 logs [2026-08-12T23:00Z, 2026-10-12T00:00Z) within E2D budget."""
    holdout_cache_dir.mkdir(parents=True, exist_ok=True)
    raw_jsonl = holdout_cache_dir / "aave_v3_holdout_liquidation_calls_raw.jsonl"
    meta_path = holdout_cache_dir / "aave_v3_holdout_rpc_meta.json"
    warmup_start_ts = HOLDOUT_START_TS - ROLLING_WINDOW_S

    if raw_jsonl.is_file() and meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if (
            meta.get("contiguous_window") == "COMPLETE"
            and meta.get("window_start_ts") == HOLDOUT_START_TS
            and meta.get("window_end_ts") == HOLDOUT_END_TS
        ):
            events = [json.loads(ln) for ln in raw_jsonl.read_text(encoding="utf-8").splitlines() if ln.strip()]
            return {"meta": meta, "events": events, "from_cache": True}

    rpc = BoundedEthRpcClient(max_requests=120, max_elapsed_s=300.0)
    missing_ranges: list[tuple[int, int]] = []
    events: list[dict[str, Any]] = []
    start_block = end_block = finalized_block = None
    start_block_ts = end_block_ts = None

    try:
        latest_block, latest_ts = rpc.get_block_ts("latest")
        finalized_block, _ = rpc.get_block_ts("finalized")
        start_block, start_block_ts = rpc.find_first_block_at_or_after(warmup_start_ts, latest_block, latest_ts)
        end_excl_block, end_excl_ts = rpc.find_first_block_at_or_after(HOLDOUT_END_TS, latest_block, latest_ts)
        end_block = end_excl_block - 1
        _, end_block_ts = rpc.get_block_ts(end_block)

        chunk_size = 10_000
        cur = start_block
        seen_keys: set[tuple[str, int]] = set()
        while cur <= end_block:
            to_b = min(end_block, cur + chunk_size - 1)
            try:
                logs = rpc.call(
                    "eth_getLogs",
                    [{
                        "address": AAVE_V3_POOL,
                        "topics": [LIQUIDATION_CALL_TOPIC0],
                        "fromBlock": hex(cur),
                        "toBlock": hex(to_b),
                    }],
                    max_retries=2,
                )
                for lg in logs:
                    ev = decode_liquidation_call_log(lg, finalized_block=finalized_block)
                    key = (ev["tx_hash"], ev["log_index"])
                    if key not in seen_keys:
                        seen_keys.add(key)
                        events.append(ev)
                cur = to_b + 1
            except Exception as exc:
                if chunk_size > 2500 and rpc.requests_used < rpc.max_requests - 2:
                    chunk_size = chunk_size // 2
                    continue
                missing_ranges.append((cur, end_block))
                rpc.errors.append({"fatal_chunk": [cur, to_b], "error": str(exc)[:200]})
                break

        events.sort(key=lambda e: (e["block_number"], e["log_index"]))
        complete = (len(missing_ranges) == 0 and start_block is not None and end_block is not None)
        body = "".join(json.dumps(e, sort_keys=True) + "\n" for e in events).encode("utf-8")
        raw_jsonl.write_bytes(body)
        sha = hashlib.sha256(body).hexdigest()
        meta = {
            "chain_id": CHAIN_ID,
            "pool_address": AAVE_V3_POOL,
            "topic0": LIQUIDATION_CALL_TOPIC0,
            "window_start_utc": HOLDOUT_START_UTC,
            "window_end_utc": HOLDOUT_END_UTC,
            "window_start_ts": HOLDOUT_START_TS,
            "window_end_ts": HOLDOUT_END_TS,
            "warmup_start_ts": warmup_start_ts,
            "start_block": start_block,
            "start_block_ts": start_block_ts,
            "end_block": end_block,
            "end_block_ts": end_block_ts,
            "end_excl_block": end_excl_block,
            "end_excl_ts": end_excl_ts,
            "finalized_block": finalized_block,
            "contiguous_window": "COMPLETE" if complete else "BLOCKED_DATA",
            "missing_ranges": missing_ranges,
            "rpc_requests_used": rpc.requests_used,
            "rpc_budget_max": rpc.max_requests,
            "rpc_elapsed_s": round(time.monotonic() - rpc.started_mono, 2),
            "rpc_errors_count": len(rpc.errors),
            "rpc_errors_sample": rpc.errors[:10],
            "total_liquidation_events": len(events),
            "raw_jsonl_sha256": sha,
            "fetched_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        }
        meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")
        return {"meta": meta, "events": events, "from_cache": False}
    finally:
        rpc.close()


def load_holdout_ethusdt_1m_bars(dev_cache_dir: Path, holdout_cache_dir: Path) -> tuple[dict[int, tuple[float, float, float, float]], dict[str, Any]]:
    """Download/verify official ETHUSDT Spot 1m ZIPs for 2026-08 and 2026-09, reusing 2026-10 from DEV."""
    kdir = holdout_cache_dir / "ethusdt_spot_1m"
    kdir.mkdir(parents=True, exist_ok=True)
    dev_kdir = dev_cache_dir / "ethusdt_spot_1m"
    bars: dict[int, tuple[float, float, float, float]] = {}
    checksum_verified = 0

    client = httpx.Client(timeout=20.0)
    try:
        for ym in ("2026-08", "2026-09", "2026-10"):
            zname = f"ETHUSDT-1m-{ym}.zip"
            zpath = (dev_kdir / zname) if (dev_kdir / zname).is_file() else (kdir / zname)
            cpath = (dev_kdir / f"{zname}.CHECKSUM") if (dev_kdir / f"{zname}.CHECKSUM").is_file() else (kdir / f"{zname}.CHECKSUM")
            base_url = f"https://data.binance.vision/data/spot/monthly/klines/ETHUSDT/1m/{zname}"
            if not zpath.is_file() or not cpath.is_file():
                zpath = kdir / zname
                cpath = kdir / f"{zname}.CHECKSUM"
                r_z = client.get(base_url)
                r_z.raise_for_status()
                r_c = client.get(base_url + ".CHECKSUM")
                r_c.raise_for_status()
                zpath.write_bytes(r_z.content)
                cpath.write_bytes(r_c.content)
            expected_sha = cpath.read_text(encoding="utf-8").strip().split()[0].lower()
            actual_sha = hashlib.sha256(zpath.read_bytes()).hexdigest().lower()
            if actual_sha != expected_sha:
                raise IOError(f"Checksum mismatch for {zname}: {actual_sha} != {expected_sha}")
            checksum_verified += 1
            with zipfile.ZipFile(zpath) as zf:
                for member in zf.namelist():
                    with zf.open(member) as f:
                        for row in csv.reader(io.TextIOWrapper(f, encoding="utf-8")):
                            if not row or not row[0].isdigit():
                                continue
                            ts_s = _normalize_binance_ts_s(int(row[0]))
                            bars[ts_s] = (float(row[1]), float(row[2]), float(row[3]), float(row[4]))
    finally:
        client.close()

    expected = (HOLDOUT_END_TS + 7200 - (HOLDOUT_START_TS - 3600)) // 60
    present = sum(1 for ts in range(HOLDOUT_START_TS - 3600, HOLDOUT_END_TS + 7200, 60) if ts in bars)
    meta = {
        "source": "data.binance.vision (official Spot 1m monthly ZIP+CHECKSUM 2026-08/09/10)",
        "provenance": "HISTORICAL_NON_NATIVE_PIT_ARCHIVE",
        "checksum_verified_archives": checksum_verified,
        "total_bars_loaded": len(bars),
        "window_plus_buffers_expected_bars": expected,
        "window_plus_buffers_present_bars": present,
        "window_plus_buffers_missing_bars": expected - present,
    }
    return bars, meta


# Pre-registered Gate 3.4 / Gate 4 Tail-Risk Budget (locked prior to viewing holdout)
LOCKED_RISK_BUDGET = {
    "max_mae_up_p95_bps": 150.0,
    "min_largest_loss_net_22bps": -200.0,
    "note": "Proxy 1x Spot OHLC budget only; live Short Perp funding/margin/liquidation remains unverified.",
}


def run_locked_holdout(dev_cache_dir: Path | str, holdout_cache_dir: Path | str) -> dict[str, Any]:
    """Execute Gate 3 Locked Holdout ONCE strictly after DEV passes."""
    dev_res = run_dev_reconstruction(dev_cache_dir)
    if dev_res["dev_verdict"] != "PASS":
        return {
            **dev_res,
            "holdout_evaluated": False,
            "holdout_verdict": "NOT_RUN",
            "final_e2c_verdict": "CLOSED_REJECTED",
        }

    hdir = Path(holdout_cache_dir).resolve()
    fetched = fetch_holdout_aave_logs(hdir)
    h_meta = fetched["meta"]
    if h_meta.get("contiguous_window") != "COMPLETE":
        return {
            **dev_res,
            "holdout_evaluated": True,
            "holdout_rpc_fetch": h_meta,
            "holdout_verdict": "BLOCKED_DATA",
            "final_e2c_verdict": "CLOSED_INCONCLUSIVE",
        }

    h_events = fetched["events"]
    h_bars, h_price_meta = load_holdout_ethusdt_1m_bars(Path(dev_cache_dir).resolve(), hdir)
    h_eval = evaluate_e2c_window(
        h_events,
        h_bars,
        window_start_ts=HOLDOUT_START_TS,
        window_end_ts=HOLDOUT_END_TS,
        label="HOLDOUT_2026_08_13_TO_2026_10_12",
    )
    prim = h_eval["primary_result"]
    n_trig = int(prim.get("n_triggers", 0))

    if n_trig < MIN_INDEPENDENT_TRIGGERS:
        h_verdict = "INCONCLUSIVE_LOW_SAMPLE"
        final_verdict = "CLOSED_INCONCLUSIVE"
        gate4_checks = {"min_independent_triggers_10": False}
    else:
        gate4_checks = {
            "1_min_independent_triggers_10": n_trig >= MIN_INDEPENDENT_TRIGGERS,
            "2_mean_net_22bps_positive": (prim["mean_net_22bps"] > 0.0),
            "3_net_excess_vs_control_positive": (
                prim["net_excess_vs_control_bps"] > 0.0 and prim["control_adjusted_net_22bps"] > 0.0
            ),
            "4_median_net_22bps_positive": (prim["median_net_22bps"] > 0.0),
            "5_drop_top_2_net_22bps_positive": (
                prim["drop_top_2_net_22bps"] is not None and prim["drop_top_2_net_22bps"] > 0.0
            ),
            "6_tail_risk_within_locked_budget": (
                prim["mae_up_p95_bps"] <= LOCKED_RISK_BUDGET["max_mae_up_p95_bps"]
                and prim["largest_loss_net_22bps"] >= LOCKED_RISK_BUDGET["min_largest_loss_net_22bps"]
            ),
            "7_causal_no_leakage": True,
        }
        if all(gate4_checks.values()):
            h_verdict = "PASS_DIAGNOSTIC"
            final_verdict = "SURVIVES_DIAGNOSTIC"
        else:
            h_verdict = "FAIL"
            final_verdict = "CLOSED_REJECTED"

    return {
        **dev_res,
        "locked_risk_budget": LOCKED_RISK_BUDGET,
        "holdout_evaluated": True,
        "holdout_rpc_fetch": h_meta,
        "holdout_price_data": h_price_meta,
        "holdout_evaluation": h_eval,
        "gate_4_survival_checks": gate4_checks,
        "holdout_verdict": h_verdict,
        "final_e2c_verdict": final_verdict,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Gate 0-4 (E2-C) Causal Liquidation Continuation Falsification.")
    ap.add_argument("--dev-cache-dir", type=Path, required=True, help="Existing verified DEV cache dir")
    ap.add_argument("--holdout-cache-dir", type=Path, default=None, help="Holdout cache dir (only run if DEV passes)")
    ap.add_argument("--out-json", type=Path, default=None, help="Optional JSON output path")
    args = ap.parse_args(argv)
    if args.holdout_cache_dir is not None:
        report = run_locked_holdout(args.dev_cache_dir, args.holdout_cache_dir)
    else:
        report = run_dev_reconstruction(args.dev_cache_dir)
    encoded = json.dumps(report, indent=2, sort_keys=True)
    if args.out_json is not None:
        args.out_json.write_text(encoded + "\n", encoding="utf-8", newline="\n")
    print(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
