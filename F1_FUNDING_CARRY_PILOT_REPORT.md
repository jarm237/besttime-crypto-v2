# F1 BTC Spot–Perpetual Funding/Basis Carry Pilot — Fail-Fast Research Report

- **Generated (UTC):** `2026-12-10T06:58:00Z` (`2026-12-10T13:58:00+07:00`)
- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **C4 Closure Checkpoint Commit:** `328b866c2b21ceb62d490309335af0b89147e790` (preserved intact; no push)
- **Hypothesis:** `F1_BTC_SPOT_PERP_FUNDING_CARRY` (Delta-Neutral Long BTCUSDT Spot + Short Matched BTCUSDT USD-M Perpetual)
- **Data Provenance:** `RECONSTRUCTED` (official `https://data.binance.vision` archives with `498/498` official `.CHECKSUM` SHA-256 verified; lacks native live `response_received_ms` and historical L1/L2 bid/ask order books)
- **Contamination Disclosure:** `TEMPORAL_EVAL_PRIOR_PRICE_OVERLAP_DISCLOSED` — `DEV (2020-01..2023-12)` was inspected in prior N5–N7 work; `EVAL (2024-01..2026-11)` Spot 5m and Funding Rate archives were newly audited for F1 carry, while `2024–2026` Perp 5m price series was previously touched in C4 volatility research. All models and thresholds were locked prior to inspecting `EVAL` funding/basis or PnL.
- **Mode:** `PAPER / RESEARCH ONLY` (`LIVE_TRADING: DISABLED`)

---

## 0. Executive Verdict

```yaml
C4_ECONOMIC_BRANCH: CLOSED_NO_GO
C4_SHADOW_TASKS: DISABLED
C4_EVIDENCE: PRESERVED

F1_HISTORICAL_DATA: SUFFICIENT
F1_PIT_PROVENANCE: RECONSTRUCTED
F1_PREDICTIVE_EDGE: PASS
F1_ECONOMIC_EDGE: FAIL
F1_PROMOTION: REJECT

FROZEN_B2: UNTOUCHED
NATIVE_PIT: UNTOUCHED
LIVE_TRADING: DISABLED
```

**Core Finding:** Causal funding + basis features exhibit **strong, genuine out-of-sample predictive power** for future 8h–7d realized funding rates (`OOS R² = +0.837` to `+0.876`, `rank IC = 0.786–0.855`, Newey-West DM `p < 1e-4` vs naive persistence, invariant under `LAG_15M`). **However, standalone BTC Spot–Perpetual funding carry fails economically on locked `2024–2026` EVAL:**
1. **Secular Carry Compression:** Mean 8h BTCUSDT funding fell by **>50%** from `1.368 bps/8h` in `2020–2023` to `0.631 bps/8h` in `2024–2026`. Unconditional carry (`B1`) net CAGR compressed from `+42.86%` (`2021`) and `+9.46%` (`2024`) to **`+3.85%` (`2025`)** and **`+2.21%` (`+2.39%` ann, `2026`)** — **below the 4.5% risk-free USD T-bill opportunity cost** in both 2025 and 2026.
2. **Active Timing Underperforms Passive Carry & Risk-Free Cash:** Under primary realistic execution (`VIP0_LIMIT_BNB`, `25 bps` RT, `m=0.35`, idle exchange USDT = `0%`), `F1_CARRY_REGIME_BASIS` returns **`+3.20%` CAGR** (`-1.30%/yr` below 4.5% T-bills, `95% CI [-2.34%, -0.23%]`) and significantly trails unconditional `B1` (`+5.27%`, `F1 − B1 CI95 [-2.44%, -1.52%]`). Even `B1` (`+0.77%` vs 4.5% T-bills, `CI95 [-0.35%, +1.67%]`) is statistically indistinguishable from T-bills over `2024–2026` before counterparty/stablecoin risk.
3. **Only Conditional Exception:** If flat cash sweeps seamlessly into `4.5%` T-bills (`IDLE_CASH_EARNS_4P5PCT_TBILL`), `B2`/`F1` reach `+6.13%–+6.29%` (`+1.63%–+1.79%` over RF) — **but 100% of that excess occurred in 2024 (`0.0%` active exposure in 2026)**. We therefore reject `F1` cleanly rather than tuning thresholds on `2024–2026`.

