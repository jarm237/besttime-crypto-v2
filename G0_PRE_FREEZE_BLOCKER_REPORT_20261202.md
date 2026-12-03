# G0 Pre-Freeze Ratification Package & Blocker Resolution (`G0_CONTRACT_v2.1a`)

**Date (UTC):** `2026-12-02`

**Repository:** `D:\Workspaces\besttime-crypto-v2` (branch `main`, HEAD `cac92c3db8c729e299ee6d9a6d196ecd65e6b80e`)

**Source Draft:** [`G0_CONTRACT_v2.1a_pre_freeze_20261202.md`](G0_CONTRACT_v2.1a_pre_freeze_20261202.md) (`SHA-256: 15b7417481432ebb9784ecb5c597dd8626c91acbf16071e7b78fae87ba25a29d`)

**G0 Status:** **`G0_READY_FOR_RATIFICATION_NOT_YET_FROZEN`** *(all non-blocking items reclassified; `BLK-G0-03` scientific parameters concretely proposed with rationale & trade-offs below — **NOT declared approved/frozen until explicit researcher ratification**)*

**G2 Status:** **`NOT_STARTED_AWAITING_G0_FREEZE`**

**Live Trading / G4 Lockbox:** **`NOT_AUTHORIZED / NOT_STARTED`**

**Bounded G1 evidence package:** [`g1_verify_core_evidence.py`](g1_verify_core_evidence.py), [`g1_input_manifest_20261202.csv`](g1_input_manifest_20261202.csv), [`g1_core_evidence_verification_20261202.json`](g1_core_evidence_verification_20261202.json), and [`g1_btcusdt_row_audit_20261202.json`](g1_btcusdt_row_audit_20261202.json). The input manifest seals the exact 3,126-file local audit snapshot; raw ZIPs remain outside the repository.

---

## 1. Reclassification of Prior Blockers (`BLK-G0-01` through `BLK-G0-05`)

| Former ID | Previous Status | Revised Classification | Conservative Handling / Resolution | Blocks G0 Freeze? |
|---|---|---|---|---|
| **BLK-G0-01** | Missing `roadmap_review` & `next_research_directions` (`SOURCE_NOT_FOUND`) | **`NON_BLOCKING_DEFERRED_CONTEXT`** | `G0_CONTRACT_v2.1a_pre_freeze_20261202.md` is self-contained for G0 scope. Missing narrative documents do not invalidate preregistration rules. | **NO** |
| **BLK-G0-02** | Underlying v1 `besttime-crypto` logs/commits absent from v2 repo (`SOURCE_NOT_FOUND`) | **`CONSERVATIVELY_MITIGATED_NON_BLOCKING`** | Conservatively classify **all** historical BTCUSDT data through `2026-12-01` as `QUASI_OOS`; permanently exclude `2026-01-01`–`2026-07-01` (`BURNED_ONE_SHOT_AUDIT_FAILED_NO_RETUNING`) from `WF_VAL`; require strictly prospective G4 confirmation after `T1_CANDIDATE_SEAL / FORWARD_START`. See [`G0_EXPOSURE_REGISTER_20261202.csv`](G0_EXPOSURE_REGISTER_20261202.csv). | **NO** |
| **BLK-G0-04** | Not all 11 factor groups `USABLE` at freeze time | **`SEQUENCED_POST_G0_GATE_NON_BLOCKING`** | Per `G0.8` item 5, G0 locks **G1 acceptance criteria**; bounded row-level G1 verification for Spot + Derivatives (Funding, Basis, OI) is now complete ([`G1_DATA_PIT_VERDICT_20261202.md`](G1_DATA_PIT_VERDICT_20261202.md)). G2 proceeds on G1-`USABLE` metrics without waiting for all 11 groups. | **NO** |
| **BLK-G0-05** | Missing BTCUSDT execution cost measurements & action policy `a(t)` | **`RESOLVED_IN_SCOPE`** | Officially set **`Economic = NOT_EVALUATED`** for this G0 cycle (per `G0.6` / `G0.7` / `B10`). No synthetic strategy or fabricated fee/slippage model. | **NO** |
| **BLK-G0-03** | Unratified mandatory scientific parameters (`G0.2`–`G0.5`) | **`SOLE_REMAINING_FREEZE_GATE`** | Concrete candidate values, scientific rationales, and explicit trade-offs are specified in §4 below. Transitions to `FROZEN` **only upon explicit user/researcher ratification**. | **YES (awaiting ratification)** |

