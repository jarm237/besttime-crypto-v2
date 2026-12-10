# C4 Economic Research Branch — Formal Closure Record

- **Closure Timestamp (UTC):** `2026-12-10T06:50:00Z` (`2026-12-10T13:50:00+07:00`)
- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **Branch Status:** `CLOSED_NO_GO`
- **Reopen Rule:** Do **not** reopen `C4_WLS_QLIKE_HAR` economic evaluation unless materially new, independent evidence or a fundamentally different instrument/data regime becomes available. Do **not** tune thresholds or refit on the inspected `2024-01..2026-11` window.
- **Live Trading:** `DISABLED`

---

## 1. Final Verdict Summary

| Branch / Candidate | Final Verdict | Core Quantitative Evidence |
|---|---|---|
| `C4_WLS_QLIKE_HAR` predictive volatility skill (1D/3D RV) | Retained as historical predictive finding only | Outperformed Frozen B2 on 2024–2026 QLIKE across all 3 lag scenarios (`har_rv_predictive_evaluation.json`, `c4_volatility_economic_discovery.json`). Statistical QLIKE gain did **not** translate into net economic utility. |
| `SHORT_DTE_P2` (`P2_C4_SHORT_ABOVE_DEV_MEDIAN`, 1D–3D Deribit maturity-matched short straddle) | **`REJECTED` (`NO_GO`)** | Net conservative replay loss (`-14.58 bps/slot`, `95% CI [-24.3, -6.6]`, `-28.93 bps/trade`, `-7.84%` cumulative notional) under maturity-matched Deribit trade/settlement accounting; fails against P0 and EWMA (`C4_DERIBIT_MATURITY_MATCHED_REPLAY_REPORT.md`). |
| `LONG_TENOR_14D` (`10–20 DTE` options) | **`FAIL` (`NO_GO`)** | Horizon-matched `C4_14D` QLIKE (`0.223560`, `n=1,051`) is significantly worse than market `30D DVOL²` (`0.132962`, `Δ=+0.0906`, `DM_t=+3.63`, `p=0.00028`) and `EWMA 0.94` (`0.196336`), against `48.1 bps` conservative cycle friction (`3.05 vol pts` break-even). |
| `LONG_TENOR_30D` (`20–45 DTE` options) | **`FAIL` (`NO_GO`)** | Horizon-matched `C4_30D` QLIKE (`0.217447`, `n=1,035`) is >2× worse than exact-maturity `30D DVOL²` (`0.101852`, `Δ=+0.1156`, `DM_t=+3.75`, `p=0.00018`), with severe calendar chain gaps (`0` live quotes Dec 8–10; `2/12` historical ATM pairs) and `68.4 bps` cycle friction (`3.02 vol pts` break-even). |
| `NON_TRADING_RISK_APPLICATION` (R1 VaR/ES, R2 Hysteresis Circuit Breaker, R3 Stress Warning) | **`predictive: INCONCLUSIVE`, `economic: FAIL` (`NO_GO`)** | R1: ties/trails `EWMA 0.94` while requiring `9.5%–13.7%` more buffer (`1%` VaR fails Kupiec `p=0.0054`). R2: `C4` cut-50% significantly degrades Sharpe vs Matched-Exposure B&H (`+0.295` vs `+0.485`, `Δ=-0.190`, `CI95 [-0.384, -0.021]`). R3: trails trivial `Last-RV` on RV spikes (`0.8116` vs `0.8302` ROC-AUC). |

---

## 2. Preserved Evidence Inventory

All C4 models, scripts, tests, ledgers, and reports are preserved read-only without modification:

1. **Frozen Candidate Artifacts (Isolated Shadow Runtime — Preserved Intact):**
   - `D:\pit_forward_forecasts_c4_shadow\har_rv_c4_shadow.sqlite` (`PRAGMA quick_check == ok`, `actual_forward_rows = 0`, preserved untouched)
   - `D:\Workspaces\besttime-crypto-v2\pit_research_exports\har_rv_parallel_eval\candidates\phase_f_candidate_1d_v1.json`
   - `D:\Workspaces\besttime-crypto-v2\pit_research_exports\har_rv_parallel_eval\candidates\phase_f_candidate_3d_v1.json`
2. **Reports & Machine-Readable Evidence:**
   - `har_rv_parallel_execution_report.md` & `har_rv_candidate_verdict.md`
   - `har_rv_predictive_evaluation.json` & `har_rv_economic_evaluation.json`
   - `C4_SHADOW_AND_VOLATILITY_ECONOMIC_DISCOVERY_REPORT.md` & `c4_volatility_economic_discovery.json`
   - `C4_DERIBIT_MATURITY_MATCHED_REPLAY_REPORT.md` & `c4_deribit_maturity_matched_replay.json`
   - `C4_FAIL_FAST_14D_30D_AND_RISK_SCREEN_REPORT.md` & `c4_fail_fast_14d_30d_and_risk_screen.json`
3. **Code & Verification:**
   - `pit_research/historical_pit_eval.py`, `pit_research/vol_econ_discovery.py`, `pit_research/deribit_maturity_replay.py`, `pit_research/c4_fail_fast_screen.py`
   - `tests/test_historical_pit_eval.py`, `tests/test_c4_shadow_and_vol_econ.py`, `tests/test_deribit_maturity_replay.py`, `tests/test_c4_fail_fast_screen.py`
   - `BUILD_MANIFEST_SHA256.txt` (`53/53` verified prior to closure checkpoint)

---

## 3. Operational Closure Verification

- **C4 Shadow Tasks Disabled:**
  - `BesttimeHarRvC4ShadowDaily` -> **`Disabled`** (confirmed script target `D:\pit_forward_forecasts_c4_shadow\scripts\run_daily_c4_shadow.ps1`)
  - `BesttimeHarRvC4ShadowOutcomesDaily` -> **`Disabled`** (confirmed script target `D:\pit_forward_forecasts_c4_shadow\scripts\run_outcome_c4_shadow.ps1`)
- **Frozen B2 Forward Pipeline (`UNTOUCHED`):**
  - `BesttimeHarRvForwardDaily` & `BesttimeHarRvOutcomesDaily`: `State=Ready`, `User=BesttimePitCollector`, `LogonType=Password`.
  - `D:\pit_forward_forecasts\har_rv_forward.sqlite`: `quick_check=ok`, `forecast_rows=1`.
- **Native-PIT 11-Stream Collector (`UNTOUCHED`):**
  - `D:\pit_forward_evidence\btc_native_pit_v1\worker.lock`: active (`True`).
  - `D:\pit_forward_evidence\btc_native_pit_v1\manifest.db`: `quick_check=ok`, `2,068` successes across `11/11` streams (latest `2026-12-10T06:46:41.330Z`).
