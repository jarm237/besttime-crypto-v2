---
title: "Besttime-Crypto v2 — N1 Native-PIT Dataset & Feature Factory Report"
date: "2026-12-05"
last_verified: "2026-12-06"
phase: "N1_PIT_DATASET_AND_FEATURE_FACTORY"
evidence_root: "pit_evidence_soak_24h"
decision_utc: "2026-12-05T09:10:35.419Z"
research_cycle: "G0_v2.1a_CLOSED_NO_CANDIDATE_FOR_T1"
---

# Besttime-Crypto v2 — N1 Native-PIT Dataset & Feature Factory Report

## 1. Scope & Non-Claims

This report documents **N1**, a strictly read-only Point-in-Time (PIT) canonical dataset builder and feature factory (`pit_research/`) evaluated empirically against the completed 25h 07m soak root (`pit_evidence_soak_24h`).

- **Strictly Read-Only:** Opens `manifest.db` via SQLite URI `?mode=ro` and verifies raw `.body.zst` SHA-256 digests on read. Zero modifications to raw evidence, seals, or frozen G0 v2.1a artifacts.
- **No Predictive Claims:** No significance tests, model training, tuning, backtesting, trading, or G4 activation were run on this 25-hour dataset.
- **No Silent Imputation:** Missing data is never zero-filled or forward-filled; every feature explicitly reports `READY`, `FEATURE_NOT_READY_INSUFFICIENT_HISTORY`, or `FEATURE_NOT_READY_COVERAGE_GAP`.

---

## 2. Implementation Summary (`pit_research/`)

| Module | Responsibility |
|---|---|
| `pit_research/dataset.py` | Read-only SQLite + zstd loader (`build_dataset`), canonical `ObservationRecord` across all 9 Binance streams, payload-semantic `first_seen_at` & append-only `revision_number`, quality flags (`IN_PROGRESS_BAR`, `DUPLICATE_OBSERVATION`, `PAYLOAD_REVISION`, `DELAYED_PUBLICATION`, `PRE_ACTIVATION_LOOKBACK`, `NATIVE_LATE`, `BACKFILLED_NOT_NATIVE_PIT`, `MISSING_CAPTURE`), strict `as_of(decision_ms)` PIT filtering, 5m missing-candle interval detection, and safe JSONL sample export (fails closed inside any directory recognizable as an evidence root). Historical-lookback flags are limited to history-bearing streams rather than current metadata snapshots. |
| `pit_research/features.py` | Strict as-of feature factory (`compute_features_as_of`) producing **69** Price-Only (`spot_*`, `perp_*`) and Derivatives (`funding_*`, `perp_*basis*`, `oi_now_*`, `oi_hist5_*`) features using exclusively native observations with `observed_at <= decision_ms`. A failed capture newer than the latest successful kline response makes otherwise-ready current price features fail closed as `FEATURE_NOT_READY_COVERAGE_GAP`. |
| `pit_research/report.py` | CLI analyzer and sample exporter (`python -m pit_research.report --root .\pit_evidence_soak_24h --export-dir .\pit_research_exports\n1_soak_24h_sample`). |
| `tests/test_pit_research.py` | 6 deterministic PIT and quality validation tests covering availability boundaries, payload-semantic first-seen/revisions, delayed publication, out-of-order captures, internal and unresolved trailing gaps, restart duplicates & `BACKFILLED` exclusion, 8-day synthetic lookback sufficiency, no-future-data leakage, metadata snapshot classification, and cross-evidence-root export guards. |

`pyproject.toml` package discovery includes both `pit_collector*` and
`pit_research*`. A wheel build on 2026-12-06 verified all four N1 modules are
present in the distributable package.

---

## 3. Empirical Analysis of `pit_evidence_soak_24h`

Evaluated strictly read-only at `decision_utc = 2026-12-05T09:10:35.419Z` (`decision_ms = 1796461835419`, latest native receipt in the soak):

### 3.1 Normalized Observation Counts & Coverage by Stream

