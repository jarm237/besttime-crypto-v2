---
title: "Native-PIT Collector v1.0.1 — Binance Live API Smoke Test Report"
date: "2026-12-04"
collector_version: "pit-collector-1.0.1"
integration_commit: "fd9ccaf8ad61b057ed04fd81a600035c1ef7428d"
evidence_root: "pit_evidence_smoke"
phase_s1_verdict: "PASS"
research_cycle: "G0_v2.1a_CLOSED_NO_CANDIDATE_FOR_T1"
---

# Native-PIT Collector v1.0.1 — Binance Live API Smoke Report (2026-12-04)

## 1. Executive Summary

**Phase S1 Verdict: `PASS`**

All **9/9** configured Binance public read-only GET streams were executed live against real Binance Spot (`https://api.binance.com`) and USDⓈ-M Futures (`https://fapi.binance.com`) endpoints through the unmodified collector CLI (`pit_collector.worker run --allow-network`) on their actual activated UTC schedule without timestamp manipulation, synthetic captures, or API credentials.

- **Evidence Root:** `D:\Workspaces\besttime-crypto-v2\pit_evidence_smoke` (excluded from Git via `.gitignore`)
- **Activation UTC:** `2026-12-04T06:25:17.791Z` (`config_sha256`: `1a6229659d28524e6176b4a5a711fa5479681565cf0bb4d5ee08b3d4ac20f27c`)
- **Active Capture Window:** `2026-12-04T06:25:35Z` to `2026-12-04T07:08:46Z` (**43m 11s** elapsed across 9 five-minute cycles and the full `07:00:00Z`–`07:07:00Z` UTC hourly window)
- **Attempts / Outcomes:** **33** total capture attempts → **32 `SUCCESS`** (`HTTP 200`), **1 `TIMEOUT`** (`ReadTimeout`, automatically recovered on Attempt 2 within the 120s grace window), **0** HTTP errors, **0** decode errors, **0** missing capture declarations, **0** schema drift events.
- **Integrity Verification:** `python -m pit_collector.worker verify --root .\pit_evidence_smoke` exited `0` (**32/32** blob SHA-256 verifications passed; `orphan_blob_count = 0`; `missing_blob_reference_count = 0`).
- **Collector Code Defects Found:** **0** (no code changes required).

---

## 2. Preflight Provenance

| Check | Result |
|---|---|
| Repository & Branch | `D:\Workspaces\besttime-crypto-v2` on `main` |
| `HEAD` / `origin/main` | `fd9ccaf8ad61b057ed04fd81a600035c1ef7428d` (exact match) |
| Build Manifest (`BUILD_MANIFEST_SHA256.txt`) | **16/16 SHA-256 PASS** |
| Offline Test Suite (`pytest -q`) | **28/28 PASS** (22 acceptance + 6 audit regression) |
| Compression Codec | Python `zstandard 0.25.0` (native package, no CLI fallback) |
| Competing Collector Workers | **0** active Python processes prior to start |

---

## 3. Per-Stream Live Capture Results (9/9 Streams)

All 9 streams executed naturally as `NATIVE_REALTIME` on their activated UTC schedule:

