# P5-D0 — Final Compatibility & Field Evidence Report (2026-12-29)

> - **Document State:** `DRAFT_FOR_PR13_REVIEW / D0_FINAL_REPORT_PENDING_SIGNOFF / NOT_YET_CLOSED`
> - **Target Workstream:** PR #13 (`research/p5-d0-rv-percentile-contract`, Draft; archive baseline `416f1170` CI `#51667553445` 3/3 PASS; Gate 5/6 proofs `969cf2e1` CI `#52578715089` 3/3 PASS; finality/generation_id/underflow remediation `171da350` CI `#52584406287` 3/3 PASS; final P2 archive reference-type validation fix without `float()` pre-coercion submitted for final sign-off)
> - **Reference Contract:** `P5_D0_RV_PERCENTILE_COMPATIBILITY_CONTRACT.md@416f11704d1c75208b5b6bb3f9934465be501f75`
> - **Selected Boundary Policy (Recommended by D0):** **Policy C — `UTC_PHASE_MATCHED_5M` with startup direct-loop precomputation** (prefix-sum permanently rejected)
> - **Attested Policy C `metric_fingerprint` (`SHA-256`):** `449eefbe9e5bdaa63cd258909f78ac50a691b0e417c620632d0b5cc49f2271bd`
> - **Evidence Provenance Disclosure:** All Windows field receipts referenced below (`f3cd3ca5...`, `460e4f79...`, `816c7b06...`, `a4846f28...`) remain outside Git and are classified as **operator-reported field evidence** (not independently re-hashed by GitHub CI from raw local bytes).

---

## 0. Current Governance & Gate Snapshot (No Auto-Promotion)

This report consolidates completed archive and Native-PIT field evidence for PR #13 review. It **does not** automatically close P5-D0, merge PR #13, authorize P5-D1, approve reconstructed product UI/API, access HAR-RV outcomes, or enable live trading.

| Gate / Control | Current State | Notes |
| --- | --- | --- |
| `NATIVE_COVERAGE` | `PASS_386_BARS` | Uninterrupted post-cutoff run `[2026-12-28T08:50:00Z, 2026-12-29T17:00:00Z)` (`98` eligible 289-bar windows) |
| `NATIVE_FIELD_EVIDENCE` | `PASS_OPERATOR_REPORTED` | Receipt `a4846f28...`; `134/134` SHA blobs, `0` finality/P4 divergence, `MARKET_LINKED / RV VALID` |
| `NATIVE_RV_PARITY` | `PASS_98_OF_98_ZERO_ULP` | Direct 288-term loop == `risk_geometry._contiguous_trailing_rv` (`0.0` abs err, `0 ULP`) across all 98 windows |
| `ARCHIVE_21ZIP_PRECHECK` | `PASS_OPERATOR_REPORTED` | Receipt `f3cd3ca5...`; `14,400` bars, `288 × 49 = 14,112` direct RVs, `0` kernel/ECDF mismatches; **prefix-sum REJECTED** (`20,568` rank disagreements) |
| `D0_SELECTED_POLICY` | `C_DIRECT_PRECOMPUTE_RECOMMENDED` | `UTC_PHASE_MATCHED_5M` with startup direct-loop precomputation (`33.667 ms` diagnostic) |
| `D0_METRIC_FINGERPRINT` | `ATTESTED_FOR_REVIEW` | `449eefbe9e5bdaa63cd258909f78ac50a691b0e417c620632d0b5cc49f2271bd` (distinct from placeholder `efa0ae47...`) |
| `D0_FINAL_REPORT` | `PENDING_REVIEW` | Awaiting reviewer verification and explicit owner sign-off |
| `P5_D0_COMPATIBILITY_AUDIT` | `BLOCKED` | Pending reviewer verification of follow-up Gate 5/6 synthetic research proofs and explicit owner policy/sign-off; **Native field coverage/parity is no longer the blocker**. This is the required PASS/FAIL/BLOCKED D0 audit verdict, distinct from the historical archive-only CLI verdict. |
| `P5_D0_OVERALL` | `NOT_YET_CLOSED` | Formal verdict transition requires owner/reviewer sign-off on PR #13 |
| `PR13` | `OPEN_DRAFT_UPDATED_FOR_RE_REVIEW` | Draft PR #13 updated with this report + Gate 5/6 research-only proofs (`969cf2e1` + follow-up remediation) |
| `P5_D1` | `NOT_AUTHORIZED` | Requires separate explicit authorization after D0 closure |
| `RECONSTRUCTED_PRODUCT` | `NOT_APPROVED` | Independent from D0 Native; governed separately by `RECONSTRUCTED_CONTEXT_SOURCE_CONTRACT_V1.md` on `main@c7350ad0` |
| `HAR_RV_OUTCOMES` | `NO_ACCESS` | Blinded through `2027-06-13T00:30:00Z`; zero reads |
| `LIVE_TRADING` | `DISABLED` | Read-only research/diagnostic evidence only |

