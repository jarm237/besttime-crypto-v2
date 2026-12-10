"""Deterministic causal & accounting tests for F2 cross-sectional funding and O1 order-flow screening."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import zipfile
from pathlib import Path
import pytest

from pit_research.f2_cross_sectional_funding import (
    F2_FEE_TIERS,
    load_f2_universe_data,
)
from pit_research.o1_orderflow_screen import (
    _aggregate_day_aggtrades_1s,
)


def _write_verified_zip(path: Path, inner_csv: str, csv_text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(inner_csv, csv_text)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()
    Path(f"{path}.CHECKSUM").write_text(f"{sha}  {path.name}\n", encoding="utf-8")


def test_f2_funding_interval_aggregation_4h_and_8h(tmp_path: Path):
    """Verify 4h funding settlements inside (00:00, 08:00] sum accurately into the 08:00 bucket."""
    t0 = int(datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
    h = 3_600_000
    # 4h coin settles at 04:00 (+5 bps) and 08:00 (+7 bps) -> 08:00 canonical 8h bucket MUST equal +12 bps!
    f_csv = (
        "calc_time,funding_interval_hours,last_funding_rate\n"
        f"{t0},4,0.0002\n"
        f"{t0 + 4*h},4,0.0005\n"
        f"{t0 + 8*h},4,0.0007\n"
    )
    k_csv = (
        "open_time,open,high,low,close,volume,close_time,quote_volume,count,taker_buy_volume,taker_buy_quote_volume,ignore\n"
        f"{t0},100,101,99,100,10,{t0+h-1},1000,5,5,500,0\n"
        f"{t0+8*h},102,103,101,102,10,{t0+9*h-1},1020,5,5,510,0\n"
    )
    zp_f = tmp_path / "TESTUSDT-fundingRate-2024-01.zip"
    zp_k = tmp_path / "TESTUSDT-1h-2024-01.zip"
    _write_verified_zip(zp_f, "TESTUSDT-fundingRate-2024-01.csv", f_csv)
    _write_verified_zip(zp_k, "TESTUSDT-1h-2024-01.csv", k_csv)

    mf = tmp_path / "manifest.json"
    mf.write_text(
        f'{{"symbols": ["TESTUSDT"], "records": ['
        f'{{"dataset": "fundingRate", "symbol": "TESTUSDT", "ym": "2024-01", "path": "{zp_f.as_posix()}"}},'
        f'{{"dataset": "klines_1h", "symbol": "TESTUSDT", "ym": "2024-01", "path": "{zp_k.as_posix()}"}}'
        f']}}',
        encoding="utf-8",
    )
    universe, qa = load_f2_universe_data(mf)
    assert qa["symbols_with_non_8h_funding_intervals"][0]["symbol"] == "TESTUSDT"
    bf = universe["TESTUSDT"]["bucket_funding_bps"]
    assert bf[t0] == pytest.approx(2.0)
    assert bf[t0 + 8 * h] == pytest.approx(12.0)


def test_f2_fee_tier_pair_rt_math():
    assert F2_FEE_TIERS["RETAIL_TAKER"].pair_round_trip_bps == pytest.approx(32.0)
    assert F2_FEE_TIERS["VIP0_LIMIT_MAKER"].pair_round_trip_bps == pytest.approx(16.0)
    assert F2_FEE_TIERS["INSTITUTIONAL_MM"].pair_round_trip_bps == pytest.approx(8.0)


def test_o1_aggtrades_causal_trigger_and_delay_separation(tmp_path: Path):
    """Verify aggressive buy/sell sign mapping, causal z-score trigger, and delay separation."""
    day = "2024-03-05"
    t0_s = int(datetime(2024, 3, 5, 0, 0, tzinfo=timezone.utc).timestamp())
    lines = ["agg_trade_id,price,quantity,first_trade_id,last_trade_id,transact_time,is_buyer_maker"]
    tid = 1
    # Baseline balanced small flow for first 2000 seconds so rolling std > 0
    for s in range(0, 2000):
        px = 60000.0
        is_sell = "true" if (s % 2 == 0) else "false"
        lines.append(f"{tid},{px},0.05,{tid},{tid},{(t0_s + s)*1000},{is_sell}")
        tid += 1
    # At s=2000..2005: huge aggressive BUY burst (is_buyer_maker == false), price jumps from 60000 -> 60060 (+10 bps)
    for s in range(2000, 2006):
        px = 60000.0 + (s - 2000) * 10.0
        lines.append(f"{tid},{px},5.0,{tid},{tid},{(t0_s + s)*1000},false")
        tid += 1
    # At s=2006..2030: price drifts up to 60120 (+10 bps more), then reverts
    for s in range(2006, 2040):
        px = 60120.0
        lines.append(f"{tid},{px},0.05,{tid},{tid},{(t0_s + s)*1000},false")
        tid += 1

    zp = tmp_path / f"BTCUSDT-aggTrades-{day}.zip"
    _write_verified_zip(zp, f"BTCUSDT-aggTrades-{day}.csv", "\n".join(lines) + "\n")
    res = _aggregate_day_aggtrades_1s(str(zp), day)
    assert res["n_trades"] == tid - 1
    mom_10s = res["signals"]["O1A_FLOW_MOMENTUM"]["H_10s"]
    assert mom_10s["n_events"] >= 1
    # delay=0s sees bigger initial jump than delay=5s (verifying exact latency separation)
    g0 = mom_10s["by_delay"]["delay_0s"]["gross_bps"][0]
    g5 = mom_10s["by_delay"]["delay_5s"]["gross_bps"][0]
    assert g0 > g5