---

## 1. Phase 0 — C4 Closure Verification

- **Disabled Scheduled Tasks:** `BesttimeHarRvC4ShadowDaily` and `BesttimeHarRvC4ShadowOutcomesDaily` confirmed `State = Disabled` (targeting `D:\pit_forward_forecasts_c4_shadow\scripts\run_*_c4_shadow.ps1`).
- **Preserved C4 Artifacts:** `D:\pit_forward_forecasts_c4_shadow\har_rv_c4_shadow.sqlite` (`quick_check = ok`, `0` rows), candidate JSONs, and all C4 reports/JSONs preserved read-only. Recorded in `C4_ECONOMIC_BRANCH_CLOSURE_RECORD.md`.
- **Reproducible Git Checkpoint:** Commit `328b866c2b21ceb62d490309335af0b89147e790` on `main` (64 tracked source/test/report files; zero secrets or runtime artifacts; not pushed).
- **Untouched Production-Research Infrastructure:**
  - Frozen B2 (`BesttimeHarRvForwardDaily` / `OutcomesDaily`): `Ready`, `BesttimePitCollector` (`Password`), `D:\pit_forward_forecasts\har_rv_forward.sqlite` (`quick_check = ok`, `1` row `2026-12-10`).
  - Native-PIT 11-stream collector: `worker.lock` active, `D:\pit_forward_evidence\btc_native_pit_v1\manifest.db` (`quick_check = ok`, `2,068` successes across `11/11` streams).

---

## 2. Phase 1 — Historical Data Inventory & Official Checksum Audit

All `498 / 498` monthly archives (`2020-01` through `2026-11`, 83 months × 6 datasets) were verified against official `https://data.binance.vision` `.CHECKSUM` SHA-256 files (`0` HTTP 404s, `0` checksum mismatches). Manifest stored in `pit_research_exports/f1_funding_carry/archive_inventory_manifest.json`.

| Dataset | Months (`2020-01..2026-11`) | Reused / Downloaded | Valid Rows | Timestamp Units Audit | Duplicates / Invalid | Notes |
|---|---:|---:|---:|---|---:|---|
| `spot_kline_5m` | 83 / 83 | 48 / 35 | `727,018` | `525,714` ms + `201,312` us (2025+ Binance switch handled explicitly) | `0` / `0` | 4 missing Spot exec bars out of 7,578 slots (`99.95%` coverage) |
| `um_kline_5m` | 83 / 83 | 83 / 0 | `727,488` | `727,488` ms | `0` / `0` | 100% complete (`0` missing bars across 7 years) |
| `fundingRate` | 83 / 83 | 25 / 58 | `7,578` | ms (`max_jitter = 47 ms`) | `0` / `0` | **`0` missing settlements, `0` non-8h intervals**; range `[-30, +30]` bps; `86.0%` positive / `14.0%` negative |
| `markPriceKlines` | 83 / 83 | 25 / 58 | `724,882` | `724,882` ms | `0` / `0` | Used for 5m intrabar liquidation & settlement valuation (`0` missing intraperiod max-high slots) |
| `indexPriceKlines` | 83 / 83 | 25 / 58 | verified | ms | `0` / `0` | Archive verified |
| `premiumIndexKlines` | 83 / 83 | 25 / 58 | `725,150` | `725,150` ms | `0` / `0` | Verified |