---

## 1. Sealed Native-PIT Recovery & Parity Evidence (`2026-12-29`)

### 1.1 Receipt Identity & Scope
- **Evidence Classification:** `OPERATOR_REPORTED_FIELD_EVIDENCE` (read-only Windows run against local Native-PIT store, zero network calls, zero archive re-run, zero HAR-RV reads, zero DB/repo writes).
- **Receipt Schema:** `p5-d0-native-coverage-and-parity-v1`
- **Receipt `SHA-256`:** `a4846f28329e99275e0460f69fa2535a6ca45a3064eddc9e90a85f3f0d062216` (independently verified on Windows via `Get-FileHash`)
- **Audit Inspection Timestamp (`as_of_utc`):** `2026-12-29T17:01:59.464Z` (`as_of_ms = 1798563719464`)
- **Canonical Source Identity:**
  - `venue = "binance_um"`
  - `instrument_type = "usd_m_perpetual"`
  - `symbol = "BTCUSDT"`
  - `feed = "TRADE_PRICE_KLINES"`
  - `interval = "5m"` (`300,000 ms`)
  - `source_endpoint = "/fapi/v1/klines"`
  - `request_params = {"interval": "5m", "limit": 15, "symbol": "BTCUSDT"}`
- **Repository Identity at Audit Time:** `main@c7350ad0f964b0eecee89d76cbca542b16841fad` (tracked working tree clean); PR #13 ref untouched at `416f11704d1c75208b5b6bb3f9934465be501f75`.
- **Database Health:** `PRAGMA quick_check = ["ok"]` (read-only `?mode=ro`, `PRAGMA query_only=ON`).

### 1.2 Coverage, Continuity, Integrity & Finality (`2026-12-21T00:00:00Z` → `2026-12-29T17:01:59.464Z`)
- **Captures Audited:** `282` rows scanned up to `as_of_utc` (`134` `SUCCESS / NATIVE_REALTIME`, `147` historical `MISSING_CAPTURE / GAP_RECONCILED`, `1` historical `TIMEOUT / NATIVE_LATE`; **0** new gaps or timeouts across 31 consecutive hourly captures during the recovery cycle).
- **Blob & Schema Integrity:** `134/134` raw blobs `SHA-256` verified (`0` failures, `0` schema drift, `0` clock-invalid captures, `0` invalid kline rows, `0` canonical `load_native_pit_bars()` parity mismatches, `0` Native–Native 7-field Decimal `VALUE_MISMATCH`, `0` `FORMAT_ONLY`).
- **P4 Loader vs. Strict Finality (`request_started_ms > close_time_ms`):**
  - `bars_seen_in_unfinalized_capture_count = 0`
  - `unresolved_unfinalized_bars_in_p4_only_count = 0`
  - `bars_with_first_seen_shifted_to_later_finalized_capture_count = 0`
  - Zero divergence between existing P4 `load_native_pit_bars()` and strict finalized-capture selection across the entire post-cutoff span.
