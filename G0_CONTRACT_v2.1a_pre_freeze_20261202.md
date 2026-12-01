# G0_CONTRACT_v2.1a — PRE-FREEZE (Besttime-crypto v2)

**Prepared:** 2026-12-02 (Asia/Ho_Chi_Minh)  
**Status:** `G0_READY_FOR_RATIFICATION_NOT_YET_FROZEN` — NOT SIGNED, NOT COMMITTED, NOT LOCKED  
**Research objective:** Test whether genuinely available multi-source factors add out-of-sample information about future BTC price direction/returns and, independently, uncertainty and lower-tail risk. Do not claim trading edge before economic evaluation.  
**Scope:** BTCUSDT on Binance Spot and Binance USDⓈ-M BTCUSDT Perpetual. Timezone for dataset and release anchors: UTC. No live orders.

> This is a ratification candidate, **not** a completed preregistration. Appendix A supplies concrete proposed values for the earlier `REQUIRED_BEFORE_FREEZE` placeholders. Every Appendix A value remains `PROPOSED_AWAITING_RATIFICATION`; no G2 run is permitted until explicit researcher ratification, a final consistency check, Git commit, SHA-256 seal and `T0_CONTRACT_FREEZE` timestamp. Hashing after seeing exploratory results does not restore an untouched holdout.

## G0.1 — Historical exposure register

List **all historical information previously used to choose hypotheses, factors, model classes, thresholds or report performance**; also list pure source-audit exposure separately. Dates below are *known prior-project ranges to reconcile*, **not** a certified complete inventory of every BTCUSDT Spot/Perp run:

| Reported prior research or audit | Window (UTC, approximate where only dates were provided) | Exposure qualification |
|---|---|---|
| Historical Spot BTCUSDT 1h audit and reverse-OOS source review | 2018-01-01 through 2021-12-31 | Source/research inspected; no automatic claim of pristine lockbox |
| Separate BTCUSDT 1h reverse-OOS artifact | 2017-08 through 2021-09 | Historical OOS used for a prior research decision; verify exact timestamps and overlap |
| Multi-symbol v1 model/research and Binance futures premium tests | 2023-01-01 through 2024-12-31 | Previously modeled or evaluated; source, frequency and target differ among tracks |
| Research expanding WF validations (v1 H10) | 2025-11-01 through 2026-07-31 | Previously evaluated; verify whether BTCUSDT Perp and target are relevant |
| Historical H1-2026 OOS | 2026-01-01 through 2026-07-01 | Explicitly `BURNED_ONE_SHOT_AUDIT_FAILED_NO_RETUNING` in previous project evidence |
| Tokenomics / DeFiLlama source experiments | 2023-01-01 through 2025-10-31 | Exposed for selected stablecoin-related research; do not equate source exposure with price-target evaluation |
| Data-source samples (Binance BTCUSDT Spot and Futures, etc.) | Spot 2024-12 and 2025-01; Futures 2025-01 | **Source-audit-only** exposure; not by itself a trained-factor test |

**Conservative candidate resolution:** use [`G0_EXPOSURE_REGISTER_20261202.csv`](G0_EXPOSURE_REGISTER_20261202.csv) as the current evidence register; classify all BTCUSDT history through `2026-12-01` as `QUASI_OOS`, permanently exclude the burned `2026-01-01`–`2026-07-01` window from `WF_VAL`, and reserve independent confirmation for prospective observations after `T1_CANDIDATE_SEAL / FORWARD_START`. Missing v1 logs do not create a pristine historical gap. This resolution remains subject to the single G0 ratification decision in Appendix A.

Historical validation that overlaps prior model selection or knowledge is `QUASI_OOS` (not independent final confirmation). If no demonstrably untouched historical period exists, reserve **prospective forward data after the signed freeze** for G4. A date in the future is not automatically a valid lockbox unless all candidate selection/training rules and predictions are fixed before outcomes are visible.