**Contract Rules Verified (Live Binance Public API):**
- **USD-M `BTCUSDT` Perp:** `PERPETUAL`, `onboardDate = 2019-09-08`, `tickSize = 0.10`, `minQty = 0.001 BTC`, `minNotional = 50 USDT`, `fundingIntervalHours = 8`, `fundingCap/Floor = ±0.30%` (`±30 bps`), Tier 1–3 MMR `0.4%–1.0%` (modeled conservatively at `1.0%`, stress-tested at `2.5%`).
- **Spot `BTCUSDT`:** `tickSize = 0.01`, `minQty = 0.00001 BTC`, `minNotional = 5 USDT`. Note: Binance ran a temporary 0% Spot promo (`2022-07-08..2023-03-21`); we conservatively apply normal non-promo fee tiers throughout.

---

## 3. Phase 2 — Pre-Registered Hypothesis & Causality Contract

- **Structure:** Long BTC Spot (`1/(1+m)` of equity) + Short matched BTCUSDT Perp (`m/(1+m)` margin collateral, `Q_perp == Q_spot`). Primary `m = 0.35` (`74.1%` capital utilization, `2.86×` Perp leg), with sensitivities `m ∈ {0.20, 0.50}`.
- **Causal Timing (`t_k = S_k + 5m`):**
  - Features strictly use settled funding `<= S_k` (and `<= S_{k-1}` under `LAG_15M`) and completed 5m kline `[S_k − 5m, S_k)` closing 5 minutes prior to decision.
  - Entries/exits execute strictly at the **NEXT 5m bar open** `[S_k + 5m, S_k + 10m)` with explicit Spot + Perp fees and half-spreads.
  - Future funding `F_{k+1}` at `S_{k+1}` is used strictly for realized cashflow accounting, NEVER as an input.
  - Every 5-minute Mark Price bar high over `[S_k + 5m, S_{k+1} + 5m)` is checked against Maintenance Margin (`MMR = 1.0%`, stress `2.5%`). Dynamic margin rebalancing triggers when Perp margin ratio leaves `[0.15, 0.60]`, paying full Spot + Perp fees & slippage on the rebalanced delta.
- **Locked Policies (Zero EVAL Tuning):**
  - `B0_CASH`: 0% allocation (plus `4.5%` annualized USD T-bill opportunity-cost hurdle).
  - `B1_UNCONDITIONAL_CARRY`: Always long Spot + short matched Perp (only pays initial entry + dynamic margin rebalances).
  - `B2_SIMPLE_FUNDING_THRESHOLD`: Enter when `f_ema9 >= max(1.0 bps/8h, RT_cost_bps / 21)`; exit when `f_ema9 <= 0.0`.
  - `F1_CARRY_REGIME_BASIS`: Uses DEV-fitted OLS (`M_FUNDING_PLUS_BASIS`) predicting next 7-day (`H=21`) cumulative funding `F_hat_21`: enter when `F_hat_21 + 0.5 * basis_bps >= 1.5 * RT_cost_bps` and `f_ema3 > 0`; exit after ≥48h min hold when `F_hat_21 < 0` and `f_ema9 < 0.25`.
  - `B3_DIRECTIONAL_BTC_MATCHED`: Contextual benchmark holding `74.1%` Spot BTC + `25.9%` USDT cash.

---

## 4. Phase 3 — Predictive Evaluation on Locked EVAL (`2024-01..2026-11`)

All predictors were fitted strictly on `DEV (2020-01..2023-12, n = 4,378)` and evaluated once on `EVAL (n = 3,174..3,194)`:

| Horizon | Model | OOS `R²` vs DEV Mean | Pearson `r` | Spearman Rank IC | Sign Acc | DM vs DEV Mean `t` (`p`) | DM vs Naive Persist `t` (`p`) |
|---|---|---:|---:|---:|---:|---:|---:|
| `H1` (8h) | `M_AR1` | `+0.7884` | `+0.8151` | `+0.7401` | `87.7%` | `+16.77` (`4.0e-63`) | `+0.06` (`0.949`) |
| `H1` (8h) | `M_FUNDING_EMA` | **`+0.8371`** | **`+0.8480`** | **`+0.7856`** | **`88.4%`** | `+17.11` (`1.2e-65`) | **`+5.79` (`7.2e-9`)** |
| `H1` (8h) | `M_FUNDING_PLUS_BASIS` | `+0.8238` | `+0.8385` | `+0.7554` | `87.8%` | `+16.41` (`1.6e-60`) | `+3.44` (`5.8e-4`) |
| `H3` (24h) | `M_FUNDING_EMA` | **`+0.8764`** | **`+0.8828`** | **`+0.8489`** | **`90.9%`** | `+17.65` (`1.1e-69`) | **`+5.25` (`1.5e-7`)** |
| `H9` (72h) | `M_FUNDING_PLUS_BASIS` | **`+0.8747`** | **`+0.8790`** | `+0.8534` | **`92.4%`** | `+11.80` (`3.9e-32`) | **`+5.23` (`1.7e-7`)** |
| `H21` (7d) | `M_AR1` | `+0.7075` | `+0.7752` | `+0.7236` | `89.4%` | `+9.16` (`5.3e-20`) | `-0.48` (`0.630`) |
| `H21` (7d) | `M_FUNDING_EMA` | `+0.8173` | `+0.8356` | `+0.8226` | `89.7%` | `+9.52` (`1.8e-21`) | `+2.96` (`3.1e-3`) |
| `H21` (7d) | `M_FUNDING_PLUS_BASIS` | **`+0.8408`** | **`+0.8474`** | `+0.8211` | **`90.4%`** | `+8.65` (`5.3e-18`) | **`+3.99` (`6.6e-5`)** |

**`LAG_15M` (Previous-Settlement-Only) Robustness:** `M_FUNDING_PLUS_BASIS` retains `OOS R² = +0.788` (`8h`), `+0.849` (`24h`), `+0.857` (`72h`), and `+0.829` (`7d`, `DM vs persist t = +3.82`). **Verdict: `F1_PREDICTIVE_EDGE: PASS`.**

---

## 5. Phase 4 — Economic Evaluation, Uncertainty & Sensitivities (`EVAL 2024-01..2026-11`)

### 5.1 Primary Fee Tier (`VIP0_LIMIT_BNB`, `25 bps` RT, `m = 0.35`, Idle USDT = `0%`, `$100k` Capital)

| Policy | Active % | CAGR | Excess vs 4.5% RF | Ann Vol | Sharpe (vs 0 / vs RF) | MaxDD | Net PnL | Gross Funding | Basis MTM | Total Friction | Entries / Rebal / Liq | Ann Ret 95% CI |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `B0_CASH` | `0.0%` | `+0.00%` | `-4.50%` | `0.00%` | `0.00 / 0.00` | `0.00%` | `$0` | `$0` | `$0` | `$0` | `0 / 0 / 0` | `[0.00, 0.00]%` |
| `B1_UNCONDITIONAL_CARRY` | `100.0%` | **`+5.27%`** | **`+0.77%`** | `0.45%` | `+11.37 / +1.42` | `0.35%` | `+$16,176` | `+$16,640` | `+$61` | `$524` | `1 / 24 / 0` | `[+4.26, +6.16]%` |
| `B2_SIMPLE_FUNDING_THRESHOLD` | `31.8%` | `+3.08%` | **`-1.42%`** | `0.38%` | `+8.03 / -3.88` | `0.22%` | `+$9,256` | `+$9,639` | `+$154` | `$537` | `2 / 7 / 0` | `[+2.11, +4.14]%` |
| `F1_CARRY_REGIME_BASIS` | `37.9%` | `+3.20%` | **`-1.30%`** | `0.38%` | `+8.32 / -3.56` | `0.16%` | `+$9,625` | `+$9,999` | `+$212` | `$587` | `2 / 10 / 0` | `[+2.20, +4.27]%` |
| `B3_DIRECTIONAL_BTC_MATCHED` | `100.0%` | `+9.08%` | `+4.58%` | `37.74%` | `+0.42 / +0.30` | `48.05%` | `+$28,851` | `$0` | `+$28,918` | `$67` | `1 / 0 / 0` | `[-26.94, +60.54]%` |

