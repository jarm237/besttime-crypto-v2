# HAR-RV Forward Prospective Evaluation Protocol V1

- **Protocol Version:** `HAR_RV_FORWARD_EVAL_V1`
- **Canonical Lock Receipt:** `HAR_RV_FORWARD_EVAL_PROTOCOL_V1_LOCK.yaml` (populated strictly after canonical commit & verified remote push to `origin/main`)
- **Repository:** `besttime-crypto-v2` (`main`)
- **Scope:** Prospective predictive-skill evaluation ONLY (`LIVE_TRADING: DISABLED`, no model retraining, no collector or forecast-generation changes)

---

## 1. Purpose

Evaluate predictive skill of the frozen `B2_Pure_HAR_RV_v1.0` models using genuinely prospective observations, without discretionary outcome peeking, retrospective endpoint selection, or model tuning.

This protocol governs evaluation only. It does not authorize any change to forecast generation, collector operation, or trading systems.

---

## 2. Historical Disclosure (`PRE_LOCK_DIAGNOSTIC`)

The first 1D outcome (`forecast_id = fc21f496-a045-43e7-ae77-9ff808432284`, scheduled `2026-12-10T00:02:00.000Z`, outcome observed `2026-12-11T00:15:02.357Z`) was inspected on `2026-12-11` during an operational audit, including a reported QLIKE value.

All forecasts issued prior to this protocol's canonical lock timestamp are classified as **`PRE_LOCK_DIAGNOSTIC`** and **excluded** from the primary prospective evaluation population:

| Pre-Lock Forecast ID | Scheduled Decision (UTC) | Actual Emitted (UTC) | Classification |
|---|---|---|---|
| `fc21f496-a045-43e7-ae77-9ff808432284` | `2026-12-10T00:02:00.000Z` | `2026-12-10T00:02:03.760Z` | `PRE_LOCK_DIAGNOSTIC` (1D outcome peeked `2026-12-11`) |
| `9ee274cf-3082-4efd-b17f-7759ed197ff5` | `2026-12-11T00:02:00.000Z` | `2026-12-11T00:02:03.972Z` | `PRE_LOCK_DIAGNOSTIC` (pre-lock issuance; outcome unpeeked) |
| `93d83a61-3986-44d2-88dd-46d6001e8ace` | `2026-12-12T00:02:00.000Z` | `2026-12-12T00:02:03.642Z` | `PRE_LOCK_DIAGNOSTIC` (pre-lock issuance) |

The primary prospective evaluation population consists **exclusively** of forecasts issued strictly after this protocol's canonical lock timestamp. Previously inspected or pre-lock observations must never be silently treated as untouched holdout evidence.

---

## 3. Evaluation Population

- **Asset:** `BTCUSDT` (USD-M Perpetual 5m realized variance target, `daily_mean_rv` contract).
- **Primary Horizon:** `1D` (`24h`, 288 contiguous 5m returns, `[00:05:00Z, +24h)`).
- **Secondary Horizon:** `3D` (`72h`, 864 contiguous 5m returns, `[00:05:00Z, +72h)`, scaled to daily mean RV).
- **Frozen Model Versions & Artifact Hashes (Immutable):**
  - **1D:** `B2_Pure_HAR_RV_v1.0` (`har_rv_1d_frozen_v1.json`)
    - `artifact_sha256`: `342b3568d9286064c7c0eafaabbf7f6111db5d2c64a783a79657e6feab55d4ea`
    - `model_fingerprint`: `6233a7b58ae16a3128b3b59b0cd730d11e61049456bc7d6c9c9c81e2d4d25cc6`
  - **3D:** `B2_Pure_HAR_RV_v1.0` (`har_rv_3d_frozen_v1.json`)
    - `artifact_sha256`: `047b7e5b87e7284850984c7059491d36a3556b5ee7b6f90174f8a4f4e0a160b7`
    - `model_fingerprint`: `ff16bac590c427f9c58ade7f9643cb10955eb6199217987cf534e39603aff84a`
