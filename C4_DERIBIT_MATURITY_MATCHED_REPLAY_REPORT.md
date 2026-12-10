# C4 Deribit Maturity-Matched Economic Replay Report

- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **Git Baseline Commit (`HEAD`):** `fd9ccaf8ad61b057ed04fd81a600035c1ef7428d` *(working-tree code hashes tracked in `BUILD_MANIFEST_SHA256.txt`, `51/51` MATCH)*
- **Machine-Readable Artifacts:** `c4_deribit_maturity_matched_replay.json` (`manifest_sha256=9c29afb533ee989b9aba87c6b54a354db7ea37fb163855e666ac7eac3312c34e`), `pit_research_exports/c4_deribit_maturity_replay/deribit_availability_matrix_2024_12_2026_11.json`
- **Replay Span:** `2024-12-01 .. 2026-11-30` (`730` calendar days; `DEV_MM = 2024-12-01..2025-11-27` -> `3d` embargo -> `EVAL_MM = 2025-12-01..2026-11-30`; explicitly labeled `DIAGNOSTIC_QUASI_OOS`)

---

## 1. Required Verdict

```yaml
C4_SHADOW_ACTIVATION: BLOCKED
MATURITY_MATCHED_REPLAY: COMPLETED
SIGNAL_VALIDITY: PASS
ECONOMIC_EDGE: FAIL
EXECUTION_EVIDENCE: PROXY_ONLY
PROMOTION: REJECT
LIVE_TRADING: DISABLED
```

**Executive Conclusion:** Replacing the invalid 30D-DVOL proxy with **165,356 actual short-DTE Deribit BTC option trades** and **800 official `08:00 UTC` delivery settlements** decisively **falsifies** `P2_C4_SHORT_ABOVE_DEV_MEDIAN` as an executable short-DTE option-selling strategy. While `C4_WLS_QLIKE_HAR` genuinely ranks 1D realized-vs-implied volatility (`Spearman +0.446` in `EVAL_MM`, `+0.498` strict pre-`00:05Z`, `>2×` EWMA) and lifts frictionless `0 bps` mark-to-model returns from `-10.51%` (`P0`) to `+7.52%` (`+11.94 bps/trade`, `SR +1.284`), that gross edge (`+12..21 bps/trade`) is **2×–3× smaller** than realistic Deribit execution friction (`~39–43 bps/trade` across spread, option/delivery fees, and hourly perpetual delta-hedging). Every single policy loses money net of costs across both tenors, both years (`2025`, `2026`), both volatility regimes, and liquidity `>= 1.0 BTC`. **Hypothesis rejected promptly.**

---

## 2. Priority 0 — C4 Shadow Activation Status (`BLOCKED` Pending Password Handoff)

- Verified current Windows Task Scheduler principals:
  - `BesttimeHarRvForwardDaily` / `BesttimeHarRvOutcomesDaily` (Frozen B2): `User=BesttimePitCollector`, `LogonType=Password`, `RunLevel=Limited` — **untouched**, `1` row emitted (`2026-12-10`), `PRAGMA integrity_check=ok`.
  - `BesttimeHarRvC4ShadowDaily` / `BesttimeHarRvC4ShadowOutcomesDaily` (C4 Shadow): `State=Ready`, **`User=admin`, `LogonType=Interactive`**, `RunLevel=Limited`, ledger `0` rows (`ok`), zero retroactive backfill.
  - Native-PIT Collector (`D:\pit_forward_evidence\btc_native_pit_v1`): **untouched**, `worker.lock=active`, `11/11` streams running.
- **Exact One-Time Action Required** (agent does not hold the `BesttimePitCollector` Windows password; never stored/printed):
  ```powershell
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "D:\pit_forward_forecasts_c4_shadow\scripts\configure_c4_shadow_tasks_password.ps1"
  ```

---

## 3. Priority 1 — Historical Trade Availability Matrix (`2024-12-01 .. 2026-11-30`)