---

## 2. Explicit Separation of `T0_CONTRACT_FREEZE` vs `T1_CANDIDATE_SEAL / FORWARD_START`

| Milestone | Exact Role & Meaning | Required Artifacts & Hash Seals | Status |
|---|---|---|---|
| **`T0_CONTRACT_FREEZE`** | Freezes the **research methodology contract** strictly **before any G2 inference runs**. Locks targets, scoring rules, splits, R01/R02/R03/R04/R05/R06/R07 rules, `PRIMARY_CLAIM_MATRIX`, multiplicity budget, G1 criteria, and `Economic = NOT_EVALUATED`. | Signed/hashed G0 final contract + `G0_EXPOSURE_REGISTER_20261202.csv` + `G1_DATA_PIT_VERDICT_20261202.md` + Git commit SHA + UTC timestamp. | **`PENDING_RATIFICATION`** |
| **`T1_CANDIDATE_SEAL`** | Seals the **exact candidate models, code, feature loaders, preprocessing parameters, and ≤ 6 registered G4 claim pipelines** produced by G2/G3 (after DEV + purged `WF_VAL` complete) strictly **before** observing any prospective G4 outcome. | Model artifact SHA-256s + exact inference code commit SHA + sealed claim manifest + live-endpoint schema parity verification + UTC timestamp. | **`NOT_STARTED`** |
| **`FORWARD_START` (`LOCKBOX_START_UTC`)** | First eligible, unobserved canonical UTC bar close strictly after `T1_CANDIDATE_SEAL` + max embargo/latency clearance (rule: next `00:00:00Z` UTC boundary ≥ `T1_CANDIDATE_SEAL + 24h`). | Append-only forecast log sealed via SHA-256 strictly before each `target_start_utc`. Missed bars logged as `MISSED_FORECAST` (zero backfill, zero label-conditioned omission). | **`NOT_STARTED`** |

**Why this separation is mandatory:** G2 trains and validates on historical `QUASI_OOS` data between `T0` and `T1`. Prospective G4 confirmation cannot begin at `T0` because candidate model weights/specifications are not yet sealed; G4 outcomes are only genuinely out-of-sample strictly after `T1_CANDIDATE_SEAL` (`FORWARD_START`).

---

## 3. Locked G1 Metric-Level Acceptance Criteria (`G0.4` / `G0.8 #5`)

*(Proposed as part of G0 ratification; already empirically tested against Binance BTCUSDT in [`G1_DATA_PIT_VERDICT_20261202.md`](G1_DATA_PIT_VERDICT_20261202.md)).*

A `source × metric × asset × window × resolution × use case` record earns **`USABLE`** for historical G2 (`DEV`/`WF_VAL`) if and only if **all five** gates pass:

1. **Row-level completeness & integrity:**
   - Valid non-missing, non-corrupt bar coverage **`≥ 99.5%`** on the declared `COMMON_SAMPLE` window.
   - `0` unresolved duplicate timestamps (exact-identical duplicates may be deduplicated deterministically; `conflicting duplicates > 0` → `BLOCKED_DATA`).
   - `0` OHLC invariant violations (`high >= max(open,close) >= min(open,close) >= low`), `0` NaN/Inf/non-positive prices or OI (any placeholder `0.0` OI must be explicitly converted to `NaN` and masked — never `ln(0)` or forward-filled across multi-hour gaps).
   - Exchange outage gaps must be explicitly masked so no return or feature spans an outage as a fake zero-change bar.
