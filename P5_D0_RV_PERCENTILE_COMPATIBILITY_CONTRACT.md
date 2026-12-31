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
- Native comparison may begin exactly at `T1=2026-12-21T00:00:00Z` when the last archive close is the shared boundary anchor: **shared close price is permitted; shared 5m return interval is not**. **However, the Native anchor must itself be independently available and verified through Native-PIT first-seen/capture receipts; never copy the archive's final close into Native-PIT to manufacture the 289th Native price.**
- Fail `OVERLAPPING_REFERENCE` whenever Native's **first return interval** starts before the **global pinned archive cutoff `T1`**, regardless of whether the *chosen phase-specific 49 reference return windows* happen to end earlier. Do not reject merely because an independently verified Native anchor close is shared at `T1`.
- **Mandatory cross-cutoff probe for C:** at request/end-exclusive `2026-12-21T12:00:00Z` the trailing Native 24H return interval is `[2026-12-20T12:00Z, 2026-12-21T12:00Z)` and is **OVERLAPPING_REFERENCE**, even though the phase-12:00 last historical reference window may end at `2026-12-20T12:00Z`. The **earliest allowed 24H end-exclusive is `2026-12-22T00:00:00Z`**, assuming every prior eligibility gate PASS and a separately proven Native anchor. The phase grid cannot relax this cutoff.
- **Timestamp origin:** Binance `open_time_ms` identifies each return-bar's opening boundary, `close_time_ms=open_time_ms+300000-1` is inclusive, and `last_closed_end_exclusive_ms=close_time_ms+1`. Compute C's phase from **end-exclusive** (equivalently first-return open modulo 24h), never from inclusive close, `as_of` wall clock or bar count; explicitly test both `23:59:59.999Z` and `00:00:00.000Z` without an off-by-one bar.
- Only fully closed and causally observed Native bars at the server's `CURRENT_REQUEST` as-of are eligible; publication/first-seen Native receipts remain authoritative. Negative/zero/future timestamp misuse is rejected.
- Non-overlap of windows eliminates mechanical return overlap but **does not imply 49 statistically independent samples** because volatility can cluster; 49D has sparse day-of-week coverage and coarse ~2.04 percentile point resolution.

### Structural 49-window feasibility (NOT a real-archive measurement)

Index 14,400 contiguous bar opens as `0..14399`, day = 288 bars. A complete 24H RV window starting at bar index `s` requires `s>=1` for the anchor and `s+287<14400` for all 288 returns. For any UTC 5-minute phase `p in [0,287]`, starts `s=p+288*k` satisfying these limits produce **exactly 49 windows**:

- `p=0`: valid starts at 288, 576, ..., 14,112 (49).
- `p=1..287`: valid starts at `p`, `p+288`, ..., `p+48*288` (49).

This count was checked by a **synthetic integer-index enumeration of all 288 phases**. It is a structural proof **conditional on exactly 14,400 consecutive verified valid bars**, *not* evidence of raw numeric RV parity, source validity or actual field availability. The D0 real-archive audit must validate 49 RVs/phase independently and fail on gaps, invalid closes, changed source receipts or formula differences. Do not silently promote the already reported 49 *excursion* count to the RV gate.

### Return-coverage accounting and edge-cohort sensitivity — PRE-AUDIT CONTRACT

Exactly **14,399** 5m close-to-close returns exist in a 14,400-bar sequence (indices `1..14399`). Each phase retains **49 × 288 = 14,112** returns and **omits 287**. However, with the above *first-return-open* phase definition, the omitted positions are **not interchangeable**:

| First-return start phase `p` | First complete start index | Last complete end index | Unused return indices (inclusive) |
| --- | ---: | ---: | --- |
| 0 (00:00Z) | 288 | 14399 | **1..287**, the **beginning**, not the end |
| 1 (00:05Z) | 1 | 14112 | **14113..14399**, the end |
| 144 (12:00Z) | 144 | 14255 | 1..143 (143 early), 14256..14399 (144 late) |
| 287 (23:55Z) | 287 | 14398 | 1..286 (286 early), 14399 (1 late) |