- **Sources (`PIT_RECONSTRUCTED`, `EXECUTION_EVIDENCE=PROXY_ONLY`, `0` fetch errors, `0` synthetic trades):**
  - `history.deribit.com` (`[D-1 23:05Z .. D 01:05Z]` ascending pagination): **`165,356` short-DTE trades** across `730` calendar days (`bundle_sha256=f913e734...`). Retention starts `2024-12-01` (`2024-09..2024-11-15` returned `0`).
  - `get_delivery_prices` (`btc_usd`): **`800` official daily `08:00 UTC` delivery prices** (`2024-10-01..2026-12-09`, `sha256=112f21af...`).
  - Verified Binance Vision `um_kline_5m` (`2020-01..2026-11`): `727,488` bars, `0` missing, used for causal 5m intraday delta-hedging & margin checks.

| Tenor Bucket (Deribit `08:00Z` Expiry) | Calendar Days | Eligible Synced ATM Call+Put Days | Missing Days (Reason) | Strict Pre-`00:05Z` IV Days | Days `min(qty) >= 1 BTC` | Median Tenor | Median Leg Gap | Median Min Qty |
|---|---:|---:|---|---:|---:|---:|---:|---:|
| **`TENOR_1D`** (`D+1 08:00Z`, DTE `0.90..1.55d`) | `730` | **`464` (`63.56%`)** | `266` (`no_synced_atm_call_put_0005_0105`) | `332` | `38` (`8.2%`) | `1.314d` | `253.8s` | `0.10 BTC` |
| **`TENOR_2_3D`** (`D+2..3 08:00Z`, DTE `1.90..3.55d`) | `730` | **`377` (`51.64%`)** | `353` (`352` no synced pair; `1` 5m path) | `220` | `26` (`6.9%`) | `2.318d` | `300.9s` | `0.10 BTC` |

---

## 4. Priorities 2 & 3 — Causal Alignment, Term-Structure Reality & Split Discipline

- **Strict Causal Chain:** Feature cutoff `D 00:00:00Z` → forecast available `D 00:05:00Z` → earliest causal entry `>= D 00:05:00Z` (matched Call+Put sharing exact listed expiry & strike within `<= 2.5%` moneyness and `<= 30m` leg sync, zero fill across strikes/expiries; strict pre-`00:05Z` `[23:05Z..00:05Z)` IV tested separately). C4 variance forecast linearly blended (`1D`/`3D`) to exact `remaining_tenor_days`.
- **Why the 30D-DVOL Proxy Was Invalid (Empirical Proof):**
  - Across `464` eligible `TENOR_1D` days, mean **actual `1D` ATM IV = `39.48%`** vs mean **30D DVOL = `49.02%`** (`-9.54` vol pts contango discount!) and mean **realized vol = `41.98%`**, making mean actual 1D VRP **negative (`-2.50` vol pts; `-3.34` in `EVAL_MM`)**!
  - Across `377` eligible `TENOR_2_3D` days, mean actual IV = `41.85%` vs realized vol = `43.18%` (`-1.33` vol pts).
  - Consequently, the old DVOL-calibrated `+7.992` vol pt threshold triggered on only **`5.4%`** of `TENOR_1D` slots (`15/279` full, `6/125` `EVAL_MM`) and **`1.2%`** of `TENOR_2_3D` slots (`2/166`).
- **Threshold Calibration Without Leakage:** `DEV_MM` (`2024-12-01..2025-11-27`, `3d` embargo) locked `c4_dev_median = -10.061` vol pts (`TENOR_1D`) / `-10.547` (`TENOR_2_3D`) and `ewma_dev_median = -4.288` / `-3.621`. All `EVAL_MM` (`2025-12-01..2026-11-30`) results remain labeled **`DIAGNOSTIC_QUASI_OOS`** (sensitivity excluding the 17 discovery-inspected dates verified identical conclusions).

---

## 5. Priorities 4 & 5 — Realistic Inverse-Option Accounting & Controlled Comparison

