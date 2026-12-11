"""Unit tests for Gate 2 (E2) Aave V3 log decoding, causal entry alignment, and clustering."""
from __future__ import annotations

import pytest

from pit_research.e2_aave_liquidation_screen import (
    AAVE_V3_POOL,
    LIQUIDATION_CALL_TOPIC0,
    WETH_ADDRESS,
    WINDOW_START_TS,
    causal_entry_bar_open_s,
    cluster_weth_events,
    decode_liquidation_call_log,
)


def _pad_addr(addr: str) -> str:
    return "0x" + ("0" * 24) + addr.lower().removeprefix("0x")


def _pad_uint(val: int) -> str:
    return f"{val:064x}"


def test_decode_liquidation_call_log() -> None:
    usdc = "0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48"
    user = "0x1111111111111111111111111111111111111111"
    liq = "0x2222222222222222222222222222222222222222"
    debt_raw = 2500 * 10**6          # 2,500 USDC
    col_raw = int(1.5 * 10**18)      # 1.5 WETH

    raw_log = {
        "address": AAVE_V3_POOL,
        "topics": [LIQUIDATION_CALL_TOPIC0, _pad_addr(WETH_ADDRESS), _pad_addr(usdc), _pad_addr(user)],
        "data": "0x" + _pad_uint(debt_raw) + _pad_uint(col_raw) + ("0" * 24) + liq[2:] + _pad_uint(0),
        "blockNumber": hex(26_200_000),
        "blockHash": "0x" + "ab" * 32,
        "blockTimestamp": hex(WINDOW_START_TS + 123),
        "transactionHash": "0x" + "cd" * 32,
        "logIndex": hex(7),
        "removed": False,
    }
    ev = decode_liquidation_call_log(raw_log, finalized_block=26_600_000)
    assert ev["collateral_symbol"] == "WETH"
    assert ev["collateral_amount"] == pytest.approx(1.5)
    assert ev["debt_symbol"] == "USDC"
    assert ev["debt_category"] == "STABLECOIN"
    assert ev["debt_to_cover"] == pytest.approx(2500.0)
    assert ev["liquidator"] == liq
    assert ev["receive_a_token"] is False
    assert ev["finality_status"] == "FINALIZED"


def test_causal_entry_bar_never_starts_before_observation() -> None:
    # Block at 10:00:05 + 12s lag = 10:00:17 -> must enter at 10:01:00 (not 10:00:00!)
    base = 1_791_763_200  # 2026-10-12T00:00:00Z
    assert causal_entry_bar_open_s(base + 5, 12) == base + 60
    # Block at 10:00:48 + 12s lag = 10:01:00 -> exact boundary 10:01:00
    assert causal_entry_bar_open_s(base + 48, 12) == base + 60
    # Block at 10:00:05 + 60s lag = 10:01:05 -> must enter at 10:02:00
    assert causal_entry_bar_open_s(base + 5, 60) == base + 120
    # Zero lookahead invariant across every second of a minute
    for sec in range(60):
        for lag in (12, 36, 60):
            entry = causal_entry_bar_open_s(base + sec, lag)
            assert entry >= base + sec + lag
            assert entry % 60 == 0
            assert entry - 60 < base + sec + lag


def test_cluster_weth_events_merges_cascades() -> None:
    base = WINDOW_START_TS + 1000
    evs = [
        {"collateral_asset": WETH_ADDRESS, "removed": False, "block_timestamp": base, "block_number": 1, "log_index": 0, "collateral_amount": 2.0, "receive_a_token": False, "debt_category": "STABLECOIN", "debt_symbol": "USDC", "block_utc": "t0"},
        {"collateral_asset": WETH_ADDRESS, "removed": False, "block_timestamp": base + 300, "block_number": 2, "log_index": 0, "collateral_amount": 3.0, "receive_a_token": True, "debt_category": "STABLECOIN", "debt_symbol": "USDT", "block_utc": "t1"},
        {"collateral_asset": WETH_ADDRESS, "removed": False, "block_timestamp": base + 5000, "block_number": 3, "log_index": 0, "collateral_amount": 1.0, "receive_a_token": False, "debt_category": "ETH_CORRELATED", "debt_symbol": "WETH", "block_utc": "t2"},
    ]
    cls = cluster_weth_events(evs, gap_s=3600)
    assert len(cls) == 2
    assert cls[0]["event_count"] == 2
    assert cls[0]["total_weth_liquidated"] == pytest.approx(5.0)
    assert cls[1]["event_count"] == 1