| Stream ID | Endpoint | Attempts / Success | First Slot (UTC) | First Receipt (UTC) | HTTP | RTT min–max (ms) | Raw / Zstd (bytes) | Rate-Limit / Content Headers | Drift |
|---|---|---:|---|---|---:|---:|---:|---|---:|
| `um_oi_now` | `/fapi/v1/openInterest` | 9 / 8 (1 `TIMEOUT`) | `06:30:08.000Z` | `06:30:18.286Z` | 200 | 121.59–155.83 | 69 / 78 | `x-mbx-used-weight-1m: 2`, `application/json` | 0 |
| `um_oi_hist5` | `/futures/data/openInterestHist` | 9 / 9 | `06:25:20.000Z` | `06:25:46.674Z` | 200 | 131.34–299.46 | 514 / 194 | `application/json;charset=UTF-8` | 0 |
| `um_premium` | `/fapi/v1/premiumIndex` | 9 / 9 | `06:25:35.000Z` | `06:25:46.794Z` | 200 | 105.35–150.19 | 231 / 171 | `x-mbx-used-weight-1m: 1`, `application/json` | 0 |
| `um_funding_settled` | `/fapi/v1/fundingRate` | 1 / 1 | `07:03:00.000Z` | `07:03:00.684Z` | 200 | 129.85 | 2,521 / 441 | `application/json;charset=UTF-8` | 0 |
| `um_funding_config` | `/fapi/v1/fundingInfo` | 1 / 1 | `07:05:00.000Z` | `07:05:00.932Z` | 200 | 184.17 | 143,280 / 11,269 | `application/json;charset=UTF-8` | 0 |
| `um_exchange_info` | `/fapi/v1/exchangeInfo` | 1 / 1 | `07:07:00.000Z` | `07:07:01.679Z` | 200 | 280.60 | 1,195,696 / 80,687 | `x-mbx-used-weight-1m: 1`, `application/json` | 0 |
| `spot_kline_5m` | `/api/v3/klines` | 1 / 1 | `07:01:05.000Z` | `07:01:06.368Z` | 200 | 124.03 | 2,649 / 899 | `x-mbx-used-weight: 2`, `x-mbx-used-weight-1m: 2` | 0 |
| `um_kline_5m` | `/fapi/v1/klines` | 1 / 1 | `07:01:15.000Z` | `07:01:16.515Z` | 200 | 133.42 | 2,104 / 782 | `x-mbx-used-weight-1m: 1`, `application/json` | 0 |
| `um_clock` | `/fapi/v1/time` | 1 / 1 | `07:00:00.000Z` | `07:00:01.780Z` | 200 | 132.41 | 28 / 37 | `x-mbx-used-weight-1m: 1`, `application/json` | 0 |

### First-Capture Artifact Hashes & Schema Fingerprints

| Stream ID | First Success `raw_payload_sha256` | `schema_fingerprint` |
|---|---|---|
| `um_oi_now` | `9886c2de530d1a145a6bd8a602e361e3c57223ce63feb88d8ff0cdc551449270` | `7181e75b17dad30dda60233c1f97418dd556ff64064238fc8d3f3a8a3ee7f665` |
| `um_oi_hist5` | `1596641562c3010bf0ee9fa09434195e601f4fd35a62269c6dd2c9ce3def5a47` | `b6be534c0624d5b8568b2cf3d702e631477ccad13a0542ff8df62a9a1bf9c559` |
| `um_premium` | `b160506d45cb0b80d70a7f1849fe202f61fd97baa43b3d6f64cfb90fb867bb0f` | `21452ad8684f500cff67fcce611f25e62a0abfa1fd7b1da7ab45c68ffd605037` |
| `um_funding_settled` | `937ed0df39969ae0380d482633079d0215d2b0b26fe9dba21e9119b0d1a2c858` | `ea24f9bd19eb148aa0446a498adb08f5d93992397b5ee0ea46e1ec1bf28555ab` |
| `um_funding_config` | `d0829c861515ddcfe629605e4d2410a88fb426062851ff231d8f3f9125f69969` | `537aa50df746e7cdd474c922c4cfdad87efb93fd71c556ea848a3f5aa7b857b4` |
| `um_exchange_info` | `90090e0cf1e675cd79a06a988f86abf51bc32649df89587018bce66c9364c4ed` | `f5f208b5a02232afccc3569d98b7c51eb698e0d0755332f8a3edf9457a433ba4` |
| `spot_kline_5m` | `009932edb87ecc81421b9ed8e8ffa2a858709cb76e8453c26f8c98f5429317ff` | `864d6a8c5f2bf1725b30a9ea47b26035d7f5356f3ba33ab14538993ea7b8b1f0` |
| `um_kline_5m` | `67218afaad852733d0c8cb04785e0e2fc71cc75de5fbe55c4bafe6ef402e7f94` | `864d6a8c5f2bf1725b30a9ea47b26035d7f5356f3ba33ab14538993ea7b8b1f0` |
| `um_clock` | `87719ac82da2bd0664ff312ede21abb54bedee2486ca6c43b78078bf780ec114` | `a6a32949431278356e779f7910e38a0880d3e277e9b7b2f636dda5cd0c85aa48` |