- **Uninterrupted Contiguous Post-Cutoff Run (Half-Open Interval Semantics):**
  - **Interval:** **`[2026-12-28T08:50:00.000Z, 2026-12-29T17:00:00.000Z)`** — **`386` consecutive closed 5m bars** (`32h 10m`).
  - **Explicit Endpoint Convention:** `2026-12-29T17:00:00.000Z` is strictly **end-exclusive**; the final included bar opened at **`2026-12-29T16:55:00.000Z`** and closed inclusively at **`2026-12-29T16:59:59.999Z`** (consistent with P2 `snapshot_last_closed_bar_utc` and confirming the `17:00:00Z` forming bar was excluded at `17:01:59.464Z`).
  - **Eligible 289-bar Native Windows (all strictly post-cutoff, zero archive overlap):** **`98` windows** (identical under both P4 loader and strict finality).

### 1.3 Latest Eligible 289-Bar Native Window (`phase_id = 204`) & Targeted RV Parity (`98/98` PASS)
- **Window Geometry:**
  - Anchor bar open: `2026-12-28T16:55:00.000Z` (`1798476900000`) — independently captured in Native-PIT, strictly post-cutoff (`>= 2026-12-21T00:00:00Z`).
  - 288-return interval: `[2026-12-28T17:00:00.000Z, 2026-12-29T17:00:00.000Z)` (`phase_id = (17 * 60) / 5 = 204`), `bar_count = 289`, `return_count = 288`, `zero_volume_bar_count = 0`, `no_overlap_with_archive = true`.
- **Causal First-Seen & Freshness (Proving Realtime Native Collection, Not Multi-Hour Retroactive Dump):**
  - `min_first_seen_utc = 2026-12-28T17:01:16.381Z`, `max_first_seen_utc = 2026-12-29T17:01:16.765Z <= as_of_utc (2026-12-29T17:01:59.464Z)`.
  - `latest_closed_bar_age_ms = 119,465 ms` (~1m 59.5s <= `900,000 ms` → **`FRESH`**).
  - Supplied by **`25` distinct `NATIVE_REALTIME` hourly captures** (`max_bars_from_single_capture = 12`); `first_seen - close_time` lag across all 289 bars: `min = 75.3s`, `p50 = 26.3m`, `p95 = 56.3m`, `max = 56.3m` (`289/289` bars <= 60m, `0` bars > 60m). These are capture-availability lag diagnostics, **not** proof that every bar was available immediately at close.
- **Targeted Native-vs-P2 Direct RV Parity Results:**
  - **All `98/98` eligible 289-bar windows:** `window_mismatches = 0`; direct 288-term left-to-right loop (`acc += r * r`) vs `pit_research.risk_geometry._contiguous_trailing_rv`: **`max_abs_err = 0.0`**, **`max_ulp = 0`** (exact IEEE-754 bit-for-bit parity); vs `math.fsum` diagnostic: `max_abs_err = 7.589415207398531e-19`, `max_ulp = 7`.
  - **Latest window (`phase_id = 204`):**
    - `direct_raw_rv = 0.0005617328760261484` (`sqrt(RV) = 0.023700904540252223` ≈ `2.3701%` 24H unannualized vol).
    - `risk_geometry._contiguous_trailing_rv = 0.0005617328760261484` (`0.0` abs err, `0 ULP`).
    - `math.fsum` diagnostic = `0.0005617328760261484` (`0.0` abs err, `0 ULP`).
    - `compute_realized_volatility`: `status = VALID`, rounded 8d = `0.00056173` (`matches_direct_8d = true`).
    - **End-to-end `p2_engine` (`load_shared_market_snapshot` + `build_market_risk_brief`):**
      - At live `as_of_utc = 2026-12-29T17:01:59.464Z`: `assessment_scope = MARKET_LINKED`, `abstention_reasons = []`, `snapshot_last_closed_bar_utc = 2026-12-29T16:59:59.999Z`, `snapshot_digest = snap_985b3a8923f3a4393b0e438e576527b85b6c9eeccfec383ae14a6aebd95405fe`, `rv_block_status = VALID`, `rv_block_rounded_8d = 0.00056173` (`matches_direct_rounded_8d = true`).
      - At `max_first_seen = 2026-12-29T17:01:16.765Z`: `assessment_scope = MARKET_LINKED`, `snapshot_last_closed_bar_utc = 2026-12-29T16:59:59.999Z`, `snapshot_digest = snap_6b3709ec37a7ad17f5b0e7d681d984e72b1d319e653df2830cf2fb9353830091`, `rv_block_status = VALID`, `rv_block_rounded_8d = 0.00056173` (`matches_direct_rounded_8d = true`).

