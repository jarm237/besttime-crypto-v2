# Besttime-Crypto — Historical Evidence Unblocking & Procurement Decision Report

- **Generated (UTC):** `2026-12-10T10:22:00Z` (`2026-12-10T17:22:00+07:00`)
- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **Phase 0 Checkpoint Commit:** `bca0ac3ee65c22d30a33b6a7d84904958a6115eb` (18-candidate portfolio triage & Track A v1 sealed holdout `NO_GO` preserved intact)
- **Mode:** `PAPER / RESEARCH ONLY` (`LIVE_TRADING: DISABLED`; zero unauthorized purchases or scraping)

---

## 0. Final Unblocking Verdict

```yaml
RESEARCH_PORTFOLIO:
  reviewed: 18
  rejected: 16
  existing_data_blocked: 2

DERIBIT_HISTORY:
  historical_access: AVAILABLE_WITH_LICENSE
  pit_replay_feasibility: PASS
  economic_screen: BOUNDED_SAMPLE_COMPLETE_INSUFFICIENT_FOR_PROMOTION

TOKEN_UNLOCK_HISTORY:
  historical_access: ACCESS_REQUIRED
  versioned_pit_feasibility: ACCESS_REQUIRED
  economic_screen: NOT_STARTED_ACCESS_BLOCKED

NEXT_DECISION:
  candidate: DERIBIT_TARDIS_L1_OPTIONS_SURFACE_AND_VRP
  minimum_required_data: >
    Tardis.dev Deribit options_chain daily L1 CSVs covering 2024-01-01..2026-11-30
    (BTC + ETH, ~1,065 days) for full cross-strike skew, term-structure calendar, and
    maturity-matched VRP replay.
  access_cost: >
    Tardis.dev Solo ~$1,200/mo (~$3,600 quarterly for 12m depth; ~$14,400 yearly for 4y depth)
    or Academic ~$650/mo (~$1,950 quarterly; ~$7,800 yearly). Free anonymous tier caps out
    after ~4-5 first-of-month samples (HTTP 429 code 277, 21-day transfer cooldown).
  can_execute_now: false
  verdict: ACCESS_REQUIRED

HAR_RV_FORWARD: UNTOUCHED
NATIVE_PIT: UNTOUCHED
LIVE_TRADING: DISABLED
```

---

## 1. Phase 0 — Evidence Preservation & Continuity

- Committed clean reproducible checkpoint **`bca0ac3ee65c22d30a33b6a7d84904958a6115eb`** on `main` preserving `RESEARCH_PORTFOLIO_TRIAGE_REPORT.md`, `track_a_cross_asset_holdout_results.json`, code, tests, and `60/60` manifest hashes.
- Verified `HAR_RV_FORWARD` (`D:\pit_forward_forecasts\har_rv_forward.sqlite`: `quick_check=ok`) and `NATIVE_PIT` (`D:\pit_forward_evidence\btc_native_pit_v1\manifest.db`: `quick_check=ok`, `worker.lock=True`, 11/11 streams active) untouched; `LIVE_TRADING: DISABLED`.

---

## 2. Phase 1 — Historical Deribit Options Evidence (`AVAILABLE_WITH_LICENSE`)

### 2.1 Live Verification of Tardis.dev `deribit/options_chain`

- **Catalog Coverage (verified live via `GET https://api.tardis.dev/v1/exchanges/deribit`):**
  - `OPTIONS` symbol group covers **`2019-03-30T00:00:00Z` through `2026-12-10T00:00:00Z`** (complete 2024–2026 history for BTC & ETH).
  - Available data types: `trades`, `incremental_book_L2`, `quotes`, `book_snapshot_5`, `book_snapshot_25`, `options_chain`, `liquidations`, `book_ticker`.
- **Verified Schema & PIT Replayability (tested via `HTTP 206 Range: bytes=0-2097151` on `2022-01-01`, `2022-03-01`, `2022-05-01`, and `2026-01-01`):**
  - Exact 24-column schema: `exchange, symbol, timestamp, local_timestamp, type, strike_price, expiration, open_interest, last_price, bid_price, bid_amount, bid_iv, ask_price, ask_amount, ask_iv, mark_price, mark_iv, underlying_index, underlying_price, delta, gamma, vega, theta, rho`.
  - **PIT Timestamp Integrity:** Every quote carries BOTH exchange `timestamp` (µs) AND Tardis capture receipt `local_timestamp` (µs). Empirically verified median capture latency: **`11.2 ms` (`2022` samples; p95 `25–63 ms`)** and **`281.0 ms` (`2026-01-01`; p05 `4.9 ms`, p95 `976 ms`)**.
  - **Depth & Coverage:** `236–328` two-sided BTC contracts & `212–291` ETH contracts in `2022` samples; **`620` BTC & `666` ETH contracts (`71.9%` two-sided quotes)** in `2026-01-01` (full-day compressed file size `0.84–3.89 GB/day`).
