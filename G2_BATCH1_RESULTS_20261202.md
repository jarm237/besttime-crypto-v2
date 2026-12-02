# G2 Batch 1 Controlled Research Results (`R01 + R05 + R04`)

**Date (UTC):** `2026-12-02`  
**Authoritative Contract:** [`G0_CONTRACT_v2.1a_FINAL_20261202.md`](G0_CONTRACT_v2.1a_FINAL_20261202.md)  
**G0 Freeze Commit (`T0_CONTRACT_FREEZE`):** `f1ceda87e2adf29893b5845bc3d5d91167a1d942` (`2026-12-01T19:26:25Z`)  
**Machine-Readable Results:** [`g2_batch1_r01_r05_r04_20261202.json`](g2_batch1_r01_r05_r04_20261202.json)  
**Sample & Discipline:** Identical `COMMON_SAMPLE` (`2020-12-01`–`2025-12-31`, `90d` warmup `2020-09-01`–`2020-11-30`), `WF_VAL = 2024-01-01`–`2025-12-31` (`8` quarterly expanding folds, exact label-interval overlap purging + `max(h, 7d)` embargo, `0` burned H1-2026 labels touched). Strictly in-fold scaling/winsorization (`±4σ`) and 4-fold purged inner CV (`4` Ridge/Logistic `λ`, `3` Quantile `α_q`). OI uses locked `-15m` conservative causal lag (`create_time <= T - 15m`).  
**Scope Boundary:** **Batch 1 = `R01 + R05 + R04` only.** `R02` (including `C3 = I2`), `R03`, `R06` deferred to Batch 2. **`Economic = NOT_EVALUATED`**, **`G4 Lockbox = NOT_STARTED`**, **`LIVE trading = PROHIBITED`**. All historical `WF_VAL` results below are **`QUASI_OOS`** (never final independent G4 confirmation).

**Reproducibility verification:** [`g2_batch1_r01_r05_r04.py`](g2_batch1_r01_r05_r04.py) was recovered and rerun from the sealed 3,126-file G1 input snapshot (`aggregate SHA-256: 9d78d1c605d98a96a9f5a0646b2241be4eb345a77c8e5672351db76d528730c1`). The rerun matched every result field in the original JSON exactly after excluding only `metadata.generated_utc`. Original output SHA-256: `1d6760c8277aa9c56e8a2a7f17aace7de427e5242c7daf60487635ef2742e813`; rerun output SHA-256: `7e5bffb92dacfdd77dcf45061bd08dbf471608c0d021557eaa882a0e1d8e24c9`. Runtime: Python `3.14.5`, NumPy `2.4.6`, pandas `3.0.3`, SciPy `1.17.1`, scikit-learn `1.9.0`.

---

## 1. Experiment Inventory Executed in G2 Batch 1

- **R05 Redundancy Audit (DEV train fold `2020-12-01`–`2023-12-31`, `N = 885`):** `1` full collinearity/VIF/condition-number audit across `A0 + A1 + SpotAct + D0 + vol_ratio_24h + fund_resid`.
- **Branch A (`R01 + R04`, `4` horizons `{8h, 1d, 3d, 7d}` × `2` targets `{return MSE, direction Brier}` × `9` specifications `{A0, A1, A1_SpotAct, A0_Funding, A0_Basis, A0_OI, A0_FundBasis, A0_D0, A1_D0}`):** **`72`** walk-forward model evaluations (`64` incremental comparator tests).
- **Branch B (`R01 + R04`, `3` horizons `{1d, 3d, 7d}` × `3` targets `{RV QLIKE, Q_0.05 Pinball, Q_0.10 Pinball}` × `6` specifications `{B0, B0_Funding, B0_Basis, B0_OI, B0_FundBasis, B0_D0}`):** **`54`** walk-forward model evaluations (`45` incremental comparator tests).
- **Total G2 Batch 1 Walk-Forward Model Evaluations:** **`126`** (`109` incremental DM-HAC comparator tests; `0` post-hoc variants added).

---

## 2. R05 — Factor Redundancy Audit (Train-Only DEV, `N = 885`)

