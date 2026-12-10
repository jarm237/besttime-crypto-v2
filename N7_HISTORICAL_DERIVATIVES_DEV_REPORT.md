# N7 Historical Funding/OI Incremental-Value DEV Pilot Report

- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **Phase:** `N7 — Historical Funding/OI Incremental-Value DEV Pilot`
- **Primary Frozen Baseline:** `B2_Pure_HAR_RV` (frozen in N6; unchanged)
- **DEV Period Evaluated:** `2022-01-01` through `2023-12-31` UTC (`2021-12` warmup; `2024–2026` strictly excluded)
- **Provenance / Availability Classification:** `HISTORICAL_NON_NATIVE_PIT_DEV` / `HISTORICAL_ASSUMED_PUBLICATION_LAG` (`HISTORICAL_NATIVE_PIT: NO`)
- **Confirmatory Tests / Independent OOS / G4:** `NOT_EXECUTED` / `NOT_STARTED` / `DISABLED`

---

## 1. Executive Summary

Using `861 / 861` SHA-256-verified official Binance Vision BTCUSDT USD-M derivatives archives (`2021-12`..`2023-12`) paired with the already-verified N5 `um_kline_5m` price archives, we ran the first real historical DEV comparison of Funding/Basis (`N7_B1`) and Funding/Basis/OI (`N7_B2`) against the frozen `B2_Pure_HAR_RV` baseline (`N7_A`) across 6 quarterly expanding folds (`2022-Q3`..`2023-Q4`), two horizons (`1d`, `3d`), and three predefined conservative availability-lag assumptions (`LAG_15M`, `LAG_60M`, `LAG_24H`).

**Honest Empirical Finding (Exploratory DEV Only):**
- Across **every** horizon (`1d` and `3d`) and **every** availability-lag scenario (`LAG_15M`, `LAG_60M`, `LAG_24H`), both **`B1` (+Funding/Basis)** and **`B2` (+Funding/Basis/OI)** **degraded pooled QLIKE, MSE, and MAE** relative to frozen `B2_Pure_HAR_RV` (`A`), and **`B2` degraded `B1`** in every pooled cell (`18/18` pooled contrast × lag × horizon cells showed positive loss increase!).
- On `1d`, `B1` and `B2` exhibited linear-level non-positive raw variance forecasts (`2`–`8` clamped days) and large fold-6 (`2023-Q4`) QLIKE spikes under `LAG_15M` (`+1.834` / `+1.580`) that shrank substantially under `LAG_24H` (`+0.164` / `+0.131`), indicating noisy high-frequency linear overfitting rather than robust predictive value.
- No model is promoted, frozen `B2_Pure_HAR_RV` remains unchanged, and no confirmatory statistical claims or OOS inferences are made.

---

## 2. Historical Derivatives Sources, Checksums & Availability Contract

All downloads and evaluation exports reside strictly outside native-PIT evidence roots and outside Git under `pit_research_exports/n7_historical_derivatives/`:

- **Provenance Manifest:** `pit_research_exports/n7_historical_derivatives/n7_derivatives_provenance_manifest.json` (`SHA-256: d82848549c1ab47cb99747f7f5ae7e817c91a79d4b9603b9a25f500f97b4d3ec`)
- **Evaluation Summary:** `pit_research_exports/n7_historical_derivatives/n7_dev_derivatives_evaluation.json` (`SHA-256: 0ca841e86caccf6a618774d4aa741aa188ee205af5df5a68dfe19cc4c040b436`)
- **Paired Loss Differentials JSONL (`9,486` rows):** `pit_research_exports/n7_historical_derivatives/n7_paired_loss_differentials.jsonl` (`SHA-256: 892e0a5b3e5a0f3ac701e6b53cb6d77c5fa402f2bc103c5812d6744cf3e6be1d`)

### Archive Verification & QA Summary (`2021-12` .. `2023-12`)

