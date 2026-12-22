# P5 — Historical Risk Context & Data Readiness

> State: `P5_STARTED / DESIGN_PROPOSED / IMPLEMENTATION_IN_PROGRESS`
> Base: `main@51f6d469e137a67b71e121bd77cbde865118ed8b` (P4 CLOSED / PASS).
> This P5 scope is a **proposed next milestone**, not an already-approved/frozen contract.
> Product posture: read-only descriptive historical risk, never an alpha signal or trading execution.

## 1. Why this phase

P4 is a working localhost read-only API and React position review, but an observed BTCUSDT 24H example (2026-12-21T11:06:23Z) had 2,922 loaded native 5m bars, coverage 76.53%, 896 missing intervals, 3/20 matured non-overlapping excursion windows, RV = INSUFFICIENT_DATA and EWMA 30D = INSUFFICIENT_DATA (need >= 8,641 bars). Continuing to wait for the hourly Native-PIT collector is not a sufficient plan to unlock historical context, especially when internal native gaps persist.

**P5 goal:** provide visible, independently audited historical data readiness, and cautiously enable a *separate labelled historical-context layer* from verified local archives for descriptive computations. Never use archives as a current-price substitute, as a native-capture attestation, as guaranteed historical first-seen PIT, or as held-out strategy evidence.

## 2. Ownership and scope

P5-A — Offline readiness diagnostic:
- Build from **one immutable P2 SharedMarketSnapshot**, never independently fetch a second price or query the collector.
- Expose actual contiguous trailing 5m bars, missing intervals and coverage; last-bar availability, provenance, native-only versus mixed provenance and whether per-bar origins can actually be proved.
- Treat segment/count metrics as **diagnostics**; independent P2 RV/EWMA/excursion blocks remain the only authority for status VALID/INSUFFICIENT_DATA.
- Deterministic/read-only, offline unit-tested, no persistence or execution, no HAR-RV outcomes.

P5-B — Verified source and historical reconstruction:
- Reuse `pit_research.historical` checksum verification and existing `pit_research.p2_engine.load_shared_market_snapshot` archive interfaces; do not duplicate OHLC or risk math.
- Acquire from **existing/verified local historical ZIPs first**; no mandatory real-time waiting for native data. Any new downloader is an explicit offline/preparation workflow, not a request-handler network action.
- Define an honest **per-bar source and availability contract** before claiming merged native/archive PIT continuity. An archive's close timestamp or assumed release lag is *not* a verified first-seen capture time. Archive data may be useful for historical description, but must not be called `NATIVE_PIT_OBSERVED` or used for prospective OOS/alpha validation.
- Respect exact venue/instrument/symbol, interval, SHA256, UTC chronology, duplicate conflicts, gaps and causal segmentation. Preserve previous P3/P4 fail-closed behavior for uncollected ETH.
- No unapproved backfill of inner Native-PIT gaps; the current P2 archive bridge only appends bars **strictly before** the first native bar. Any additional historical inner-gap policy requires a separately reviewed source contract and explicit labels.

P5-C — Optional local API / React presentation:
- Only after provenance contract and tests are accepted, add a **startup opt-in** local archive root; never derive arbitrary filesystem paths from HTTP or query strings.
- Existing `GET /api/v1/market-risk` and `POST /api/v1/position-review` must still return the canonical P3 bundle; they must not gain client `as_of_utc`, historical replay, exchange access or HTTP write paths.
- Render historical coverage, missing windows, source-label distinctions and RV/EWMA/excursion abstentions in Vietnamese, distinctly from **FRESH Native-PIT current price**.
- P3 manual JSON import and P4 no-archive default remain intact.

## 3. Non-negotiable gates

1. The current market reference price comes exclusively from an exact-instrument, fully closed, causally received Native-PIT bar within the P4 maximum freshness (900s). If Native-PIT is MISSING/STALE, `reference_price=null`, regardless of archive abundance.
2. Archive bars must never be promoted to verified native PIT, nor silently inserted as per-bar native observations. Data that lacks a verified first-seen timestamp must be described as reconstructed historical context, not prospective PIT.
3. Missing capture intervals must be visible: do not change collector cadence or rewrite the append-only manifest, WAL, blobs, seals, or HAR-RV frozen evaluation protocol.
4. No P5 study may read `har_rv_forward.sqlite` outcomes, compare blinded forecasts to realized values, train/refit on frozen forward outcomes or enable execution. `LIVE_TRADING=DISABLED`; `NO_VALIDATED_OPPORTUNITY`.
5. `INSUFFICIENT_DATA` stays honest until *P2 itself* calculates a valid historical block. A larger raw bar count alone does not justify any forecast, percentile or directional recommendation.

## 4. Acceptance plan

| Gate | Evidence | Failure to prevent |
|---|---|---|
| A1 | Pure deterministic coverage diagnostic on synthetic snapshots (empty, contiguous, internal-gap, stale, mixed) | Counting non-contiguous 5m bars as a contiguous RV window |
| A2 | Proof of source granularity and availability limitations in diagnostic output | Claiming unverifiable archive/native per-bar PIT lineage |
| B1 | Verified local checksum/data manifest and exact instrument provenance | Unverified ZIP or ETH-from-BTC substitution |
| B2 | Archive joins only before native inception in approved v1; inner-gap policy remains blocked until separate review | Archive looks like realtime native or invalid forward PIT |
| C1 | Linux/Windows offline tests + backward compatible P3 JSON / P4 API | API regressions, silently fabricated FRESH values |
| C2 | React source labels and explicit missing-data caveats | Misreading historical diagnostic as forecast |
| D1 | Windows live WAL read-only field trial with writer active | WAL locks, accidental write or HAR ledger peek |