- **Forecast Issuance Cadence:** Unchanged (`00:02:00Z` daily prep, committed strictly `< 00:05:00Z` target start; outcome maturation `00:15:00Z`).
- **Fixed Prospective Window (180 Consecutive UTC Calendar Days):**
  - **Start (`evaluation_start_utc`):** `2026-12-13T00:02:00Z` (Day 1 of 180; first scheduled forecast strictly after canonical lock on `2026-12-12`).
  - **Last Scheduled Forecast (Day 180 of 180):** `2027-06-10T00:02:00Z`.
  - **End Boundary (`evaluation_end_utc`, 180 days from start):** `2027-06-11T00:02:00Z`.
  - **Full Maturation Cutoff:**
    - Final 1D outcome (`2027-06-10` slot) eligible for maturation at `2027-06-11T00:15:00Z`.
    - Final 3D outcome (`2027-06-10` slot) eligible for maturation at `2027-06-13T00:15:00Z`.
  - **Earliest Permitted Unblinded Final Evaluation:** `2027-06-13T00:30:00Z` (after all 180 scheduled 1D and 3D outcomes have matured).
  - **Day-45 Operational-Only Check Date (Blinded):** `2027-01-26` (operational health only; zero calibration or loss disclosure).
- No retrospective extension, shortening, or endpoint selection is permitted.

---

## 4. Loss Function & Benchmarks

- **Primary Loss:** QLIKE on aligned daily realized-variance (`y_t > 0`) and forecast-variance (`f_t > 0`) units:
  $$\text{QLIKE}(y_t, f_t) = \frac{y_t}{f_t} - \ln\!\left(\frac{y_t}{f_t}\right) - 1$$
- **Primary Benchmark:** Existing causal **`B0_Last_RV`** (using the strictly causal `rv_1d` feature recorded at `00:00:00Z` cutoff in `forecast_ledger.detail_json`, floored identically via the frozen training floor `forecast_floor`).
- **Additional Benchmarks:** None registered unless frozen strictly prior to `2026-12-13T00:02:00Z`.
- **Matched Sample Rule:** HAR-RV and `B0_Last_RV` must be evaluated on the exact same set of eligible paired forecast dates. Do not switch the primary loss or benchmark after observing results.

---

## 5. Missing Data & Validity

- **Minimum Paired Coverage:** At least **`95%`** of the `180` scheduled forecast dates (**`>= 171`** paired valid observations).
- All missing (`MISSED` / absent), corrupted, late, `SKIPPED_DATA_QUALITY`, or degraded observations must be disclosed.
- Never backfill missing forward evidence with reconstructed outcomes while retaining a `PIT_VERIFIED` claim.
- Enforce variance-domain validity (`y_t > 0`, `f_t > 0`, finite) and full 5m bar source completeness (`288/288` for 1D, `864/864` for 3D).
- Distinguish genuine zero realized variance from zero caused by incomplete or corrupted source data.
- No discretionary exclusion of difficult or volatile market days.
- If coverage falls below `95%` (`< 171` paired valid dates), the evaluation **cannot** receive a predictive-skill `PASS`.

---

## 6. Statistical Test

For each eligible paired forecast date $t$:

$$d_t = \text{QLIKE}(\text{HAR\_RV})_t - \text{QLIKE}(\text{B0\_Last\_RV})_t$$

- **Hypotheses (Primary 1D Horizon):**
  - $H_0: \mathbb{E}[d_t] \ge 0$
  - $H_1: \mathbb{E}[d_t] < 0$ (HAR-RV strictly lowers expected QLIKE vs `B0_Last_RV`)
- **Test Design:** Paired one-sided Diebold-Mariano / mean loss-differential test at significance level $\alpha = 0.05$ ($z_{\text{crit}} = -1.64485$ / $t_{n_{\text{eff}}-1, 0.05}$).
- **HAC Variance Estimator (Pre-Registered Bartlett / Newey-West):**
  - **Primary 1D Horizon:** Maximum lag $L = 7$.
  - **Secondary 3D Horizon:** Maximum lag $L = 14$, explicitly accounting for 3-day overlapping forecast horizon autocorrelation.
  - **Effective Sample Size ($n_{\text{eff}}$):** Computed from the ratio of sample variance to HAC long-run variance, $n_{\text{eff}} = \min\!\left(n,\; n \cdot \frac{\hat{\gamma}_0}{\widehat{\text{LRV}}_L}\right)$ (with explicit reporting of $\hat{\gamma}_0$, $\widehat{\text{LRV}}_L$, and exact formula).
