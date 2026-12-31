# SCEX_ALPHA_RESEARCH_V1
## Amendment V0.2.0 — Primary Hypothesis (`H1_SPOT_PERP_FLOW_REGIME_14D`)

- **Status:** `LOCKED`
- **Version:** `0.2.0`
- **Locked Date (UTC):** `2026-12-31`
- **Governance Ceiling:** `CANDIDATE_ECONOMIC_PASS` (`INDEPENDENT_CONFIRMATORY_GO: NOT_AUTHORIZED_WITH_CURRENT_WINDOW`)
- **Authorization:** `AUTHORIZE: LOCK & RUN` (one-shot economic falsification replay)
- **Live Trading:** `DISABLED` | **P5-D0:** `UNCHANGED` | **AI API:** `DISABLED` | **Optuna:** `DISABLED`

---

## 1. Gate A Disposition (Prior Screening Record)

```plaintext
H1_BTC_ETF_FLOW                 GATE_A_BLOCKED (PIT_UNVERIFIED)
CPI_SURPRISE                    SECONDARY_EXPLORATORY (Kalshi PIT trade provenance; n_OOS ~32-34 marginal)
FUNDING_OI_REGIME               REJECT_DUPLICATE_AND_BURNED (G0/N7/F1/F2/v4b_2b)
CRYPTO_NATIVE_EVENTS            REJECT_BLOCKED_OR_CLOSED (Token Unlock F1-F5 BLOCKED_DATA; Aave E2c CLOSED_INCONCLUSIVE)
STABLECOIN_ETHEREUM_ONLY        KILL_CONSTRUCT_INVALID (CCTP 70.5% 2026 Mint vol; ETH USDT share 70.2%->37.5%; USDT Treasury attribution)
SPOT_VS_PERP_ORDER_FLOW_REGIME  CONDITIONAL_PASS (727,488 5m bars on disk; $0 data cost)

PRIMARY_HYPOTHESIS              H1_SPOT_PERP_FLOW_REGIME_14D
```

---

## 2. Primary Hypothesis (`H1_SPOT_PERP_FLOW_REGIME_14D`)

> Khi lực mua chủ động trên BTC Spot mạnh lên tương đối so với BTC USD-M Perpetual, so với nền lịch sử 90 ngày của chính độ phân kỳ đó, việc nắm giữ BTC Spot long-only tạo ra lợi thế kinh tế ròng sau chi phí `40 bps` khứ hồi vượt qua cả hai đối chứng `PRICE_ONLY` (`B2A_PRICE_ONLY_24H` và `B2B_PRICE_ONLY_14D`) cũng như phân phối placebo khớp exposure và run-length.

**Authorized Input Data (Strictly Verified Local Archives):**
1. Binance Vision BTCUSDT Spot `5m` (`pit_research_exports/n5_historical_dev/archives/spot_kline_5m/` + `pit_research_exports/f1_funding_carry/archives/spot_kline_5m/`): `2020-01-01` .. `2026-11-30` UTC.
2. Binance Vision BTCUSDT USD-M Perpetual `5m` (`pit_research_exports/n5_historical_dev/archives/um_kline_5m/` + `pit_research_exports/har_rv_parallel_eval/archives/um_kline_5m/`): `2020-01-01` .. `2026-11-30` UTC.
3. Perpetual prices are **never** used as Spot execution or valuation prices.

---

## 3. Exact Fixed Signal Formula & Missing-Data Policy

### 3.1 Daily Imbalance & Signal (`V0.2.0` Exact)

For each completed UTC day $d$ covering `[d 00:00:00 UTC, d 23:55:00 UTC]` (288 expected 5-minute bars):

- **Valid Day Rule:** Day $d$ is `VALID` iff:
  1. At least `264 / 288` (`>= 91.67%`) timestamp-aligned paired Spot and Perpetual 5m bars exist with zero duplicates and valid OHLCV (`open > 0`, `close > 0`, `0 <= taker_buy_quote <= quote_vol`), AND
  2. $\sum V_{\text{quote}}^{\text{spot}} > 0$ and $\sum V_{\text{quote}}^{\text{perp}} > 0$.
- **Daily Volume-Weighted Taker Imbalance (Quote USDT):**

$$I_d^{\text{spot}} = 2 \frac{\sum V_{\text{takerBuy,quote}}^{\text{spot}}}{\sum V_{\text{quote}}^{\text{spot}}} - 1, \qquad I_d^{\text{perp}} = 2 \frac{\sum V_{\text{takerBuy,quote}}^{\text{perp}}}{\sum V_{\text{quote}}^{\text{perp}}} - 1$$

$$D_d = I_d^{\text{spot}} - I_d^{\text{perp}}$$

- **Regime Signal ($S_d$, evaluated after UTC day $d$ completes, for decision at $(d+1)\text{ 00:00 UTC}$):**

$$S_d = \operatorname{mean}(D_{d-13:d}) - \operatorname{median}_{\text{exact}}(D_{d-89:d})$$