| Stream ID | Total Canonical Records | Native Success Records | Finalized Records | Non-Dup Finalized | Unique Keys | Exact Repeats (`DUPLICATE`) | Revisions (`PAYLOAD_REVISION`) | In-Progress Bars | Missing Decl. / Failed Attempts |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `spot_kline_5m` | 353 | 345 | 322 | 280 | 280 | 42 | 0 | 23 | 2 / 6 |
| `um_kline_5m` | 375 | 375 | 350 | 302 | 302 | 48 | 0 | 25 | 0 / 0 |
| `um_oi_now` | 301 | 301 | 301 | 301 | 301 | 0 | 0 | 0 | 0 / 0 |
| `um_oi_hist5` | 903 | 903 | 903 | 286 | 285 | 617 | **1** | 0 | 0 / 0 |
| `um_premium` | 301 | 301 | 301 | 301 | 301 | 0 | 0 | 0 | 0 / 0 |
| `um_funding_settled` | 500 | 500 | 500 | 23 | 23 | 477 | 0 | 0 | 0 / 0 |
| `um_funding_config` | 25 | 25 | 25 | 1 | 1 | 24 | 0 | 0 | 0 / 0 |
| `um_exchange_info` | 26 | 26 | 26 | 1 | 1 | 25 | 0 | 0 | 0 / 0 |
| `um_clock` | 25 | 25 | 25 | 25 | 25 | 0 | 0 | 0 | 0 / 0 |
| **Total** | **2,809** | **2,801** | **2,753** | **1,520** | **1,519** | **1,233** | **1** | **48** | **2 / 6** |

*(In `um_funding_settled`, 20 of the 23 unique settlements were pre-activation lookback returned in the initial `limit=20` response and tagged `PRE_ACTIVATION_LOOKBACK`; **3** settlements occurred post-activation: `2026-12-04T16:00Z`, `2026-12-05T00:00Z`, and `2026-12-05T08:00Z`.)*

### 3.2 Empirical OI First-Seen Lag, Upstream Stall, and Live Payload Revision

Three substantive empirical PIT behaviors were observed in `um_oi_hist5` (`/futures/data/openInterestHist`) despite **301/301 (`100%`)** collector HTTP 200 coverage:

1. **Publication Lag (`282` post-activation OI points):**
   - `min`: **20.439s** · `p25`: **320.630s** · `median`: **321.109s** · `p75`: **321.680s** · `p95`: **322.051s** · `max`: **322.233s**
   - **`276 / 282` (`97.87%`)** exceeded 60s lag (not yet published at the `+20s` poll; first observed on the next 5m poll ~321s after `timestamp`).
2. **Upstream Binance OI-History Publication Freeze (90 minutes, 18 missing timestamps):**
   - Across 19 consecutive successful 5m polls (`2026-12-05T00:25:21Z` through `01:55:21Z`), Binance returned frozen timestamps `['00:10:00Z', '00:15:00Z', '00:20:00Z']`.
   - At `02:00:22Z`, Binance jumped directly to `['00:15:00Z', '00:20:00Z', '01:55:00Z']`, leaving **18 missing 5m OI-history points (`2026-12-05T00:25:00Z`–`01:50:00Z`)** unobserved in live `limit=3` polls.
   - During the exact same 90-minute window, `um_oi_now` (`/fapi/v1/openInterest`) continued returning live snapshots (`301/301`, zero gaps).
3. **Live Retroactive Payload Revision Caught (`PAYLOAD_REVISION`):**
   - Point `um_oi_hist5:BTCUSDT:1796436000000` (`2026-12-05T02:00:00.000Z`):
     - **Rev 0** (`first_seen = 2026-12-05T02:05:21.267Z`): `sumOpenInterest = 115,078.990`, `sumOpenInterestValue = 4,988,628,184.904`
     - **Rev 1** (`observed_at = 2026-12-05T02:15:20.954Z`, 10m later): `sumOpenInterest = 115,081.644` (`+2.654 BTC`), `sumOpenInterestValue = 4,988,743,234.7424` (`+$115,049.84`)
   - Both revisions are retained append-only with `first_seen_at = 2026-12-05T02:05:21.267Z`.

### 3.3 Missing 5-Minute Candle Intervals

| Stream | Missing Intervals | Missing Bar Count | Cause |
|---|---|---:|---|
| `spot_kline_5m` | `2026-12-05T03:00:00.000Z` .. `2026-12-05T04:45:00.000Z` | **22** | Consecutive `ConnectTimeout` outages at `04:01:05Z` & `05:01:05Z` exceeding `limit=15` overlap window |
| `um_kline_5m` | None | **0** | 100% hourly coverage (`302` contiguous finalized 5m bars `2026-12-04T07:50Z`–`2026-12-05T08:55Z`) |

---

## 4. Feature Readiness at Soak End (`2026-12-05T09:10:35.419Z`)

