# N6 Real-DEV Baseline Reliability & Freeze Report

- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **Phase:** `N6 — Real-DEV Baseline Reliability & Freeze`
- **Primary Frozen Baseline:** `B2_Pure_HAR_RV` (1 / 7 / 30 calendar-day 24/7 HAR-RV; unchanged from N4)
- **Historical DEV Provenance:** `HISTORICAL_NON_NATIVE_PIT_DEV` (`2020-01-01`..`2023-12-31` UTC; `2024–2026` excluded)
- **Diagnostic Artifact (outside evidence roots, Git-ignored):** `pit_research_exports/n6_reliability/n6_reliability_diagnostics.json` (`SHA-256: c782d8c584956b09d0ad96c8dc90d6cc8220e754bf2c6883ece9a25059e465cf`)
- **Confirmatory Tests / Independent OOS / G4:** `NOT_EXECUTED` / `NOT_STARTED` / `DISABLED`

---

## 1. Forecast-Contract & Timing Verification

Audited all four execution paths ([`pit_research/targets.py`](file:///d:/Workspaces/besttime-crypto-v2/pit_research/targets.py), [`pit_research/historical.py`](file:///d:/Workspaces/besttime-crypto-v2/pit_research/historical.py), [`pit_research/baselines.py`](file:///d:/Workspaces/besttime-crypto-v2/pit_research/baselines.py), [`pit_research/comparisons.py`](file:///d:/Workspaces/besttime-crypto-v2/pit_research/comparisons.py)):

### Defects Found & Closed (Fail-Closed Hardening)

1. **N4 Comparative Callers:** While `build_comparative_panel()` already enforced `target_start >= decision_at`, downstream comparative entrypoints (`purged_comparative_split()`, `ComparativeArmModel.fit()`, `ComparativeArmModel.predict_row()`, `compare_arms_paired()`, `run_expanding_dev_folds()`) previously accepted manually constructed `ComparativeRow` objects without re-checking `target_start >= decision_at` or exact horizon window length. Added `_validate_causal_comparative_row()` to fail closed with `ValueError` on every comparative path, and added provenance/native-only guards to `build_comparative_panel()`.
2. **N5 DEV Evaluator:** Added a default fail-closed guard (`allow_legacy_calendar_overlap: bool = False`) to `evaluate_baselines_expanding_dev()` rejecting any `ForecastRow` with `target_start < decision_at` or invalid window length. Legacy `build_forecast_panel(..., enforce_causal_target_start=False)` remains strictly labeled `calendar_utc_day_legacy` for N3 backwards compatibility only.

### Verified Primary `00:05:00Z` Contract Properties

| Contract Invariant | Verified Value / Behavior |
|---|---|
| Decision timestamp (`decision_at`) | `YYYY-MM-DDT00:05:00.000Z` (`decision_offset_ms = 300_000`) |
| Historical feature availability (`HISTORICAL_NON_NATIVE_PIT_DEV`) | `YYYY-MM-DDT00:01:15.000Z` (Perp) / `00:01:05.000Z` (Spot) under explicit `HOURLY_COLLECTOR_SCHEDULE_MIRROR_CONSERVATIVE`, strictly separate from native `response_received_ms` |
| Causal ordering | `feature_available_at (00:01:15Z) <= decision_at == target_start (00:05:00Z) < target_end < target_observed_at` |
| Exact forecast windows & return counts | `1d`: `[00:05:00.000Z .. +24h - 1ms]` (`288` contiguous 5m returns + 1 anchor close); `3d`: `[00:05:00.000Z .. +72h - 1ms]` (`864` contiguous 5m returns, `3` consecutive 288-return days) |
| Target scaling | `daily_mean_rv` (exact average daily RV across `h` days: `sum(rv_h) / h`) for both `1d` and `3d` |
| Target maturation before fitting | `purged_chronological_split()` requires `target_end <= train_cutoff_ms` AND `target_observed_at <= train_cutoff_ms` plus post-cutoff `embargo_days = horizon_days` |
| Real-data N4 vs N5 integration parity | Verified bit-for-bit (`< 1e-15`) across `rv_1d`, `rv_7d`, `rv_30d`, `target_start`, `target_end`, `target_observed_at`, and `target_value` on real `um_kline_5m` (`2022-02-01..05`) and in offline regression tests (`tests/test_reliability_n6.py`) |

---

## 2. Exact Matched-Sample Evaluation (`um_kline_5m`, `2020–2023` DEV)

Computed strictly via existing `MODEL_REGISTRY`, `evaluate_forecasts()`, and `qlike_loss()`. On `um_kline_5m`, all 6 baselines (`B0`–`B5`) have **identical** original valid forecast counts matching the common intersection (`1,094` for `1d`; `1,086` for `3d`), with **zero** cross-model sample-size mismatch:

- **`h=1d` Sample Accounting:** `1,095` requested (`2021–2023`), `1,094` original valid per model (`B0`–`B5`), **`1,094`** matched intersection, `1` excluded (`2023-12-31`: `TARGET_NOT_MATURE` because `2024-01` is excluded).
- **`h=3d` Sample Accounting:** `1,089` requested (`2021–2023` post-embargo), `1,086` original valid per model (`B0`–`B5`), **`1,086`** matched intersection, `3` excluded (`2023-12-29..31`: `TARGET_NOT_MATURE`).

### Pooled Matched Results & Paired Loss Differentials Relative to Primary `B2`

*(Convention: `Δ vs B2 = L(model) - L(B2)`; negative = lower loss than `B2`, positive = higher loss than `B2`. Descriptive historical DEV only.)*

| Horizon | Model | Orig Valid | Matched | QLIKE (`Δ vs B2`) | MSE (`Δ vs B2`) | MAE (`Δ vs B2`) | Clamps / Insanity / Non-Pos Raw |
|---|---|---:|---:|---|---|---|---|
| **1d** | `B0` Last-RV | `1,094` | `1,094` | `0.551499` (`+0.106435`) | `9.331e-06` (`+2.937e-06`) | `9.451e-04` (`-7.833e-05`) | `35` / `0` / `0` |
| **1d** | `B1` EWMA (`0.94`) | `1,094` | `1,094` | `0.464189` (`+0.019124`) | `6.690e-06` (`+2.963e-07`) | `9.716e-04` (`-5.184e-05`) | `0` / `0` / `0` |
| **1d** | **`B2` Pure HAR-RV (Primary)** | `1,094` | `1,094` | **`0.445065`** (`0.000000`) | **`6.394e-06`** (`0.000e+00`) | `1.023e-03` (`0.000e+00`) | **`0` / `0` / `0`** |
| **1d** | `B3` HAR-RS | `1,094` | `1,094` | `1.200378` (`+0.755313`) | `9.949e-06` (`+3.556e-06`) | `1.144e-03` (`+1.209e-04`) | `38` / `0` / **`37`** |
| **1d** | `B4` HAR-CJ | `1,094` | `1,094` | `0.918993` (`+0.473929`) | `7.246e-06` (`+8.518e-07`) | `1.136e-03` (`+1.126e-04`) | `23` / `0` / **`21`** |
| **1d** | `B5` HARQ | `1,094` | `1,094` | `0.483706` (`+0.038641`) | `1.654e-05` (`+1.014e-05`) | `1.418e-03` (`+3.948e-04`) | `25` / **`25`** / **`22`** |
| **3d** | `B0` Last-RV | `1,086` | `1,086` | `0.572243` (`+0.177086`) | `7.033e-06` (`+3.444e-06`) | `9.699e-04` (`-4.680e-05`) | `55` / `0` / `0` |
| **3d** | `B1` EWMA (`0.94`) | `1,086` | `1,086` | `0.377258` (`-0.017899`) | `3.786e-06` (`+1.968e-07`) | `8.836e-04` (`-1.331e-04`) | `0` / `0` / `0` |
| **3d** | **`B2` Pure HAR-RV (Primary)** | `1,086` | `1,086` | **`0.395157`** (`0.000000`) | **`3.589e-06`** (`0.000e+00`) | `1.017e-03` (`0.000e+00`) | **`0` / `0` / `0`** |
| **3d** | `B3` HAR-RS | `1,086` | `1,086` | `0.438073` (`+0.042915`) | `4.030e-06` (`+4.410e-07`) | `1.018e-03` (`+1.737e-06`) | `2` / `0` / `1` |
| **3d** | `B4` HAR-CJ | `1,086` | `1,086` | `0.436537` (`+0.041380`) | `3.734e-06` (`+1.442e-07`) | `1.033e-03` (`+1.588e-05`) | `1` / `0` / `1` |
| **3d** | `B5` HARQ | `1,086` | `1,086` | `0.359506` (`-0.035651`) | `4.360e-06` (`+7.710e-07`) | `1.065e-03` (`+4.823e-05`) | `0` / `0` / `0` |

### Chronological Fold QLIKE Differentials (`L(model) - L(B2)`)

| Horizon | Fold (`n`) | `B0 - B2` | `B1 - B2` | `B3 - B2` | `B4 - B2` | `B5 - B2` |
|---|---|---:|---:|---:|---:|---:|
| `1d` | `fold_1_eval_2021` (`365`) | `+0.147205` | `+0.064274` | `+1.516131` | `+0.896454` | `+0.336005` |
| `1d` | `fold_2_eval_2022` (`365`) | `-0.027742` | `+0.008967` | `+0.255186` | `+0.447122` | `-0.086422` |
| `1d` | `fold_3_eval_2023` (`364`) | `+0.200098` | `-0.015964` | `+0.493906` | `+0.077124` | `-0.134134` |
| `3d` | `fold_1_eval_2021` (`363`) | `+0.162628` | `+0.039094` | `+0.136911` | `+0.112011` | `+0.005441` |
| `3d` | `fold_2_eval_2022` (`363`) | `+0.098823` | `-0.020487` | `-0.019078` | `+0.003745` | `-0.042075` |
| `3d` | `fold_3_eval_2023` (`360`) | `+0.270579` | `-0.072758` | `+0.010646` | `+0.008109` | `-0.070608` |

---

## 3. March 2020 Shock Sensitivity Diagnostic

### Extreme Leverage Observations (`um_kline_5m`, 4-Year Median `rv_1d = 0.000728`, Mean `= 0.001493`)

| Decision Date | Feature Day | `rv_1d` (`× median`) | `rs_pos_1d` | `rs_neg_1d` | `j_1d` | `sqrt_rq_1d` | `target_1d` | `target_3d` |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| `2020-03-12` | `2020-03-11` | `0.00139` (`1.9×`) | `0.00077` | `0.00062` | `0.00030` | `0.00254` | **`0.05295`** | `0.05882` |
| `2020-03-13` | `2020-03-12` | **`0.05296` (`72.8×`)** | `0.01443` | **`0.03854`** | `0.00048` | `0.15941` | **`0.11584`** | `0.04438` |
| `2020-03-14` | `2020-03-13` | **`0.11579` (`159.1×`)** | **`0.06696`** | `0.04883` | **`0.00511`** | **`0.25082`** | `0.00768` | `0.01296` |

### Explicitly Labeled Diagnostic: WITH vs WITHOUT `2020-03-12..14` in Training Sample

> [!NOTE]
> This is a **diagnostic sensitivity check only**. Legitimate extreme-market observations are **NOT** discarded from the frozen models, and existing `B2`–`B5` definitions are **NOT** altered.

| Horizon | Model | WITH Crisis: QLIKE (Non-Pos / Clamps / Ins.) | WITHOUT `2020-03-12..14`: QLIKE (Non-Pos / Clamps / Ins.) | `Δ QLIKE` | Fold Concentration |
|---|---|---|---|---:|---|
| **1d** | `B2` Pure HAR-RV | `0.445065` (`0` / `0` / `0`) | `0.435923` (`0` / `0` / `0`) | `-0.009142` | Stable across all 3 folds (`0` negative raw in both) |
| **1d** | `B3` HAR-RS | `1.200378` (`37` / `38` / `0`) | **`0.434708` (`0` / `0` / `0`)** | **`-0.765669`** | Persisted in all 3 folds (`20`, `7`, `10` non-pos); completely eliminated (`0/0/0`) without 3 crisis rows |
| **1d** | `B4` HAR-CJ | `0.918993` (`21` / `23` / `0`) | **`0.422487` (`0` / `0` / `0`)** | **`-0.496506`** | Persisted in all 3 folds (`10`, `7`, `4` non-pos); completely eliminated (`0/0/0`) without 3 crisis rows |
| **1d** | `B5` HARQ | `0.483706` (`22` / `25` / `25`) | `0.402820` (`2` / `2` / `2`) | `-0.080886` | Instability concentrated **entirely in Fold 1 (`2021`)** (`25` insanity triggers vs `0` in Folds 2 & 3!) |
| **3d** | `B2` Pure HAR-RV | `0.395157` (`0` / `0` / `0`) | `0.373054` (`0` / `0` / `0`) | `-0.022104` | Stable across all 3 folds |
| **3d** | `B3` HAR-RS | `0.438073` (`1` / `2` / `0`) | `0.373690` (`0` / `0` / `0`) | `-0.064383` | Mild Fold 1 effect (`1` non-pos -> `0`) |
| **3d** | `B4` HAR-CJ | `0.436537` (`1` / `1` / `0`) | `0.370720` (`0` / `0` / `0`) | `-0.065817` | Mild Fold 1 effect (`1` non-pos -> `0`) |
| **3d** | `B5` HARQ | `0.359506` (`0` / `0` / `0`) | `0.347192` (`2` / `2` / `2`) | `-0.012314` | Stable across all 3 folds |

**Diagnosis:** Because unweighted `L2` OLS in raw variance levels squares residuals (`~159^2 ≈ 25,000×` leverage), just three crisis rows permanently warped `B3` (`rs_pos_1d = -2.49` -> `-1.85`) and `B4` (`j_1d = -4.54` -> `-1.92`) across all three expanding folds, whereas `B5` recovered by Fold 2 (`0` triggers in `2022–2023`) and `B2` stayed strictly positive throughout. Any robust alternative (e.g., log-RV HAR, QLIKE-weighted WLS, or non-negativity-constrained estimation) must be proposed only as a **separate pre-registered future variant**, not retrofitted into frozen `B2`–`B5`.

---

## 4. Spot / Perp Intersecting-Date Comparability

- **Sample-Composition Discrepancy Quantified:** Binance Spot's `470` missing 5m bars (`16` maintenance/outage intervals) and `8` anomalous closing timestamps excluded `371 / 1,461` (`25.4%`) Spot daily rows under strict 30-day completeness (`1,073` Spot ready vs `1,429` Perp ready for `1d`; `1,042` common ready).
- **Crisis Presence Asymmetry Confirmed:** For all three crisis decision dates (`2020-03-12`, `2020-03-13`, `2020-03-14`), **`um_ready = True` while `spot_ready = False`** (Spot's `2020-03-04` outage invalidated Spot's 30d window through `2020-04-03`).

### View A (Same Eval Dates, Original Train Pools) vs View B (Exact Same Train AND Eval Dates)

| Horizon (`Matched n`) | Model | View A: Perp QLIKE / Spot QLIKE (`P - S`) | View B (Strict Common Train+Eval): Perp QLIKE / Spot QLIKE (`P - S`) |
|---|---|---|---|
| **1d** (`n = 856`) | `B0` | `0.567764` / `0.530001` (`+0.037763`) | `0.566828` / `0.529695` (`+0.037132`) |
| **1d** (`n = 856`) | `B1` | `0.480990` / `0.451128` (`+0.029862`) | `0.480991` / `0.451128` (`+0.029863`) |
| **1d** (`n = 856`) | `B2` | `0.468377` / `0.385763` (`+0.082614`) | **`0.400650` / `0.386581` (`+0.014070`)** |
| **1d** (`n = 856`) | `B3` | `1.222021` / `0.384289` (`+0.837732`) | **`0.400301` / `0.385777` (`+0.014524`; `0`/`0` non-pos)** |
| **1d** (`n = 856`) | `B4` | `0.974389` / `0.385503` (`+0.588887`) | **`0.403518` / `0.386792` (`+0.016726`; `0`/`0` non-pos)** |
| **1d** (`n = 856`) | `B5` | `0.466249` / `0.359035` (`+0.107214`) | **`0.374893` / `0.357889` (`+0.017004`)** |
| **3d** (`n = 840`) | `B2` | `0.415445` / `0.319205` (`+0.096240`) | **`0.329542` / `0.320097` (`+0.009445`)** |
| **3d** (`n = 840`) | `B3` | `0.420885` / `0.318087` (`+0.102798`) | **`0.328632` / `0.318953` (`+0.009679`)** |
| **3d** (`n = 840`) | `B4` | `0.461754` / `0.317223` (`+0.144531`) | **`0.331507` / `0.319411` (`+0.012095`)** |
| **3d** (`n = 840`) | `B5` | `0.379826` / `0.309921` (`+0.069905`) | **`0.317262` / `0.308708` (`+0.008554`)** |

**Conclusion:** Over **98%** of the apparent Spot advantage on `B3` (`+0.838` -> `+0.015`) and `B4` (`+0.589` -> `+0.017`) was a training-sample composition artifact from Spot's March 2020 outage. Once matched on identical train+eval dates (View B), Perp and Spot behave nearly identically, with only a `+0.009` to `+0.017` QLIKE microstructure difference. Spot cross-validation must **never** be cited as model-superiority confirmation when train/eval date sets differ.

---

## 5. Price-Only Baseline Freeze Declaration

- **Decision:** **`PRIMARY_BASELINE = B2_Pure_HAR_RV`** is **FROZEN** (no contract or numerical-correctness defect exists; zero negative raw forecasts and zero floor clamps across all `1,094` `1d` and `1,086` `3d` Perp DEV days; lowest pooled `1d` QLIKE `0.445065` and lowest pooled MSE on both `1d` and `3d`).
- **Prespecified Robustness Baselines:** `B0` (Last-RV), `B1` (EWMA `lambda=0.94`), `B3` (HAR-RS), `B4` (HAR-CJ), `B5` (HARQ with study insanity filter). `B5` (HARQ) is **NOT** promoted despite having the lowest pooled `3d` DEV QLIKE (`0.359506`), avoiding post-hoc DEV selection bias and respecting its Fold 1 `1d` instability (`25` insanity triggers).
- **Locked Freeze Specification:**
  - **Stream / Asset:** `BTCUSDT` `um_kline_5m` (Spot `spot_kline_5m` diagnostic only).
  - **Primary / Secondary Horizons & Scale:** `1d` primary (`288` 5m returns), `3d` secondary (`864` 5m returns), both `daily_mean_rv`.
  - **Primary / Secondary Metrics:** `QLIKE` primary; `MSE`, `MAE` secondary.
  - **Feature Eligibility:** Strict 289-bar contiguous daily RV (`rv_1d`, `rv_7d`, `rv_30d`, 24/7 calendar days); zero gap bridging/interpolation.
  - **Forecast Timing:** `decision_at = 00:05:00.000Z`, `target_start = 00:05:00.000Z`, `enforce_causal_target_start = True` (mandatory fail-closed across all comparative and DEV paths).
  - **Split Rules:** Expanding chronological DEV folds (`2020 -> 2021`, `2020–2021 -> 2022`, `2020–2022 -> 2023`), strict label maturity (`target_end <= cutoff` & `target_observed_at <= cutoff`), post-cutoff `embargo_days = horizon_days`.
  - **Historical DEV Provenance:** `HISTORICAL_NON_NATIVE_PIT_DEV` (`97/97` verified Binance Vision archives, `2020–2023`; `2019-12` Perp confirmed `404`; `2024–2026` excluded).
  - **Frozen `B2_Pure_HAR_RV` Fold Fingerprints (`um_kline_5m`):**
    - `h=1d`: `fold_1 = 7d7761c2602d...`, `fold_2 = 3a652a58bcab...`, `fold_3 = 69f47a88bbc0...`
    - `h=3d`: `fold_1 = 4142d67e108b...`, `fold_2 = fd51b7debd85...`, `fold_3 = 97c5b924d958...`
  - **Known Weaknesses & Exclusions:** Unweighted level-RV OLS sensitivity in multi-component robustness baselines (`B3`/`B4`/`B5` on March 2020); `B0` `p01` floor clamping in quiet regimes (`35`/`55` days); `2020-01` Perp warmup (`31` insufficient-history days); `2023-12-31` (`1d`) / `2023-12-29..31` (`3d`) immature boundary days.

---

## 6. Dataset-Readiness Inventory for Next Comparative Study (Arms A–D)

Verified via live `HTTP HEAD` / 1-row metadata probes only (zero bulk derivatives/options downloads executed):

| Arm / Source | Historical Values (`2020–2023`) | True First-Observed / Publication Time Known? | Exploratory DEV Availability Rule Feasible? | Native-PIT Currently Sufficient? | Missingness / Arm-Matching Impact |
|---|---|---|---|---|---|
| **Arm A:** Price-Only (`um_kline_5m`) | **YES** (`2020-01..2023-12`, `48/48` verified, `0` gaps) | No (bar `close_time` only) | **YES** (`HOURLY_COLLECTOR_SCHEDULE_MIRROR_CONSERVATIVE`, `:01:15Z`) | No (~25h soak) | **READY (`REAL_PRICE_DEV: READY`)** |
| **Arm B (Subset 1):** Funding (`fundingRate`) & Mark/Index (`markPriceKlines`, `indexPriceKlines`) | **YES** (`2020-01..2023-12`, `HTTP 200` confirmed) | No | **YES** (fixed 8h UTC funding settlement + conservative `:03:00Z` offset; 5m mark/index `:01:15Z`) | No (~25h soak) | Cleanly matchable across `2020–2023` (note `perp_spot_kline_basis_bps` inherits Spot's 16 historical outages!) |
| **Arm B (Subset 2):** Open Interest (`metrics` / `um_oi_hist5`) | **PARTIAL ONLY** (`2020-01-01` returns `HTTP 404`; archive begins **`2021-12-01`**, `HTTP 200` confirmed through `2023-12-31`) | **NO** (Binance issue #491; true first-seen publication lag & freeze revisions are unobservable historically) | Partial only for `2021-12..2023-12`; `oi_hist5_first_seen_lag_s` is **unobservable** in historical DEV | No (~25h soak) | Blocks full `2020–2023` Arm B matching (`DERIVATIVES_DEV: PARTIAL`) |
| **Arm C (Subset 1):** Deribit DVOL (`deribit_dvol_btc`) | **PARTIAL ONLY** (`2020-01-01` returns `0` rows; DVOL launched `2021-03-24`; `2021-04-01` returns `HTTP 200`) | **NO** (candle timestamp only) | Partial exploratory DEV feasible for `2021-04..2023-12` (DVOL-only subset) | No (~11m N2 smoke) | Missing all of `2020` and `2021-Q1` |
| **Arm C (Subset 2):** Deribit Option Chain (`atm_iv_7d`, `atm_iv_30d`, `iv_skew_proxy`, `iv_term_spread_30d_7d`) | **NO** (Deribit `get_book_summary_by_currency` is live-snapshot only; no free official historical chain archive) | **NO** | **NO** (historical option book quotes absent) | No (~11m N2 smoke; also 30d monthly expiry calendar gap observed on `2026-12-06`) | Blocks full 7-feature Arm C historically (**`OPTIONS_DEV: NOT_READY`**) |
| **Arm D:** All Sources Combined | **NOT READY** for full locked N4 spec | **NO** | Only as a scoped exploratory sub-study (e.g., `2021-04..2023-12` Price + Funding/Basis + DVOL, and `2021-12..2023-12` +OI) unless third-party option chain history is acquired | **NO** (`0/4` arms ready; requires `>= 30d` warmup + `>= 180d` continuous 11-stream native-PIT collection) | Full Arm D requires matched timestamps across all active sources |

### Shortest Valid Path Forward

1. **Immediate Historical Exploratory Step (N7 option):** Run a clearly scoped historical DEV pilot testing **Funding + Mark/Index Basis (`2020–2023`)**, **DVOL-only (`2021-04..2023-12`)**, and **OI `metrics` (`2021-12..2023-12`, omitting native-only `oi_hist5_first_seen_lag_s`)** against frozen `B2_Pure_HAR_RV` on explicitly matched date intersections — while labeling it exploratory `HISTORICAL_NON_NATIVE_PIT_DEV`.
2. **Definitive Confirmatory Path (Full Arms A–D & Independent OOS):** Deploy the hardened 11-stream Native-PIT Collector (after resolving production blockers `CLOCK_SYNC`, `OFF_HOST_REPLICATION`, and release commit approval) to accumulate continuous, sealed Binance + Deribit native-PIT history (`>= 210` calendar days including 30d warmup).

---

## 7. Offline Test Verification

- **New N6 Regression Suite ([`tests/test_reliability_n6.py`](file:///d:/Workspaces/besttime-crypto-v2/tests/test_reliability_n6.py)):** **3 / 3 PASS** (fail-closed `target_start < decision_at` rejection across all N4 comparative entrypoints, fail-closed `evaluate_baselines_expanding_dev` guard on legacy calendar overlap, and bit-for-bit N4/N5 integration parity for `1d` and `3d`).
- **Complete Offline Repository Suite (`pytest -v`):** **85 / 85 PASS** (`12.48s`).
