# G1 Data & PIT Gate Verdict — Bounded Row-Level Audit (`BTCUSDT` Core Scope)

**Date (UTC):** `2026-12-02`  
**Audit Scope:** Bounded row-level G1 verification for `BTCUSDT` core series: **Spot Baseline** (`1h`, `8h`, `1d`), **Funding** (separate), **Basis** (`Perp–Spot` vs `Mark–Index`, separate), and **Open Interest** (`metrics` `5m` + Binance Issue #491 + `OIV/OI` vs `markPriceKlines 5m` + live REST parity, separate). Non-core groups from the 11-group inventory were not re-audited.  
**Provenance Manifests:**
- Prior 8-source sample manifest: [`data-source-sample-verification-manifest-20261201.json`](data-source-sample-verification-manifest-20261201.json)
- Full row-level BTCUSDT audit manifest: [`g1_btcusdt_row_audit_20261202.json`](g1_btcusdt_row_audit_20261202.json) *(raw ZIPs cached outside repo in `%TEMP%`)*

---

## 1. Metric-Level G1 Verdicts (`BTCUSDT` Core Scope)

| Source × Metric (`BTCUSDT`, `2020-09-01`–`2026-11-30`) | Row Coverage (`COMMON_SAMPLE`) | Verified Schema / Integrity / Availability | Live REST Parity | G1 Verdict (G2 DEV/WF_VAL) |
|---|---|---|---|---|
| **1. Binance Vision Spot `OHLCV` (`1h`, `8h`, `1d`)** | `1d`: **100.00%** (`2,282/2,282`)<br>`8h`: **100.00%** (`6,846/6,846`)<br>`1h`: **99.965%** (`54,749/54,768`) | `0` dups, `0` OHLC violations, `0` NaN/neg, `0` unsorted files. Exact `ms → µs` boundary at `2025-01-01T00:00:00Z` across all 3 TFs (`0/141` header files). `19` missing `1h` bars across `10` documented Spot maintenance halts (`2020-11`–`2023-03`, `6` early-closed halt candles); **`0` missing `1h` bars after `2023-03-24`**. | `2026-11-28..30` `1h`: **`72/72`, `diff = 0.0`** | **`USABLE`** *(outage-mask rule; `ARCHIVE_NOT_NATIVE_VINTAGE` disclosure)* |
| **1b. Spot `taker_buy_volume` (in Spot klines)** | Same as Spot OHLCV | `0` NaN/negative values. Aggressive taker-buy volume proxy only (`construct=PROXY`). | Same as Spot | **`USABLE`** *(as `PROXY` construct only)* |
| **2. Binance Vision UM `fundingRate`** | **100.00%** (`6,846/6,846`; `2020-01`+ `7,578/7,578`) | `0` missing settlements, `0` dups, `0` NaN, `0` unsorted files. **100% empirically verified `8h` interval** (`7,578/7,578` `col=8`, `7,577/7,577` `diff(calc_time)=8.0h`, `max_ms_drift = 47ms`), rates in `[-0.003, +0.003]`. Non-invariant interval monitor retained for prospective G4. | `2026-11`: **`90/90`, `diff = 0.0`** | **`USABLE`** *(funding at settlement `T` usable strictly **after** settlement `calc_time` & availability; `2019-09`–`12` = `BLOCKED_DATA`)* |
| **3a. Basis — `Perp–Spot` (`ln(UM_Perp_close / Spot_close)`, `1h`)** | UM Perp `1h`: **100.00%** (`54,768/54,768`)<br>Paired: **99.965%** (`54,749/54,768`) | UM Perp `1h` has `0` missing bars, `0` dups, `0` OHLC/NaN violations, all `ms` (no `µs` switch), mixed headers (`88` header / `24` headerless). `19` unpaired hours are exclusively 2020–2023 Spot halts. Basis `p01/p99 = [-7.56, +16.41]` bps. | `2026-11-28..30` `1h`: **`72/72`, `diff = 0.0`** | **`USABLE`** *(primary basis definition; mask 19 Spot halt hours)* |
| **3b. Basis — `Mark–Index` (`markPriceKlines` / `indexPriceKlines` `1h`)** | **99.21%** (`54,336/54,768`; **missing `432` hours = 18 full UTC days**) | Mark missing `216h` (incl. `96h` gap `2021-07-24..27` & `2026-06-29`); Index missing `312h`. Fails `99.5%` threshold. | Not primary | **`INCONCLUSIVE_COVERAGE`** *(rejected as primary basis)* |
| **4a. Binance Vision UM `metrics` Open Interest (`sum_open_interest` BTC, `5m`)** | Unique `5m`: **99.9035%** (`656,582/657,216`)<br>Valid `OI > 0` `5m`: **99.8276%** | `75,255` duplicates in `263` files (`2020-09`–`2021-05`) are **100% identical** (`conflicting = 0`); `946` unsorted files → sort; `499` placeholder `0.0` rows (`0.076%`) → `NaN` & mask. **Per-period timestamp semantics verified empirically (see §2 below):** archive underwent **multiple undocumented `END ↔ START` 5m labeling flips in 2025–2026** (issue #491 still open without official Binance confirmation). **Mandatory locked causal rule:** do **NOT** shift all pre-`2026-11-16` rows by `+5m`; read OI strictly with a **locked conservative causal lag `create_time <= T - 15m`** (realized `15m` before `T` on `END` days and `10m` before `T` on `START` days — strictly causal under **both** conventions!). | `2026-11-01..15`: `4,096/4,096` exact match at `Vision(t-5m)==REST(t)`; `2026-11-16..30`: `4,320/4,320` exact match at `Vision(t)==REST(t)` (`diff=0.0`). Live REST uses `END_OF_PERIOD` (`timestamp = T - 15m`). | **`USABLE`** *(for `2020-09-01`+ G2 DEV/WF_VAL **strictly under locked `-15m` conservative causal lag + dedup/sort/`OI<=0→NaN` + `ARCHIVE_NOT_NATIVE_VINTAGE` & ±5m 2025–2026 convention-jitter disclosure**; `BLOCKED_DATA` for pre-`2020-09-01` or strict native-vintage PIT)* |
| **4b. Vision `metrics` Top-Trader & Taker Ratios** | Same 2,282 ZIPs | Separate REST ratio endpoints not parity-audited; not in core `D0`. | Not audited | **`INCONCLUSIVE_COVERAGE`** *(excluded from G2 core)* |

---

## 2. Empirical OI Timestamp Verification & Binance Public Data Issue #491

### 2.1. Cross-Check Against GitHub Issue #491 (`binance/binance-public-data#491`)
- Retrieved via GitHub API on `2026-12-02`: Issue #491 (`state: open`, created `2026-08-24` by `adebrief`, last comment `2026-11-20` by `Kradepon`; **zero official Binance maintainer response / confirmation**).
- Issue #491 originally reported in August 2026 that UM `metrics` daily ZIPs changed on `2026-06-25` from `00:05..00:00` (end-of-period) to `00:00..23:55` (start-of-period), and commenter `Kradepon` (`2026-11-20`) reported a flip back to end-of-period on `2026-11-16` while keeping `00:00..23:55` labels (creating an identical bucket at `2026-11-15 23:55:00` and `2026-11-16 00:00:00`).

### 2.2. Direct Empirical Audit on the Current `2026-12-02` Archive (`OIV / OI` vs `markPriceKlines 5m` + Full Day-Boundary Scan)
Because `sum_open_interest_value / sum_open_interest` equals the exact Binance Mark Price at snapshot time, comparing `implied_price(T)` against `markPriceKlines 5m` `open(T)` (price at `T`, **END-of-period**) vs `close(T)` (price at `T+5m`, **START-of-period**) proves the true labeling regime per day to **`0.0000 bps` median precision**:

| Date / Period Audited | Median Error vs `Mark(T)` (`END`) | Median Error vs `Mark(T+5m)` (`START`) | Empirically Verified Regime in Current `2026-12-02` Archive |
|---|---:|---:|---|
| `2020-09-15`, `2020-12-15`, `2021-03-15`, `2021-06-15`, `2021-09-15` | **`0.00–0.40 bps`** | `7.08–18.76 bps` | **`END_OF_PERIOD`** (`snapshot at T`) |
| `2022-01-15`, `2022-06-15`, `2022-12-15`, `2023-01-15`, `2023-06-15`, `2023-12-15` | **`0.00–0.62 bps`** | `5.03–26.97 bps` | **`END_OF_PERIOD`** (`snapshot at T`) |
| `2024-03-15`, `2024-06-15`, `2024-09-15`, `2024-12-15` | **`0.0000 bps`** | `3.30–18.53 bps` | **`END_OF_PERIOD`** (`snapshot at T`) |
| `2025-01-15`, `2025-07-15`, `2025-07-24` → **`2025-08-02`** | **`0.0000–0.0093 bps`** | `4.65–9.23 bps` | **`END_OF_PERIOD`** (`snapshot at T`) |
| **`2025-08-03`** → **`2025-09-30`** | `3.65–5.30 bps` | **`0.0000 bps`** | **`START_OF_PERIOD`** (`snapshot at T+5m`, retroactively re-exported!) |
| **`2025-10-01`**, `2025-10-02` *(exact boundary dup `2025-09-30 23:55 == 2025-10-01 00:00`)* | **`0.0078–0.0083 bps`** | `5.56–5.84 bps` | **`END_OF_PERIOD`** *(temporary flip back!)* |
| `2025-10-15`, `2025-11-15`, `2025-12-01..15`, `2026-03-15`, **`2026-06-23..26`**, `2026-09-15`, **`2026-11-14..15`** | `3.77–11.59 bps` | **`0.0000 bps`** | **`START_OF_PERIOD`** *(Binance retroactively re-exported `2025-10`–`2026-06-24` as `00:00..23:55` start-labeled!)* |
| **`2026-11-16`**, `2026-11-17` → `2026-11-30` *(exact boundary dup `2026-11-15 23:55 == 2026-11-16 00:00`)* | **`0.0178–0.0309 bps`** | `7.60–10.60 bps` | **`END_OF_PERIOD`** (`exact 0.0` match with live REST `openInterestHist`) |

**Key Correction & Causal Resolution:**
1. **Why the earlier blanket `+5m` shift was WRONG and rejected:** `2020-09-01` through `2025-08-02` (nearly 5 full years, including all of `2024` and `H1-2025`) is empirically **`END_OF_PERIOD`**, NOT start-of-period! Applying `+5m` across all pre-`2026-11-16` history would have wrongly shifted 2020–2025-07.
2. **Why relying on Issue #491's `2026-06-25` date alone is ALSO insufficient:** Binance's 2026 archive re-exports overwrote `2025-08-03`–`2025-09-30` and `2025-10-15`–`2026-06-24` with `00:00..23:55` **start-of-period** files (with an undocumented flip back to `END` on `2025-10-01`–`02`!). Only `3` files in the entire 2,282-day history (`2021-02-19/20`, `2024-02-16` outages) deviate from `00:00..23:55`, and exactly `2` day-boundary duplicates exist (`2025-09-30→10-01` and `2026-11-15→16`).
3. **Locked Conservative Causal Rule (Zero Look-Ahead Across ALL Regimes):** At every decision bar close `T`, read OI at **`create_time <= T - 15 minutes`** (and `T - 24h - 15m` for `Δln(OI_24h)`). Under `END_OF_PERIOD`, `T - 15m` is realized `15m` before `T`; under `START_OF_PERIOD`, `T - 15m` is realized at `T - 10m` (`10m` before `T`). Under **every** labeling convention — including any undocumented single-day flip — OI is strictly realized `≥ 10 minutes` prior to decision timestamp `T`. For prospective G4 (`>= FORWARD_START`), live REST `openInterestHist` (`END_OF_PERIOD`) is also queried at `timestamp = T - 15m`, guaranteeing identical lag semantics and strict availability.
4. **S3 `LastModified` note:** `1,098` pre-`2025-12` files modified in 2026 reflect archive re-export formatting (unordered Spark CSV, 16 decimals) and some 2025-08+ convention re-labeling; `LastModified` alone is not proof of numeric tampering, while native historical vintage remains `UNPROVEN` (`ARCHIVE_NOT_NATIVE_VINTAGE`).

---

## 3. Non-Core Groups (Carried Forward — Outside Batch 1 Scope)
- **ALFRED (`1d`/`3d`/`7d`), Wikimedia (`1d`/`3d`/`7d`):** `INCONCLUSIVE_COVERAGE` (`BLOCKED_DATA` at `8h`).
- **Coin Metrics Community, DeFiLlama Stablecoins, CFTC TFF, Token Unlocks/Tokenomist:** `BLOCKED_DATA` for strict historical PIT *(economic hypotheses retained, not discarded)*.