## G0.2 — Split/time and information-set contract

- `T0_CONTRACT_FREEZE`: pending ratification and final Git/SHA seal; distinct from `T1_CANDIDATE_SEAL` (Appendix A1/A8).
- `BAR_RESOLUTION`, reference price, decision anchors and latency: specified as a ratification candidate in Appendix A3.
- `DEV_WINDOW_UTC`: specified as a ratification candidate in Appendix A3.
- `WF_VAL_WINDOW_UTC`, expanding fold count and boundaries: specified as a ratification candidate in Appendix A3.
- `LOCKBOX_START_UTC`: rule-bound to `FORWARD_START` after `T1_CANDIDATE_SEAL`, not a date chosen at T0 (Appendix A1/A8).
- `LOCKBOX_END_OR_MINIMUM_SAMPLE`: specified as a ratification candidate in Appendix A8.
- Last horizon outcome is mature only when `t+h` and the execution/settlement observations are actually available. No backdated forecast or filling missed forward decisions.
- Use data available **as of the actual decision timestamp**, not merely `event_time`, candle start, publication date or a revised/current vintage. Fit all transforms on each fold's training population only.
- Purge by **actual label interval overlap** (e.g., `[decision_time, label_end_time]`) and embargo potential information crossing split boundaries. A fixed `max(h, information_lag)` can be a conservative design parameter but **does not replace** interval-overlap proof; publication latency is enforced independently in the as-of data contract.
- `COMMON_SAMPLE`: paired model comparison on identical timestamps, symbols and labels. `FULL_HISTORY`: separately labeled diagnostics or inference; do not compare metrics across different date populations as if paired.
- Lockbox access: one precommitted confirmation batch across branches; no model selection, manual peeking or iterative retraining from lockbox outcomes. If multiple claims are tested in the batch, account for multiplicity.

## G0.3 — Research targets and forecast timing

### Branch A — direction / return

- Intended horizons in **elapsed UTC time**: `8h`, `1d`, `3d`, `7d` (candidate set fixed; primary hypothesis mapping pending).
- `r(t,h) = ln(P_ref(t+h) / P_ref(t))`; `y_dir(t,h) = 1[r(t,h) > 0]`.
- `P_ref`: proposed as the finalized Binance Spot BTCUSDT 1h close with decision timing fixed in Appendix A3; it is not an executable Perp price.
- Predictive baseline A0: causal **price-only** transformations; A1 sensitivity baseline: causal **price+volume** transformations. The incremental claim for the Spot Activity group must be interpreted separately against A0 and A1.
- For economic evaluation, define actual first eligible trade/quote price and execution venue separately from `P_ref`; do not silently assume the research close is fillable.

### Branch B — uncertainty / tail (R07)

- Horizons: `1d`, `3d`, `7d`.
- Realized volatility target `RV(t,h) = sum_{j in (t,t+h]} (ln P_j - ln P_{j-1})^2` uses Spot 1h log returns as specified in Appendix A4.
- Downside return quantiles: `Q_0.05[r(t,h) | I_t]`, `Q_0.10[r(t,h) | I_t]`.
- Brier/log-loss require a **defined binary event** and are prohibited for raw RV or continuous return quantiles. Appendix A4 proposes QLIKE for RV and pinball loss for conditional quantiles.
- Branch B uses its own hypotheses, tuning and validation budget; shared final lockbox consumes a combined confirmatory claim budget.

### Funding-clock rule

`8h` is a useful research horizon, **not an invariant funding settlement period**. Binance USDⓈ-M funding intervals may vary between 8h, 4h and 1h by contract/time. Preserve actual per-settlement timestamp, interval and payment rate. Future realized funding is a target/economic outcome, **not a feature known at decision time**. Source: https://www.binance.com/en/support/faq/detail/360033525031

## G0.4 — Data families, PIT and R05

