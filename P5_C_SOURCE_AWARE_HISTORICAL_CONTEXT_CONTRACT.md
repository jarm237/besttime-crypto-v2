# P5-C0 — Source-Aware Historical Risk Context Contract

**Status: PROPOSED / DESIGN ONLY. No implementation, P2/P4/React integration or trading.**

Base: main@18a4c6e83d7c67d2da028b79a65e085a1a7c0e97 (P5-B PR #8 merged). P5-A CLOSED/PASS. B2_REPRODUCIBLE_RELEASE_GATE=PASS_TESTED_WINDOW applies **only** to BTCUSDT Binance USD-M Futures **trade-price** 5m klines for 2026-12-08..2026-12-20. No other markets, instruments or historical periods are implicitly approved.

## 1. Data readiness: the 13-day sample is not 30-day current risk context

- B2: 3,744 unique archive bars (13*288), 2,836 exact Native-PIT overlaps and 908 archive-only (908/3744 = **24.25%**). Those 908 are **missing in native evidence**, not repaired native observations.
- Existing BTC USD-M EWMA 30D minimum: **8,641 consecutive closed 5m bars**. This 13-day sample is short by **4,897 bars** (about 17 days + one bar).
- Arithmetic deficit alone is insufficient: an eligible **trailing** window must have all adjacent candles at its exact requested as-of, with valid source and freshness/causal labels. Adding 4,897 bars at arbitrary dates does not pass this check.
- Existing tested files include November 2026 monthly, Dec 1 daily and Dec 8–20 daily. The *reported* downloads do **not** cover Dec 2–7 or Dec 21–22. Additional official daily files can be fetched/verifiably cached, but cannot be presumed available or counted until verified. The late exchange daily archive tail is normal.
- A complete archive-only retrospective 30D series is **not** a 30D Native-PIT observed series. P2 native-only RV/EWMA/excursion remain untouched.

## 2. Source provenance needs TWO independent dimensions

Do not collapse integrity and observed overlap into a single tested_window_verified Boolean.

- source_kind: NATIVE_PIT_OBSERVED | ARCHIVE_VERIFIED_RECONSTRUCTED.
- archive_integrity: NOT_APPLICABLE | CHECKSUM_VERIFIED | NOT_VERIFIED.
- overlap_evidence:
  - DIRECT_NATIVE_ARCHIVE_MATCH: exact same canonical instrument / interval / bar opening time occurs in both qualified datasets and passes OHLCV audit.
  - ARCHIVE_ONLY_WITHIN_AUDITED_WINDOW: archive bar is inside the B2 tested dates but has **no native receipt** (the 908 B2-only bars).
  - OUTSIDE_TESTED_OVERLAP_WINDOW: checksum-verified archive bar outside the tested 2026-12-08..20 window.
  - NATIVE_ONLY: native receipt exists but no archive key covers the bar.
- Native first_seen_utc is sourced from a verified capture and response_received_ms. Archive first_seen_utc MUST BE null; do not derive it from close timestamp, ZIP name or assumed publication lag.
- Preserve exact: venue=binance_um, instrument_type=usd_m_perpetual, symbol=BTCUSDT, interval=5m, feed_type=TRADE_PRICE_KLINES. Never substitute Spot, mark/index/premium or another instrument.
- Include archive source URL/receipt ID, ZIP/checksum hash, B2 audit ID and optional native capture/raw blob IDs. No user-facing claims about source authentication based on a bare checksum alone.
- A B2 window audit proves agreement **at the 2,836 paired timestamps**, NOT first-seen or price correctness at 908 archive-only timestamps.

## 3. Three separate tracks with distinct status authority

**NATIVE_PIT_ONLY (existing P2/P4 remains authoritative).**
Current reference_price, FRESH/STALE/MISSING policy (P4 default max age 900s), position-risk review and operational health use *only* the exact closed, actually received native bar. Preserve P2 native-only gaps, native-only INSUFFICIENT_DATA and snapshot_digest. Archive must never turn a stale/missing price FRESH or replace the position-review reference.

**ARCHIVE_HISTORICAL_CONTEXT_ONLY (first valuable P5-C slice).**
An independent retrospective descriptive historical statistical series from strict verified archive files, using existing P2 statistical arithmetic where applicable, not copying native P2 block statuses and not pretending to reconstruct historical *online* PIT. It may calculate explicitly labeled historical RV, EWMA and excursion only on actually complete qualified windows. If 8,641 consecutive bars or 20 matured independent excursion windows are missing, remain INSUFFICIENT_DATA and explain why. A historical metric is not a live price, a prospective feature, a validated opportunity or a trading signal.

**HYBRID_STITCHED_CONTEXT (restricted, additional gate).**
P5-B approved v1 allows verified archival bars only *strictly before the first Native-PIT bar*, subject to compatible feed, exact 5m adjacency, provenance and source-boundary return rules. Inner Native-PIT gaps, including 908 historical archive-only bars in B2, must **not** be silently backfilled. Interior hybrid construction is BLOCKED_PENDING_SEPARATE_POLICY. A hypothetical return-equivalence test never authorizes Native-PIT reconstruction. If a hybrid boundary is nonadjacent/ambiguous, block that metric instead of synthesizing a 5m return.

## 4. Proposed additive versioned API contract

P4 existing GET market-risk and POST position-review routes must remain backward-compatible. C1 may append an **optional sibling** historical_context object to the serialized P3/P4 bundle, but must not change native reference_price, freshness_status, native P2 RV/EWMA/excursion statuses or position P4 outputs.

Proposed fields (final names to be accepted through C1 golden tests):

| Object | Required fields |
|---|---|
| historical_context | schema_version, analysis_as_of_utc, mode, status AVAILABLE/PARTIAL/INSUFFICIENT_DATA/UNAVAILABLE, assessment_kind=RETROSPECTIVE_DESCRIPTIVE_NOT_PIT, instrument, feed, warnings |
| window | first/last closed UTC, expected_bars, closed_bars, trailing_contiguous_bars, missing_bars, native_bar_count, archive_bar_count, source_share_denominator |
| provenance | provenance_tier native_pit_only/archive_verified_only/hybrid_stitched, archive_integrity, direct_overlap_match_count, archive_only_within_audited_window_count, outside_tested_overlap_window_count, outside_tested_overlap_window boolean |
| boundary | stitch_points, cross_source_return_count, source_boundary_gaps, boundary_return_status |
| historical metrics | RV, EWMA_30d, excursion each with own status, required_n, observed_n, value/null, reason, metric_as_of_utc |
| audit | verified archive ZIP/receipt references, audit scope dates, native_first_seen_claim_for_archive=NOT_ESTABLISHED |

Counts and percentages are **computed for the displayed analysis window**, not hardcoded from B2. A UI example saying “24% archive, 76% native” is correct only for a window with those actual source counts; B2's 908/3744 share does not describe arbitrary 30D historical metrics.

## 5. Archive tail, fallback and non-contiguous boundaries

- Daily archive absence on the ongoing UTC day is expected; do not make P4 health or Native-PIT price unavailable merely because today's archive ZIP does not exist.
- The native-only tail after the latest archived close is allowed for *current price*, but any hybrid statistical return across archive→native must verify exact contiguous 5m opening/closing timestamps and source contract. Gaps cause explicit INSUFFICIENT_DATA, never a fake step return.
- Strict startup-only, bounded, local archive-root opt-in. Reject archive-root inside Native-PIT/HAR-RV trees. HTTP requests must not supply arbitrary filesystem paths. No exchange network fetch inside a GET/POST.
- Corrupt/missing checksum, wrong ZIP, wrong feed or unreadable archive -> historical_context UNAVAILABLE or PARTIAL with explicit warning and native P4 response **unchanged**. No silent fallback to legacy unchecked historical reader or _norm_ms helper.
- No writes to Native-PIT, no HAR-RV outcome read, no trading; LIVE_TRADING=DISABLED.

## 6. Implementation/acceptance phases

**C0 (this Draft):** Review and accept evidence axes, separate native/historical metrics, source boundary policy, additive API and Vietnamese label contract. No code changes.

**C1 (separate code PR):** Pure provenance-carrying historical context model, strict archive loader adapter, shared P2 arithmetic where valid, distinct historical statuses and native-only baseline invariance. Do not introduce an inner-gap stitcher under the guise of historical data readiness.

**C2 (separate UI/API PR):** Optional archive path configured only at local startup. P4 return format/backward compatibility preserved. React Vietnamese labels beside existing native risk: “Giá quan sát Native-PIT (FRESH/STALE/MISSING)”, “Thống kê lịch sử tái dựng (không phải first-seen PIT)”, “N nến khớp trực tiếp; M nến chỉ có archive”, “Ngoài vùng đã đối chiếu”. Never use one green status to mask a native-only INSUFFICIENT_DATA.

**Required tests and Windows field gates:**
1. Archive opt-in off: exactly existing native P4 behavior and P3 JSON.
2. 8,640 vs 8,641 **contiguous** bars: EWMA insufficient vs eligible-to-calculate; 8,641 total with one gap still abstains.
3. 19 vs 20 independently matured excursion windows; no fabricated maturation or assumed historical first-seen.
4. Direct B2 overlap vs 908 archive-only inside tested dates vs checksum-only outside: separate correct per-bar/window labels.
5. Native-only 908 gaps and existing native P2 status persist, even if archive-only history provides a descriptive metric.
6. Last archive → native-only tail with adjacency, missing-day boundary, return spike and stale-native variants; fail closed for hybrid, never affect current-price state.
7. Wrong Spot/mark/index feed, mismatched checksum, absent archive and filename spoof: context unavailable with visible warning; original P4 endpoint still works.
8. Per-window shares/counts correct; source audit scope, reference receipts and metric as-of are visibly rendered in Vietnamese.
9. Reader concurrency and bounded latency with Windows WAL writer, read-only native and archive roots; health quick_check=ok, HAR-RV blinded, no live orders.

**Release boundaries:** B2_PASS_TESTED_WINDOW is a narrow historical source equality result; it is neither an authorization for 908 inner-gap backfill nor a general PIT proof. C1/C2 must be individually accepted; no P5-C implementation is part of this design-only PR.
