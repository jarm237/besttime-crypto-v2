# C4 Economic Research — Fail-Fast 14D–30D Feasibility & Non-Trading Risk Screen

- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **Git Baseline Commit (`HEAD`):** `fd9ccaf8ad61b057ed04fd81a600035c1ef7428d` *(working-tree code verified in `BUILD_MANIFEST_SHA256.txt`, `53/53` MATCH)*
- **Machine-Readable Artifacts:** `c4_fail_fast_14d_30d_and_risk_screen.json`, `pit_research_exports/c4_fail_fast_screen/long_tenor_chain_probe.json`
- **Evaluation Provenance:** `DIAGNOSTIC_QUASI_OOS` (`PIT_RECONSTRUCTED` historical archives + `PIT_VERIFIED` live Deribit chain spreads; `0` large new downloads)

---

## 1. Required Output Verdicts

```yaml
C4_SHADOW:
  status: BLOCKED
  actual_forward_rows: 0

SHORT_DTE_P2:
  verdict: REJECTED
  reopen_only_on_materially_new_evidence: true

LONG_TENOR_14D:
  feasibility: FAIL

LONG_TENOR_30D:
  feasibility: FAIL

NON_TRADING_RISK_APPLICATION:
  predictive_utility: INCONCLUSIVE
  economic_utility: FAIL

NEXT_ACTION:
  type: REJECT
  reason: >
    C4_WLS_QLIKE_HAR delivers 1D statistical QLIKE improvement but fails every
    economic branch tested: naive spot vol-targeting, maturity-matched 1D-3D
    Deribit short straddles, 14D-30D long-tenor options (dominated by market
    30D DVOL at p<0.0003 with 48-68 bps cycle friction and 30D calendar gaps),
    low-turnover volatility circuit breakers (Sharpe -0.190 vs matched B&H,
    CI95 strictly negative), and VaR/ES capital efficiency vs simple EWMA.
    Close the C4 price-only RV economic branch and pivot to a genuinely
    different candidate family.

LIVE_TRADING: DISABLED
```

---

## 2. Section A — Operational Loose Ends & CI Unit Verification

1. **C4 Shadow Task Status (`BLOCKED_CREDENTIAL_HANDOFF`):**
   - `BesttimeHarRvC4ShadowDaily` and `BesttimeHarRvC4ShadowOutcomesDaily` remain registered as `State=Ready`, `User=admin`, `LogonType=Interactive`, `RunLevel=Limited`, `NextRun=2026-12-11 07:02:15 / 07:16:00+07:00`; isolated ledger `har_rv_c4_shadow.sqlite` has **`actual_forward_rows = 0`** (`PRAGMA integrity_check = ok`).
   - Because this session does not possess the `BesttimePitCollector` password, non-interactive `TASK_LOGON_PASSWORD` handoff remains `BLOCKED_CREDENTIAL_HANDOFF`. Exact one-time local action (only if retaining C4 Shadow strictly for passive predictive QLIKE tracking):
     ```powershell
     powershell.exe -NoProfile -ExecutionPolicy Bypass -File "D:\pit_forward_forecasts_c4_shadow\scripts\configure_c4_shadow_tasks_password.ps1"
     ```
2. **CI Unit Verification (`c4_deribit_maturity_matched_replay.json` & Report §5.1):**
   - Verified without rerunning historical evaluation: all `mean_net_bps_per_slot_ci95` intervals in `c4_deribit_maturity_matched_replay.json` and the table in `C4_DERIBIT_MATURITY_MATCHED_REPLAY_REPORT.md` §5.1 are in **bps of underlying notional per non-overlapping slot** (`mean_slot_inside_ci95 = true` on `8/8` checked rows; `mean_bps_per_slot * n_slots / 100` reconciles to `net_cum_notional_pct` within `<= 0.0075%`).
   - **Disclosed prose clarification:** The previous chat summary juxtaposed `mean_bps_per_active_trade` (`-28.93 bps/trade`) next to the **per-slot** CI (`[-24.3, -6.6]` bps/slot around `-14.58 bps/slot`). Both numbers are accurate; the CI belongs strictly to `mean_bps_per_slot`.
3. **Untouched Infrastructure:** Frozen B2 (`1` row `2026-12-10`, `ok`, `BesttimePitCollector` `Password`), 11-stream Native-PIT collector (`worker.lock=true`, `2,055+` successes, `quick_check=ok`), and `LIVE_TRADING=DISABLED` remain untouched.

---

## 3. Section B — Fail-Fast 14D & 30D Long-Tenor Viability Table (`NO_GO` Before Building Any Backtest Engine)

Horizon-matched `C4_WLS_QLIKE_HAR` models were fitted strictly on purged `2020-02..2023-12` (`14D`: `n=1,416`; `30D`: `n=1,400`) and screened on `2024-01..2026-11` (`14D`: `n=1,051`; `30D`: `n=1,035`) against market-implied **`30D DVOL²`**, causal **`EWMA (0.94)`**, **`rv_30d`**, and naive `C4_1D`/`C4_3D` reuse, combined with live `PIT_VERIFIED` Deribit chain spreads and a 12-date `history.deribit.com` liquidity probe (`2025-01..2026-11`):

