# G2 Batch 2 Controlled Research Results (`R02 + R03 + R06`) & `C1–C6` Candidate Survival Verdict

**Date (UTC):** `2026-12-02`  
**Authoritative Contract:** [`G0_CONTRACT_v2.1a_FINAL_20261202.md`](G0_CONTRACT_v2.1a_FINAL_20261202.md) (`SHA-256: bf131c0c07966120ab3fa6b92dbe5647f15797df7b9bbfda2bd4624ca32079bf`, verified **6/6** unchanged against [`G0_FREEZE_MANIFEST_20261202.sha256`](G0_FREEZE_MANIFEST_20261202.sha256))  
**G0 Freeze Commit (`T0_CONTRACT_FREEZE`):** `f1ceda87e2adf29893b5845bc3d5d91167a1d942` (`2026-12-01T19:26:25Z`)  
**Execution Script:** [`g2_batch2_r02_r03_r06.py`](g2_batch2_r02_r03_r06.py) (`SHA-256: 01834158dd4c4c9ddc746a6a303dba1ee879010ad3203820e887e7c16c01f62a`)  
**Machine-Readable Results:** [`g2_batch2_r02_r03_r06_20261202.json`](g2_batch2_r02_r03_r06_20261202.json)  
**Reproducibility Verification:** One targeted rerun matched **every numerical field bit-for-bit** after excluding `metadata.generated_utc` (`ORIG_SHA256: a3d421bd...`, `RERUN_SHA256: 837ff671...`), and matched Batch 1 (`A0_mse`, `Early_A0_D0_mse`, `A0_brier`) identically.  
**Data & Scope Caveats Preserved:** All `WF_VAL` (`2024-01-01`–`2025-12-31`, `8` quarterly expanding folds, exact label-interval overlap purging + `max(h, 7d)` embargo, `0` burned H1-2026 labels) results are **`QUASI_OOS`**, never G4 confirmation. Historical Binance Vision OI carries the **`ARCHIVE_NOT_NATIVE_VINTAGE`** caveat with locked conservative `-15m` causal lag (`create_time <= T - 15m`). **`Economic = NOT_EVALUATED`**, **`T1/G4 = NOT_STARTED`**, **`LIVE trading = PROHIBITED`**.

> **Post-publication interpretation correction (2026-12-02):** The Batch 1 JSON records C6 `Q_0.05(1d)` Pinball loss decreasing from `0.0027572` (`B0`) to `0.0027357` (`B0+D0`), a relative improvement of approximately `0.78%` (`mean_loss_reduction = +0.00002155`). The earlier `+0.78%` table notation was directionally ambiguous and was incorrectly summarized as degradation. C6 nevertheless remains `NOT_SUPPORTED_IN_SCOPE` because `DM=+0.7723`, `p_one=0.21996`, and `d_HAC=+0.0286`. Raw JSON, the frozen contract, and the `NO_CANDIDATE_FOR_T1` decision are unchanged.

---

## 1. G2 Batch 2 Experiment Inventory

- **R02 (6 prespecified interactions `I1–I6`, each at its single locked target & horizon):** `12` walk-forward models (`6` additive comparators + `6` interaction candidates) → **`6` primary DM-HAC tests** (plus CW diagnostics on MSE pairs). Zero additional interactions, horizons, or features generated.
- **R03 (2-state strictly causal filtered volatility regime):** `1` causal regime construction & strict power-floor audit (`≥ 15` episodes separated by `≥ 7d` AND `≥ 150` HAC-effective obs/state).
- **R06 (single fixed `0.5 / 0.5` Late Fusion fallback):** `6` walk-forward models (`A0` forecast model, `D0` forecast model, and `A0+D0` Early reference across `r(1d)` MSE and `y_dir(1d)` Brier/log-loss) → **`2` primary fixed-fusion tests** (`0.5·ŷ_A0 + 0.5·ŷ_D0` vs `A0`). Zero architectural search or weight tuning.
- **Batch 2 Total:** **`18` walk-forward model evaluations**, **`9` primary tests/checks** (`0` rescue variants).

---

## 2. R02 — Six Prespecified Interactions (`I1–I6`, `WF_VAL` `QUASI_OOS`)

*Positive DM-HAC means interaction **reduces** loss relative to its locked additive comparator (`p_one` = one-sided H1: loss reduction > 0).*

