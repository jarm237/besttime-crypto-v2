# HAR-RV Historical PIT Inventory & Dependency Map

- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **Source Commit (`HEAD`):** `fd9ccaf8ad61b057ed04fd81a600035c1ef7428d` (working tree includes N1–N8, forward HAR-RV, and `pit_research/historical_pit_eval.py`)
- **Inventory Generated (UTC):** `2026-12-09T20:35:26.952Z`
- **Canonical Operational Evidence Verified:** `D:\pit_forward_forecasts\logs\verify_password_principal_latest.json` (`all_checks_pass=true`, `user=BesttimePitCollector`, `TASK_LOGON_PASSWORD`, `trading=DISABLED`)
- **Live Isolation Guarantee:** Zero modifications to `D:\pit_forward_forecasts`, `D:\pit_forward_evidence\btc_native_pit_v1`, `E:\pit_forward_backup`, or any `BesttimePitForward*` / `BesttimeHarRv*` scheduled task.

---

## 1. Frozen Model Contracts & Prediction Interface

| Property | Frozen 1D Model | Frozen 3D Model |
|---|---|---|
| **Artifact Path (Read-Only)** | `D:\pit_forward_forecasts\models\har_rv_1d_frozen_v1.json` | `D:\pit_forward_forecasts\models\har_rv_3d_frozen_v1.json` |
| **Artifact SHA-256** | `342b3568d9286064c7c0eafaabbf7f6111db5d2c64a783a79657e6feab55d4ea` | `047b7e5b87e7284850984c7059491d36a3556b5ee7b6f90174f8a4f4e0a160b7` |
| **Model Fingerprint** | `6233a7b58ae16a3128b3b59b0cd730d11e61049456bc7d6c9c9c81e2d4d25cc6` | `ff16bac590c427f9c58ade7f9643cb10955eb6199217987cf534e39603aff84a` |
| **Model Identity / Family** | `B2_Pure_HAR_RV_v1.0` (`PureHARRVModel`, OLS `ridge_alpha=0.0`) | `B2_Pure_HAR_RV_v1.0` (`PureHARRVModel`, OLS `ridge_alpha=0.0`) |
| **Loader & Inference Interface** | `pit_research.forward_har.load_frozen_har_rv_artifact()` | `pit_research.forward_har.load_frozen_har_rv_artifact()` |
| **Asset / Stream** | `BTCUSDT` · `um_kline_5m` (Binance USD-M Perpetual 5m klines) | `BTCUSDT` · `um_kline_5m` |
| **Feature Schema (Order)** | `["rv_1d", "rv_7d", "rv_30d"]` (`1/7/30` 24/7 calendar days) | `["rv_1d", "rv_7d", "rv_30d"]` (`1/7/30` 24/7 calendar days) |
| **Normalization Policy** | `NONE_RAW_DAILY_RV_LEVELS_OLS` | `NONE_RAW_DAILY_RV_LEVELS_OLS` |
| **Coefficients** | `b0=5.38134e-4`, `b1=0.343126`, `b7=0.218420`, `b30=0.080596` | `b0=6.92602e-4`, `b1=0.188471`, `b7=0.248120`, `b30=0.103437` |
| **Positive Floor (Train `p01`)** | `4.012641e-5` | `7.065502e-5` |
| **Train Target Mean (Climatology)** | `1.505338e-3` | `1.506990e-3` |
| **Frozen Training Period** | `2020-02-01T00:05:00Z .. 2023-12-30T00:05:00Z` (`n=1,429`) | `2020-02-01T00:05:00Z .. 2023-12-28T00:05:00Z` (`n=1,427`) |
| **Target Definition** | Next 24h rolling RV `[00:05:00Z .. +24h - 1ms]` (`288` 5m returns, `daily_mean_rv`) | Next 72h rolling mean daily RV `[00:05:00Z .. +72h - 1ms]` (`864` 5m returns, `daily_mean_rv`) |
| **Primary Loss / Maturity** | `QLIKE` (secondary `MSE`, `MAE`) · mature at `target_end + 60s` | `QLIKE` (secondary `MSE`, `MAE`) · mature at `target_end + 60s` |

---

## 2. Historical Datasets, Provenance & Exposure History