For `p=1..287`, the general omitted ranges are `1..p-1` and `p+49*288..14399` (empty ranges allowed). For `p=0`, starts `288..14112` and all 287 unused returns are at the **start**. A shift from `p=0` to `p=1` changes the included edge-day cohort even though the clock phase changes only 5 minutes; **never attribute all such sensitivity to intraday jump placement**.

The D0 phase-sensitivity audit MUST report both:
1. **Full 49-window ECDF/quantiles** for each phase (what D1 would serve).
2. **Central-cohort control** using 47 windows/phase: for `p=1..287`, starts `s=p+288*j`, `j=1..47`. At the circular boundary `p=287 -> p=0 -> p=1`, **there is no single p=0 cohort continuous with both neighbors**: report both `p=0,j=0..46` (smooth against `p=1`) **and** `p=0,j=1..47` (smooth against `p=287`). Report both seam contrasts and the 49-window full-series contrast, and explicitly attribute the dropped/gained edge day instead of calling it intraday phase sensitivity. The 47-core series is an *analysis-only* control, never D1 production reference or independent/OOS claim. Use only archive history; no HAR-RV or forward data.

### Strict reference coverage and synthetic one-missing-bar probes

**Freeze this before opening the real archive:** `min_effective_n=49` **AND** `effective_n==49` for **every one of 288 phases**, plus exactly 14,400 contiguous source bars, zero invalid/duplicate/missing bars and valid anchor closes. There is **no reduced-n fallback in D0/D1**, even if `n=48` might pass a generic P2 minimum such as 20. If any phase fails, report `REFERENCE_WINDOW_COVERAGE_FAILED` and fail/block D0; D1 must abstain (`percentile=null`) and preserve upstream archive invalidation. A later lower-`n` policy requires a separate, reviewed contract change **before** new source inspection, not a post-hoc exception.

For one synthetically removed bar index `m`, count a 24H RV reference invalid if **either** its 288 return bars **or its previous-close anchor** is missing. A missing bar can invalidate two adjacent windows in one phase because it is both the previous window's final close and the next window's anchor. Exact synthetic expected counts across 288 phases:

| Missing bar `m` | Phases with 49 valid | Phases with 48 | Phases with 47 |
| --- | ---: | ---: | ---: |
| 0 | 287 | 1 | 0 |
| 287 | 0 | 288 | 0 |
| 288 (interior) | 0 | 287 | 1 |
| 14111 (interior) | 0 | 287 | 1 |
| 14112 | 0 | 288 | 0 |
| 14399 | 287 | 1 | 0 |

This matrix was **synthetically enumerated**, not observed in the operator's 21 ZIPs. Extend probes across every interior index `288..14111` (expected 287 phases at 48, 1 at 47). Edge effects are position-dependent; do **not** claim that every gap in the first/last 288 bars leaves some phases at 49 (e.g. missing 287 or 14112 reduces **all** phases to 48). All such probes must fail the strict reference gate.

## 3. Mandatory alternatives and selection gate

**A — UTC-midnight-only trailing RV:** Compare the current trailing Native 24H RV only at a last-closed-bar exclusive end exactly `00:00Z`. Historical reference is the existing 49 UTC-day windows; otherwise return `INCOMPATIBLE_SERIES`. At 5m cadence only **1/288 close phases** is eligible before data-quality gates. **Not the default**, due near-always-empty dashboard.

**B — Last completed UTC day:** Compute a **separately labeled completed-session Native RV**, not the live trailing RV, for the most recent fully closed `[00:00Z,00:00Z)` UTC day. Compare with the 49 original UTC-day RV windows. Eligibility still requires Native verified 289 consecutive closed bars/anchor, no return overlap with the archive, and Native freshness; **not** categorically VALID all day. More stable but can trail the live market up to ~24h. Do not relabel the completed session as current trailing 24H.