### 5.2 Fee-Tier Matrix & Paired Block-Bootstrap Contrasts (`EVAL`, 21-slot = 7d blocks)

| Fee Tier (RT Cost) | `B1` CAGR | `F1` CAGR | `F1 − B1` Ann Diff 95% CI | `B1 − 4.5% T-Bill` 95% CI | `F1 − 4.5% T-Bill` 95% CI |
|---|---:|---:|---|---|---|
| `RETAIL_TAKER` (`40 bps`) | `+5.17%` | `+3.03%` | **`[-2.54%, -1.59%]`** | `[-0.44%, +1.54%]` (NS) | **`[-2.52%, -0.39%]`** (Worse) |
| `VIP0_LIMIT_BNB` (`25 bps`, Primary) | `+5.27%` | `+3.20%` | **`[-2.44%, -1.52%]`** | `[-0.35%, +1.67%]` (NS) | **`[-2.34%, -0.23%]`** (Worse) |
| `VIP_MAKER` (`14 bps`) | `+5.35%` | `+4.63%` | **`[-1.00%, -0.40%]`** | `[-0.27%, +1.75%]` (NS) | `[-0.99%, +1.06%]` (NS) |
| `INSTITUTIONAL_MM` (`6 bps`) | `+5.41%` | `+5.41%` | `[-0.11%, +0.12%]` (Tie) | `[-0.23%, +1.81%]` (NS) | `[-0.21%, +1.77%]` (NS) |

### 5.3 Year-by-Year Secular Carry Decay (`VIP0_LIMIT_BNB`, `2020–2026`)

| Year (Split) | `B1_UNCONDITIONAL` Cum / Ann (ex-RF) | `B2_THRESHOLD` Active % / Cum | `F1_REGIME_BASIS` Active % / Cum | Regime Context |
|---|---|---|---|---|
| `2020` (DEV) | `+13.11%` / `+12.42%` (`+7.92%`) | `56.5%` / `+11.38%` | `69.0%` / `+12.85%` | Early DeFi/perp expansion |
| `2021` (DEV) | `+42.86%` / `+36.55%` (`+32.05%`) *(1 liq!)* | `77.1%` / `+25.51%` *(0 liq)* | `80.5%` / `+25.67%` *(0 liq)* | Retail bull mania (`B1` suffered 1 forced liquidation under `m=0.35`) |
| `2022` (DEV) | `+2.91%` / `+2.87%` (`-1.63%`) | `3.7%` / `+0.15%` | `3.7%` / `+0.15%` | Bear market / FTX collapse |
| `2023` (DEV) | `+6.19%` / `+6.01%` (`+1.51%`) | `74.2%` / `+4.96%` | `90.6%` / `+5.17%` | Recovery / ETF anticipation |
| **`2024` (EVAL)** | **`+9.46%` / `+9.01%` (`+4.51%`)** | `76.0%` / `+8.47%` | `77.1%` / `+8.61%` | Post-ETF bull surge |
| **`2025` (EVAL)** | **`+3.85%` / `+3.78%` (`-0.72%`)** | `16.6%` / `+0.73%` | `33.2%` / `+0.93%` | Institutional/Ethena carry crowding below T-bill yield |
| **`2026` (EVAL, Jan–Nov)** | **`+2.21%` / `+2.39%` (`-2.11%`)** | **`0.0%` / `+0.00%`** | **`0.0%` / `+0.00%`** | Carry collapsed to half of risk-free USD yield |