- **Window Completeness Rules (No Silent Interpolation):**
  - 14-day mean window `d-13..d` requires **strictly `14 / 14` valid UTC days**.
  - 90-day median window `d-89..d` requires **at least `85 / 90` valid UTC days**; `exact_median` is computed strictly over the valid days present (for even $m$, average of sorted indices $m/2 - 1$ and $m/2$; for odd $m$, index $\lfloor m/2 \rfloor$), with **zero interpolation** of missing days.
  - On `EVAL 2024-01-01 .. 2026-11-30` (including full 90-day warmup `2023-10-03 .. 2023-12-31`), `100.0%` (`1,065 / 1,065`) of decision days have `288/288` bars, `14/14` mean days, and `90/90` median days.

### 3.2 Decision Rule

```plaintext
S_d > 0.0      -> target_exposure = 1.0 (LONG_BTC)
S_d <= 0.0     -> target_exposure = 0.0 (CASH)
INVALID_DATA   -> target_exposure = 0.0 (CASH; position exit still incurs trading fee)
```

Prohibited modifications: no price confirmation added to H1, no 2-day hysteresis, no post-PnL retry of `7d`/`10d`/`20d`/prior-90d median, no threshold optimization.

---

## 4. Time Alignment, Execution & Accounting

- **Decision Timestamp:** `t_dec = (d + 1) 00:00:00 UTC`, strictly using bars closing `<= t_dec`.
- **Simulated Execution Price:** `open` of Binance BTCUSDT Spot `5m` bar starting at `t_exec = (d + 1) 00:05:00 UTC`. (Verified `0 / 2,525` missing `00:05 UTC` execution bars across `2020-01-02 .. 2026-11-30`.)
- **Initial Capital:** `$10,000.00`.
- **Idle Cash Yield:** `0.0%`.
- **Short Selling / Leverage:** `DISABLED` (`exposure ∈ {0.0, 1.0}`).
- **Cost Schedule (Round-Trip bps; one-way fee rate $f = \text{RT\_bps} / 20{,}000$):**
  - `20 bps` (`10 bps` one-way)
  - `40 bps` (**PRIMARY**, `20 bps` one-way)
  - `80 bps` (`40 bps` one-way)
  - `120 bps` (`60 bps` one-way)
- **Cash-Conserving Fill Accounting (`solve_post_fee_equity`):**
  - Buy (`0 -> 1`): $V_{\text{post}} = V_{\text{pre}} / (1 + f)$, $\text{notional} = V_{\text{post}}$, $\text{fee} = f \cdot V_{\text{post}}$, $\text{btc\_qty} = V_{\text{post}} / P_{\text{exec}}$, $\text{cash} = 0$.
  - Sell (`1 -> 0`): $\text{gross\_proceeds} = \text{btc\_qty} \cdot P_{\text{exec}}$, $\text{fee} = f \cdot \text{gross\_proceeds}$, $\text{cash} = \text{gross\_proceeds} - \text{fee}$, $\text{btc\_qty} = 0$.
- **Daily Mark-to-Market & Terminal Valuation:**
  - Daily step `(d+1)` spans `[(d+1) 00:05 UTC open, (d+2) 00:05 UTC open]` (and final day `2026-11-30` closes at `2026-11-30 23:55 UTC` bar `close`).
  - Report **both** standard MTM terminal valuation (primary) and **liquidation-adjusted** terminal valuation (deducting one-way exit fee `f` if holding BTC at terminal timestamp).

---

## 5. Historical Windows & Contamination Governance

- **DEV / Diagnostics Window:** `2020-04-01 .. 2023-12-31` (after `2020-01-01 .. 2020-03-31` 90-day warmup). Includes Binance 0-fee BTCUSDT Spot promo (`2022-07-08 .. 2023-03-22`), reported separately in structural diagnostics (`ZERO_FEE_PROMO_2022_2023: STRUCTURAL_BREAK_DISCLOSED`).
- **Economic Evaluation Window:** `2024-01-01 .. 2026-11-30` (`1,065` UTC decision days; verified `38` ON episodes, `75` one-way transitions, `12.85 RT/yr`, estimated `5.14%/yr` drag at `40 bps` RT prior to viewing PnL).

```plaintext
EVALUATION_WINDOW          FEATURE_INSPECTED_PNL_UNOPENED
PRIOR_PRICE_RESEARCH       OVERLAP_DISCLOSED
ARCHIVE_PROVENANCE         ARCHIVE_NOT_NATIVE_VINTAGE
ECONOMIC_REPLAY            ONE_SHOT
RESULT_CEILING             CANDIDATE_ECONOMIC_PASS
INDEPENDENT_CONFIRMATORY_GO NOT_AUTHORIZED_WITH_CURRENT_WINDOW
```

---

## 6. Baselines & Placebo Specification (Strict Fairness)

All strategies share identical Spot price source, `00:05 UTC` execution clock, `$10,000` initial capital, `0%` cash return, fee schedule, missing-data rules, evaluation window, and terminal valuation.