| Criterion | **14D Tenor (`10–20 DTE`)** | **30D Tenor (`20–45 DTE`)** |
|---|---|---|
| **Live `PIT_VERIFIED` Chain (`2026-12-08..10`)** | `1,436` ATM quotes (`25DEC26`, `15.1d`); med spread `10 bps` und./leg (`2.15%` mark), med OI `124.3 BTC` | **`0` ATM quotes** (calendar gap: `25DEC26` `15.1d` → `29JAN27` `50.1d`) |
| **12-Date Historical Trade Probe (`2h` window)** | `9/12` (`75%`) same-strike ATM pair; med qty **`0.20 BTC`**; med `|trade-mark|` `1.87 bps` | **`2/12` (`16.7%`)** same-strike ATM pair; med qty **`0.10 BTC`**; med DTE `20.3d` |
| **Historical L1/L2 Bid/Ask Quotes** | **Absent (`PROXY_ONLY`)** | **Absent (`PROXY_ONLY`)** |
| **Horizon-Matched `C4_H` QLIKE (`2024–2026`)** | `0.223560` *(worse than naive `C4_1D` `0.178804` & `EWMA` `0.196336`)* | `0.217447` *(worse than `C4_3D` `0.159777`, `EWMA` `0.168650`, `rv_30d` `0.192396`)* |
| **Market-Implied `30D DVOL²` QLIKE (`2024–2026`)** | **`0.132962`** | **`0.101852`** *(exact maturity match)* |
| **`C4_H` vs `DVOL²` `ΔQLIKE` (`CI95` / `DM_t` / `p`)** | **`+0.0906`** (`[+0.036, +0.135]` / `+3.63` / **`p=0.00028`** — **DVOL crushes C4**) | **`+0.1156`** (`[+0.053, +0.173]` / `+3.75` / **`p=0.00018`** — **DVOL >2× better**) |
| **Avg Straddle Prem / Vega per 1 Vol Pt** | `771.3 bps` / `15.74 bps/pt` | `1,112.1 bps` / `22.64 bps/pt` |
| **Conservative Cycle Cost (`spread + fees + 4h hedge + funding`)** | **`48.1 bps`** (`10.0 + 7.5 + 27.1 [5.42 BTC turn] + 3.5`) | **`68.4 bps`** (`15.0 + 7.5 + 38.4 [7.68 BTC turn] + 7.5`) |
| **Break-Even Vol-Point Edge Required** | **`3.05 vol pts`** (with negative predictive edge vs DVOL!) | **`3.02 vol pts`** (with massively negative predictive edge vs DVOL!) |
| **Worst Cycle Short Gross / Min Survival Collateral** | `-4.15%` / `>= 25%` notional | `-4.59%` / `>= 25%` notional |
| **Feasibility Verdict & Decision** | **`FAIL` (`NO_GO` — Reject before building backtest)** | **`FAIL` (`NO_GO` — Reject before building backtest)** |

- **Why Both Fail Fast:** Market-implied `30D DVOL²` statistically crushes horizon-matched `C4_14D` (`p=0.00028`) and `C4_30D` (`p=0.00018`), proving price-only C4 HAR-RV has **zero forecasting advantage over options market pricing at multi-week horizons**. Building a 14D or 30D options engine for C4 is rejected immediately.

---

## 4. Section C — Non-Trading C4 Risk Applications (`2020–2023` DEV → `2024–2026` `n=1,064`, `DIAGNOSTIC_QUASI_OOS`)

### C.1 R1 — Parametric 1D Tail-Risk VaR & Expected Shortfall

| Tail Level & Model | Breaches (`Rate%` vs Target) | Kupiec `p` | Clustered Breaches | Mean Buffer `%` | Pinball Loss | FZ0 VaR/ES Loss | `C4 vs Model` DM `p` (Pinball / FZ0) |
|---|---:|---:|---:|---:|---:|---:|---|
| **`5%` `C4_WLS_QLIKE_HAR`** | `52` (`4.89%` vs `5.0%`) | `0.8655` | `5` | `3.970%` | `0.002626` | `-2.9643` | baseline |
| **`5%` `EWMA (0.94)`** | `57` (`5.36%` vs `5.0%`) | `0.5970` | `7` | **`3.626%`** | `0.002689` | `-2.9262` | `p = 0.314` / `p = 0.228` *(tied)* |
| **`5%` `Frozen B2`** | `39` (`3.67%` vs `5.0%`) | `0.0364` | `1` | `4.262%` | `0.002656` | `-2.9365` | `p = 0.384` |
| **`5%` `Unconditional DEV`** | `18` (`1.69%` vs `5.0%`) | `0.0000` | `0` | `5.257%` | `0.002952` | `-2.7883` | `p = 2.0e-5` *(C4 beats static)* |
| **`1%` `C4_WLS_QLIKE_HAR`** | `3` (`0.28%` vs `1.0%`) | **`0.0054`** *(fail)* | `0` | `7.742%` | `0.000812` | `-2.5136` | baseline |
| **`1%` `EWMA (0.94)`** | `7` (`0.66%` vs `1.0%`) | **`0.2317`** *(pass)* | `0` | **`6.808%`** | **`0.000808`** | `-2.4909` | `p = 0.946` / `p = 0.670` *(EWMA wins)* |

