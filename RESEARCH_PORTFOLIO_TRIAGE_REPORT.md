# Besttime-Crypto — Research Portfolio Triage & Decisive Sealed-Holdout Experiment Report

- **Generated (UTC):** `2026-12-10T09:28:00Z` (`2026-12-10T16:28:00+07:00`)
- **Repositories Audited (Read-Only on v1, Active on v2):**
  - `D:\Workspaces\besttime-crypto` (v1 closure tag `research-closure-2026-11`)
  - `D:\Workspaces\besttime-crypto-v2` (F2/O1 closure checkpoint `5dd29d0ea7c0803e7df0a8e5dc5bfe68c6765157`)
- **Mode:** `PAPER / RESEARCH ONLY` (`LIVE_TRADING: DISABLED`)

---

## 0. Final Portfolio Triage & Experiment Verdict

```yaml
RESEARCH_PORTFOLIO:
  reviewed_candidates: 18
  rejected_candidates: 16
  unresolved_candidates: 2

NEXT_EXPERIMENT:
  candidate: TRACK_A_V1_CROSS_ASSET_SEALED_HOLDOUT
  hypothesis: >
    Frozen Track A v1 (Donchian 20/55/90 multi-horizon trend following, 2-day confirmation,
    20% no-trade band, 00:00Z decision -> 01:00Z execution) generalizes out-of-asset onto the
    three explicitly sealed v1 holdouts (LTCUSDT, ADAUSDT, XRPUSDT) and a diversified non-BTC
    basket, beating Buy-and-Hold, Static 50/50, and 4.5% T-bills net of 30 bps friction while
    compressing MaxDD <= 40%.
  data_available: true
  falsification_condition: >
    NO_GO if on SEALED_HOLDOUT_3 (2021-04..2026-11, 30 bps one-way, 0% idle cash) frozen
    Track A v1 fails to beat BOTH Equal-Weight Buy-and-Hold and Static 50/50 on CAGR/Sharpe/Calmar,
    OR fails to beat 4.5% T-bills, OR exhibits MaxDD > 40% even diversified across holdout assets.
  expected_decision_value: >
    Decisively resolves the sole remaining PROMISING_DIAGNOSTIC candidate in the entire 17-candidate
    v1+v2 research portfolio using genuinely unsealed cross-asset holdouts already verified on disk.
  verdict: NO_GO

F2: CLOSED_REJECTED
O1: CLOSED_REJECTED

HAR_RV_FORWARD: UNTOUCHED
NATIVE_PIT: UNTOUCHED
LIVE_TRADING: DISABLED
```

**Bottom Line After Phase F Execution:** With `Track A v1` **falsified (`NO_GO`)** on the three explicitly sealed cross-asset holdouts (`LTCUSDT`, `ADAUSDT`, `XRPUSDT`: CAGR `+0.49%` vs Static 50/50 `+3.30%` and Matched B&H `+3.77%`, MaxDD `59.7%` vs `52.7%`, and losing to Static 50/50 in `2024`, `2025`, and `2026` even across the 9-asset and 10-asset baskets), **zero immediately backtestable candidates remain eligible (`NO_ELIGIBLE_CANDIDATE` going forward)** until genuinely new, independent PIT data regimes mature (e.g., native-PIT Deribit options surface or PIT-certified token unlock schedules).

---

## 1. Phase A — F2/O1 Closure Verification

- Recorded final verdicts: `F2` (`feasibility: FAIL`, `economic_edge: INCONCLUSIVE`, `promotion: REJECT`) and `O1` (`feasibility: FAIL`, `economic_edge: FAIL`, `promotion: REJECT`).
- Reproducible Git checkpoint created on `main`: **`5dd29d0ea7c0803e7df0a8e5dc5bfe68c6765157`** (preserving `328b866` C4 closure and `c1ba1af` F1 closure; zero secrets/runtime artifacts; not pushed).
- `HAR_RV_FORWARD` (`D:\pit_forward_forecasts\har_rv_forward.sqlite`: `quick_check=ok`), `NATIVE_PIT` (`D:\pit_forward_evidence\btc_native_pit_v1\manifest.db`: `quick_check=ok`, `worker.lock=True`), and `LIVE_TRADING=DISABLED` remain untouched.

