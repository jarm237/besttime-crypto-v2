# HAR-RV C4 Shadow Activation & Volatility-Economic Discovery Report

- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **Git Baseline Commit (`HEAD`):** `fd9ccaf8ad61b057ed04fd81a600035c1ef7428d` *(note: all `pit_research/*`, `tests/test_*`, and N1–N8 / Phases A–G reports remain uncommitted in the working tree; baseline `HEAD` predates `pit_research/`)*
- **Verified (UTC):** `2026-12-10T05:26Z` (`2026-12-10T12:26+07:00`)

---

## 1. Required Verdicts

```yaml
C4_SHADOW: ACTIVE
C4_PIT_LAG_ROBUSTNESS: PASS
OPTIONS_HISTORICAL_DATA: PARTIAL
VOLATILITY_ECONOMIC_EDGE: INCONCLUSIVE
LIVE_TRADING: DISABLED
```

*(Note on `C4_SHADOW`: Isolated C4 shadow ledger, warmup cache, frozen artifacts, and Windows Task Scheduler jobs `BesttimeHarRvC4ShadowDaily` / `BesttimeHarRvC4ShadowOutcomesDaily` are ACTIVE and verified for first valid slot `2026-12-11T00:02:15Z`, currently registered under `admin` `Interactive` logon; optional non-interactive `BesttimePitCollector` `TASK_LOGON_PASSWORD` upgrade script is ready at `D:\pit_forward_forecasts_c4_shadow\scripts\configure_c4_shadow_tasks_password.ps1` without touching Frozen B2 or collector tasks.)*

---

## 2. Workstream A — Targeted Consistency Checks

### A.1 `C4_WLS_QLIKE_HAR` Predictive Advantage Across All 3 PIT Lag Scenarios (`2024-01-01..2026-11-30`)
Evidence: `pit_research_exports/c4_vol_econ_discovery/c4_lag_robustness_check.json`

| Horizon | Lag Scenario | `n` | `C4 QLIKE` | `B2 QLIKE` | `EWMA QLIKE` | `C4 vs B2 ΔQLIKE` (`CI95` / `DM_t` / `p`) | `C4 vs EWMA ΔQLIKE` (`CI95` / `DM_t` / `p`) |
|---|---|---:|---:|---:|---:|---|---|
| **1D** | `LAG_75S_COLLECTOR_MIRROR` | `1,064` | **`0.293970`** | `0.397427` | `0.360735` | **`-0.103457`** (`[-0.1274, -0.0786]` / `-9.53` / `1.5e-21`) | **`-0.066765`** (`[-0.1222, -0.0232]` / `-2.71` / `0.0066`) |
| **1D** | `LAG_15M_CONSERVATIVE` | `1,064` | **`0.371955`** | `0.426085` | `0.386887` | **`-0.054130`** (`[-0.0817, -0.0240]` / `-4.15` / `3.3e-5`) | `-0.014932` (`[-0.0746, +0.0323]` / `-0.55` / `0.579`) |
| **1D** | `LAG_60M_CONSERVATIVE` | `1,064` | **`0.371955`** | `0.426085` | `0.386887` | **`-0.054130`** (`[-0.0817, -0.0240]` / `-4.15` / `3.3e-5`) | `-0.014932` (`[-0.0746, +0.0323]` / `-0.55` / `0.579`) |
| **3D** | `LAG_75S_COLLECTOR_MIRROR` | `1,062` | **`0.231360`** | `0.330820` | `0.246640` | **`-0.099460`** (`[-0.1301, -0.0676]` / `-7.29` / `3.0e-13`) | `-0.015280` (`[-0.0776, +0.0334]` / `-0.53` / `0.594`) |
| **3D** | `LAG_15M_CONSERVATIVE` | `1,062` | **`0.260055`** | `0.339791` | `0.265137` | **`-0.079736`** (`[-0.1124, -0.0445]` / `-5.32` / `1.0e-7`) | `-0.005081` (`[-0.0735, +0.0476]` / `-0.16` / `0.870`) |
| **3D** | `LAG_60M_CONSERVATIVE` | `1,062` | **`0.260055`** | `0.339791` | `0.265137` | **`-0.079736`** (`[-0.1124, -0.0445]` / `-5.32` / `1.0e-7`) | `-0.005081` (`[-0.0735, +0.0476]` / `-0.16` / `0.870`) |

- **`C4_PIT_LAG_ROBUSTNESS: PASS`** — C4 decisively beats Frozen B2 across all `6/6` lag × horizon cells (`p <= 3.3e-5`, 95% block-bootstrap CIs strictly `< 0`) and never trails EWMA in any cell. Under `LAG_15M`/`LAG_60M` (forcing a 1-day stale step-back), C4's statistically significant edge over EWMA on 1D (`p=0.0066`) shrinks to statistically tied (`p=0.579`), proving timely `00:01:15Z` candle freshness before `00:05:00Z` is operationally critical.