Out of **69** defined features:
- **`READY`: 54**
- **`FEATURE_NOT_READY_COVERAGE_GAP`: 12**
- **`FEATURE_NOT_READY_INSUFFICIENT_HISTORY`: 3**

### 4.1 Ready Features (54)
- **Perp Price-Only (21/22 ready):** `perp_ret_5m_latest`, `perp_ret_5m_lag1..3`, `perp_rv_1h` (`8.52e-5`), `perp_rv_4h` (`6.32e-4`), `perp_rv_1d` (`1.194e-2`), `perp_rs_pos_1h/1d`, `perp_rs_neg_1h/1d`, `perp_bv_1h/1d` (`1.089e-2`), `perp_jv_1h/1d` (`1.056e-3`), `perp_rq_1h/1d` (`1.212e-3`), `perp_ret_1h/1d` (`-12.43%`), `perp_ret_1d_neg_part`, `perp_leverage_indicator_1d` (`1.0`).
- **Spot Price-Only (12/22 ready):** `spot_ret_5m_latest`, `spot_ret_5m_lag1..3`, `spot_rv_1h` (`8.34e-5`), `spot_rv_4h` (`6.32e-4`), `spot_rs_pos_1h`, `spot_rs_neg_1h`, `spot_bv_1h`, `spot_jv_1h`, `spot_rq_1h`, `spot_ret_1h`.
- **Derivatives (21/25 ready):**
  - Settled funding (7): `funding_settled_latest` (`-0.00002168`), `funding_settled_lag1` (`+0.00001304`), `funding_settled_lag2` (`+0.00006964`), `funding_settled_avg_1d` (`+0.00002033`), `funding_settled_abs_dev_zero_1d`, `funding_settled_abs_dev_neutral` (`0.00012168`), `funding_settled_change_1` (`-0.00003472`).
  - Premium / Basis (4): `perp_mark_index_basis_bps` (`-5.17 bps`), `perp_spot_kline_basis_bps` (`-3.47 bps`), `perp_funding_predicted_latest` (`-9.2e-7`), `perp_funding_predicted_change_5m` (`+1.73e-6`).
  - OI Now (4): `oi_now_level_btc` (`114,776.95`), `oi_now_log_change_5m`, `oi_now_log_change_1h`, `oi_now_log_change_1d` (`-5.82%`).
  - OI Hist5 (6): `oi_hist5_level_btc` (`114,783.49`), `oi_hist5_level_usd` (`$5.174B`), `oi_hist5_log_change_5m`, `oi_hist5_log_change_1h`, `oi_hist5_first_seen_lag_s` (`321.28s`), `oi_hist5_median_lag_1h_s` (`321.26s`).

### 4.2 Non-Ready Features (15)

| Status | Group | Features | Reason |
|---|---|---|---|
| `FEATURE_NOT_READY_COVERAGE_GAP` (9) | `price_only` | `spot_rv_1d`, `spot_rs_pos_1d`, `spot_rs_neg_1d`, `spot_bv_1d`, `spot_jv_1d`, `spot_rq_1d`, `spot_ret_1d`, `spot_ret_1d_neg_part`, `spot_leverage_indicator_1d` | 22 missing 5m bars (`2026-12-05T03:00Z`–`04:45Z`) inside 24h window (`267/289` bars) |
| `FEATURE_NOT_READY_COVERAGE_GAP` (3) | `derivatives` | `oi_hist5_log_change_1d`, `oi_hist5_median_lag_1d_s`, `oi_hist5_revision_count_1d` | 18 missing 5m OI points (`2026-12-05T00:25Z`–`01:50Z`) due to Binance upstream OI-history freeze (`270/288` or `271/289`) |
| `FEATURE_NOT_READY_INSUFFICIENT_HISTORY` (3) | `price_only` / `derivatives` | `spot_rv_7d`, `perp_rv_7d`, `funding_settled_avg_7d` | 25h native soak cannot satisfy 7d lookback (`302/2017` bars; `3/21` post-activation 8h settlements) |

---

## 5. Storage Footprint, Query Performance & Sample Export

- **Raw Evidence (`pit_evidence_soak_24h`):** `5,300,293 bytes` (~5.05 MiB) for 25h 07m across 9 streams.
- **Read-Only Performance (pure Python stdlib + `zstandard`):**
  - Full canonical build + SHA-256 verification of 1,052 blobs (`2,809` records): **`676.75 ms`**
  - `as_of(decision_ms)` PIT query (`1,520` finalized non-duplicate records): **`0.56 ms`**
  - Full 69-feature snapshot computation: **`3.15 ms`**