---

## 2. Canonical `metric_fingerprint` Attestation for Policy C

Using the exact **19-key canonical descriptor** frozen in `P5_D0_RV_PERCENTILE_COMPATIBILITY_CONTRACT.md@416f1170` with `boundary_policy` instantiated to `"UTC_PHASE_MATCHED_5M"`:

```json
{
  "version": "rv24h-comparability-v1",
  "venue": "binance_um",
  "instrument_type": "usd_m_perpetual",
  "symbol": "BTCUSDT",
  "feed": "TRADE_PRICE_KLINES",
  "source_endpoint": "/fapi/v1/klines",
  "bar_interval_ms": 300000,
  "time_semantics": "UTC_5M_OPEN_AND_EXCLUSIVE_END_FULLY_CLOSED",
  "return": "LOG_CLOSE_OVER_PREVIOUS_CLOSE",
  "statistic": "SUM_288_SQUARED_LOG_RETURNS_RAW_VARIANCE",
  "sample_bars": 289,
  "return_count": 288,
  "normalization": "NONE",
  "annualization": "NONE",
  "sqrt": false,
  "zero_volume_bars": "ALLOW_IF_VALID_CLOSED_POSITIVE_OHLC_AND_CONTIGUOUS",
  "missing_bars": "REJECT_NO_INTERPOLATION",
  "boundary_policy": "UTC_PHASE_MATCHED_5M",
  "ranking": "RIGHT_CONTINUOUS_ECDF_LE"
}
```

### Canonical Serialization & SHA-256
- **Serialization Rule:** `json.dumps(descriptor, sort_keys=True, separators=(",", ":"), ensure_ascii=False)` encoded as UTF-8.
- **Canonical Compact JSON String:**
  `{"annualization":"NONE","bar_interval_ms":300000,"boundary_policy":"UTC_PHASE_MATCHED_5M","feed":"TRADE_PRICE_KLINES","instrument_type":"usd_m_perpetual","missing_bars":"REJECT_NO_INTERPOLATION","normalization":"NONE","ranking":"RIGHT_CONTINUOUS_ECDF_LE","return":"LOG_CLOSE_OVER_PREVIOUS_CLOSE","return_count":288,"sample_bars":289,"source_endpoint":"/fapi/v1/klines","sqrt":false,"statistic":"SUM_288_SQUARED_LOG_RETURNS_RAW_VARIANCE","symbol":"BTCUSDT","time_semantics":"UTC_5M_OPEN_AND_EXCLUSIVE_END_FULLY_CLOSED","venue":"binance_um","version":"rv24h-comparability-v1","zero_volume_bars":"ALLOW_IF_VALID_CLOSED_POSITIVE_OHLC_AND_CONTIGUOUS"}`
- **Attested Policy C `metric_fingerprint` (`SHA-256`):**
  `449eefbe9e5bdaa63cd258909f78ac50a691b0e417c620632d0b5cc49f2271bd`
- **Placeholder Descriptor Hash (for contrast only — `boundary_policy = "TO_BE_SELECTED_BY_D0"`):**
  `efa0ae478c6d67607bad7bc7614ee5baac2a5b0474d1ac7015a10cf542aed56a` *(never used as the selected Policy C fingerprint)*.