| Dataset (`https://data.binance.vision`) | Cadence | Verified Checksums | Expected Rows/Bars | Valid Retained | Missing / Rejected | Key QA Findings |
|---|---|---:|---:|---:|---:|---|
| `um_kline_5m` (reused from N5) | Monthly (`26` cached) | `26 / 26` PASS | `227,808` | `227,808` | `0` | Zero redownloads; `100.0%` complete |
| `fundingRate` | Monthly (`25`) | `25 / 25` PASS | `2,283` | `2,283` | `0` | `0` non-8h intervals; max settlement jitter `31 ms` |
| `markPriceKlines` (5m) | Monthly (`25`) | `25 / 25` PASS | `219,168` | `218,299` | **`869`** | `3` full missing UTC days (`2022-07-31`, `2022-10-02`, `2023-02-24`) + `5` bars (`2023-11-10`) |
| `indexPriceKlines` (5m) | Monthly (`25`) | `25 / 25` PASS | `219,168` | `215,996` | **`3,172`** | `11` full missing UTC days across `6` months (`2022-04`, `2022-07` [`6d`], `2022-10`, `2023-02`, `2023-04` [`2d`]) + `4` bars (`2023-11-10`) |
| `premiumIndexKlines` (5m) | Monthly (`25`) | `25 / 25` PASS | `219,168` | `218,583` | **`585`** | `2` full missing UTC days (`2022-10-02`, `2023-02-24`) + `9` bars (`2022-07`, `2023-11`); signed decimal values preserved |
| `metrics` (5m OI) | Daily (`761`) | `761 / 761` PASS | `219,168` | `219,013` | **`155`** | `0` HTTP 404s; **`145` official `0E-8` zero-OI rows** rejected fail-closed + `10` omitted rows across `15` days; `1` stale 40m run; `11` 5m jumps `>= 5%` |

- **2022 Q1 Pilot Gate:** Passed first (`137/137` checksums verified) before expanding to full `2022–2023` (`861/861` derivatives checksums verified).

### Historical Availability & Feature-Set Contract (Locked Before Evaluation)

- **Eligibility Rule:** `event_end_ms + assumed_lag_ms <= decision_at` at `decision_at = YYYY-MM-DDT00:05:00.000Z <= target_start`, with `assumed_lag_ms ∈ {LAG_15M (15m), LAG_60M (60m), LAG_24H (24h)}`.
  - Under `LAG_15M` and `LAG_60M`, the `D 00:00:00Z` funding settlement (`calc_time + lag > D 00:05:00Z`) is **strictly excluded**; the latest eligible settlement is `D-1 16:00:00Z`. Under `LAG_24H`, the latest eligible settlement is `D-2 16:00:00Z`.
- **Fixed DEV Variants (zero feature tuning; strict fail-closed on any missing required feature):**
  - **`N7_A_FROZEN_B2_PURE_HAR_RV` (`3` features):** Frozen N6 `PureHARRVModel` (`rv_1d`, `rv_7d`, `rv_30d`, OLS).
  - **`N7_B1_PRICE_PLUS_FUNDING_BASIS` (`11` features):** `A` + `funding_settled_latest`, `funding_settled_lag1`, `funding_settled_abs_latest`, `funding_settled_avg_1d`, `funding_settled_change_1`, `perp_mark_index_basis_bps`, `premium_index_close_bps`, `premium_index_avg_1d_bps` (train-standardized deterministic Ridge `alpha = 1e-4`, `p01` train forecast floor).
  - **`N7_B2_PRICE_PLUS_FUNDING_BASIS_OI` (`15` features):** `B1` + `oi_log_level`, `oi_log_change_1h`, `oi_log_change_1d`, `oi_log_change_7d` (strictly excluding native-only `oi_hist5_first_seen_lag_s` and unarchived revisions).

---

## 3. Chronological Paired DEV Results & Availability-Lag Sensitivity (`2022-Q3` .. `2023-Q4`)

All comparisons were recomputed on **identical matched eligible evaluation timestamps** (`A` recomputed on each matched set; `6` quarterly expanding folds with horizon-aware purging and `embargo_days = horizon_days`).

*(Sign convention: `ΔQLIKE = QLIKE(aug) - QLIKE(base)`; **positive = augmented variant has HIGHER / WORSE loss** than base; negative = lower loss.)*