---

## 2. Phase B & C — Complete 18-Candidate Research Portfolio Inventory & Triage

Every candidate actually documented in `besttime-crypto` (v1) and `besttime-crypto-v2` was audited from primary reports (zero inferred success from code or test counts):

| # | Candidate | Primary Source | Economic Hypothesis | Window & PIT Provenance | Net Performance & Baseline Delta | Drawdown / Tail / Uncertainty | Triage Class (Pre-Phase F → Post-Phase F) |
|---|---|---|---|---|---|---|---|
| 1 | **`Track A v1` (Donchian 20/55/90, 2d Confirm, 20% Band)** | v1 `track_a_v1_economic_report_closure.md`, `track_a_passive_benchmark_reality_check.json` | Multi-horizon time-series trend convexity (long/cash, ~4.7×/yr turn) | BTC `2018–2021Q3` & `2022–2026` (REUSED); **`LTC/ADA/XRP` SEALED** | `2018–21`: `+43.1%` vs B&H `+36.7%`, 50/50 `+26.7%` (Sh `0.91 vs 0.79`); `2022–26`: `+9.28%` vs B&H `+6.30%`, 50/50 `+6.59%` (30 bps) | BTC MaxDD `-42.1%` (missed 40% gate by 2.1%). **Phase F Sealed Holdout (`LTC/ADA/XRP`): `+0.49%` vs 50/50 `+3.30%`, MaxDD `59.7%`** | `PROMISING_DIAGNOSTIC / ELIGIBLE` → **`REJECTED (NO_GO)`** |
| 2 | **`Track A Learned v1` (GRU Allocator)** | v1 `track_a/learned_v1/corrected/economic_verdict.md` | Neural dynamic BTC/cash allocator | BTC `2022–2026` (reused) | `2024`: `+51.5%` vs Track A `+78.1%`; Full: `+6.58%` vs Track A `+9.28%`, 50/50 `+6.59%` | MaxDD `-39.4%`; converged to passive ~50% cash | **`REJECTED`** |
| 3 | **`Track B1` (Regime-Conditioned Allocation)** | v1 `track_b/conditional_allocation_v1/economic_verdict.md` | Dynamic risk scaling over Track A | BTC `2024` Val / `2025–2026` Test | `2024` Val: `+72.7%` (Calmar `2.19`) vs Track A `+78.1%` (Calmar `2.54`); 230 vs 63 trades | Failed pre-registered 2024 Val gate (`B1_NO_INCREMENTAL_VALUE`) | **`REJECTED`** |
| 4 | **`CARM4` / `S5-P0` (Momentum Top1/2, Weekly Trend Gate, Inv-Vol4)** | v1 `s5_p0_economic_replay_report.md` | Cross-sectional rotation & 168h trend gate on BTC/ETH/SOL/BNB | `2022–2023` (Spot 1h, 12 bps) | `CARM4`: `-20.33%` (55.6× turn); `CARM4+Gate`: `-27.51%`; `TREND_GATE_BTC`: `-8.45%` | MaxDD `-43.9%` to `-79.8%`; `0` qualifying policies | **`REJECTED`** |
| 5 | **`P1` (Risk Predictability)** | v1 `RESEARCH_CLOSURE_SUMMARY.md`, `p1_risk_predictability/` | Daily log-return variance forecasting for risk scaling | BTC Spot historical | No OOS Sharpe enhancement net of turnover | Rejected | **`REJECTED`** |
| 6 | **`P2` (`Davis-Norman EWMA94` Vol Harvesting)** | v1 `historical_oos_closure.json` | Deterministic rebalancing-band volatility harvesting | Single-shot OOS BTC `2018–2021Q3` (consumed) | CAGR `+36.12%`, Sh `0.838` vs Track A `+43.08%`, Sh `0.914` (`Δ = -6.96%`) | MaxDD `-58.8%`; failed 3/6 OOS gates (`HISTORICAL_OOS_REJECTED`) | **`REJECTED`** |
| 7 | **`P3 / P5 / P6` (v1 BTC & 4-Asset Funding Carry)** | v1 `RESEARCH_CLOSURE_SUMMARY.md`, `p3/p5/p6` | Spot+Perp funding carry on BTC / ETH / SOL / BNB | `2020–2024` Binance archives | Failed DTB3 Treasury hurdle after basis drag & turnover | Structural yield compression | **`REJECTED`** |
| 8 | **`P7` (Short Trend Following S1/S2)** | v1 `RESEARCH_CLOSURE_SUMMARY.md`, `p7_short_screening_results.json` | Short-only Donchian 55/20 (1D / 4H) | `2020–2024` USD-M Perp | S1 `-0.30%` CAGR; S2 `-15.18%` ex-2022 | Failed G2–G5 | **`REJECTED`** |
| 9 | **`P8.0` (Cross-Sectional 28d Momentum L/S CS1/CS2)** | v1 `RESEARCH_CLOSURE_SUMMARY.md`, `p8_cross_sectional_screening_results.json` | Weekly Monday L/S 28d momentum on BTC/ETH/SOL/BNB | `2021–2024` hourly (100% cov) | CS1 `+1.57%`, CS2 `-1.45%` vs `+4.21%` T-bill; `2024`: `-34.8%` | MaxDD `-48.7%`, HAC `t = 0.30` (failed G2–G7) | **`REJECTED`** |
| 10 | **`HMR-V5` (`VOL_COMPRESSION_BREAKOUT_V1`)** | v1 `historical_market_replay_v5/oos_candidate_evaluation_report.md` | Volatility-compression breakout on BTC/ETH/BNB | `2023` Train, `2024–25` Dev, `2026-H1` Burned Audit | Dev `+24.3 bps` (`CI [-0.05, +6.55] bps/d`); Burned `2026-H1` (`n=125`): **`-22.26 bps/trade`** (PF `0.77`) | MDD `15.4%`; failed `2026-H1` audit (`ENFORCE_NO_TRADE_SHADOW`) | **`REJECTED`** |
| 11 | **`G0 v2.1a` (Claims C1–C6, R01–R06)** | v2 `G0_V2.1A_RESEARCH_CYCLE_CLOSURE_20261202.md` | Funding/OI incremental predictive power on BTC return, RV, Q0.05 | `2020–2025` WF_VAL (`QUASI_OOS`), `2026-H1` burned | `0/6` candidate survival across `144` WF evals; `Economic = NOT_EVALUATED` | C4/C5 180d G4 power only `3%–33%` | **`REJECTED`** |
| 12 | **`N1–N8` + Frozen `B2_Pure_HAR_RV` (1D/3D)** | v2 `N1_N8_HISTORICAL_DEV_RESEARCH_SYNTHESIS.md`, `har_rv_candidate_verdict.md` | Pure HAR-RV (plus Funding/OI/DVOL in N7/N8) & Spot Vol-Targeting | `2020–2023` DEV, `2024–2026` Diagnostic | N7/N8 worsened QLIKE; Frozen B2 lost to `EWMA 0.94` (3D `p=0.0285`) & trailed Matched B&H (`Sh 0.409 vs 0.484`) | Retained strictly as passive forward benchmark (`PROMOTION: REJECT`) | **`REJECTED`** |
| 13 | **`C4_WLS_QLIKE_HAR` (Spot VT, P2 1D–3D, 14D/30D Options, Risk R1–R3)** | v2 `C4_ECONOMIC_BRANCH_CLOSURE_RECORD.md` | Patton IRLS QLIKE HAR monetized via Spot VT, Deribit straddles, VaR/ES, circuit breaker | `2020–2023` DEV, `2024–2026` Diagnostic (`PIT_RECONSTRUCTED`) | Predictive 1D QLIKE beat EWMA, but **FAILED every economic branch**: P2 `-14.58 bps/slot` (`CI [-24.3,-6.6]`); 14D/30D lost to `DVOL²` (`p<3e-4`); R2 `ΔSh = -0.190` | `CLOSED_NO_GO` | **`REJECTED`** |
| 14 | **`F1_BTC_SPOT_PERP_FUNDING_CARRY`** | v2 `F1_FUNDING_CARRY_PILOT_REPORT.md` | Delta-neutral Long BTC Spot + Short Perp carry | `2020–2023` DEV, `2024–2026` EVAL (`498/498` verified) | Predictive `PASS` (`R²=+0.84`), but EVAL `F1 +3.20%` (`B1 +5.27%`) vs 4.5% T-bill (`B1 CI [-0.35%, +1.67%]`), `2026` `+2.39%` | Secular carry collapse (`1.37 → 0.63 bps/8h`); `CLOSED_REJECTED` | **`REJECTED`** |
| 15 | **`F2_PERP_ONLY_CROSS_SECTIONAL_FUNDING_DISPERSION`** | v2 `F2_O1_OPPORTUNITY_SCREENING_REPORT.md` | Perp-only Long Low-Funding / Short High-Funding across dynamic Top-15 | `2021–2023` DEV, `2024–2026` EVAL (`5,418/5,418` verified) | Pure funding carry FAILED (`+4.52%/yr` gross, `+0.02–+2.26%/yr` net vs `49.6%` spread vol); 21-tranche total `+19.0%/yr` (`vs RF CI [-6.2%, +35.0%]`) | `-41.0%` crash in 2022 (`LUNA/FTT`); `2026` decayed to `+1.3–+3.5%`; `CLOSED_REJECTED` | **`REJECTED`** |
| 16 | **`O1_PERP_ORDERFLOW_LIQUIDATION_IMBALANCE`** | v2 `F2_O1_OPPORTUNITY_SCREENING_REPORT.md` | BTCUSDT Perp aggressive flow momentum & inferred cascade reversal | `30` days / `6` regimes (`87.4M` verified aggTrades, `$748B`) | Flow momentum `<1 bps` gross (`delay=1s`); cascade reversal NS (`t=-1.37..+1.95`); `-3.4` to `-47.5 bps` net | Deeply negative across taker & adverse-selection-adjusted passive fills; `CLOSED_REJECTED` | **`REJECTED`** |
| 17 | **`Token Unlock F1–F5`** | v2 `token_unlock_F1_F5_final_report_20261125/F5_FINAL_VERDICT_20261124.md` | Shorting scheduled token cliff unlocks | `5` descriptive Binance rows (`STRK/WLD/ARB`); `0` PIT schedules | `Economic = NOT_TESTED`; SSRN 913-unlock study = `-0.14%` (`CI [-0.81%, +0.53%]`) | `BLOCKED_DATA` — requires immutable PIT schedule & revision archives | **`UNRESOLVED` (Data-Blocked)** |
| 18 | **Deribit Full Options Chain IV Surface / Skew (`N2/N8`)** | v2 `N2_DERIBIT_IV_DVOL_INTEGRATION_REPORT.md`, `N8` | Cross-strike options skew / term-structure (distinct from DVOL-only) | Native-PIT collecting since `2026-12-08` (only ~2 days live) | `NOT_EVALUATED` historically (`FULL_OPTIONS_CHAIN_DEV = NOT_EVALUATED`) | Blocked on multi-month `PIT_VERIFIED` option-chain accumulation | **`UNRESOLVED` (Data-Blocked)** |

