# N8 Historical DVOL Incremental Forecasting Value Report (Real Historical DEV)

- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **Phase:** `N8 — DVOL Incremental Forecasting Value on Real Historical DEV`
- **Primary Frozen Baseline:** `B2_Pure_HAR_RV` (frozen in N6; unchanged)
- **DEV Window Evaluated:** `2022-01-01` through `2023-12-31` UTC (`2021-12` warmup; `2024–2026` excluded)
- **Provenance / Availability:** `HISTORICAL_NON_NATIVE_PIT_DEV` / `HISTORICAL_ASSUMED_PUBLICATION_LAG` (`HISTORICAL_NATIVE_PIT: NO`)
- **DVOL Integrity Class:** `RETRIEVED_RESPONSE_CONTENT_HASH_NOT_EXCHANGE_SIGNED` (`VERIFIED_WITH_LIMITATIONS`)
- **Full Options Arms (ATM IV / Term / Skew):** `NOT_READY` (`C_DVOL_ONLY` and `D_DVOL_ONLY` are strictly DVOL-only exploratory variants)
- **Confirmatory Tests / Independent OOS / G4:** `NOT_EXECUTED` / `NOT_STARTED` / `DISABLED`

---

## 1. Scientific Interpretation & Executive Answers (Q1–Q3)

All four fixed exploratory arms (`A_PRICE_ONLY`, `B_PRICE_PLUS_DERIVATIVES`, `C_DVOL_ONLY`, `D_DVOL_ONLY`) were fitted on **identical eligible training timestamps** and evaluated on **identical eligible evaluation timestamps** across 6 quarterly expanding DEV folds (`2022-Q3`..`2023-Q4`), two horizons (`1d`, `3d`), and three predefined conservative availability lags (`LAG_15M`, `LAG_60M`, `LAG_24H`).

- **Q1 — Does historical 1D DVOL improve price-only realized variance forecasts on historical DEV?**
  **No.** `C_DVOL_ONLY vs A` degraded pooled QLIKE, MSE, and MAE on **both** horizons and **all 3** lag scenarios (`1d`: `ΔQLIKE = +0.0615..+0.0652`, `n = 534`; `3d`: `ΔQLIKE = +0.0168..+0.0175`, `n = 520`), introducing `4` (`1d`) and `2` (`3d`) non-positive raw linear predictions (`5`–`9` floor clamps vs `0`–`1` for frozen `A`). An explicit attrition check removing `B`'s 14 missing-day gaps (`n = 548` for `1d`, `n = 534` for `3d`) produced virtually identical degradation (`+0.0649` / `+0.0172`), confirming the negative result is **not** driven by sample attrition.
- **Q2 — After controlling for DVOL, do historical Funding/OI/Basis features provide additional predictive information?**
  **No — they substantially worsen forecast error.** `D_DVOL_ONLY vs C_DVOL_ONLY` degraded pooled QLIKE by **`+0.235..+1.098`** on `1d` (with `14`–`50` non-positive raw predictions and `19`–`67` floor clamps, worsening **`6/6`** folds!) and **`+0.073..+0.129`** on `3d` (worsening **`5/6`** folds!). Adding DVOL to Derivatives (`D_DVOL_ONLY vs B`) also degraded `B` in every pooled cell (`1d`: `+0.206..+0.746`; `3d`: `+0.036..+0.062`).
  - *Mechanism Non-Claim:* Q2 does **not** identify leverage-liquidation (H1) or expectations (H2); historical 1D DVOL is a coarse 30-day volatility index proxy, not instrument-level option-chain data.
- **Q3 — Are any observed improvements stable across folds and publication-lag assumptions?**
  **No.** Every single one of the **`24 / 24`** pooled contrast × lag × horizon cells had positive (higher/worse) `ΔQLIKE`, `ΔMSE`, and `ΔMAE`. Isolated single-fold wins (e.g., `C_DVOL_ONLY` in `fold_2_2022Q4`: `-0.071` on `1d`) reversed sharply in other folds (`fold_1_2022Q3`: `+0.191`, `fold_6_2023Q4`: `+0.269`). In accordance with the research protocol, we report this negative result honestly and **stop** without expanding feature searches or tuning parameters.

---

## 2. Data Provenance, Empirical OHLC Semantics & Availability Lag