### 3.1 Pooled Matched-Sample Results Across All Lag Scenarios

| Horizon | Lag Scenario | Contrast | Matched / Req (`Excl.`) | Base QLIKE | Aug QLIKE | `ΔQLIKE (Aug - Base)` | `ΔMSE (Aug - Base)` | `ΔMAE (Aug - Base)` | Clamps (`Base/Aug`) | Aug Non-Pos Raw |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **1d** | `LAG_15M` | `B1_vs_A` | `534 / 549` (`1` tgt, `14` base-only) | `0.457100` | `0.821626` | **`+0.364526`** | `+8.648e-08` | `+5.265e-05` | `0 / 9` | `6` |
| **1d** | `LAG_15M` | `B2_vs_A` | `534 / 549` (`1` tgt, `14` base-only) | `0.457100` | `0.875889` | **`+0.418789`** | `+6.418e-07` | `+2.358e-04` | `0 / 13` | `8` |
| **1d** | `LAG_15M` | `B2_vs_B1` | `534 / 549` (`1` tgt, `0` diff) | `0.821626` | `0.875889` | **`+0.054263`** | `+5.553e-07` | `+1.831e-04` | `9 / 13` | `8` |
| **1d** | `LAG_60M` | `B1_vs_A` | `534 / 549` (`1` tgt, `14` base-only) | `0.457100` | `0.715661` | **`+0.258561`** | `+1.062e-07` | `+6.126e-05` | `0 / 7` | `2` |
| **1d** | `LAG_60M` | `B2_vs_A` | `534 / 549` (`1` tgt, `14` base-only) | `0.457100` | `0.801164` | **`+0.344064`** | `+5.988e-07` | `+2.170e-04` | `0 / 14` | `5` |
| **1d** | `LAG_60M` | `B2_vs_B1` | `534 / 549` (`1` tgt, `0` diff) | `0.715661` | `0.801164` | **`+0.085503`** | `+4.926e-07` | `+1.557e-04` | `7 / 14` | `5` |
| **1d** | `LAG_24H` | `B1_vs_A` | `534 / 549` (`1` tgt, `14` base-only) | `0.462932` | `0.527377` | **`+0.064445`** | `+9.113e-08` | `+4.099e-05` | `0 / 5` | `3` |
| **1d** | `LAG_24H` | `B2_vs_A` | `534 / 549` (`1` tgt, `14` base-only) | `0.462932` | `0.554914` | **`+0.091982`** | `+5.317e-07` | `+2.003e-04` | `0 / 3` | `2` |
| **1d** | `LAG_24H` | `B2_vs_B1` | `534 / 549` (`1` tgt, `0` diff) | `0.527377` | `0.554914` | **`+0.027537`** | `+4.405e-07` | `+1.593e-04` | `5 / 3` | `2` |
| **3d** | `LAG_15M` | `B1_vs_A` | `520 / 537` (`3` tgt, `14` base-only) | `0.395360` | `0.417670` | **`+0.022310`** | `+1.125e-07` | `+5.163e-05` | `1 / 2` | `0` |
| **3d** | `LAG_15M` | `B2_vs_A` | `520 / 537` (`3` tgt, `14` base-only) | `0.395360` | `0.483224` | **`+0.087864`** | `+1.125e-06` | `+3.247e-04` | `1 / 2` | `0` |
| **3d** | `LAG_15M` | `B2_vs_B1` | `520 / 537` (`3` tgt, `0` diff) | `0.417670` | `0.483224` | **`+0.065555`** | `+1.012e-06` | `+2.731e-04` | `2 / 2` | `0` |
| **3d** | `LAG_60M` | `B1_vs_A` | `520 / 537` (`3` tgt, `14` base-only) | `0.395360` | `0.420636` | **`+0.025276`** | `+1.197e-07` | `+5.617e-05` | `1 / 3` | `0` |
| **3d** | `LAG_60M` | `B2_vs_A` | `520 / 537` (`3` tgt, `14` base-only) | `0.395360` | `0.491196` | **`+0.095836`** | `+1.083e-06` | `+3.102e-04` | `1 / 9` | `1` |
| **3d** | `LAG_60M` | `B2_vs_B1` | `520 / 537` (`3` tgt, `0` diff) | `0.420636` | `0.491196` | **`+0.070560`** | `+9.629e-07` | `+2.540e-04` | `3 / 9` | `1` |
| **3d** | `LAG_24H` | `B1_vs_A` | `520 / 537` (`3` tgt, `14` base-only) | `0.398866` | `0.420169` | **`+0.021304`** | `+6.026e-08` | `+3.570e-05` | `1 / 4` | `1` |
| **3d** | `LAG_24H` | `B2_vs_A` | `520 / 537` (`3` tgt, `14` base-only) | `0.398866` | `0.455983` | **`+0.057117`** | `+6.130e-07` | `+2.020e-04` | `1 / 2` | `1` |
| **3d** | `LAG_24H` | `B2_vs_B1` | `520 / 537` (`3` tgt, `0` diff) | `0.420169` | `0.455983` | **`+0.035813`** | `+5.528e-07` | `+1.663e-04` | `4 / 2` | `1` |