2. **Timestamp & schema contract:**
   - Verified unit transitions (e.g., Binance Spot `ms → µs` at `2025-01-01T00:00:00Z`), verified header/no-header file parsing, chronological sorting enforced in loader.
   - Funding intervals verified empirically from `diff(calc_time)` over the full history (never assumed invariant `8h`; prospective monitor required).
3. **PIT & Archive-revision policy:**
   - **Macro / fundamental / event / third-party aggregators** (ALFRED, Coin Metrics, DeFiLlama, CFTC, Token Unlocks): require native vintage or verified `available_time` (`PIT = DATE_LEVEL_VINTAGE` or `QUALIFIED`); absence → **`BLOCKED_DATA`** for strict PIT (economic hypothesis is retained, not discarded).
   - **Exchange historical market archives (`data.binance.vision`):** `LOCAL_INPUT_SNAPSHOT_SHA256_SEALED` + full row-level integrity + REST parity is accepted for historical `QUASI_OOS` `DEV`/`WF_VAL` with explicit **`ARCHIVE_NOT_NATIVE_VINTAGE`** disclosure. S3 `LastModified` alone is **NOT** treated as proof that underlying market values changed; any detected timestamp-convention shift (such as Vision `metrics` `2026-11-16` 5m shift) must be causally normalized before use. For prospective G4 Lockbox (`>= FORWARD_START`), immutable live capture sealed before `target_start_utc` supplies true `PIT = QUALIFIED`.
4. **Live REST vs Historical Archive Parity (required before G4, audited in G1):**
   - On an overlapping recent window where metric and timestamp semantics match, historical archive and live public REST endpoint must agree within `< 1 bps` (and `0.0` for finalized OHLCV/funding/aligned OI).
5. **Operational boundary:**
   - Licensing and redistribution are reviewed separately from the scientific row-integrity verdict. Raw archives are not committed; commercial redistribution and LIVE use remain out of scope.

---

## 4. `BLK-G0-03` — Concrete Proposed Scientific Parameters (Awaiting Researcher Ratification)

> **Status of every row below:** `PROPOSED_AWAITING_RATIFICATION` (NOT yet approved/frozen). Each choice includes empirical rationale and explicit trade-offs so the researcher can approve as-is or amend specific items in one step.

### 4.1. Scope, Timebars, Splits & Purging (`G0.2`–`G0.3`)