**C — UTC 5m phase-matched reference (preferred for test, NOT yet approved):** Select phase `p = (current_native_window_end_exclusive_ms % DAY_MS) / BAR_MS`, where end-exclusive derives from the **latest verified Native close**, not wall-clock request time. At cache startup, derive 49 strictly matured 24H RV windows with the **same phase** and raw formula; retain sorted references by phase. For any `p` on the 5-minute grid, the frozen 50D archive is structurally sufficient for 49 windows; audit this against real verified bars, boundaries, and direct P2 computation before approving C.

- Candidate implementation: prefix sum of 5m `log(C_i/C_(i-1))^2` in archive memory, phase tables materialized once at startup. The subtraction of large cumulative sums must be audited against **both** a P2-compatible 288-term left-to-right direct `sum` oracle and diagnostic `math.fsum` for **all 288 × 49 = 14,112 window RVs**. Report maximum absolute/relative errors, ULP distances and rank-changing cases. Small floating errors do **not** excuse different `bisect_right` outcomes. Prefer directly precomputing raw reference RVs at startup from the P2-compatible loop if a prefix implementation cannot preserve rank parity; HTTP must never compute/re-hash/re-open the archive.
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

Historical reference count must be **the actual validated raw-RV count for selected phase**; under this D0 version `effective_n` MUST equal **49** at **all** 288 phases, otherwise fail closed. D1 MUST NOT hard-code `49` without checking the stored reference length, and MUST NOT quietly accept `n<49` from any incomplete generation.

## 5. Exact ECDF / ties / minimum schema

Adopt current P2 semantics without changing P2 operational fields:

`rank_count = bisect_right(sorted_verified_raw_RVs, raw_native_RV)`; `effective_n=len(reference)`; `percentile=round(100 * rank_count / effective_n)` for the UI only, with the raw quotient remaining available internally for reproducibility. For every phase, test the `bisect_right` count against P2's explicit `sum(ref <= native_rv for ref in raw_refs)` oracle at **min, max, a middle member, exact ties (including repeated values), and `math.nextafter(x, -math.inf)` / `math.nextafter(x, math.inf)`** when the perturbed Native RV remains finite and nonnegative. Reject non-finite/negative RV before any comparison. If **any rank-count mismatch** occurs, disallow prefix subtraction in D1, even if its maximum absolute/relative error is tiny; compare against direct P2-compatible accumulation. A raw current RV equal to the maximum yields `49/49=100%`, which means **“at least as high as all 49 sampled historical RV windows”** — *not* certainty, forward tail probability or calibrated prediction. `<=` includes every tie; this is **right-continuous empirical rank**, not mid-rank or Weibull, a tail probability, an alpha signal, or forward calibration. Under n=49 each sample is ~2.04pp; never display spurious sub-percentage-point certainty in the UI. Tail p95 has only ~2–3 windows above it, and serial dependence further limits inference.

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
2. **Real archive count:** on the exact 21 ZIP + .CHECKSUM operator archive, verify 14,400 contiguous bars and all 288 phases; require **49/49 strict full windows every phase**, report actual matured n/phase, explicit skipped/invalid counts, window start/end and complete input receipts; include the synthetic missing-bar count matrix and edge positions. **No reduced-n fallback.** Do not infer this only from historical excursion count.
3. **Numeric oracle:** cross-check all **14,112** phase/window raw 24H RVs with P2-compatible direct sum, diagnostic `math.fsum`, and `risk_geometry`/`p2_engine` behavior; record max abs/relative error, ULP distance, exact tie, repeated tie, min/max/middle, `math.nextafter` ±1-ULP and synthetic missing/zero-volume/NaN/Inf probes. Any rank-count mismatch disqualifies prefix optimization; do not silently waive it.
4. **Phase choice:** explicitly compare A/B/C; report the 49-window full distribution and the 47-window **fixed central-cohort** analysis by phase, isolating edge-cohort turnover vs boundary shifts, with no-self-ranking holdout methodology. Choose C only if all gates pass; otherwise B with re-labeled daily value or abstain. The 47-core control does not lower D1's 49-reference gate.
5. **Cutoff semantics:** test first Native return starting `T1-5m` = overlap; `T1` = allowed **only with an independently verified Native anchor**, `T1+5m` = allowed; explicitly reject request/end-exclusive `2026-12-21T12:00:00Z` despite phase-specific historical windows ending earlier. Require first full post-cutoff trailing-24H window no earlier than end-exclusive `2026-12-22T00:00:00Z`. Check 5m open vs inclusive close vs +1ms end-exclusive at `00:00Z` and all selected phases. Source-availability and non-finite behavior fail closed.
6. **Status priority:** prove all listed statuses, simultaneous-fault priority and no old-generation fallback after sticky invalidation; validate proposed fingerprint semantics and record canonical descriptor/hash.
7. **Isolation/performance:** **D0 changes no API, React or P2/P3 fields**, no new HAR-RV access, no live orders. If field audit needs the Windows host, save original evidence and SHA outside protected roots. Keep 24H GET p95 monitoring reference ~335.70 ms and revisit trigger >500 ms for eventual D2; these are **not** newly retroactive D0 numeric PASS thresholds.
8. **Evidence report:** explicit `P5_D0_COMPATIBILITY_AUDIT=PASS/FAIL/BLOCKED`, selected boundary policy, sample counts per phase, audit code HEAD and local original receipt SHA (operator-reported unless independently materialized). A CI green fixture test is not a substitute for real 21-ZIP parity.