### 3.2 Fold-by-Fold Direction of `ΔQLIKE (Aug - Base)` (`1d` / `3d`)

| Horizon | Lag | Fold 1 (`22Q3`) `B1/B2` vs `A` | Fold 2 (`22Q4`) `B1/B2` vs `A` | Fold 3 (`23Q1`) `B1/B2` vs `A` | Fold 4 (`23Q2`) `B1/B2` vs `A` | Fold 5 (`23Q3`) `B1/B2` vs `A` | Fold 6 (`23Q4`) `B1/B2` vs `A` | Folds Improved (`B1 / B2`) |
|---|---|---|---|---|---|---|---|---:|
| `1d` | `LAG_15M` | `+0.077 / +0.320` | `+0.179 / +0.140` | `+0.095 / +0.508` | `+0.043 / +0.039` | `-0.058 / -0.071` | `+1.834 / +1.580` | `1/6` / `1/6` |
| `1d` | `LAG_60M` | `+0.133 / +0.303` | `+0.201 / +0.181` | `+0.041 / +0.435` | `+0.040 / +0.040` | `-0.075 / -0.082` | `+1.203 / +1.193` | `1/6` / `1/6` |
| `1d` | `LAG_24H` | `+0.031 / +0.234` | `+0.160 / +0.164` | `+0.032 / +0.030` | `+0.038 / +0.036` | `-0.039 / -0.033` | `+0.164 / +0.131` | `1/6` / `1/6` |
| `3d` | `LAG_15M` | `+0.023 / +0.387` | `+0.029 / +0.038` | `+0.069 / +0.047` | `+0.035 / +0.036` | `-0.030 / +0.025` | `+0.009 / +0.009` | `1/6` / `0/6` |
| `3d` | `LAG_60M` | `+0.025 / +0.371` | `+0.052 / +0.101` | `+0.061 / +0.036` | `+0.038 / +0.044` | `-0.030 / +0.027` | `+0.007 / +0.009` | `1/6` / `0/6` |
| `3d` | `LAG_24H` | `+0.034 / +0.240` | `+0.007 / -0.029` | `+0.041 / +0.026` | `+0.021 / +0.024` | `+0.018 / +0.073` | `+0.008 / +0.016` | `0/6` / `1/6` |

- **Lag-Sensitivity Verdict:** Pooled sign never flips to improvement under any lag scenario — `B1` and `B2` consistently underperform frozen `B2_Pure_HAR_RV`. The sharp drop in `1d` fold-6 QLIKE degradation from `LAG_15M` (`+1.834`) to `LAG_24H` (`+0.164`) confirms that short-lag basis/funding spikes caused negative raw linear variance predictions (`6`–`8` days) during late-2023 basis swings, reinforcing that level-RV linear augmentation with historical derivatives is unreliable.

---

## 4. Data-Quality Forensics & Semantic Warnings