| ID | Interaction (In-Fold Standardized Product) | G4 Claim | Target / Horizon | `N` | Comp. Loss | Inter. Loss | Rel. Δ Loss | DM-HAC | `p_one` | CW `p_one` | `d_HAC` | Expl. `BH q` | Mean Inter. Coef (8 Folds) | Batch-2 `QUASI_OOS` Reading |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **I1** | `z(fund_24h) × z(d_oi_24h)` *(overlaps I6)* | — | `r(1d)` MSE | `728` | `0.00062592` | `0.00062240` | `-0.56%` | `+1.153` | `0.1244` | `0.0616` | `+0.0427` | `0.373` | `-0.00269` (8/8 neg) | `NOT_SUPPORTED_IN_SCOPE` |
| **I2** | **`z(basis_ps) × z(d_oi_24h)`** | **`C3`** | **`r(1d)` MSE** | **`728`** | **`0.00062552`** | **`0.00062362`** | **`-0.30%`** | **`+0.490`** | **`0.3119`** | **`0.1032`** | **`+0.0182`** | **`0.468`** | **`-0.00243` (8/8 neg)** | **`NOT_SUPPORTED_IN_SCOPE` (`C3` FAILS WF)** |
| **I3** | `z(d_oi_24h) × z(r_1d)` | — | `r(1d)` MSE | `728` | `0.00062489` | `0.00062895` | `+0.65%` (worse) | `-2.098` | `0.9821` | `0.9599` | `-0.0778` | `0.982` | `-0.00128` (8/8 neg) | `NOT_SUPPORTED_IN_SCOPE` (degrades MSE) |
| **I4** | `z(fund_24h) × z(ln_rv_7d)` | — | `RV(3d)` QLIKE | `726` | `0.209789` | `0.208770` | `-0.49%` | **`+2.005`** | **`0.0225`** | N/A | `+0.0744` | `0.135` | `-0.04789` (8/8 neg) | Weak exploratory RV signal (not in `C1–C6`, BH `q=0.135`; not promoted) |
| **I5** | `z(vol_ratio_24h) × z(basis_ps)` | — | `r(3d)` MSE | `726` | `0.00174858` | `0.00175171` | `+0.18%` (worse) | `-0.184` | `0.5731` | `0.3090` | `-0.0068` | `0.688` | `+0.00508` (8/8 pos) | `NOT_SUPPORTED_IN_SCOPE` |
| **I6** | `z(fund_resid) × z(d_oi_24h)` *(overlaps I1)* | — | `r(1d)` MSE | `728` | `0.00062558` | `0.00062476` | `-0.13%` | `+0.731` | `0.2324` | `0.1583` | `+0.0271` | `0.465` | `-0.00146` (8/8 neg) | `NOT_SUPPORTED_IN_SCOPE` |

**R02 Summary:** None of the six prespecified interactions clear exploratory BH-FDR (`min q = 0.135`). Crucially, locked claim **`C3` (`I2: Perp–Spot Basis × ΔOI`) fails WF validation** (`DM = +0.490`, `p_one = 0.3119`, `d_HAC = +0.0182`) and per frozen G0 §5 **cannot be swapped or replaced**.

---

## 3. R03 — Two-State Strictly Causal Filtered Volatility Regime

- **Definition (per G0 §4):** `HIGH_VOL(t) = 1[RV_7d(t) > Q_0.70_train(RV_7d)]` computed strictly on each expanding fold's purged training history (`Q_0.70_train` ranged `0.00777` in `2024Q1` → `0.00661` in `2025Q4`).
- **Locked Power Floor Check (thresholds NOT lowered):**

| State | Raw `N` (`WF_VAL`) | Share | Contiguous Runs | Distinct Episodes (`≥ 7d` sep.) | Required Episodes | HAC-Eff `N_eff` (`C1` / `C4`) | Required `N_eff` | Gate Result |
|---|---:|---:|---:|---:|---:|---|---:|---|
| **`HIGH_VOL`** | `109` | `14.97%` | `15` | **`14`** | `≥ 15` | **`109.0` / `104.39`** | `≥ 150` | **FAIL (both episodes & `N_eff`)** |
| **`LOW_VOL`** | `619` | `85.03%` | `16` | **`12`** | `≥ 15` | `619.0` / `607.69` | `≥ 150` | **FAIL (episodes < 15)** |

- **R03 Verdict:** **`INCONCLUSIVE_LOW_POWER`**. Formal regime-conditional hypothesis tests are strictly **withheld** per frozen G0 §4.

---

## 4. R06 — Single Fixed `0.5 / 0.5` Late Fusion Fallback (`A0` Forecast Model + `D0` Forecast Model)