1. `DERIVATIVES`: funding actual payments/history, OI metrics with units and timestamp semantics, and perp-spot basis. Source-version/release availability must be tested; `funding rate` is not necessarily known before settlement.
2. `SPOT_ACTIVITY`: spot volume, spot/perp volume ratio, optional signed trade-pressure proxies; distinguish directly measured and derived proxies.
3. `ON_CHAIN_STABLECOINS`: protocol/chain activity, stablecoin supply when reconstructable as-of. Retroactively identified entity labels and historic unlock schedules are `BLOCKED_DATA` until vintage confirmed.
4. `MACRO_ATTENTION`: ALFRED vintage series and Wikimedia user-classified traffic; release lag and page identity/version must be tracked, not assumed intraday usable.

`G1=USABLE/BLOCKED_DATA` applies **per source × metric × asset × time × horizon**; no vendor-wide label.

**R05:** fit z-scores, clipping limits, clusters, PCA and selection inside training folds only; protect raw input and prespecified engineered spread/ratio/residual for preregistered interactions. Restrict automatic compression to redundant variants of the same measured construct. Estimate all residualization models in training only. Do not claim that high correlation always implies redundancy.

## G0.5 — Hypotheses and tests budget

Six prespecified *candidate interaction mechanisms* (R02), each must be mapped to a **primary** target/horizon and a falsifiable contrast **before freezing**:

1. `Funding × ΔOI` — crowded funding and changing leverage.
2. `Perp–Spot Basis × ΔOI` — basis expansion with changing leverage.
3. `ΔOI × Prior Price Return` — distinguish leverage-supported return from other price states.
4. `Funding × Lagged RV` — funding effect depends on previously observed volatility.
5. `Spot/Perp Volume Ratio × Basis` — spot vs derivatives participation.
6. `Funding Residual × ΔOI` — unexpected funding pressure vs leverage change.

For each interaction predefine units, timestamp availability, lag lookback, transform, coefficient/sign hypothesis if any, primary loss, comparator and correction family. **Pairs 1 and 6 overlap informationally; they are not independent discoveries.** Regime R03 uses <=3 *filtered, one-sided* states only; preregister the state algorithm and minimum independent regime episodes. A placeholder such as `>=5` episodes is not sufficient statistical-power certification.

The proposed `PRIMARY_CLAIM_MATRIX`, six R02 pairs, R03 rule, R06 fallback, R07 endpoints, horizons and outcome family are fixed in Appendix A5–A7 pending ratification. Every horizon/target/model variant that can cause an inferential decision counts toward the appropriate selection/test budget. `R01 alone fails` must not ban preregistered pure-interaction tests.

R06 full Early/Conditional/Late comparison only if preregistered evidence supports multiple groups. When this condition fails but G1 permits, reserve **one** preregistered simple Late-Fusion test combining comparable price-only and derivatives forecasts: default proposal `0.5/0.5` fixed weights (choose this **or** fully specified train-only inverse-variance before freeze; do not select retrospectively). No post-result architecture variants.

**Lockbox confirmation:** `M_A + M_B <= 6` is a proposed claim budget, not an achieved allocation. Each claim/hypothesis and corresponding primary endpoint must be named before G0 signing. Choose **Holm** for confirmatory family-wise error control across all registered primary lockbox claims at precommitted alpha (proposed `0.05`). BH/FDR may be used for clearly labeled *exploratory* discoveries, not interchangeably with Holm. For nested ordinary predictive-regression MSPE tests, Clark–West may be suitable under its assumptions; it is not automatically justified for arbitrary penalized/tree models. Use suitable forecast-loss comparisons with serial-dependence-aware inference, and only use SPA or DSR for their intended multiple-model or economic-strategy evaluation contexts.

## G0.6 — Economic feasibility (separate verdict, early feasibility review)

