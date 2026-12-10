# Besttime-Crypto v2 — N1–N8 Historical DEV Research Synthesis & Prospective Readiness Plan

- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **Status:** `HISTORICAL_DEV_CYCLE: CLOSED` · `NEXT_RESEARCH_MODE: PROSPECTIVE_OBSERVATION`
- **Legacy Cycle:** `G0 v2.1a` remains `CLOSED / NO_CANDIDATE_FOR_T1` (unchanged; zero frozen artifacts modified)
- **Offline Verification State:** `91 / 91` offline tests PASS (`pytest -q`); `0` new models, `0` new DEV runs executed in this synthesis

---

## 1. Formal Historical DEV Closure Decisions

The exploratory historical DEV cycle spanning **N1 through N8** is formally **CLOSED** with the following locked decisions:

| Decision Key | Locked Status | Rationale |
|---|---|---|
| `PRIMARY_BASELINE` | `B2_Pure_HAR_RV` | Frozen in N6; zero contract/numerical defects, zero non-positive raw forecasts across all 2021–2023 Perp DEV folds, lowest pooled `1d` QLIKE (`0.445065`) and lowest pooled MSE on both `1d` and `3d`. |
| `FUNDING_OI_DEV` | `NO_OBSERVED_INCREMENTAL_GAIN` | N7 `B1` (+Funding/Basis) and `B2` (+Funding/Basis/OI) degraded pooled QLIKE, MSE, and MAE vs `B2_Pure_HAR_RV` across all `18/18` horizon × lag cells (`2022–2023`). |
| `DVOL_DEV` | `NO_OBSERVED_INCREMENTAL_GAIN` | N8 `C_DVOL_ONLY` degraded pooled QLIKE, MSE, and MAE vs `B2_Pure_HAR_RV` across all `6/6` horizon × lag cells (`+0.0615..+0.0652` on `1d`; `+0.0168..+0.0175` on `3d`), confirmed independent of sample attrition. |
| `COMBINED_DEV` | `NO_OBSERVED_INCREMENTAL_GAIN` | N8 `D_DVOL_ONLY` degraded both `C_DVOL_ONLY` (`+0.235..+1.098` `1d`; `+0.073..+0.129` `3d`) and `B` across every pooled horizon × lag cell. |
| `FULL_OPTIONS_CHAIN_DEV` | `NOT_EVALUATED` | Deribit public REST provides live snapshots only (`get_book_summary_by_currency`); no free official historical archive exists for `atm_iv_7d`, `atm_iv_30d`, `iv_term_spread_30d_7d`, or `iv_skew_proxy`. |
| `MODEL_PROMOTION` | `NONE` | No baseline variant or derivative/DVOL-augmented arm is promoted. |
| `INDEPENDENT_OOS` | `NOT_STARTED` | Historical DEV is strictly exploratory and never qualifies as independent OOS. |
| `ECONOMIC_EFFECTIVENESS` / `G4` | `NOT_EVALUATED` / `NOT_STARTED` | No economic/trading backtests permitted without a candidate passing pre-registered predictive screening. |

---

## 2. Frozen Primary Specification, Targets & Historical DEV Populations

### Frozen `B2_Pure_HAR_RV` Contract (`N6`)

