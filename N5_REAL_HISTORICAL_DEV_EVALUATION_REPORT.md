# N5 Real Historical DEV Data & Price-Only Baseline Evaluation Report

- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **Phase:** `N5 — Real Historical DEV Data & Baseline Evaluation`
- **G0 v2.1a Status:** `CLOSED / NO_CANDIDATE_FOR_T1` (unchanged; zero frozen artifacts modified)
- **Historical Data Provenance:** `HISTORICAL_NON_NATIVE_PIT_DEV` (official `https://data.binance.vision` monthly archives; strictly separate from native-PIT evidence roots)
- **DEV Window Evaluated:** `2020-01-01` through `2023-12-31` UTC (`2024–2026` strictly excluded and programmatically blocked)
- **Confirmatory Tests Executed:** `False` (descriptive historical DEV evaluation only)
- **Independent OOS / G4 / Trading:** `NOT_STARTED` / `DISABLED`

---

## 1. Three-Level Validation Separation

| Validation Level | Status | Scope & Honest Boundary |
|---|---|---|
| **1. Engineering Correctness** | **PASS** | `97/97` official Binance Vision `.CHECKSUM` SHA-256 digests verified; strict 13-digit ms timestamp validation; fail-closed gap/anomaly handling; causal `00:05:00Z` target-start correction; `82/82` deterministic offline tests PASS. |
| **2. Historical DEV Forecasting Performance** | **EVALUATED (Exploratory Only)** | All six fixed N3 baselines (`B0`–`B5`) fitted and evaluated chronologically on real `2020–2023` BTCUSDT `1d` and `3d` realized variance (`um_kline_5m` primary; `spot_kline_5m` cross-market diagnostic). Zero parameter sweeps, zero tuning, zero confirmatory p-values. |
| **3. Independent Native-PIT / OOS Effectiveness** | **NOT YET EVALUATED** | No prospective native-PIT OOS window has been evaluated. No predictive-edge or economic-profitability claims are made (`PREDICTIVE_EDGE: NOT_CONFIRMED`, `ECONOMIC_EFFECTIVENESS: NOT_EVALUATED`, `G4: NOT_STARTED`). |

---

## 2. Historical Data Provenance & Archive Quality Audit

### Official Source Controls

- **Source:** `https://data.binance.vision` monthly 5m kline ZIP archives + official `.CHECKSUM` files.
- **Storage Location (outside native-PIT evidence roots and Git-ignored):**
  - Archives: `pit_research_exports/n5_historical_dev/archives/{um_kline_5m,spot_kline_5m}/`
  - Provenance Manifest: `pit_research_exports/n5_historical_dev/dev_dataset_provenance_manifest.json` (`SHA-256: cd64192aa84715493e9e7d539a83c6ed3858533bb826502ec1a4e65cdbae3db8`)
  - Evaluation Output: `pit_research_exports/n5_historical_dev/n5_dev_baseline_evaluation.json` (`SHA-256: 9d9fb356eee7458bd545b3cde80d2be62993cfd8b3be3fd2f9fd6867a0e4b54c`)
- **2022 Q1 Pilot Gate:** Passed (`2021-12`..`2022-04`, `10/10` checksums verified, all 6 baselines fitted cleanly on Perp & Spot) prior to expanding to `2020–2023`.
- **2019-12 Warmup Discovery:** Official `um_kline_5m/BTCUSDT-5m-2019-12.zip` and `.CHECKSUM` return **HTTP 404** on `data.binance.vision` (USD-M Futures monthly 5m archives begin at `2020-01`). Therefore `2020-01` serves as the 30-day HAR warmup for `um_kline_5m` (first 30d-ready decision: `2020-02-01T00:05:00Z`), while `spot_kline_5m` publishes `2019-12` (`HTTP 200`, 49 months downloaded).
- **Explicit Historical Availability Assumption:** Historical rows are tagged `capture_origin="BACKFILLED"`, `source_provenance="HISTORICAL_NON_NATIVE_PIT_DEV"`, and `data_quality_flags=("BACKFILLED_NOT_NATIVE_PIT", "HISTORICAL_ASSUMED_AVAILABILITY_NOT_NATIVE_OBSERVED")`. Assumed availability uses `HOURLY_COLLECTOR_SCHEDULE_MIRROR_CONSERVATIVE` (`next_utc_hour(close_time) + 65s` Spot / `+ 75s` Perp), kept explicitly distinct from native `response_received_ms`.