| Data Source | Span (UTC) | Checksum / Integrity | PIT Class | Exposure / Contamination Status |
|---|---|---|---|---|
| Binance Vision `um_kline_5m` (N5 DEV cache, read-only) | `2020-01`..`2023-12` (`48` ZIPs) | `48/48` official `.CHECKSUM` SHA-256 PASS (`0` missing bars) | **`PIT_RECONSTRUCTED`** | `IN_SAMPLE_TRAIN_DEV` (used to fit frozen B2 & select primary baseline in N5/N6) |
| Binance Vision `um_kline_5m` (Isolated Replay cache) | `2024-01`..`2026-11` (`35` ZIPs) | `35/35` official `.CHECKSUM` SHA-256 PASS (`0` missing bars) | **`PIT_RECONSTRUCTED`** | Post-training for frozen B2, **BUT** `2024–2025` is `G0 WF_VAL / QUASI_OOS`, `2026-01..07` is `G0 BURNED`, `2026-08..11` is `PRE_FREEZE QUASI_OOS` per `G0_EXPOSURE_REGISTER_20261202.csv` |
| Combined Replay Bundle (`83` monthly archives) | `2020-01`..`2026-11` (`727,488` 5m bars) | Bundle SHA-256 `aac4251fba451abbf5db7e5a75d7f9ca95cdeba981b822b92f5b2a7140694cff` (`0` missing, `0` dups, `0` anomalous) | **`PIT_RECONSTRUCTED`** | `DIAGNOSTIC_ONLY` (`clean=false`, `use_for_promotion=false`) |
| Forward Warmup REST Cache (read-only, untouched) | `2026-10-20`..`2026-12-08` (`50` days) | Content SHA-256 `4c37f796...` (`14,400/14,400` bars) | **`PIT_RECONSTRUCTED`** | Not used in historical replay (isolated to live forward pipeline) |
| Native-PIT 11-Stream Collector (`btc_native_pit_v1`) | `2026-12-08T05:43:26Z`..present | `worker.lock=active`, SQLite `quick_check=ok`, `11/11` streams | **`PIT_VERIFIED`** | Untouched; `<2` days elapsed (`<31d` warmup), accumulating prospectively |

- **Existing Economic / Backtest Tooling Audit:** Both `G0_CONTRACT_v2.1a_FINAL_20261202.md` (§6) and `N1_N8_HISTORICAL_DEV_RESEARCH_SYNTHESIS.md` (§1) confirmed `ECONOMIC_EFFECTIVENESS = NOT_EVALUATED` with zero pre-existing execution/backtest engine in `pit_research/`. Therefore, a minimal, pre-registered causal volatility-targeting economic evaluator was added directly inside `pit_research/historical_pit_eval.py` reusing all existing `pit_research` primitives.
- **Cross-Asset Scope:** Frozen models strictly contract `BTCUSDT` (`um_kline_5m`); ETH and other assets are `OUT_OF_MODEL_CONTRACT`.

---

## 3. Executable Dependency Map

```text
Historical Sources (83 official Binance Vision um_kline_5m ZIP+.CHECKSUM, 2020-01..2026-11, 727,488 bars)
    ↓
PIT Availability Reconstruction (PIT_RECONSTRUCTED: LAG_75S_COLLECTOR_MIRROR, LAG_15M, LAG_60M; observed_at=NULL)
    ↓
Existing Feature Factory (pit_research.targets.compute_daily_realized_metrics -> rv_1d, rv_7d, rv_30d, rs+/rs-)
    ↓
Frozen Model Inference (load_frozen_har_rv_artifact SHA-256 + fingerprint verified -> isolated replay SQLite)
    ↓
Historical Outcome Matching (matured 1D 288-ret / 3D 864-ret RV + causal 00:05Z open->open & +5m delay returns)
    ↓
Statistical Evaluation (QLIKE, RMSE, MAE, MZ, Spearman, DirAcc, Block-Bootstrap 95% CI, HAC DM, N_eff, Regimes)
    ↓
Economic Evaluation (Pre-registered Vol-Targeting, 0/5/10/20 bps friction, drift, Matched B&H / EWMA / FKO)
    ↓
Candidate Verdict & Phase F (Purged 2022-2023 CV -> Locked & WF 2024-2026 C4_WLS_QLIKE_HAR)
```

---

## 4. Gate Status & Next Executable Action

- **Inventory Gate:** `CONTINUE` (complete verified data and execution path confirmed; zero blocking defects).
- **Next Executable Action:** Completed in the same workflow — see `har_rv_oos_eligibility.json`, `har_rv_historical_replay_manifest.json`, `har_rv_predictive_evaluation.json`, `har_rv_economic_evaluation.json`, `har_rv_candidate_verdict.md`, and `har_rv_parallel_execution_report.md`.