- **Model Verification (strictly two distinct forecast models on identical `1d` targets, zero weight tuning):**
  - `A0` model: Price-only Ridge / L2-Logistic on `11` `A0` features.
  - `D0` model: Derivatives-only Ridge / L2-Logistic on `3` `D0` features (`fund_24h`, `basis_ps`, `d_oi_24h`).
  - Forecast correlations (`WF_VAL`, `N = 728`): `corr(r̂_A0, r̂_D0) = -0.0004`, `corr(p̂_A0, p̂_D0) = +0.3138`.
  - Fixed Late Fusion: `ŷ_LF = 0.5 · ŷ_A0 + 0.5 · ŷ_D0`.

| Target (`1d`, `N=728`) | `A0` (Price-only) | `D0` (Deriv-only) | Early `A0+D0` | **Late Fusion `0.5/0.5`** | DM-HAC (`LF` vs `A0`) | `p_one` | `d_HAC` | Critical Diagnostic |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| **Return `r(1d)` MSE** | `0.00062634` | `0.00061968` | `0.00062525` | **`0.00062195`** (`+0.701%` vs `A0`) | **`+2.126`** | **`0.0168`** | `+0.0788` | **Shrinkage artifact vs overfit `A0`:** zero-return benchmark `zero_mse = 0.00062111` → `LF` still has **`OOS R² vs 0 = -0.135%`** (`A0` had `-0.842%`; `D0_only` had `+0.230%`, `DM vs A0 p=0.0518`). |
| **Direction `y_dir(1d)` Brier** | `0.251115` | `0.250358` | `0.250954` | `0.250389` | `+1.096` | `0.1365` | `+0.0406` | Still `> 0.2500` coin-flip Brier; `log_loss` `0.69539 → 0.69393` (`p_one = 0.1374`). |

- **R06 Governance Note:** R06 is **not** part of locked `C1–C6` and **cannot replace `C3` (`I2`)**. Even diagnostically, `LF 0.5/0.5` does not beat a trivial zero-return forecast (`R² vs 0 = -0.135%`) or coin-flip Brier (`0.25039 > 0.2500`).

---

## 5. `C1–C6` Candidate Survival Evaluation & T1 Gate Decision

Locked G4 rules (unchanged): Holm–Bonferroni FWER **`α = 0.05`**, fixed **`180`-day stopping rule** (`N = 180` `1d`, floor `171`; `N = 60` non-overlapping `3d`, floor `57`).

| Claim | Locked Model vs Comparator | Primary Target / Horizon / Metric | `WF_VAL` (`QUASI_OOS`) Result (`N=728`/`726`) | Observed `d_HAC` | G4 180d `MDE_80%` (`M=6` / `M=2` / `M=1`) | Implied 180d G4 Power (`M=6` / `M=2` / `M=1`) | Days/Blocks Needed for 80% Power (`M=6` / `M=1`) | Survival Verdict |
|---|---|---|---|---:|---|---:|---:|---|
| **C1** | `A0 + D0` vs `A0` | `r(1d)` / MSE | loss improves `0.174%`, `DM=+0.690`, `p_one=0.2451` | `+0.0256` | `0.241 / 0.209 / 0.185` | `2.0% / 5.3% / 9.7%` | `15,975d / 9,434d` | **`NOT_SUPPORTED_IN_SCOPE`; NOT ELIGIBLE FOR THIS T1** |
| **C2** | `A0 + D0` vs `A0` | `y_dir(1d)` / Brier | `0.251115→0.250954`, `DM=+0.465`, `p_one=0.3209` | `+0.0172` | `0.241 / 0.209 / 0.185` | `1.5% / 4.2% / 7.9%` | `35,388d / 20,899d` | **`NOT_SUPPORTED_IN_SCOPE`; NOT ELIGIBLE FOR THIS T1** |
| **C3** | **I2** (`Basis×ΔOI`) vs add. | `r(1d)` / MSE | loss improves `0.304%`, `DM=+0.490`, `p_one=0.3119` | `+0.0182` | `0.241 / 0.209 / 0.185` | `1.6% / 4.3% / 8.1%` | `31,606d / 18,665d` | **`NOT_SUPPORTED_IN_SCOPE`; NOT ELIGIBLE FOR THIS T1** *(not swapped)* |
| **C4** | `B0 + D0` vs `B0` | `RV(1d)` / **QLIKE** | **loss improves `2.17%`, `DM=+2.414`, `p_one=0.00790`** *(BH `q=0.134`)* | **`+0.0895`** | `0.241 / 0.209 / 0.185` | **`11.6% / 22.4% / 32.8%`** | **`1,307d / 772d`** *(3.6y / 2.1y)* | **WF SIGNAL, BUT `INCONCLUSIVE_LOW_POWER` FOR 180d G4 (NOT ELIGIBLE FOR T1)** |
| **C5** | `B0 + D0` vs `B0` | `RV(3d)` / **QLIKE** | **loss improves `2.32%`, `DM=+1.804`, `p_one=0.03563`** *(BH `q=0.303`)* | **`+0.0669`** | `0.418 / 0.362 / 0.321` | **`3.0% / 7.5% / 13.0%`** | **`2,340 / 1,382` 3d-blocks** *(19.2y / 11.4y)* | **MARGINAL WF & `INCONCLUSIVE_LOW_POWER` FOR 180d G4 (NOT ELIGIBLE FOR T1)** |
| **C6** | `B0 + D0` vs `B0` | `Q_0.05(1d)` / **Pinball** | **loss improves `0.78%`**, `0.0027572→0.0027357`, `DM=+0.772`, `p_one=0.2200` *(cov `3.98%`)* | `+0.0286` | `0.241 / 0.209 / 0.185` | `2.2% / 5.7% / 10.4%` | `12,800d / 7,559d` | **`NOT_SUPPORTED_IN_SCOPE`; NOT ELIGIBLE FOR THIS T1** |