- **Verified Access Gate & Licensing:**
  - Non-1st-of-month dates return **`HTTP 401`** (`"For unauthenticated requests only first day of each month is available"`).
  - Even on free 1st-of-month files, Tardis enforces a strict unauthenticated transfer quota: after ~4–5 sample pulls, `datasets.tardis.dev` returned **`HTTP 429 code 277: "This account has reached its data transfer limit", retryAfterSeconds = 1,805,890 (~21 days)`**.
  - **License:** Internal research, backtesting, and trading permitted; raw data redistribution prohibited; downloaded files remain licensed post-subscription.
  - **Alternative Providers Audited:** **Laevitas**, **Amberdata**, and **Kaiko** all provide historical Deribit L1/L2 options quotes/surfaces, exclusively under custom institutional/enterprise contracts (no free self-serve multi-year L1 downloads).

### 2.2 Bounded L1 Execution-Friction & Held-to-Expiry Screen (`2022` Tardis Samples + `Dec 2026` Live `PIT_VERIFIED`)

Implemented in `pit_research/deribit_tardis_l1_screen.py` (100% real L1 `bid`/`ask` execution, Deribit entry & delivery fees, hourly BS delta hedging using verified Binance `1h` Perp + funding at `3 bps` one-way hedge cost).

#### A. Empirical L1 Half-Spread & Surface Friction Bounds

| Structure | Tardis `2022` BTC (`n=3`) | Live `PIT_VERIFIED` `Dec 2026` BTC (`n=20`) | Tardis `2022` ETH (`n=3`) | Total Held-to-Expiry Friction (Spread + Opt Fees + 1h Hedge) |
|---|---:|---:|---:|---|
| `~7D–8D` ATM Straddle L1 Half-Spread | `12.5 bps` | **`10.0 bps`** | `15.0 bps` | **`~42 bps`** (`BTC`) / `~43 bps` (`ETH`) |
| `~15D–28D` ATM Straddle L1 Half-Spread | `15.0 bps` | **`10.0 bps`** | `15.0 bps` | **`~49 bps`** (`BTC`) / `~55 bps` (`ETH`) |
| `~15D–28D` `25Δ` Risk Reversal L1 Half-Spread | `12.5 bps` | **`10.0 bps`** (`skew = +9.3 vol pts`) | `15.0 bps` | **`~29 bps`** (`BTC`) / `~32 bps` (`ETH`) |
| `7D / 28D` (or `8D / 15D`) Calendar Entry Half-Spread | `25.0 bps` | **`22.5 bps`** | `30.0 bps` | `~45–55 bps` RT *(requires back-leg exit quote — needs daily Tardis)* |

#### B. Descriptive Held-to-Expiry L1 Replay on 3 Saved Tardis 2022 Samples (`2022-01-01`, `2022-03-01`, `2022-05-01` — Includes LUNA Crash!)

*(Strictly descriptive feasibility & tail-cost bounds — `n = 3` CANNOT support promotion or significance claims.)*

| Strategy (`1.0` coin notional, L1 `bid`/`ask` + hourly Perp hedge) | BTC Gross Mid (`bps`) | BTC Net L1 (`bps`) | BTC Worst / Best (`bps`) | BTC Med L1 Depth | ETH Net L1 (`bps`) | ETH Worst (`bps`) |
|---|---:|---:|---|---:|---:|---:|
| `H1_VRP_7D_SHORT_STRADDLE` | `+22.1` | `-19.8` | `-169.5 / +125.8` | `$296k` | `+44.9` | `+10.6` |
| `H2_VRP_28D_SHORT_STRADDLE` | `+170.1` | `+121.0` | **`-168.8`** `/ +351.8` | `$177k` | `-34.3` | **`-444.8`** |
| `H3_VRP_28D_SHORT_25D_STRANGLE` | `+14.0` | `-21.7` | `-266.0 / +118.6` | `$323k` | `-89.6` | **`-452.3`** |
| `H4_SKEW_28D_SELL_PUT_BUY_CALL_RR` | `-43.4` | **`-72.1`** | `-252.9 / +54.0` | `$143k` | **`-129.9`** | **`-383.1`** |
| `H4B_SKEW_28D_SELL_RICH_WING_RR` | `-51.7` | **`-80.4`** | `-252.9 / +54.0` | `$323k` | **`-101.6`** | **`-383.1`** |

