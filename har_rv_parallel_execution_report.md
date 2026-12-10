# HAR-RV Parallel Research Execution Report (Phases A–G)

- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **Source Commit (`HEAD`):** `fd9ccaf8ad61b057ed04fd81a600035c1ef7428d`
- **Executed (UTC):** `2026-12-09T20:35:26Z .. 2026-12-09T20:39:53Z`
- **Trading State:** `DISABLED` (zero live orders, zero broker code, zero live runtime mutation)

---

## 1. Executive Decision Summary

| Track / Artifact | Status / Verdict | Key Empirical Finding |
|---|---|---|
| **Phase A — Inventory** (`har_rv_historical_pit_inventory.md`) | **`CONTINUE`** | Verified frozen 1D/3D `B2_Pure_HAR_RV` contracts, `83` official Binance Vision archives (`2020-01..2026-11`), and absence of prior economic engine. |
| **Phase B — Historical PIT Replay** (`har_rv_historical_replay_manifest.json`) | **`PASS`** | `83/83` official `.CHECKSUM` SHA-256 PASS (`727,488` valid 5m bars, `0` missing/dups/anomalous); `14,966` replay rows in isolated SQLite (`integrity_check=ok`, idempotent resume verified `0` duplicates). |
| **Phase C — Clean OOS Eligibility** (`har_rv_oos_eligibility.json`) | **`DIAGNOSTIC_ONLY`** | `clean=false`, `use_for_promotion=false`. Pre-`2026-12` history is `PIT_RECONSTRUCTED` and registered `QUASI_OOS`/`BURNED` in `G0_EXPOSURE_REGISTER_20261202.csv`; `2024-01..2026-11` is genuinely post-training for frozen B2 and triggers Phase F immediately. |
| **Phase D — Frozen B2 Predictive Eval** (`har_rv_predictive_evaluation.json`) | **`FAIL` (1D & 3D)** | `1D` (`n=1,064`, `n_eff=1,027.38`): `QLIKE 0.3974` loses to causal `EWMA 0.94` (`0.3607`, `+0.0367`, `p=0.257`). `3D` (`n=1,062`, `n_eff=303.27`): `QLIKE 0.3308` significantly worse than `EWMA 0.94` (`0.2466`, `+0.0842`, `DM_t=+2.19`, `p=0.0285`). Root cause: raw-level OLS intercept overprediction (`3.04×` / `2.49×` mean ratio). |
| **Phase E — Frozen B2 Economic Eval** (`har_rv_economic_evaluation.json`) | **`FAIL` (1D & 3D)** | Pre-registered vol-targeting (`σ_target=51.77%` ann., `10 bps` one-way friction): `1D` Net CAGR `+8.76%`, Sharpe `0.409` vs Matched B&H `+12.23%`, Sharpe `0.484` (`ΔSharpe=-0.075`, `FKO -226 bps/yr`); `3D` Net CAGR `+11.43%`, Sharpe `0.474` vs Matched B&H `+12.00%`, Sharpe `0.487` (`FKO -54..-67 bps/yr`). |
| **Phase F — New Candidate Research** (`phase_f_candidate_{1d,3d}_v1.json`) | **Predictive `CONTINUE` / Economic `FAIL`** | Purged `2022–2023` CV selected **`C4_WLS_QLIKE_HAR` (`α=0.0`)** for both horizons. Post-lock `2024–2026`: cuts QLIKE by **`-26.0%`** on 1D (`0.2940` vs `0.3974`, `DM_t=-9.53`, `p=1.5e-21`; beats EWMA `p=0.0066`) and **`-30.1%`** on 3D (`0.2314` vs `0.3308`, `DM_t=-7.29`, `p=3.0e-13`), yet still fails spot vol-targeting (`Sharpe 0.407 / 0.470` vs Matched B&H `0.484 / 0.487`). |
| **Phase G — Targeted Verification** (`tests/test_historical_pit_eval.py`) | **`PASS`** | Targeted PIT/lag/parity/tamper/friction/live-guard tests + full offline regression suite PASS; live forward pipeline & 11-stream collector verified untouched. |

---

