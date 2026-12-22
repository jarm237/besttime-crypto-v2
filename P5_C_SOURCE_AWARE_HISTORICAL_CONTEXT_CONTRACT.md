# P5-C0 — Source-Aware Historical Risk Context Contract

**Status: C0 CONTRACT REVISED / READY FOR REVIEW — DESIGN ONLY. No implementation, P2/P4/React integration or trading.**

Base: main@18a4c6e83d7c67d2da028b79a65e085a1a7c0e97 (P5-B PR #8 merged). P5-A CLOSED/PASS. B2_REPRODUCIBLE_RELEASE_GATE=PASS_TESTED_WINDOW applies **only** to BTCUSDT Binance USD-M Futures **trade-price** 5m klines for 2026-12-08..2026-12-20. No other markets, instruments or historical periods are implicitly approved.

## 1. Data readiness — 30D must be a contiguous trailing archive window

- B2 tested **3,744 = 13 × 288** 5m candles from **2026-12-08..2026-12-20**. They partition as 2,836 exact Native-PIT/Archive overlaps and 908 archive-only (24.25%); these 908 **were not captured by Native-PIT**.
- The 30D BTC USD-M EWMA readiness rule requires **8,641 consecutive 5m bars** (8,640 returns). The B2 13D set is short by **4,897**. Adding the six days **2026-12-02..2026-12-07** yields 1,728 more candles, or **5,472 = 19 days**; even with no gaps, another **3,169** consecutive candles (11 days + one bar) are required. Neither a count from nonadjacent dates nor a shorter 19D proxy qualifies as 30D EWMA.
- **Explicit C1 source selection: YES, include the already B1-tested Binance USD-M BTCUSDT 5m trade-kline monthly ZIP for 2026-11** and verified 2026-12-01 daily ZIP as inputs to the *archive-only retrospective context*, together with separately fetched/checksummed daily **Dec 02..Dec 20**. November monthly is checksum-verified historical source **outside the B2 tested-overlap scope**, never elevated to `OVERLAP_MATCH_VERIFIED` by proximity. Inspect **2026-11-30 23:55 UTC → 2026-12-01 00:00 UTC**, and all subsequent daily boundaries; no synthetic 5m bars.
- The November monthly+December daily data can satisfy a **30D historical window ending at a suitable archived 2026-12-20 cutoff**, *if* every intervening bar is actually valid and contiguous. It does **not** establish a 30D window ending on the operational date **2026-12-23**; missing/unpublished 2026-12-21..23 tails are reported honestly with a distinct `archive_as_of`.
- The November B1 checksum receipt is not independent November-versus-Native overlap (Native inception was Dec 08). Dec 02..07 are **not yet in the reported downloaded archive set**, and Dec 21+ are subject to actual publication. Download and verify missing sources under a separate read-only archive store during C1 **before** claiming any 30D metric; no wait for prospective Native-PIT collection is required to test historical feasibility.
- Historical 30D completeness is checked against its own exact trailing cutoff using **contiguous 5m keys**, not the global count. Native-only RV/EWMA/excursion and operational freshness remain unchanged if the independent historical track qualifies.

## 2. Independent per-bar source presence and verification — schema contract

The old four `overlap_evidence` display labels combined *what exists* with *what was audited*. They are now **derived UI labels only**, not the canonical source-of-truth field. Store separately:

1. **`source_presence`**: `BOTH | ARCHIVE_ONLY | NATIVE_ONLY | MISSING`, evaluated on exactly (venue, instrument_type, symbol, feed, interval, open_time_ms); never infer a matching native capture from a checksum alone.
2. **`verification_status`**: `OVERLAP_MATCH_VERIFIED | OVERLAP_MISMATCH | AUDITED_WINDOW_NO_NATIVE | CHECKSUM_ONLY_OUTSIDE_AUDITED | NATIVE_RECEIPT_ONLY | UNVERIFIED`. It describes **this specific bar**, not the whole audited date range.
3. **`archive_integrity`**: `NOT_APPLICABLE | CHECKSUM_VERIFIED | NOT_VERIFIED`, distinct from source presence or overlap comparison. ZIP checksum verification is not a historical first-seen receipt.
4. **`audit_scope_status`**: `IN_B2_TESTED_WINDOW | OUTSIDE_B2_TESTED_WINDOW | NO_MATCHING_AUDIT_RECEIPT`, with exact B2 audit ID, tested UTC dates and the *actually compared bar keys*. Calendar membership alone cannot give a match.
5. **`archive_period_availability`**: `PUBLISHED_VERIFIED | NOT_PUBLISHED_YET | NOT_DOWNLOADED | INVALID | OUT_OF_SCOPE`. This distinguishes a recent native-only tail from native-only bars inside B2 with missing ZIP source.

| `source_presence` | `verification_status` | Meaning and gate |
|---|---|---|
| `BOTH` | `OVERLAP_MATCH_VERIFIED` | Exact feed/key and 9-field values matched in qualifying audit. Native for native track; archive for independent archive track. |
| `BOTH` | `OVERLAP_MISMATCH` | Explicit source conflict. Block source equivalence and hybrid at this bar; baseline native P2 unaffected. |
| `BOTH` | `UNVERIFIED` | Both sources present, but no valid same-bar comparison receipt. Cannot claim match from date alone. |
| `ARCHIVE_ONLY` | `AUDITED_WINDOW_NO_NATIVE` | Inside B2 audited period but no native capture (the 908). Not a native observation. |
| `ARCHIVE_ONLY` | `CHECKSUM_ONLY_OUTSIDE_AUDITED` | Checksum-verified file without B2 overlap proof (e.g., Nov or Dec 02..07). |
| `NATIVE_ONLY` | `NATIVE_RECEIPT_ONLY` | Authentic native capture, with separate audit_scope_status and archive_period_availability to distinguish inside-window absence from unpublished tail. |
| `MISSING` | `UNVERIFIED` | No verified bar in either source; a gap, not a synthetic return. |

`OVERLAP_MATCH_VERIFIED` **requires** `source_presence=BOTH`, exact audit receipt and all nine fields equal under pinned policy. Mismatch or unverified archive bars are excluded from eligible historical statistics, with explicit reason. The original four labels (`DIRECT_NATIVE_ARCHIVE_MATCH`, `ARCHIVE_ONLY_WITHIN_AUDITED_WINDOW`, `OUTSIDE_TESTED_OVERLAP_WINDOW`, `NATIVE_ONLY`) are optional **derived UI** labels, not storage fields. An `OHLCV_MISMATCH` must be represented as `OVERLAP_MISMATCH`, not hidden in a benign category.

- Native `first_seen_utc` requires validated (capture_id, response_received_ms, raw SHA256) evidence. For archive bars `first_seen_utc=null`, never derived from bar close, ZIP name or assumed release lag.
- Exact feed is Binance USD-M *trade-price* BTCUSDT 5m; Spot, mark/index/premium or other symbols are excluded.
- Source ZIP SHA256, named checksum and source URL receipt, B2 audit ID and native receipt are nullable if unsupported; distinguish verified integrity from trusted source acquisition.
- **Aggregate provenance per metric window**, using exactly the bars that enter its return/observation computation. Do not label an entire dataset's bars as directly overlapped simply because they fall in the audited dates.

## 3. Three separate tracks with distinct status authority

**NATIVE_PIT_ONLY (existing P2/P4 remains authoritative).**
Current reference_price, FRESH/STALE/MISSING policy (P4 default max age 900s), position-risk review and operational health use *only* the exact closed, actually received native bar. Preserve P2 native-only gaps, native-only INSUFFICIENT_DATA and snapshot_digest. Archive must never turn a stale/missing price FRESH or replace the position-review reference.

**ARCHIVE_HISTORICAL_CONTEXT_ONLY (first valuable P5-C slice).**
An independent retrospective descriptive historical statistical series from strict verified archive files, using existing P2 statistical arithmetic where applicable, not copying native P2 block statuses and not pretending to reconstruct historical *online* PIT. It may calculate explicitly labeled historical RV, EWMA and excursion only on actually complete qualified windows. If 8,641 consecutive bars or 20 matured independent excursion windows are missing, remain INSUFFICIENT_DATA and explain why. A historical metric is not a live price, a prospective feature, a validated opportunity or a trading signal.

**HYBRID_STITCHED_CONTEXT (restricted, additional gate).**
P5-B approved v1 allows verified archival bars only *strictly before the first Native-PIT bar*, subject to compatible feed, exact 5m adjacency, provenance and source-boundary return rules. Inner Native-PIT gaps, including 908 historical archive-only bars in B2, must **not** be silently backfilled. Interior hybrid construction is BLOCKED_PENDING_SEPARATE_POLICY. A hypothetical return-equivalence test never authorizes Native-PIT reconstruction. If a hybrid boundary is nonadjacent/ambiguous, block that metric instead of synthesizing a 5m return.

## 4. Additive P4 contract: separately dated historical metrics and reason-coded availability

Existing operational endpoints are **GET `/api/v1/market-risk`** and **POST `/api/v1/position-review`** (confirmed in `pit_research/p4_local_api.py`). With archive opt-in off, preserve current P4/P3 response. With it on, add an **optional sibling** `historical_context` in the versioned output; never overwrite native `reference_price`, `freshness_status`, `snapshot_digest`, P2 RV/EWMA/excursion statuses or position-review output.

Context **availability** and each metric's own `INSUFFICIENT_DATA` gate are separate:

| `historical_context.status` | Trigger | Mandatory `reason_code` examples |
|---|---|---|
| `AVAILABLE` | All requested historical metrics available from valid continuous archive-only windows | `NONE` |
| `PARTIAL` | Valid verified archive exists but some requested data/window/maturity is missing | `MISSING_ARCHIVE_PERIOD`, `INSUFFICIENT_CONTIGUOUS_BARS`, `INSUFFICIENT_MATURED_WINDOWS` |
| `UNAVAILABLE` | No archive configured, no valid source present or publication not yet available | `ARCHIVE_NOT_CONFIGURED`, `ARCHIVE_ROOT_MISSING`, `ARCHIVE_NOT_PUBLISHED` |
| `INVALID_ARCHIVE` | Wrong checksum, corrupt ZIP/CSV, wrong instrument/feed, conflicting audit source | `CHECKSUM_MISMATCH`, `FEED_MISMATCH`, `ARCHIVE_SCHEMA_INVALID`, `OVERLAP_MISMATCH` |

An archive error affects **only** the requested historical context. It cannot break native P4 current price or override a native assessment. Per-metric status remains independently `AVAILABLE | INSUFFICIENT_DATA | INVALID_DATA`, with `value=null` and reason when abstaining.

**Every** archive RV/EWMA/excursion block carries the following explicit UTC-millisecond timestamps and counts:

- `window_start_ms`, `window_end_ms` (**last inclusive close**), `bar_count`, `expected_bar_count`, `missing_bars`, bounded `gap_ranges`, `trailing_contiguous_bar_count`, `required_contiguous_bars`, and `actual_returns_n`/`required_returns_n` where relevant.
- `archive_as_of_ms = window_end_ms + 1` = **exclusive end of the last included archive candle**; `archive_metric_as_of_utc` refers to that time, not to the operational request clock. No “RV hiện tại” label for archive-only history.
- `native_snapshot_as_of_ms` = the operational request cutoff; `native_last_closed_end_exclusive_ms` = most recent *valid* native candle's inclusive close + 1 if one exists. `lag_minutes_vs_native = (native_last_closed_end_exclusive_ms - archive_as_of_ms) / 60_000`; positive means archive older. Negative may indicate native stream older than archive, **not** eligibility to substitute archive for the current reference price. Missing native last-close => null lag.
- `lag_minutes_vs_request = (native_snapshot_as_of_ms - archive_as_of_ms) / 60_000`, which remains meaningful when native capture is missing. The two lag fields must be labeled with their different comparison clocks.
- Per-metric `source_presence_counts`, `verification_status_counts`, `native_bar_count`, `archive_bar_count`, `direct_overlap_match_count`, `archive_only_within_audited_window_count`, `outside_tested_overlap_window_count`, `stitch_points`, `cross_source_return_count`, `provenance_tier` and source audit receipt IDs.
- `assessment_kind=RETROSPECTIVE_DESCRIPTIVE_NOT_PIT` for any reconstructed historical calculation. All percentages use the **actual metric window denominator**, not constants from B2. In a strictly archive-only metric, **100% of input bars come from archive** regardless of how many have matching native equivalents in the overlap-audit metadata.

For example, a metric calculated through **2026-12-20** alongside a native operational price read on **2026-12-23** must say “Thống kê lịch sử tái dựng, tính đến 20/12/2026” plus its lag. Do not reuse the 908/3744 B2 proportion for a new 30-day window.

C1 must finalize JSON names, null/omitted semantics and independently versioned contract tests before C2's React implementation.

## 5. Archive tail, explicit fallback, bounded in-memory read-only cache

- Exchange daily ZIP lag is normal, particularly for the current UTC day. P4 current price/freshness remains **Native-PIT-only** even when no same-day archive exists. Archive context ends at its verified last closed candle; don't pretend a Dec 20 historical metric is as-of Dec 23.
- A later native-only tail is allowed for current price. To compute any *hybrid* return across archive→native, require adjacent 5m timestamps, exact source/feed, a provenance audit and a deterministic boundary-return tolerance. Missing days/gaps => `INSUFFICIENT_DATA`, no synthetic steps. The 908 inner Native-PIT gaps remain unfilled.
- Configure archive roots only via local startup settings; reject roots overlapping Native-PIT/HAR-RV evidence or outside explicitly approved directories. No arbitrary HTTP-supplied paths, exchange fetches, archive extraction or monthly+daily SHA256 scanning **on each request**.
- **Cache design:** create an immutable, SHA-pinned verified in-memory source generation at startup or controlled operator reload. Load with strict B1 checksum-first parser. The cache identity includes `(resolved_file_path, size, mtime_ns, expected_zip_sha256, checksum_file_sha256/declared_name, feed, interval, period, source_receipt_id)`, **not merely** filename or mtime. Bound period range, file count, decompressed bytes, memory and load duration.
- Concurrent P4 request handlers consume a shared **sealed generation ID** (immutable bars + source audit metadata). Publish only a **fully validated new generation atomically**; no partial overwrite. Repeated GET/POST requests use cached bars and **do not rehash/reparse ZIPs**. Cheap bounded file metadata checks before reuse can detect ordinary changes; if a file has changed, invalidate the affected archived context, report `INVALID_ARCHIVE/ARCHIVE_CHANGED`, and require explicit re-verification (or a controlled reload), never serve it as a still-verified cached version.
- **Security caveat:** `(path,size,mtime_ns)` is an invalid cryptographic integrity guarantee against same-size/same-timestamp replacement. Require operator-managed immutable archive storage, retain actual SHA256/source receipts and rehash on initial load and explicit re-validation; do not claim a stat-based cache eliminates malicious tampering. Check file identity and pre/post-verification stats to reduce time-of-check/time-of-use risk.
- Missing archive root => `UNAVAILABLE/ARCHIVE_NOT_CONFIGURED` or `ARCHIVE_ROOT_MISSING`. Some verified days missing => `PARTIAL/MISSING_ARCHIVE_PERIOD` (or `UNAVAILABLE` if none usable). Corrupt checksum/ZIP/source identity => `INVALID_ARCHIVE`. Every failure leaves baseline native P4 output unchanged with an **explicit optional context warning**, not an invisible fallback to unchecked `risk_geometry._norm_ms`.
- If an operator chooses to persist a verified source manifest, write it only under a **separate archive/workspace store**, never `manifest.db` in Native-PIT or any HAR-RV tree. The first C1 implementation may use memory-only caching; no request-time evidence writes.
- `HAR_RV_OUTCOMES_ACCESS=NONE`; `LIVE_TRADING=DISABLED`. No archive-derived historical first-seen claims or live order side effects.

## 6. Implementation/acceptance phases

**C0 (this Draft):** Review and accept evidence axes, separate native/historical metrics, source boundary policy, additive API and Vietnamese label contract. No code changes.

**C1 (separate code PR):** Pure provenance-carrying historical context model, strict archive loader adapter, shared P2 arithmetic where valid, distinct historical statuses and native-only baseline invariance. Do not introduce an inner-gap stitcher under the guise of historical data readiness.

**C2 (separate UI/API PR):** Optional archive path configured only at local startup. P4 return format/backward compatibility preserved. React Vietnamese labels beside existing native risk: “Giá quan sát Native-PIT (FRESH/STALE/MISSING)”, “Thống kê lịch sử tái dựng (không phải first-seen PIT)”, “N nến khớp trực tiếp; M nến chỉ có archive”, “Ngoài vùng đã đối chiếu”. Never use one green status to mask a native-only INSUFFICIENT_DATA.

**Required tests and Windows field gates:**

1. Opt-in off: exact existing native P4/P3 response behavior with native FRESH/STALE/MISSING, 900-second default max-age and unchanged position review.
2. **EWMA:** 8,640 vs 8,641 contiguous candles => insufficient vs eligible to evaluate; 8,641 total *with one internal gap* still insufficient. Dec 02..07 plus B2 gives 5,472, still short 3,169; no silent 19-day substitute. November monthly + Dec 01 daily and all later daily files must pass each source-boundary adjacency test.
3. **Excursion:** 19 vs 20 independent matured windows => insufficient vs eligible; no synthetic maturation or claim of archive first-seen PIT.
4. Test the full `source_presence` × `verification_status` consistency matrix: BOTH matched/mismatched/unverified, ARCHIVE_ONLY within/outside B2, NATIVE_ONLY inside/outside B2 (including unpublished archive tail), MISSING. Exact bar-level B2 audit receipt required before `OVERLAP_MATCH_VERIFIED`. All 908 archive-only tested bars remain `AUDITED_WINDOW_NO_NATIVE`.
5. `OVERLAP_MISMATCH` must block equivalence/hybrid with explicit reason; native P2 remains independent. A November bar with valid checksum is still `CHECKSUM_ONLY_OUTSIDE_AUDITED`. File identity and source lineage cannot be inferred from timestamp alone.
6. Each metric has explicit `window_start_ms`, `window_end_ms`, `archive_as_of_ms`, gap counts and reason code. Validate both `lag_minutes_vs_native` and `lag_minutes_vs_request`, including no native reference and negative native-relative lag; no archive-derived current-price fallback.
7. The original 908 Native-PIT gaps and P2 native-only `INSUFFICIENT_DATA` statuses persist alongside separate eligible archive-only retrospective metrics. No internal Native-PIT backfill.
8. Trailing native-only and missing current daily ZIP: archive-only historical metric can end earlier with visible lag; hybrid across nonadjacent/mismatched boundary must abstain and never synthesize a 5m return.
9. No archive path configured vs missing published daily vs checksum corruption vs wrong feed vs bad ZIP/schema => distinct availability `status` + `reason_code`; baseline P4 still serves. No silent bypass to unchecked legacy reader.
10. Cache: verify full SHA256 at startup/controlled reload, reuse sealed immutable generation across concurrent HTTP requests without re-hashing all ZIPs, invalidate on archive metadata change, preserve source fingerprints, reject input path escape, enforce bounds; stat-only checks do not claim cryptographic integrity.
11. React Vietnamese labels show Native-PIT vs historical metric as-of and both lag meanings, measured source counts for **this exact window**, B2 direct-match vs archive-only inside vs checksum-only outside. No hardcoded B2 24.25% for unrelated metric windows.
12. Windows field: active WAL writer alongside read-only Native-PIT; no lock/deadlock, normal collector progress, quick_check=ok, all archive/report files outside Native-PIT/HAR-RV and live trading remains disabled.

**Release boundaries:** B2_PASS_TESTED_WINDOW is a narrow historical source equality result; it is neither an authorization for 908 inner-gap backfill nor a general PIT proof. C1/C2 must be individually accepted; no P5-C implementation is part of this design-only PR.