### 5.4 Stress & Financing Sensitivity Matrix (`EVAL`, `VIP0_LIMIT_BNB`)

| Sensitivity Scenario | `B1` CAGR (ex-RF) | `B2` CAGR (ex-RF) | `F1` CAGR (ex-RF) | Liquidations (`Min MR`) |
|---|---:|---:|---:|---|
| `MARGIN_20PCT` (`5×` Perp) | `+5.72%` (`+1.22%`) | `+3.32%` (`-1.18%`) | `+3.49%` (`-1.01%`) | `0` (`Min MR = 0.041` — tight buffer!) |
| `MARGIN_50PCT` (`2×` Perp) | `+4.68%` (`+0.18%`) | `+2.74%` (`-1.76%`) | `+2.93%` (`-1.57%`) | `0` (`Min MR = 0.185`) |
| `MMR_STRESS_2P5PCT` | `+5.27%` (`+0.77%`) | `+3.08%` (`-1.42%`) | `+3.20%` (`-1.30%`) | `0` (`Min MR = 0.098`) |
| `FUNDING_HAIRCUT_MINUS25PCT` | `+3.85%` (`-0.65%`) | `+2.22%` (`-2.28%`) | `+2.32%` (`-2.18%`) | `0` |
| `FUNDING_HAIRCUT_MINUS50PCT` | `+2.51%` (`-1.99%`) | `+1.45%` (`-3.05%`) | `+1.51%` (`-2.99%`) | `0` |
| `LAG_15M_PREV_SETTLEMENT` | `+5.27%` (`+0.77%`) | `+3.09%` (`-1.41%`) | `+3.20%` (`-1.30%`) | `0` (invariant to 15m funding lag) |
| `IDLE_CASH_EARNS_4P5PCT_TBILL` | `+5.27%` (`+0.77%`) | `+6.29%` (`+1.79%`, `ShRF=+4.46`) | `+6.13%` (`+1.63%`, `ShRF=+3.99`) | `0` *(100% of excess earned in 2024; 0% active in 2026)* |

**Why `F1` is Rejected (`F1_ECONOMIC_EDGE: FAIL`, `F1_PROMOTION: REJECT`):**
- On standalone exchange USDT deployment (`idle = 0%`), `F1` loses to 4.5% T-bills (`-1.30%/yr`) and significantly loses to trivial unconditional carry (`-2.07%/yr`).
- Even passive unconditional BTC carry (`B1`) does not statistically beat 4.5% T-bills over `2024–2026` (`CI95 [-0.35%, +1.67%]`) and has dropped to **`+2.39%` annualized in 2026** (negative spread vs risk-free USD yield, before exchange counterparty/custody and liquidation tail risks observed in 2021).
- Even if an institutional desk earns 4.5% T-bill yield on idle cash, **zero carry opportunity existed in 2026** (`0.0%` active exposure). Single-asset BTC Spot–Perp carry is structurally crowded out.

---

## 6. Phase 5 — Assessment of Optional Next Hypothesis

### 6.1 BTCUSDT Spot–Perp Basis Reversion — **REJECTED BEFORE BUILDING**

Read-only diagnostic on `DEV (2020–2023, n = 4,378)` 8h Spot–Perp basis:
- Distribution: `mean = -0.58 bps`, `std = 6.13 bps`, `q05 = -6.82 bps`, `q50 = -2.96 bps`, `q95 = +10.98 bps`.
- AR(1) persistence: `phi = 0.833`, half-life = **`3.79` slots (`30.3 hours`)**.
- Gross mean-reversion amplitude from the extreme 5% tails: **`2.70–3.46 bps` over 8h** and **`3.78–4.52 bps` over 24h**.
- **Verdict:** Even at Institutional MM fees (`6 bps` RT), gross 8h–24h basis reversion (`3.8–4.5 bps`) **cannot cover round-trip Spot+Perp friction** (`14–40 bps` for VIP/retail). Do **not** build a BTCUSDT Spot–Perp basis-reversion strategy.

