# F2 Cross-Sectional Funding & O1 Perp Order-Flow — Independent Opportunity Screening Report

- **Generated (UTC):** `2026-12-10T08:16:00Z` (`2026-12-10T15:16:00+07:00`)
- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **Prior Checkpoints Preserved:**
  - C4 closure (`CLOSED_NO_GO`): `328b866c2b21ceb62d490309335af0b89147e790`
  - F1 closure (`CLOSED_REJECTED`): `c1ba1afa1a4bac56fa52bffcf65bc0e8f9edaef0`
- **Mode:** `PAPER / RESEARCH ONLY` (`LIVE_TRADING: DISABLED`)

---

## 0. Phase 4 Selection Gate

```yaml
F1:
  status: CLOSED_REJECTED
  predictive_evidence: PRESERVED

F2:
  data: SUFFICIENT
  feasibility: FAIL
  economic_edge: INCONCLUSIVE
  promotion: REJECT

O1:
  data: SUFFICIENT
  feasibility: FAIL
  economic_edge: FAIL
  promotion: REJECT

HAR_RV_FORWARD: UNTOUCHED
NATIVE_PIT: UNTOUCHED
LIVE_TRADING: DISABLED
```

**Executive Conclusion:** Neither **`F2_PERP_ONLY_CROSS_SECTIONAL_FUNDING_DISPERSION`** nor **`O1_PERP_ORDERFLOW_LIQUIDATION_IMBALANCE`** justifies promotion or building a production/shadow trading engine. Both are **REJECTED** on verified multi-year official Binance USD-M data.

---

## 1. Phase 0 — F1 Closure Reconciliation

- Recorded `F1_BTC_SPOT_PERP_FUNDING_CARRY` as `CLOSED_REJECTED` (`PREDICTIVE_PASS / ECONOMIC_FAIL / PROMOTION_REJECT`) and committed clean reproducible checkpoint `c1ba1afa1a4bac56fa52bffcf65bc0e8f9edaef0` (preserving `328b866c2b21ceb62d490309335af0b89147e790`).
- **Spot 5m Coverage Reconciliation (`470` total bars vs `4` execution slots):** All `470` missing Spot 5m bars (`727,488` Perp vs `727,018` Spot across `2020-01..2026-11`) occurred during DEV maintenance outages (`2020`: `252`, `2021`: `201`, `2023`: `17`; **`0` missing bars in `2024–2026` EVAL**). Because F1 executes on `1` of every `96` 5m bars (`00:05 / 08:05 / 16:05 UTC`), exactly **`4`** outage bars landed on an execution slot (`2020-02-19T16:05Z`, `2020-12-21T16:05Z`, `2021-04-25T08:05Z`, `2021-09-29T08:05Z` — all in DEV).
- **Overlap & Bootstrap Verification:** On `n = 152` strictly non-overlapping 7-day blocks (`EVAL`), `H=21` `M_FUNDING_PLUS_BASIS` retains `OOS R² = +0.8027` (`DM vs mean t = +6.27`, `p = 3.55e-10`), while its gain over naive persistence drops to `DM t = +1.45` (`p = 0.146`). Tripling block length (`21` → `63` slots) widens EVAL CIs (`B1: [3.79%, 6.86%]`, `F1: [1.69%, 4.99%]`), confirming `ECONOMIC_FAIL`.

---

## 2. Phase 1 — F2 Cross-Sectional Funding Dispersion (`F2_PERP_ONLY_CROSS_SECTIONAL_FUNDING_DISPERSION`)

### 2.1 Survivorship-Bias-Mitigated Universe & Data QA (`data: SUFFICIENT`)