- **Required Final Evaluation Disclosures:**
  1. Total scheduled observations (`180`).
  2. Paired valid observations and coverage percentage.
  3. Estimated effective sample size ($n_{\text{eff}}$) and calculation.
  4. Mean loss differential ($\bar{d}$) and median loss differential.
  5. One-sided/two-sided confidence interval, HAC SE, test statistic, and one-sided p-value.
  6. Primary `B0_Last_RV` benchmark comparison.
  7. Secondary `3D` horizon results reported separately.
- A negative point estimate without adequate statistical support is **not** a `PASS`.
- Predictive skill does **not** imply economic trading profitability.

---

## 7. Monitoring & Anti-Peeking Policy

### Allowed Operational Monitoring (During `2026-12-13` .. `2027-06-13`)
- Scheduled forecast emission and deadline compliance (`actual_emitted_at_utc < target_start_utc`).
- Outcome maturity completion counts and coverage status (`READY` vs gap).
- Clock accuracy and NTP/exchange offset checks.
- Missing data, absent slots, and collector gap reconciliation.
- SQLite `PRAGMA quick_check` / `integrity_check` and artifact SHA-256 verification.
- Frozen model identity and hash matching.
- Non-finite, null, or invalid variance-domain checks (boolean validity only).
- Source completeness checks.

### Strictly Prohibited Before Final Evaluation (`2027-06-13T00:30:00Z`)
- Accumulated QLIKE, MSE, or MAE values.
- HAR-RV versus benchmark rankings or loss differentials.
- Realized-RV vs predicted-RV calibration trends.
- Predictive skill dashboards or interim p-values.
- Adjusting the evaluation window, horizon, benchmark, or stopping date based on model performance.

The **Day-45 check (`2027-01-26`)** is strictly operational and must not disclose forecast-vs-outcome calibration statistics. `pit_research/market_brief.py` enforces **blinded operational monitoring by default** (`--unblind` prohibited during the active prospective window).

---

## 8. Stopping & Verdicts

Operational incidents may pause, flag, or invalidate affected evidence, but must never automatically trigger a statistical verdict.

At the pre-registered final evaluation date (`>= 2027-06-13T00:30:00Z`), after all required outcomes mature:

- **`PASS`:** Paired coverage `>= 95%` (`>= 171/180`), validity/integrity checks pass, and one-sided HAC test ($L=7$, $\alpha=0.05$) rejects $H_0$ in favor of HAR-RV over `B0_Last_RV`.
- **`FAIL`:** Adequate valid coverage (`>= 95%`) and valid evaluation conditions, but insufficient statistical evidence of HAR-RV superiority ($p \ge 0.05$ or $\bar{d} \ge 0$), with **no** automatic retuning or window extension.
- **`INCONCLUSIVE`:** Coverage `< 95%`, invalid evaluation/integrity conditions, or inadequate effective sample size to support a definitive claim.

Any subsequent evaluation requires a separately registered protocol and a new prospective population.

---

## 9. Lock Metadata

Canonical lock state is recorded in **`HAR_RV_FORWARD_EVAL_PROTOCOL_V1_LOCK.yaml`** strictly after this document is committed and verified on `origin/main` (because a Git commit cannot contain its own SHA-1 digest). Until that lock receipt is verified on `origin/main`, status remains `PENDING_LOCK`.

---

## 10. Hard Restrictions

- No model retraining.
- No change to frozen model hashes (`342b3568...`, `047b7e5b...`).
- No new data collection infrastructure.
- No manual outcome reconciliation or database mutation.
- No alteration of existing forward records or collector schedules.
- No live trading (`LIVE_TRADING: DISABLED`).

**Once locked, maintain autonomous forward accumulation until the pre-registered evaluation date (`2027-06-13T00:30:00Z`).**