- **Derived Sample Dataset (outside evidence roots, Git-ignored):** `pit_research_exports/n1_soak_24h_sample/`
  - `canonical_observations.jsonl`: `1,576` non-duplicate observations (`1,632,568 bytes`, SHA-256 `511da5e5b5e09b99940dc26e03d5d899765f6d164094ddf85ffe273dcef2913e`)
  - `feature_snapshot.json`: all 69 features with statuses, values, and provenance (SHA-256 `2eb1650578ad6ae48f79aad2fc6ed14d8210c0c8350a3078b1e9abfd90d250a7`)
  - `dataset_manifest.json`: provenance & digest index

---

## 6. Offline Validation Tests

All **41/41** tests pass (`pytest -v` in `2.49s`; `0` residual processes):
- `tests/test_acceptance.py`: **22/22 PASS**
- `tests/test_audit_regressions.py`: **13/13 PASS** (including health, daily-seal `00:01Z`, and graceful-shutdown hardening)
- `tests/test_pit_research.py`: **6/6 PASS** (availability boundary, semantic first-seen/revisions, delayed publication & out-of-order captures, missing 5m candles, restart duplicates & `BACKFILLED` exclusion, 8-day synthetic lookback & zero future-data leakage)

---

## 7. Practical Limitations & Next Step Proposal (N2 — Deribit IV / DVOL Integration)

### Current Limitations
1. **Horizon Coverage:** 25h of soak data supports intraday/1d Perp RV and 1d funding features, but HAR weekly (`7d`), monthly (`30d`), and `funding_settled_avg_7d` require ≥7–30 days of continuous native collection.
2. **Upstream Binance `openInterestHist` Volatility:** The observed 90-minute upstream freeze + retroactive revision demonstrates that `um_oi_now` (continuous 5m snapshots) and `um_oi_hist5` (delayed/revisable exchange statistics) must remain distinct feature families; downstream research should never substitute one for the other silently.
3. **Spot vs Perp Overlap Sensitivity:** Because `spot_kline_5m` polls hourly with `limit=15` (only 3 bars of overlap), two consecutive hourly Spot outages produce an unrecoverable native candle gap.

### Proposed N2 — Lean Deribit Options IV / DVOL Integration
To address the mechanism synthesis memo's core `H1 vs H2` control requirement (`funding/OI` controlled for `Options IV / DVOL`) **without** repeating collector audits or infrastructure hardening:

1. **Minimal Collector Extension (Public Read-Only GET Only, Reusing Existing Storage/Sealer/Worker):**
   - Add 2 allowlisted Deribit public REST streams (`https://www.deribit.com/api/v2/public/...`, zero credentials):
     - `deribit_dvol_btc`: `get_volatility_index_data` (or current DVOL snapshot at 5m cadence) — explicit DVOL index series.
     - `deribit_opt_summary_btc`: `get_book_summary_by_currency?currency=BTC&kind=option` (hourly or 15m cadence; inspect payload size & zstd ratio in a 1-call smoke test first).
   - Keep `dvol` strictly separated from derived ATM IV computed from `book_summary` (per Spec v1.0.1 Section 7).
2. **N1-Compatible Normalizer & Feature Group (`pit_research/`):**
   - Extend `pit_research/dataset.py` with read-only parsers for `deribit_dvol_btc` and `deribit_opt_summary_btc` preserving identical PIT invariants (`observed_at = response_received_ms`, semantic first-seen/revisions, quality flags).
   - Add an `options_iv` feature group in `pit_research/features.py`: DVOL level & 1h/1d changes, maturity-interpolated 7d/30d ATM IV (computed strictly from active liquid strikes with explicit bid/ask/OI filters), and `IV^2 - RV_1d` variance-risk-premium proxy — emitting `FEATURE_NOT_READY_COVERAGE_GAP` whenever option surface liquidity or DVOL is missing.
3. **Validation Scope (No Redundant Hardening):**
   - One targeted live Deribit public GET smoke test (verify exact schema, payload bytes, rate headers, and zstd compression) + deterministic offline PIT tests in `tests/test_pit_research.py`. No new collector framework, no production deployment, and no model training until sufficient multi-week native PIT history accumulates.