For a **fully specified action policy** `a(t)` (including a no-trade state), compare realized/ex-ante expected incremental economic return using actual/estimated fills, spread, slippage, taker/maker fees, turnover, and all funding settlements that fall within each position interval.

`Expected edge_net(t,h,a) = expected action-conditional gross return under I_t - expected execution costs under I_t - expected signed funding/borrow/carry under I_t`.

For a long perpetual position, positive funding usually reduces PnL; for a short it usually increases PnL. The funding amount sign must reflect position side and actual settlement times. Ex-post realized funding may be used in economic outcomes, **not as a future-known ex-ante feature**.

For this cycle, **`Economic = NOT_EVALUATED`** because no executable action policy, fee tier, spread/slippage measurements or position-size convention has been supplied. No synthetic Base/Stress profile will be invented. Economic evaluation may be opened only under a separately frozen action contract; it is not a condition for the present predictive G2 scope. An arbitrary volatility magnitude is **not** a breakeven edge.

## G0.7 — Four independent verdicts and stopping protocol

| Gate | Allowed status | Meaning |
|---|---|---|
| Data/PIT | `USABLE`, `BLOCKED_DATA`, `INCONCLUSIVE_COVERAGE` | Scope/time-specific data sufficiency |
| Predictive | `SUPPORTED`, `NOT_SUPPORTED_IN_SCOPE`, `INCONCLUSIVE_LOW_POWER` | Out-of-sample claim within preregistration |
| Economic | `ECONOMICALLY_VIABLE`, `PREDICTIVE_ONLY`, `NOT_EVALUATED` | Action-specific, after costs |
| Complexity | `COMPLEXITY_JUSTIFIED`, `COMPLEXITY_NOT_JUSTIFIED`, `NOT_EVALUATED` | Gain worth complexity vs simple comparator |

A failed preregistered set becomes `CLOSED_SCOPE`; no tuning based on confirmation outcomes. New variants require a new hypothesis family and genuinely fresh outcome data. Independent R07 evaluation is not a source of extra lockbox outcomes.

## G0.8 — Freeze checklist / missing fields

- [x] Conservative historical exposure register and quasi-OOS policy prepared for ratification.
- [x] Source/market/timebar and decision/finalization semantics specified in Appendix A.
- [x] DEV, WF validation and prospective stop rules specified in Appendix A.
- [x] Fold schedule, exact label-overlap purge and embargo specified in Appendix A.
- [x] Metric-level G1 PIT/revision/pass-fail criteria specified; licensing retained as a separate operational gate.
- [x] Target resolution and primary loss specified for each hypothesis family.
- [x] Six interactions, regime rules, comparators, claim matrix, Holm family and lockbox allocation specified.
- [x] R06 fixed to one `0.5/0.5` late-fusion fallback.
- [x] `Economic = NOT_EVALUATED`; no fabricated cost/action policy.
- [x] Prospective prediction timestamp, missed-forecast and outcome-maturity protocol specified.
- [ ] Explicit researcher ratification of Appendix A recorded.
- [ ] Final signed Git commit SHA, contract SHA-256, data-manifest SHA-256 and `T0_CONTRACT_FREEZE` timestamp recorded.

**Current verdict:** `G0_READY_FOR_RATIFICATION_NOT_YET_FROZEN`. The bounded G1 core audit is complete for the candidate inputs, but G2 remains `NOT_STARTED_AWAITING_G0_FREEZE`. Nothing in this contract authorizes live trading.

## Appendix A — Normative Ratification Candidate (`PROPOSED_AWAITING_RATIFICATION`)

This appendix replaces the unresolved placeholders above **only after explicit researcher ratification**. Until then, every value below is a proposal and the contract remains unfrozen.

### A1. Conservative blocker treatment and milestone separation