---

## 6. Final Gate Decision: **`NO_CANDIDATE_FOR_T1`**

```yaml
G0_STATE: FROZEN_INTACT (commit f1ceda87e2adf29893b5845bc3d5d91167a1d942, 6/6 SHA-256 verified)
G1_STATE: CORE_4_SERIES_USABLE (OI retains ARCHIVE_NOT_NATIVE_VINTAGE caveat + -15m causal lag)
G2_STATE: COMPLETE (Batch 1: 126 WF models; Batch 2: 18 WF models; both bit-exact reproduced)
G3_CANDIDATE_SURVIVAL: NO_CANDIDATE_FOR_T1
T1_CANDIDATE_SEAL: NOT_AUTHORIZED_STOPPED
G4_LOCKBOX_STATE: NOT_STARTED
ECONOMIC_STATE: NOT_EVALUATED
LIVE_TRADING: PROHIBITED
RESEARCH_SUPPORTED_CONFIRMATORY_CLAIMS: []
```

### Why `NO_CANDIDATE_FOR_T1` is the Only Methodologically Honest Decision
1. **Four claims (`C1, C2, C3, C6`) were not supported on `WF_VAL`** (`p_one = 0.220–0.321`, `d_HAC = 0.017–0.029`) and are therefore not eligible for T1 in this frozen research cycle (`NOT_SUPPORTED_IN_SCOPE`) without replacement. This is not evidence that the underlying scientific hypotheses are universally false.
2. **The only two claims showing statistically suggestive `QUASI_OOS WF_VAL` loss reduction (`C4`: `RV(1d)` QLIKE, `p_one = 0.0079`; `C5`: `RV(3d)` QLIKE, `p_one = 0.0356`) are severely underpowered for the locked 180-day G4 stopping rule:**
   - Even if `C1, C2, C3, C6` are pruned and **only `C4`** (`M = 1`) is sealed for 180 days, `d_HAC = 0.0895` is **2.1× below** `MDE_80% = 0.185`, giving only **`32.8%` power** (and **`11.6%`** under `M = 6` / **`22.4%`** under `M = 2`), requiring `2.1–3.6` years of forward daily data for 80% power.
   - `C5` has only **`3.0%`–`13.0%` power** in `N = 60` non-overlapping `3d` blocks (requiring `11.4–19.2` years for 80% power).
   - Opening a 180-day G4 Lockbox for `C4`/`C5` would be designing a prospective experiment with a **67%–97% ex-ante probability of `INCONCLUSIVE_LOW_POWER`**, while frozen G0 §5 strictly forbids extending the 180-day stop, swapping `C4`/`C5` to `B0_Funding` (`d = 0.111`, still only `44%` power at `M=1` / `18.6%` at `M=6`), or retuning to rescue the experiment.
3. **Stopping Protocol Enforced:** Per frozen G0 §5–§6 and Section C, this research cycle closes cleanly at **`NO_CANDIDATE_FOR_T1`** with full preservation of both negative results (Branch A return/direction & Branch B tail quantiles) and genuine `QUASI_OOS` diagnostic findings (Derivatives — primarily Funding and 1d OI — provide modest `~2.2%` QLIKE realized-variance reduction over HAR-RV, but at an effect size too small to confirm in 180 prospective days). No `T1_CANDIDATE_SEAL`, no `G4` Lockbox, and no `LIVE` trading are authorized.
