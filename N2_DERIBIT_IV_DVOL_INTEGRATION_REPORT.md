---
title: "Besttime-Crypto v2 — N2 Deribit IV / DVOL Native-PIT Integration Report"
date: "2026-12-06"
phase: "N2_DERIBIT_IV_DVOL_INTEGRATION"
smoke_evidence_root: "pit_evidence_n2_smoke"
sample_export_dir: "pit_research_exports/n2_deribit_smoke_sample"
research_cycle: "G0_v2.1a_CLOSED_NO_CANDIDATE_FOR_T1"
---

# Besttime-Crypto v2 — N2 Deribit IV / DVOL Native-PIT Integration Report

## 1. Scope & Non-Claims

This report documents **N2**, a minimal, read-only public GET integration of Deribit BTC Volatility Index (**DVOL**) and BTC Options Book Summaries into `pit_collector/` and `pit_research/`, bringing Binance Spot/Futures (Funding, OI, Klines, Premium) and Deribit Options IV/DVOL onto the same causal, as-observed PIT timeline.

- **No Research Claims:** No predictive tests, model training, backtesting, H1/H2 mechanism attribution, or economic evaluation were performed.
- **Immutability Preserved:** No prior N1 raw blob, `streams.json`, `manifest.db`, seal, or frozen G0 v2.1a content was changed. Read-only SQLite inspection can refresh the ephemeral `manifest.db-shm` sidecar timestamp; it does not append or alter evidence rows.
- **No Production Deployment:** Only one targeted ~11.8-minute live smoke test was executed on a dedicated fresh evidence root (`pit_evidence_n2_smoke`), stopped cleanly via `worker stop` (exit code `0`).

---

## 2. Source Changes (Minimal Reuse of Existing Architecture)

| File | Summary of Changes |
|---|---|
| `pit_collector/config.py` | Added `https://www.deribit.com` and exact 2 public GET paths (`/api/v2/public/get_volatility_index_data`, `/api/v2/public/get_book_summary_by_currency`) to the strict allowlist; added an exact source/host pairing and stable N1/N2 stream-ID registry; added `900s` (15m) cadence; added `Stream.resolve_params(slot_ms)` for bounded dynamic DVOL `[slot_ms - 600s, slot_ms]` query windows; added `deribit_defaults()` and `activate(..., include_deribit=False)` keeping 9-stream N1 roots backward-compatible while supporting 11-stream N2 roots. |
| `pit_collector/storage.py` | Added optional `request_params` parameter to `Storage.save()` so exact wire parameters (`start_timestamp`, `end_timestamp`) are recorded in `request_params_json`; extracted Deribit `usOut // 1000` into `exchange_event_ms`. Zero SQLite DDL changes. |
| `pit_collector/client.py` | Added `"deribit": "https://www.deribit.com"` independent per-host cooldown; sent `stream.resolve_params(slot_ms)`; added JSON-RPC application-error detection on `HTTP 200` (`error != null` → `capture_status="HTTP_ERROR"`, `error_class="JSONRPC_<code>"`, raw response body still hashed & stored) and strict result-shape checks. |
| `pit_collector/worker.py` | Added `--include-deribit` flag on `activate` CLI command. |
| `pit_research/dataset.py` | Added strict `parse_deribit_option_name()` (documented `BTC-<D|DD><MMM><YY>-<STRIKE>-<C|P>`, 08:00 UTC expiry, malformed/ambiguous records retained raw with `MALFORMED_INSTRUMENT_ID`), `deribit_dvol_btc` candle normalizer (preserving `continuation`, excluding pagination cursor from semantic revision hash, flagging `IN_PROGRESS_BAR`), and `deribit_opt_summary_btc` normalizer (retaining all raw fields, using `observed_at = response_received_ms` — never `creation_timestamp` — and flagging `MISSING_OR_INVALID_MARK_IV`, `MISSING_BID_ASK`, `CROSSED_QUOTE`, `ZERO_OPEN_INTEREST`). |
| `pit_research/features.py` | Added optional `lineage: tuple[str, ...]` to `FeatureValue` and implemented 8 new N2 features across `dvol`, `options_iv`, and `variance_spread` with prospective deterministic ATM/skew selection rules and explicit annualization contract. |
| `pit_research/report.py` | Added optional `deribit_summary` diagnostics (DVOL lag/revisions and latest option snapshot liquidity breakdown). |
| `tests/test_deribit_n2.py` | Added 11 deterministic test suites covering all 12 N2 PIT, JSON-RPC, liquidity, allowlist, cooldown, immutability, and annualization requirements. |

---

## 3. Prospective Deterministic ATM IV & Variance Spread Rules