- `BLK-G0-01 = NON_BLOCKING_DEFERRED_CONTEXT`: the missing roadmap/directions narratives do not override this self-contained contract.
- `BLK-G0-02 = CONSERVATIVELY_MITIGATED_NON_BLOCKING`: all BTCUSDT history through `2026-12-01` is `QUASI_OOS`; `2026-01-01`–`2026-07-01` is burned and excluded from `WF_VAL`; G4 is prospective only.
- `BLK-G0-04 = SEQUENCED_POST_G0_GATE_NON_BLOCKING`: G2 may use only metric-level G1-`USABLE` inputs; it does not wait for all 11 factor groups.
- `BLK-G0-05 = RESOLVED_IN_SCOPE`: `Economic = NOT_EVALUATED`.
- `BLK-G0-03 = SOLE_REMAINING_FREEZE_GATE`: explicit ratification of A2–A8 is required.

`T0_CONTRACT_FREEZE` seals this methodology, targets, splits, tests, tuning budget, G1 rules and claim matrix before any G2 inference. `T1_CANDIDATE_SEAL` occurs only after G2/G3 and seals exact models, code, features and no more than six G4 pipelines. `FORWARD_START` is the first `00:00:00Z` boundary at least 24 hours after `T1_CANDIDATE_SEAL`; it is not backdated to T0.

### A2. Metric-level G1 acceptance rule

A `source × metric × asset × window × resolution × use case` record is `USABLE` for historical G2 only when all applicable conditions hold:

1. Valid row coverage is at least `99.5%` on `COMMON_SAMPLE`; conflicting duplicates, unresolved timestamp ambiguity, OHLC violations and invalid prices are zero. Identical duplicates may be deterministically removed. OI `<= 0` becomes missing and is never logged or bridged across a gap.
2. Units, headers, chronological order, timestamp meaning and known schema transitions are explicitly normalized. Exchange outages are masked; no label or feature spans an outage as an artificial zero-return interval.
3. Historical exchange archives are accepted only for `QUASI_OOS` DEV/WF use with a sealed local input SHA-256 manifest, row-integrity evidence, recent REST/archive parity and `ARCHIVE_NOT_NATIVE_VINTAGE` disclosure. S3 `LastModified` alone is neither proof of changed content nor proof of immutability. Prospective G4 requires append-only live capture sealed before the target starts.
4. REST/archive parity is evaluated only when metric definitions and timestamp semantics match; tolerance is `< 1 bps`, with exact equality expected for finalized OHLCV, funding and semantically aligned OI in the audited overlap.
5. A metric failing a required condition is `BLOCKED_DATA` or `INCONCLUSIVE_COVERAGE`, not silently imputed into `USABLE`. Licensing/redistribution is a separate operational gate and does not change the scientific row-integrity verdict.

### A3. Time, split and information-set contract

- `BAR_RESOLUTION = 1h` UTC-aligned finalized bars. `P_ref` is the finalized Binance Spot `BTCUSDT` 1h close; research price is not an executable fill price.
- Decision anchors: `00:00, 08:00, 16:00 UTC` for `8h`; `00:00 UTC` for `1d/3d/7d`. Prospective capture waits `+60s`; a missing capture becomes `MISSED_FORECAST`, never a backfill.
- `COMMON_SAMPLE = 2020-09-01T00:00:00Z .. 2025-12-31T23:59:59Z`. Warmup is `2020-09-01 .. 2020-11-30`; first scored decision is `2020-12-01T00:00:00Z`.
- `DEV_WINDOW_UTC = 2020-12-01T00:00:00Z .. 2023-12-31T23:59:59Z`.
- `WF_VAL_WINDOW_UTC = 2024-01-01T00:00:00Z .. 2025-12-31T23:59:59Z`, using eight quarterly expanding folds (`2024Q1`–`2025Q4`). Every scaler, selector, residualizer and model is refit only on history before its validation quarter.
- Purge every training label interval `(t_i, t_i+h]` that overlaps the validation interval and apply a seven-calendar-day boundary embargo (`max(h, 7d)`). Publication latency is enforced independently.

