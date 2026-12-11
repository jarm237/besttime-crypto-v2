# Besttime-Crypto — E2-C Causal Liquidation Continuation Final Falsification Report

- **Generated (UTC):** `2026-12-11T17:06:00Z` (`2026-12-12T00:06:00+07:00`)
- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **Preserved Base Checkpoint:** `2b1fc19393ca76dabbb9bc5c145b535ef51b4cbd` (`research/e1-e2-failfast-20261211`)
- **Research Branch:** `research/e2c-causal-continuation-20261211` (pushed to `origin`, not merged into `main`)
- **Mode:** `PAPER / RESEARCH ONLY` (`EXECUTION_PROXY_ONLY`, `INFRASTRUCTURE_EXPANSION: DISABLED`, `LIVE_TRADING: DISABLED`)

---

## 0. Final Decision

```yaml
GIT:
  branch: research/e2c-causal-continuation-20261211
  base_checkpoint_preserved: true
  research_commit: "(recorded in git HEAD of research/e2c-causal-continuation-20261211)"
  pushed: true
  worktree_clean: true

CAUSAL_DEV:
  original_cluster_count: 22
  causal_trigger_count: 27
  retrospective_lookahead_detected: true
  original_gross_bps: -44.18
  causal_gross_bps: 26.25
  causal_net_22bps: 4.25
  control_adjusted_net_bps: 5.40
  verdict: PASS

HOLDOUT:
  evaluated: true
  window: "2026-08-13/2026-10-12"
  independent_triggers: 9
  mean_net_bps: -55.85
  median_net_bps: -20.88
  drop_top_2_net_bps: -91.46
  net_excess_vs_control_bps: -29.71
  mae_p95_bps: 339.15
  verdict: INCONCLUSIVE_LOW_SAMPLE

FINAL:
  e2c: CLOSED_INCONCLUSIVE
  promotion: DISABLED
  next_experiment: null

HAR_RV_FORWARD: UNTOUCHED
NATIVE_PIT: UNTOUCHED
INFRASTRUCTURE_EXPANSION: DISABLED
LIVE_TRADING: DISABLED
```

*(Sign convention note: `original_gross_bps = -44.18` is the original E2 Long ETH 15m return on `cluster_weth_ge_10` — equivalent to `+44.18 bps` Short; all reconstructed `CAUSAL_DEV` and `HOLDOUT` returns are reported in **SHORT ETH** PnL bps.)*

---

## 1. Gate 0 — Original E2 Retrospective Cluster Leakage Audit

Read-only audit of `pit_research/e2_aave_liquidation_screen.py` (`cluster_weth_events`) and cached DEV logs (`aave_v3_liquidation_calls_raw.jsonl`, untouched):

