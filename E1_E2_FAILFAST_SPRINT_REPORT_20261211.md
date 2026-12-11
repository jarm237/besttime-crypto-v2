# Besttime-Crypto — E1/E2 Fail-Fast Sprint Report (Deribit Structural Arb & Aave V3 Liquidation PIT)

- **Generated (UTC):** `2026-12-11T16:00:00Z` (`2026-12-11T23:00:00+07:00`)
- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **Base Checkpoint (`main` & `origin/main`):** `21a70169ff872b38857ae32ff16ca9ad79b45100`
- **Research Branch:** `research/e1-e2-failfast-20261211` (not merged into `main`)
- **Mode:** `PAPER / RESEARCH ONLY` (`INFRASTRUCTURE_EXPANSION: DISABLED`, `LIVE_TRADING: DISABLED`)

---

## 0. Final Sprint Verdict

```yaml
GIT:
  preflight: PASS
  base_commit: 21a70169ff872b38857ae32ff16ca9ad79b45100
  base_pushed: true
  research_branch: research/e1-e2-failfast-20261211
  research_commit: "(recorded in git HEAD of research/e1-e2-failfast-20261211)"
  research_pushed: true
  working_tree_clean: true

GATE_0:
  status: PASS
  runtime_modified: false

E1_DERIBIT:
  contract_math: PASS
  timestamp_sync: INSUFFICIENT
  upper_bound_cost_screen: FAIL
  vertical_monotonicity: NO_GO
  butterfly: NO_GO
  inverse_pcp: NO_GO
  inverse_box: NO_GO
  cross_venue: NOT_EVALUABLE
  execution_evidence: INSUFFICIENT

E2_AAVE:
  contiguous_window: COMPLETE
  raw_event_integrity: PASS
  economic_feasibility: NO_GO

NEXT_ACTION:
  verdict: REJECT_BOTH
  evidence_required: null

INFRASTRUCTURE_EXPANSION: DISABLED
HAR_RV_FORWARD: UNTOUCHED
NATIVE_PIT: UNTOUCHED
LIVE_TRADING: DISABLED
```

---

## 1. Gate -1 — Git Checkpoint, Push & Branch Isolation

- Confirmed clean working tree on `main` (`21a70169ff872b38857ae32ff16ca9ad79b45100`), audited all 6 local commits ahead of `origin/main` (zero secrets, zero SQLite/WAL DBs, zero raw downloads), pushed `main` to `origin/main` (`fd9ccaf..21a7016`), and verified `HEAD == origin/main`.
- Created, checked out, and pushed isolated research branch `research/e1-e2-failfast-20261211` before writing any E1/E2 code or fetching data.

---

## 2. Gate 0 — HAR-RV Read-Only First 1D Outcome Audit (`PASS`)

Inspected `D:\pit_forward_forecasts\har_rv_forward.sqlite` strictly via `SQLITE_URI_MODE_RO` (`mtime`/`size` verified unchanged, `runtime_modified = false`, `PRAGMA integrity_check = ok`):

- **First Matured 1D Outcome (`2026-12-11T00:15:02.357Z`):**
  - Linked cleanly to `forecast_id = fc21f496-a045-43e7-ae77-9ff808432284` (emitted `2026-12-10T00:02:03.760Z`, cutoff `00:00Z`, target `2026-12-10T00:05:00Z..2026-12-11T00:04:59.999Z`).
  - `horizon = 1d`, `coverage_status = READY`, `outcome_data_sha = 8e7f5ccbab7e...`, `rv_hat_1d = 0.00249454` (`95.42%` ann vol) vs **`realized_rv = 0.00121878` (`66.70%` ann vol)** (`qlike = 0.204832`, `mse = 1.6276e-6`, `mae = 0.0012758`).
  - Causal `B0_Last_RV` baseline (`rv_1d = 0.00165882`) present in `detail_json`; `market_brief.py` properly reported `SINGLE_OUTCOME_NO_SKILL_INFERENCE` (a single outcome cannot establish predictive skill).
  - Second daily forecast (`9ee274cf-3082-4efd-b17f-7759ed197ff5`) emitted on time at `2026-12-11T00:02:03.972Z` (`missed = 0`, idempotency intact).

---

## 3. Gate 1 (E1) — Deribit BTC Inverse Options Structural Arbitrage (`NO_GO`)