### A4. Targets, baselines and losses

- Branch A: `r(t,h)=ln(P_ref(t+h)/P_ref(t))` and `y_dir(t,h)=1[r(t,h)>0]` for `h ∈ {8h,1d,3d,7d}`. Primary losses are MSE for returns and Brier for direction; log-loss is secondary.
- `A0`: causal lagged returns (`1h,8h,1d,3d,7d,14d,30d`), trailing 1h-based RV (`1d,7d,30d`) and 30d drawdown. `A1=A0` plus causal Spot quote-volume z-scores (`7d,30d`) and the Amihud proxy `|r_1d|/quote_vol_1d`.
- Branch A estimators: Ridge and L2 logistic with `λ ∈ {0.1,1,10,100}`, selected only by purged four-fold inner time-series CV inside each training fold.
- Branch B RV: `RV(t,h)` is the sum of squared Spot 1h log returns over `h ∈ {1d,3d,7d}`. Primary loss is QLIKE; MSE on `ln(RV)` is secondary. `B0` is causal HAR-RV (`RV_1d,RV_7d,RV_30d`) plus `min(r_1d,0)`, fit in-fold.
- Branch B tails: `Q_0.05` and `Q_0.10` use pinball loss with Kupiec and Christoffersen diagnostics. Quantile regression uses `α_q ∈ {1e-3,1e-2,1e-1}` in the same inner-CV discipline. Brier is prohibited for RV and continuous quantiles.

### A5. Canonical derivatives and six fixed interactions

Inputs at decision time `t` are: settled `fund_24h_t`; `basis_ps_t=ln(UM_Perp_close/Spot_close)`; `d_oi_24h_t=ln(OI(t)/OI(t-24h))` in BTC units; `vol_ratio_24h_t=ln(Spot_quote_volume_24h/UM_Perpetual_quote_volume_24h)`; and an in-fold OLS `fund_resid_t`. OI requires exact deduplication, chronological sorting, `OI<=0 → missing`, and interval-end alignment of `+5m` through `2026-11-15T23:55:00Z` and `0m` thereafter; features must satisfy `effective_utc <= t`.

`D0` is the derivatives-only additive model using exactly `{fund_24h_t, basis_ps_t, d_oi_24h_t}` with the same fold-local scaling, loss and estimator family as the corresponding branch. `A0 + Derivatives` means `A0 + D0`; `B0 + Derivatives` means `B0 + D0`. `vol_ratio_24h_t` and `fund_resid_t` enter only their prespecified interaction comparisons, not the generic D0 claim.

| ID | Fixed interaction | Primary endpoint | Comparator |
|---|---|---|---|
| I1 | `z(fund_24h) × z(d_oi_24h)` | `r(1d)` | `A0 + fund_24h + d_oi_24h` |
| I2 | `z(basis_ps) × z(d_oi_24h)` | `r(1d)` | `A0 + basis_ps + d_oi_24h` |
| I3 | `z(d_oi_24h) × z(prior_return_1d)` | `r(1d)` | `A0 + d_oi_24h + prior_return_1d` |
| I4 | `z(fund_24h) × z(ln(RV_7d))` | `RV(3d)` | `B0 + fund_24h + ln(RV_7d)` |
| I5 | `z(vol_ratio_24h) × z(basis_ps)` | `r(3d)` | `A0 + vol_ratio_24h + basis_ps` |
| I6 | `z(fund_resid) × z(d_oi_24h)` | `r(1d)` | `A0 + fund_resid + d_oi_24h` |

I1 and I6 are overlapping mechanisms and cannot be counted as independent discoveries. All standardization/winsorization (`±4` training-fold standard deviations) and funding residualization are fit only in the relevant training fold.

### A6. Regime, R06 and G2 sequencing