**Accounting Rules (USD-Reconciled on `25%` Initial Collateral / `4×` Notional Cap, Strictly Non-Overlapping Slots):**
- Exact inverse BTC option payoff `|S_deliv - K| / S_deliv` settled at official `08:00Z` `S_deliv` (`USD liability = |S_deliv - K|`), conservative entry `min(trade_price, mark_price)` per leg (Base/Stressed), official Deribit trading fee `min(3 bps, 12.5% prem)`/leg, delivery fee `min(1.5 bps, 12.5% intrinsic)` on ITM leg only, hourly perp delta-hedging on actual 5m bars (`5 bps` base / `7 bps` stressed + `1–2 bps/d` funding), and **5-minute intraday Deribit maintenance-margin tracking (`max(7.5% - OTM, 5%) + mark`)**.

### 5.1 `TENOR_1D` (`EVAL_MM`: `2025-12-01..2026-11-27`, `125` Non-Overlapping Slots)

| Tier & Policy | Trades (`Cov%`) | Gross Notional | Net Notional | Mean bps/Slot (`CI95`) | Mean bps/Trade (`WR%`) | Comp. CAGR (`25%` Cap) | Sharpe | MaxDD (Cap) | Intraday Liq / Peak MM |
|---|---:|---:|---:|---|---:|---:|---:|---:|---|
| **Mark `0 bps` (Theoretical):** `P0_ALWAYS_SHORT` | `125` (`100%`) | `-10.51%` | `-10.51%` | `-8.41` (`[-23.8, +5.4]`) | `-8.41` (`56.0%`) | `-39.47%` | `-1.107` | `46.8%` | `1` / `24.0%` |
| **Mark `0 bps`:** `P2_MM_C4_GT_DEV_MEDIAN` | `63` (`50.4%`) | **`+7.52%`** | **`+7.52%`** | `+6.02` (`[-3.5, +14.1]`) | **`+11.94`** (`71.4%`) | `+31.69%` | **`+1.284`** | `11.4%` | `0` / `15.0%` |
| **Mark `0 bps`:** `P2_STRICT_PRE0005` | `34` (`27.2%`) | **`+7.10%`** | **`+7.10%`** | `+5.68` (`[-0.7, +11.7]`) | **`+20.89`** (`79.4%`) | `+31.34%` | **`+1.715`** | `10.2%` | `0` / `13.4%` |
| **Mark `0 bps`:** `P4_EWMA_GT_DEV_MEDIAN` | `66` (`52.8%`) | `+2.57%` | `+2.57%` | `+2.06` (`[-7.7, +11.2]`) | `+3.90` (`65.2%`) | `+6.55%` | `+0.371` | `23.9%` | `1` / `24.0%` |
| **Conservative Base (`10 bps` spr + fees + `5 bps` hdg):** `P0` | `125` (`100%`) | `-13.75%` | **`-62.38%`** | `-49.91` (`[-66.0, -35.6]`) | `-49.91` (`20.8%`) | `-92.78%` | **`-6.453`** | `92.6%` | `1` / `24.0%` |
| **Base:** `P2_ORIG_799_DIAG` | `6` (`4.8%`) | `+1.40%` | **`-0.65%`** | `-0.52` (`[-5.0, +3.8]`) | `-10.87` (`50.0%`) | `-3.22%` | `-0.233` | `12.2%` | `0` / `13.5%` |
| **Base:** `P2_MM_C4_GT_0` | `14` (`11.2%`) | `+1.33%` | **`-4.00%`** | `-3.20` (`[-10.1, +2.9]`) | `-28.56` (`42.9%`) | `-16.22%` | `-0.939` | `23.9%` | `0` / `13.5%` |
| **Base:** `P2_MM_C4_GT_DEV_MEDIAN` | `63` (`50.4%`) | `+6.06%` | **`-18.23%`** | `-14.58` (`[-24.3, -6.6]`) | **`-28.93`** (`30.2%`) | `-53.79%` | **`-2.929`** | `53.4%` | `0` / `15.0%` |
| **Base:** `P2_STRICT_PRE0005` | `34` (`27.2%`) | `+6.09%` | **`-6.99%`** | `-5.59` (`[-12.2, -0.1]`) | **`-20.56`** (`32.4%`) | `-25.74%` | **`-1.669`** | `27.4%` | `0` / `13.4%` |
| **Base:** `P4_EWMA_GT_DEV_MEDIAN` | `66` (`52.8%`) | `+0.93%` | **`-23.96%`** | `-19.17` (`[-28.5, -10.0]`) | `-36.30` (`25.8%`) | `-63.86%` | **`-3.292`** | `64.5%` | `1` / `24.0%` |
| **Stressed P90 (`20 bps` spr + `7 bps` hdg):** `P2_MM_C4_GT_DEV_MEDIAN` | `63` (`50.4%`) | `+6.06%` | **`-29.97%`** | `-23.98` (`[-33.8, -15.7]`) | `-47.57` (`17.5%`) | `-71.49%` | **`-4.506`** | `71.1%` | `0` / `15.0%` |