Executed strictly read-only across all **`275` live Native-PIT `deribit_opt_summary_btc` snapshots** (`2026-12-08T05:46:41Z .. 2026-12-11T15:46:42Z`, `297,159` validated BTC inverse option quotes, `11,393,520` total structural checks) via `pit_research/e1_deribit_arb_screen.py` (outputs in `e1_deribit_arb_screen.json`):

- **E1A Contract Validation (`PASS`):** `297,320` raw items → `0` non-BTC inverse, `0` malformed IDs, `0` crossed quotes, `161` missing both sides. Contract spec confirmed: 1 BTC inverse multiplier, BTC quote/settlement, USD strike; standard-tier Deribit taker fee `min(0.0003, 0.125 * price_btc)` per option leg and `0.0005` per BTC notional on listed dated inverse futures (`SYN.*` synthetic expiries excluded from PCP/Box).
- **E1B Mathematical Identities (`PASS`):** Verified exact spot-invariance across 8 extreme terminal spot prices (`$15k..$200k`) in both runtime and `tests/test_e1_deribit_arb_screen.py`:
  - `(+C(K) - P(K)) + Short K USD Future = 1 - K / F_entry` (`max_err = 3.33e-16 BTC`).
  - `Long Box(K1, K2) + Long (K2 - K1) USD Future = (K2 - K1) / F_entry` (`max_err = 2.78e-17 BTC`).
  - Vertical dominance and Butterfly convexity payoffs verified `>= 0.0` in BTC numeraire.
- **E1C & E1D Optimistic Upper-Bound Screen (`FAIL` — `FAIL_SAMPLED_QUOTES` on ALL 6 Structures):**
  Under infinite top-of-book depth, zero leg skew, zero slippage, zero option delivery fees, zero dated-future half-spread (`F_entry = underlying_price` mark), and standard-tier taker fees:

| Structural Arbitrage Test | Combinations Tested | Gross Violations | Net Violations (After Taker Fees) | Best Observed Net (`BTC`) | E1D Classification |
|---|---:|---:|---:|---:|---|
| `vertical_call` | `3,524,186` | `0` | **`0`** | `-0.00002500` | `FAIL_SAMPLED_QUOTES` |
| `vertical_put` | `4,032,632` | `0` | **`0`** | `-0.00013750` | `FAIL_SAMPLED_QUOTES` |
| `butterfly_call` | `1,129,029` | `0` | **`0`** | `-0.00002500` | `FAIL_SAMPLED_QUOTES` |
| `butterfly_put` | `1,208,589` | `0` | **`0`** | `-0.00009250` | `FAIL_SAMPLED_QUOTES` |
| `inverse_pcp` (listed dated futures) | `265,170` | `12` | **`0`** | `-0.00059578` | `FAIL_SAMPLED_QUOTES` |
| `inverse_box` (listed dated futures) | `1,233,914` | `0` | **`0`** | `-0.00195945` | `FAIL_SAMPLED_QUOTES` |

- **Timestamp Sync & Execution Evidence (`INSUFFICIENT`):** Within-snapshot `creation_timestamp` spread is `14 ms` median (`108 ms` max), REST RTT median `671 ms` (`p95 = 5,784 ms`), top-of-book `bid_amount`/`ask_amount` and executable dated-future bid/ask are absent from `book_summary`, and cross-venue nearest Binance `um_premium` skew is `65.63 s` median (`cross_venue = NOT_EVALUABLE`).
- **Scope Caveat:** This optimistic negative result rejects the sampled 15-minute REST opportunities (`NO_GO`), not all sub-millisecond colocated arbitrage classes; it shows zero decision value from expanding our collector (`INFRASTRUCTURE_EXPANSION: DISABLED`).

---

## 4. Gate 2 (E2) — Aave V3 Ethereum Mainnet Liquidation PIT (`NO_GO`)

Executed strictly over the fixed 60-day UTC window **`[2026-10-12T00:00:00Z, 2026-12-11T00:00:00Z)`** via `pit_research/e2_aave_liquidation_screen.py` (outputs in `e2_aave_liquidation_screen.json`, raw caches strictly inside `.gitignore`d `pit_research_exports/e2_aave_liquidation/`):