- **Look-Ahead Confirmed (`retrospective_lookahead_detected = true`):** Original E2 grouped WETH liquidations by a `60m` inter-event gap (yielding cluster spans up to `32,268s` / `8.96h`), summed **all future events** into `total_weth_liquidated`, and anchored entry at `start_ts` (the cluster's **first** event).
- Out of `101` total DEV clusters (`22` with `total_weth_liquidated >= 10`, `21` matched with controls in original E2), **`15/22` (`68.2%`) had `first_event < 10 WETH`** and **`13/22` (`59.1%`) had `first_block_sum < 10 WETH`**.
- Time elapsed between the anchored first event and actual `10 WETH` crossing ranged from `0s` to **`7,008s` (`116.8m`)** (median `72s`; e.g., the two largest crash clusters `cl#88` and `cl#92` started with `0.74` and `0.87 WETH` and crossed `10 WETH` `21.0m` and `37.0m` later). Thus, `-44.18 bps` included substantial pre-threshold crash returns.

---

## 2. Gate 1 & Gate 2 — Causal Threshold-Crossing Trigger & DEV Reconstruction

Implemented in `pit_research/e2c_causal_continuation.py` (verified by 4 deterministic unit tests in `tests/test_e2c_causal_continuation.py` covering block atomicity, same-block crossing log identification, `60m` cooldown, `< 10 WETH` re-arming, unfinalized log rejection, upward SHORT MAE, and causal 1m bar alignment):

- **Locked Contract:** Finalized Aave V3 WETH `LiquidationCall` logs, `W = 60m` rolling window, block-atomic crossing `prev_rolling < 10` → `curr_rolling >= 10`, `60m` cooldown, re-arm only after `< 10 WETH`, primary lag `60s` (`36s`/`12s` secondary), primary horizon `15m` (`5m`/`60m` secondary), `22 bps` RT friction (`10 bps` diagnostic), `EXECUTION_PROXY_ONLY` (`ETHUSDT` Spot 1m OHLC), `PIT_RECONSTRUCTED_LATENCY_SCENARIO`, matched to `K = 5` non-event controls strictly on pre-event `15m` return, `60m` return, `60m` realized vol, and UTC time-of-day (`±2h` liquidation exclusion).
- **DEV Results (`[2026-10-12T00:00:00Z, 2026-12-11T00:00:00Z)`, `n = 27` causal triggers, primary `60s` lag / `15m` SHORT):**
  - Gross Short mean: **`+26.25 bps`** (median `-5.05 bps`, 95% CI `[-18.09, +77.61]`; ~40% lower than the leaky `+44.18 bps` retrospective headline).
  - Net Short (`22 bps` RT): **`+4.25 bps`** (`10 bps` diagnostic: `+16.25 bps`), median net **`-27.05 bps`**, win rate `37.0%` net (`48.1%` gross).
  - Pre-event matched control excess: **`+27.40 bps`** (`control_adjusted_net_22bps = +5.40 bps`).
  - Fragility already evident in DEV: `drop_top_2_net_22bps = -22.54 bps` (top 2 winners contributed `+678.27 bps` out of `+114.87 bps` total; `7/8` calendar weeks were negative); `mae_up_p95 = 225.19 bps` (worst `247.90 bps`).
  - **DEV Stop Rule:** Because `mean_net_22bps (+4.25) > 0` AND `net_excess_vs_control_bps (+27.40) > 0`, Gate 2 strictly returned `PASS`, authorizing a single locked Holdout run.

---

## 3. Gate 3 & Gate 4 — Single-Shot Locked Holdout (`[2026-08-13, 2026-10-12)`)

- **Data Provenance (`COMPLETE`, zero gaps):** Bounded RPC fetch (`55/120` requests, `16.93s`, `0` errors) across exact finalized blocks `25,742,068..26,172,657` (`404` total Aave V3 `LiquidationCall` logs, raw JSONL SHA-256 `168f14444c98...`), paired with `3/3` checksum-verified monthly Binance `ETHUSDT` Spot 1m ZIPs (`2026-08/09/10`, `86,580/86,580` bars, `0` missing).
- **Minimum Sample Gate (`INCONCLUSIVE_LOW_SAMPLE`):** Exactly **`9` independent causal triggers** occurred (`< 10` locked `min_independent_triggers`). Per Gate 3.1, threshold, cooldown, and window were NOT altered.
- **Observed Primary Holdout Metrics (`lag 60s`, `15m` SHORT, `22 bps` RT, `n = 9`, `EXECUTION_PROXY_ONLY`):**
  - Mean Gross / Net `22 bps` / Net `10 bps`: **`-33.85 bps` / `-55.85 bps` / `-43.85 bps`** (`95% CI [-136.54, +13.36]`).
  - Median Gross / Net `22 bps`: `+1.12 bps` / **`-20.88 bps`**; Win rate: `55.6%` gross / **`11.1%` net** (`1/9` profitable net of `22 bps`).
  - Pre-event matched control excess: **`-29.71 bps`** (`control_adjusted_net_22bps = -51.71 bps`).
  - Drop-top-2 Net `22 bps`: **`-91.46 bps`** (top 2 winners sum `+137.57 bps` vs total `-502.65 bps`).
  - Tail Risk (violated locked `150 bps` MAE / `-200 bps` max-loss budget): `largest_loss_net_22bps = -327.58 bps`, `p95_loss = -327.58 bps`, `mae_up_p95 = 339.15 bps` (from 1m bar highs; intrabar tick spikes may be worse).
  - Calendar Weeks (`5/6` negative): `W33 -18.50`, `W34 -327.58`, `W35 -106.80` (`n=2`), `W36 -10.30`, `W37 -20.88`, `W41 +29.40` (`n=3`).
  - Sensitivity across ALL 9 `(lag 12s/36s/60s × horizon 5m/15m/60m)` cells: **every cell was negative gross (`-5.85` to `-67.76 bps`) and deeply negative net (`-27.85` to `-89.76 bps`)**.
- **Gate 4 Closure:** Closed as **`CLOSED_INCONCLUSIVE`** (`INCONCLUSIVE_LOW_SAMPLE`, `promotion: DISABLED`, `next_experiment: null`) — respecting the `n < 10` pre-registered sample threshold without claiming formal statistical falsification, while recording that all observed holdout cells failed every economic and tail-risk criterion.