## 2. Quantitative Empirical Tables (Post-Training `2024-01-01 .. 2026-11-30`, `PIT_RECONSTRUCTED`)

### 2.1 Predictive Evaluation — 1D (`n=1,064`, `n_eff=1,027.38`) & 3D (`n=1,062`, `n_eff=303.27`)

| Model | `1D QLIKE` | `1D ΔQLIKE vs Frozen` (`DM_t` / `p`) | `1D RMSE` | `1D MAE` | `3D QLIKE` | `3D ΔQLIKE vs Frozen` (`DM_t` / `p`) | `3D RMSE` | `3D MAE` |
|---|---:|---|---:|---:|---:|---|---:|---:|
| **Frozen `B2_Pure_HAR_RV`** | `0.397427` | baseline | `8.250e-4` | `5.320e-4` | `0.330820` | baseline | `6.760e-4` | `5.677e-4` |
| Constant Climatology (`2020–23` mean) | `0.691654` | `+0.294227` (`+16.68` / `1.8e-62`) | `1.194e-3` | `1.039e-3` | `0.555640` | `+0.224821` (`+13.67` / `1.6e-42`) | `1.053e-3` | `9.846e-4` |
| Persistence (`B0` Last-RV) | `0.438479` | `+0.041052` (`+1.48` / `0.138`) | `9.476e-4` | `4.093e-4` | `0.533694` | `+0.202875` (`+4.39` / `1.1e-5`) | `8.389e-4` | `4.180e-4` |
| Trailing 30d Mean RV | `0.397628` | `+0.000200` (`+0.00` / `0.996`) | `8.233e-4` | `4.076e-4` | `0.279667` | `-0.051153` (`-1.11` / `0.269`) | `6.084e-4` | `3.549e-4` |
| Causal `EWMA (0.94)` | `0.360735` | `-0.036692` (`-1.13` / `0.257`) | `8.014e-4` | `3.891e-4` | `0.246640` | **`-0.084180`** (`-2.19` / `0.0285`) | `5.846e-4` | `3.377e-4` |
| **Phase F `C4_WLS_QLIKE_HAR` (Locked)** | **`0.293970`** | **`-0.103457`** (`-9.53` / `1.5e-21`) | `8.493e-4` | `4.259e-4` | **`0.231360`** | **`-0.099460`** (`-7.29` / `3.0e-13`) | `6.967e-4` | `4.438e-4` |
| **Phase F `C4_WLS_QLIKE_HAR` (Exp WF)** | **`0.286425`** | **`-0.111003`** (`-9.40` / `5.3e-21`) | `8.440e-4` | `4.151e-4` | **`0.220107`** | **`-0.110713`** (`-7.49` / `7.1e-14`) | `6.713e-4` | `4.225e-4` |

- **Regime & Period Stability (Frozen B2 vs EWMA):** Frozen B2 outperforms EWMA only in High-Vol (`1D: -0.0249`) and Bear (`1D: -0.0578`, `3D: -0.0363`) slices, but fails heavily in Low-Vol (`89.4%` of days: `1D +0.0440`, `3D +0.0930`), Sideways (`1D +0.1469`, `3D +0.2143`), and every recent sub-period (`2025`, `2026-01..07`, `2026-08..11`).
- **PIT Availability-Lag Sensitivity:** Stepping from `LAG_75S_COLLECTOR_MIRROR` (`00:01:15Z <= 00:05:00Z`) to conservative `LAG_15M` / `LAG_60M` (forcing 1-day causal step-back) worsens Frozen B2 QLIKE from `0.3974 → 0.4261` (`+0.0287`) on 1D and `0.3308 → 0.3398` (`+0.0090`) on 3D.

### 2.2 Economic Utility Evaluation (`10 bps` One-Way Friction, `σ_target = 51.77%` ann., `w_max = 1.0`)