- **Condition number (`A0 + D0`):** `7.40` (well-conditioned).
- **Derivatives pairwise correlations:** `corr(fund_24h, basis_ps) = 0.7300`, `corr(fund_24h, d_oi_24h) = 0.0328`, `corr(basis_ps, d_oi_24h) = 0.0258`, `corr(fund_24h, fund_resid) = 0.5133`.
- **Derivatives VIFs inside `A0 + D0`:** `fund_24h = 2.348`, `basis_ps = 2.505`, `d_oi_24h = 1.092` (highest VIF in `A0` is `dd_30d = 8.224`, `r_30d = 5.579`).
- **Protected interaction inputs dropped:** **`0`**. Verdict: `LOW_TO_MODERATE_COLLINEARITY_IN_D0_NO_AUTOMATIC_PRUNING_REQUIRED`.

---

## 3. Branch A (`R01 + R04`) — Return MSE & Direction Brier (`WF_VAL` `QUASI_OOS`)

*Positive DM-HAC means candidate **reduces** loss relative to comparator (`p_one` = one-sided H1: loss reduction > 0). Negative DM means candidate **worsens** loss.*

### 3.1. Primary Horizon `1d` (`N = 728`, `2024-01-01` → `2025-12-30`, `hac_lag = 1`) — Tracks G4 Claims `C1` & `C2`

| Model | Comp. | Return MSE | OOS $R^2$ vs `A0` | DM-HAC (MSE) | `p_one` (MSE) | CW `p_one` | Dir. Brier | DM-HAC (Brier) | `p_one` (Brier) |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **`A0` (Price-only)** | — | `0.00062634` | `0.000%` | — | — | — | `0.251115` | — | — |
| `A1` (`A0` + Spot Vol) | `A0` | `0.00062781` | `-0.234%` | `-1.447` | `0.9261` | `0.8792` | `0.251275` | `-0.284` | `0.6117` |
| `A1_SpotAct` (+ TakerShare) | `A1` | `0.00062704` | `-0.112%` | `+0.358` | `0.3602` | `0.1545` | `0.251770` | `-1.470` | `0.9292` |
| `A0_Funding` | `A0` | `0.00062691` | `-0.090%` | `-1.532` | `0.9372` | `0.9279` | `0.251089` | `+0.106` | `0.4577` |
| `A0_Basis` | `A0` | `0.00062670` | `-0.058%` | `-0.304` | `0.6195` | `0.5133` | `0.251225` | `-0.535` | `0.7035` |
| `A0_OI` (`-15m` lag) | `A0` | `0.00062496` | `+0.220%` | `+1.288` | `0.0989` | `0.0580` | `0.250786` | `+1.183` | `0.1184` |
| `A0_FundBasis` (no OI) | `A0` | `0.00062657` | `-0.037%` | `-0.182` | `0.5722` | `0.4443` | `0.251290` | `-0.868` | `0.8073` |
| **`A0_D0` (`C1` / `C2`)** | **`A0`** | **`0.00062525`** | **`+0.174%`** | **`+0.690`** | **`0.2451`** | **`0.1300`** | **`0.250954`** | **`+0.465`** | **`0.3209`** |
| `A1_D0` | `A1` | `0.00062665` | `-0.050%` | `+0.722` | `0.2353` | `0.1190` | `0.251069` | `+0.597` | `0.2752` |

### 3.2. R04 Horizon Profile (`A0_D0` vs `A0`, `{8h, 1d, 3d, 7d}`)

| Horizon | `WF_VAL N` | Return OOS $R^2$ vs `A0` | DM-HAC (MSE) | `p_one` (MSE) | `d_HAC` (MSE) | Dir. Brier (`A0` → `A0_D0`) | DM-HAC (Brier) | `p_one` (Brier) |
|---|---:|---:|---:|---:|---:|---|---:|---:|
| **`8h`** | `2,181` | `-0.353%` | `-1.732` | `0.9584` | `-0.0371` | `0.24974 → 0.25022` | `-2.558` | `0.9947` |
| **`1d`** | `728` | `+0.174%` | `+0.690` | `0.2451` | `+0.0256` | `0.25112 → 0.25095` | `+0.465` | `0.3209` |
| **`3d`** | `726` | `-0.159%` | `-1.129` | `0.8705` | `-0.0419` | `0.24836 → 0.24877` | `-0.731` | `0.7675` |
| **`7d`** | `722` | `-0.204%` | `-1.092` | `0.8626` | `-0.0406` | `0.25022 → 0.25044` | `-0.277` | `0.6090` |

