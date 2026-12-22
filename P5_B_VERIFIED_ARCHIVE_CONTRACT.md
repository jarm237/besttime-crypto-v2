# P5-B — Verified Historical Archive Input Contract and Migration Audit

> State: \`B0_STAGING_PARSER / NOT_CONNECTED_TO_P2_P4 / DRAFT\`.
> Base: \`main@51f6d469e137a67b71e121bd77cbde865118ed8b\`.
> This is a separate P5-B PR; **P5-A PR #7 remains unchanged** while Windows field evidence is pending.
> Historical reconstruction is **NOT** native point-in-time first observation.

## 1. Existing consumer/callsite inventory (source review)

| Path | Source / parser | Observed deficiency and migration gate |
|---|---|---|
| \`pit_research.historical.load_binance_5m_archive\` | \`validate_epoch_ms\` strictly 13-digit ms; official \`.CHECKSUM\` validated | BTC Spot from 2025 µs rejected; OHLC geometric constraint \`low <= open,close <= high\` missing. Existing research DEV time cutoff/holdout protections must not be relaxed implicitly. |
| \`pit_research.historical_derivatives.load_funding_rate_archives\` | Imports strict \`validate_epoch_ms\` | Funding format/calc_time may have settlement jitter; do not apply Spot trade-kline µs rule or trade-kline 5m alignment. |
| \`pit_research.historical_derivatives.load_aux_5m_archive\` (verified mark/index/premium feeds) | Imports strict \`validate_epoch_ms\` | Mark/index and premium may differ from trade-price klines; preserve dataset-type authorization and separate QA rules. |
| \`pit_research.risk_geometry.load_local_historical_bars\` | \`_norm_ms\` magnitude-based; direct ZIP \`csv.reader\` | No official \`.CHECKSUM\` requirement; permissive ZIP and timestamp parsing; called by P1 \`build_risk_profile\` and P2 \`load_shared_market_snapshot\` including optional pre-native archive bridge. **Production input must not continue through this unchecked path when P5-B is enabled.** |
| \`pit_research.risk_geometry.load_local_historical_funding\` | \`_norm_ms\` reused on \`calc_time\` | Reads ZIP without mandatory checksum; **legacy regression fixture** in \`tests/test_risk_profile_p1.py\` writes a funding ZIP without \`.CHECKSUM\` and expects +60s settlement availability semantics. Do not break this test silently or treat its fixture as source-verified. |
| \`pit_research.p2_engine.load_shared_market_snapshot\` | Optional \`exports_root\` + \`evidence_root\` mixed bridge | Only joins archive \`bar.close_time_ms < first_native.open_time_ms\`. Keep inner gaps unfilled; preserve native-only current price, stale/missing fail-closed and P4 default without archive. |

**Search caveat:** inventory covers concrete Python callsites confirmed from repository file reads. No sweeping automated code-index confirmation was available for every obscure test/archive path; before switching consumers, run a repo-wide \`rg\` or GitNexus reference check on the local checkout.

## 2. P5-B0 staged parser (this PR)

\`pit_research/archive_verified.py\` introduces a **single new strict integer timestamp normalizer** for staged **BTCUSDT 5m trade-price** CSV and a checksum-first local ZIP reader. It is intentionally not yet used by existing P1/P2/P3/P4 or research consumers.

- \`parse_epoch_integer\`: exactly 13-digit ms or 16-digit µs; raw preserved, normalized via \`raw // 1000\` for µs; no float or \`round()\`. Expected units are **feed/time dependent**: Spot before 2025-01 ms; Spot from 2025-01 µs; USD-M trade-price kline ms. Reject seconds, nanoseconds, mixed/unauthorized units, off-grid or invalid inclusive close time.
- Filename/CSV identity must match \`BTCUSDT-5m-YYYY-MM\`; metadata binds venue/market, instrument, symbol, interval, month, original unit, ZIP checksum and historical-only source label.
- Verify local companion \`.CHECKSUM\` against SHA256 **before opening ZIP/CSV**. This proves consistency with that local checksum file; independent authenticity of downloaded upstream content still requires verified acquisition/source URL evidence.
- Fail closed on missing/wrong checksum, out-of-month bars, malformed/descending time, conflicting duplicate OHLCV, nonfinite/zero/negative prices, negative volumes and inconsistent OHLC bounds. Exact duplicates are counted, not silently treated as independent observations.
- Returns frozen source-qualified records and immutable tuple of bars, with no SQLite access, no FS writes, no backfilling and no HAR-RV calls. Retains raw integer open/close stamps plus ZIP SHA256 to support later audits.
- **Unfilled gaps remain unfilled.** Monthly total expected vs present bars is diagnostic only. No claim of valid RV/EWMA/percentiles is made from a larger total.

## 3. Planned migration sequence / fail-closed gates

1. **B0 — Current Draft**: inspect all consumers and legacy fixtures; validate staged strict normalization/checksum/OHLCV in offline Linux/Windows CI. Leave legacy consumer behavior unchanged.
2. **B1 — Acquisition / provenance manifest**: establish trusted Binance Vision URL + companion checksum acquisition, immutable storage outside Native-PIT roots, exact market/feed/interval + archive hashes and checksum verification, multi-month collision and quality gates. Do not equate a local checksum match with source authentication.
3. **B1-MIGRATION — Consumer compatibility**: explicitly migrate **trade-kline** paths in \`historical\` and \`risk_geometry\` onto the shared verified loader with tests before enabling P2 archive opt-in. Refactor/replace independent parsing rather than leaving a hidden bypass. Apply a separate settled-funding/aux-feed contract, or keep their legacy mode disabled from production archive context while research compatibility remains isolated. Update the legacy funding test with verified companion checksum **only when that consumer is actually migrated**, preserving +60s causality. Never silently redefine P0 research evidence or old OOS.
4. **B2 — Overlap audit**: read Native-PIT **verified raw capture blobs** (not only \`OhlcBar\`, which omits volume), compare common timestamp OHLCV vs verified ZIP bars. Emit overlap N, mismatched N, per-field abs/relative deviations, missing-on-each-side, source fingerprints and insufficient-evidence classification. No equivalence claim below the separately reviewed minimum overlap.
5. **B2 — Controlled join**: first version may append archive **strictly before native inception**; Native-PIT wins any duplicate timestamp. No native inner-gap fill. Per-bar lineage is required for downstream per-window \`native_pit_only\`, \`archive_verified_only\`, \`hybrid_stitched\` labels and cross-source return counts. Explicitly block boundary-spanning return when source/price mismatches exceed the reviewed deterministic threshold; no auto price adjustment.
6. **C1/C2 — P2/P4/React**: optional startup local archives only after B1/B2, canonical JSON snapshot and timestamp preserved; current reference price exclusively FRESH native bars. Archive may enhance descriptive statistics but never establish prospective first-seen or alpha validity.
7. **Field acceptance**: Windows writer active, read-only \`mode=ro\`, no \`immutable=1\`; check read transaction lifetime, normal collector progress and no unexpected WAL lock/write side effects.

**Never** read HAR-RV outcomes, change locked forward protocol, enable exchange orders or modify Native-PIT writer evidence. \`LIVE_TRADING=DISABLED\`, \`NO_VALIDATED_OPPORTUNITY\`.

## 4. P5-B0 hardening added before real archive pilot

- \`archive_verified.py\` requires one exact CSV ZIP member (no extra files), a bounded compressed/uncompressed file size and expansion ratio, and a 12-column kline CSV contract. Spot header is rejected; USD-M header is accepted only for explicitly recognized layouts. Unknown layouts fail closed instead of being silently skipped. This is an **initial staging policy**, subject to real-source fixture validation; a genuine Binance file that diverges should trigger an explicit contract review, not an automatic permissive fallback.
- The companion \`.CHECKSUM\` must explicitly list the **expected archive filename** and match its SHA-256; a digest-only checksum is insufficient for P5-B0. This does **not** cryptographically prove the archive originated from Binance if both ZIP and checksum were forged or renamed together. B1 must record trusted acquisition URL, path family (\`spot\` or \`futures/um\`), retrieval time, endpoint provenance and immutable source receipt.
- Full OHLCV parses \`base_volume\`, \`quote_volume\`, \`trade_count\` and taker volume fields. All numerical fields have domain/finite guards. Staging records retain UTC open/close, original integer timestamp unit and source ZIP SHA256. No \`price * volume\` proxy is allowed in place of observed quote volume.
- \`audit_verified_monthly_sequence\` is an **archive-only read-only** cross-file gate: requires identical exact instrument/interval, strict month order, no duplicated month, unique UTC 5m keys, closed bar before explicit \`as_of_ms\`, per-bar ZIP fingerprint agreement; reports missing bars *within observed span* and between monthly boundary bars. It does **not** fill missing intervals, certify source authenticity or authorize a P2/P4 history swap.
- **Consumer migration remains blocked**: \`historical.validate_epoch_ms()\` and \`risk_geometry._norm_ms()\` are unchanged, including legacy funding fixture without checksum. Funding needs its own settlement/jitter-aware verification adapter rather than trade-kline 5m validation.

## 5. B2 quantitative overlap audit output contract (design only)

Before any P2 historical stitch, the B2 adapter must consume \`VerifiedMonthlyKlines\` and **independently verified Native-PIT raw OHLCV receipts** (with \`response_received_ms\`, request params and blob SHA256). The following output is **not implemented nor measured** by B0:

| Group | Mandatory fields and semantics |
|---|---|
| Exact partition | \`venue\`, \`instrument_type\`, \`symbol\`, \`interval\`, \`native_only\`, \`archive_only\`, \`overlap_total\`, first/last overlapping UTC open. Rejected/out-of-window rows reported separately. |
| OHLC+volume divergence | \`open/high/low/close\`: exact-match fraction and median/p99/max absolute + bps differences (denominator = native price with nonzero guard). \`base_volume\` and \`quote_volume\`: exact fraction plus absolute/relative error distribution. Per-field mismatch counts and source fingerprints must accompany all metrics. No hidden numeric tolerance promotes mismatched OHLC into equivalence. |
| Join-boundary return | Last archive close vs first native close, \`log(native_first_close / archive_last_close)\`, compared with median/p99 and robust quantile band from adjacent **archive-only verified** 5m returns. Keep this boundary return separate from historical RV if feed equivalence, continuity or source policy is not proven. No automatic price adjustment or blending. |
| Window lineage | Each requested statistical window: \`native_pit_only\`, \`archive_verified_only\`, \`hybrid_stitched\`, number of cross-source close-to-close returns, eligible/blocked reason. Native wins timestamps common to both; 5m gaps are never silently filled. |

**Verdict rule:** No source-equivalence \`PASS\` without a separately approved minimum overlap N, tolerances, and a provenance receipt proving source identity. Until B2 approves those contracts, output \`INSUFFICIENT_OVERLAP_EVIDENCE\` or \`SOURCE_MISMATCH\`; do not report P2 statistical readiness based merely on ZIP count.

### Explicit staged rollout

P5-A PR #7 (Windows field + independent merge) → P5-B0 PR #8 (staged parser/QA with green CI; merge decision independent) → B1 real Binance ZIP+checksum acquisition/source receipt → B2 Windows raw Native-PIT OHLCV overlap and boundary tests → C1 P2/P4 source-aware historical opt-in → C2 React labels. No release or PR merge is implied by any staging test.

## 6. P5-A Windows acceptance remains separate

P5-A currently computes one immutable snapshot once and passes it to both \`inspect_history_coverage\` and \`build_market_risk_brief\`; it does not reload for each. Its \`UNKNOWN_UNVERIFIED\` is a **snapshot-level** label, not a per-bar count. Source-capture rejection counters need a separate Native-PIT evidence read/reader-rejection audit if requested, rather than inventing \`UNKNOWN_UNVERIFIED=0\`.

PR #7 stays **Draft** until actual Windows JSON/collector receipt; P5-B work cannot change that gate.


## P5-B1 daily/monthly real-source pilot — scope and output

P5-B1 extends the **same checksum-first trade-kline parser** with a day-qualified period; no duplicated permissive daily parser. The new \`load_verified_daily_klines\` requires a real UTC \`YYYY-MM-DD\` and an explicit \`as_of_ms\`; any row with \`close_time_ms >= as_of_ms\` fails closed. Spot from 2025 remains µs; USD-M trade klines remain ms. **Zero base/quote volume and zero trades are permitted**, subject to otherwise valid OHLCV and exact 12-column source schema.

The archive-only \`audit_verified_period_sequence\` supports one completed monthly period followed by later daily periods, or a daily-only sequence when the prior monthly archive is legitimately absent. It requires strict UTC period order, exact feed/symbol/interval, source ZIP fingerprints and no duplicate source keys; combining monthly and daily from the *same calendar month* is blocked until explicitly reviewed. The output separates missing bars within the observed span from gaps at source-file boundaries.

The operator CLI \`python -B -m pit_research.p5_archive_pilot_cli\` **never reads Native-PIT** (the Native-PIT path is a safety-only exclusion), and emits JSON to stdout. Detailed download and local inspection instructions are in \`P5_B1_REAL_ARCHIVE_FIELD_RUNBOOK.md\`.

**Evidence boundary:** As of this draft, the environment authoring this PR could verify Binance's official public-data documentation, but was **unable to download actual 2026-11/12 archives or .CHECKSUM bytes** from \`data.binance.vision\`. This is not a Binance availability finding; it is an execution-environment network limitation. Accordingly \`B1_REAL_ARCHIVE=NOT_VERIFIED\`, and synthetic fixture tests must not be reported as real-source passes. An actual source URL/hash/download receipt is required before B1 field approval.

**Expected test cases:** \`2026-11-30T23:55Z\` → \`2026-12-01T00:00Z\` monthly→daily and daily→daily, with no inferred bar when there is a gap; 1ms inclusive close boundary, legitimate zero volume/trade count, checksum double-space/tab/CRLF formats, wrong feed/unit/ZIP name rejection. Do not derive source authenticity from a locally generated .CHECKSUM fixture.

**Merge policy:** Keep Draft PR #8 unmerged until at least the first real-source pilot identifies whether the strict header/schema/ZIP rules match the official files. PR #7 P5-A must independently complete its Windows field gate before being merged; these workstreams must not be conflated.