- R03 has two causal states: `HIGH_VOL = 1[RV_7d(t) > training-fold Q0.70]`, otherwise `LOW_VOL`. A regime conclusion requires at least 15 episodes separated by at least seven days and at least 150 HAC-effective evaluation observations per state; otherwise `INCONCLUSIVE_LOW_POWER`.
- R06 has exactly one fallback: fixed `0.5/0.5` late fusion of `A0` and a derivatives-only forecast `D0`; no inverse-variance alternative is available after results are seen.
- First G2 batch is limited to `R01 + R05 + R04` on identical `COMMON_SAMPLE` timestamps using only G1-`USABLE` Spot, funding, Perp–Spot basis and normalized OI. R01 evaluates the three fixed additive increments (funding-only, basis-only, OI-only) and combined D0 against the relevant baseline; R05 applies only the fold-local transforms declared here; R04 reports the fixed `{8h,1d,3d,7d}` horizon profile without promoting a new primary claim. R02/R03/R06/R07 may run only as already specified here, without new features, interactions or architecture search.
- Fixed tuning budget: four Ridge/logistic `λ` values and three quantile penalties; no post-hoc features or hypotheses. Validation and prospective lockbox outcomes cannot generate replacement hypotheses. All negative results are retained.

### A7. Primary prospective claim matrix

The G4 family contains at most six claims and uses Holm FWER `α=0.05`. C3 is fixed to I2; it is **not** exchangeable with the R06 fallback after G2 results.

| Claim | Fixed comparison and endpoint |
|---|---|
| C1 | `A0 + Derivatives` vs `A0` on `r(1d)`, MSE, DM-HAC; Clark–West diagnostic only when assumptions hold |
| C2 | `A0 + Derivatives` vs `A0` on `y_dir(1d)`, Brier, DM-HAC; log-loss secondary |
| C3 | I2 `Perp–Spot basis × ΔOI` vs its additive comparator on `r(1d)`, MSE, DM-HAC |
| C4 | `B0 + Derivatives` vs `B0` on `RV(1d)`, QLIKE, DM-HAC |
| C5 | `B0 + Derivatives` vs `B0` on `RV(3d)`, QLIKE, DM-HAC with lag at least 3d |
| C6 | `B0 + Derivatives` vs `B0` on `Q_0.05[r(1d)]`, pinball plus coverage diagnostics, DM-HAC |

A claim not surviving prespecified G2/WF validation is not replaced; the sealed G4 family may therefore contain fewer than six claims. `7d`, `8h`, I1/I3/I4/I5/I6 and `Q_0.10` remain secondary/diagnostic unless named above; they cannot be promoted using the same validation outcomes.

### A8. Prospective stop rule and freeze transition

The prospective window runs for 180 calendar days after `FORWARD_START` and requires at least 171 matured daily decisions (less than 5% missing) plus 57 non-overlapping matured 3d blocks. Excess missingness yields `INCONCLUSIVE_MISSINGNESS`; insufficient effective power yields `INCONCLUSIVE_LOW_POWER`. No LIVE trading or G4 starts before `T1_CANDIDATE_SEAL`.

Ratification of this appendix authorizes only the mechanical transition to a final frozen G0 artifact: remove proposal labels, perform a consistency check, record `T0_CONTRACT_FREEZE`, Git commit SHA and SHA-256 seals. It does not authorize changing any scientific value during that transition and does not authorize LIVE trading.

## Source notes

- Binance Futures funding-rate intervals: https://www.binance.com/en/support/faq/detail/360033525031
- Binance funding interval updates: https://www.binance.com/en/support/announcement/detail/98d6b24d3e5c4f84a8ed04087997d8d0
- Clark–West (2007) nested forecasts: https://www.nber.org/papers/t0326
- Hansen (2005) SPA: https://www.jstor.org/stable/27638834
- Benjamini–Hochberg FDR: https://onlinelibrary.wiley.com/doi/full/10.1111/j.2517-6161.1995.tb02031.x