| Strategy | `1D Net CAGR` | `1D Sharpe` | `1D MaxDD` | `1D Turn` | `3D Net CAGR` | `3D Sharpe` | `3D MaxDD` | `3D Turn` |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Vol-Managed Frozen `B2_HAR_RV`** | `+8.76%` | `+0.409` | `49.48%` | `17.11×` | `+11.43%` | `+0.474` | `47.41%` | `5.16×` |
| **Buy-and-Hold Matched Exposure** (`0.898` / `0.856`) | **`+12.23%`** | **`+0.484`** | **`48.80%`** | `0.88×` | **`+12.00%`** | **`+0.487`** | **`47.09%`** | `0.77×` |
| Buy-and-Hold `100%` | `+12.54%` | `+0.485` | `52.90%` | `0.34×` | `+12.57%` | `+0.488` | `52.90%` | `0.34×` |
| Cash `0%` | `+0.00%` | `+0.000` | `0.00%` | `0.00×` | `+0.00%` | `+0.000` | `0.00%` | `0.00×` |
| Vol-Managed Persistence (`Last-RV`) | `+10.03%` | `+0.437` | `50.36%` | `21.34×` | `+13.13%` | `+0.502` | `49.97%` | `9.16×` |
| Vol-Managed `EWMA (0.94)` | `+11.51%` | `+0.467` | `53.23%` | `2.49×` | `+12.94%` | `+0.498` | `52.41%` | `2.04×` |
| Vol-Managed Trailing 30d RV | `+13.14%` | `+0.500` | `52.74%` | `2.03×` | `+13.79%` | `+0.515` | `52.35%` | `1.71×` |
| Phase F `C4_WLS_QLIKE_HAR` (Locked) | `+8.69%` | `+0.407` | `49.91%` | `20.11×` | `+11.49%` | `+0.470` | `49.17%` | `9.38×` |

- **Friction Sensitivity (Frozen B2):** `1D` Net CAGR / Sharpe at `0 / 5 / 10 / 20 bps`: `+10.64% (0.452)` / `+9.70% (0.431)` / `+8.76% (0.409)` / `+6.92% (0.366)`. `3D`: `+12.01% (0.487)` / `+11.72% (0.480)` / `+11.43% (0.474)` / `+10.86% (0.460)`.
- **Execution Delay Check (`00:10:00Z` open, `+5m`):** `1D` `+8.91%` (`Sharpe 0.413`), `3D` `+11.51%` (`Sharpe 0.475`) — confirms results are not microstructure artifacts.

---

## 3. Required Output Artifacts & Integrity Verification

All 7 required deliverables generated and verified in `D:\Workspaces\besttime-crypto-v2\`:
1. `har_rv_historical_pit_inventory.md`
2. `har_rv_oos_eligibility.json` (`manifest_sha256: f6136cbfb6c3d70d95f5b1cb21e626f0fa334d4024310ed29189422484aac4a7`)
3. `har_rv_historical_replay_manifest.json` (`manifest_sha256: 5d7592749c12d379e5aa7c1cb2548bd5aa72c2c844b6d1afb1936009a2bc87d7`)
4. `har_rv_predictive_evaluation.json`
5. `har_rv_economic_evaluation.json`
6. `har_rv_candidate_verdict.md`
7. `har_rv_parallel_execution_report.md`

Isolated non-Git execution outputs in `pit_research_exports/har_rv_parallel_eval/`:
- `har_rv_historical_replay.sqlite` (`14,966` rows, `PRAGMA integrity_check == ok`)
- `archives/um_kline_5m/` (`35` official `2024-01..2026-11` monthly ZIP + `.CHECKSUM` files)
- `candidates/phase_f_candidate_1d_v1.json` (`3f7837750ee2...`) & `phase_f_candidate_3d_v1.json` (`9a2c37e4e4d9...`)

---

## 4. Next Executable Action

1. **Reject Frozen `B2_Pure_HAR_RV` 1D/3D for promotion** (leave running strictly as untouched operational baseline while live prospective data accumulates).
2. **Shadow-register Phase F `C4_WLS_QLIKE_HAR` (`1D/3D`)** in an isolated prospective shadow ledger for clean untouched `PIT_VERIFIED` predictive confirmation (zero trading).
3. **Evaluate volatility-native economic vehicles (Deribit IV vs RV variance risk premium)** once the live `PIT_VERIFIED` options collector accumulates sufficient maturity.