- **Instrument & Price Stream:** `BTCUSDT` USD-M Perpetual (`um_kline_5m`); Spot (`spot_kline_5m`) used strictly as a cross-market diagnostic.
- **Predictor Set (`3` features, 24/7 calendar days):** `rv_1d`, `rv_7d`, `rv_30d` computed from exact `288` contiguous 5-minute log returns per UTC calendar day (`289` contiguous finalized bars including the prior-day `23:55Z` anchor close); zero gap interpolation.
- **Estimator:** Deterministic OLS (`PureHARRVModel`, `ridge_alpha = 0.0`, positive training `p01` forecast floor `>= 1e-12`).
- **Decision Schedule & Causal Target Boundary:**
  - `decision_at = YYYY-MM-DDT00:05:00.000Z` (`enforce_causal_target_start = True`, fail-closed across all comparative and DEV paths).
  - Trailing HAR windows close at UTC midnight `<= decision_at` (conservative historical availability `:01:15Z <= 00:05:00Z`).
  - **Primary Target (`1d`):** Rolling `24h` realized variance `[00:05:00.000Z .. +24h - 1ms]` (`288` returns, `daily_mean_rv`).
  - **Secondary Target (`3d`):** Rolling `72h` mean daily realized variance `[00:05:00.000Z .. +72h - 1ms]` (`864` returns, `sum(rv_h) / 3`, `daily_mean_rv`).
  - **Mandatory Causal Ordering:** `feature_available_at <= decision_at == target_start < target_end < target_observed_at`.
  - **Splitting & Maturity:** Expanding chronological DEV folds with strict label maturity (`target_end <= cutoff` and `target_observed_at <= cutoff`) plus post-cutoff `embargo_days = horizon_days`.
- **Loss Metrics:** `QLIKE` (primary); `MSE`, `MAE` (secondary).

### Exact Historical DEV Populations & Verified Artifact Registry

| Study | Population & Folds | Matched Eval `1d` / `3d` | Machine-Readable Artifacts (Outside Evidence Roots & Git) |
|---|---|---|---|
| **N5 / N6** Price-Only Baselines (`B0`–`B5`) | `2020-01-01`..`2023-12-31` (`2020-01` warmup; `3` annual expanding folds: `2021`, `2022`, `2023`; `97/97` official Binance checksums PASS) | `1,094 / 1,095` (`1` immature) · `1,086 / 1,089` (`3` immature) | `n5_dev_baseline_evaluation.json` (`9d9fb356...`), `n6_reliability_diagnostics.json` (`c782d8c5...`), `dev_dataset_provenance_manifest.json` (`cd64192a...`) |
| **N7** Historical Funding / Basis / OI | `2022-01-01`..`2023-12-31` (`2021-12` warmup; `6` quarterly expanding folds `2022-Q3`..`2023-Q4`; `861/861` official Binance derivatives checksums PASS) | `534 / 549` (`1` immature, `14` deriv gaps) · `520 / 537` (`3` immature, `14` deriv gaps) | `n7_dev_derivatives_evaluation.json` (`0ca841e8...`), `n7_paired_loss_differentials.jsonl` (`9,486` rows, `892e0a5b...`), `n7_derivatives_provenance_manifest.json` (`d8284854...`) |
| **N8** Historical DVOL 4-Arm Matched | `2022-01-01`..`2023-12-31` (`2021-12-25`..`2023-12-31` `737/737` Deribit 1D DVOL candles; `6` quarterly expanding folds; identical 4-arm train & eval sets) | `534` (`548` no-`B`-gap check) · `520` (`534` no-`B`-gap check) | `n8_dev_dvol_evaluation.json` (`da171397...`), `n8_paired_loss_differentials.jsonl` (`12,648` rows, `3c9af393...`) |

---

## 3. Consolidated Real Historical DEV Empirical Results (Exploratory Only)

### 3.1 N5 / N6 Price-Only Baselines (`um_kline_5m`, `2021–2023` Exact Matched Sample)

| Model | `1d` QLIKE (`n=1,094`) | `1d` MSE | `1d` MAE | `1d` Clamps / Non-Pos | `3d` QLIKE (`n=1,086`) | `3d` MSE | `3d` MAE | `3d` Clamps / Non-Pos |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `B0` Last-RV | `0.551499` | `9.331e-06` | `9.451e-04` | `35` / `0` | `0.572243` | `7.033e-06` | `9.699e-04` | `55` / `0` |
| `B1` EWMA (`0.94`) | `0.464189` | `6.690e-06` | `9.716e-04` | `0` / `0` | `0.377258` | `3.786e-06` | `8.836e-04` | `0` / `0` |
| **`B2` Pure HAR-RV (Frozen)** | **`0.445065`** | **`6.394e-06`** | `1.023e-03` | **`0` / `0`** | **`0.395157`** | **`3.589e-06`** | `1.017e-03` | **`0` / `0`** |
| `B3` HAR-RS | `1.200378` | `9.949e-06` | `1.144e-03` | `38` / `37` | `0.438073` | `4.030e-06` | `1.018e-03` | `2` / `1` |
| `B4` HAR-CJ | `0.918993` | `7.246e-06` | `1.136e-03` | `23` / `21` | `0.436537` | `3.734e-06` | `1.033e-03` | `1` / `1` |
| `B5` HARQ | `0.483706` | `1.654e-05` | `1.418e-03` | `25` (`25` ins.) / `22` | `0.359506` | `4.360e-06` | `1.065e-03` | `0` / `0` |