- **Verified Archives:** **`5,418 / 5,418`** official `https://data.binance.vision` monthly ZIPs (`2021-01..2026-11`, 71 months × 3 datasets: `fundingRate`, `klines_1h`, `markPriceKlines_1h`) with 100% `.CHECKSUM` SHA-256 verification.
- **28-Symbol Candidate Pool:** 22 major liquid USD-M perpetuals (`BTCUSDT`..`1000PEPEUSDT`) **plus 6 major historical top-volume casualties / delisted / migrated contracts** (`LUNAUSDT`, `FTTUSDT`, `MATICUSDT`, `FTMUSDT`, `WAVESUSDT`, `EOSUSDT`).
- **Dynamic Point-in-Time Selection:** At each 8h slot `S_k`, Top-`15` eligible symbols are chosen strictly from trailing 30-day (`720h`) USD quote volume `< S_k` with `>= 30d` listing history.
- **Detected Structural Events:**
  - Delisted/migrated in window: `LUNAUSDT` (collapsed May 2022), `MATICUSDT`, `EOSUSDT` (forced `100 bps` delisting unwind modeled whenever held).
  - Non-8h funding interval shifts detected & summed exactly per 8h block: `SOLUSDT` (`8h`, `4h`, `2h`) and `FTTUSDT` (`8h`, `2h`).
- **Contamination Disclosure:** `TEMPORAL_EVAL_PRIOR_BTC_PRICE_OVERLAP_DISCLOSED` (`DEV: 2021–2023`, `EVAL: 2024–2026`).

### 2.2 Phase 1A Fail-Fast Screen — Why Pure Funding Dispersion Fails (`feasibility: FAIL`)

- **Rank Persistence (Spearman):** `1d = 0.4529`, `3d = 0.3608`, `7d = 0.3107` (real, modest persistence).
- **Break-Even Holding Period (EVAL `2024–2026`, `1.018 bps/8h` causal gross spread on 1× pair):**
  - `RETAIL_TAKER` (`32 bps` pair RT): **`10.48 days`**
  - `VIP0_LIMIT_MAKER` (`16 bps` pair RT): **`5.24 days`**
  - `INSTITUTIONAL_MM` (`8 bps` pair RT): **`2.62 days`**

| Year | Avg Eligible `U` | Contemp `P80−P20` (`bps/8h`) | Causal Realized Funding (`bps/8h` / `%/yr`, 1× pair) | Relative Price Spread Vol (`%/yr`, 1× pair) | **Gross Carry / Spread-Vol Ratio** | Worst 8h Spread Shock |
|---|---:|---:|---:|---:|---:|---:|
| `2021` (DEV) | `15.0` | `2.58` | `+3.06` (`+33.55%`) | `81.77%` | `0.410` | `-14.80%` |
| `2022` (DEV) | `15.0` | `1.76` | `+5.44` (`+59.61%`) | `89.15%` | `0.669` | **`-31.95%`** |
| `2023` (DEV) | `15.0` | `0.82` | `+1.52` (`+16.62%`) | `47.32%` | `0.351` | `-6.67%` |
| `2024` (EVAL) | `15.0` | `0.86` | `+1.47` (`+16.06%`) | `58.06%` | **`0.277`** | `-12.88%` |
| `2025` (EVAL) | `15.0` | `0.82` | `+0.77` (`+8.40%`) | `48.35%` | **`0.174`** | `-15.07%` |
| `2026` (EVAL) | `15.0` | `0.88` | `+0.80` (`+8.76%`) | `40.01%` | **`0.219`** | `-5.66%` |

**Fatal Carry-Mechanics Flaw:** On `EVAL (2024–2026)`, cross-sectional funding dispersion compressed to `+1.018 bps/8h` (`+11.14%/yr` on 1× pair = `+5.57%/yr` gross on conservative `0.5×/side` = `1×` gross capital), while the unhedged relative-price volatility of the exact same Top-3/Bottom-3 altcoin spread is **`49.61%` (`48.15%` even after causal 30d BTC-beta neutralization!)**. Pure gross funding carry has an unviable signal-to-noise ratio of **`0.17–0.28` BEFORE fees**.

### 2.3 Phase 1B Bounded Pilot & 21-Tranche Forensic Audit (`economic_edge: INCONCLUSIVE`, `promotion: REJECT`)

**Single-Offset Weekly Pilot (`offset = 0`, `1×` gross = `0.5×` Long / `0.5×` Short, `VIP0_LIMIT_MAKER 16 bps` RT):**