*(Exact accounting: `18` distinct strategy candidates reviewed = `16` `REJECTED` after Phase F falsification of Track A v1 + `2` data-blocked `UNRESOLVED` candidates: Token Unlock F1–F5 and Deribit Full Options-Chain IV Surface.)*

---

## 3. Phase D & E — Pre-Backtest Feasibility & Experiment Selection

Only **one** candidate across the entire 17-candidate portfolio was `PROMISING_DIAGNOSTIC` with immediately available, **genuinely untouched sealed evaluation data**:
- **Selected Candidate:** **`TRACK_A_V1_CROSS_ASSET_SEALED_HOLDOUT`**
- **Why Ranked #1:**
  1. Only candidate in v1+v2 that beat both Buy-and-Hold and Static 50/50 on CAGR, Sharpe, and Calmar across **both** `2018–2021Q3` and `2022–2026` BTC windows at conservative `30 bps` one-way friction (low turnover `~4.7×/yr`, zero short-squeeze/liquidation risk).
  2. Three cross-asset holdouts (`LTCUSDT`, `ADAUSDT`, `XRPUSDT`) were explicitly sealed in v1 (`historical_oos_closure.json`: `SEALED`) and **already reside verified on disk** (`2021-01..2026-11`, `71` months × `1h` klines + exact `fundingRate`) — zero new downloads, zero parameter tuning!
  3. **Weakest Economic Assumptions Tested First:** (a) Out-of-asset generalization onto sealed `LTC/ADA/XRP` without touching any parameter; (b) Whether multi-asset diversification compresses MaxDD below `40%`; (c) Whether Perp execution funding drag erodes long trend returns; (d) Statistical significance vs Matched-Exposure Buy-and-Hold and Static 50/50.