- **March 2020 Leverage Sensitivity (N6 Diagnostic Only):** Excluding `2020-03-12..14` (`rv_1d` up to `159.1×` 4-year median) eliminated all negative raw `1d` forecasts on `B3` (`37 -> 0`, `QLIKE 1.2004 -> 0.4347`) and `B4` (`21 -> 0`, `QLIKE 0.9190 -> 0.4225`) and reduced `B5` Fold-1 insanity triggers (`25 -> 2`), while `B2` remained stable (`0.4451 -> 0.4359`, `0` negative raw in both). Crisis rows were retained intact; `B5` was **not** promoted on `3d` DEV QLIKE.
- **Spot vs Perp Comparability (N6):** Matching both train and eval dates (`n=856` `1d`, `n=840` `3d`) eliminated >98% of the apparent Spot advantage (`B3` gap `+0.838 -> +0.015`, `B4` `+0.589 -> +0.017`), proving N5's apparent Spot divergence was caused by Spot's `2020-03-04` outage masking March 2020 from Spot's 30d HAR training set.

### 3.2 N7 Historical Funding/Basis & OI Paired DEV Results (`2022-Q3`..`2023-Q4`)

*(Sign convention: `Δ = Aug - Base`; **positive = augmented model has HIGHER / WORSE loss**.)*

| Horizon (`Matched n`) | Lag | `B1_vs_A` `ΔQLIKE` (`ΔMSE` / `ΔMAE`) | `B2_vs_A` `ΔQLIKE` (`ΔMSE` / `ΔMAE`) | `B2_vs_B1` `ΔQLIKE` (`ΔMSE` / `ΔMAE`) |
|---|---|---:|---:|---:|
| **1d** (`n=534`) | `LAG_15M` | `+0.364526` (`+8.65e-8` / `+5.27e-5`) | `+0.418789` (`+6.42e-7` / `+2.36e-4`) | `+0.054263` (`+5.55e-7` / `+1.83e-4`) |
| **1d** (`n=534`) | `LAG_60M` | `+0.258561` (`+1.06e-7` / `+6.13e-5`) | `+0.344064` (`+5.99e-7` / `+2.17e-4`) | `+0.085503` (`+4.93e-7` / `+1.56e-4`) |
| **1d** (`n=534`) | `LAG_24H` | `+0.064445` (`+9.11e-8` / `+4.10e-5`) | `+0.091982` (`+5.32e-7` / `+2.00e-4`) | `+0.027537` (`+4.41e-7` / `+1.59e-4`) |
| **3d** (`n=520`) | `LAG_15M` | `+0.022310` (`+1.13e-7` / `+5.16e-5`) | `+0.087864` (`+1.13e-6` / `+3.25e-4`) | `+0.065555` (`+1.01e-6` / `+2.73e-4`) |
| **3d** (`n=520`) | `LAG_60M` | `+0.025276` (`+1.20e-7` / `+5.62e-5`) | `+0.095836` (`+1.08e-6` / `+3.10e-4`) | `+0.070560` (`+9.63e-7` / `+2.54e-4`) |
| **3d** (`n=520`) | `LAG_24H` | `+0.021304` (`+6.03e-8` / `+3.57e-5`) | `+0.057117` (`+6.13e-7` / `+2.02e-4`) | `+0.035813` (`+5.53e-7` / `+1.66e-4`) |