### Reused Verified Archives (Zero Redownloads)
- **Price (`um_kline_5m`, `2021-11`..`2023-12`):** Reused `26/26` cached verified N5 Binance Vision archives.
- **Derivatives (`2021-12`..`2023-12`):** Reused `861/861` cached verified N7 Binance Vision archives (`fundingRate`, `markPriceKlines`, `indexPriceKlines`, `premiumIndexKlines`, `metrics`).

### Historical Deribit DVOL (`resolution=1D`) Provenance & QA
- **Endpoint:** `GET https://www.deribit.com/api/v2/public/get_volatility_index_data?currency=BTC&start_timestamp=1640390400000&end_timestamp=1704067200000&resolution=1D`
- **Persisted Raw Response (outside evidence roots, Git-ignored):** `pit_research_exports/n8_historical_dvol/raw_dvol/deribit_dvol_BTC_1D_1640390400000_1704067200000.raw.json` (`SHA-256: 18afcccb78f24f845c95fd33b727afbaf556d0c85f36e598e8bd8f429fbdb678`, `RETRIEVED_RESPONSE_CONTENT_HASH_NOT_EXCHANGE_SIGNED`).
- **QA Audit (`2021-12-25`..`2023-12-31`):** `737 / 737` expected daily candles present and valid (`0` missing days, `0` malformed OHLC candles, `0` duplicates, `0` misaligned timestamps; `1` boundary candle at `2024-01-01T00:00:00Z` cleanly excluded by the `<= 2023-12-31` DEV guard).
- **Empirically Verified 1D Interval Semantics:** Spot-checking `2022-01-01T00:00:00Z` `1D` candle (`O=75.51, H=75.51, L=69.68, C=70.91`) against aggregated `resolution=3600` hourly candles over `[2022-01-01 00:00Z .. 23:59Z]` (`O=75.51, H=75.51, L=69.68, C=70.91`) confirmed exact `candle_start = ts`, `candle_end = candle_start + 24h`.
- **Actual DVOL Age at `decision_at = T 00:05:00Z`:** Because daily candles end at `00:00:00Z`, the `T-1` candle ending at `T 00:00:00Z` is **ineligible** at `T 00:05:00Z` under `LAG_15M` (`+15m = 00:15Z > 00:05Z`), `LAG_60M` (`01:00Z > 00:05Z`), and `LAG_24H` (`T+1 00:00Z > 00:05Z`). Consequently, the latest causally eligible `1D` candle under all three lags is `T-2` (`candle_end = T-1 00:00:00Z`), giving a constant actual age of **`86,700.0 seconds` (`24h 05m`)** at decision time!

### Machine-Readable Outputs (Outside Evidence Roots & Git)
- **Evaluation JSON:** `pit_research_exports/n8_historical_dvol/n8_dev_dvol_evaluation.json` (`SHA-256: da1713971d29830f3f1afeaa72404a0b4b935c8dfb9a238e163cb54f193b624d`)
- **Paired Loss Differentials JSONL (`12,648` rows):** `pit_research_exports/n8_historical_dvol/n8_paired_loss_differentials.jsonl` (`SHA-256: 3c9af393a1eaf90c2ee7860d33b8e384d59b0e38f1385c30a810069503fc1f24`)

---

## 3. Real 4-Arm Matched DEV Results (`2022-Q3` .. `2023-Q4`)

All 4 arms were refitted on identical `train_common` (`175, 260, 350, 438, 527, 619` rows for `1d`; `173, 258, 348, 436, 525, 617` for `3d`) and evaluated on identical `eval_common` (`n = 534` for `1d`; `n = 520` for `3d`).

### 3.1 Pooled Arm Metrics (Exact Identical Train & Eval Populations)