### A.2 Read-Only Verification of Live `2026-12-10` Forward Forecast (Frozen B2)
- **Ledger:** `D:\pit_forward_forecasts\har_rv_forward.sqlite` (`PRAGMA integrity_check = ok`, `1` row emitted, `0` missed, `0` matured outcomes yet — 1D matures `2026-12-11T00:05:59.999Z`).
- **Scheduled Task Execution:** `BesttimeHarRvForwardDaily` (`User=BesttimePitCollector`, `LogonType=Password`, `LastRun=2026-12-10 07:02:00+07:00`, `LastResult=0`); `BesttimeHarRvOutcomesDaily` (`LastRun=2026-12-10 07:15:00+07:00`, `LastResult=0`).
- **Emitted Record (`forecast_id=fc21f496-a045-43e7-ae77-9ff808432284`):**
  - `scheduled_decision_utc`: `2026-12-10T00:02:00.000Z`
  - `actual_emitted_at_utc`: **`2026-12-10T00:02:03.760Z`** (`2m 56.24s` strictly `< target_start = 2026-12-10T00:05:00.000Z`)
  - `input_data_cutoff_utc`: `2026-12-10T00:00:00.000Z` (`14,400/14,400` valid 5m bars, `0` missing, `0` future/open rejected, `is_fresh_through_cutoff=true`, `dataset_sha256=24d5cc6c...`)
  - `rv_hat_1d = 0.00249454`, `rv_hat_3d = 0.00260601` (`clamped=false`, both frozen SHA-256s verified).
- **Native-PIT Collector Continuity:** `worker.lock=active`, `sqlite_quick_check=ok`, `11/11` streams active (`1,984+` successes including `410` `deribit_dvol_btc` and `137` `deribit_opt_summary_btc`).

### A.3 Git Source Identity & Manifest Coverage Honesty
- Committed `HEAD` is `fd9ccaf8ad61b057ed04fd81a600035c1ef7428d` (pre-N1 collector integration commit).
- All `pit_research/*` modules and new tests are **uncommitted working-tree files** verified locally by `BUILD_MANIFEST_SHA256.txt` (`49/49` SHA-256 entries after adding `pit_research/vol_econ_discovery.py` and `tests/test_c4_shadow_and_vol_econ.py`).
- Markdown/JSON research reports (`har_rv_*.json/md`, `c4_volatility_economic_discovery.json`, `C4_SHADOW_AND_VOLATILITY_ECONOMIC_DISCOVERY_REPORT.md`) are **outside** `BUILD_MANIFEST_SHA256.txt` and carry their own embedded `manifest_sha256` where applicable.

---

## 3. Workstream B — C4 Shadow Activation (Isolated Namespace)

