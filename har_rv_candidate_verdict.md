# HAR-RV Candidate Verdict (Frozen B2 1D/3D & Phase F WLS-QLIKE HAR)

- **Source Commit (`HEAD`):** `fd9ccaf8ad61b057ed04fd81a600035c1ef7428d`
- **Evaluation Period (Post-Training Diagnostic):** `2024-01-01T00:05:00Z .. 2026-11-29T00:05:00Z` (`1D`, `n=1,064`, `n_eff=1,027.38`) and `2024-01-01T00:05:00Z .. 2026-11-27T00:05:00Z` (`3D`, `n=1,062`, `n_eff=303.27`)
- **Dataset Identity:** `83/83` official Binance Vision `BTCUSDT` `um_kline_5m` monthly archives (`2020-01..2026-11`, `727,488` bars, `0` missing, bundle SHA-256 `aac4251fba451abbf5db7e5a75d7f9ca95cdeba981b822b92f5b2a7140694cff`)
- **PIT Provenance:** `PIT_RECONSTRUCTED` (`ARCHIVE_NOT_NATIVE_VINTAGE`; `0` `PIT_UNVERIFIED` rows)
- **Clean OOS Eligibility:** `DIAGNOSTIC_ONLY` (`clean=false`, `use_for_promotion=false` per `har_rv_oos_eligibility.json`, SHA-256 `f6136cbfb6c3d70d95f5b1cb21e626f0fa334d4024310ed29189422484aac4a7`)
- **Trading State:** `DISABLED`

---

## 1. Separated Verdicts (Frozen `B2_Pure_HAR_RV` 1D & 3D)

```yaml
FROZEN_B2_HAR_RV_1D:
  artifact_sha256: 342b3568d9286064c7c0eafaabbf7f6111db5d2c64a783a79657e6feab55d4ea
  fingerprint: 6233a7b58ae16a3128b3b59b0cd730d11e61049456bc7d6c9c9c81e2d4d25cc6
  OOS_ELIGIBILITY: DIAGNOSTIC_ONLY
  PREDICTIVE_VALUE: FAIL
  ECONOMIC_VALUE: FAIL
  PROMOTION_GATE: REJECT

FROZEN_B2_HAR_RV_3D:
  artifact_sha256: 047b7e5b87e7284850984c7059491d36a3556b5ee7b6f90174f8a4f4e0a160b7
  fingerprint: ff16bac590c427f9c58ade7f9643cb10955eb6199217987cf534e39603aff84a
  OOS_ELIGIBILITY: DIAGNOSTIC_ONLY
  PREDICTIVE_VALUE: FAIL
  ECONOMIC_VALUE: FAIL
  PROMOTION_GATE: REJECT
```

### Why Frozen `B2_Pure_HAR_RV` 1D & 3D Are Rejected for Promotion

1. **Predictive Failure vs Simple Causal `EWMA (0.94)`:**
   - **1D (`n=1,064`, `n_eff=1,027.38`):** Frozen B2 achieves `QLIKE = 0.3974` (`95% CI [0.3580, 0.4417]`), beating Constant Climatology (`0.6917`, `p = 1.8e-62`) and Persistence Last-RV (`0.4385`, `p = 0.138`), **but loses to causal `EWMA (0.94)`** (`0.3607`, `ΔQLIKE = +0.0367`, `CI95 [-0.0382, +0.0985]`, `DM_t = +1.13`, `p = 0.257`; worse `RMSE +2.36e-5`, worse `MAE +1.43e-4`) and ties Trailing 30d Mean RV (`0.3976`, `p = 0.996`).
   - **3D (`n=1,062`, `n_eff=303.27`):** Frozen B2 achieves `QLIKE = 0.3308` (`95% CI [0.2916, 0.3704]`), **significantly worse than causal `EWMA (0.94)`** (`0.2466`, `ΔQLIKE = +0.0842`, `DM_t = +2.19`, `p = 0.0285`; worse `RMSE +9.14e-5`, worse `MAE +2.30e-4`) and worse than Trailing 30d Mean RV (`0.2797`, `+0.0512`).
   - **Confirmed Structural Defect:** Fitting OLS in raw variance levels on `2020–2023` (heavily leveraged by the 2020–2022 crypto crisis regime) baked in large positive intercepts (`5.38e-4` on 1D; `6.93e-4` on 3D). In the calmer `2024–2026` regime (`89.4%` of days below the 2020–2023 median `rv_30d`), Frozen B2 systematically over-predicts variance (`mean_ratio = 3.04×` on 1D, `2.49×` on 3D; Mincer–Zarnowitz intercept `-1.95e-4` on 1D and `-3.93e-4` with slope `1.0006` on 3D). Degradation worsens monotonically across `2024 → 2025 → 2026-01..07 → 2026-08..11` (`+0.136` worse than EWMA on 1D and `+0.187` on 3D in `2026-08..11`).