| Split / Policy | Active % | CAGR | Excess vs 4.5% RF | Ann Vol | Sharpe (vs 0 / vs RF) | MaxDD | Net PnL (`$100k`) | Gross Funding | **Price Spread PnL** | Friction | Delist / Liq | `vs 4.5% T-Bill` 95% CI |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| DEV `F2_UNCONDITIONAL` | `96.8%` | `+36.46%` | `+31.96%` | `32.39%` | `+1.12 / +0.98` | **`49.43%`** | `+$154,131` | `+$82,020` | `+$87,911` | `$15,800` | `1 / 0` | *(2022: `-41.0%`)* |
| EVAL `F2_UNCONDITIONAL` | `100.0%` | `+26.21%` | `+21.71%` | `24.11%` | `+1.09 / +0.90` | `29.97%` | `+$97,210` | `+$17,612` | **`+$90,544`** | `$10,945` | `2 / 0` | `[-7.40%, +48.77%]` (NS) |
| EVAL `F2_DOLLAR_NEUTRAL` | `87.5%` | `+15.32%` | `+10.82%` | `23.07%` | `+0.73 / +0.54` | `29.97%` | `+$51,537` | `+$14,697` | `+$45,461` | `$8,620` | `2 / 0` | `[-17.03%, +39.05%]` (NS) |
| EVAL `F2_BETA_NEUTRAL` | `87.5%` | `+17.21%` | `+12.71%` | `20.61%` | `+0.87 / +0.66` | `27.91%` | `+$58,895` | `+$11,410` | `+$55,918` | `$8,434` | `2 / 0` | `[-10.94%, +36.31%]` (NS) |

**Forensic Reality Check (Removing Arbitrary Weekly Rebalance-Day Luck via 21-Offset / Time-Diversified Tranches on `EVAL 2024–2026`):**
- Across all **21** weekly rebalance offsets, `0.5×` price-only return swings wildly from **`-1.7%` to `+135.1%` (median `+40.3%`; arbitrary `offset=0` was `+81.6%`, >2× the median!)**, and in **`2026` alone** swings from **`-18.5%` to `+24.8%` (median `+3.0%`)**.
- **Exact Time-Diversified 21-Tranche Decomposition (`EVAL 2024–2026`, `1×` gross):**
  - `FUND_ONLY_GROSS`: **`+4.52%/yr`** (`2024: +7.0%`, **`2025: +3.5%`**, **`2026: +3.1%`**) — **below 4.5% T-bills in 2025–2026 BEFORE fees**, and only **`+2.26%/yr` net (VIP0 maker) / `+0.02%/yr` net (retail taker)** after friction!
  - `PX_ONLY_GROSS` (unintended contrarian price spread): **`+16.77%/yr`**, `Vol = 19.62%`, `vs 4.5% RF CI95 = [-8.8%, +33.2%]` (`2024: +32.4%`, `2025: +13.5%`, **`2026: +2.6%`**).
  - `TIME_DIVERSIFIED_VIP0_16BPS` (total net): **`+19.03%/yr`**, `Vol = 19.61%`, `ShRF = +0.74`, **`AnnCI = [-3.1%, +38.3%]`**, **`vs 4.5% T-Bill CI95 = [-6.2%, +35.0%]`** (`2024: +38.5%`, `2025: +14.9%`, **`2026: +3.5%`**).
  - `TIME_DIVERSIFIED_TAKER_32BPS` (total net): **`+16.78%/yr`**, `ShRF = +0.63`, **`vs 4.5% T-Bill CI95 = [-8.5%, +32.8%]`** (`2026: +1.3%`).
- **Why F2 is REJECTED:**
  1. Fails its core funding-dispersion hypothesis (`net funding <= +2.26%/yr < 4.5% RF`, buried under `20%–24%` spread vol).
  2. >85% of total PnL came from a noisy cross-sectional contrarian price factor that **cannot statistically reject zero or 4.5% T-bills (`CI95 [-6.2%, +35.0%]`)**, crashed **`-41.0%` in 2022 (`MaxDD 49.4%`)** buying distressed negative-funding coins (`LUNA/FTT`), and **decayed below T-bills in 2026 (`+1.3%–+3.5%`)**.