### Archive QA Summary (`97 / 97` Official Checksums PASS)

| Metric | `um_kline_5m` (BTCUSDT Perp) | `spot_kline_5m` (BTCUSDT Spot) |
|---|---|---|
| Range Downloaded | `2020-01` .. `2023-12` (`48` months) | `2019-12` .. `2023-12` (`49` months) |
| Official `.CHECKSUM` Verified | `48 / 48` PASS | `49 / 49` PASS |
| Expected 5m Bars | `420,768` | `429,696` |
| Valid 5m Bars Retained | `420,768` (`100.000%`) | `429,226` (`99.891%`) |
| Missing 5m Bars (unfilled) | `0` | `470` across `16` outage intervals (`13` months) |
| Exact / Conflicting Duplicates | `0` / `0` | `0` / `0` |
| Non-Monotonic / Misaligned 5m | `0` / `0` | `0` / `0` |
| Unexpected `close_time` Candles (rejected fail-closed) | `0` | **`8`** |
| Invalid / Non-Positive Prices | `0` | `0` |

#### Forensic Record of 8 Real Binance Spot `close_time` Anomalies (Rejected Fail-Closed)

Every rejected Spot candle immediately preceded an exchange matching-engine halt or maintenance window, including one **negative-duration candle** where `close_time < open_time`:

| Year-Month | `open_utc` | `close_utc` | `close - open` (`ms`) | Associated Outage Window |
|---|---|---|---|---|
| `2020-02` | `2020-02-19T11:35:00.000Z` | `2020-02-19T11:35:32.286Z` | `32,286` | `71` missing bars (`11:35Z`..`17:25Z`) |
| `2020-03` | `2020-03-04T09:20:00.000Z` | `2020-03-04T09:21:46.694Z` | `106,694` | `26` missing bars (`09:20Z`..`11:25Z`) |
| `2020-12` | `2020-12-21T14:05:00.000Z` | `2020-12-21T13:47:20.521Z` | **`-1,059,479`** | `47` missing bars (`14:05Z`..`17:55Z`) |
| `2021-02` | `2021-02-11T03:40:00.000Z` | `2021-02-11T03:40:54.773Z` | `54,773` | `16` missing bars (`03:40Z`..`04:55Z`) |
| `2021-04` | `2021-04-25T04:00:00.000Z` | `2021-04-25T04:00:58.146Z` | `58,146` | `57` missing bars (`04:00Z`..`08:40Z`) |
| `2021-08` | `2021-08-13T01:55:00.000Z` | `2021-08-13T01:59:59.000Z` | `299,000` | `55` missing bars (`01:55Z`..`06:25Z`) |
| `2021-12` | `2021-12-24T04:55:00.000Z` | `2021-12-24T04:59:54.362Z` | `294,362` | `1` missing bar (`04:55Z`) |
| `2023-03` | `2023-03-24T12:35:00.000Z` | `2023-03-24T12:39:41.646Z` | `281,646` | `17` missing bars (`12:35Z`..`13:55Z`) |

---

## 3. Forecast Timing Audit & Minimal DEV Correction (Section 4)

### Exact Conflict Identified