- **Takeaway:** `C4` beats static unconditional VaR (`p < 2e-5`), **but offers zero statistically significant VaR/ES loss advantage over simple causal `EWMA (0.94)` (`p = 0.23–0.95`)** while locking **`+9.5%` to `+13.7%` MORE capital buffer** and failing `1%` Kupiec coverage (`p = 0.0054`) where EWMA passes (`p = 0.2317`).

### C.2 R2 — Low-Turnover Hysteresis Volatility Circuit Breaker (`DEV p90` Enter / `p80` Exit, `3d` Cooldown, `10 bps`)

| Policy (`n=1,064`) | Switches / `%` Stress | Avg Exp | Net CAGR | Ann Vol | Sharpe | MaxDD | CVaR99 (1d) | Turnover / Fee Drag |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| **Buy-and-Hold `100%`** | `0` / `0.0%` | `1.000` | `+12.54%` | `46.66%` | `+0.485` | `52.90%` | `-7.83%` | `0.34×` / `0.10%` |
| **Matched-Exposure B&H (`C4 50%`)** | `0` / `0.0%` | `0.969` | **`+12.47%`** | `45.19%` | **`+0.485`** | **`51.66%`** | — | — |
| **`C4` Circuit Breaker (`cut 50%`)** | `24` / `6.3%` | `0.969` | **`+3.35%`** | `43.95%` | **`+0.295`** | **`55.64%`** | `-7.62%` | `4.59×` / `1.34%` |
| **`C4` Circuit Breaker (`cut 0%`)** | `24` / `6.3%` | `0.937` | **`-5.81%`** | `43.03%` | **`+0.076`** | **`58.40%`** | `-7.62%` | `8.58×` / `2.50%` |
| **`EWMA (0.94)` (`cut 50%`)** | `0` / `0.0%` | `1.000` | `+12.54%` | `46.66%` | `+0.485` | `52.90%` | `-7.83%` | `0.34×` / `0.10%` |
| **`Frozen B2` (`cut 50%`)** | `12` / `2.6%` | `0.987` | `+6.46%` | `45.51%` | `+0.365` | `55.64%` | `-7.83%` | `2.45×` / `0.72%` |

- **Takeaway (`ECONOMIC_UTILITY: FAIL`):** Even with hysteresis cooldown, stepping down BTC exposure on C4 high-vol alerts **statistically destroys Sharpe (`ΔSharpe = -0.190`, `CI95 = [-0.384, -0.021]`)**, slashes Net CAGR by **`-9.12%/yr`**, and **worsens Max Drawdown (`55.64%` vs `51.66%`)** by exiting right before post-shock rebounds.

### C.3 R3 — Extreme Stress-Regime Early Warning (`DEV p95`: `6` RV spikes, `15` `|ret|` shocks)
- `C4` improves ROC-AUC over `EWMA (0.94)` (`RV: 0.8116 vs 0.5269`; `|ret|: 0.7659 vs 0.6837`), **but loses to trivial 1-day persistence `Last-RV` on RV spikes (`0.8302` ROC-AUC / `0.0360` PR-AUC vs `0.8116` / `0.0328`)** and ties `Frozen B2` on `|ret|` shocks (`0.7654` / `0.0730`), with `< 7.5%` PR-AUC.

---

## 5. Branch Closure Decision (`GO / NO_GO` Summary)

| Research Direction | Decision | Evidence Summary |
|---|---|---|
| Short-DTE (`1D–3D`) Deribit P2 Straddle Selling | **`NO_GO` (REJECTED)** | Gross edge (`+12..21 bps/tr`) overwhelmed by `~40 bps/tr` Deribit costs; Net `-18.23%` (`SR=-2.93`). |
| Long-Tenor `14D` Deribit Options | **`NO_GO` (FAIL)** | `DVOL²` beats `C4_14D` (`0.133 vs 0.224`, `p=0.00028`); `48.1 bps` cycle friction (`3.05 pt` BE). |
| Long-Tenor `30D` Deribit Options | **`NO_GO` (FAIL)** | `DVOL²` >2× better (`0.102 vs 0.217`, `p=0.00018`); `0` live quotes, `2/12` hist coverage; `68.4 bps` cost. |
| C4 Non-Trading Risk / Circuit Breaker / VaR | **`NO_GO` (FAIL)** | Circuit breaker destroys Sharpe (`-0.190`, `CI<0`); VaR fails to beat simpler `EWMA (0.94)` (`p=0.23–0.95`) while holding more buffer. |
| **Recommended Pivot** | **`CLOSE C4 ECONOMIC BRANCH`** | Retain Frozen B2 + 11-stream collector as passive `PIT_VERIFIED` data infrastructure; pivot new research to genuinely distinct economic mechanisms (e.g., funding/carry/cross-venue structural basis or options-surface skew/term-structure signals once live `PIT_VERIFIED` data accumulates). |