---

## 3. Phase 2 — O1 Perp Order-Flow & Inferred-Cascade Imbalance (`O1_PERP_ORDERFLOW_LIQUIDATION_IMBALANCE`)

### 3.1 Bounded Multi-Regime Dataset QA (`data: SUFFICIENT`)

- **Verified Archives:** **`30 / 30`** official Binance Vision daily `BTCUSDT` USD-M `aggTrades` ZIPs (`1,061.6 MB` compressed, 100% `.CHECKSUM` SHA-256 verified), spanning **`87,391,613` real trades (`$748.21B` USD volume)** across 6 distinct regimes:
  - **DEV (15 days):** `2022-05-09..13` (LUNA crash), `2022-11-08..12` (FTX collapse), `2023-08-17..21` (summer low-vol + Aug 17 flash crash).
  - **EVAL (15 days):** `2024-03-04..08` (post-ETF ATH flush), `2025-02-02..06` (tariff liquidation shock), `2026-06-01..05` (2026 calm high-liquidity regime).
- **Strict Proxy Labeling:** All extreme flow + price-displacement events are labeled **`INFERRED_FLOW_CASCADE_PROXY_NOT_CONFIRMED_LIQUIDATION`** (no exchange liquidation feed assumed).

### 3.2 Latency-Decay & Realistic Execution Screen (`feasibility: FAIL`, `economic_edge: FAIL`, `promotion: REJECT`)

Conservative BTCUSDT USD-M Perp RT friction benchmarks: **Retail Taker = `12.0 bps`**, **VIP Taker = `8.0 bps`**, **Adverse-Selection-Adjusted Passive Limit (`15s` touch fill) = `4.0 bps` maker RT**.