### 3.3 N8 Historical DVOL & Combined 4-Arm Matched DEV Results (`2022-Q3`..`2023-Q4`)

| Horizon (`n`) | Lag | `A` QLIKE | `C_DVOL_ONLY vs A` `ΔQLIKE` | `D_DVOL_ONLY vs C` `ΔQLIKE` | `D_DVOL_ONLY vs B` `ΔQLIKE` | `B vs A` `ΔQLIKE` | `D` Clamps / Non-Pos |
|---|---|---:|---:|---:|---:|---:|---:|
| **1d** (`534`) | `LAG_15M` | `0.458388` | `+0.065155` (`+0.0649` no-`B`-gap) | `+1.097958` | `+0.745612` | `+0.417501` | `67` / `47` |
| **1d** (`534`) | `LAG_60M` | `0.458388` | `+0.065155` (`+0.0649` no-`B`-gap) | `+0.971631` | `+0.694011` | `+0.342776` | `65` / `50` |
| **1d** (`534`) | `LAG_24H` | `0.463931` | `+0.061549` (`+0.0649` no-`B`-gap) | `+0.235408` | `+0.205974` | `+0.090983` | `19` / `14` |
| **3d** (`520`) | `LAG_15M` | `0.398413` | `+0.017467` (`+0.0172` no-`B`-gap) | `+0.129299` | `+0.061954` | `+0.084812` | `15` / `6` |
| **3d** (`520`) | `LAG_60M` | `0.398413` | `+0.017467` (`+0.0172` no-`B`-gap) | `+0.119146` | `+0.043830` | `+0.092783` | `11` / `4` |
| **3d** (`520`) | `LAG_24H` | `0.401648` | `+0.016769` (`+0.0172` no-`B`-gap) | `+0.073335` | `+0.035769` | `+0.054335` | `9` / `1` |

**Overall Empirical Takeaway:** Every single pooled augmented contrast in N7 (`18/18`) and N8 (`24/24`) degraded QLIKE, MSE, and MAE relative to frozen `B2_Pure_HAR_RV`, with `B`, `C_DVOL_ONLY`, and `D_DVOL_ONLY` generating frequent negative raw linear variance forecasts under `L2` level-RV fitting (`4`–`50` non-positive raw forecasts on `1d`).

---

## 4. Availability-Lag, Missingness, Provenance & DEV-vs-OOS Limitations

1. **Non-Native Provenance (`HISTORICAL_NATIVE_PIT: NO`):** All N5–N8 historical archives carry `HISTORICAL_NON_NATIVE_PIT_DEV` and `HISTORICAL_ASSUMED_PUBLICATION_LAG`. Exchange-event timestamps do not establish true historical first-seen availability, and retroactive exchange revisions are unarchived.
2. **Real Exchange Archive Holes & Corruptions Uncovered:**
   - `um_kline_5m`: `2019-12` HTTP `404` on Binance Vision; `2020-01`..`2023-12` `100.0%` complete (`0` gaps).
   - `spot_kline_5m`: `470` missing bars (`16` outage intervals) and `8` truncated/anomalous `close_time` candles (including negative `-1,059,479 ms` on `2020-12-21T14:05Z`), causing `25.4%` (`371/1,461`) 30d HAR exclusions.
   - `indexPriceKlines` / `markPriceKlines` / `premiumIndexKlines`: `11` / `3` / `2` full missing UTC days (`3,172` / `869` / `585` missing bars), causing `14/549` eval-day coverage exclusions in N7/N8.
   - `metrics` OI: starts `2020-09-01` (5m period-end aggregated statistics, distinct from live `/fapi/v1/openInterest`), contains **`145` official `0E-8` zero-OI corruption rows** across `9` dates (e.g., `8.5h` on `2022-03-07`) + `10` omitted rows (`155` missing valid points), `1` stale 40m freeze (`2022-05-28`), and `11` 5m drops `>= 5%`.
   - Deribit `1D` DVOL: `737/737` valid candles (`RETRIEVED_RESPONSE_CONTENT_HASH_NOT_EXCHANGE_SIGNED`, no exchange-signed `.CHECKSUM`); because `candle_end = candle_start + 24h` falls at `00:00:00Z`, actual age at `decision_at = 00:05:00Z` is **`24h 05m` (`86,700s`)** under all three lags (`15m`, `60m`, `24h`).