| Parameter | Concrete Proposed Value | Rationale | Explicit Trade-Off |
|---|---|---|---|
| `BAR_RESOLUTION` | **`1h` UTC-aligned bars** (`open_time` inclusive, finalized `close_time`) | Matches verified `99.965%` Spot `1h` and `100.000%` UM Perp `1h` coverage; cleanly aggregates `8h` (8 bars), `1d` (24 bars), `3d` (72 bars), `7d` (168 bars) and intrahorizon RV without sub-hour microstructure noise. | Misses sub-hour microstructure dynamics; requires masking 19 Spot maintenance-halt hours in `2020-11`–`2023-03`. |
| `P_ref` (Research label price) | Finalized **Binance Spot `BTCUSDT` `1h` bar close** | Directly reflects BTC spot price discovery; `100.00%` `8h`/`1d` coverage since `2020-09`, `0` missing `1h` bars since `2023-03-25`, exact `0.0` diff vs live REST. Strictly separate from executable fill price (`Economic = NOT_EVALUATED`). | During 10 brief Spot maintenance halts in `2020-11`–`2023-03`, bars touching a halt are masked from scoring rather than imputed. |
| Decision anchors & live latency buffer | `8h`: `00:00, 08:00, 16:00 UTC`; `1d/3d/7d`: `00:00 UTC`. Live prospective capture buffer: **`+60 seconds`** after bar close via live REST APIs (`Spot klines`, `UM klines`, `UM fundingRate`, `UM openInterestHist`). | Empirically verified `0.0` parity between Vision archives and live REST for Spot `1h`, UM Perp `1h`, UM `fundingRate`, and semantically aligned UM `OI` (`>= 2026-11-16`). Avoids 2–18h Vision ZIP publication lag. | Depends on live Binance public REST availability at `00:01 UTC` (mitigated by missed-forecast protocol). |
| `COMMON_SAMPLE` window | **`2020-09-01T00:00:00Z` → `2025-12-31T23:59:59Z`** (with `90d` causal warmup `2020-09-01`–`2020-11-30`; first scored decision **`2020-12-01T00:00:00Z`**) | Binding start date of Binance Vision `metrics` (OI) is `2020-09-01`. Ending at `2025-12-31` strictly isolates G2 from the **burned** `2026-01-01`–`2026-07-01` OOS window. (`2026-07-02`–`2026-11-30` is kept untouched during G2 selection; Spot+Funding+Basis from `2020-01-01` reported separately as `FULL_HISTORY` diagnostic only.) | Sacrifices 2026 recency in G2 in exchange for zero leakage from burned H1-2026 OOS. |
| `DEV_WINDOW_UTC` | **`2020-12-01T00:00:00Z` → `2023-12-31T23:59:59Z`** (`3.08` years; `1,126` daily / `3,378` 8h bars) | Spans full cycle: 2021 bull, 2022 bear/deleveraging, 2023 recovery — prevents single-regime initial fit. | Shorter than Spot-only 2017+ history because OI starts `2020-09-01`. |
| `WF_VAL_WINDOW_UTC` & fold schedule | **`2024-01-01T00:00:00Z` → `2025-12-31T23:59:59Z`** (`2.00` years; `731` daily / `2,193` 8h bars), **8 quarterly expanding folds** (`2024Q1`–`2025Q4`, refitting all scalers/selectors/models strictly on expanding train history prior to each quarter). | Expanding folds maximize sample size while preserving strict chronological causality; `731` daily / `~104` non-overlapping `7d` blocks give meaningful G2 evaluation across 2024–2025 ETF/post-halving regimes. | Expanding window weights older 2021–2022 regimes equally with recent data (vs rolling window). |
| Purge & Embargo | **Exact label-interval overlap purging**: drop any training bar `i` whose `(t_i, t_i + h]` overlaps `[t_val_start, t_val_end]`, plus post-train **embargo = `max(h, 7d)`** (`7` calendar days). | Guarantees zero target overlap and mitigates serial-correlation leakage across fold boundaries. | Drops 7 days of most recent pre-fold training observations per fold (~0.6% of train set). |

### 4.2. Targets, Baselines (`A0`, `A1`, `B0`) & Proper Scoring Rules (`G0.3`)