**Branch A Batch-1 Finding (`QUASI_OOS`):** **`NOT_SUPPORTED_IN_SCOPE`**. Neither Derivatives (`D0`) nor Spot Activity (`A1`, `A1_SpotAct`) delivers statistically supported return or directional improvement over price-only `A0` at any horizon `{8h, 1d, 3d, 7d}`; at `8h`, `3d`, and `7d`, `A0 + D0` worsens both MSE and Brier.

---

## 4. Branch B (`R01 + R04`) — Realized Variance (`QLIKE`) & Downside Tail Quantiles (`Pinball`)

### 4.1. Realized Variance (`RV`, Primary Loss = `QLIKE`) — Tracks G4 Claims `C4` (`1d`) & `C5` (`3d`)

| Horizon | Model | `QLIKE` | `ln(RV)` MSE | Δ `QLIKE` vs `B0` | DM-HAC | `p_one` | `d_HAC` |
|---|---|---:|---:|---:|---:|---:|---:|
| **`1d`** (`N=728`) | `B0` (HAR-RV + lev) | `0.368047` | `1.02358` | — | — | — | — |
| `1d` | `B0_Funding` | `0.364697` | `1.01226` | `-0.00335` (`-0.91%`) | **`+3.001`** | **`0.00135`** | `+0.1112` |
| `1d` | `B0_Basis` | `0.365034` | `1.01655` | `-0.00301` (`-0.82%`) | `+1.472` | `0.07058` | `+0.0545` |
| `1d` | `B0_OI` (`-15m`) | `0.362241` | `1.01479` | `-0.00581` (`-1.58%`) | **`+2.202`** | **`0.01382`** | `+0.0816` |
| `1d` | `B0_FundBasis` | `0.364876` | `1.01590` | `-0.00317` (`-0.86%`) | `+1.621` | `0.05253` | `+0.0601` |
| **`1d`** | **`B0_D0` (`C4`)** | **`0.360071`** | **`1.00967`** | **`-0.00798` (`-2.17%`)** | **`+2.414`** | **`0.00790`** | **`+0.0895`** |
| **`3d`** (`N=726`) | `B0` (HAR-RV + lev) | `0.214216` | `0.49236` | — | — | — | — |
| `3d` | `B0_Funding` | `0.209789` | `0.48230` | `-0.00443` (`-2.07%`) | **`+2.942`** | **`0.00163`** | `+0.1092` |
| `3d` | `B0_Basis` | `0.210024` | `0.48587` | `-0.00419` (`-1.96%`) | `+1.653` | `0.04913` | `+0.0614` |
| `3d` | `B0_OI` (`-15m`) | `0.213685` | `0.49170` | `-0.00053` (`-0.25%`) | `+0.592` | `0.27688` | `+0.0220` |
| `3d` | `B0_FundBasis` | `0.209603` | `0.48464` | `-0.00461` (`-2.15%`) | `+1.847` | `0.03239` | `+0.0685` |
| **`3d`** | **`B0_D0` (`C5`)** | **`0.209241`** | **`0.48407`** | **`-0.00497` (`-2.32%`)** | **`+1.804`** | **`0.03563`** | **`+0.0669`** |
| **`7d`** (`N=722`) | `B0` (HAR-RV + lev) | `0.151390` | `0.33991` | — | — | — | — |
| `7d` | `B0_Funding` | `0.147858` | `0.33071` | `-0.00353` (`-2.33%`) | **`+2.750`** | **`0.00298`** | `+0.1023` |
| `7d` | `B0_D0` | `0.147955` | `0.33201` | `-0.00344` (`-2.27%`) | `+1.500` | `0.06686` | `+0.0558` |