| Split / Signal Family | Horizon | Events (`n`) | Gross `delay=0s` (Impossible) | Gross `delay=1s` (`t-stat`, Win%) | Gross `delay=5s` | **Net Retail Taker (`12 bps`)** | **Net VIP Taker (`8 bps`)** | **Passive 15s Limit (`fill%` / Net `4 bps`)** |
|---|---|---:|---:|---:|---:|---:|---:|---|
| **DEV** `O1A_FLOW_MOMENTUM` | `10s` | `1,570` | `-0.11 bps` | `-0.26 bps` (`t=-0.90`, `45.5%`) | `+0.69 bps` | **`-12.26 bps`** | **`-8.26 bps`** | — |
| **DEV** `O1A_FLOW_MOMENTUM` | `60s` | `1,570` | `+0.52 bps` | `+0.17 bps` (`t=+0.26`, `46.8%`) | `+0.89 bps` | **`-11.83 bps`** | **`-7.83 bps`** | `98.6%` / **`-3.91 bps`** |
| **DEV** `O1A_FLOW_MOMENTUM` | `300s` | `1,120` | `+0.89 bps` | `+0.51 bps` (`t=+0.35`, `47.1%`) | `+1.38 bps` | **`-11.49 bps`** | **`-7.49 bps`** | `98.7%` / **`-3.49 bps`** |
| **EVAL** `O1A_FLOW_MOMENTUM` | `10s` | `1,799` | `+0.63 bps` | `+0.39 bps` (`t=+2.85`, `50.8%`) | `+0.26 bps` | **`-11.61 bps`** | **`-7.61 bps`** | — |
| **EVAL** `O1A_FLOW_MOMENTUM` | `60s` | `1,799` | `+0.94 bps` | `+0.71 bps` (`t=+2.04`, `50.4%`) | `+0.60 bps` | **`-11.29 bps`** | **`-7.29 bps`** | `97.7%` / **`-3.41 bps`** |
| **EVAL** `O1A_FLOW_MOMENTUM` | `300s` | `1,237` | `+0.44 bps` | `+0.16 bps` (`t=+0.22`, `48.7%`) | `+0.00 bps` | **`-11.84 bps`** | **`-7.84 bps`** | `97.6%` / **`-3.84 bps`** |
| **DEV** `O1B_CASCADE_REV_30BPS` | `60s` | `136` | `-1.45 bps` | `-0.27 bps` (`t=-0.08`, `52.9%`) | `-1.95 bps` | **`-12.27 bps`** | **`-8.27 bps`** | `98.5%` / **`-4.62 bps`** |
| **DEV** `O1B_CASCADE_REV_30BPS` | `300s` | `136` | `-1.83 bps` | `-0.74 bps` (`t=-0.10`, `59.6%`) | `-2.22 bps` | **`-12.74 bps`** | **`-8.74 bps`** | `98.5%` / **`-5.08 bps`** |
| **DEV** `O1B_CASCADE_REV_30BPS` | `900s` | `124` | `+0.26 bps` | `+1.60 bps` (`t=+0.19`, `54.0%`) | `-0.08 bps` | **`-10.40 bps`** | **`-6.40 bps`** | `98.4%` / **`-3.95 bps`** |
| **EVAL** `O1B_CASCADE_REV_30BPS` | `60s` | `104` | `+0.99 bps` | `+1.48 bps` (`t=+0.74`, `57.7%`) | `-0.55 bps` | **`-10.52 bps`** | **`-6.52 bps`** | `100.0%` / **`-2.52 bps`** |
| **EVAL** `O1B_CASCADE_REV_30BPS` | `300s` | `104` | `+2.56 bps` | `+2.86 bps` (`t=+0.91`, `55.8%`) | `+1.01 bps` | **`-9.14 bps`** | **`-5.14 bps`** | `100.0%` / **`-1.14 bps`** |
| **EVAL** `O1B_CASCADE_REV_30BPS` | `900s` | `97` | `+7.62 bps` | `+8.27 bps` (`t=+1.47`, `54.6%`) | `+6.48 bps` | **`-3.73 bps`** | `+0.27 bps` *(NS)* | `100.0%` / `+4.27 bps` *(NS, failed DEV)* |
| **EVAL** `O1C_CASCADE_REV_60BPS` | `3600s` | `8` | `-34.98 bps` | `-35.46 bps` (`t=-1.37`, `25.0%`) | `-41.95 bps` | **`-47.46 bps`** | **`-43.46 bps`** | `100.0%` / **`-39.46 bps`** |

**Why O1 is REJECTED Immediately:**
- Aggressive order-flow momentum (`O1A`) yields `< 1 bps` gross even at `delay = 0s–1s` — **10× smaller than conservative Taker RT friction (`8–12 bps`)** and strictly negative even under adverse-selection-adjusted passive fills (`-3.4 to -10.5 bps`).
- Inferred cascade reversals (`O1B`/`O1C`) produce **zero statistically significant edge** across both DEV and EVAL (`t = -1.37` to `+1.95`), are deeply negative net of Retail/VIP Taker costs on DEV and EVAL, and exhibit sign-flip instability (`O1C 1h`: `+20.0 bps` DEV → `-35.5 bps` EVAL). Do **not** scale `aggTrades` storage or build an O1 execution engine.

---

## 4. Reproducibility & Operational Continuity

- **Code & Unit Tests:** `pit_research/f2_cross_sectional_funding.py`, `pit_research/o1_orderflow_screen.py`, `tests/test_f2_o1_screening.py`
- **Machine-Readable Evidence:** `f2_cross_sectional_funding_pilot.json`, `o1_orderflow_screen.json`
- **Archive Manifests (ignored by Git):** `pit_research_exports/f2_cross_sectional_funding/f2_archive_manifest.json` (`5,418` SHA-256 verified), `pit_research_exports/o1_orderflow_screen/o1_aggtrades_manifest.json` (`30` SHA-256 verified).
- **Production-Research Continuity:** `HAR_RV_FORWARD: UNTOUCHED`, `NATIVE_PIT: UNTOUCHED`, `LIVE_TRADING: DISABLED`.