| Component | Concrete Proposed Value | Rationale | Explicit Trade-Off |
|---|---|---|---|
| Branch A targets | `r(t,h) = ln(P_ref(t+h)/P_ref(t))`; `y_dir(t,h) = 1[r(t,h) > 0]` (exact tie `r = 0` coded `0`, count audited). | Standard log-return and directional probability formulation (`8h, 1d, 3d, 7d`). | Binary threshold at `0` ignores return magnitude (addressed by pairing with `r(t,h)`). |
| Baselines `A0` & `A1` | **`A0` (Price-only):** causal lagged log returns (`1h, 8h, 1d, 3d, 7d, 14d, 30d`), causal `1h`-based trailing RV (`1d, 7d, 30d`), `30d` drawdown-from-high. **`A1` (Price + Spot Volume):** `A0` + causal log Spot quote volume z-scores (`7d, 30d`) + causal Amihud proxy `|r_1d|/quote_vol_1d`. **Estimator:** Ridge (`r`) & L2-Logistic (`y_dir`), `λ ∈ {0.1, 1, 10, 100}` chosen strictly inside train fold via purged inner 4-fold time-series CV. | Low-variance, interpretable, strictly convex estimators with tiny fixed tuning budget (4 `λ` values); avoids deep-learning/tree overfitting on ~1,100 daily observations. | Cannot capture arbitrary higher-order non-linearities beyond the explicitly preregistered R02 interactions. |
| Branch B (`R07`) RV target & loss | `RV(t,h) = sum_{j=1}^{24*h} r_{1h, t+j}^2` from **`1h` Spot log returns** (`1d, 3d, 7d`). **`PRIMARY_R07_RV_LOSS` = QLIKE** (`RV/RV_hat - ln(RV/RV_hat) - 1`, `RV_hat` floored at train-fold `p01` for numerical stability); MSE on `ln(RV)` secondary. Baseline `B0`: causal **HAR-RV** (`RV_1d, RV_7d, RV_30d`) + asymmetric leverage `min(r_1d, 0)` fit via Ridge on `ln(RV)` with smearing re-transformation `exp(mu + 0.5*s^2)` fit strictly in-fold. | QLIKE is strictly consistent and scale-invariant for variance forecasts (Patton 2011); `1h` returns avoid 1m/5m bid-ask bounce and align with audited Spot `1h` data. Brier strictly prohibited. | `1h` RV is slightly noisier than `5m` RV (fewer intraday ticks), traded for cleaner archive completeness and zero microstructure bias. |
| Branch B (`R07`) Tail Quantiles & loss | `Q_0.05[r(t,h) | I_t]` and `Q_0.10[r(t,h) | I_t]` (`1d, 3d, 7d`). **`PRIMARY_R07_Q_LOSS` = Pinball (tick) loss** `ρ_τ(r - q_hat)` + Kupiec unconditional & Christoffersen conditional coverage diagnostics. Estimator: L1-penalized Quantile Regression (`α_q ∈ {1e-3, 1e-2, 1e-1}` via purged inner CV) on `B0` features (`HAR-RV` + lagged returns). | Pinball loss is the unique strictly consistent scoring function for quantiles; coverage tests verify calibration independently. Brier strictly prohibited. | Linear quantile models may cross between `0.05` and `0.10` on extreme outliers (monitor crossing rate; monotonic sorting diagnostic if needed). |

### 4.3. Core Derivatives Features & Exact 6 Prespecified R02 Interactions (`G0.4`–`G0.5`)

**Canonical Derivatives Inputs (all strictly causal at decision bar close `t`, train-only standardized & winsorized at train-fold `±4σ`):**
- `fund_24h_t`: sum of actual realized `fundingRate` settlements with `calc_time <= t` over `(t - 24h, t]` (for `8h` horizon: last settled `fundingRate` with `calc_time <= t`). Verified `0` non-8h intervals historically, still indexed by actual `calc_time`.
- `basis_ps_t`: **`ln(UM_Perp_close(t) / Spot_close(t))`** (`Perp–Spot` chosen over `Mark–Index` because `G1` row audit discovered `432` missing hours / `18` full missing UTC days in Vision `Mark`/`Index`!).
- `d_oi_24h_t`: **`ln(OI_aligned(t) / OI_aligned(t - 24h))`** using `sum_open_interest` (BTC units, avoiding mechanical price-return confounding present in USD-notional `sum_open_interest_value`!), with mandatory G1 normalization: exact-duplicate removal, chronological sort, `OI <= 0 → NaN`, and **interval-end alignment (`+5m` shift for Vision `create_time <= 2026-11-15 23:55:00`, `0m` for `>= 2026-11-16`, or uniform `t - 5m` causal lag)**.
- `vol_ratio_24h_t`: `ln(Spot_quote_vol_24h(t) / UM_Perp_quote_vol_24h(t))`.
- `fund_resid_t`: causal residual `fund_24h_t - E_train[fund_24h | basis_ps_t, fund_7d_lag_t]` fit via OLS strictly inside each training fold.

**Fixed additive derivatives model `D0`:** exactly `{fund_24h_t, basis_ps_t, d_oi_24h_t}` with the corresponding branch estimator/loss and fold-local transforms. In the claim matrix, `A0 + Derivatives = A0 + D0` and `B0 + Derivatives = B0 + D0`; `vol_ratio_24h_t` and `fund_resid_t` are reserved for their named interaction contrasts.