---

## 4. Phase F — Decisive Experiment Execution & Falsification (`verdict: NO_GO`)

Implemented exact frozen `Track A v1` (`Donchian 20/55/90` strictly excluding day `j`, 2-day confirmation, `20%` no-trade band, `00:00Z` decision → `01:00Z` hourly open execution, exact cash conservation) in `pit_research/track_a_cross_asset_holdout.py` and evaluated once over `2021-04-01..2026-11-30` (`5.67` years after `2021-01..03` warmup).

### 4.1 Basket Summary (`PRIMARY_SPOT_30BPS_IDLE0` — 30 bps One-Way, 0% Idle Cash)

| Basket (Provenance) | Policy | CAGR | Excess vs 4.5% RF | Ann Vol | Sharpe (vs 0 / vs RF) | Calmar | MaxDD | Avg Exp | Turn | Paired Sharpe Diff 95% CI vs Matched B&H |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| **`SEALED_HOLDOUT_3`** (`LTC, ADA, XRP` — **First Eval**) | **`TRACK_A_V1`** | **`+0.49%`** | **`-4.01%`** | `60.8%` | `+0.31 / +0.24` | **`+0.01`** | **`59.7%`** | `53.3%` | `3.95×` | `[-0.374, +0.410]` |
| `SEALED_HOLDOUT_3` | `BUY_AND_HOLD` | `-7.05%` | `-11.55%` | `82.9%` | `+0.32 / +0.27` | `-0.09` | `82.0%` | `100.0%` | `0.18×` | — |
| `SEALED_HOLDOUT_3` | **`STATIC_50_50`** | **`+3.30%`** | `-1.20%` | `40.6%` | `+0.28 / +0.17` | **`+0.06`** | **`52.7%`** | `50.0%` | `0.40×` | *(beats TA on CAGR, Calmar & MaxDD)* |
| `SEALED_HOLDOUT_3` | **`MATCHED_BH`** | **`+3.77%`** | `-0.73%` | `43.5%` | `+0.30 / +0.19` | **`+0.07`** | **`54.0%`** | `53.3%` | `0.41×` | *(beats TA by `+3.28%/yr` & `-5.7%` DD)* |
| **`NON_BTC_LIQUID_9`** *(Contam. Disclosed)* | `TRACK_A_V1` | `+15.20%` | `+10.70%` | `54.6%` | `+0.54 / +0.45` | `+0.24` | **`62.7%`** | `53.5%` | `3.97×` | `[-0.388, +0.526]` (NS) |
| `NON_BTC_LIQUID_9` | `STATIC_50_50` | `+10.62%` | `+6.12%` | `38.7%` | `+0.46 / +0.34` | `+0.20` | `54.2%` | `50.0%` | `0.41×` | — |
| **`LIQUID_10_WITH_BTC`** *(Contam. Disclosed)* | `TRACK_A_V1` | `+14.08%` | `+9.58%` | `53.2%` | `+0.52 / +0.43` | `+0.23` | **`61.9%`** | `53.7%` | `4.04×` | `[-0.395, +0.517]` (NS) |
| `LIQUID_10_WITH_BTC` | `STATIC_50_50` | `+10.01%` | `+5.51%` | `37.7%` | `+0.44 / +0.32` | `+0.19` | `53.8%` | `50.0%` | `0.40×` | — |