| Horizon | Lag | Arm | Matched `n` | QLIKE | MSE | MAE | Clamps | Non-Pos Raw |
|---|---|---|---:|---:|---:|---:|---:|---:|
| **1d** | `LAG_15M` | `A_PRICE_ONLY` (Frozen `B2`) | `534` | **`0.458388`** | **`1.025e-06`** | **`5.187e-04`** | `0` | `0` |
| **1d** | `LAG_15M` | `C_DVOL_ONLY` (`A + DVOL`) | `534` | `0.523543` | `1.099e-06` | `5.409e-04` | `9` | `4` |
| **1d** | `LAG_15M` | `B_PRICE_PLUS_DERIVATIVES` | `534` | `0.875889` | `1.663e-06` | `7.486e-04` | `13` | `8` |
| **1d** | `LAG_15M` | `D_DVOL_ONLY` (`B + DVOL`) | `534` | `1.621501` | `2.027e-06` | `7.835e-04` | `67` | `47` |
| **1d** | `LAG_60M` | `A_PRICE_ONLY` / `C_DVOL_ONLY` / `B` / `D_DVOL_ONLY` | `534` | **`0.458388`** / `0.523543` / `0.801164` / `1.495175` | `1.025e-06` / `1.099e-06` / `1.620e-06` / `1.953e-06` | `5.187e-04` / `5.409e-04` / `7.298e-04` / `7.698e-04` | `0/9/14/65` | `0/4/5/50` |
| **1d** | `LAG_24H` | `A_PRICE_ONLY` / `C_DVOL_ONLY` / `B` / `D_DVOL_ONLY` | `534` | **`0.463931`** / `0.525480` / `0.554914` / `0.760888` | `1.033e-06` / `1.090e-06` / `1.566e-06` / `1.912e-06` | `5.128e-04` / `5.380e-04` / `7.168e-04` / `7.676e-04` | `0/8/3/19` | `0/4/2/14` |
| **3d** | `LAG_15M` | `A_PRICE_ONLY` (Frozen `B2`) | `520` | **`0.398413`** | **`7.035e-07`** | **`5.558e-04`** | `1` | `0` |
| **3d** | `LAG_15M` | `C_DVOL_ONLY` (`A + DVOL`) | `520` | `0.415880` | `7.751e-07` | `6.009e-04` | `5` | `2` |
| **3d** | `LAG_15M` | `B_PRICE_PLUS_DERIVATIVES` | `520` | `0.483224` | `1.825e-06` | `8.763e-04` | `2` | `0` |
| **3d** | `LAG_15M` | `D_DVOL_ONLY` (`B + DVOL`) | `520` | `0.545179` | `1.922e-06` | `8.978e-04` | `15` | `6` |
| **3d** | `LAG_60M` | `A_PRICE_ONLY` / `C_DVOL_ONLY` / `B` / `D_DVOL_ONLY` | `520` | **`0.398413`** / `0.415880` / `0.491196` / `0.535025` | `7.035e-07` / `7.751e-07` / `1.783e-06` / `1.916e-06` | `5.558e-04` / `6.009e-04` / `8.618e-04` / `8.969e-04` | `1/5/9/11` | `0/2/1/4` |
| **3d** | `LAG_24H` | `A_PRICE_ONLY` / `C_DVOL_ONLY` / `B` / `D_DVOL_ONLY` | `520` | **`0.401648`** / `0.418417` / `0.455983` / `0.491752` | `7.062e-07` / `7.793e-07` / `1.316e-06` / `1.547e-06` | `5.554e-04` / `6.028e-04` / `7.559e-04` / `8.114e-04` | `1/5/2/9` | `0/2/1/1` |

### 3.2 Pooled Primary Contrasts (`ΔQLIKE = Aug - Base`; Positive = Aug Worse)

| Horizon | Lag | `C_DVOL_ONLY vs A` | `D_DVOL_ONLY vs C_DVOL_ONLY` | `D_DVOL_ONLY vs B` | `B vs A` | Attrition Check (`C_DVOL vs A`, no `B` gaps) |
|---|---|---:|---:|---:|---:|---:|
| **1d** | `LAG_15M` | `+0.065155` | `+1.097958` | `+0.745612` | `+0.417501` | `+0.064882` (`n=548`) |
| **1d** | `LAG_60M` | `+0.065155` | `+0.971631` | `+0.694011` | `+0.342776` | `+0.064882` (`n=548`) |
| **1d** | `LAG_24H` | `+0.061549` | `+0.235408` | `+0.205974` | `+0.090983` | `+0.064882` (`n=548`) |
| **3d** | `LAG_15M` | `+0.017467` | `+0.129299` | `+0.061954` | `+0.084812` | `+0.017193` (`n=534`) |
| **3d** | `LAG_60M` | `+0.017467` | `+0.119146` | `+0.043830` | `+0.092783` | `+0.017193` (`n=534`) |
| **3d** | `LAG_24H` | `+0.016769` | `+0.073335` | `+0.035769` | `+0.054335` | `+0.017193` (`n=534`) |

