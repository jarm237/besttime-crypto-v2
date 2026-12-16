"""P3 Native-PIT kline reader regression with local sqlite + zstd blobs only."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import zipfile

import pytest

from pit_collector.compression import compress
from pit_collector.config import Stream
from pit_collector.storage import Storage
from pit_research.native_pit_bars import load_native_pit_bars
from pit_research.p2_contracts import MarketRiskBriefRequest, StressGridRequest
from pit_research.p2_engine import (
    build_market_risk_brief, build_objective_stress_grid, load_shared_market_snapshot,
)
from pit_research.risk_contract import InstrumentIdentity, format_utc_ms


BTC = InstrumentIdentity("binance_um", "usd_m_perpetual", "BTCUSDT")
ETH = InstrumentIdentity("binance_um", "usd_m_perpetual", "ETHUSDT")
SPOT = InstrumentIdentity("binance_spot", "spot", "BTCUSDT")
BASE = int(datetime(2026, 12, 16, tzinfo=timezone.utc).timestamp() * 1000)
BAR = 300_000


def candle(t: int, close: str = "100") -> list:
    return [t, "100", "110", "95", close, "1", t + BAR - 1, "100", 1, "1", "1", "0"]


def _add(root: Path, bars: list[list], *, symbol: str = "BTCUSDT",
         stream_id: str = "um_kline_5m", source: str = "binance_um",
         origin: str = "NATIVE_REALTIME", received: int | None = None,
         interval: str = "5m", endpoint: str | None = None) -> None:
    is_spot = source == "binance_spot"
    stream = Stream(
        stream_id=stream_id, source=source,
        host="https://api.binance.com" if is_spot else "https://fapi.binance.com",
        path=endpoint or ("/api/v3/klines" if is_spot else "/fapi/v1/klines"),
        params={"symbol": symbol, "interval": interval, "limit": 15},
        cadence_s=3600, offset_s=65,
    )
    received = received if received is not None else BASE + BAR + 1200
    body = json.dumps(bars).encode()
    with Storage(root) as storage:
        storage.save(
            stream, "c" * 64, slot_ms=received, attempt_no=1,
            origin=origin, status="SUCCESS", body=body, parsed=bars,
            request_started_ms=received - 100, response_received_ms=received,
            rtt_ms=100, inserted_ms=received,
        )


def test_native_kline_closed_causal_first_seen_and_open_bar(tmp_path: Path) -> None:
    # Initial response contains one closed and one still-in-progress candle.
    _add(tmp_path, [candle(BASE), candle(BASE + BAR, "105")], received=BASE + BAR + 1200)
    # Later response changes old OHLC (must NOT overwrite earliest) and adds a
    # genuinely closed later bar.
    _add(tmp_path, [candle(BASE, "103"), candle(BASE + BAR, "105")], received=BASE + 2 * BAR + 1200)
    stamp = format_utc_ms(BASE + 3 * BAR)
    bars = load_native_pit_bars(BTC, tmp_path, stamp, lookback_days=1)
    assert bars is not None
    assert [b.open_time_ms for b in bars.bars] == [BASE, BASE + BAR]
    assert bars.bars[0].close == 100.0  # earliest observed close is authoritative
    assert bars.bars[1].close == 105.0
    assert bars.bar_available_at_ms == (BASE + BAR + 1200, BASE + 2 * BAR + 1200)
    assert bars.data_provenance == "NATIVE_PIT_OBSERVED"


def test_native_only_builds_fresh_price_and_stress_without_archive(tmp_path: Path) -> None:
    _add(tmp_path, [candle(BASE), candle(BASE + BAR, "105")], received=BASE + 2 * BAR + 1100)
    request = MarketRiskBriefRequest(
        instrument=BTC, as_of_utc=format_utc_ms(BASE + 3 * BAR),
        horizon="24H", historical_replay_mode=False, lookback_days=1,
    )
    snap = load_shared_market_snapshot(request, evidence_root=tmp_path)
    assert snap.reference_price == 105.0
    assert snap.freshness_status == "FRESH"
    assert snap.reference_price_provenance == "NATIVE_PIT_LAST_CLOSED_BAR_CLOSE"
    assert snap.bar_availability_utc[-1] == format_utc_ms(BASE + 2 * BAR + 1100)
    assert snap.data_provenance == "NATIVE_PIT_OBSERVED"
    brief = build_market_risk_brief(request, snap)
    assert brief.overall_validity == "VALID"
    assert brief.historical_excursion_block.status == "INSUFFICIENT_DATA"
    stress = build_objective_stress_grid(
        StressGridRequest(
            snapshot_digest=snap.snapshot_digest, instrument=BTC,
            as_of_utc=snap.as_of_utc, horizon="24H",
        ), snap, market_brief=brief,
    )
    assert stress.stress_grid_block.status == "VALID"
    assert len(stress.stress_grid_block.data["rows"]) == 8


def test_strict_asset_source_endpoint_interval_and_native_origin(tmp_path: Path) -> None:
    stamp = format_utc_ms(BASE + 3 * BAR)
    _add(tmp_path, [candle(BASE)], symbol="ETHUSDT", stream_id="um_kline_5m_ETHUSDT")
    _add(tmp_path, [candle(BASE)], symbol="BTCUSDT", stream_id="um_kline_5m_malformed",
         interval="15m", received=BASE + BAR + 1300)
    _add(tmp_path, [candle(BASE)], symbol="BTCUSDT", stream_id="um_kline_5m_backfill",
         origin="BACKFILLED", received=BASE + BAR + 1400)
    assert load_native_pit_bars(BTC, tmp_path, stamp, lookback_days=1) is None
    eth = load_native_pit_bars(ETH, tmp_path, stamp, lookback_days=1)
    assert eth is not None and len(eth.bars) == 1
    assert eth.instrument == ETH
    # BTC spot is a different market; cannot inherit USD-M candles.
    assert load_native_pit_bars(SPOT, tmp_path, stamp, lookback_days=1) is None


def test_missing_native_does_not_take_reference_from_archive(tmp_path: Path) -> None:
    archive = tmp_path / "research"
    folder = archive / "n5_historical_dev" / "archives" / "um_kline_5m"
    folder.mkdir(parents=True)
    zip_path = folder / "BTCUSDT-5m-2026-12.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("BTCUSDT-5m-2026-12.csv",
                    ",".join(str(x) for x in candle(BASE + BAR, "106")) + "\n")
    with Storage(tmp_path / "pit"):
        pass
    req = MarketRiskBriefRequest(
        instrument=BTC, as_of_utc=format_utc_ms(BASE + 3 * BAR),
        horizon="24H", historical_replay_mode=False, lookback_days=1,
    )
    snap = load_shared_market_snapshot(
        req, evidence_root=tmp_path / "pit", exports_root=archive,
    )
    assert snap.reference_price is None
    assert snap.freshness_status == "MISSING"


def test_stale_native_never_falls_back_to_newer_archive_bar(tmp_path: Path) -> None:
    pit = tmp_path / "pit"
    _add(pit, [candle(BASE)], received=BASE + BAR + 1200)
    archive = tmp_path / "research"
    folder = archive / "n5_historical_dev" / "archives" / "um_kline_5m"
    folder.mkdir(parents=True)
    with zipfile.ZipFile(folder / "BTCUSDT-5m-2026-12.zip", "w") as zf:
        zf.writestr("BTCUSDT-5m-2026-12.csv",
                    ",".join(str(x) for x in candle(BASE + 4 * BAR, "106")) + "\n")
    req = MarketRiskBriefRequest(
        instrument=BTC, as_of_utc=format_utc_ms(BASE + 6 * BAR),
        horizon="24H", historical_replay_mode=False,
        max_data_age_seconds=1, lookback_days=1,
    )
    snap = load_shared_market_snapshot(req, evidence_root=pit, exports_root=archive)
    assert snap.reference_price is None
    assert snap.freshness_status == "STALE"
    assert snap.bars[-1].close == 100.0


def test_archive_supplement_keeps_mixed_label_and_native_price(tmp_path: Path) -> None:
    pit = tmp_path / "pit"
    _add(pit, [candle(BASE), candle(BASE + BAR, "105")], received=BASE + 2 * BAR + 1200)
    archive = tmp_path / "research"
    folder = archive / "n5_historical_dev" / "archives" / "um_kline_5m"
    folder.mkdir(parents=True)
    with zipfile.ZipFile(folder / "BTCUSDT-5m-2026-12.zip", "w") as zf:
        zf.writestr("BTCUSDT-5m-2026-12.csv",
                    ",".join(str(x) for x in candle(BASE - BAR, "101")) + "\n")
    req = MarketRiskBriefRequest(
        instrument=BTC, as_of_utc=format_utc_ms(BASE + 3 * BAR),
        horizon="24H", historical_replay_mode=False, lookback_days=1,
    )
    snap = load_shared_market_snapshot(req, evidence_root=pit, exports_root=archive)
    assert snap.reference_price == 105.0
    assert snap.data_provenance == "NATIVE_PIT_WITH_HISTORICAL_NON_NATIVE_PIT_ARCHIVE"
    assert [b.open_time_ms for b in snap.bars] == [BASE - BAR, BASE, BASE + BAR]
    assert "local_binance_5m_zip_archives" in snap.source_identities[0]


def test_verified_blob_hash_corruption_is_not_silently_accepted(tmp_path: Path) -> None:
    _add(tmp_path, [candle(BASE)])
    import sqlite3
    con = sqlite3.connect(tmp_path / "manifest.db")
    try:
        name = con.execute("SELECT raw_blob_path FROM captures LIMIT 1").fetchone()[0]
    finally:
        con.close()
    (tmp_path / name).write_bytes(compress(b"[]"))
    with pytest.raises(IOError, match="SHA-256 mismatch"):
        load_native_pit_bars(BTC, tmp_path, format_utc_ms(BASE + 3 * BAR), lookback_days=1)