### 4.2. Downside Tail Quantiles (`Q_0.05` & `Q_0.10`, Primary = `Pinball`, Coverage = Diagnostic) — Tracks `C6`

| Horizon | Target | `B0` Pinball | `B0_D0` Pinball | DM-HAC | `p_one` | `B0_D0` Tail Rate (Diag.) | Kupiec `p` (Diag.) |
|---|---|---:|---:|---:|---:|---:|---:|
| **`1d`** (`C6`) | **`Q_0.05`** | `0.0027572` | `0.0027357` | `+0.772` | `0.2200` | `3.98%` (`29/728`) | `0.1927` |
| `1d` | `Q_0.10` | `0.0044128` | `0.0044173` | `-0.210` | `0.5833` | `8.93%` (`65/728`) | `0.3272` |
| `3d` | `Q_0.05` | `0.0047543` | `0.0048919` | `-2.771` | `0.9972` | `4.55%` (`33/726`) | `0.5684` |
| `3d` | `Q_0.10` | `0.0076427` | `0.0077927` | `-2.025` | `0.9785` | `9.09%` (`66/726`) | `0.4077` |
| `7d` | `Q_0.05` | `0.0069676` | `0.0069623` | `+0.053` | `0.4787` | `2.77%` (`20/722`) | `0.0028` |
| `7d` | `Q_0.10` | `0.0112358` | `0.0114996` | `-3.476` | `0.9998` | `8.03%` (`58/722`) | `0.0691` |

---

## 5. Synthesis, Exploratory Multiplicity & G4 Power Reality Check

1. **Where incremental information appeared (`QUASI_OOS WF_VAL` only — NOT yet G4-confirmed):**
   - **Volatility (`RV` QLIKE, Branch B):** Derivatives (`B0 + D0`) reduced QLIKE across all three horizons (`1d: -2.17%, DM=+2.41, p_one=0.0079`; `3d: -2.32%, DM=+1.80, p_one=0.0356`; `7d: -2.27%, DM=+1.50, p_one=0.0669`). Sub-factor ablations show **`B0_Funding`** is the most consistent driver (`p_one = 0.0014` at `1d`, `0.0016` at `3d`, `0.0030` at `7d`), while **`B0_OI` (`-15m` lag)** contributes materially at `1d` (`p_one = 0.0138`) but fades at `3d`/`7d`.
   - Under exploratory BH-FDR across all 17 `D0` Batch-1 tests, `B_rv_1d_B0_D0` has `bh_q = 0.1343` (does not clear `0.05` across all 17 exploratory tests, though `p_one = 0.0079` is below the single-step `0.05/6 = 0.00833` threshold on `N = 728`).
2. **Where NO incremental information appeared (negative results preserved intact):**
   - **Branch A Direction/Return (`C1`, `C2`, all `{8h, 1d, 3d, 7d}`):** `NOT_SUPPORTED_IN_SCOPE` on `WF_VAL`.
   - **Branch B Quantiles (`C6` `Q_0.05`, `Q_0.10` across `{1d, 3d, 7d}`):** `NOT_SUPPORTED_IN_SCOPE` on `WF_VAL` (degrades significantly at `3d` and `7d`).
   - **Spot Activity (`A1`, `A1_SpotAct`):** `NOT_SUPPORTED_IN_SCOPE` across all horizons.
3. **Critical G4 Power Warning (Pre-`T1_CANDIDATE_SEAL`):** Even for the strongest observed `WF_VAL` signal (`C4`: `d_HAC = 0.0895` at `1d`; `C5`: `d_HAC = 0.0669` at `3d`), the observed standardized effect sizes are well below the 80%-power MDE of the fixed 180-day prospective G4 Lockbox (`MDE_80% = 0.241` for `1d` and `0.418` for `3d` at Holm `α/6`). Prospective G4 has high risk of returning `INCONCLUSIVE_LOW_POWER` for `C4`/`C5` unless true forward effect sizes are larger; per G0 §5, the 180-day stopping rule will NOT be extended post-hoc.
4. **R06 Gate Implication:** R01 did NOT support `≥ 2` distinct non-price factor groups individually; per G0 §4, multi-group fusion architectural search is **not authorized**.
