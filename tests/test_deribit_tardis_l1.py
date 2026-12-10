"""Deterministic tests for Tardis.dev Deribit L1 options screen and BS delta hedging."""
from __future__ import annotations

from datetime import datetime, timezone
import gzip
from pathlib import Path
import pytest

from pit_research.deribit_tardis_l1_screen import (
    OptionQuote,
    bs_delta,
    parse_tardis_first_2mb_snapshot,
    simulate_held_to_expiry_option_trade,
)
from pit_research.historical_derivatives import HOUR_MS


def test_bs_delta_boundaries_and_atm():
    d_call = bs_delta(100_000.0, 100_000.0, 28.0 / 365.0, 0.60, is_call=True)
    d_put = bs_delta(100_000.0, 100_000.0, 28.0 / 365.0, 0.60, is_call=False)
    assert 0.50 < d_call < 0.60
    assert d_put == pytest.approx(d_call - 1.0, abs=1e-9)
    assert bs_delta(105_000.0, 100_000.0, 0.0, 0.60, is_call=True) == 1.0
    assert bs_delta(95_000.0, 100_000.0, 0.0, 0.60, is_call=False) == -1.0


def test_parse_tardis_snapshot_and_l1_bid_ask_execution(tmp_path: Path):
    entry_ms = int(datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
    exp_ms = entry_ms + 7 * 24 * HOUR_MS + 8 * HOUR_MS
    csv_txt = (
        "exchange,symbol,timestamp,local_timestamp,type,strike_price,expiration,open_interest,last_price,"
        "bid_price,bid_amount,bid_iv,ask_price,ask_amount,ask_iv,mark_price,mark_iv,underlying_index,underlying_price,delta,gamma,vega,theta,rho\n"
        f"deribit,BTC-8JAN26-100000-C,{entry_ms*1000},{entry_ms*1000+250000},call,100000,{exp_ms*1000},500,0.030,0.029,10,55.0,0.031,12,58.0,0.030,56.5,BTC-8JAN26,100000,0.52,0.0001,50,-100,1\n"
        f"deribit,BTC-8JAN26-100000-P,{entry_ms*1000},{entry_ms*1000+260000},put,100000,{exp_ms*1000},500,0.030,0.029,10,55.0,0.031,12,58.0,0.030,56.5,BTC-8JAN26,100000,-0.48,0.0001,50,-100,-1\n"
        "TRUNCATED_LAST_LINE"
    )
    part = tmp_path / "sample.csv.gz.part"
    part.write_bytes(gzip.compress(csv_txt.encode("utf-8")))

    by_asset, qa = parse_tardis_first_2mb_snapshot(part, "2026-01-01")
    assert qa["btc_two_sided_instruments"] == 2
    assert qa["latency_ms_p50"] == pytest.approx(255.0)

    # Constant spot = 100,000 through expiry -> short straddle collects full bid premium (0.058 BTC = +580 bps) minus fees!
    kl = {entry_ms + h * HOUR_MS: (100_000.0, 100_000.0, 100_000.0, 100_000.0) for h in range(0, 7 * 24 + 10)}
    fn = {}
    c_q = [q for q in by_asset["BTC"] if q.opt_type == "call"][0]
    p_q = [q for q in by_asset["BTC"] if q.opt_type == "put"][0]

    tr_l1 = simulate_held_to_expiry_option_trade([(c_q, -1), (p_q, -1)], entry_ms=entry_ms, klines_1h=kl, funding_1h=fn, use_l1_bid_ask=True)
    tr_mid = simulate_held_to_expiry_option_trade([(c_q, -1), (p_q, -1)], entry_ms=entry_ms, klines_1h=kl, funding_1h=fn, use_l1_bid_ask=False)
    assert tr_l1 is not None and tr_mid is not None
    # L1 half-spread penalty MUST equal exact 20 bps (0.001 + 0.001 coin = 20 bps of notional)
    assert tr_l1["l1_half_spread_bps_notional"] == pytest.approx(20.0)
    assert tr_mid["net_l1_bps_notional"] - tr_l1["net_l1_bps_notional"] == pytest.approx(20.0, abs=0.1)
    assert tr_l1["net_l1_bps_notional"] > 500.0