### Code-Behavior Attestation Summary
The exact 19 descriptor keys were reconciled against the applicable code, archive audit and D0 **research policy** on `main@c7350ad0` and PR #13 `416f1170`. This is a semantic-descriptor attestation, **not a claim that all 19 fields are enforced by the existing Native-PIT loader** (in particular `boundary_policy`, ranking, strict capture finality and zero-volume policy have distinct owners):
- `native_pit_bars.py`: selects `binance_um` `/fapi/v1/klines` (`BTCUSDT`, `5m`) with `close_time_ms = open_time_ms + 299999`, `close_time_ms < as_of_ms`, and `close_time_ms <= response_received_ms`. The constructed `risk_geometry.OhlcBar` validates finite, positive, bounded OHLC. **`OhlcBar` contains no volume field**, and the P4 loader does **not** impose `request_started_ms > close_time_ms`; the archive-side zero-volume retention policy is checked by the archive audit; this Native window contains zero observed zero-volume bars, so it cannot independently exercise the Native zero-volume case. Strict Native finalized-capture parity is supported by the operator-reported field audit, not by the P4 loader alone.
- `archive_verified.py` & `p5_d0_rv_phase_audit.py`: checksum-first 21-ZIP loader (`14,400` contiguous 5m trade-price bars, `0` zero-volume drops, no interpolation), direct 288-term `rv += r * r` raw variance (unnormalized, unannualized, `sqrt = false`), and `bisect_right` right-continuous ECDF `<=`.
- `risk_geometry._contiguous_trailing_rv` & `p2_engine.py`: identical 289-close / 288-return direct loop (`0 ULP` across `14,112` archive windows and `98/98` live Native windows).

---

## 3. Technical Policy Selection: Why Policy C (Direct Startup Precompute)

| Alternative | Assessment in D0 | Decision |
| --- | --- | --- |
| **A — UTC-midnight-only trailing RV** | Eligible on only `1/288` 5m phases (`00:00Z`), leaving the dashboard empty >99.6% of the day. | **REJECTED** |
| **B — Last completed UTC day** | Avoids phase grid, but trails live trailing 24H RV by up to ~24h and cannot be labeled current trailing 24H RV. No longer needed as a coverage fallback now that Native-PIT has `386` contiguous bars (`98` valid 289-bar windows). | **NOT SELECTED** |
| **C — UTC 5m phase-matched reference (`UTC_PHASE_MATCHED_5M`), direct startup precomputation** | Compares live trailing 24H Native RV against 49 strictly matured non-overlapping archive windows at the exact same 5m phase (`288/288` phases verified at `effective_n == 49`; `14,112/14,112` direct RVs match P2 with `0` mismatches; `42,336/42,336` direct ECDF probes match oracle with `0` mismatches; `98/98` live Native windows match `risk_geometry` with `0 ULP`; direct startup table precomputation takes only **`33.667 ms`**, combined with 21-ZIP load **`213.911 ms`**). | **RECOMMENDED FOR D0 SELECTION** |
| **Prefix-sum subtraction optimization** | Produced **`20,568` rank disagreements out of `42,336` probes** (`max_abs_prefix_diff = 1.53e-16`, `max_rel_prefix_diff = 4.89e-13`) against direct accumulation. | **PERMANENTLY REJECTED** |

---

## 4. Linked Evidence Chain & §7 D0 Acceptance Checklist Reconciliation

### 4.1 Complete Operator-Reported Receipt Chain (All Stored Outside Git & Protected Roots)
1. **21-ZIP Real Archive & 288-Phase Audit (`2026-12-25`):**
   - Receipt `SHA-256`: `f3cd3ca58ba9f95e64425afdc4917956d57898ba9c2fc7385d223d4350f1a3e5` (`git_head = 416f11704d1c75208b5b6bb3f9934465be501f75`, `script_git_blob_id = 232ca0ca69985963662ab95c4a55c836ca86a030`, `audit_exit_code = 0`).
   - Result: `archive_precheck = PASS`, `21/21` ZIP + `.CHECKSUM`, `14,400` bars, `14,399` returns, `288/288` phases at exact `effective_n = 49`, `14,112` windows `0` kernel/P2 mismatches, `42,336` ECDF probes `0` oracle mismatches, `prefix_eligible_for_d1 = false` (`20,568` rank disagreements), synthetic missing-bar matrix 6/6 exact match.