**Prespecified R02 Interaction Matrix (1 Primary Target & 1 Primary Horizon each — no horizon-shopping):**

| ID | Interaction Feature (train-standardized product) | Primary Target | Primary Horizon | Expected Economic Contrast | Comparator | Overlap Note |
|---|---|---|---|---|---|---|
| **I1** | `z(fund_24h_t) × z(d_oi_24h_t)` | Branch A `r(t, 1d)` | **`1d`** | Crowded positive funding + rising leverage predicts lower/negative next-`1d` return (unwind pressure). | `A0 + fund_24h + d_oi_24h` (additive) | **Partially overlaps I6** (not independent discoveries). |
| **I2** | `z(basis_ps_t) × z(d_oi_24h_t)` | Branch A `r(t, 1d)` | **`1d`** | Elevated Perp–Spot basis + expanding OI predicts mean-reversion / lower next-`1d` return. | `A0 + basis_ps + d_oi_24h` (additive) | — |
| **I3** | `z(d_oi_24h_t) × z(r(t-24h, t))` | Branch A `r(t, 1d)` | **`1d`** | Separates leverage-fueled rallies (`+r, +ΔOI`) from short-covering rallies (`+r, -ΔOI`). | `A0 + d_oi_24h` (additive) | — |
| **I4** | `z(fund_24h_t) × z(ln(RV_7d_t))` | Branch B `RV(t, 3d)` | **`3d`** | Funding crowding during elevated volatility amplifies subsequent `3d` realized variance. | `B0 + fund_24h` (additive) | — |
| **I5** | `z(vol_ratio_24h_t) × z(basis_ps_t)` | Branch A `r(t, 3d)` | **`3d`** | High perp basis with low spot/perp volume share (perp-led crowding) predicts weaker `3d` return than spot-led basis. | `A0 + vol_ratio_24h + basis_ps` (additive) | — |
| **I6** | `z(fund_resid_t) × z(d_oi_24h_t)` | Branch A `r(t, 1d)` | **`1d`** | Unexpected funding pressure (orthogonal to basis & trailing funding) × rising leverage predicts lower `1d` return. | `A0 + fund_resid + d_oi_24h` (additive) | **Partially overlaps I1** (must not double-count as separate discovery). |

*Trade-off:* Locking a single primary horizon (`1d` or `3d`) per interaction prevents p-hacking across `{8h, 1d, 3d, 7d}` at the cost of possibly missing peak effects at non-primary horizons (R04 still reports horizon decay diagnostically without claiming confirmation).

### 4.4. R03 Causal Regimes, R06 Fallback Weighting, `PRIMARY_CLAIM_MATRIX` & Prospective Lockbox Stop Rule

