# G0_CONTRACT_v2.1a_FINAL — AUTHORITATIVE RESEARCH CONTRACT (Besttime-crypto v2)

**Contract Status:** **`FROZEN`** *(authoritative upon Git freeze commit & `T0_CONTRACT_FREEZE` recorded in `G0_FREEZE_MANIFEST_20261202.sha256`)*  
**Supersedes:** [`G0_CONTRACT_v2.1a_pre_freeze_20261202.md`](G0_CONTRACT_v2.1a_pre_freeze_20261202.md) (`SHA-256: 15b7417481432ebb9784ecb5c597dd8626c91acbf16071e7b78fae87ba25a29d`, preserved untouched)  
**Ratified Date (UTC):** `2026-12-02`  
**Research Objective:** Determine empirically whether non-price factors provide out-of-sample incremental predictive information about BTC future returns, direction, realized variance, and downside tail risk, along with horizon dependence and prespecified factor interactions. No presumption of positive alpha.  
**Operational Hard Boundary:** **NO LIVE TRADING, NO BROKER/ORDER CONNECTIONS, NO G4 LOCKBOX ACCESS PRIOR TO `T1_CANDIDATE_SEAL / FORWARD_START`.**

---

## 1. Universe, Timezone, Forecast Boundaries & Information Availability (`G0.2`–`G0.3`)

- **Universe:** Binance Spot `BTCUSDT` (`status=TRADING`) and Binance USDⓈ-M `BTCUSDT` Perpetual (`contractType=PERPETUAL`, `onboardDate=2019-09-08T17:55:00Z`).
- **Timezone:** Strictly UTC for all bars, settlements, splits, and prospective timestamps.
- **Canonical Bar Resolution:** **`1h` UTC-aligned bars** (`open_time` inclusive, finalized `close_time`).
- **Candidate Horizons (elapsed UTC):**
  - Branch A (Direction / Return): `8h`, `1d`, `3d`, `7d`.
  - Branch B / R07 (Volatility / Tail Risk): `1d`, `3d`, `7d`.
- **Reference Price (`P_ref`) vs Executable Price:**
  - `P_ref` = finalized **Binance Spot `BTCUSDT` `1h` bar close**. `P_ref` is strictly a **research reference price**, NOT an executable trade/fill price.
  - Because `Economic = NOT_EVALUATED` in this G0 cycle, no synthetic fill model or fabricated action policy is assumed.
- **Decision Timestamp & Source Availability Boundary:**
  - Decision anchor timestamps: `00:00, 08:00, 16:00 UTC` (for `8h`) and `00:00 UTC` (for `1d, 3d, 7d`).
  - A decision at canonical bar close `T` occurs strictly **after** candle finalization and source availability (live prospective capture buffer: **`+60 seconds`** after `T` via Binance public REST endpoints; bars touching historical Spot exchange-maintenance outages are masked, never imputed).
- **Funding Settlement Availability & Non-Invariant Clock Rule:**
  - `8h` is NOT assumed an invariant funding interval. Actual per-settlement `calc_time`, `funding_interval_hours`, and `last_funding_rate` are preserved (verified `100%` `8h` across `7,578` `BTCUSDT` rows `2020-01`–`2026-11`; live interval monitor required in prospective G4).
  - A funding settlement at `calc_time = T` is used **only strictly after settlement & publication availability** (never before settlement; future realized funding is never a feature). For decision bar `T`, `fund_24h(T)` sums realized settlements with `calc_time <= T` (and for `8h` horizon, the latest finalized settlement with `calc_time <= T`, read strictly post-finalization).
- **Archive Revision vs Native Historical Vintage Rule:**
  - Current `data.binance.vision` archives are **NOT** treated as native bitemporal historical vintages (`ARCHIVE_NOT_NATIVE_VINTAGE` permanently disclosed). Historical `DEV`/`WF_VAL` uses checksum-verified exchange archives subject to G1 acceptance rules; prospective G4 (`>= FORWARD_START`) achieves `PIT = QUALIFIED` via immutable live REST snapshots sealed before `target_start_utc`.

---

## 2. Historical Exposure, Quasi-OOS Boundaries & T0/T1 Separation (`G0.1`–`G0.2`)