2. **Initial Native Parity Probe & Direct Startup Timing (`2026-12-25`):**
   - Receipt `SHA-256`: `460e4f7918e3fbeef74ea596d9cfc6e8a436d42b31a14d3b568b090c335e938d` (`git_head = 416f1170`).
   - Result: documented initial post-cutoff sleep gap + cross-cutoff overlap probe (`2026-12-21T12:00Z`) + direct-only startup precompute diagnostic (`archive_load_21_zips_ms = 180.244 ms`, `direct_288x49_precompute_only_ms = 33.667 ms`, `combined = 213.911 ms`).
3. **Pre-Recovery Native Coverage Preflight (`2026-12-28`):**
   - Receipt `SHA-256`: `816c7b06cded9862a421d7e2095818fc846ad358f4841e9211361796571ed44b` (`main@c7350ad0`).
   - Result: confirmed `103/103` SHA PASS and `0` finality divergence, isolating nightly sleep (`218/289` max run) as the sole coverage blocker.
4. **Post-Recovery Native Coverage & Targeted P2 RV Parity (`2026-12-29`):**
   - Receipt `SHA-256`: `a4846f28329e99275e0460f69fa2535a6ca45a3064eddc9e90a85f3f0d062216` (`main@c7350ad0`, `PR #13` untouched at `416f1170`).
   - Result: **`386` contiguous bars**, **`98/98` eligible 289-bar windows**, **`0 ULP`** direct-vs-`risk_geometry` parity, `134/134` SHA blobs, `0` finality/P4 divergence, live `p2_engine` `MARKET_LINKED / RV VALID`.
5. **Phase-204 Reference Summary Note (No 21-ZIP Re-Run Performed):**
   - In the already-audited archive receipt `f3cd3ca5...`, `phase_rows[204]` records `effective_n = 49`, `first_return_open_ms = 1793552400000` (`2026-11-01T17:00:00Z`), `last_return_end_exclusive_ms = 1797786000000` (`2026-12-20T17:00:00Z`), `full_p50_raw = 0.0009155289460788907`, `full_p90_raw = 0.0028694909092657327` (with `direct_bisect_oracle_mismatches = 0` verified across all 288 phases including `p=204`).
   - Because `f3cd3ca5...` stores per-phase quantiles rather than the raw 49-element vector for `p=204`, a standalone single-phase ECDF lookup of `0.0005617328760261484` was **not** executed so as to strictly honor the "do not re-run 21 ZIP" boundary (qualitatively, `0.00056173 < full_p50_raw = 0.00091553`; **no exact rank or percentile for this live window is claimed**).

### 4.2 §7 D0 Checklist Reconciliation