- **Root:** `D:\pit_forward_forecasts_c4_shadow\` (strictly isolated from Frozen B2 `D:\pit_forward_forecasts\` and collector `D:\pit_forward_evidence\`).
- **Frozen C4 Artifacts (copied read-only, `automatic_refit_enabled=false`):**
  - `1D`: `models\har_rv_c4_1d_shadow_v1.json` (`artifact_sha256=3f7837750ee2852a24b73666a134421ba0dd4f1ad0abb3db36ae66c07c54f883`, `model_fingerprint=81cfb86081cc987e900f4b7550ddf9a015381ad4782b3f6550d7cf85f81cad88`)
  - `3D`: `models\har_rv_c4_3d_shadow_v1.json` (`artifact_sha256=9a2c37e4e4d921ac4e77bcfe443d82d2b21af0ca1a05973a2b5141d6d4f07f2c`, `model_fingerprint=360018eb8e1ceaae337b40acc1cd32e27a35e1c94de60d637e79585d6b246426`)
- **Isolated Append-Only Ledger:** `D:\pit_forward_forecasts_c4_shadow\har_rv_c4_shadow.sqlite` (`PRAGMA integrity_check=ok`, `0` rows, `schedule_active_from_date_utc=2026-12-11` — no retrospective backfill of `2026-12-10`).
- **Warmup Verification:** `14,400/14,400` bars through `2026-12-10T00:00:00Z`, exact feature parity with Frozen B2 (`dataset_sha256=24d5cc6c...`).
- **Scheduled Tasks:**
  - `BesttimeHarRvC4ShadowDaily`: `07:02:15+07:00` (`00:02:15Z`), `StartWhenAvailable=False`, `MultipleInstances=IgnoreNew`, next run `2026-12-11 07:02:15+07:00`.
  - `BesttimeHarRvC4ShadowOutcomesDaily`: `07:16:00+07:00` (`00:16:00Z`), `StartWhenAvailable=True`, `MultipleInstances=IgnoreNew`, next run `2026-12-11 07:16:00+07:00`.
  - Non-interactive `BesttimePitCollector` `TASK_LOGON_PASSWORD` handoff script: `D:\pit_forward_forecasts_c4_shadow\scripts\configure_c4_shadow_tasks_password.ps1`.

---

## 4. Workstreams C & D — Volatility-Economic Discovery & Independent Pre-Registered Eval

Machine-readable artifact: `c4_volatility_economic_discovery.json` (`manifest_sha256=8ddf0017de05224350a71c03e36a544db975e736ca9c4cd1ffed1dab2f463399`).

### C.1 Options Historical Data Inventory & PIT Classification (`OPTIONS_HISTORICAL_DATA: PARTIAL`)

| Source | Coverage | PIT Class | Key Measurement / Limitation |
|---|---|---|---|
| Deribit `1D` DVOL (`get_volatility_index_data`) | `2021-03-25..2026-12-01` (`2,078` days, `0` missing) | `PIT_RECONSTRUCTED` | 30-day implied vol index OHLC only; content-hashed (`b1dfc7a6...`); NOT directly tradable, no bid/ask. |
| Deribit Delivery Prices (`get_delivery_prices`) | `2,694` daily BTC settlement prices | `PIT_RECONSTRUCTED` | Daily expiry settlement prices available. |
| Deribit Option Trades (`history.deribit.com`) | `2024-12..2026-12` (`2024-06-01` returned `0` trades) | `PIT_RECONSTRUCTED` | `1,376` non-dust trades sampled: median `|trade - mark|/mark = 1.391%` (`1.98 bps` und.), `p90 = 7.25%`. Trade prints only, no orderbook quotes. |
| Live Native-PIT Option Chain (`btc_native_pit_v1`) | `2026-12-08..2026-12-10` (`148,023` records, `141,136` two-sided quotes) | **`PIT_VERIFIED`** | Real ATM spreads: `0–2 DTE` median **`6.75%`** of mark (`10 bps` und./leg, `p90 = 20 bps`); `2–5 DTE` **`4.56%`** (`10 bps`, `p90 = 25 bps`); `5–10 DTE` **`2.48%`** (`10 bps`). `<48h` span (too short for backtest, calibrates real friction!). |
| Historical Option L1/L2 Bid-Ask Book (`2021–2026`) | Absent on public Deribit APIs | `PIT_UNVERIFIED` | Blocks clean historical executable option PnL verification. |

### C.2 Predictive IV-vs-RV Discovery (`2024-01-01..2026-11-30`, Matched Post-Lock)
- **1D (`n=1,064`):** **`C4_WLS_QLIKE_HAR` (`QLIKE = 0.2940`) beats Deribit `DVOL²` implied variance (`0.3196`)** by **`ΔQLIKE = -0.0256`** (`CI95 [-0.0491, -0.0039]`, **`DM_t = -2.34`, `p = 0.0195`**), while `DVOL²` beats Frozen B2 (`0.3974`, `p=4.0e-6`) and EWMA (`0.3607`).
- **3D (`n=1,062`):** Deribit `DVOL²` (`0.2009`) beats `C4` (`0.2314`, `Δ = +0.0305`, `p = 0.0529`) because 30-day DVOL captures multi-day implied expectations better than 3D price-only HAR.
- **VRP Signal Power:** Causal `DVOL - C4_vol_hat` strongly correlates with realized VRP (`DVOL - realized_vol`): **`1D` Pearson `+0.3887` / Spearman `+0.4472` (OLS slope `0.555`)**; `3D` Pearson `+0.3160` / Spearman `+0.3513`.

### C.3 Synthetic 5m Delta-Hedged ATM Straddle Feasibility Stress Test (`2024-01..2026-11`, Thresholds Locked STRICTLY on `2021-04..2023-12` DEV)
*Disclosure: `SYNTHETIC_BS_STRADDLE_DVOL_PROXY_NOT_ACTUAL_OPTION_QUOTES` (hourly delta-hedged on actual 5m BTCUSDT paths; `20%` short-option initial margin).*

| Horizon & Policy (DEV-Locked) | `0 bps` Net / SR | `17.5 bps opt + 5 bps hedge` (`PIT_VERIFIED` Median) Net / Mean bps (`CI95`) / SR / MaxDD20% | `35 bps opt + 7 bps hedge` (`P90` Stressed) Net / SR / Wipeout |
|---|---:|---|---|
| **1D `P0` Always Short** (`1,064` tr) | `+356.0%` / `+7.18` | `-4.56%` / `-0.43` (`[-7.77, +6.75]`) / `-0.089` / `96.0%` | `-260.5%` / `-5.04` / **`WIPEOUT`** |
| **1D `P1` C4 Short `> 0` pt** (`437` tr) | `+243.7%` / `+7.37` | `+99.39%` / `+9.34` (`[+5.79, +13.20]`) / `+3.235` / `31.1%` | `-4.21%` / `-0.14` / `No` |
| **1D `P2` C4 Short `> +7.99` pt (DEV med)** (`156` tr) | `+113.7%` / `+4.96` | **`+62.85%`** / **`+5.91`** (`[+3.60, +8.64]`) / **`+3.151`** / **`20.4%`** | **`+26.16%`** / **`+1.393`** / `No` |
| **1D `P3` C4 Two-Sided** (`383` tr) | `+29.2%` / `+0.86` | `-102.9%` / `-9.67` (`[-13.54, -5.63]`) / `-3.036` / `99.8%` (`WIPEOUT`) | `-196.0%` / `-5.50` / **`WIPEOUT`** |
| **1D `P4` EWMA Short `> +6.89` pt** (`216` tr) | `+84.4%` / `+3.04` | `+12.30%` / `+1.16` (`[-1.84, +4.15]`) / `+0.456` / `68.8%` | `-39.2%` / `-1.43` / `No` |
| **3D `P0` Always Short** (`354` tr) | `+168.1%` / `+4.72` | `+14.31%` / `+4.04` (`[-9.83, +18.49]`) / `+0.391` / `79.6%` | `-84.4%` / `-2.28` / **`WIPEOUT`** |
| **3D `P1` C4 Short `> 0` pt** (`95` tr) | `+69.8%` / `+3.28` | `+30.35%` / `+8.57` (`[+1.56, +16.29]`) / `+1.560` / `25.7%` | `+4.60%` / `+0.241` / `No` |

### C.4 Critical Term-Structure Reality Check (`term_structure_basis_audit.json` — Why `VOLATILITY_ECONOMIC_EDGE = INCONCLUSIVE`, NOT `PASS`)
Sampling **481 real historical short-DTE ATM option trades** on `history.deribit.com` across 8 quarterly dates in `2025–2026` (`227` `0–2 DTE` + `254` `2–4 DTE`) proved a **large, regime-dependent term-structure basis between actual short-DTE ATM IV and 30-day DVOL**:
- On `5/8` dates, actual `0–2 DTE` ATM IV traded **below** `30D DVOL` (down to **`-7.10` vol pts** on `2025-04-15` and `-3.44` on `2025-10-15`), while spiking `+10.07` above DVOL on event days (`2025-07-15`).
- On `6/8` dates, `2–4 DTE` ATM IV traded **below** `30D DVOL` (median **`-1.47` vol pts**, down to `-4.25`).
- Because pricing a synthetic `1D` straddle at `30D DVOL` artificially inflates short-straddle entry premium during contango (precisely when `DVOL - C4_vol_hat` is highest!), **`VOLATILITY_ECONOMIC_EDGE` MUST remain `INCONCLUSIVE`** until tested against **actual maturity-matched `1D`/`3D` option prices and bid/ask spreads**!

---

## 5. Next Executable Experiment (Zero Waiting Required)

1. **Immediate Historical Trade-Matched Short-DTE Option Verification (`2024-12..2026-11`, `~700` days):**
   - `history.deribit.com` provides real `2024-12..2026-11` option trade prints (`instrument_name`, `iv`, `price`, `mark_price`, `index_price`) AND `get_delivery_prices` provides exact BTC expiry settlements.
   - Pre-register and run a **maturity-matched short-DTE (`1D–3D` expiry) ATM option trade replay** replacing `30D DVOL` with **actual observed `00:00–00:05Z` `1D–3D` ATM option `mark_price`/`iv` minus `PIT_VERIFIED` live half-spread (`10 bps` und./leg) + Deribit option/delivery/hedge fees**, testing the single pre-registered hypothesis **`P2_C4_SHORT_ATM_STRADDLE` (`actual_1d_iv - C4_vol_hat > +7.99` vol pts)** against `P0_ALWAYS_SHORT` and `P4_EWMA`! That eliminates the 30D-DVOL contango distortion immediately without waiting months for prospective data.
2. **Parallel Prospective Confirmation (Already Running):**
   - Run `D:\pit_forward_forecasts_c4_shadow\scripts\configure_c4_shadow_tasks_password.ps1` once to upgrade C4 Shadow to non-interactive `BesttimePitCollector` `TASK_LOGON_PASSWORD`, then let Frozen B2, C4 Shadow, and the 11-stream Native-PIT collector accumulate clean `PIT_VERIFIED` data in parallel.
