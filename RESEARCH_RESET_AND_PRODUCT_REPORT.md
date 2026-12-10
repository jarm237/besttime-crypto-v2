# Besttime-Crypto — Research Reset & Read-Only Product Delivery Report

- **Generated (UTC):** `2026-12-10T11:30:00Z` (`2026-12-10T18:30:00+07:00`)
- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **Phase 0 Reproducible Checkpoint Commit:** `16f95128453cbd076db00b10225ae4b1036edb85` (local `main`, not pushed)
- **Prior Checkpoints Preserved:** C4 (`328b866`), F1 (`c1ba1af`), F2/O1 (`5dd29d0`), 18-Candidate Triage & Track A Holdout (`bca0ac3`)
- **Mode:** `READ_ONLY_MONITORING / RESEARCH ONLY` (`LIVE_TRADING: DISABLED`)

---

## 0. Final Reset & Product Verdict

```yaml
M1_FOMC: CLOSED_REJECTED
M2_US_EQUITY_BTC: CLOSED_REJECTED

ALPHA_RESEARCH:
  next_candidate: null
  eligibility: NO_NEW_ALPHA_CANDIDATE

PRODUCT:
  reusable_capabilities:
    - native_pit_collector_integrity_and_sealing
    - live_funding_basis_oi_and_deribit_telemetry
    - frozen_har_rv_volatility_benchmarking
    - append_only_forecast_and_outcome_reconciliation
    - reproducible_manifest_and_evidence_reporting
  next_deliverable: pit_research/market_brief.py
  implementation: COMPLETED

HAR_RV_FORWARD: UNTOUCHED
NATIVE_PIT: UNTOUCHED
LIVE_TRADING: DISABLED
```

---

## 1. Phase 0 — Closure of M1/M2 & Procurement Gate

- **Checkpoint Created:** Committed `16f95128453cbd076db00b10225ae4b1036edb85` (`9` files: `HISTORICAL_EVIDENCE_UNBLOCKING_REPORT.md`, `deribit_tardis_l1_feasibility_screen.json`, `pit_research/deribit_tardis_l1_screen.py`, `tests/test_deribit_tardis_l1.py`, `DATA_PROCUREMENT_GATE_AND_M1_M2_REPORT.md`, `m1_m2_macro_crossmarket_screen.json`, `pit_research/m1_m2_macro_crossmarket_screen.py`, `tests/test_m1_m2_screen.py`, and `BUILD_MANIFEST_SHA256.txt` verified `64/64 MATCH`). Zero secrets, zero runtime DBs, zero raw downloaded archives committed.
- **Preserved Verdicts:**
  - `M1_FOMC: CLOSED_REJECTED` (`M1A` pre-FOMC 24h drift collapsed from `+148.7 bps` DEV to `+3.5 bps` EVAL / `-6.5 bps` net10; `M1B` post-FOMC continuation failed DEV `+63.8 bps`, `p = 0.49`, `4h = -80.6 bps`).
  - `M2_US_EQUITY_BTC: CLOSED_REJECTED` (zero OOS equity-close lead-lag, EVAL `R² = -0.0168` to `+0.0035`; all threshold rules `-13.5` to `-27.3 bps` net10; UTC session switching `-12.4` and `-1.5 bps/d` net vs B&H `+6.1 bps/d`).
  - `DERIBIT` & `TOKEN_UNLOCK` commercial purchases: `DO_NOT_BUY`.
- **Recorded PIT Provenance Limitations:**
  - Binance `2020–2026` 5m bars remain `HISTORICAL_NON_NATIVE_PIT_DEV` (archive finalization assumed, not native capture timestamps).
  - Official `federalreserve.gov` FOMC calendars establish `14:00 ET` scheduled release times (`18:00Z` EDT / `19:00Z` EST) but do not provide millisecond wire-feed arrival timestamps; `M1B` used a conservative `+5m` execution delay.
  - Official FRED daily series (`SP500`, `NASDAQCOM`, `VIXCLS`) represent NYSE/NASDAQ 16:00 ET closes without native intraday tick-level availability logs; `M2` enforced a DST-safe `21:05Z` cutoff (`>= 5m` post-close even in winter EST). Stooq was abandoned immediately upon encountering an HTML JS PoW gate.

---

## 2. Phase 1 — Strict 6-Point Economic Research Admission Gate (`NO_NEW_ALPHA_CANDIDATE`)

With `20` tested candidates across v1+v2 now closed/rejected (`18` triaged + `M1` + `M2`) and `2` remaining paths data-blocked (`Deribit Full Options Surface` and `Token Unlock PIT`), five candidate non-recycled mechanisms were screened against all six admission criteria before writing any strategy code:

| Candidate Mechanism Screened | 1. Economic Mechanism | 2. Distinct from Rejected | 3. Defensible Historical PIT Data | 4. Plausible Net Edge > Cost/Risk | 5. Fast Falsification (No Multi-Month Wait) | 6. Unburned Independent Eval | Admission Gate Result |
|---|---|---|---|---|---|---|---|
| **Deribit Full Options Surface / Skew** | Risk-transfer / dealer inventory skew | PASS | **FAIL** (Tardis `DO_NOT_BUY`; live `NATIVE_PIT` has ~2.5d) | UNCERTAIN (thin `$2.7k–$4.3k` 28D top-of-book, crash tails) | **FAIL** (needs multi-month native accumulation) | PASS (future native) | **REJECTED (Data/Wait Blocked)** |
| **Token Unlock PIT (`F1–F5`)** | Supply overhang / insider liquidity | PASS | **FAIL** (no verified historical revision archive on disk) | **FAIL** (Oct 2026 SSRN 913-event `-0.14%` null vs `211–1,550 bps` MAE) | FAIL without PIT trial | PASS | **REJECTED (Data & Edge Gate)** |
| **Dated Quarterly Futures Roll Carry** | Speculative leverage term premium | **FAIL** (same crowded BTC basis pool as F1) | PASS (Binance delivery archives) | **FAIL** (2024–2026 compressed toward 4.5% T-bill hurdle after roll/margin) | PASS | **FAIL** (2020–2026 BTC regime burned) | **REJECTED (Recycled / Cost Gate)** |
| **Cross-Exchange Spot/Perp Arbitrage** | Cross-venue liquidity segmentation | PASS | **FAIL** (no synchronized multi-venue ms L1 book feeds) | UNCERTAIN (transfer/margin capital & taker friction) | **FAIL** | PASS | **REJECTED (Data Gate)** |
| **Exchange Listings / On-Chain Flows** | Announcement / inventory flow shock | PASS | **FAIL** (Binance archives lack announcement PIT; on-chain entity tags retroactively relabeled) | UNCERTAIN | **FAIL** | PASS | **REJECTED (PIT Provenance Gate)** |