### 4.2 Per-Asset Breakdown (30 bps, `2021-04..2026-11`) & Sensitivities

- **Sealed Holdout Assets Individually (`30 bps`):**
  - `XRPUSDT`: TA `+13.64%` (`DD 63.6%`) vs Static 50/50 **`+14.77%` (`DD 50.8%`)** — TA loses on CAGR & MaxDD!
  - `ADAUSDT`: TA `-4.98%` (`DD 68.8%`) vs Static 50/50 `-6.57%` (`DD 67.0%`) — negative CAGR, worse MaxDD!
  - `LTCUSDT`: TA **`-20.63%`** (`DD 83.8%`, `Sh -0.06`) vs Static 50/50 **`-5.10%` (`DD 61.6%`)** — catastrophic trend whipsaw!
- **All 10 Assets Combined:** `0 / 10` assets have statistically positive Sharpe lift vs Matched-Exposure B&H! The entire `+4.6%` CAGR headline on `NON_BTC_LIQUID_9` came from **one single outlier (`SOLUSDT` `+51.56%` vs `50/50 +31.29%` in `2021` & `2023`)** — while in **`2024`, `2025`, AND `2026` (all three recent years)**, `NON_BTC_LIQUID_9` Track A v1 **LOST TO STATIC 50/50 EVERY SINGLE YEAR**:
  - `2024`: `+49.5%` (DD `42.0%`) vs Static 50/50 **`+53.2%`** (DD `22.4%`)
  - `2025`: **`-34.7%`** (DD `45.7%`) vs Static 50/50 **`-14.2%`** (DD `30.1%`)
  - `2026`: **`-27.2%`** (DD `29.2%`) vs Static 50/50 **`-20.8%`** (DD `28.3%`)