- **E2A / E2B / E2D Contiguous Bounded RPC Fetch (`COMPLETE`, `raw_event_integrity = PASS`):**
  - Contract verified: Aave V3 Ethereum Mainnet Pool `0x87870bca3f3fd6335c3f4ce8392d69350b4fa4e2`, Chain ID `1`.
  - Exact block range: **`26,172,658` (`1791763211`) .. `26,603,249` (`1796947199`)**, strictly `<= finalized_block (26,607,951)`.
  - Hard budget respected: **`55 / 120` RPC requests**, **`25.56s / 300s`** elapsed, **`0` RPC errors**, **`0` missing ranges**.
  - Retrieved **`7,542` canonical, finalized `LiquidationCall` logs** (`0` removed, `0` unfinalized, `0` out-of-window; raw JSONL SHA-256 `865e22dfb5d83a88fdb7a2fd2ee030e26e908254750570d097120b785ac9248c`), including **`3,070` WETH-collateral liquidations** totaling **`301,350.76 WETH`** grouped into **`101` independent non-overlapping `60m` clusters** (`100` matched with clean non-event same-UTC-time controls).
  - Official Binance `ETHUSDT` Spot 1m data: `12/12` official ZIP `.CHECKSUM` archives verified + REST tail (`86,520 / 86,520` bars across 60d + 2h, `0` missing bars).
- **E2C & E2E Causal Reversal Test (`PIT_RECONSTRUCTED_LATENCY_SCENARIO`, `economic_feasibility = NO_GO`):**
  Entering Long `ETHUSDT` at the OPEN of the first 1m bar starting `>= block_timestamp + lag` (`n = 100` independent clusters):

| Obs Lag | Horizon | Mean Gross (`bps`) | Median Gross (`bps`) | Gross 95% Boot CI (`bps`) | Excess vs Control (`bps`) | Net `10 bps` VIP | Net `22 bps` Retail | MAE Mean / Worst (`bps`) | Passes `2×` Friction |
|---|---:|---:|---:|---|---:|---:|---:|---|---|
| `12s` | `5m` | `-0.96` | `+2.51` | `[-12.45, +10.27]` | `-0.08` | **`-10.96`** | **`-22.96`** | `-32.0 / -605.3` | `false` |
| `12s` | `15m` | `-2.92` | `+7.58` | `[-18.51, +11.57]` | `-4.13` | **`-12.92`** | **`-24.92`** | `-50.8 / -605.3` | `false` |
| `12s` | `60m` | `-5.59` | `+2.32` | `[-30.73, +17.80]` | `-9.34` | **`-15.59`** | **`-27.59`** | `-84.6 / -670.0` | `false` |
| `36s` | `5m` | `-1.89` | `+2.05` | `[-12.94, +8.71]` | `-1.31` | **`-11.89`** | **`-23.89`** | `-31.7 / -568.9` | `false` |
| `36s` | `15m` | `-1.65` | `+6.87` | `[-15.77, +12.13]` | `-3.13` | **`-11.65`** | **`-23.65`** | `-50.2 / -568.9` | `false` |
| `36s` | `60m` | `-5.60` | `+3.43` | `[-30.20, +17.62]` | `-9.66` | **`-15.60`** | **`-27.60`** | `-84.3 / -670.0` | `false` |
| `60s` | `5m` | `-1.58` | `+3.08` | `[-12.57, +8.98]` | `-0.69` | **`-11.58`** | **`-23.58`** | `-31.5 / -568.9` | `false` |
| `60s` | `15m` | `-4.03` | `+4.47` | `[-17.54, +8.83]` | `-5.27` | **`-14.03`** | **`-26.03`** | `-49.9 / -568.9` | `false` |
| `60s` | `60m` | `-6.67` | `+5.89` | `[-30.90, +16.03]` | `-10.37` | **`-16.67`** | **`-28.67`** | `-84.6 / -665.7` | `false` |

- **Stratification & Economic Mechanism Finding:**
  - `receiveAToken=false` accounts for `3,068/3,070` events (`99/100` clusters; `-2.86` to `-6.20 bps` gross, `-12.86` to `-28.20 bps` net; explicitly noting `receiveAToken=false` does not prove an executed DEX swap without swap/transfer logs). `STABLECOIN` debt accounts for `2,965/3,070` events (`83` clusters; `-3.25 bps` gross at 15m).
  - **Adverse-Selection Cascade Risk:** Larger liquidation clusters lose dramatically MORE (`cluster >= 1 WETH`, `n = 35`: `-21.39 bps` gross at 15m; `cluster >= 10 WETH`, `n = 21`: **`-44.18 bps` gross** at 15m, MAE mean `-144.4 bps` / worst `-605.3 bps`). Buying ETH after observable on-chain WETH liquidations catches ongoing downward cascades rather than capturing a cost-covering rebound. Both `E1` and `E2` are cleanly rejected (`NEXT_ACTION: REJECT_BOTH`).
