# P5-C2 — Pinned archive historical context for P4 localhost API + React

**Status: FIELD TESTED — OPERATOR_PASS_WITH_EVIDENCE_EXCEPTION; release review pending**. See [C2-4 Windows field report](P5_C2_WINDOWS_FIELD_ACCEPTANCE_2026-12-24.md), tested at `cbc2d9ba`; the report commit does not retroactively retest field code. Actual operator receipt is not independently rehashed here, and a same-condition opt-out vs opt-in p50/p95 comparison was not provided. Start point: merged P5-C1-B `main@7c3c72c23331690b574cdaad519cd3509930b342`; post-merge CI 3/3 PASS. Historical field gate is strictly `C1B_REAL_50D_ARCHIVE_FIELD=PASS_TESTED_WINDOW`, based on operator-reported Windows original receipts, not independent rehash of local bytes.

## Scope: exactly one immutable, retrospective window

- Exact identity **Binance USD-M perpetual BTCUSDT trade-price klines, interval 5m**.
- Exactly 21 ZIP and 21 named `.CHECKSUM` files: Nov 2026 monthly + Dec 01–20 daily, preserving the **Dec01 bridge**.
- Historical cutoff **2026-12-21T00:00:00Z**, 14,400 contiguous bars (50 days), EWMA 30D 8,641 contiguous bars.
- **No October monthly, Dec21+ daily, automatic exchange download, refresh worker, Native-PIT gap stitch/backfill or new data cutoff** in this PR. Source extensions require separately reviewed future gates.
- The B2 tested-period intersection is **3,744** archive bars (Dec08–20, 26% of this 50D input); outside B2 tested dates **10,656** archive bars (Nov01–Dec07, 74%). This is **calendar scope, NOT proof of native per-bar matching**. The independently recorded B2 tally of 2,836 exact compared Native/Archive matches + 908 archive-only must not be inferred from C2's checksum-only source receipts.

## Cache: read-only startup / in-memory immutable generation

1. P4 service requires explicit local CLI opt-in `--historical-archive-root` and optionally `--har-rv-root` (protected path exclusion). Existing startup without historical root **must not include a historical_context key**. The archive root must be outside Native-PIT and HAR-RV; path arguments are **never HTTP fields**.
2. At startup verify **both ZIP and .CHECKSUM files** using the original B1 checksum-first loader, P5-C1-B pinned 50D source audit and a separate SHA256 rehash. Source fingerprint is (resolved file path, size, mtime_ns, bytes SHA256, source type, declared checksum file name); generation ID hashes these fingerprints. Bound file size/count and aggregate bytes. Keep only source identifiers/immutable precomputed JSON strings in shared memory. Compute P2 24H and 72H once at startup.
3. Each subsequent GET/POST checks only the 42 resolved paths/size/mtime_ns (bounded metadata reads), never reopens/re-hashes/reparses ZIPs. Threads access the shared sealed generation without mutating reports; a path/symlink/metadata change **invalidates the historical context immediately and persistently** (`INVALID_ARCHIVE/ARCHIVE_CHANGED`). Controlled service restart re-verifies the complete source set. This is *not* automatic refresh.
4. Caveat: Windows mtime+file size cannot cryptographically detect an adversary restoring identical metadata after changing bytes. Archive storage must remain operator-managed immutable, SHA256 must be checked on initial load/restart and periodically by an explicit offline audit if required. No claim that cheap stat checks alone prove untampered bytes.
5. No Native-PIT SQLite writes, no HAR-RV reads, no user-supplied filesystem path in HTTP; no evidence/report write in source roots. P4 may still use read-only Native-PIT as before.

### Example local start (only if all 42 source files are staged)

    $env:PYTHONDONTWRITEBYTECODE = "1"
    $archiveRoot = Join-Path $env:TEMP "besttime-p5-c1b-archives"
    $nativeRoot = "<operator-owned-Native-PIT-folder>"
    $harRvRoot = "<operator-owned-HAR-RV-folder>"
    python -B -m pit_research.p4_local_api --pit-root "$nativeRoot" --historical-archive-root "$archiveRoot" --har-rv-root "$harRvRoot" --port 8765

The placeholder roots must be replaced by the operator. Do not blindly assume a particular Windows disk path. The original 21-file ZIP receipt and JSON SHA remain in the local P5-C1-B operator workspace, not GitHub.

## API additive contract and fail-closed statuses

Existing `GET /api/v1/market-risk` and `POST /api/v1/position-review` retain their original Native-PIT price, freshness, snapshot digest, recommendation-disabled governance, output statuses and request parsing. Only when historical opt-in is configured, add a root-level sibling `historical_context`:

- `schema_version=besttime-p5-c2-historical-context-v1`.
- `status=AVAILABLE|PARTIAL|UNAVAILABLE|INVALID_ARCHIVE` plus `reason_code`. For a valid fixed window, 24H is AVAILABLE, 72H is PARTIAL because 72H Excursion has 16 of 20 strictly matured non-overlapping samples. The 72H metric abstains; no overlapping/sliding-window promotion.
- Explicit `archive_as_of_ms` (pinned exclusive cutoff), `window_start_ms`/`window_end_ms`, `native_snapshot_as_of_ms`, `native_last_closed_end_exclusive_ms`, and both signed `lag_minutes_vs_native` / `lag_minutes_vs_request`. **Negative Native-relative lag is legitimate**. UI must never call archived RV “current”. A request whose operational as-of is **earlier than the pinned archive cutoff** must return `UNAVAILABLE/ARCHIVE_CUTOFF_AFTER_REQUEST` with no metrics; never serve future historical bars as already available.
- `metrics` includes 50D/30D EWMA seed sensitivity (from actual P2 formula: **79.2202387631% vs 90.6915747923%** in the pinned Windows operator replay; diff **−11.4713360292 points**) and `BASELINE_ONLY`, plus `warmup_bar_count=5712`, `pre_window_loaded_bar_count=5759`, `unused_initial_5m_return_count=47`. No hardcoded values: API computes them from locally staged verified archives at startup.
- `source_presence_counts={}` with `source_presence_unassessed_count=14400` — **unknown source presence**, not fabricated source overlap. `verification_status_counts={"UNVERIFIED":14400}` expresses lack of per-bar Native/Archive comparison; a **separate third dimension** `archive_integrity_counts={"CHECKSUM_VERIFIED":14400}` expresses valid ZIP bytes. Source date coverage lists within/outside B2 but `b2_per_bar_direct_match_count=null`. Archive `first_seen_utc=null`. Never promote archive to native PIT.
- If missing root/file or invalid checksum/identity: return context `UNAVAILABLE` or `INVALID_ARCHIVE` with `metrics=null` and explicit reason while **keeping the native P4 bundle 200 and unchanged**. No fallback to permissive legacy timestamp readers or an archive-derived native reference price.
- Unsupported identity/horizon gets `UNAVAILABLE/UNSUPPORTED_HISTORICAL_INSTRUMENT_OR_HORIZON`, leaving native P4 route semantics intact.

## React Vietnamese display

Render **two visually separate blocks**, operational Native-PIT (existing report hero/position/market assessment) and optional archive historical context:

- Archive card shows historical as-of at **21/12 07:00 ICT** for this pinned window and **live-computed signed lag** relative to API request and last Native closed candle. Never fix lag to 2.75 days.
- EWMA labels **BASELINE_ONLY**, clearly distinguishes 50D vs exact 30D and shows seed difference in percentage points; never says fully converged/calibrated. Native current price, stale and missing conditions continue to control operational validity independently.
- Historical Excursion **72H 16/20 = INSUFFICIENT_DATA**, without displaying invalid percentile; 24H has 49 matured windows. Distinguish dates inside B2 audit from dates outside B2 while stating the new API **did not perform per-bar Native overlap audit**.
- Imported standalone P3 JSON remains supported. No third-party requests or API auto polling.

## Release gates

**C2-0**: source contract fixed; post-merge P5-C1-B CI confirmed green.  
**C2-1**: cache ZIP+.CHECKSUM fingerprints, bounded startup, no per-request SHA, stat invalidation and missing/invalid source failures PASS on Python/Windows regression tests.  
**C2-2**: same original P4 JSON on opt-out, additive API on opt-in, no changes to Native-PIT freshness/position status, CORS and localhost protections PASS.  
**C2-3**: React displays separate historically dated block with conservative provenance and no false current/validated signals; TypeScript and Vitest PASS.  
**C2-4**: **OPERATOR_PASS_WITH_EVIDENCE_EXCEPTION (tested Windows code HEAD `cbc2d9ba`)**. Actual 21-ZIP/21-CHECKSUM and live Native-PIT testing, opt-out/opt-in frozen-clock byte parity, 25-request no-ZIP-open/no-checksum instrumentation, sticky invalidation, Native-PIT/HAR-RV quick checks were reported PASS. Operator-local JSON receipt SHA256 is documented, not independently computed here. Absolute opt-in p50/p95 exist; **relative p50/p95 against an opt-out baseline is not evidenced**. Read the separate [field acceptance report](P5_C2_WINDOWS_FIELD_ACCEPTANCE_2026-12-24.md) before any release decision; keep `LIVE_TRADING=DISABLED`. The post-report commit's CI must also pass before merge.

Five **untracked Windows files** were disclosed at C1-B field run; their names and contents have **not** been inspected by the GitHub connector. Before any Windows checkout/commit, list them with `git ls-files --others --exclude-standard` and check none reside under Native-PIT/HAR-RV roots. Do not use `git add -A`. Branch-only source CI does not prove those Windows-local files were absent.