### 3.3 Fold-by-Fold `ΔQLIKE (Aug - Base)` (`LAG_15M` / `LAG_24H` Representative Breakdown)

| Horizon | Fold (`tr` / `ev` common) | `C - A` (`15m` / `24h`) | `D - C` (`15m` / `24h`) | `D - B` (`15m` / `24h`) | `B - A` (`15m` / `24h`) |
|---|---|---:|---:|---:|---:|
| `1d` | `fold_1_2022Q3` (`175` / `85`) | `+0.1906` / `+0.1535` | `+0.2268` / `+0.1663` | `+0.0968` / `+0.1099` | `+0.3206` / `+0.2100` |
| `1d` | `fold_2_2022Q4` (`260` / `90`) | `-0.0710` / `-0.0640` | `+0.0592` / `+0.1759` | `-0.1482` / `-0.0615` | `+0.1364` / `+0.1735` |
| `1d` | `fold_3_2023Q1` (`350` / `88`) | `-0.0028` / `+0.0115` | `+1.0797` / `+0.0231` | `+0.5744` / `+0.0012` | `+0.5024` / `+0.0334` |
| `1d` | `fold_4_2023Q2` (`438` / `89`) | `-0.0024` / `+0.0090` | `+0.2309` / `+0.0205` | `+0.1923` / `-0.0077` | `+0.0362` / `+0.0372` |
| `1d` | `fold_5_2023Q3` (`527` / `92`) | `+0.0138` / `+0.0030` | `+0.3802` / `+0.0583` | `+0.4634` / `+0.0926` | `-0.0694` / `-0.0314` |
| `1d` | `fold_6_2023Q4` (`619` / `90`) | `+0.2686` / `+0.2609` | `+4.5685` / `+0.9614` | `+3.2553` / `+1.0916` | `+1.5818` / `+0.1308` |
| `3d` | `fold_1_2022Q3` (`173` / `83`) | `+0.0504` / `+0.0386` | `+0.3362` / `+0.2461` | `+0.0109` / `+0.0590` | `+0.3756` / `+0.2257` |
| `3d` | `fold_2_2022Q4` (`258` / `88`) | `-0.0181` / `-0.0196` | `+0.0213` / `+0.0184` | `-0.0341` / `+0.0283` | `+0.0373` / `-0.0295` |
| `3d` | `fold_3_2023Q1` (`348` / `86`) | `+0.0585` / `+0.0605` | `+0.0263` / `+0.0080` | `+0.0401` / `+0.0423` | `+0.0446` / `+0.0262` |
| `3d` | `fold_4_2023Q2` (`436` / `87`) | `+0.0356` / `+0.0388` | `+0.0123` / `-0.0081` | `+0.0145` / `+0.0075` | `+0.0334` / `+0.0232` |
| `3d` | `fold_5_2023Q3` (`525` / `90`) | `-0.0370` / `-0.0338` | `-0.0089` / `+0.0664` | `-0.0697` / `-0.0396` | `+0.0238` / `+0.0722` |
| `3d` | `fold_6_2023Q4` (`617` / `86`) | `+0.0198` / `+0.0198` | `+0.4062` / `+0.1178` | `+0.4171` / `+0.1219` | `+0.0089` / `+0.0157` |

*(Full `LAG_60M` fold tables, per-fold coefficients, and SHA-256 model fingerprints for all 4 arms are preserved in `n8_dev_dvol_evaluation.json`.)*

---

## 4. Offline Test Verification

- **New N8 Targeted Tests ([`tests/test_dvol_n8.py`](file:///d:/Workspaces/besttime-crypto-v2/tests/test_dvol_n8.py)):** **3 / 3 PASS** covering daily DVOL candle end-time (`candle_end = candle_start + 24h`), content-hash verification, `2024+` DEV & evidence-root guards, `00:05:00Z` publication-lag exclusion of the `00:00Z`-ending candle (`dvol_age_seconds == 86_700.0`), zero DVOL look-ahead, fail-closed missingness/duplicates, strict non-substitution of ATM IV / skew / term structure, identical 4-arm train/eval populations, and exact paired loss-differential parity.
- **Complete Offline Repository Suite (`pytest -v`):** **91 / 91 PASS** (`22.41s`).