**Only when D0 PASS:** authorize separate D1 incremental cache/API/React work. D1 must be opt-in additive, bounded in-memory lookup (`bisect_right`), zero per-request ZIP/hash, parity of all existing Native-PIT fields, and D2 Windows field latency/invalidation regression coverage. **HAR_RV_FORWARD_EVAL_V1 remains locked/blinded. LIVE_TRADING=DISABLED.**


### Operator script guardrails (pre-field audit)

- Reuse `p5_c_historical_stats.load_historical_archive_periods` and the strict `archive_verified` checksum-first parser; re-hash ZIP plus companion `.CHECKSUM` and list source-period receipts. File read only; no silent duplicate-collapse: require `duplicate_exact_count=0` and exact 21-period identity.
- Assert exactly `14,400` strictly monotone distinct opens, each increment exactly `300000` ms; `close_time_ms=open_time_ms+299999` inclusive, and normalized exclusive end = `close_time_ms+1`. Reject non-finite/non-positive OHLC, broken OHLC bounds, negative/non-finite volumes. Report zero-volume bar count and confirm they are *retained* where fully valid and contiguous (no silent zero-volume drop).
- The audit script is **stdout JSON only**; the Windows operator redirects receipt to an output directory outside Native-PIT/HAR-RV/archive roots and records `$LASTEXITCODE`, Git HEAD, JSON and script SHA256. It must not claim `D0_PASS` without real verified Native source/capture parity; an archive-only run should emit an explicit `ARCHIVE_PRECHECK_PASS / OVERALL_D0_BLOCKED_NATIVE_PARITY` style verdict. No writes/downloads into protected roots.
- Time the direct-computation and prefix-diagnostic phases separately and record observed startup cost on the operator machine. Estimates from 4.06 million additions are **not** performance receipts; D2 measures API p95 separately.

## 8. Explicit out-of-scope

No strategy alpha, economic forecast, OOS success claim, HAR-RV outcome review/unblinding, live orders, October/Dec21+ archive download, automatic refresh, native gap stitch or synthetic first-seen, changes to P2/P3 operational RV/price/freshness status, 72H percentile promotion, or new dashboard in D0.