---

## 4. Payload Semantics & Operational Verification

### 4.1 Real Timeout & Automatic Retry Recovery (Observed Live)

On `um_oi_now` scheduled slot `2026-12-04T06:30:08.000Z`, a live transient `ReadTimeout` occurred and was recovered cleanly within the 120s grace window without overwriting Attempt 1:

| Attempt | Capture ID | Status | Request Started (UTC) | Response Received (UTC) | RTT (ms) | Error / SHA-256 |
|---:|---|---|---|---|---:|---|
| 1 | `649b2a70-4ce3-46ff-9dc9-c1560de9c3f0` | `TIMEOUT` | `06:30:08.874Z` | `06:30:16.911Z` | 8,036.61 | `ReadTimeout` (`raw_payload_sha256=null`) |
| 2 | `613bf48f-d558-4616-89da-a17a10b51c14` | `SUCCESS` | `06:30:18.154Z` | `06:30:18.286Z` | 132.57 | `HTTP 200`, `9886c2de...51449270` |

### 4.2 Clock Check (`um_clock` → `clock_checks`)

- `clock_check_id`: `89972b17-665b-4b1a-9da4-708ff3928351` (linked to capture `e99be9af-dd8f-4bc1-8bb1-b7c32236f778`)
- `request_started_utc`: `2026-12-04T07:00:01.648Z`
- `response_received_utc`: `2026-12-04T07:00:01.780Z`
- `server_time_utc`: `2026-12-04T06:59:58.930Z`
- `rtt_ms`: **132.41 ms**
- `offset_midpoint_ms`: **`-2784.0 ms`** (`offset_error_bound_ms = 66.20 ms`)
- **Operational Observation:** The local Windows host clock is approximately **2.78 seconds ahead** of Binance server time (consistent with `http_date_header` values across all streams). This did not break capture integrity or kline finalization (hourly kline slots run at `:01:05Z` and `:01:15Z`, well away from 5m candle boundaries), but Windows time synchronization (`w32tm`) should be checked and tightened before any production deployment.

### 4.3 Kline Raw Preservation vs Finalized-Bar View (`final_klines`)

| Stream ID | `request_started_utc` | Raw Bars Stored | `final_klines()` Bars | Last Raw Bar (In-Progress) | Last Finalized Bar |
|---|---|---:|---:|---|---|
| `spot_kline_5m` | `2026-12-04T07:01:06.244Z` | 15 | **14** | `07:00:00Z`–`07:04:59.999Z` | `06:55:00Z`–`06:59:59.999Z` |
| `um_kline_5m` | `2026-12-04T07:01:16.382Z` | 15 | **14** | `07:00:00Z`–`07:04:59.999Z` | `06:55:00Z`–`06:59:59.999Z` |

Both Spot and USDⓈ-M kline streams preserved all 15 raw candles untouched in zstd blobs while `final_klines()` excluded the open `07:00:00Z`–`07:04:59.999Z` bar.

### 4.4 Funding & Exchange Info Payload Checks

- **`um_funding_config` (`/fapi/v1/fundingInfo`):** Returned a non-empty JSON array of **838** symbol entries (`143,280` raw bytes → `11,269` zstd bytes). Included `BTCUSDT` (`adjustedFundingRateCap: "0.00300"`, `adjustedFundingRateFloor: "-0.00300"`, `fundingIntervalHours: 8`, `disclaimer: true`, `updateTime: null`). Heterogeneous `updateTime` (`int` vs `null` across entries) was cleanly handled by `schema_fp`.
- **`um_funding_settled` (`/fapi/v1/fundingRate`):** Returned **20** settled BTCUSDT funding records (`fundingTime` range `1795795200003` to `1796342400006`; latest `fundingRate: "0.00007848"`, `rateType: "Regular"`).
- **`um_exchange_info` (`/fapi/v1/exchangeInfo`):** Returned full exchange metadata with **961** symbols (`BTCUSDT` present with `status: "TRADING"`, 7 filters). Raw `1,195,696` bytes compressed to **`80,687` bytes** (~14.8× zstd compression).