| §7 Checklist Item | Status | Evidence Reference |
| --- | --- | --- |
| **1. Identity, finality & Native-vs-P2 parity** | **PASS (operator-reported)** | Receipt `a4846f28...` (`134/134` SHA, `0` finality delta, `98/98` windows `0 ULP`, `p2_engine` `MARKET_LINKED / RV VALID`) |
| **2. Real 21-ZIP archive count (`14,400` bars, `288 × 49`)** | **PASS (operator-reported)** | Receipt `f3cd3ca5...` (`all_288_exact_49 = true`, synthetic missing-bar matrix 6/6 exact match) |
| **3. Numeric oracle (`14,112` windows, `42,336` probes, prefix-sum gate)** | **PASS (direct) / REJECTED (prefix-sum)** | Receipt `f3cd3ca5...` (`0` direct/P2/ECDF mismatches; `20,568` prefix disagreements → prefix-sum disqualified) |
| **4. Boundary policy selection (A/B/C + 47-core sensitivity)** | **POLICY C DIRECT-PRECOMPUTE RECOMMENDED** | Receipt `f3cd3ca5...` (`49`-window + `47`-core + midnight seam reported) + §3 rationale above |
| **5. Cutoff & non-overlap semantics (`T1 = 2026-12-21T00:00Z`)** | **FIELD_PROBES_OPERATOR_REPORTED + SYNTHETIC_CONTRACT_PROOFS_PENDING_REVIEW** | Field probes: receipt `460e4f79...` (`2026-12-21T12:00Z` overlap probe) and receipt `a4846f28...` (`98` post-cutoff windows). Synthetic research-contract boundary matrix (`T1-5m`, `T1` with independent Native anchor vs copied/missing anchor, `T1+5m`, `2026-12-21T12:00Z`, earliest end-exclusive `2026-12-22T00:00Z`, 1ms inclusive/exclusive `23:59:59.999Z` vs `00:00:00.000Z`) executed in `tests/test_p5_d0_rv_phase_audit.py` (`969cf2e1` CI `#52578715089` 3/3 PASS + follow-up commit). Proves research contract logic only — **not** a D1 runtime evaluator/cache implementation. |
| **6. Status priority, simultaneous faults & `metric_fingerprint`** | **FINGERPRINT_VERIFIED + SYNTHETIC_CONTRACT_PROOFS_COMPLETE_PENDING_SIGNOFF** | §2 Policy C descriptor SHA (`449eefbe...`) independently verified and unit-tested against placeholder (`efa0ae47...`). Pure research evaluator `evaluate_d0_native_rv_percentile()` + `ResearchArchiveReferenceStore` tested across all 6 priority levels, simultaneous faults, `UNAVAILABLE` preservation, 3-call sticky invalidation, `NaN`/`Inf`/negative guards, strict non-coercing reference type checks (`bool`/`str`/`None` rejected), `request_started_ms` Native capture finality, `generation_id` validation, and extreme close ratio underflow/overflow (`171da350` CI `#52584406287` 3/3 PASS + final reference-type fix). Proves research contract logic only — **not** D1 runtime/API/UI implementation. |
| **7. Isolation & performance bounds** | **PASS** | Zero P2/P3/API/UI changes in D0, zero HAR-RV reads, `LIVE_TRADING = DISABLED`, direct startup precompute `33.667 ms` (`213.911 ms` total with 21-ZIP load) |
| **8. Final D0 Evidence Report & Owner Sign-Off** | **PENDING REVIEW** | This report drafted for PR #13 review; formal D0 closure and any future D1 authorization remain gated on explicit owner sign-off |

---

## 5. Next Steps (Explicit Authorization Required)

1. After reviewer/owner approval to submit a **draft evidence update**, commit this report as `P5_D0_FINAL_EVIDENCE_REPORT_2026-12-29.md` (and, if separately approved, a compatible Policy C selection note) to Draft **PR #13** (`research/p5-d0-rv-percentile-contract`). Publishing the report does not authorize D0 closure, merge, or implementation. Do not overwrite or reinterpret the archived CLI receipt, which was emitted while Native field parity was unavailable.
2. Keep **PR #13** Draft until updated CI passes, Gate 6 precedence/invalidated-cache behavior has appropriate executable or equivalent reviewed evidence, and reviewer/owner formally signs off on `P5_D0_COMPATIBILITY_AUDIT = PASS (Policy C direct-precompute, operator-reported field evidence)`. Until then, the explicit D0 audit verdict remains **`BLOCKED`**, with Native coverage/parity separately PASS.
3. Keep **`P5_D1 = NOT_AUTHORIZED`**, **`RECONSTRUCTED_PRODUCT = NOT_APPROVED`**, **`HAR_RV_OUTCOMES = NO_ACCESS`**, and **`LIVE_TRADING = DISABLED`** unchanged until separate explicit decisions are issued.