Inspecting N3 [`pit_research/targets.py`](file:///d:/Workspaces/besttime-crypto-v2/pit_research/targets.py) against N4's locked `decision_at = 00:05:00.000Z` revealed a **5-minute causal boundary conflict**:

- In N3 `build_forecast_panel()`, `target_start` was computed as `(decision_at // DAY_MS) * DAY_MS` (`00:00:00.000Z`).
- When paired with N4's `decision_at = 00:05:00.000Z`, that would forecast the calendar day `[00:00:00Z .. 23:59:59.999Z]` whose first 5m bar `[00:00:00Z .. 00:04:59.999Z]` had already closed before `decision_at`.
- Meanwhile, trailing daily HAR features (`prev_day = [D-1 00:00:00Z .. D-1 23:59:59.999Z]`) become available at `D 00:01:05Z` (Spot) / `D 00:01:15Z` (Perp) in native hourly operation — strictly **before** `00:05:00Z`.

### Minimal Documented Correction for DEV

Added an explicit optional flag `enforce_causal_target_start: bool = False` to `build_forecast_panel()` (default `False` to preserve legacy N3 unit-test contracts; N4's contract is untouched):

- With `enforce_causal_target_start=True` (used for all N5 DEV runs):
  - `decision_at = YYYY-MM-DDT00:05:00.000Z`
  - Trailing HAR features use completed UTC calendar days ending `23:59:59.999Z` (`feature_available_at = 00:01:15Z <= decision_at`).
  - Target is the strictly future **rolling-horizon** realized variance `[00:05:00.000Z .. +h*24h - 1ms]` (`288` returns for `1d`, `3 × 288` returns averaged to `daily_mean_rv` for `3d`), enforcing `feature_available_at <= decision_at == target_start < target_end < target_observed_at`.
  - Training label maturity in `purged_chronological_split()` strictly requires `target_end <= train_cutoff_ms` and `target_observed_at <= train_cutoff_ms`, purging overlapping `1d` (`2` rows/fold) and `3d` (`6` rows/fold) boundary labels plus horizon-length embargo (`embargo_days = horizon_days`).

---

## 4. Real Historical DEV Baseline Evaluation (`2020–2023`, Exploratory Only)

All six fixed N3 models (`B0`–`B5`) were evaluated across **3 expanding annual chronological folds** (`fold_1_eval_2021`, `fold_2_eval_2022`, `fold_3_eval_2023`) on an explicitly matched common eligible sample per fold and pooled. Zero parameter tuning or sweeps were performed.

### 4.1 Primary Stream: `um_kline_5m` (BTCUSDT USD-M Perpetual)

#### Pooled Matched-Sample Summary (`2021–2023` DEV Folds)

| Horizon | Matched / Requested (`Excl.`) | Model | QLIKE | MSE | MAE | Floor Clamps | Insanity Filter | Non-Positive Raw |
|---|---|---|---|---|---|---|---|---|
| **1d** | `1,094 / 1,095` (`1`: `2023-12-31` immature) | `B0` Last-RV | `0.551499` | `9.331e-06` | `9.451e-04` | `35` | `0` | `0` |
| **1d** | `1,094 / 1,095` | `B1` EWMA (`0.94`) | `0.464189` | `6.690e-06` | `9.716e-04` | `0` | `0` | `0` |
| **1d** | `1,094 / 1,095` | `B2` Pure HAR-RV | **`0.445065`** | **`6.394e-06`** | `1.023e-03` | **`0`** | `0` | **`0`** |
| **1d** | `1,094 / 1,095` | `B3` HAR-RS | `1.200378` | `9.949e-06` | `1.144e-03` | `38` | `0` | **`37`** |
| **1d** | `1,094 / 1,095` | `B4` HAR-CJ | `0.918993` | `7.246e-06` | `1.136e-03` | `23` | `0` | **`21`** |
| **1d** | `1,094 / 1,095` | `B5` HARQ | `0.483706` | `1.654e-05` | `1.418e-03` | `25` | **`25`** | **`22`** |
| **3d** | `1,086 / 1,089` (`3`: `2023-12-29..31` immature) | `B0` Last-RV | `0.572243` | `7.033e-06` | `9.699e-04` | `55` | `0` | `0` |
| **3d** | `1,086 / 1,089` | `B1` EWMA (`0.94`) | `0.377258` | `3.786e-06` | **`8.836e-04`** | `0` | `0` | `0` |
| **3d** | `1,086 / 1,089` | `B2` Pure HAR-RV | `0.395157` | **`3.589e-06`** | `1.017e-03` | **`0`** | `0` | **`0`** |
| **3d** | `1,086 / 1,089` | `B3` HAR-RS | `0.438073` | `4.030e-06` | `1.018e-03` | `2` | `0` | `1` |
| **3d** | `1,086 / 1,089` | `B4` HAR-CJ | `0.436537` | `3.734e-06` | `1.033e-03` | `1` | `0` | `1` |
| **3d** | `1,086 / 1,089` | `B5` HARQ | **`0.359506`** | `4.360e-06` | `1.065e-03` | **`0`** | `0` | **`0`** |

#### Chronological Fold Breakdown (`um_kline_5m`)

| Horizon | Fold | Train Mature (`Purged`) | Eval Matched / Req | `B0` QLIKE | `B1` QLIKE | `B2` QLIKE | `B3` QLIKE | `B4` QLIKE | `B5` QLIKE |
|---|---|---|---|---|---|---|---|---|---|
| `1d` | `fold_1_eval_2021` (`2020-01-01..2020-12-29` -> `2021`) | `364` (`2`; `333` HAR) | `365 / 365` | `0.446348` | `0.363417` | `0.299143` | `1.815274` | `1.195596` | `0.635148` |
| `1d` | `fold_2_eval_2022` (`2020-01-01..2021-12-29` -> `2022`) | `729` (`2`; `698` HAR) | `365 / 365` | `0.373844` | `0.410553` | `0.401586` | `0.656772` | `0.848708` | `0.315165` |
| `1d` | `fold_3_eval_2023` (`2020-01-01..2022-12-29` -> `2023`) | `1,094` (`2`; `1,063` HAR) | `364 / 365` | `0.835083` | `0.619020` | `0.634985` | `1.128891` | `0.712109` | `0.500851` |
| `3d` | `fold_1_eval_2021` (`2020-01-01..2020-12-27` -> `2021-01-03..`) | `362` (`6`; `331` HAR) | `363 / 363` | `0.417297` | `0.293763` | `0.254669` | `0.391579` | `0.366680` | `0.260110` |
| `3d` | `fold_2_eval_2022` (`2020-01-01..2021-12-27` -> `2022-01-03..`) | `727` (`6`; `696` HAR) | `363 / 363` | `0.478778` | `0.359469` | `0.379956` | `0.360878` | `0.383701` | `0.337881` |
| `3d` | `fold_3_eval_2023` (`2020-01-01..2022-12-27` -> `2023-01-03..`) | `1,092` (`6`; `1,061` HAR) | `360 / 363` | `0.822724` | `0.479387` | `0.552145` | `0.562791` | `0.560254` | `0.481538` |

#### Selected Fitted Coefficients & Fingerprints (`um_kline_5m`, `fold_3_eval_2023`, `n_train_har = 1,063` / `1,061`)

| Model | `h=1d` Fingerprint (`12 hex`) | `h=1d` Fitted Coefficients | `h=3d` Fingerprint (`12 hex`) | `h=3d` Fitted Coefficients |
|---|---|---|---|---|
| `B0` | `73bc33f00948` | `rv_1d=1.0` | `23938f6092b7` | `rv_1d=1.0` |
| `B1` | `e777b3050f76` | `decay=0.94` | `3dd94949b011` | `decay=0.94` |
| `B2` | `69f47a88bbc0` | `int=0.00074, rv1=0.34455, rv7=0.21648, rv30=0.03480` | `97c5b924d958` | `int=0.00095, rv1=0.18827, rv7=0.24659, rv30=0.04432` |
| `B3` | `e1b7ad56aeb9` | `int=0.00051, rs_neg=2.56289, rs_pos=-1.85211, rv7=0.27876, rv30=0.06410` | `2cde54967d66` | `int=0.00087, rs_neg=0.95135, rs_pos=-0.56736, rv7=0.26801, rv30=0.05444` |
| `B4` | `3a96e844a1d1` | `int=0.00085, c1=0.41871, c7=0.28557, c30=0.07451, j1=-1.92088, j7=-0.11072, j30=-0.23274` | `a8dbedbf8799` | `int=0.00104, c1=0.20330, c7=0.33952, c30=0.07418, j1=-0.48616, j7=-1.36445, j30=0.17936` |
| `B5` | `f5fe744fca8a` | `int=0.00036, rv1=0.89894, rv7=0.03491, rv30=-0.04743, rv1*sq_c=-2.76687` | `456cb2470e78` | `int=0.00074, rv1=0.49574, rv7=0.14590, rv30=-0.00112, rv1*sq_c=-1.53456` |

*(Full per-fold coefficients, fingerprints, and full-sample vs matched-sample metrics for all folds and both streams are saved in `pit_research_exports/n5_historical_dev/n5_dev_baseline_evaluation.json`.)*

---

### 4.2 Cross-Market Diagnostic: `spot_kline_5m` (BTCUSDT Spot)

- **Perp vs Spot 1d RV Agreement (`1,443` matched complete days):** Pearson `r = 0.996833`, mean `RV_um = 0.001492` vs mean `RV_spot = 0.001486`, median `RV_um / RV_spot = 1.0025` (`p05 = 0.9480`, `p95 = 1.0716`).
- **Severe Spot Coverage Degradation Under Strict 30d Fail-Closed Policy:** The 16 Binance Spot outages (`470` missing 5m bars) caused **`371 / 1,461` (`25.4%`)** Spot daily rows to fail closed as `FEATURE_NOT_READY_COVERAGE_GAP` (`184 / 365` eval days excluded in 2021 alone!).
- **Pooled Matched Spot QLIKE:**
  - `h=1d` (`856 / 1,095` matched, `239` excluded): `B0=0.530001`, `B1=0.451128`, `B2=0.385763`, `B3=0.384289`, `B4=0.385503`, `B5=0.359035` (`2` insanity clamps).
  - `h=3d` (`840 / 1,089` matched, `249` excluded): `B0=0.561651`, `B1=0.359239`, `B2=0.319205`, `B3=0.318087`, `B4=0.317223`, `B5=0.309921` (`6` insanity clamps).

---

## 5. Data-Quality & Model-Stability Problems Identified (Actionable Before Future Research)

1. **Unweighted Level-RV OLS Leverage Distortion (`2020-03-12 / 2020-03-13` COVID Crash):**
   - On `um_kline_5m`, `2020-03-12` (`rv_1d = 0.05296`, `rs_neg = 0.03854`) preceded `2020-03-13` (`rv_1d = 0.11579`, `rs_pos = 0.06696`, `j_1d = 0.00511`, `sqrt_rq = 0.25082`, 77× the 4-year mean), which immediately mean-reverted to `0.00768` on `2020-03-14`.
   - Under unweighted `L2` OLS in raw variance levels, these two leverage days drove extreme negative slopes in `B3` (`rs_pos_1d = -2.49` to `-1.85`, producing **`37` negative raw variance forecasts** and `QLIKE = 1.2004`) and `B4` (`j_1d = -4.54` to `-1.92`, producing **`21` negative raw forecasts** and `QLIKE = 0.9190`), and triggered `B5`'s insanity filter **`25` times** in Fold 1 (`2021`).
   - By contrast, Spot's `2020-03-04` outage accidentally excluded `2020-03-05..2020-04-03` from Spot's 30-day HAR training window, hiding the `2020-03-12/13` shock and making Spot `B3`/`B4` look spuriously stable (`0` negative forecasts). **Lesson:** Future comparative research must NOT rely on unweighted level-RV OLS for multi-component linear models without addressing heavy-tailed leverage sensitivity (e.g., pre-registered log-RV, QLIKE-consistent / WLS estimation, or non-negativity/shrinkage constraints — none tuned here).
   - Meanwhile, **`B2` (Pure HAR-RV)** produced **`0` negative forecasts and `0` floor clamps** across all `1,094` (`1d`) and `1,086` (`3d`) Perp evaluation days, validating its operational robustness as the primary benchmark.
2. **Binance Spot Outages Cascade Across 30-Day Lookbacks:**
   - Every 5-minute Binance Spot maintenance halt invalidates 30 consecutive days of `rv_30d` under strict fail-closed completeness (`25.4%` row loss on Spot vs `0.0%` gap loss on `um_kline_5m`). Any future `perp_spot_kline_basis_bps` feature must remain strictly isolated to its own instantaneous/short-window readiness rather than contaminating price-only volatility lookbacks.
3. **Low-Volatility Regime Clamping on `B0` (`Last-RV`):**
   - Because 2020–2021 training `p01` floors exceeded ultra-quiet 2022–2023 daily RV observations, `B0` activated its training forecast floor `35` times (`1d`) and `55` times (`3d`) in 2022–2023.
4. **USD-M Futures Monthly Archive Floor (`2020-01`):**
   - `data.binance.vision` does not publish `2019-12` USD-M Futures monthly 5m archives (`HTTP 404`), requiring `2020-01` to serve as the 30-day warmup period.

---

## 6. Offline Test Verification

- **New N5 Targeted Tests ([`tests/test_historical_n5.py`](file:///d:/Workspaces/besttime-crypto-v2/tests/test_historical_n5.py)):** **6 / 6 PASS** (`1.97s`) covering checksum verification, timestamp units, `2024–2026` DEV guard, evidence-root boundary guard, duplicates/missing/nonmonotonic/truncated `close_time`, 288-return completeness, `HISTORICAL_NON_NATIVE_PIT_DEV` provenance, causal `00:05:00Z` timing vs legacy overlap, overlapping 3d purge, adapter numeric parity, and deterministic `B0`–`B5` expanding DEV fitting.
- **Complete Offline Repository Suite (`pytest -v`):** **82 / 82 PASS** (`4.61s`).