**Key Economic Feasibility Insights:**
1. **Execution Friction Is Manageable (Not Automatically Fatal):** Real Deribit L1 half-spreads on BTC tightened from `12.5–15.0 bps` (`2022`) to **`10.0 bps` (`Dec 2026`)**, with `$143k–$323k` median top-of-book depth per leg (`2022` BTC). Held-to-expiry total friction (`29–49 bps`) is materially lower than what killed short-DTE P2 (`48–68 bps` / weekly churn).
2. **Severe Left-Tail / Crash Risk Confirmed:** Even on `n = 3` dates, May 2022 (LUNA crash) inflicted **`-169 bps` to `-266 bps`** on BTC and **`-383 bps` to `-452 bps`** on ETH (up to **-180% loss on 25% margin** if unhedged for jump/gamma risk!). Selling rich 25Δ puts via Risk Reversals (`H4/H4B`) lost heavily on both BTC and ETH.

---

## 3. Phase 2 — Historical Token Unlock PIT (`ACCESS_REQUIRED`)

- **Tokenomist v5 Point-in-Time History API (`https://api.tokenomist.ai/v5/point-in-time/...`):**
  - **Live Probe Confirmed:** `GET /v5/point-in-time/versions/{arbitrum,starknet}` returned **`HTTP 401 {"status":false,"statusCode":401,"errorMessage":"x-api-key not found"}`** — endpoint is live, strictly auth-gated, zero free sample access.
  - **Capabilities:** Supports `--as-of` (RFC 3339 timestamp) and `--version-id` across `versions`, `allocations`, `daily emissions`, and `unlock events`, explicitly tracking schedule revisions, delays, and allocation edits.
  - **Pricing Tiers:** Free (`$0`, no API/PIT); Pro (`$69–$99/mo`, `1,000` calls/mo, personal-only, `±1y` window); Standard (`$450–$600/mo`, `±2y` window, internal business); **Elite (`$600–$800/mo`, `~$7,200/yr`, full `±3y` Point-in-Time versioning)**.
- **Alternative Providers Audited (Provenance Insufficient for Historical PIT):**
  - **CryptoRank v3**, **Messari**, and **DropsTab** expose current/overwritten live vesting schedules — NO native historical `--as-of` schedule revision archive.
  - **`DefiLlama/emissions-adapters`** GitHub repo returned **`HTTP 404`** (not publicly accessible for open-source Git commit reconstruction; org repo scan shows only `DefiLlama/token-faucet`).
- **Verdict:** **`ACCESS_REQUIRED`** (`Tokenomist Elite` needed for 3y PIT; zero free versioned historical archive available).

---

## 4. Phase 3 — Procurement Decision Brief (Do Not Purchase Without Approval)

| Direction | Minimum Dataset Required | Estimated Cost | Expected Research ROI & Risks | Recommendation |
|---|---|---|---|---|
| **1. Deribit L1 Options (`Tardis.dev`)** | `deribit/options_chain` daily L1 CSVs (`2024–2026`, BTC + ETH; `~1,065` days, ~2–3 TB raw compressed) | **Solo:** `~$3,600` (1q / 12m depth) or `~$14,400` (1y / 4y depth). **Academic:** `~$1,950` (1q) / `~$7,800` (1y) | **Moderate / Conditional:** Unlocks exact daily L1 testing of cross-strike skew, 7D/28D term-structure calendars, and defined-risk VRP butterflies/iron-condors with real bid/ask & back-leg exits. **Risk:** Prior N8/C4 already showed `30D DVOL²` dominates price-only RV models and short-vol exhibits severe `-170` to `-450 bps` jump tail losses; requires a genuinely new options-native relative-value hypothesis before spending. | **`ACCESS_REQUIRED` (Option A — Primary if user authorizes budget)**; otherwise let free live 11-stream `NATIVE_PIT` collector accumulate `deribit_opt_summary_btc` at `$0` cost. |
| **2. Token Unlock PIT (`Tokenomist`)** | Tokenomist v5 PIT API (`versions`, `allocations`, `events` across liquid Binance-listed tokens, 2023–2026) | **Pro (1m trial check):** `$69–$99` (`±1y`, personal only). **Elite (3y PIT):** `$600–$800/mo` (`~$7,200/yr`) | **Low / Negative Expected ROI:** Independent Oct 2026 SSRN study of 913 scheduled cliff unlocks found **`-0.14%` (`95% CI [-0.81%, +0.53%]`)** drift-adjusted 3d abnormal return with no size scaling; our F3 check confirmed extreme short-squeeze MAE (`211–1,550 bps`). | **`NO_GO` on Elite (`$7,200/yr`)**. Only consider a `$69–$99` 1-month Pro PIT provenance audit if explicitly desired. |

---

## 5. Reproducibility Artifacts

- Implementation: `pit_research/deribit_tardis_l1_screen.py`
- Deterministic tests: `tests/test_deribit_tardis_l1.py`
- Machine-readable results: `deribit_tardis_l1_feasibility_screen.json`
- Verified Tardis sample manifest (ignored by Git): `pit_research_exports/tardis_deribit_first_of_month/tardis_sample_manifest.json` (`3` saved 2 MB L1 snapshots + `2026-01-01` live probe)