2. **Economic Utility Failure Net of Costs (Pre-Registered Vol-Targeting, `10 bps` One-Way Friction):**
   - **1D Daily Rebalance (`n=1,064`, `avg_w=0.898`):** Frozen HAR-RV Net CAGR **`+8.76%`**, Sharpe **`+0.409`**, MaxDD `49.48%`, Turnover `17.11×`, Fee Drag `4.99%` — **underperforms** Matched-Exposure Static Buy-and-Hold (`+12.23%`, Sharpe `+0.484`, MaxDD `48.80%`, `ΔSharpe = -0.075`, `CI95 [-0.205, +0.053]`, FKO `-226 bps/yr` at `γ=2`) and Vol-Managed EWMA (`+11.51%`, Sharpe `+0.467`, Turnover `2.49×`). Even at **`0 bps` zero friction**, Frozen HAR-RV (`+10.64%`, Sharpe `0.452`) still trails Matched-Exposure B&H (`+12.23%`, Sharpe `0.484`).
   - **3D Non-Overlapping Rebalance (`n=354`, `avg_w=0.856`):** Frozen HAR-RV Net CAGR **`+11.43%`**, Sharpe **`+0.474`**, MaxDD `47.41%`, Turnover `5.16×`, Fee Drag `1.50%` — **underperforms** Matched-Exposure B&H (`+12.00%`, Sharpe `+0.487`, FKO `-54 / -60 / -67 bps/yr` at `γ=2,4,6`) and Vol-Managed EWMA (`+12.94%`, Sharpe `+0.498`, Turnover `2.04×`).

---

## 2. Phase F New Candidate Verdict (`C4_WLS_QLIKE_HAR`, Patton 2011 IRLS)

```yaml
PHASE_F_C4_WLS_QLIKE_HAR_1D:
  artifact_path: pit_research_exports/har_rv_parallel_eval/candidates/phase_f_candidate_1d_v1.json
  artifact_sha256: 3f7837750ee2852a24b73666a134421ba0dd4f1ad0abb3db36ae66c07c54f883
  EVALUATION_PROVENANCE: WALK_FORWARD_QUASI_OOS_DIAGNOSTIC_PIT_RECONSTRUCTED
  PREDICTIVE_VALUE: PASS_DIAGNOSTIC_QUASI_OOS
  ECONOMIC_VALUE: FAIL
  NEXT_GATE: CONTINUE_SHADOW_PREDICTIVE_ONLY_NO_TRADING

PHASE_F_C4_WLS_QLIKE_HAR_3D:
  artifact_path: pit_research_exports/har_rv_parallel_eval/candidates/phase_f_candidate_3d_v1.json
  artifact_sha256: 9a2c37e4e4d921ac4e77bcfe443d82d2b21af0ca1a05973a2b5141d6d4f07f2c
  EVALUATION_PROVENANCE: WALK_FORWARD_QUASI_OOS_DIAGNOSTIC_PIT_RECONSTRUCTED
  PREDICTIVE_VALUE: PASS_VS_FROZEN_INCONCLUSIVE_VS_EWMA
  ECONOMIC_VALUE: FAIL
  NEXT_GATE: CONTINUE_SHADOW_PREDICTIVE_ONLY_NO_TRADING
```