3. **DEV vs Independent OOS Distinction:** All N5–N8 numbers are retrospective, exploratory DEV observations on `2020–2023` (with `2024–2025` already `QUASI_OOS` and `2026-01..07` `BURNED` under G0). None constitute confirmatory or independent OOS evidence.

---

## 5. Prospective Data & Research Continuation Strategy (No Collector Code Changes)

Assessment of existing `pit_collector/` (`pit-collector-1.0.1`, 91/91 offline tests PASS) and `pit_research/` without altering implementation:

### 5.1 Smallest Research-Only Operating Configuration
Activate a single dedicated prospective root (`python -m pit_collector.worker activate --root <PROSPECTIVE_ROOT> --include-deribit`) running the existing **11 public read-only GET streams** (zero trading credentials, zero write APIs):
- **Binance USD-M (`8` streams, `fapi.binance.com`):** `um_kline_5m` (`3600s`, `+75s`), `um_oi_now` (`300s`, `+8s`), `um_oi_hist5` (`300s`, `+20s`), `um_premium` (`300s`, `+35s`), `um_funding_settled` (`3600s`, `+180s`), `um_funding_config` (`3600s`, `+300s`), `um_exchange_info` (`3600s`, `+420s`), `um_clock` (`3600s`, `+0s`).
- **Binance Spot (`1` stream, `api.binance.com`):** `spot_kline_5m` (`3600s`, `+65s`).
- **Deribit BTC Options/DVOL (`2` streams, `www.deribit.com`):** `deribit_dvol_btc` (`300s`, `+45s`, `resolution="60"`, `window_s=600`), `deribit_opt_summary_btc` (`900s`, `+100s`, ~`7.2 MiB/day` zstd).
- **Mandatory Pre-Activation Operational Gates (from [`NATIVE_PIT_COLLECTOR_OPERATIONAL_VERDICT.md`](file:///d:/Workspaces/besttime-crypto-v2/NATIVE_PIT_COLLECTOR_OPERATIONAL_VERDICT.md)):** Resolve `CLOCK_SYNC` (persistent Windows `w32time` NTP sync verified via `/fapi/v1/time`), configure off-host replication + restore verification (`OFF_HOST_REPLICATION`), and authorize source release commit before launching long-horizon collection.

### 5.2 Daily Observation Availability & Quality Gates
Before any prospective day `decision_at = YYYY-MM-DDT00:05:00.000Z` enters an evaluation sample:
1. Storage integrity passes `worker.py verify`, SQLite `PRAGMA integrity_check == ok`, and prior UTC day daily seal (`00:01Z+`) SHA-256 verification.
2. Clock offset telemetry (`um_clock`) confirms host clock uncertainty remains bounded relative to the `00:05:00Z` cutoff.
3. All predictors are queried exclusively via `as_of(decision_at, native_only=True, success_only=True, finalized_only=True)` (`observed_at = response_received_ms <= decision_at`), enforcing `feature_available_at <= decision_at == target_start < target_end < target_observed_at`.
4. Price features and forward targets pass exact `288`-return (`1d`) / `864`-return (`3d`) completeness with zero gap interpolation.

### 5.3 Warmup Requirements
- **`rv_30d` Burn-In:** Requires **`31` complete contiguous native UTC calendar days** (`1` prior-day `23:55Z` anchor bar + `30` complete trailing `288`-bar UTC days) before the first `Arm A`-ready decision timestamp.
- **Target Maturation Tail:** Requires an additional `1` day (`1d` target) or `3` days (`3d` target) plus hourly capture arrival (`01:01:15Z`) before the final evaluation label matures.

### 5.4 Hard Segregation From Prior DEV & Burned Data
- Prospective data are collected into a **new immutable evidence root** with a fresh `streams.json` `active_from_utc` strictly in the future (post-`2026-12`), physically and temporally disjoint from `2020–2023` historical DEV archives, `2024–2025 QUASI_OOS`, and `2026-01..07 BURNED` windows.
- `build_forecast_panel(..., source_provenance=PROVENANCE_NATIVE_PIT, native_only=True)` and `build_comparative_panel(..., source_class=SOURCE_CLASS_NATIVE_PIT_FORWARD, native_only=True)` programmatically reject any `BACKFILLED` record.

### 5.5 Minimum Evaluation Sample Plan (Valid Targets & Dependence — Not Calendar Days Alone)
- Evaluation readiness is governed by the count of **valid, mature, matched daily target observations** `N_valid` (after excluding warmup and any upstream coverage gaps), **not** mere elapsed calendar days.
- For `3d` rolling targets, consecutive loss differentials overlap by `2` days (`MA(2)` dependence), reducing effective independent observations (`N_eff ≈ N_valid / (1 + 2 * sum_autocorr)`, requiring Newey–West HAC truncation lag `L >= 3` or Bartlett rule).
- **Explicit Power/Precision Non-Claim:** Neither `N_valid = 180` nor any other fixed sample threshold establishes adequate statistical power on its own. Before unblinding any prospective OOS sample, a dedicated **power and precision analysis** must be computed and frozen — specifying the minimum detectable `ΔQLIKE`, estimated HAC standard error of paired loss differentials, target power (e.g., `80%`), and Holm–Bonferroni FWER `alpha = 0.05` across the pre-registered contrasts.

### 5.6 Upstream Failure-Mode Eligibility Policy
- **Funding/OI Publication Freezes (`um_oi_hist5` / `um_funding_settled`):** Trigger `FEATURE_NOT_READY_COVERAGE_GAP` on Arms `B` and `D` only (no forward-fill); Arm `A` (`um_kline_5m`) remains unaffected.
- **Deribit 30d Expiry Calendar Gaps:** As observed on `2026-12-06` (`25DEC26` at `19.19d` to `29JAN27` at `54.19d`), `atm_iv_30d` and `iv_term_spread_30d_7d` fail closed under the `[20d, 45d]` single-expiry rule without substituting `dvol_level`. Future pre-registration must explicitly declare whether Arm `C` evaluates `OPTIONS_CORE_FEATURES` (`include_term_structure=False`, avoiding calendar-gap attrition) or full term structure (`include_term_structure=True`).
- **Missing Spot Candles (`spot_kline_5m`):** Fail closed `perp_spot_kline_basis_bps` (Arms `B`/`D`) only; strictly isolated from `um_kline_5m` volatility lookbacks so Spot outages never cascade into price-only RV.
- **Matched-Sample Enforcement:** All arm comparisons enforce `compare_arms_paired(..., require_identical_sample=True)` with mandatory reporting of attrition counts.

### 5.7 Pre-Registration Governance Before Future Testing
No prospective OOS data may be evaluated until a signed, immutable pre-registration contract is frozen (via `contract_sha256` and committed source hash) specifying: (1) exact hypothesis & contrasts, (2) frozen model estimator & feature whitelist (including any separately motivated robust estimator variant, e.g. log-RV or QLIKE-weighted estimation, if proposed after N6–N8), (3) power/precision target and exact `N_valid` stopping rule, and (4) single-shot unblinding protocol with Holm–Bonferroni FWER `alpha = 0.05`.

---

## 6. Prohibited Actions (Post-Closure Discipline)

The following actions remain **strictly prohibited**:
- Additional Funding/OI feature searches or lag sweeps on `2020–2023` DEV or `2024–2026` burned/QUASI_OOS windows.
- Re-optimizing or altering frozen `B2_Pure_HAR_RV` based on N7/N8 outcomes.
- Reclassifying historical DEV metrics as independent OOS or drawing confirmatory p-values from DEV.
- Running economic or trading strategy backtests without a candidate passing pre-registered predictive screening.
- Modifying sealed native-PIT evidence roots, reopening G0 v2.1a, or committing/pushing without explicit authorization.