Defined prior to inspecting live smoke feature values:
- **Single-Snapshot & Single-Expiry Discipline:** Select strictly from the latest single native `deribit_opt_summary_btc` capture (`observed_at <= decision_ms`); never mix instruments across captures or expiries.
- **Liquidity & Quote Quality Filter:** `currency == "BTC"`, valid parsed option ID, `expiry_ms > observed_at`, `0 < mark_iv <= 500`, `underlying_price > 0`, `bid_price > 0`, `ask_price >= bid_price`, relative bid-ask spread `(ask - bid) / mid <= 0.35`, `open_interest >= 1.0` BTC, and a present `creation_timestamp` with `0 <= observed_at - creation_timestamp <= 600s`. Missing or future-dated freshness timestamps are rejected from IV selection but retained in raw evidence and normalized records.
- **Tenor & Strike Selection:**
  - `atm_iv_7d`: single expiry closest to `7.0d` inside `[4.0d, 11.0d]`; ATM strike minimizing `|ln(K/F)| <= 0.07` (preferring C+P pair average; single-side fallback `<= 0.05`); exact selected option instrument IDs preserved in `lineage`.
  - `atm_iv_30d`: single expiry closest to `30.0d` inside `[20.0d, 45.0d]`; same ATM strike rule.
  - `iv_skew_proxy`: comparable liquid OTM Put (`ln(K/F) ∈ [-0.15, -0.03]`) and OTM Call (`[+0.03, +0.15]`) with `|abs(m_p) - abs(m_c)| <= 0.05` in the same selected expiry (`put_iv - call_iv`).
- **Variance Spread Proxy (`iv2_minus_lagged_rv_1d`):**
  - `dvol_level` (annualized percentage) converted to decimal annualized variance `(dvol_level / 100.0)^2`.
  - Lagged `perp_rv_1d` (288 finalized 5m squared log returns observed `<= decision_ms`) annualized by `365.0`.
  - Formula: `(dvol_level / 100.0)^2 - 365.0 * perp_rv_1d`. Explicitly labeled as a **descriptive variance-spread proxy only**, not a validated variance risk premium estimate.

---

## 4. Offline Test Suite Results

All **52/52** offline tests pass in the final audit (`pytest -q` on `2026-12-06`):
- `tests/test_acceptance.py`: **22/22 PASS**
- `tests/test_audit_regressions.py`: **13/13 PASS**
- `tests/test_pit_research.py`: **6/6 PASS**
- `tests/test_deribit_n2.py`: **11/11 PASS** (covering all 12 Phase N2.5 scenarios)

---

## 5. Targeted Live Deribit Smoke Results (`pit_evidence_n2_smoke`)

- **Activation UTC:** `2026-12-06T03:20:32.761Z` (all 11 streams: 9 Binance + 2 Deribit; `config_sha256`: `0979f702d20183436fe3038b3c5f77c6daae4f6d94885bd59a04fb4964c7b540`)
- **Live Window:** `03:20:35Z` to `03:32:29Z` (**11m 45s**), terminated cleanly via `python -m pit_collector.worker stop --root .\pit_evidence_n2_smoke --wait-s 30` (worker logged `Stopped gracefully; append-only evidence retained` and exited **`0`**).
- **Resolution Confirmation:** Live pre-probe confirmed `resolution="300"` is rejected by Deribit (`HTTP 400`, `JSON-RPC -32602 unsupported resolution`), while `resolution="60"` (1-minute candles) is supported (`HTTP 200`). `deribit_dvol_btc` uses `resolution="60"` over a 10-minute overlapping window (`window_s=600`).
- **Overall Integrity:** `11/11` captures `SUCCESS` (`HTTP 200`), `0` errors, `0` schema drift, `0` orphan blobs, `0` missing blob references, `worker.py verify` exit `0` (`blobs: 11`).
- **Independent Final Read-Only Audit:** SQLite `PRAGMA integrity_check` returned `ok`; rebuilding the dataset with full raw-blob SHA-256 verification returned the same `1,290` canonical records and the same feature readiness counts without modifying the evidence root.

### 5.1 Live Deribit Endpoint Telemetry

| Stream ID | Captures | HTTP | RTT (ms) | Raw Bytes | Zstd Bytes | Compression | Schema Fingerprint | Drift |
|---|---:|---:|---:|---:|---:|---:|---|---:|
| `deribit_dvol_btc` | 3 / 3 | 200 | 635.94–3,869.69 | 564–578 | 238–247 | 2.34–2.37× | `ebcee14e...fcb30085` | 0 |
| `deribit_opt_summary_btc` | 1 / 1 | 200 | 1,842.79 | 682,716 | 74,758 | **9.13×** | `18507179...97ce0428` | 0 |

*(Deribit responses returned `content-type: application/json` and `date` headers with no `x-ratelimit-*` headers exposed on public GET endpoints. Exact `start_timestamp`/`end_timestamp` were recorded in `captures.request_params_json` for all 3 DVOL captures.)*

### 5.2 Live Option Snapshot & DVOL Quality Summary (`2026-12-06T03:31:43.841Z`)