| Component | Concrete Proposed Value | Rationale | Explicit Trade-Off |
|---|---|---|---|
| **R03 Filtered Regime** | **2-state strictly causal volatility regime**: `HIGH_VOL = 1[RV_7d(t) > Q_0.70_train(RV_7d)]`, `LOW_VOL = 0`, where `Q_0.70_train` is computed strictly on the fold's training set (zero full-sample HMM smoothing). **Non-placeholder power floor:** require **`≥ 15` distinct regime episodes** separated by `≥ 7d` **AND** **`≥ 150` HAC-effective evaluation observations per state**; else automatically return **`INCONCLUSIVE_LOW_POWER`**. | Transparent, strictly one-sided causal filter; 2 states preserve per-state sample size on 2 years of `WF_VAL` (whereas 3 states fragment episodes and destroy power). | Coarser than a 3-state trend/vol taxonomy; may return `INCONCLUSIVE_LOW_POWER` on 2-year `WF_VAL` if volatility stays persistent (acceptable and honest). |
| **R06 Fallback Weighting** | Lock **exactly one** method: **`0.5 / 0.5` fixed equal-weight Late Fusion** between Price-only (`A0`) and Derivatives-only (`D0`) forecasts if R01 does not support `≥ 2` distinct non-price factor groups individually. | Zero extra parameter estimation variance; completely eliminates retrospective choice between `0.5/0.5` and inverse-variance. | Suboptimal if `D0` has substantially higher forecast error variance than `A0`. |
| **G4 `PRIMARY_CLAIM_MATRIX` (`M_A + M_B = 6`, Holm FWER `α = 0.05`)** | **C1 (A):** `A0 + Derivatives` vs `A0` on `r(t, 1d)` → MSE, DM-HAC (CW diagnostic).<br>**C2 (A):** `A0 + Derivatives` vs `A0` on `y_dir(t, 1d)` → Brier (log-loss sec.), DM-HAC.<br>**C3 (A):** Single preregistered interaction **I2 (`Perp–Spot Basis × ΔOI`)** vs additive `A0 + Basis + ΔOI` on `r(t, 1d)` → MSE, DM-HAC. C3 is fixed to I2 and cannot be swapped with R06 after observing G2.<br>**C4 (B):** `B0 + Derivatives` vs `B0` on `RV(t, 1d)` → QLIKE, DM-HAC.<br>**C5 (B):** `B0 + Derivatives` vs `B0` on `RV(t, 3d)` → QLIKE, DM-HAC (lag `≥ 3d`).<br>**C6 (B):** `B0 + Derivatives` vs `B0` on `Q_0.05(t, 1d)` → Pinball loss + Kupiec/Christoffersen, DM-HAC. | Concentrates all 6 confirmatory claims on **`1d` (5 claims) and `3d` (1 claim)** under Holm `α/6 = 0.0083`, while retaining `7d` only as a G2 R04 diagnostic. This limits multiplicity but does not itself guarantee adequate power; the fixed stop rule and `INCONCLUSIVE_LOW_POWER` outcome govern that risk. If G2 rejects a claim on `WF_VAL`, it is not replaced or promoted to G4. | Leaves `7d` horizon and secondary interactions outside G4 confirmatory scope unless a dedicated longer lockbox is preregistered on fresh outcomes. |
| **`LOCKBOX_END_OR_MINIMUM_SAMPLE`** | **`180` calendar days** post-`FORWARD_START`, requiring **`≥ 171` matured non-overlapping `1d` outcomes** (missingness cap `< 5%`, i.e. `≤ 9` missed decisions) and **`≥ 57` matured non-overlapping `3d` blocks**. If missingness exceeds `5%` → `INCONCLUSIVE_MISSINGNESS`. | This is a fixed sample floor and stopping rule, not a power guarantee. Before `T1_CANDIDATE_SEAL`, a design-only power simulation using sealed loss-dependence/effect-size assumptions must label insufficient detectable power as `INCONCLUSIVE_LOW_POWER`; it may not change the 180-day stop after outcomes are observed. | Six months may be unable to detect small return effects; the correct result is `INCONCLUSIVE_LOW_POWER` or `NOT_SUPPORTED_IN_SCOPE`, not extending the window after peeking. |
| **G2 Tuning & Selection Budget** | Fixed small grid only (`4` Ridge/Logistic `λ` values, `3` Quantile `α_q` values — strictly inner-CV inside train folds); `0` post-hoc feature additions, `0` new interactions, `0` architecture search (no GBDT/LSTM/transformer expansion). Exploratory G2 diagnostics (e.g., R04 horizon decay, `FULL_HISTORY` `2020-01`+) may report BH-FDR clearly labeled `EXPLORATORY_QUASI_OOS_ONLY`, never conflated with G4 Holm confirmation. | Enforces low degrees of freedom and prevents silent data-snooping during G2. | Trades potential nonlinear expressiveness for strict inferential validity. |

---

## 5. Final Status Block

