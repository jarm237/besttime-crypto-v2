"""Deterministic unit tests for Gate 1 E2-C causal rolling-sum trigger, cooldown, same-block, and bar alignment."""
from __future__ import annotations

import pytest

from pit_research.e2_aave_liquidation_screen import WETH_ADDRESS, causal_entry_bar_open_s
from pit_research.e2c_causal_continuation import (
    DEV_END_TS,
    DEV_START_TS,
    detect_causal_weth_triggers,
    short_trade_metrics_bps,
)


def _ev(block_num: int, ts: int, log_idx: int, weth: float, *, removed: bool = False, finality: str = "FINALIZED") -> dict:
    return {
        "collateral_asset": WETH_ADDRESS,
        "collateral_amount": weth,
        "block_number": block_num,
        "block_timestamp": ts,
        "tx_hash": f"0x{block_num:064x}",
        "log_index": log_idx,
        "removed": removed,
        "finality_status": finality,
        "receive_a_token": False,
        "debt_category": "STABLECOIN",
        "debt_symbol": "USDC",
    }


def test_causal_trigger_same_block_no_duplicates_and_exact_crossing_log() -> None:
    t0 = DEV_START_TS + 10_000
    evs = [
        # Block 100: 4 + 4 = 8 WETH (< 10 -> no trigger)
        _ev(100, t0, 1, 4.0),
        _ev(100, t0, 2, 4.0),
        # Block 101 (+12s): 3 events in same block -> 8 + 1.5 = 9.5, + 2.0 = 11.5 (crossing at log_idx=5!), + 5.0 = 16.5
        # Must produce EXACTLY ONE trigger anchored at block 101 with crossing_log_index=5
        _ev(101, t0 + 12, 3, 1.5),
        _ev(101, t0 + 12, 5, 2.0),
        _ev(101, t0 + 12, 9, 5.0),
    ]
    trigs = detect_causal_weth_triggers(evs, window_start_ts=DEV_START_TS, window_end_ts=DEV_END_TS)
    assert len(trigs) == 1
    assert trigs[0]["block_number"] == 101
    assert trigs[0]["crossing_log_index"] == 5
    assert trigs[0]["previous_rolling_weth"] == pytest.approx(8.0)
    assert trigs[0]["current_rolling_weth"] == pytest.approx(16.5)


def test_causal_trigger_cooldown_and_rearm_rules() -> None:
    t0 = DEV_START_TS + 20_000
    evs = [
        # Trigger 1 at t0 (12 WETH) -> cooldown until t0 + 3600
        _ev(1, t0, 0, 12.0),
        # At t0 + 1800: rolling still 12 >= 10 -> no trigger
        _ev(2, t0 + 1800, 0, 15.0),
        # At t0 + 4000 (> cooldown, > 3600 after ev1 so ev1 expired, BUT ev2=15 still in 60m window!)
        # prev_rolling = 15 >= 10 -> NOT re-armed -> MUST NOT trigger!
        _ev(3, t0 + 4000, 0, 11.0),
        # At t0 + 8000 (both ev2 at +1800 and ev3 at +4000 are > 3600s old -> rolling fell to 0 < 10 -> re-armed!)
        _ev(4, t0 + 8000, 0, 10.5),
    ]
    trigs = detect_causal_weth_triggers(evs, window_start_ts=DEV_START_TS, window_end_ts=DEV_END_TS)
    assert [t["block_number"] for t in trigs] == [1, 4]


def test_causal_trigger_ignores_unfinalized_and_removed() -> None:
    t0 = DEV_START_TS + 5000
    evs = [
        _ev(1, t0, 0, 20.0, removed=True),
        _ev(2, t0 + 12, 0, 20.0, finality="UNFINALIZED_OR_UNKNOWN"),
        _ev(3, t0 + 24, 0, 5.0),
    ]
    trigs = detect_causal_weth_triggers(evs, window_start_ts=DEV_START_TS, window_end_ts=DEV_END_TS)
    assert trigs == []


def test_short_return_and_upward_mae_and_bar_alignment() -> None:
    base = DEV_START_TS + 3600
    # Block at base + 1, lag 60s -> t_obs = base + 61 -> first bar >= base + 61 is base + 120!
    assert causal_entry_bar_open_s(base + 1, 60) == base + 120
    # Short entry at 2000, spikes up to 2020 (+100 bps adverse), exits at 1980 (+100 bps short gross profit)
    bars = {
        base + 0: (2000.0, 2010.0, 1995.0, 2005.0),
        base + 60: (2005.0, 2020.0, 1990.0, 1995.0),
        base + 120: (1995.0, 2000.0, 1980.0, 1985.0),
        base + 180: (1980.0, 1990.0, 1975.0, 1982.0),
    }
    m = short_trade_metrics_bps(bars, base, horizon_min=3)
    assert m is not None
    assert m["short_gross_bps"] == pytest.approx(100.0)
    assert m["adverse_excursion_up_bps"] == pytest.approx(100.0)
    assert m["short_mae_signed_bps"] == pytest.approx(-100.0)