- **`deribit_dvol_btc`:** `20` unique finalized 1-minute candles (`0` revisions, `median_lag_s = 226.968s` across initial 10m lookback + 2 subsequent 5m cycles).
- **`deribit_opt_summary_btc`:** **`1,246`** BTC option instruments normalized across 12 expiries (`0.19d` to `292.19d`), **`1,246/1,246`** valid `mark_iv`, **`0`** malformed instrument names, **`0`** crossed quotes, `46` missing bid/ask, `135` zero open interest.
- **Read-Only Performance:** `build_dataset` (`1,290` records, full blob SHA-256 verification): **`47.04 ms`**; `as_of` query: **`0.21 ms`**; 77-feature computation: **`1.99 ms`**.

---

## 6. N2 Feature Readiness on Live Smoke (`2026-12-06T03:31:43.841Z`)

| Feature | Group | Status | Value | Lineage / Reason |
|---|---|---|---:|---|
| `dvol_level` | `dvol` | `READY` | `94.94` (%) | `deribit_dvol_btc:BTC:60:1796527740000` (`03:29:00Z` finalized 1m bar) |
| `dvol_change_1h` | `dvol` | `FEATURE_NOT_READY_INSUFFICIENT_HISTORY` | `null` | Series starts `03:10:00Z` (11m smoke < 1h lookback) |
| `dvol_change_1d` | `dvol` | `FEATURE_NOT_READY_INSUFFICIENT_HISTORY` | `null` | Series starts `03:10:00Z` (11m smoke < 24h lookback) |
| `atm_iv_7d` | `options_iv` | `READY` | `119.68` (%) | `BTC-11DEC26-44000-C`, `BTC-11DEC26-44000-P` (`tte=5.19d`, `und=44234.58`, `\|ln(K/F)\|=0.0053`) |
| `atm_iv_30d` | `options_iv` | `FEATURE_NOT_READY_COVERAGE_GAP` | `null` | No BTC expiry in `[20d, 45d]` on `2026-12-06` (closest expiries: `25DEC26` at `19.19d` and `29JAN27` at `54.19d`) |
| `iv_term_spread_30d_7d` | `options_iv` | `FEATURE_NOT_READY_COVERAGE_GAP` | `null` | Requires both `atm_iv_7d` and `atm_iv_30d` READY |
| `iv_skew_proxy` | `options_iv` | `READY` | `27.71` (pts) | `BTC-11DEC26-40000-P`, `BTC-11DEC26-49000-C` (`put_lm=-0.1006`, `call_lm=+0.1023`, `asym=0.0017`) |
| `iv2_minus_lagged_rv_1d` | `variance_spread` | `FEATURE_NOT_READY_INSUFFICIENT_HISTORY` | `null` | `perp_rv_1d` not ready in 11m smoke (requires 24h finalized klines) |

---

## 7. Sample Dataset Provenance (Outside Evidence Roots, Git-Ignored)

Exported to `pit_research_exports/n2_deribit_smoke_sample/`:
- `canonical_observations.jsonl`: `1,278` non-duplicate observations (`1,984,424 bytes`, SHA-256 `c7bf2685b50067633a7423166c81f129100e15f6809e98c5aea2cec495bbb834`)
- `feature_snapshot.json`: all `77` features (`12 READY`, `63 INSUFFICIENT_HISTORY`, `2 COVERAGE_GAP`; SHA-256 `1bb7fa70c586d5d6fcd1e22d9405af40b6032cc6d9ab7e7e30686b4c29c1e249`)
- `dataset_manifest.json`: provenance & digest index
- Export schema: `pit-research-n2-1.0`

---

## 8. Remaining Data-Quality Limitations

1. **Deribit Monthly Expiry Calendar Gaps Around 30d:** On `2026-12-06`, Deribit's listed BTC expiries jumped from `25DEC26` (`19.19d`) to `29JAN27` (`54.19d`), leaving a real 35-day gap between monthly expiries. Under the prospective `[20d, 45d]` single-expiry rule, `atm_iv_30d` and `iv_term_spread_30d_7d` will periodically emit `FEATURE_NOT_READY_COVERAGE_GAP` near 5-week monthly transitions unless a prospective constant-maturity variance-interpolation policy is explicitly registered and audited in a future research protocol.
2. **Storage Growth of `deribit_opt_summary_btc`:** Each 15-minute snapshot compresses to ~`74.8 KiB` zstd (~`7.2 MiB/day`, ~`2.6 GiB/year`), which is manageable for Phase 1–2 single-asset BTC collection but should be factored into off-host backup retention.
3. **Multi-Day Native Accumulation Required:** Full `dvol_change_1d`, `iv2_minus_lagged_rv_1d`, and joint Binance+Deribit volatility studies require multi-week prospective native collection after production blockers (`CLOCK_SYNC`, `OFF_HOST_REPLICATION`, release commit approval) are resolved.
