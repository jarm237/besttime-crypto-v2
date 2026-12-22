# P5-B1 real Binance ZIP pilot acceptance — 2026-12-22

> **Verdict: `B1_REAL_ARCHIVE_PILOT_PASS_TESTED_FILES_ONLY`** (operator-reported).
> This is **not** blanket B1 source certification, B2 native/archive equivalence or a P2/P4 integration approval. The original Windows ZIP/checksum files and local JSON receipts are on the operator host, not uploaded to this repository. Filename, byte size and SHA256 values below are transcribed from the operator's execution report.
> Tested PR code: `8f31a46d4a21f9549d9fd825a90d5084d45a66df`, branch `feat/p5-b-verified-archive-ingest`.

## First official-source pilot

Host Windows 11 `10.0.26300`, Python 3.14.5; local `tests/test_p5_archive_verified.py`: **44/44 PASS**. Three Binance Vision **USD-M perpetual BTCUSDT trade-price 5-minute kline** ZIPs and three paired `.CHECKSUM` files were downloaded into a dedicated `%TEMP%\besttime-p5-b1-archives` tree outside Native-PIT. User-reported HTTPS origin family:

`https://data.binance.vision/data/futures/um/{monthly|daily}/klines/BTCUSDT/5m/<filename>`

| Source period | File ZIP | Size (bytes) | Observed SHA256 (operator-reported checksum match) |
|---|---|---:|---|
| Monthly 2026-11 | `BTCUSDT-5m-2026-11.zip` | 394,401 | `31f7e716ad098363e4ee8a16a62925e5832cc97d9e856a59149b79d96fccfca8` |
| Daily 2026-11-30 | `BTCUSDT-5m-2026-11-30.zip` | 14,094 | `d12205ec207a3266fb01a3a306222b9e8ab43613c87491fca1ea93a2130d1c7e` |
| Daily 2026-12-01 | `BTCUSDT-5m-2026-12-01.zip` | 13,957 | `8d4e6a7707198f01e2a49e01a3dab018f0f642170204350b44260a1d53239231` |

Original local `download_receipts.json` path: `%TEMP%\besttime-p5-b1-reports\download_receipts.json`; **not independently opened by the assistant**. Preserve original source URL, retrieval timestamp and checksum-file digest for later B1 governance. Locally computed SHA + downloaded checksum agreement establishes file integrity relative to that checksum but does not prove cryptographic authentication of Binance origin in isolation.

## Period-continuity acceptance

| Pilot | Actual 5m bars | Missing within observed span | Missing across file boundary | Header | Unit | Exact duplicates |
|---|---:|---:|---:|---|---|---:|
| Monthly 2026-11 → Daily 2026-12-01 | **8,928 / 8,928** (8,640 + 288) | **0** | **0** | present | millisecond | 0 |
| Daily 2026-11-30 → Daily 2026-12-01 | **576 / 576** (288 + 288) | **0** | **0** | present | millisecond | 0 |

Both CLI invocations exited `0`, `cross_file_gap_pairs=0`, `checksum_matched=true`. The November/December transition **2026-11-30T23:55Z → 2026-12-01T00:00Z** is contiguous in both tested source constructions. The 8,928-bar period spans a completed month plus one day, **not** a 30-day dataset declared prospectively PIT valid.

CLI governance fields: `native_pit_access=NONE`, `har_rv_outcomes_access=NONE`, `p2_statistical_integration=NOT_AUTHORIZED`, `live_trading=DISABLED`. Repository was returned to `main@51f6d469` after testing; no code changes, Native-PIT archive insertion or HAR-RV access were reported.

## Exact approval boundary

- `B1_REAL_ARCHIVE_PILOT_PASS_TESTED_FILES_ONLY` for **these three filenames and this observed content**, including checksums, parser compatibility and two period-continuity checks.
- **No** `NATIVE_PIT` source promotion or verified first-seen timestamp; reconstructed historical chronology does not prove what the system knew at the time.
- **No** overlapping raw Native-PIT OHLCV analysis, comparison of trade-feed level, boundary-return analysis or source equivalence. `B2_OVERLAP=NOT_STARTED`.
- **No** write to live collector evidence, change to P2/P4 or trading authorization.

B2 must read actual verified Native-PIT raw OHLCV capture receipts separately, compare common `(venue, instrument_type, symbol, interval, open_time_ms)` keys, quantify OHLC in bps and base/quote volume differences and inspect the archive→native return boundary. The original operator ZIP/JSON/download receipts should be retained outside the collector root for independent replication.