### 6.2 Viable Next Independent Hypotheses (Requires Explicit Pre-Registration Before Building)

1. **`F2_PERP_ONLY_CROSS_SECTIONAL_FUNDING_DISPERSION` (Recommended Next Pilot):**
   - **Economic rationale:** Avoids the 10 bps Spot leg and 100% Spot cash lockup completely by trading USD-M Perp vs Perp (or rotating into top-15 liquid USD-M perpetuals where cross-sectional funding dispersion remains materially wider than compressed BTC carry), explicitly accounting for beta neutrality, squeezes, and per-asset MMR.
2. **`O1_PERP_ORDERFLOW_LIQUIDATION_IMBALANCE` (Alternative High-Frequency Pilot):**
   - **Economic rationale:** Official Binance Vision `aggTrades` / `metrics` archives on USD-M Perp only (`2 bps` maker / `5 bps` taker, `4–10 bps` RT vs `25–40 bps` Spot+Perp) can test short-horizon (`5m–60m`) taker-buy/sell imbalance or post-cascade mean-reversion — requires explicit fill/queue realism before claiming alpha.

---

## 7. Reproducibility Artifacts

- Implementation: `pit_research/f1_funding_carry.py`
- Deterministic tests: `tests/test_f1_funding_carry.py`
- Machine-readable results: `f1_funding_carry_pilot.json`
- Archive inventory & checksums: `pit_research_exports/f1_funding_carry/archive_inventory_manifest.json`
- C4 closure record: `C4_ECONOMIC_BRANCH_CLOSURE_RECORD.md`

---

## 8. F1 Formal Closure Addendum — Coverage Reconciliation & Overlap Audit

- **Closure Status:** `CLOSED_REJECTED` (`PREDICTIVE_PASS / ECONOMIC_FAIL / PROMOTION_REJECT`). Prior C4 closure commit `328b866c2b21ceb62d490309335af0b89147e790` preserved intact.
- **Spot 5m Coverage Reconciliation (`470` total bars vs `4` missing execution slots):**
  - Across all 83 verified months (`2020-01..2026-11`), `um_kline_5m` contains `727,488` bars and `spot_kline_5m` contains `727,018` bars — an exact difference of **`470` missing Spot 5m bars**, ALL attributable to historical Binance Spot maintenance windows in DEV (`2020`: `252`, `2021`: `201`, `2023`: `17`; **`0` missing Spot 5m bars in `2024–2026` EVAL**).
  - Because F1 executes on the discrete 8h grid (`00:05`, `08:05`, `16:05 UTC` — 1 of every 96 5m bars), exactly **`4`** of those 470 outage bars fell on an execution slot (`2020-02-19T16:05Z`, `2020-12-21T16:05Z`, `2021-04-25T08:05Z`, `2021-09-29T08:05Z` — all 4 in DEV, `0` in EVAL).
- **Funding Horizon Overlap & Block-Length Uncertainty Verification (`EVAL`):**
  - On `n = 152` strictly **non-overlapping 7-day blocks** (`H = 21`), `M_FUNDING_PLUS_BASIS` maintains `OOS R² = +0.8027` and decisively beats the constant DEV mean (`DM t = +6.27`, `p = 3.55e-10`), whereas its gain over naive persistence drops to `DM t = +1.45` (`p = 0.146`) without overlap — confirming that predictability is driven primarily by funding persistence rather than complex basis features.
  - Tripling the circular block-bootstrap length from `21` slots (`7d`) to `63` slots (`21d`) widens EVAL annualized return 95% CIs (`B1`: `[4.26%, 6.16%]` → `[3.79%, 6.86%]`; `F1`: `[2.20%, 4.27%]` → `[1.69%, 4.99%]`), reinforcing the `ECONOMIC_FAIL / REJECT` verdict.