- **Exposure Register:** [`G0_EXPOSURE_REGISTER_20261202.csv`](G0_EXPOSURE_REGISTER_20261202.csv) (`SHA-256: c0b1a81a23319c41661ed4e9546729470b1cf753f306d21a2f1155fc9d563397`).
- **Conservative Exposure Classification:**
  - **All historical BTCUSDT data through `2026-12-01`** is classified `QUASI_OOS` or `BURNED` (`0` untouched historical windows eligible for final independent G4 confirmation).
  - **`2026-01-01T00:00:00Z` → `2026-07-01T23:59:59Z`** is permanently `BURNED_ONE_SHOT_AUDIT_FAILED_NO_RETUNING` and strictly **excluded** from `DEV` and `WF_VAL`.
  - Non-blocking prior items (`BLK-G0-01`, `BLK-G0-02`, `BLK-G0-04`) are conservatively handled per this exposure boundary and post-G0 metric-level G1 gating.
- **Exact `COMMON_SAMPLE` & Purged Walk-Forward Splits:**
  - **`COMMON_SAMPLE` data span:** `2020-09-01T00:00:00Z` → `2025-12-31T23:59:59Z` (`90d` causal feature warmup `2020-09-01`–`2020-11-30`; first scored bar **`2020-12-01T00:00:00Z`**).
  - **`DEV_WINDOW_UTC`:** `2020-12-01T00:00:00Z` → `2023-12-31T23:59:59Z` (`1,126` daily / `3,378` `8h` bars).
  - **`WF_VAL_WINDOW_UTC`:** `2024-01-01T00:00:00Z` → `2025-12-31T23:59:59Z` (`731` daily / `2,193` `8h` bars), **8 quarterly expanding folds** (`2024Q1`–`2025Q4`). All preprocessing, scaling, clipping, residualization, PCA/redundancy checks, and regularization selection fit **strictly inside each fold's training set**.
  - **Purging & Embargo:** Exact label-interval overlap purging — drop every training bar `i` whose label interval `(t_i, t_i + h]` overlaps `[t_val_start, t_val_end]`, plus post-train embargo **`max(h, 7d)`** (`7` calendar days).
  - **`FULL_HISTORY` rule:** Spot+Funding+Basis (`2020-01-01`+) or Spot-only (`2017-08-17`+) may be reported separately as `FULL_HISTORY` diagnostics, **never** used to compare models across different observation populations.
- **Two-Stage Prospective Seal (`T0` vs `T1 / FORWARD_START`):**
  - **`T0_CONTRACT_FREEZE`:** Git commit SHA & UTC timestamp freezing this authoritative G0 contract strictly **before** any G2 execution.
  - **`T1_CANDIDATE_SEAL`:** Git commit SHA, model artifact SHA-256s, exact inference code, and sealed `M <= 6` claim pipelines frozen **after** G2/G3 completes and strictly **before** any prospective G4 outcome is observed.
  - **`FORWARD_START` (`LOCKBOX_START_UTC`):** First eligible unobserved `00:00:00Z` UTC boundary ≥ `T1_CANDIDATE_SEAL + 24h`. Forecasts appended & SHA-256 sealed strictly prior to `target_start_utc`. Missed bars logged as `MISSED_FORECAST` (zero backfill, zero future-label gating).

---

## 3. Locked G1 Metric Eligibility Criteria & OI Timestamp Semantics Rule (`G0.4`)