## 5. Success metrics and first work item

**Phase A's first deliverable** is a pure, bounded source-aware diagnostic (`pit_research/p5_readiness.py`) plus offline regression tests. This is implementation work, not just a roadmap. It is not yet end-to-end P5 product acceptance.

A useful P5 outcome is historical descriptive blocks with explicitly valid coverage and provenance, not paper or live orders. If archive supply/lineage fails B1/B2, retain honest native-only INSUFFICIENT_DATA and stop the unsafe integration; continue feasible historical QA work without waiting for future collector months.


## 6. P5-B contract to freeze before writing a historical stitcher

**Do not put P5-B parser/bridge changes in the P5-A PR.** P5-B is a separate implementation PR after the A1/A2 actual Windows WAL field receipt; both old loaders require independent audits:

1. **Exchange feed identity and timestamp units (B1).**
   - Exact \`binance_spot\` vs \`binance_um\`, \`BTCUSDT\`, **trade-price 5m klines**, not mark/index/spot-to-perp proxy. Manifest: source URL, year-month, checksum file, ZIP SHA256, symbol, venue, interval, original unit, normalized unit.
   - Binance public-data documentation says **Spot from 2025-01-01 uses µs**; preserve original integer timestamps and normalize explicitly, without an unbounded \`//1000\` heuristic. An open time must land on a 5m UTC boundary. A close time must exactly match its inclusive 5m end after conversion; rejected ambiguous/off-grid units are *not* rounded into place.
   - Current \`historical.validate_epoch_ms\` (ms-only) rejects Spot µs. Current \`risk_geometry._norm_ms\` converts by magnitude but \`load_local_historical_bars\` does **not** verify accompanying \`.CHECKSUM\`. Neither existing loader can be selected as an unrestricted P5-B verified ingest path without remediation.

2. **Source integrity and bar sanitation (B1).**
   - Always verify official \`.CHECKSUM\` SHA256 before reading any CSV rows. Reject wrong venue/prefix/symbol/interval, out-of-month bars, duplicates with conflicting values, non-monotonic UTC timestamps, NaN/Inf/zero/negative prices or negative volume.
   - Enforce \`low <= min(open, close) <= max(open, close) <= high\`, \`low > 0\`, \`volume >= 0\`; maintain a unique composite key (\`venue\`, \`instrument_type\`, \`symbol\`, \`interval\`, \`open_time_ms\`). Duplicate exact rows may be explicitly deduplicated with an audit count; conflicting duplicates fail closed.
   - \`historical.load_binance_5m_archive\` currently has checksum validation but lacks full OHLC ordering checks; add regression fixtures before enabling P5-B, not a permissive fallback.

3. **Immutable independent store and overlap audit (B2).**
   - Archive-derived records remain in their own immutable, checksum-verified store/manifest, **never** \`manifest.db\`, Native-PIT \`raw/\`, or HAR-RV data. At any duplicate timestamp, Native-PIT is authoritative for the *native observed* bar; archive can be reported separately for comparison only.
   - Before joining, compare overlapping same-instrument open timestamps and **open/high/low/close/volume** (exact and tolerance-labeled deviations, abs/relative errors, mismatch counts, missing-on-each-side). P2 \`OhlcBar\` does **not carry volume**; overlap audit must use the verified native raw capture and verified archive CSV, not infer volume from a P2 snapshot.
   - Report UTC overlap interval, compared N, agreement rates and checksum IDs. A weak overlap sample should be \`INSUFFICIENT_OVERLAP_EVIDENCE\`, not an equivalence assertion.

4. **Join and statistical provenance (B2 → C1).**
   - Current first version may append archive only strictly before the first native opening time. Inner Native-PIT gaps remain **unfilled** until their own review, avoiding silent synthetic continuous windows.
   - Source evidence at *per-bar granularity* must be introduced before claim of per-window lineage: \`native_pit_only\`, \`archive_verified_only\`, or \`hybrid_stitched\`, explicitly recording how many returns cross the source boundary.
   - **Do not calculate a cross-boundary return** as though homogeneous observations if OHLC agreement/source-unit/price-feed checks fail. A tiny price difference is not permission to auto-adjust or stitch without an explicit audited deterministic tolerance policy; if this gate fails, keep native-only P2 stats \`INSUFFICIENT_DATA\`.
   - Archive timestamps (including synthetic publication lags) establish reconstructed historical chronology **only**, never verified archival first-seen PIT or prospective prediction eligibility.
   - The P4 operational reference price and its <900s FRESH rule must remain exclusively Native-PIT. Historical percentiles/RV/EWMA may be labelled \`historical\` only when P2 actually evaluates valid windows and preserves mixed-source provenance; do not simply flip \`INSUFFICIENT_DATA\` to \`VALID\` in an adapter.

**Acceptance split:** P5-A PR #7 is pure diagnostic + Windows field receipt. P5-B gets its own PR and independently failing tests for µs normalization, OHLC hygiene, verified checksums, overlap and boundary-return semantics. P5-C is a third UI/API integration step after B's provenance gates.