```yaml
G0_STATE: G0_READY_FOR_RATIFICATION_NOT_YET_FROZEN
T0_CONTRACT_FREEZE: PENDING_EXPLICIT_USER_RATIFICATION
T1_CANDIDATE_SEAL: NOT_STARTED
FORWARD_START: NOT_STARTED
ECONOMIC_VERDICT_SCOPE: NOT_EVALUATED
G1_CORE_BTCUSDT_AUDIT: COMPLETE_4_OF_5_CORE_SERIES_USABLE_MARK_INDEX_INCONCLUSIVE
G2_STATE: NOT_STARTED_AWAITING_G0_FREEZE
LOCKBOX_STATE: NOT_STARTED_PROSPECTIVE_ONLY_POST_T1_SEAL
RESEARCH_SUPPORTED_CLAIMS: []
ACTIVE_BLOCKERS:
  - BLK-G0-03: Explicit researcher ratification (approve or amend) of proposed §4 scientific parameters + G1 criteria (§3) to transition G0 -> FROZEN and stamp T0_CONTRACT_FREEZE
NON_BLOCKING_RECLASSIFIED:
  - BLK-G0-01: NON_BLOCKING_DEFERRED_CONTEXT (2 missing companion narrative docs)
  - BLK-G0-02: CONSERVATIVELY_MITIGATED_NON_BLOCKING (all history <= 2026-12-01 treated as QUASI_OOS; 2026-01..2026-07 burned OOS excluded from WF_VAL; prospective G4 post-T1)
  - BLK-G0-04: SEQUENCED_POST_G0_GATE_NON_BLOCKING (core Spot + Perp/Basis + Funding + OI audited at row level in G1; no need to wait for all 11 groups)
  - BLK-G0-05: RESOLVED_IN_SCOPE (Economic = NOT_EVALUATED)
NEXT_RESEARCH_ACTION: >
  Researcher ratifies (or amends) the proposed §3-§4 G0 parameters; agent then writes & freezes final G0_CONTRACT_v2.1a (stamping T0_CONTRACT_FREEZE + SHA-256 + Git checkpoint). The first G2 batch is limited to R01 + R05 + R04 on G1-USABLE BTCUSDT Spot + Derivatives (Funding, Perp-Spot Basis, normalized OI) over COMMON_SAMPLE 2020-09-01..2025-12-31. Other preregistered tests remain later bounded work, not an automatic first batch.
```

---

## 6. Required Progress Report

| Required item | Current evidence-based status |
|---|---|
| **G0 status** | `G0_READY_FOR_RATIFICATION_NOT_YET_FROZEN`; Appendix A of the contract is complete as a proposal, but no approval, T0 timestamp, commit or freeze seal exists. |
| **Decisions locked** | **Policy/scope fixed by the user instruction:** conservative handling of BLK-G0-01/02/04, `Economic=NOT_EVALUATED`, T0/T1 separation, metric-level G1 gating, no pre-freeze G2, preservation of negative results and no G4/LIVE before T1. **Not yet locked by a freeze seal:** the proposed scientific values for 1h/Spot-close timing, DEV/WF splits, purge/embargo, A0/A1/B0/D0, losses, six interactions, regime, R06, C1–C6 and the 180-day stop rule. |
| **Metric-level G1 verdict** | `USABLE`: Spot OHLCV, Spot taker-buy proxy, funding, Perp–Spot basis, normalized OI. `INCONCLUSIVE_COVERAGE`: Mark–Index basis and long/short ratios. See the G1 verdict and sealed verifier artifacts. |
| **G2 tests actually run** | `0`; G2 was not executed because T0 does not exist. |
| **OOS results** | None (`[]`). No predictive, economic or complexity claim is supported; no G4/lockbox/LIVE activity occurred. |
| **Substantive blocker** | Explicit researcher ratification or amendment of the complete G0 candidate, followed by mechanical final-contract consistency check and Git/SHA/T0 seal. |
| **Next action** | After ratification only: freeze G0, then run the first bounded G2 batch `R01 + R05 + R04`; preserve all negative results and do not open G4/LIVE before T1. |