A `source × metric × asset × window × resolution × use case` record is **`USABLE`** for historical G2 only if:
1. Valid row-level coverage **`≥ 99.5%`** on `COMMON_SAMPLE`, `0` conflicting duplicates (exact-identical duplicates deterministically deduplicated), `0` OHLC violations, `0` unmasked NaN/Inf/non-positive prices or OI, and explicit outage masking.
2. Verified timestamp unit contract (`ms → µs` at `2025-01-01` for Spot; `ms` for UM Perp), mixed-header parser verification, chronological sorting, and empirical `diff(calc_time)` verification for funding.
3. Native vintage required (`DATE_LEVEL_VINTAGE` or `QUALIFIED`) for macro/on-chain/stablecoin/event/aggregator feeds (otherwise `BLOCKED_DATA`, retaining the economic hypothesis); checksum-verified exchange archives (`data.binance.vision`) accepted for historical `QUASI_OOS` `DEV`/`WF_VAL` with mandatory `ARCHIVE_NOT_NATIVE_VINTAGE` disclosure and `< 1 bps` REST parity.
4. **Locked Open Interest (`metrics` `5m`) Timestamp Semantics Rule (Revised per Issue #491 & Empirical Audit):**
   - **Prohibition:** Do **NOT** apply a blanket `+5m` shift to all pre-`2026-11-16` history.
   - **Empirical findings (`OIV/OI` vs `markPriceKlines 5m`, [`G1_DATA_PIT_VERDICT_20261202.md`](G1_DATA_PIT_VERDICT_20261202.md)):** Public Issue #491 (`binance/binance-public-data#491`, open without official Binance confirmation) reported a `2026-06-25` → `2026-11-15` start-of-period window; direct audit of the `2026-12-02` archive further proved `2020-09-01`–`2025-08-02` is `END_OF_PERIOD` (`0.00 bps`), whereas Binance's 2026 re-exports introduced undocumented `START_OF_PERIOD` files across `2025-08-03`–`2025-09-30` and `2025-10-15`–`2026-11-15` (with a flip to `END` on `2025-10-01`–`02` and back to `END` on `2026-11-16`).
   - **Locked Conservative Causal Lag Rule:** At every decision timestamp `T`, `sum_open_interest` (BTC units) is read strictly at **`create_time <= T - 15 minutes`** (and `T - 24h - 15m` for `Δln(OI_24h)`), after exact-row deduplication, chronological sort, and `OI <= 0 → NaN` masking. Under `END_OF_PERIOD`, `T - 15m` is realized `15m` before `T`; under `START_OF_PERIOD`, `T - 15m` is realized `10m` before `T` — guaranteeing **zero look-ahead leakage across every historical regime**. In prospective G4 (`>= FORWARD_START`), live REST `openInterestHist` (`END_OF_PERIOD`) is also queried at `timestamp = T - 15m`.
   - **Disclosed limitation:** `ARCHIVE_NOT_NATIVE_VINTAGE` plus `±5m` convention jitter on undocumented 2025–2026 flip days (`0.35%` of the `24h` ΔOI window).

---

## 4. Targets, Baselines, Factor Definitions, R05, R02, R03, R06 & Tuning Budget (`G0.3`–`G0.5`)

- **Branch A Targets (`8h, 1d, 3d, 7d`):** `r(t,h) = ln(P_ref(t+h)/P_ref(t))` (MSE / OOS $R^2$); `y_dir(t,h) = 1[r(t,h) > 0]` (`r = 0` coded `0`; Brier score primary, log-loss secondary).
  - **`A0` (Price-only):** causal lagged log returns (`1h, 8h, 1d, 3d, 7d, 14d, 30d`), causal `1h` trailing RV (`1d, 7d, 30d`), `30d` drawdown-from-high. Estimator: Ridge (`r`) & L2-Logistic (`y_dir`), fixed inner-CV grid `λ ∈ {0.1, 1, 10, 100}` (4-fold purged time-series CV strictly inside each train fold).
  - **`A1` (Price + Spot Volume):** `A0` + causal log Spot quote-volume z-scores (`7d, 30d`) + causal Amihud proxy `|r_1d|/quote_vol_1d` (plus Spot `taker_buy_share` proxy in Spot Activity group `S0`).
- **Branch B / R07 Targets (`1d, 3d, 7d`):**
  - `RV(t,h) = sum_{j=1}^{24*h} r_{1h, t+j}^2` from `1h` Spot log returns. **Primary loss:** **QLIKE** (`RV/RV_hat - ln(RV/RV_hat) - 1`, `RV_hat` floored at train-fold `p01`); MSE on `ln(RV)` secondary. Baseline **`B0`**: causal HAR-RV (`RV_1d, RV_7d, RV_30d`) + leverage `min(r_1d, 0)` via Ridge on `ln(RV)` with train-fold smearing re-transformation.
  - `Q_0.05[r(t,h)|I_t]` & `Q_0.10[r(t,h)|I_t]`: **Primary metric = Pinball (tick) loss** `ρ_τ(r - q_hat)`; Kupiec unconditional & Christoffersen conditional tail coverage strictly as **calibration diagnostics**. Estimator: L1-penalized Quantile Regression (`α_q ∈ {1e-3, 1e-2, 1e-1}` via purged inner CV). **Brier score strictly prohibited on RV and quantiles.**
- **Core Derivatives Set (`D0`):** `{fund_24h_t (or fund_last_8h_t for 8h), basis_ps_t = ln(UM_Perp_close(t)/Spot_close(t)), d_oi_24h_t = ln(OI(t-15m)/OI(t-24h-15m))}`. In the claim matrix, `A0 + Derivatives = A0 + D0` and `B0 + Derivatives = B0 + D0`. (Batch 1 G2 also reports `A0 + Funding + Basis` without OI as an explicit ablation on the identical `COMMON_SAMPLE`.)
- **R05 Redundancy Control:** Scaling, `±4σ` winsorization, collinearity/VIF/correlation diagnostics, PCA/pruning, and `fund_resid` OLS fit **strictly inside train folds**. Automatic deduplication restricted to same-construct variants; all registered interaction inputs (`fund_24h`, `basis_ps`, `d_oi_24h`, `vol_ratio_24h`, `fund_resid`, `RV_7d`, `r_24h`) are exempt from correlation-based dropping.
- **R02 Prespecified 6 Interactions (Single Primary Target & Horizon Each — Deferred to Post-Batch-1 G2):**
  - **I1:** `z(fund_24h) × z(d_oi_24h)` → `r(t, 1d)` *(overlaps I6)*.
  - **I2:** `z(basis_ps) × z(d_oi_24h)` → `r(t, 1d)` *(fixed as G4 claim `C3`)*.
  - **I3:** `z(d_oi_24h) × z(r(t-24h, t))` → `r(t, 1d)`.
  - **I4:** `z(fund_24h) × z(ln(RV_7d))` → `RV(t, 3d)`.
  - **I5:** `z(vol_ratio_24h) × z(basis_ps)` → `r(t, 3d)`.
  - **I6:** `z(fund_resid) × z(d_oi_24h)` → `r(t, 1d)` *(overlaps I1)*.
- **R03 Filtered Causal Regimes (Deferred to Post-Batch-1 G2):** 2 states `HIGH_VOL = 1[RV_7d(t) > Q_0.70_train(RV_7d)]` (strictly causal, no smoothed HMM); requires `≥ 15` episodes separated by `≥ 7d` AND `≥ 150` HAC-effective obs/state, else `INCONCLUSIVE_LOW_POWER`.
- **R06 Fusion Fallback:** Full Early/Conditional/Late comparison only if R01 supports `≥ 2` distinct non-price groups individually; otherwise **single fixed `0.5 / 0.5` Late Fusion** between `A0` and `D0`, zero variant tuning.
- **G2 Execution Staging:** **Batch 1 G2 is strictly limited to `R01 + R05 + R04`** on identical `COMMON_SAMPLE` timestamps using only G1-`USABLE` Spot, funding, Perp–Spot basis, and `-15m`-lagged OI. Per Appendix A §A6, R01 evaluates the fixed additive increments (`funding-only`, `basis-only`, `OI-only`, `funding+basis` ablation, and combined `D0`) against `A0`/`A1` (Branch A) and `B0` (Branch B); R05 audits fold-local collinearity/redundancy while protecting registered interaction inputs; R04 reports the fixed `{8h, 1d, 3d, 7d}` (Branch A) and `{1d, 3d, 7d}` (Branch B) horizon profiles without promoting new primary claims. No architectural search, no deep learning, no validation-driven new interactions.

---

## 5. Locked G4 `PRIMARY_CLAIM_MATRIX`, Statistical Power & MDE (`G0.5`)

**IMMUTABLE POST-FREEZE:** Claim matrix `C1–C6` (`M_A = 3, M_B = 3, M = 6`), Holm–Bonferroni FWER **`α = 0.05`**, and fixed **`180`-day stopping rule** (`N_target = 180` non-overlapping `1d`, floor `N_min = 171` with `< 5%` missingness cap; `N_target = 60` non-overlapping `3d`, floor `N_min = 57`) **cannot be altered, swapped, or extended after freeze**.

| Claim ID | Branch | Hypothesis / Model | Comparator | Target | Horizon | Primary Metric | Primary Test (One-Sided Loss Reduction) | Decision Rule |
|---|---|---|---|---|---|---|---|---|
| **C1** | A | `A0 + D0` (Derivatives) | `A0` (Price-only) | `r(t, 1d)` | `1d` | MSE (OOS $R^2$ diag.) | DM-HAC (CW diag. if nested OLS) | Holm FWER `α = 0.05` across `C1–C6` |
| **C2** | A | `A0 + D0` (Derivatives) | `A0` (Price-only) | `y_dir(t, 1d)` | `1d` | Brier (log-loss diag.) | DM-HAC | Holm FWER `α = 0.05` across `C1–C6` |
| **C3** | A | **I2** (`A0 + Basis + ΔOI + Basis×ΔOI`) | `A0 + Basis + ΔOI` | `r(t, 1d)` | `1d` | MSE | DM-HAC | Holm FWER `α = 0.05` across `C1–C6` *(fixed to I2; cannot swap to R06)* |
| **C4** | B | `B0 + D0` (Derivatives) | `B0` (HAR-RV) | `RV(t, 1d)` | `1d` | **QLIKE** | DM-HAC | Holm FWER `α = 0.05` across `C1–C6` |
| **C5** | B | `B0 + D0` (Derivatives) | `B0` (HAR-RV) | `RV(t, 3d)` | `3d` | **QLIKE** | DM-HAC (lag `≥ 3d`) | Holm FWER `α = 0.05` across `C1–C6` |
| **C6** | B | `B0 + D0` (Derivatives) | `B0` (HAR-RV + ret) | `Q_0.05(t, 1d)` | `1d` | **Pinball loss** *(Kupiec/Christoffersen coverage = diagnostic only)* | DM-HAC | Holm FWER `α = 0.05` across `C1–C6` |

### Ex-Ante Minimum Detectable Effect (MDE) & Power Limitations (Pre-Freeze Disclosure)
Standardized effect size $d = \mathbb{E}[\Delta L] / \text{SD}_{\text{HAC}}(\Delta L)$ for one-sided loss reduction under Holm–Bonferroni (`α = 0.05`, `M = 6`):

| Horizon / Sample | Holm Step | Critical $z_\alpha$ | MDE (80% Power) | Power at $d = 0.10$ | Power at $d = 0.15$ | Power at $d = 0.20$ | Power at $d = 0.25$ | Power at $d = 0.30$ |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| **`1d` target (`N = 180`)** | Strictest (`α/6 = 0.0083`) | `2.394` | **`0.241`** | `14.6%` | `35.1%` | `61.4%` | `83.2%` | `94.9%` |
| **`1d` floor (`N = 171`)** | Strictest (`α/6 = 0.0083`) | `2.394` | **`0.247`** | `13.9%` | `33.3%` | `58.8%` | `80.9%` | `93.7%` |
| **`1d` target (`N = 180`)** | Final (`α/1 = 0.05`) | `1.645` | **`0.185`** | `38.1%` | `64.3%` | `85.0%` | `95.6%` | `99.1%` |
| **`3d` target (`N = 60`)** | Strictest (`α/6 = 0.0083`) | `2.394` | **`0.418`** | `5.3%` | `10.9%` | `19.9%` | `32.4%` | `47.2%` |
| **`3d` floor (`N = 57`)** | Strictest (`α/6 = 0.0083`) | `2.394` | **`0.429`** | `5.1%` | `10.4%` | `18.8%` | `30.6%` | `44.9%` |

- **Explicit Power Limitations:**
  1. Small directional return effects (`d < 0.20`) on `1d` and moderate volatility effects (`d < 0.40`) on `3d` are **underpowered** in a fixed 180-day prospective window.
  2. For **`C6` (`Q_0.05`, `N = 180`)**, expected 5% tail exceedances = **`9.0`** (95% exact binomial interval `[4, 15]` = `2.22%`–`8.33%`), so tail-coverage tests cannot reject moderate miscalibration; **Pinball loss** (all `180` obs) governs the primary test while coverage is diagnostic only.
  3. **Hard Stopping Rule:** If realized power is insufficient at day `180`, the verdict is **`INCONCLUSIVE_LOW_POWER`**. Extending the Lockbox window after viewing outcomes is **strictly prohibited**.

---

## 6. Economic & Four-Gate Verdict Structure (`G0.6`–`G0.7`)

- **`Economic` Gate:** Officially locked as **`NOT_EVALUATED`** for this G0 cycle (no measured BTCUSDT execution cost profile or executable action policy `a(t)`).
- **Four Independent Verdicts:**
  - `Data/PIT`: `USABLE` | `BLOCKED_DATA` | `INCONCLUSIVE_COVERAGE`
  - `Predictive`: `SUPPORTED` | `NOT_SUPPORTED_IN_SCOPE` | `INCONCLUSIVE_LOW_POWER`
  - `Economic`: `NOT_EVALUATED` *(locked for this cycle)*
  - `Complexity`: `COMPLEXITY_JUSTIFIED` | `COMPLEXITY_NOT_JUSTIFIED` | `NOT_EVALUATED`