- **Sub-Period, Regime, Discovery-Clean & Liquidity Sensitivities (Base, `TENOR_1D`):**
  - Excluding discovery-inspected dates (`123` slots): `P2_MM_C4_GT_DEV_MEDIAN` **`-19.35%`** (`SR=-3.119`); `P2_STRICT_PRE0005` **`-8.12%`** (`SR=-1.931`).
  - Liquidity `>= 1.0 BTC/leg`: only `9/125` trades for `P2_MM_C4_GT_DEV_MEDIAN` (**`-1.91%`**, `SR=-1.388`), `1/125` for `P2_ORIG_799_DIAG` (`-0.55%`).
  - By Year: `2025` `P2_MM_C4_GT_DEV_MEDIAN` **`-25.25%`** (`SR=-3.70`); `2026` **`-12.09%`** (`SR=-2.43`).
  - By Vol Regime (`EVAL_MM`): High-Vol **`-8.36%`** (`SR=-2.01`); Low-Vol **`-11.30%`** (`SR=-2.43`).
- **`TENOR_2_3D` Summary (`EVAL_MM`, `69` non-overlapping slots):** Even at `0 bps` mark-to-model, `P2_MM_C4_GT_DEV_MEDIAN` yields only `+1.82%` (`SR=+0.367`, `1` intraday liquidation at `PeakMM=26.7%`). Under Conservative Base, **every policy is deeply negative**: `P0` `-30.49%` (`SR=-4.108`), `P2_MM_C4_GT_DEV_MEDIAN` **`-14.36%`** (`SR=-2.672`, `1` liquidation), `P4_EWMA` `-21.15%` (`SR=-3.064`).

---

## 6. Root Cause of Rejection & Next Executable Research Direction

- **Why the Economic Hypothesis Failed:** Short-dated (`1D–3D`) Deribit ATM straddles have tiny nominal premium (`~1.8%–2.9%` of spot) and near-zero/negative average VRP (`-2.5` vol pts on 1D). Even though C4's variance forecast genuinely separates rich vs cheap 1D IV (`+12..21 bps/trade` gross mark-to-model lift over `P0`'s `-8.4 bps`), paying taker spread (`10 bps`), Deribit option/delivery fees (`~7 bps`), and hourly perpetual delta-hedging (`~20 bps`) costs **`~39–43 bps/trade`** — mathematically destroying the gross edge.
- **Next Smallest Independent Experiment (If Pursuing Volatility Economics Further):**
  1. **Do NOT trade short-DTE (`1D–3D`) taker straddles.** The fee + spread-to-vega ratio on 1D–3D options (`~40 bps` per `1.3d` cycle) makes active short-dated volatility trading structurally uneconomic for a taker.
  2. Test **longer-tenor (`14D–30D` expiry) calendar / weekly passive maker or lower-turnover volatility risk-budgeting / options pricing applications** where `~40 bps` fixed execution friction is amortized over `14–30` days (`~1.5–3 bps/day` instead of `~30 bps/day`), using the `PIT_VERIFIED` live option chain already accumulating in `D:\pit_forward_evidence\btc_native_pit_v1`.
  3. Complete the one-time `configure_c4_shadow_tasks_password.ps1` handoff if you wish to keep C4 Shadow tracking prospective **predictive QLIKE** alongside Frozen B2 (strictly research-only, `LIVE_TRADING=DISABLED`).