**Admission Verdict:** `ALPHA_RESEARCH.eligibility = NO_NEW_ALPHA_CANDIDATE`. Research stops manufacturing ad-hoc strategies until genuinely new, PIT-verified information sources accumulate (such as multi-month native-PIT Deribit option-chain observations already being collected at `$0` marginal cost).

---

## 3. Phase 2 & 3 — Reusable Product Capabilities & Read-Only Deliverable

### 3.1 Audited Reusable Capabilities (No Alpha Dependency)
1. **Native-PIT Collector Integrity & Sealing (`pit_collector`):** 11-stream append-only SQLite WAL manifest, content-addressed zstd raw blobs, daily hash-chained seals, OS-level `worker.lock`, and clock offset checks.
2. **Live Market-State, Funding, Basis, OI & Deribit Telemetry (`pit_research/dataset.py`):** Exact payload extraction with strict `response_received_ms` availability provenance and quote-quality flags.
3. **Volatility Forecasting & Baseline Benchmarking (`pit_research/baselines.py`, `forward_har.py`):** Frozen `B2_Pure_HAR_RV` 1D/3D daily variance forecasts and 6 price-only comparison models.
4. **Append-Only Forecast & Outcome Reconciliation (`pit_research/forward_har.py`):** Deadline-verified daily forecast ledger, absent-slot detection, and idempotent mature outcome QLIKE/MSE/MAE scoring.
5. **Reproducible Evidence & Manifest Reporting (`BUILD_MANIFEST_SHA256.txt`, `pit_research/report.py`):** Auditable SHA-256 verification and structured JSON/Markdown artifacts.

### 3.2 Smallest Independently Useful Product Improvement Implemented
- **Deliverable:** `pit_research/market_brief.py` (with offline deterministic tests in `tests/test_market_brief.py`).
- **Why Justified Without Inventing a Dashboard/Framework:** Previously, inspecting live system state required invoking separate collector (`health`/`verify`) and forecast (`forward_har status`) commands — where `forward_har status` opened `har_rv_forward.sqlite` in read-write mode and `pit_research.report` re-decompressed every historical blob. `python -m pit_research.market_brief` provides a single, `<0.5s`, **strictly read-only** (`SQLITE_URI_MODE_RO`, zero write locks, zero mutations) unified CLI (`--format text|json`) combining:
  - Collector integrity (`PRAGMA quick_check`, `worker.lock`, latest seal day/hash, latest clock offset/RTT, per-stream `SUCCESS`/`MISSING_CAPTURE`/errors).
  - O(1) latest verified blob market-state telemetry (BTC Spot/Perp close & basis, predicted & settled funding cost in `bps/8h` and `%/yr`, Perp OI, Deribit DVOL, and option-chain quote/spread health) strictly stamped with `observed_at_utc`.
  - Read-only `HAR-RV` forward forecast summary (latest 1D/3D `rv_hat` and annualized vol `%`, absent-slot detection, mature outcome QLIKE/MSE/MAE) plus a monitoring-only `DVOL - HAR_RV` spread gauge explicitly stamped `MONITORING_METRIC_ONLY — NOT a trading signal`.

### 3.3 Live Read-Only Verification Snapshot (`2026-12-10T11:28:12Z`)
- **Native-PIT (`D:\pit_forward_evidence\btc_native_pit_v1`):** `quick_check=ok`, `worker.lock=True`, `11/11` streams active (`2,340` ok, `779` reconciled missing slots, `11` errors), `2` daily seals (`latest=2026-12-09`), clock offset `-62.5ms (±76.5ms, rtt=152.44ms)`.
  - Latest BTC 5m close: Spot `47,917.95` / Perp `47,884.40` (kline basis `-7.002 bps`); mark/index basis `-7.125 bps`; predicted funding `+0.1679 bps/8h` (`1.84%/yr`); settled funding `+0.3093 bps/8h`; OI `110,230.638 BTC`; Deribit `DVOL = 70.41%`, `1,082` option instruments (`1,029` quoted, median spread `2.43%`).
- **HAR-RV Forward (`D:\pit_forward_forecasts`):** `quick_check=ok`, `emitted=1`, `missed=0` (`recorded=0`, `absent=0`), latest emitted `2026-12-10T00:02:03.760Z` (`1D ann_vol = 95.42%`, `3D ann_vol = 97.53%`), mature outcomes `0` (first 1D outcome matures after `2026-12-11T00:05Z`).
- **Engineering vs Economics Distinction:** This tool improves operational visibility, PIT monitoring, and risk-benchmark reporting only. It makes **zero claim of trading profitability** (`ALPHA_STATUS: NO_PROMOTED_STRATEGY`, `LIVE_TRADING: DISABLED`).