- **Cost, Funding & T-Bill Sensitivities on `SEALED_HOLDOUT_3`:**
  - `REALISTIC_SPOT_10BPS_IDLE0`: TA `+1.25%` (`DD 58.6%`) still loses to Static 50/50 `+3.47%` (`DD 52.7%`) and Matched B&H `+3.93%` (`DD 53.9%`).
  - `SPOT_30BPS_IDLE_4P5PCT_TBILL`: TA `+2.56%` (`DD 56.8%`) still loses to Static 50/50 `+5.62%` (`DD 52.2%`) and 4.5% T-bills (`-1.94%/yr`).
  - `PERP_10BPS_WITH_FUNDING_IDLE0`: Paying positive long Perp funding wipes out `-$7,715` to `-$8,219` per `$10k` on `LIQUID_10` / `NON_BTC_9` (dropping `LIQUID_10` CAGR to `+9.04%` vs Static 50/50 `+7.88%`, `DD 62.0% vs 53.0%`).

**Decisive Falsification Outcome:** Every single falsification trigger fired on `SEALED_HOLDOUT_3`. **`Track A v1` does NOT generalize out-of-asset (`verdict: NO_GO`).**

---

## 5. Missing Data / Hypothesis Requirements Going Forward

Because **16 of 18** candidates in the combined `besttime-crypto` v1+v2 research portfolio are now definitively **REJECTED**, do **not** invent another price-only, funding-carry, or aggTrades variation on the exhausted `2020–2026` Binance OHLCV/funding dataset. Genuine future research requires **new independent information sources**:
1. **Native-PIT Options Surface (`N2` live collector already running):** Wait until `deribit_opt_summary_btc` accumulates multi-month `PIT_VERIFIED` L1 bid/ask skew & term-structure snapshots before formulating a new options-surface hypothesis.
2. **PIT-Certified Tokenomics / Catalyst Schedules (Token Unlock F1–F5):** Requires immutable, timestamp-verified pre-event schedules and revision logs (currently `BLOCKED_DATA`).
3. **Cross-Venue / Structural Arbitrage or Macro-Event Microstructure:** Would require genuinely new data feeds (e.g., CME futures vs Binance Perp basis, or cross-exchange L1 order-book feeds) — none currently exist in the repository.

---

## 6. Reproducibility Artifacts

- Decisive experiment code: `pit_research/track_a_cross_asset_holdout.py`
- Deterministic tests: `tests/test_track_a_holdout.py`
- Machine-readable results: `track_a_cross_asset_holdout_results.json`
- Audited primary evidence: `D:\Workspaces\besttime-crypto\RESEARCH_CLOSURE_SUMMARY.md`, `track_a_v1_economic_report_closure.md`, `historical_oos_closure.json`, `s5_p0_economic_replay_report.md`, `oos_candidate_evaluation_report.md`, and `besttime-crypto-v2` closure reports (`G0`, `N1–N8`, `C4`, `F1`, `F2/O1`, `Token Unlock F1–F5`).