### 4.5 OI History First-Seen & Publication Lag (`oi_history_first_seen`)

Across 9 five-minute polls of `um_oi_hist5` (`limit=3`), **11** distinct 5-minute OI timestamps (`06:10:00Z` through `07:00:00Z`) were observed with **0 revisions** (`observed_versions_count = 1` for every timestamp):

| OI Timestamp (UTC) | `first_seen_received_utc` | Observed Lag vs `timestamp` (s) | Observed Versions | Note |
|---|---|---:|---:|---|
| `2026-12-04T06:10:00.000Z` | `06:25:46.674Z` | 946.674 | 1 | Pre-activation lookback in initial `limit=3` |
| `2026-12-04T06:15:00.000Z` | `06:25:46.674Z` | 646.674 | 1 | Pre-activation lookback in initial `limit=3` |
| `2026-12-04T06:20:00.000Z` | `06:25:46.674Z` | 346.674 | 1 | Pre-activation lookback in initial `limit=3` |
| `2026-12-04T06:25:00.000Z` | `06:30:20.599Z` | 320.599 | 1 | Not yet published at `06:25:46Z` poll |
| `2026-12-04T06:30:00.000Z` | `06:30:20.599Z` | 20.599 | 1 | Published before `+20s` poll |
| `2026-12-04T06:35:00.000Z` | `06:40:21.700Z` | 321.700 | 1 | Not yet published at `06:35:20Z` poll |
| `2026-12-04T06:40:00.000Z` | `06:45:20.264Z` | 320.264 | 1 | Not yet published at `06:40:21Z` poll |
| `2026-12-04T06:45:00.000Z` | `06:45:20.264Z` | 20.264 | 1 | Published before `+20s` poll |
| `2026-12-04T06:50:00.000Z` | `06:55:21.417Z` | 321.417 | 1 | Not yet published at `06:50:20Z` poll |
| `2026-12-04T06:55:00.000Z` | `07:00:22.066Z` | 322.066 | 1 | Not yet published at `06:55:21Z` poll |
| `2026-12-04T07:00:00.000Z` | `07:00:22.066Z` | 22.066 | 1 | Published before `+20s` poll |

Live observation directly validates the Native-PIT design rationale: Binance's 5m `openInterestHist` publication frequently lags past `:00:20`, causing real first-seen availability to fall either near `+20s` or on the next `+5m` poll (~`+320s`), and producing 3 byte-identical consecutive payloads that were cleanly deduplicated by content-addressed storage (`32` successful captures → `29` unique `.body.zst` blobs).

---

## 5. Health, Verification & Storage Footprint

- **`worker.py health --root .\pit_evidence_smoke`:**
  - `total = 33`, `status_counts = {"SUCCESS": 32, "TIMEOUT": 1}`, `clock_checks = 1`
  - `rtt_median_ms = 133.69 ms`, `rtt_p95_ms = 299.46 ms`
  - `orphan_blob_count = 0`, `missing_blob_reference_count = 0`
  - All 8 streams with `expected_overdue_slots >= 1` achieved **`100.0%` on-time success** (`um_exchange_info` slot `07:07:00Z` had `ontime_success_slots = 1` and was still within its `grace + retry_budget` window at `07:08:35Z`).
- **`worker.py verify --root .\pit_evidence_smoke`:** `{"days": 0, "captures": 0, "clock_checks": 0, "blobs": 32}` (Exit `0`; `days: 0` is expected because UTC day `2026-12-04` has not completed yet — daily seals are gated until `D+1 00:01:00 UTC`).
- **Storage Footprint:**
  - Unique zstd blobs: **29** (**97,424 bytes** compressed)
  - SQLite `manifest.db`: **110,592 bytes** (`manifest.db-wal`: **0 bytes**)
  - Total `pit_evidence_smoke/` size: **246,427 bytes** (~240.6 KiB)

## 6. Gate Decision

**Phase S1 = `PASS`**. `pit_evidence_smoke/` is preserved untouched. Cleared to proceed to Phase S2 (`pit_evidence_soak`) in a separate evidence root.