1. **Exact Historical OI Coverage Start Date:** Binary `HTTP HEAD` search on `https://data.binance.vision/data/futures/um/daily/metrics/BTCUSDT/` confirmed official daily `metrics` archives begin on **`2020-09-01`** (`HTTP 200`; `2020-08-31` returns `HTTP 404`). Across `2021-12-01`..`2023-12-31`, all `761/761` daily files exist (`0` 404s).
2. **Official `0E-8` Zero-OI Corruption Rows in `metrics`:** Official Binance `metrics` CSVs contain **`145` rows with `sum_open_interest = 0E-8` and `sum_open_interest_value = 0E-8`** across `9` dates (`2022-03-07`: `102` bars = 8.5 hours; `2022-03-08`: `15`; `2023-04-10`: `12`; `2023-06-06`: `4`; `2023-08-09`: `1`; `2023-11-11`: `1`; `2023-11-20`: `6`; `2023-11-23`: `2`; `2023-11-26`: `2`), plus `10` omitted rows = `155` missing valid points across `15` days. All `145` invalid rows were rejected fail-closed (`oi_btc > 0`), causing `3` additional training rows to be dropped from `B2` relative to `B1` without synthetic fill.
3. **Stale Runs & Large 5m OI Drops:** Detected `1` stale 40-minute freeze (`2022-05-28T16:40..17:15Z`, 8 identical readings of `82,253.685 BTC`) and `11` 5m OI drops `>= 5%` (largest `-8.37%` during the `2023-08-17T21:45Z` liquidation cascade).
4. **Whole Missing UTC Days in Mark/Index/Premium Klines:** `indexPriceKlines` (`3,172` missing bars, `11` full days), `markPriceKlines` (`869` missing bars, `3` full days), and `premiumIndexKlines` (`585` missing bars, `2` full days) directly caused `14 / 549` eval-day coverage exclusions (`perp_mark_index_basis_bps`: `10`, `premium_index_avg_1d_bps`: `6`, `premium_index_close_bps`: `2`, overlapping to `14` unique eval days).
5. **Semantics vs Native `um_oi_now` & Vintage Uncertainty:** Historical `metrics` (`sum_open_interest`) is a 5m period-end aggregated statistic (BTC contracts) — **not** a live `/fapi/v1/openInterest` (`um_oi_now`) snapshot. Neither historical first-seen publication lag nor retroactive exchange revisions are archived (`HISTORICAL_NATIVE_PIT: NO`).

---

## 5. Bounded Options DEV Feasibility Assessment

- **Deribit DVOL Index (`get_volatility_index_data`, `resolution="1D"`):** Verified `730 / 730` daily BTC DVOL observations across `2022-01-01`..`2023-12-31` (`HTTP 200`, `0` missing days). However, it is served via live JSON-RPC API with **no official signed `.CHECKSUM` static archive** and **no true first-seen publication timestamp**.
- **Single-Expiry ATM IV & Full Option-Chain History:** Deribit public REST (`get_book_summary_by_currency`) provides live snapshots only — **zero** official free historical archive exists for `atm_iv_7d`, `atm_iv_30d`, `iv_skew_proxy`, or `iv_term_spread_30d_7d`.
- **Decision:** `DVOL_ONLY` is **not** relabeled as the full N4 Options arm; full **Arms C & D remain `OPTIONS_FULL_DEV: NOT_READY`**.

---

## 6. Offline Test Verification

- **New N7 Targeted Tests ([`tests/test_derivatives_n7.py`](file:///d:/Workspaces/besttime-crypto-v2/tests/test_derivatives_n7.py)):** **3 / 3 PASS** covering checksum/DEV/evidence guards, funding jitter, signed premium index, `metrics` OI `0E-8` rejection & stale/jump detectors, strict `event_end + lag <= decision_at` (verifying `00:00Z` funding never leaks at `00:05Z` under `LAG_15M`), missing-source fail-closed behavior, matched-sample recomputation of `A`, 1d/3d purging, no native-PIT relabeling, and deterministic JSONL export.
- **Complete Offline Suite (`pytest -v`):** **88 / 88 PASS** (`10.35s`).