1. **`B0_CASH`:** `target_exposure = 0.0` every day.
2. **`B1_BUY_AND_HOLD`:** `target_exposure = 1.0` from first valid evaluation day (`00:05 UTC` open) through terminal close (1 buy at inception).
3. **`B2A_PRICE_ONLY_24H`:** On decision `(d+1) 00:00 UTC`, `target_exposure = 1.0` iff UTC day `d` is valid AND $\frac{\text{spot\_close}_d}{\text{spot\_open}_d} - 1 > 0$, else `0.0`.
4. **`B2B_PRICE_ONLY_14D` (14-Day Turnover-Matched Price-Only Control):** On decision `(d+1) 00:00 UTC`, `target_exposure = 1.0` iff all `14/14` days `d-13..d` are valid AND $\frac{\text{spot\_close}_d}{\text{spot\_open}_{d-13}} - 1 > 0$, else `0.0`.
5. **`B3_EXPOSURE_RUN_LENGTH_MATCHED_PLACEBO`:**
   - `N = 1,000` conditional randomization draws with locked deterministic seed `20261231` (draw $b \in \{0, \dots, 999\}$ seeded with `20261231 + b`).
   - Extract H1's exact starting state `s_0`, ending state `s_end`, ON run-length multiset, and OFF run-length multiset on the evaluation window (strictly without using prices/returns).
   - Shuffle ON run lengths and OFF run lengths independently and interleave starting at `s_0`.
   - Mandatory hard assertions enforced on **every single draw**:
     - `placebo_days == h1_days`
     - `placebo_on_days == h1_on_days`
     - `placebo_off_days == h1_off_days`
     - `sorted(placebo_on_run_lengths) == sorted(h1_on_run_lengths)`
     - `sorted(placebo_off_run_lengths) == sorted(h1_off_run_lengths)`
     - `placebo_flip_count == h1_flip_count`
     - `placebo_start_state == h1_start_state` and `placebo_end_state == h1_end_state`
   - Interpreted strictly as a conditional randomization test, not a tradable strategy.

---

## 7. Statistical Inference, Top-3 Trade Stress & Verdict Rules

- **Paired Stationary Block Bootstrap (Politis–Romano):**
  - `n_boot = 5,000` resamples, deterministic seed `20261231`, geometric block length with restart probability $p = 1 / L_b$.
  - Primary expected block length locked from `DEV` dynamics (`mean_on_run = 14.12d`, smoothing `14d`): **`L_b = 20` days** (sensitivities reported at `L_b = 14` and `L_b = 30` days).
  - Exact same resampled day-index sequence applied to paired daily net returns $(r_t^{\text{H1}}, r_t^{\text{baseline}})$.
  - Primary confidence interval: **two-sided 90% CI (`[p05, p95]`)** on annualized/cumulative incremental net return differential (also report 95% CI `[p025, p975]`).
- **Effective Sample Size (`n_eff`):** Computed via Bartlett/Newey-West long-run variance ratio on the paired daily net return differential series (truncation lag $K = 20$), reported alongside `on_episodes` and `completed_round_trips`.
- **Break-Even Cost (`break_even_cost_bps`):** Solved directly from the exact cash-flow simulator via bisection on `round_trip_bps >= 0` (both absolute `net_return(H1, bps) = 0` and incremental vs `B2A`/`B2B`); never inferred from Sharpe.
- **Top-3 Trade Contribution & Stress:** Each contiguous `LONG_BTC` episode (entry `00:05 UTC` open to exit `00:05 UTC` open or terminal close) is tracked with its exact net compounded return and dollar PnL. `net_excess_excluding_top3` zeroes out the 3 highest-net-return H1 LONG episodes (held in 0% cash with zero fees on those 3 episodes) and compares resulting H1 net cumulative return / CAGR against unchanged `B2A` and `B2B`.

### 7.1 Decision Gate (`40 bps` RT Primary, `EVAL 2024-01-01 .. 2026-11-30`)

**`CANDIDATE_ECONOMIC_PASS`** requires **ALL 6** conditions simultaneously (unrounded comparisons):
1. `net_cagr(H1, 40bps) > 0.0`
2. `net_cagr(H1, 40bps) > net_cagr(B2A, 40bps)` **AND** `net_cagr(H1, 40bps) > net_cagr(B2B, 40bps)`
3. Paired stationary block-bootstrap 90% CI (`L_b = 20`) lower bound of incremental net return is **`> 0.0`** vs **`B2A`** **AND** **`> 0.0`** vs **`B2B`**
4. `placebo_percentile(H1 net return vs 1,000 B3 draws) > 95.0`
5. `max_drawdown(H1, 40bps) <= max_drawdown(B2B, 40bps)` (unrounded)
6. `net_excess_excluding_top3(H1 vs B2A) > 0.0` **AND** `net_excess_excluding_top3(H1 vs B2B) > 0.0`

**`KILL / NO_GO`:** Any core economic/baseline/placebo/top-3 gate fails with adequate data coverage.  
**`INSUFFICIENT_DATA`:** Effective sample size or coverage is insufficient to adjudicate (never lower thresholds).  
**`CONFIRMATORY_GO`:** Explicitly **NOT AUTHORIZED** from `2024–2026`; requires independent future/new-regime replication if `CANDIDATE_ECONOMIC_PASS` is achieved.
