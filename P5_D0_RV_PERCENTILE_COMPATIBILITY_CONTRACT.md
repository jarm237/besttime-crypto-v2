# P5-D0 — 24H Native/Archive RV Percentile Compatibility Audit (DRAFT)

**Status:** `SPEC_DRAFT / AUDIT_NOT_EXECUTED / NO_D1_AUTHORIZATION`  
**Base:** `main@49429d1a3d02300e46653b3a2b0821ad3e0c7cf4` (P5-C2 PR #12 merged; main CI #51590549481 3/3 PASS).  
**Purpose:** decide whether/how to compare **Native-PIT current realized variance 24H** with **archive-only 49 matured non-overlapping realized-variance windows**, without confusing RV with price excursions, modifying P2/P3, reading HAR-RV outcomes, or adding UI prematurely.

## 1. Existing code evidence and terminology

- `risk_geometry._contiguous_trailing_rv` computes **288 log-return squares over 289 strictly consecutive 5m closed-bar closes** for 24H; its value is raw `realized_variance_horizon` (not annualized volatility and not excursion). `compute_realized_volatility` exposes a formatted/rounded `_metric(..., digits=8)` payload. **Never use a rounded presentation value to rank against unrounded references.**
- `p2_engine._extract_matured_non_overlapping_windows` computes historical RV as `sum(log(C_t/C_(t-1))**2)` with an immediately preceding anchor close for each strictly matured, UTC-anchored non-overlapping window. P2 percentile uses right-continuous ECDF `count(v <= current)/n * 100`; this is **descriptive**, not a calibrated probability.
- `p5_c_historical_stats.calculate_archive_only_statistics` currently publishes `historical_excursion` distributions/quantiles, and the **trailing** 24H archive RV. `49` excursion windows does **not by itself attest** `49` raw RV samples ready for arbitrary-phase ranking. P5-D0 must extract/verify an independent raw-RV reference array using the **same formula**; do not compare RV against `max_abs_excursion` or other excursion quantiles.
- `p5_c2_archive_context.VerifiedGeneration` is checksum-verified at startup and sticky-invalidates the historical sibling on path/size/mtime change. `generation_id` identifies exact pinned archive bytes and metadata. Existing archive output does not establish historical *online PIT* or per-bar Native/Archive overlap.
- Native-PIT source is captured `binance_um` `/fapi/v1/klines`, USD-M perpetual `BTCUSDT`, `5m`, trade-price last-price klines; archive source identity must be the **same**, not Binance mark/index-price klines.

## 2. Frozen temporal units and no-overlap semantics

Archive source: 21 Binance USD-M BTCUSDT 5m ZIP + 21 `.CHECKSUM`, exactly **14,400 5m bars** covering **2026-11-01T00:00:00Z inclusive to 2026-12-21T00:00:00Z exclusive** (`T0` to `T1`). No October, Dec21+ source extension, dynamic download or Native gap fill.

For a 24H RV observation, define **288 return intervals** based on **289 consecutive closes** (one preceding anchor close + 288 following 5m bars); the observation's interval is **`[window_start, window_end)`**, where `window_start` is the first 5m return's bar-open time and `window_end = window_start + 24h`.

- Each return uses `log(C_t / C_(t-1))`; the anchor bar is `window_start-5m`. The anchor's close timestamp is `window_start-1ms`; do **not** count the anchor as a historical return.
- Native comparison may begin exactly at `T1=2026-12-21T00:00:00Z` when the last archive close is the shared boundary anchor: **shared close price is permitted; shared 5m return interval is not**.
- Fail `OVERLAPPING_REFERENCE` iff Native's **first return interval** starts before `T1` (or any Native return intersects the chosen historical reference return intervals); do not reject merely because an anchor close is shared.
- Only fully closed and causally observed Native bars at the server's `CURRENT_REQUEST` as-of are eligible; publication/first-seen Native receipts remain authoritative. Negative/zero/future timestamp misuse is rejected.
- Non-overlap of windows eliminates mechanical return overlap but **does not imply 49 statistically independent samples** because volatility can cluster; 49D has sparse day-of-week coverage and coarse ~2.04 percentile point resolution.

### Structural 49-window feasibility (NOT a real-archive measurement)

Index 14,400 contiguous bar opens as `0..14399`, day = 288 bars. A complete 24H RV window starting at bar index `s` requires `s>=1` for the anchor and `s+287<14400` for all 288 returns. For any UTC 5-minute phase `p in [0,287]`, starts `s=p+288*k` satisfying these limits produce **exactly 49 windows**:

- `p=0`: valid starts at 288, 576, ..., 14,112 (49).
- `p=1..287`: valid starts at `p`, `p+288`, ..., `p+48*288` (49).

This count was checked by a **synthetic integer-index enumeration of all 288 phases**. It is a structural proof **conditional on exactly 14,400 consecutive verified valid bars**, *not* evidence of raw numeric RV parity, source validity or actual field availability. The D0 real-archive audit must validate 49 RVs/phase independently and fail on gaps, invalid closes, changed source receipts or formula differences. Do not silently promote the already reported 49 *excursion* count to the RV gate.

## 3. Mandatory alternatives and selection gate

**A — UTC-midnight-only trailing RV:** Compare the current trailing Native 24H RV only at a last-closed-bar exclusive end exactly `00:00Z`. Historical reference is the existing 49 UTC-day windows; otherwise return `INCOMPATIBLE_SERIES`. At 5m cadence only **1/288 close phases** is eligible before data-quality gates. **Not the default**, due near-always-empty dashboard.

**B — Last completed UTC day:** Compute a **separately labeled completed-session Native RV**, not the live trailing RV, for the most recent fully closed `[00:00Z,00:00Z)` UTC day. Compare with the 49 original UTC-day RV windows. Eligibility still requires Native verified 289 consecutive closed bars/anchor, no return overlap with the archive, and Native freshness; **not** categorically VALID all day. More stable but can trail the live market up to ~24h. Do not relabel the completed session as current trailing 24H.

**C — UTC 5m phase-matched reference (preferred for test, NOT yet approved):** Select phase `p = (current_native_window_end_exclusive_ms % DAY_MS) / BAR_MS`, where end-exclusive derives from the **latest verified Native close**, not wall-clock request time. At cache startup, derive 49 strictly matured 24H RV windows with the **same phase** and raw formula; retain sorted references by phase. For any `p` on the 5-minute grid, the frozen 50D archive is structurally sufficient for 49 windows; audit this against real verified bars, boundaries, and direct P2 computation before approving C.

- Candidate implementation: prefix sum of 5m `log(C_i/C_(i-1))^2` in archive memory, phase tables materialized once at startup. The subtraction of large cumulative sums must be audited against direct 288-return loops for **every phase and every window**, including rank ties and near-equal values; no silent optimization-induced rank flip. A bounded direct-sum startup fallback is acceptable if cheaper/safer than additional complexity.
- A phase-matched 24H window still contains a full 24h cycle; changing the phase can change how jumps/event boundaries are split between samples. Quantify phase sensitivity from the **same historical pinned source** without forward/outcome inspection.
- Quantify quantile/ECDF sensitivity across 288 phases with deterministic fixed RV thresholds or genuinely disjoint pseudo-current holdouts; **never silently rank a historical window against a reference set containing its own returns** and present it as independent or OOS evidence. If a holdout reduces reference n, record that reduction; do not claim n=49 in that experiment.
- **Selection decision:** D0 may choose C iff real source count/parity/phase-sensitivity and Native definition checks PASS. Otherwise choose B as an explicitly slower *completed UTC session* product, or abstain; do not add A as a default that hides most of the day. Record an explicit rationale and the actual selected policy in the D0 evidence report.

## 4. Metric definition fingerprint and data lineage

Build `metric_fingerprint = SHA256(canonical JSON with sorted keys and canonical separators)` over a **versioned semantic descriptor**, not merely a function name or short Git SHA:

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
  "boundary_policy": "TO_BE_SELECTED_BY_D0",
  "ranking": "RIGHT_CONTINUOUS_ECDF_LE"
}
```

The descriptor is **proposed**, not yet a source-code attestation: D0 must compare every field to actual Native/Archive parser, `risk_geometry` and `p2_engine` behavior and adjust/fail if inaccurate. Store `metric_fingerprint` (definition), `archive_generation_id` (data bytes), and **`phase_id`** (selected grid for C) as distinct identities. Use unrounded raw returns/variance on both sides; P2's rounded `_metric` output is for display only. Verify numeric `math.isfinite`, positive close prices, and `RV>=0` before ECDF or JSON serialization.

Historical reference count must be **the actual validated raw-RV count for selected phase**; D1 MUST NOT use a hard-coded `49` when the validated sample array contains fewer.

## 5. Exact ECDF / ties / minimum schema

Adopt current P2 semantics without changing P2 operational fields:

`rank_count = bisect_right(sorted_verified_raw_RVs, raw_native_RV)`; `effective_n=len(reference)`; `percentile=round(100 * rank_count / effective_n)` for the UI only, with the raw quotient remaining available internally for reproducibility. `<=` includes every tie; this is **right-continuous empirical rank**, not mid-rank or Weibull, a tail probability, an alpha signal, or forward calibration. Under n=49 each sample is ~2.04pp; never display spurious sub-percentage-point certainty in the UI. Tail p95 has only ~2–3 windows above it, and serial dependence further limits inference.

**Tentative optional additive D1 payload, not implemented in D0**:

```json
{
  "status": "VALID",
  "reason_code": null,
  "percentile": 67,
  "rank_count": 33,
  "effective_n": 49,
  "formula": "RIGHT_CONTINUOUS_ECDF_LE_V1",
  "boundary_policy": "UTC_PHASE_MATCHED_5M",
  "phase_id": 144,
  "metric_fingerprint": "<64-hex derived from attested descriptor>",
  "generation_id": "<current verified P5-C2 archive generation>",
  "observation_window_end_exclusive_ms": 0,
  "semantic_label": "HISTORICAL_DESCRIPTIVE_NOT_PREDICTIVE"
}
```

Numbers/phase/fingerprint above illustrate **shape only**, not an actual response or successful percentile. On any failing gate: `percentile=null`, `rank_count=null`, preserve diagnostic `reason_code`, never expose stale cached values. Keep payload bounded; do not send the full 49-value array.

## 6. Fail-closed order (inside eligible 24H, opt-in, after P5-C2 source/clock preconditions)

Honor existing P5-C2 top-level `UNAVAILABLE/ARCHIVE_CUTOFF_AFTER_REQUEST`, unsupported instrument/horizon and absent opt-in without inventing a historical reference. Within eligible comparisons, evaluate in this **deterministic priority order**:

| Priority | Status | Required behavior |
| --- | --- | --- |
| 1 | `INVALID_ARCHIVE` | P5-C2 missing/invalid/sticky-changed generation, fingerprint mismatch, source contamination. No fallback to historical values; percentile null. Distinguish `UNAVAILABLE` when P5-C2 does. |
| 2 | `INCOMPATIBLE_SERIES` | Wrong instrument/feed, cadence, metric, log/annualization/sqrt policy, selected UTC boundary/phase, hash or actual formula mismatch. Null. |
| 3 | `STALE_NATIVE` | Capture freshness exceeds effective P4 threshold, latest closed bar unavailable/mislabeled as still forming, no reliable Native as-of. Null. |
| 4 | `DISCONTINUOUS` | Not **289 consecutive verified Native closes**, missing/interpolated bar, invalid/non-positive/non-finite price or return, `NaN`/`Inf`/negative/non-finite raw RV, or similarly invalid reference values. Null. |
| 5 | `OVERLAPPING_REFERENCE` | Native's **first return interval** begins before the pinned archive cutoff or reference return interval overlap exists. Sharing only the cutoff anchor close is permitted. Null. |
| 6 | `VALID` | All gates pass, verified 49 phase-appropriate raw RV references; apply right-ECDF. |

A source that is `UNAVAILABLE` remains unavailable; do not rewrite it as `INVALID_ARCHIVE` just to fit the rank table. Precedence tests must construct **multiple simultaneous failures** (e.g. changed archive + stale Native), asserting a single reproducible status. Always reject `NaN` before `bisect_right`; Python comparisons with NaN can otherwise silently produce `rank_count=0` or another misleading rank.

For 72H: leave P5-C2 historical excursion at `INSUFFICIENT_DATA (16/20)` with no synthetic percentile. This does not authorize 72H RV ranking under this 24H-only contract.

## 7. D0 PASS checklist: source audit first, zero product change

1. **Identity & parity:** prove archive and Native are both trade-price 5m USD-M BTCUSDT using verified source identity, exact 289-close/288-return mathematics, timestamp closure, zero-volume and missing-bar handling, raw precision, and Native PIT first-seen gating. Explain any mismatches with a `BLOCKED` verdict.
2. **Real archive count:** on the exact 21 ZIP + .CHECKSUM operator archive, verify 14,400 contiguous bars and all 288 phases; report actual matured n/phase (target 49), explicit skipped/invalid counts, window start/end and complete input receipts. Do not infer this only from historical excursion count.
3. **Numeric oracle:** cross-check every raw 24H RV with direct sum and `risk_geometry`/`p2_engine` behavior; report max absolute/relative error, ties/near-ties, synthetic missing/zero-volume/NaN/Inf probes and no divergent ranks. Compare prefix-sum implementation to oracle if used; never silently waive rank mismatches.
4. **Phase choice:** explicitly compare A/B/C, quantify historical distribution sensitivity across UTC 5m phases and retain a no-self-ranking holdout methodology; choose C only if all gates pass, otherwise B with re-labeled daily value or abstain.
5. **Cutoff semantics:** test first Native return starting `T1-5m` = overlap; `T1` = allowed with common anchor; `T1+5m` = allowed; test at 00:00Z and every important phase. Source-availability and non-finite behavior fail closed.
6. **Status priority:** prove all listed statuses, simultaneous-fault priority and no old-generation fallback after sticky invalidation; validate proposed fingerprint semantics and record canonical descriptor/hash.
7. **Isolation/performance:** **D0 changes no API, React or P2/P3 fields**, no new HAR-RV access, no live orders. If field audit needs the Windows host, save original evidence and SHA outside protected roots. Keep 24H GET p95 monitoring reference ~335.70 ms and revisit trigger >500 ms for eventual D2; these are **not** newly retroactive D0 numeric PASS thresholds.
8. **Evidence report:** explicit `P5_D0_COMPATIBILITY_AUDIT=PASS/FAIL/BLOCKED`, selected boundary policy, sample counts per phase, audit code HEAD and local original receipt SHA (operator-reported unless independently materialized). A CI green fixture test is not a substitute for real 21-ZIP parity.

**Only when D0 PASS:** authorize separate D1 incremental cache/API/React work. D1 must be opt-in additive, bounded in-memory lookup (`bisect_right`), zero per-request ZIP/hash, parity of all existing Native-PIT fields, and D2 Windows field latency/invalidation regression coverage. **HAR_RV_FORWARD_EVAL_V1 remains locked/blinded. LIVE_TRADING=DISABLED.**

## 8. Explicit out-of-scope

No strategy alpha, economic forecast, OOS success claim, HAR-RV outcome review/unblinding, live orders, October/Dec21+ archive download, automatic refresh, native gap stitch or synthetic first-seen, changes to P2/P3 operational RV/price/freshness status, 72H percentile promotion, or new dashboard in D0.