- **Why `C4_WLS_QLIKE_HAR` Won Inner Purged CV (`2022–2023`) and Crushed Frozen B2 on Post-Lock `2024–2026`:**
  - Optimizing QLIKE directly via Patton (2011) `1/yhat^2` IRLS cut the level-OLS intercept by `~60%` (`5.38e-4 → 2.06e-4` on 1D; `6.93e-4 → 2.82e-4` on 3D) and restored realistic persistence weights (`rv_1d + rv_7d + rv_30d ≈ 0.93`).
  - **1D Post-Lock (`n=1,064`):** `QLIKE = 0.2940` (Expanding WF `0.2864`) vs Frozen B2 `0.3974` (**`ΔQLIKE = -0.1035`**, `-26.0%`, `CI95 [-0.1274, -0.0786]`, **`DM_t = -9.53`, `p = 1.5e-21`**) and vs `EWMA (0.94)` `0.3607` (**`ΔQLIKE = -0.0668`**, `CI95 [-0.1222, -0.0232]`, **`DM_t = -2.71`, `p = 0.0066`**).
  - **3D Post-Lock (`n=1,062`):** `QLIKE = 0.2314` (Expanding WF `0.2201`) vs Frozen B2 `0.3308` (**`ΔQLIKE = -0.0995`**, `-30.1%`, `CI95 [-0.1301, -0.0676]`, **`DM_t = -7.29`, `p = 3.0e-13`**) and vs `EWMA (0.94)` `0.2466` (`ΔQLIKE = -0.0153`, `CI95 [-0.0776, +0.0334]`, `p = 0.594`).
- **Why Predictive Value Still Did Not Translate Into Spot Vol-Targeting Economic Alpha (`ECONOMIC_VALUE = FAIL`):**
  - Under the same pre-registered unlevered long-only BTC vol-targeting policy (`10 bps` friction), `C4_WLS_QLIKE_HAR` delivered `1D` Net CAGR `+8.69%`, Sharpe `+0.407`, Turnover `20.11×` and `3D` Net CAGR `+11.49%`, Sharpe `+0.470`, Turnover `9.38×` — still below Matched-Exposure Buy-and-Hold (`Sharpe 0.484 / 0.487`).
  - **Scientific Conclusion:** Pure realized-variance accuracy (`QLIKE`) is **necessary but NOT sufficient** for directional BTC spot allocation profitability. Economic monetization of a superior BTC variance forecaster requires a **volatility-native payoff** (e.g., Deribit options IV vs RV variance-risk-premium screening once `PIT_VERIFIED` options snapshots accumulate, or margin/liquidation risk control), NOT high-turnover daily spot scaling.

---

## 3. Next Executable Actions

1. **Keep Frozen B2 Forward Pipeline & 11-Stream Collector Untouched:** Let `BesttimeHarRvForwardDaily` (`00:02Z`) and `BesttimePitForward*` continue accumulating `PIT_VERIFIED` observations as the fixed baseline benchmark; **do not promote or trade Frozen B2**.
2. **Pre-Register `C4_WLS_QLIKE_HAR` as Shadow Prospective Predictive Candidate (No Live Orders):** Register `phase_f_candidate_{1d,3d}_v1.json` in a separate shadow forward evaluation ledger alongside Frozen B2 and `EWMA (0.94)` for clean, untouched prospective `PIT_VERIFIED` confirmation.
3. **Pivot Economic Research to Volatility-Native Payoffs:** Once the live Deribit `deribit_dvol_btc` + `deribit_opt_summary_btc` native-PIT streams accumulate sufficient `PIT_VERIFIED` maturity, test `C4_WLS_QLIKE_HAR` against **implied-vs-realized variance spreads (VRP)** rather than spot vol-targeting.
