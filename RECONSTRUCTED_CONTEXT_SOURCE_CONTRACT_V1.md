# RECONSTRUCTED_CONTEXT_SOURCE_CONTRACT_V1

> - **Document State:** `DRAFT_PR_UNDER_REVIEW / DOCS_ONLY / NO_IMPLEMENTATION`
> - **Review Status:** Docs-only Draft PR #14 re-review remediation submitted (adds §5.4 interior off-grid record closure, `NT-36`, and §3.3 3-seed header-multiplicity caveat); technical review remains OPEN, merge and implementation NOT_AUTHORIZED.
> - **Canonical Path:** `RECONSTRUCTED_CONTEXT_SOURCE_CONTRACT_V1.md`
> - **Base Branch Commit:** `main@49429d1a3d02300e46653b3a2b0821ad3e0c7cf4` (P4 + P5-C2 merged), aligned with P5-D0 field-audit findings on `research/p5-d0-rv-percentile-contract@416f11704d1c75208b5b6bb3f9934465be501f75`.
> - **Purpose:** Lock the exact data-source, provenance, causality, freshness, arithmetic, and fail-closed contract governing when a reconstructed 24H realized-variance (RV) historical-percentile result may transition from *retrospective analytical context* (`DATA_VALID` only) to *current read-only dashboard context* (`CURRENT_CONTEXT_VALID`), without compromising Native-PIT integrity, P4 operational authority, HAR-RV blinding, or the P5-D0 Native-only gate.

---

## 0. Preserved Governance Locks (Immutable)

This specification **does not** modify P2/P3/P4/P5 code, merge PR #13, relax Native-PIT requirements, authorize P5-D1, or approve product UI/API implementation. The following governance locks remain strictly unchanged:

| Gate / Control | Locked State | Binding Effect |
| --- | --- | --- |
| `PR #13` | `DRAFT / UNCHANGED` (`416f1170`) | Not modified, not re-packaged, not merged by this contract. |
| `P5_D0_NATIVE` | `BLOCKED_NATIVE_PIT_FIELD_PARITY` | Reconstructed context can **never** pass, waive, or substitute for P5-D0 Native-only parity. |
| `P5_D1` | `NOT_AUTHORIZED` | No implicit P5-D1 authorization; any future implementation requires separate product sign-off. |
| `RECONSTRUCTED` | `ANALYTICAL_PASS / NOT_PRODUCT_APPROVED` | Analytical parity passed on audited window (`p=118`, `35/49 = 71%`, `STALE`); product display remains unapproved pending separate implementation gate. |
| `LEGACY_RAW_BATCHES` | `RAW_RECEIPT_UNVERIFIED` | Six legacy gapfill batches from `2026-12-25T09:53:35Z` remain permanently unverified as raw HTTP evidence. |
| `LIVE_TRADING` | `DISABLED` | Read-only descriptive context only; zero order, broker, or execution coupling. |
| `HAR_RV_OUTCOMES` | `NO_ACCESS` | Zero reads/imports of `har_rv_forward.sqlite` or `forward_har.py` outcomes (blinded through `2027-06-13T00:30:00Z`). |

---

## 1. Source Mode & Per-Bar Provenance Contract

### 1.1 Canonical Source Mode
Every reconstructed output MUST declare:
- `source_mode = "RECONSTRUCTED_CONTEXT_ONLY"`
- `assessment_kind = "RETROSPECTIVE_OR_RECONSTRUCTED_DESCRIPTIVE_NOT_PIT"`
- `semantic_label = "HISTORICAL_DESCRIPTIVE_NOT_PREDICTIVE"`

### 1.2 Mandatory Per-Bar Origin Classification
Every one of the **289 consecutive 5m closed bars** entering the reconstructed 24H window MUST carry an explicit, non-nullable `bar_origin` from a closed 2-value enum:

| `bar_origin` | Authoritative Source | Required Proof | `first_seen_at_ms` Definition |
| --- | --- | --- | --- |
| `NATIVE_PIT_OBSERVED` | Local Native-PIT store (`manifest.db` `?mode=ro` + content-addressed zstd blob) | `capture_origin IN ('NATIVE_REALTIME','NATIVE_LATE')`, `capture_status='SUCCESS'`, `schema_drift_detected != 1`, blob `SHA-256` match, finalized capture (`request_started_ms > close_time_ms`) | Native `response_received_ms` of the first valid capture containing the finalized bar |
| `HISTORICAL_BACKFILL` | Binance public USD-M REST `/fapi/v1/klines` persisted to an isolated immutable receipt store | Verifiable immutable raw HTTP entity file (`Accept-Encoding: identity`, HTTP `200`) + `wire_sha256` + sidecar binding (§3) | `response_received_at_ms` of the immutable raw HTTP entity receipt |

### 1.3 Non-Promotion & Provenance Accounting Rules
1. A `HISTORICAL_BACKFILL` bar MUST **never** be relabeled as `NATIVE_PIT_OBSERVED`, inserted into `manifest.db`, or written into Native-PIT blob/seal directories.
2. When both sources exist for a bar key `(venue, instrument_type, symbol, interval, open_time_ms)` at or before `request_time_ms`, `NATIVE_PIT_OBSERVED` is authoritative for provenance classification **only after** finalized Native selection (§1.4), internal source-conflict checks (§1.4 / §3.2), and cross-source parity (§4) pass with zero `VALUE_MISMATCH` and finalized bar provenance; any conflict fails closed (§7).
3. Every response MUST populate the canonical provenance object defined in §9.0. When `data_valid = true`, counts are computed strictly over the **exact 289 bars** entering the calculation (never copied constants from prior audits):
   - `window_bar_count` (`289` when `data_valid = true`)
   - `native_bar_count` (integer `0..289`)
   - `backfill_bar_count` (integer `0..289`, with `native_bar_count + backfill_bar_count == 289` when `data_valid = true`)
   - `backfill_ratio = backfill_bar_count / 289`
   - `stitch_boundary_count` (exact count of `NATIVE_PIT_OBSERVED <-> HISTORICAL_BACKFILL` transitions across the 288 return pairs)
   - `native_source_identity` (opaque canonical read-only store identifier, never a raw local filesystem path)
   - `skipped_unfinalized_native_capture_count` (integer `>= 0`)
   - `format_only_count` (integer `>= 0`, counting `FORMAT_ONLY` pairs across Native–REST, Native–Native, and Backfill–Backfill comparisons)
   - `value_mismatch_count` (integer `>= 0`)
   - `uncertain_native_finality_count` (integer `>= 0`)
   - `legacy_unverified_batches_used` (boolean; strictly `false` on `VALID_CURRENT` and `STALE`)
   - `raw_receipt_sha256_list` (unique, lexicographically sorted list of 64-hex lowercase `wire_sha256` hashes of the **winning/selected** `HISTORICAL_BACKFILL` receipts backing the 289 target-window bars; `[]` when `backfill_bar_count == 0` or none selected)

### 1.4 Independent Finalized-Native Selection, Internal Conflicts & Bitrot Rule
Existing `pit_research/native_pit_bars.py` (`load_native_pit_bars`, lines 92–123 on `main@49429d1a`) accepts the earliest Native capture satisfying `request_started_ms <= response_received_ms`, `close_time_ms <= response_received_ms`, and `close_time_ms < as_of_ms`; it does **not** require `request_started_ms > close_time_ms`. Consequently, a capture started just before bar close and received shortly after bar close can be admitted by P4's existing loader while failing this contract's stricter finalized-capture rule.

To prevent silent divergence, hidden bitrot, or backdated `first_seen_at_ms`:
1. **Do NOT modify `load_native_pit_bars()`** or alter P2/P3/P4 operational Native-PIT first-seen timestamps.
2. **Causal Scan & Strict Finality Predicates:** The reconstructed evaluator MUST independently scan raw Native captures in `manifest.db` (`?mode=ro`, ordered by `response_received_ms ASC, capture_id ASC`) available at or before `request_time_ms`, applying the canonical stream/instrument/drift/clock filters (`request_started_ms <= response_received_ms`, `close_time_ms <= response_received_ms`, `close_time_ms < request_time_ms`, `response_received_ms <= request_time_ms`) **plus** the strict finalized-capture predicate **`request_started_ms > close_time_ms`**.
3. **Earliest Finalized Capture & Native Blob Integrity (No Bitrot Masking):**
   - For each `open_time_ms` inside the pinned 289-bar target window, verify the content-addressed blob `SHA-256` of the **earliest** valid finalized Native capture.
   - If that earliest finalized Native capture's blob fails `SHA-256` verification or is missing/corrupt, **fail closed immediately** with `CROSS_SOURCE_MISMATCH` (`reason_code = "NATIVE_BLOB_SHA_MISMATCH"`). The evaluator MUST **never** skip a corrupted earliest finalized capture to fall forward onto a later capture.
4. **Native–Native Internal Conflict Check (Causal Scope Only):**
   - Compare all finalized Native captures for the same `open_time_ms` that satisfy `response_received_ms <= request_time_ms` (a revision arriving after `request_time_ms` MUST NOT alter the verdict of an earlier snapshot) across all 7 canonical fields using exact `Decimal` arithmetic:
     - Raw strings identical and `Decimal` equal across all 7 fields (`EXACT`) -> select the earliest finalized capture (`response_received_ms ASC, capture_id ASC`).
     - Raw string differs on >= 1 field while `Decimal` is equal across all 7 fields (`FORMAT_ONLY`) -> allowed; increment `format_only_count` and retain the earliest finalized capture.
     - Any `Decimal` discrepancy across any of the 7 fields (`VALUE_MISMATCH`) -> increment `value_mismatch_count` and **fail closed** with `CROSS_SOURCE_MISMATCH`.
5. **Non-Backdating of `first_seen_at_ms`:** The bar's `NATIVE_PIT_OBSERVED` `first_seen_at_ms` under this contract MUST be the `response_received_ms` of the earliest valid finalized Native capture. It MUST **never** be backdated to an earlier unfinalized capture's `response_received_ms` (nor may P4's earlier `first_seen` be silently overwritten or copied onto the finalized bar).
6. **Skipped Unfinalized Captures:** Whenever an earlier unfinalized capture (`request_started_ms <= close_time_ms`, `response_received_ms <= request_time_ms`) is skipped in favor of a later valid finalized capture (`response_received_ms <= request_time_ms`), increment `skipped_unfinalized_native_capture_count` in provenance metadata.
7. **Unresolved Unfinalized Native Bar:** If an unfinalized Native capture (`request_started_ms <= close_time_ms`, `response_received_ms <= request_time_ms`) exists for a bar in the pinned 289-bar target window and **no** finalized Native capture exists at or before `request_time_ms`, increment `uncertain_native_finality_count`, classify that bar as `UNCLOSED_NATIVE_SNAPSHOT`, and **fail closed** (`CROSS_SOURCE_MISMATCH`, §4 & §7) — never silently promoted as finalized Native and never concealed by substituting backfill.

---

## 2. Exact Source Identity & Bar-Grid Contract

Only one instrument, feed, and bar grid is in scope for V1. Any deviation MUST fail closed with `INCOMPATIBLE_SOURCE`:

| Dimension | Locked Canonical Value | Rejected Examples |
| --- | --- | --- |
| `venue` | `binance_um` | `binance_spot`, `binance_cm`, `deribit` |
| `instrument_type` | `usd_m_perpetual` | `cash_spot`, `coin_m_delivery`, `option` |
| `symbol` | `BTCUSDT` | `ETHUSDT`, `BTCUSD_PERP`, symbol aliases |
| `feed` | `TRADE_PRICE_KLINES` | `MARK_PRICE_KLINES`, `INDEX_PRICE_KLINES`, `PREMIUM_INDEX_KLINES` |
| `interval` | `5m` (`bar_interval_ms = 300_000`) | `1m`, `15m`, `1h`, mixed intervals |
| `source_endpoint` | `/fapi/v1/klines` | `/api/v3/klines`, `/fapi/v1/markPriceKlines`, `/dapi/v1/klines` |
| `horizon` | `24H` | `4H`, `72H` (72H remains P5-C2 `INSUFFICIENT_DATA 16/20`, no synthetic percentile) |

### Bar-Grid & OHLCV Validity Invariants
- `open_time_ms % 300_000 == 0` (exact UTC 5-minute grid).
- `close_time_ms == open_time_ms + 299_999` (Binance inclusive millisecond close).
- `end_exclusive_ms == close_time_ms + 1 == open_time_ms + 300_000`.
- Consecutive bars in the 289-bar window MUST satisfy `bar[i].open_time_ms - bar[i-1].open_time_ms == 300_000` for all `i = 1..288`; zero gaps, zero duplicates, zero interpolation.
- All 4 price fields (`open`, `high`, `low`, `close`) MUST be finite, strictly positive (`> 0`), and satisfy `low <= min(open, close) <= max(open, close) <= high`.
- `volume >= 0` and `quote_volume >= 0` (finite); `trade_count >= 0` and exact integer.
- **Zero-volume bars:** Retained if and only if closed, contiguous, finite, positive OHLC within valid bounds, and non-negative volumes/trade count (matching P5-B1 / P5-D0). Never silently dropped.

---

## 3. Raw HTTP Receipt Contract & Legacy Batch Freeze (Binding Decision 1)

### 3.1 Permanent Freeze & Ingestion Prohibition on Legacy Six Batches
> [!IMPORTANT]
> The six legacy backfill batches recorded inside `p5_d0_source_aware_gapfill_20261225T095335Z.json` (`SHA-256: 7e005bae47880942823e3c673cf8f7e892c6082e5dad8a028816e5a0280f7e5d`) **permanently remain `RAW_RECEIPT_UNVERIFIED`**.

- Although the 2026-12-25 cross-source audit confirmed `529/529` normalized float value agreement (`OLD_BACKFILL_VALUE_EQUAL_FLOAT`) against fresh Binance REST responses, float-level value agreement does **not** prove byte-level identity of the six unstored historical HTTP responses.
- **Hard Ingestion Prohibition:** Any V1 reconstructed store loader or seed importer MUST **reject** `p5_d0_source_aware_gapfill_20261225T095335Z.json` (and any batch identifier derived from those six legacy batches) at ingest time; legacy JSON files MUST NOT be ingested as V1 raw evidence.
- If an evaluator ever encounters a bar in the target window referencing a legacy batch or lacking an immutable raw entity receipt, it MUST set `legacy_unverified_batches_used = true` (when legacy provenance is present) and fail closed with `RAW_RECEIPT_UNVERIFIED` (`reason_code = "LEGACY_BATCH_PROHIBITED"`).

### 3.2 Mandatory Raw HTTP Entity Receipt Specification (V1 Generation)
Every `HISTORICAL_BACKFILL` bar eligible under V1 MUST trace directly to an immutable raw HTTP entity artifact stored **outside** Native-PIT, HAR-RV, P5-C2 archive, and Git repository roots, bound by a cryptographic sidecar manifest:

| Required Receipt Field | Mandatory Validation Rule |
| --- | --- |
| `request_url` & transport | Exact origin `https://fapi.binance.com/fapi/v1/klines?...` only; TLS certificate verification enabled; HTTP redirects (`3xx`) disabled; no URL userinfo, extra path segments, or fragment. |
| `query_params` | Reject duplicate query keys (HTTP parameter pollution) and unexpected keys; `symbol == "BTCUSDT"`, `interval == "5m"`, exact integer `startTime` and `endTime` (where specified), and integer `limit` satisfying `1 <= limit <= 1500` (Binance USD-M `/fapi/v1/klines` contract). |
| `http_status` | Strictly `200`. |
| `accept_encoding` | Request MUST explicitly send `Accept-Encoding: identity`. |
| `raw_content_encoding_header` & `effective_content_encoding` | Inspect **all** `Content-Encoding` response header occurrences (e.g., `get_all`, never single-value dict lookup). Reject duplicate `Content-Encoding` header lines even if every occurrence equals `"identity"`. Zero header occurrences (`raw_content_encoding_header = null`) OR exactly one occurrence equal to case-insensitive `"identity"` is **VALID** and normalizes to `effective_content_encoding = "identity"`. Any other value (e.g., `gzip`, `br`, `deflate`, `zstd`, or comma-separated multi-codings such as `"identity, gzip"`) fails closed with `RAW_RECEIPT_UNVERIFIED`. Receipt metadata preserves both fields and documents that hashed bytes are HTTP entity bytes read prior to JSON decode, not TLS/TCP frames. |
| `request_started_at_ms`, `response_received_at_ms` | Exact integer UTC ms (`type(x) is int`), `request_started_at_ms <= response_received_at_ms`. |
| Per-bar REST finality (**evaluated per bar**) | For **each individual bar** extracted from the HTTP `200` array, eligibility as finalized `HISTORICAL_BACKFILL` requires `request_started_at_ms > bar.close_time_ms` AND `response_received_at_ms <= request_time_ms` (in addition to `bar.close_time_ms < request_time_ms`). Evaluating finality **per bar** preserves closed finalized bars (e.g., bars `0..498`) inside an intact HTTP `200` receipt even when the trailing bar (`499`) was still forming during fetch; however, that unfinalized trailing bar is ineligible as finalized `HISTORICAL_BACKFILL`. If a closed bar inside the pinned 289-bar target window relies on an unfinalized REST bar (`request_started_at_ms <= bar.close_time_ms`) and has no valid finalized source, fail closed with `RAW_RECEIPT_UNVERIFIED` (`reason_code = "BACKFILL_BAR_UNFINALIZED_REQUEST"`). |
| `body_size_bytes` | Exact integer (`type(x) is int`), strictly satisfying `0 < len(disk_bytes) == body_size_bytes <= 4_000_000`. |
| Path, symlink & protected-root safety | Enforce canonical path containment, reject path traversal (`..`), reject symlinks/reparse-point escapes, and enforce protected-root exclusion (Native-PIT, HAR-RV, P5-C2 archive, Git repo) across **all three** paths: the parent receipt directory, the sidecar manifest file, and every `raw_entity_file`. |
| `wire_sha256` | Lowercase 64-hex `SHA-256` of exact raw UTF-8 entity bytes on disk **prior to JSON parsing**. |
| Sidecar binding & corrupt receipt rule | Sidecar manifest MUST exist in the same immutable receipt directory, parse as strict JSON, and match `report_sha256` and `raw_files_sha256[raw_entity_file] == wire_sha256 == sha256(disk_bytes)`. Any missing/corrupt sidecar or unreadable receipt (including unparseable `response_received_at_ms`) fails closed as `RAW_RECEIPT_UNVERIFIED` — never skipped as "future" data. |
| Strict JSON kline parsing | Decode raw bytes with `parse_constant` rejecting non-standard JSON tokens (`NaN`, `Infinity`, `-Infinity`) **at parse time** (do not rely solely on `math.isfinite()` after parsing). Top-level payload MUST be a JSON array; each kline entry MUST be a JSON array of **exact length `12`**. Integer slots (`[0]` open_time, `[6]` close_time, `[8]` trade_count) MUST pass exact **`type(x) is int`** (rejecting `bool`, which subclasses `int`, and floats). String slots (`[1]`–`[5]` OHLCV, `[7]` quote_volume) MUST pass `type(x) is str` and parse cleanly as finite `Decimal`. |
| Backfill–Backfill internal conflict rule (causal scope) | When >= 2 valid finalized backfill receipts with `response_received_at_ms <= request_time_ms` cover the same `open_time_ms`, compare all 7 canonical fields via exact `Decimal`: if equal (`EXACT` or `FORMAT_ONLY`, counting `FORMAT_ONLY` in `format_only_count`), select the earliest receipt by `(response_received_at_ms ASC, wire_sha256 ASC)`; if any `Decimal` field differs (`VALUE_MISMATCH`), increment `value_mismatch_count` and fail closed with `CROSS_SOURCE_MISMATCH`. Only the `wire_sha256` of the **winning/selected** receipt enters `raw_receipt_sha256_list`. |

### 3.3 Eligibility of the Three Fresh 2026-12-25 Raw Receipts
The three immutable raw HTTP entity files captured during the 2026-12-25 cross-source audit (`rest_entity_000.json`, `rest_entity_001.json`, `rest_entity_002.json`, covering `1,271` bars with verified `wire_sha256` and sidecar `fee1513c...`) may serve as a strict V1 seed dataset **only if** independent verification proves: (a) immutability, bar span, provenance, and sidecar hashes, (b) strict HTTP/JSON rules in §3.2 (including `Content-Encoding` header multiplicity via `get_all()` and `type(x) is int`), and (c) **per-bar finality `request_started_at_ms > bar.close_time_ms`** on every seeded bar.

Read-only offline Windows audit of those existing artifacts (`audit_p5_d0_seed_receipts_readonly.py`, zero network/DB/repo access) established: `entity_sha_chain = PASS`, `strict_json_and_12_slot_shape = PASS`, `per_bar_finality = PASS` (all `1,271` bars finalized with positive margins, including `rest_entity_002.json` trailing margin `21,965,811 ms`), and `reported_encoding_identity = PASS`. However, because the original capture script recorded `content_encoding` via single-value `headers.get(...)` rather than `get_all()`, `raw_http_header_multiplicity = UNVERIFIABLE_FROM_EXISTING_ARTIFACTS` and **`strict_v1_seed_eligibility = NOT_PROVEN_HEADER_MULTIPLICITY`**. Accordingly, those three artifacts cannot be retroactively promoted as strict V1 receipts without fresh captures preserving full header multiplicity; the six legacy batches also remain permanently `RAW_RECEIPT_UNVERIFIED`.

---

## 4. Cross-Source Parity & Finality Contract

Per-request parity checks MUST cover at minimum **all 289 bars of the pinned target window** (§5.4); full-store historical parity audits are separate offline tasks and MUST NOT become mandatory per-request HTTP latency. Only captures and raw receipts available at or before `request_time_ms` participate in parity comparison (later revisions MUST NOT alter an earlier snapshot's verdict).

Whenever multiple observations exist for a bar key in the pinned target window — across **Native–REST**, **Native–Native** (finalized captures), or **Backfill–Backfill** (valid finalized receipts) — comparison MUST evaluate all **7 canonical fields** using exact `Decimal` arithmetic (never approximate float tolerance):

- Checked fields: `open`, `high`, `low`, `close`, `volume`, `quote_volume`, `trade_count`.

| Bar Parity Class | Exact Condition | Contract Action |
| --- | --- | --- |
| `EXACT` | Raw string equal AND `Decimal(a) == Decimal(b)` across all 7 fields | **PASS** |
| `FORMAT_ONLY` | Raw string differs on >= 1 field (e.g., trailing decimal zeros `"87500.0"` vs `"87500.00"`), while `Decimal(a) == Decimal(b)` across all 7 fields | **PASS (Allowed)** — applies to Native–REST, Native–Native, and Backfill–Backfill; MUST be counted in `format_only_count` and surfaced in metadata |
| `VALUE_MISMATCH` | `Decimal(a) != Decimal(b)` on any of the 7 fields | **FAIL-CLOSED (`CROSS_SOURCE_MISMATCH`)** — increment `value_mismatch_count`; zero unresolved mismatches allowed |
| `UNCLOSED_NATIVE_SNAPSHOT` | Native capture has `request_started_ms <= close_time_ms` with no valid finalized Native capture at or before `request_time_ms` | **FAIL-CLOSED (`CROSS_SOURCE_MISMATCH`)** — increment `uncertain_native_finality_count`; cannot be certified as closed canonical bar |
| `NATIVE_BLOB_SHA_MISMATCH` | Earliest finalized Native capture blob fails `SHA-256` verification or is missing/corrupt | **FAIL-CLOSED (`CROSS_SOURCE_MISMATCH`)** — do **not** scan forward to a later capture to mask bitrot |

Additional invariant: for every selected finalized `NATIVE_PIT_OBSERVED` bar (§1.4), parsed values across all 7 canonical fields MUST exactly match the underlying `SHA-256`-verified raw Native blob from that selected finalized capture (and match `load_native_pit_bars()` on all bars where P4's earliest capture also satisfies `request_started_ms > close_time_ms`); any blob/parse discrepancy fails closed with `CROSS_SOURCE_MISMATCH`. Intentional divergence where P4's loader selected an earlier unfinalized capture is governed strictly by §1.4 (never silently suppressed or merged).

---

## 5. Separating `DATA_VALID` from `CURRENT_CONTEXT_VALID` & Freshness (Binding Decision 2)

> [!IMPORTANT]
> **Analytical validity (`DATA_VALID`) and live dashboard eligibility (`CURRENT_CONTEXT_VALID`) are strictly separate boolean gates.** A window that is 100% accurate in price, RV, and percentile can still be **STALE** and MUST NOT be rendered as live volatility context.

### 5.1 Two-Tier Validity Model

| Gate | Meaning | Required Conditions |
| --- | --- | --- |
| `data_valid` | The 24H RV and phase-matched 49-window percentile are mathematically, causally, and provenance-valid **for the historical window `[window_start_ms, window_end_exclusive_ms)`**. | Source identity (§2), causal availability & non-overlap (§5.3, §6.2), raw HTTP receipts (§3), cross-source parity (§4), 289-close contiguity (§2), and 49-reference ECDF (§6) ALL PASS. |
| `current_context_valid` | The result is eligible to be displayed as **current reconstructed market context** for this `CURRENT_REQUEST`. | `data_valid == true` **AND** latest closed bar passes live freshness against the server `CURRENT_REQUEST` clock (§5.2). |

### 5.2 Freshness Evaluation at `CURRENT_REQUEST` (Aligned with P4)
1. **Clock Authority:** Identical to P4 (`P4_LOCAL_RO_API_SPEC.md`), the server captures one UTC `request_time_ms` (`as_of_utc`) at request start. Client-supplied `as_of_utc`, replay headers, or clock overrides are rejected (`HTTP 400`) prior to Gate 1–7 evaluation (§7).
2. **Threshold:** `max_age_seconds` defaults to **`900`** (15 minutes) and MUST be an integer in **`1..900`** (identical to P4 `MAX_AGE = 900`; non-integer syntax -> `HTTP 400`, outside `1..900` -> `HTTP 422`).
3. **Age Definition (aligned with P4 `_read_health` and P2 freshness):**
   - `latest_closed_close_ms = window_end_exclusive_ms - 1`
   - `bar_age_ms = request_time_ms - latest_closed_close_ms`
   - Freshness passes **if and only if**:
     - `latest_closed_close_ms < request_time_ms` (strictly closed prior to request), **AND**
     - `bar_age_ms <= max_age_seconds * 1000` (exact boundary `bar_age_ms == 900_000` is fresh; `900_001` is `STALE`).
4. **Anti-Loophole Rule (Fetch-Time != Market Freshness):** Freshness is measured strictly from `latest_closed_close_ms` (market candle close), **never** from `response_received_at_ms` of a recent backfill download. Fetching a 6-hour-old candle 1 second before the request does **not** make that candle fresh.
5. **Stale Output Behavior:** When `data_valid == true` and `bar_age_ms > max_age_seconds * 1000`:
   - `status = "STALE"`, `reason_code = "LATEST_CLOSED_BAR_EXCEEDS_MAX_AGE"`
   - `data_valid = true`, `current_context_valid = false`
   - Keep `assessment_kind`, `semantic_label`, `source_identity`, `freshness`, `provenance`, `metric.phase_id`, `metric.metric_fingerprint`, `metric.archive_generation_id`, and `metric.effective_n` (`49`) populated (canonical schema §9.0).
   - **All live and rank-context metric fields MUST be `null`:** `current_raw_rv`, `rank_count`, `percentile_unrounded`, `percentile_rounded_ui`, `exact_tie`, `lower_reference`, `upper_reference`, `lower_distance`, `upper_distance`, `minimum_reference`, and `maximum_reference`. Historical analytical stats belong strictly in separate offline evidence, never inside live `STALE` responses.
   - *Concrete audited timing illustration:* Phase `118` (`2026-12-24T09:50:00Z .. 2026-12-25T09:50:00Z`, `latest_closed_close_ms = 1798192199999`, offline analytical audit `raw_rv = 0.0013413712769642164`, `35/49 = 71%`) evaluated at `2026-12-25T15:56:07.240Z` (`1798214167240`) has age **`21,967,241 ms`** (~6h 06m 07.241s > `900,000 ms`) -> `data_valid = true`, `current_context_valid = false`, `status = "STALE"`, all live/rank/reference metric fields `null`.

### 5.3 Causal First-Seen, `evaluation_now_ms` & Anti-Backdating Rules
Capture `evaluation_now_ms` from the server UTC wall clock at the end of evaluation, immediately prior to serializing the response. If `evaluation_now_ms < request_time_ms` (e.g., backward NTP step / clock regression), **do NOT clamp silently**; fail closed at Gate 2 (`CAUSAL_AVAILABILITY_VIOLATION`, `reason_code = "REQUEST_CLOCK_REGRESSION"`, `freshness.anti_backdating_ok = false`).

Every bar `b` in the pinned 289-bar window MUST satisfy all three causal inequalities:
1. `b.close_time_ms < request_time_ms` (no forming or future bars).
2. `b.first_seen_at_ms >= b.close_time_ms` (cannot be observed closed before close time; for `NATIVE_PIT_OBSERVED` also `b.request_started_ms > b.close_time_ms`, and for eligible `HISTORICAL_BACKFILL` also `b.request_started_at_ms > b.close_time_ms`).
3. `max(b.first_seen_at_ms for b in window_289) <= request_time_ms <= evaluation_now_ms`.

- Backdating `request_time_ms` to `window_end_exclusive_ms` or to an earlier timestamp to make stale or newly backfilled bars appear available earlier is strictly prohibited (`CAUSAL_AVAILABILITY_VIOLATION`).
- A reconstructed window is causally usable **only** at or after `max(first_seen_at_ms)` (`rank_only_usable_after_first_seen = true`).

### 5.4 Deterministic Four-Step `CURRENT_REQUEST` Selection (No Cherry-Picking / No Backstep)
First perform HTTP parameter validation (`as_of_utc` override / `max_age_seconds`), then freeze one server UTC `request_time_ms` at request start (`latest_possible_end_exclusive_ms = (request_time_ms // 300_000) * 300_000`) and run Gate 1 global checks (`source_identity`, P5-C2 archive + companion phase cache integrity, `request_time_ms >= PINNED_CUTOFF_MS`, `metric_fingerprint`). Then execute four distinct steps:

1. **Discover (Storage Scan — Read-Only, No Same-Request Network Fetch):**
   - Scan observations already durably present in Native-PIT (`?mode=ro`) and the configured immutable raw-receipt store. Never trigger new Binance REST fetches after `request_time_ms` is captured.
   - Retain defect metadata for every discovered record, including: unfinalized Native captures (`request_started_ms <= close_time_ms`), unfinalized REST bars (`request_started_at_ms <= bar.close_time_ms`), bars with incompatible source flags, off-grid timestamps, and corrupt/missing sidecars or receipts.
   - If a configured receipt/sidecar is corrupt to the extent that `response_received_at_ms` cannot be safely parsed (or fails path/symlink checks), **record a fatal corrupt-receipt fault** immediately — do **not** drop it as "future" data in Step 2.
2. **Availability (Causal Snapshot Filter — Valid Future Exclusion):**
   - For records with readable receipt/capture availability timestamps (`response_received_ms` for Native captures, finalized or unfinalized; `response_received_at_ms` for raw HTTP receipts): exclude records with `availability_ts_ms > request_time_ms` from the snapshot. Excluding legitimately later-arriving data is **normal snapshot isolation, NOT a causal error** (`NT-22`).
   - If a later-arriving receipt (`response_received_at_ms > request_time_ms`) is ever deliberately injected into an earlier request or directly supplied to Step 4 (`Evaluate`), Step 4 fails closed with `CAUSAL_AVAILABILITY_VIOLATION` (`NT-06`, `NT-22`).
   - Previously flagged corrupt unreadable-timestamp receipts from Step 1 remain flagged and are **never** excluded by Step 2.
3. **Pin Target (Single Deterministic Closed-Window Anchor — Zero Backstep):**
   - If Step 1 recorded any corrupt unreadable-timestamp receipt in the configured receipt store (and Gate 1–2 checks on readable global/window rules did not fail earlier), **fail closed** with `RAW_RECEIPT_UNVERIFIED` instead of silently pinning an older window.
   - Exclude ordinary, honestly labeled in-flight/forming observations (`close_time_ms >= request_time_ms` that are **not** marked finalized and **not** presented as finalized closed window bars) from closed-window pinning so that Binance's normal currently forming candle does not disrupt the latest legitimately closed 24H window. (However, if a forming/future bar is marked finalized, lies inside the pinned window, or is passed directly into Step 4 `Evaluate`, Step 4 fails closed with `CAUSAL_AVAILABILITY_VIOLATION` — `NT-07`.)
   - Keep **all** remaining snapshot-available candidate bars (`close_time_ms < request_time_ms`, or claiming finalized status, or off-grid) in `candidate_bars` — **explicitly including** unfinalized closed Native captures (`UNCLOSED_NATIVE_SNAPSHOT`), unfinalized closed REST bars, bars backed by legacy/unverified receipts, and bars with `VALUE_MISMATCH` or grid defects.
   - If `candidate_bars` is empty, fail closed with `DISCONTINUOUS` (`reason_code = "NO_ELIGIBLE_BARS"`).
   - Otherwise, fix the **unique deterministic target window** (for an on-grid anchor, `bar_end = bar.open_time_ms + 300_000`; for an off-grid bar whose `open_time_ms` exceeds or meets the latest on-grid closed bar, retain it as the trigger bar for Gate 2/Gate 5 failure without stepping back):
     - `target_end_exclusive_ms = max(bar.open_time_ms + 300_000 for bar in candidate_bars)`; if the leading candidate is off-grid or implies `bar.close_time_ms >= request_time_ms`, preserve the offending end for Gate 2 or Gate 5 failure; never round backward to an earlier clean phase.
     - `window_end_exclusive_ms = target_end_exclusive_ms`
     - `window_start_ms = target_end_exclusive_ms - 86_400_000`
     - `anchor_open_ms = window_start_ms - 300_000`
4. **Evaluate (Gates 2–6 on the Single Pinned 289-Bar Window Span):**
   - **Full-Span Interior Off-Grid Check (No Silent Skipping):** Scan **all** snapshot-available `candidate_bars` whose timestamps fall within or overlap the pinned target window span (`anchor_open_ms <= bar.open_time_ms < target_end_exclusive_ms` OR `anchor_open_ms <= bar.close_time_ms < target_end_exclusive_ms`), **not** only records keyed on the 289 expected timestamps `{anchor_open_ms, window_start_ms, ..., target_end_exclusive_ms - 300_000}`. If **any** candidate record in that span fails the 5m bar-grid invariant (`bar.open_time_ms % 300_000 != 0` or `bar.close_time_ms != bar.open_time_ms + 299_999`) — even when all 289 expected grid bars are present and the leading/target bar is on-grid — the evaluator MUST **never** ignore it as "outside the 289 keys" and MUST fail closed at Gate 5 with `DISCONTINUOUS` (`reason_code = "INTERIOR_OFF_GRID_RECORD"`, `NT-36`).
   - Evaluate Gates 2–6 (§7) strictly on the single pinned 289-bar grid `{anchor_open_ms, window_start_ms, ..., target_end_exclusive_ms - 300_000}` together with the full-span interior off-grid check above (or directly on an adversarial test window in unit tests such as `NT-06` and `NT-07`).
   - **Zero defect-hiding backstep:** Never step backward to an earlier `window_end_exclusive_ms` or alternative `phase_id` because the pinned window contains a corrupt receipt, `UNCLOSED_NATIVE_SNAPSHOT`, `VALUE_MISMATCH`, off-grid bar (leading or interior), gap, or unfavorable percentile.
   - If Gates 1–5 pass (`data_valid = true`) and `request_time_ms - (target_end_exclusive_ms - 1) > max_age_seconds * 1000`, return `STALE` with all live/rank/reference metric fields set to `null`.

---

## 6. RV Arithmetic, Phase-Matched Reference & ECDF Percentile Contract

### 6.1 Current 24H Reconstructed RV Formula
- Inputs: exactly **289 consecutive closed 5m closes** `C_0 .. C_288` (`C_0` is the preceding anchor close at `window_start_ms - 300_000`; `C_1 .. C_288` span `[window_start_ms, window_end_exclusive_ms)`).
- Compute **288 close-to-close log returns** and accumulate **directly** using the P2-compatible left-to-right loop:
  ```python
  acc = 0.0
  for i in range(1, 289):
      r = math.log(closes[i] / closes[i - 1])
      acc += r * r
  ```
- **Prefix-sum subtraction is permanently disallowed** (rejected in P5-D0 real-archive audit due to `20,568 / 42,336` rank disagreements against direct P2 accumulation).
- Use **unrounded raw RV** (`realized_variance_horizon`, finite `>= 0.0`) for ranking; never rank rounded display metrics, annualized volatility, or price excursions.

### 6.2 Reference Distribution & Companion 288-Phase Cache Lifecycle (Aligned with P5-C2)
- Reference source: the P5-C2 pinned, checksum-verified 50D Binance USD-M BTCUSDT 5m archive (`21` ZIP + `21` `.CHECKSUM`, `14,400` contiguous bars covering `2026-11-01T00:00:00Z` inclusive to `PINNED_CUTOFF_MS = 2026-12-21T00:00:00Z` exclusive).
- **Explicit Companion Cache Contract (Extending — Never Mutating — P5-C2 `VerifiedGeneration`):**
  - On `main@49429d1a`, `pit_research/p5_c2_archive_context.py` defines `VerifiedGeneration(generation_id, root, sources, stats_24h_json, stats_72h_json, source_count)`; it does **not** currently store the `288 x 49` raw RV phase table.
  - Any future implementation MUST introduce a separate, immutable **companion phase-RV cache** (e.g., `VerifiedPhaseRvGeneration`) constructed **together** with `VerifiedGeneration` during controlled startup (or controlled process restart) from the exact same 42 verified archive file fingerprints (`sources`), yielding:
    1. An identical `archive_generation_id` equal to `VerifiedGeneration.generation_id` (`SHA-256` over the same 42 `(path, size_bytes, mtime_ns, sha256, kind)` fingerprints);
    2. Canonical `metric_fingerprint`;
    3. Immutable precomputed `288 x 49` sorted direct-loop raw RV tables (`tuple[tuple[float, ...], ...]`), verified at startup for `effective_n == 49` across all 288 phases **and** `math.isfinite(x) and x >= 0.0` on every reference RV. Any non-finite, negative, or missing reference RV fails startup verification of the companion cache and serves Gate 1 **`INCOMPATIBLE_SOURCE`** (`reason_code = "REFERENCE_RV_INVALID"` or `"REFERENCE_WINDOW_COVERAGE_FAILED"`), **never** Gate 5 `DISCONTINUOUS`.
  - **Zero per-request ZIP opens, decompression, or SHA-256 re-hashes.**
  - **Synchronized Sticky Invalidation:** Per-request stat/path/symlink checks over the 42 resolved archive files MUST be synchronized between P5-C2 `PinnedHistoricalCache` and the companion phase-RV cache. Whenever any source file changes, disappears, or retargets a symlink (`ARCHIVE_CHANGED`), **both** caches invalidate sticky-permanently (Gate 1 `INCOMPATIBLE_SOURCE`); the companion cache MUST **never** serve stale 288-phase RVs after invalidation or across mismatched `archive_generation_id`s.
  - **Zero mutation to P5-C2 `historical_context`:** Existing `historical_context` (`besttime-p5-c2-historical-context-v1`) fields, 24H/72H outputs, and serialized JSON MUST remain completely unchanged.
  - Reject any request whose server `request_time_ms < PINNED_CUTOFF_MS` (Gate 1 `INCOMPATIBLE_SOURCE`, `reason_code = "ARCHIVE_CUTOFF_AFTER_REQUEST"`).
- **Phase selection:** computed strictly from `window_end_exclusive_ms` (never wall-clock `request_time_ms` or inclusive `close_time_ms`):
  - `phase_id = (window_end_exclusive_ms % 86_400_000) // 300_000` (`phase_id in 0..287`).
- **Strict sample coverage:** `effective_n == 49` (`min_effective_n == 49`) for every phase `0..287`. **Zero reduced-n fallback** (even if `n = 48 >= 20`).
- **Global no-overlap cutoff:** `window_start_ms >= PINNED_CUTOFF_MS` (earliest full 24H `window_end_exclusive_ms >= 2026-12-22T00:00:00Z`). Sharing only the boundary anchor close (`2026-12-20T23:55:00Z`) is permitted **only** if that anchor bar itself has valid `NATIVE_PIT_OBSERVED` or raw-receipt-verified `HISTORICAL_BACKFILL` provenance — never copied from the archive ZIP. Any return interval starting `< PINNED_CUTOFF_MS` fails closed with `CAUSAL_AVAILABILITY_VIOLATION` (`reason_code = "OVERLAPPING_REFERENCE"`).

### 6.3 Exact ECDF Ranking, Extreme-Rank Nullability & Identity Fingerprints
- Validate `math.isfinite(x) and x >= 0.0` on `current_raw_rv` (Gate 5 `DISCONTINUOUS`, `reason_code = "CURRENT_RV_NON_FINITE"` or `"CURRENT_RV_NEGATIVE"`) **before** calling `bisect_right`; reference RV finiteness/non-negativity is enforced at companion-cache startup under Gate 1 (§6.2).
- `rank_count = bisect_right(sorted_refs, current_raw_rv)` MUST equal the explicit oracle `sum(ref <= current_raw_rv for ref in sorted_refs)`.
- `percentile_unrounded = 100.0 * rank_count / 49`; `percentile_rounded_ui = round(percentile_unrounded)` (UI renders integer percentage only; resolution ~= `2.04` percentage points per sample).
- **Neighbor, Extreme & Tie Fields (on `VALID_CURRENT`):**
  - `minimum_reference = sorted_refs[0]`, `maximum_reference = sorted_refs[48]`.
  - `lower_reference = sorted_refs[rank_count - 1]` if `rank_count > 0` else `null`; `lower_distance = current_raw_rv - lower_reference` if `rank_count > 0` else `null`.
  - `upper_reference = sorted_refs[rank_count]` if `rank_count < 49` else `null`; `upper_distance = upper_reference - current_raw_rv` if `rank_count < 49` else `null`.
  - `exact_tie = bool(rank_count > 0 and current_raw_rv == sorted_refs[rank_count - 1])` (e.g., at `rank_count == 49`, `current_raw_rv == max` yields `exact_tie = true` with `upper_reference = null` and `upper_distance = null`, while `current_raw_rv > max` yields `exact_tie = false`).
- **Three Distinct Lineage Identifiers (Canonical Names):**
  1. `metric_fingerprint`: 64-hex lowercase SHA-256 of the versioned semantic descriptor anchored to `P5_D0_RV_PERCENTILE_COMPATIBILITY_CONTRACT.md@416f11704d1c75208b5b6bb3f9934465be501f75`. Exactly the **19 key names** and source values are reproduced here, except reconstructed mode intentionally sets `boundary_policy = "UTC_PHASE_MATCHED_5M"` rather than D0's proposal `TO_BE_SELECTED_BY_D0` (this is not D0 approval of phase C). Calculate the fingerprint from canonical compact JSON (`json.dumps(descriptor, sort_keys=True, separators=(',', ':'), ensure_ascii=False)`), never from pretty formatting or floating branch HEAD:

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
  2. `archive_generation_id`: P5-C2 `VerifiedGeneration.generation_id` (single canonical field name; never alias as `generation_id`).
  3. `phase_id`: selected UTC 5-minute phase (`0..287`).

---

## 7. HTTP Pre-Validation, Canonical Statuses & Deterministic Fail-Closed Priority Order

**HTTP Layer Validation Order (Strictly Before Gates 1–7):** Client-supplied `as_of_utc` / replay headers / clock overrides (`HTTP 400`), non-integer `max_age_seconds` (`HTTP 400`), and `max_age_seconds` outside `1..900` (`HTTP 422`) are rejected at the HTTP boundary **before** the Gate 1–7 evaluator runs. Gate 1 `ARCHIVE_CUTOFF_AFTER_REQUEST` (`NT-03`) applies exclusively when the **server UTC clock** `request_time_ms` is earlier than `PINNED_CUTOFF_MS`, never to a client-supplied `as_of_utc`.

When multiple evaluator conditions fail simultaneously, return **one deterministic status** according to the fixed priority table below. Structural, causal, receipt, parity, and continuity faults **strictly outrank** `STALE` so that corrupted or unverified data is never masked as mere staleness.

| Priority | Canonical Status | `data_valid` | `current_context_valid` | `effective_n` | Live / Rank / Ref Metric Fields | Trigger Conditions & Canonical `reason_code` Examples |
| :---: | --- | :---: | :---: | :---: | :---: | --- |
| **1** | `INCOMPATIBLE_SOURCE` | `false` | `false` | `null` | `null` | Wrong `venue` / `instrument_type` / `symbol` / `feed` / `interval` / `endpoint`; `horizon != "24H"`; P5-C2 archive or companion phase-RV cache missing / corrupt / sticky-invalidated (`ARCHIVE_CHANGED`); server `request_time_ms < PINNED_CUTOFF_MS` (`ARCHIVE_CUTOFF_AFTER_REQUEST`); `metric_fingerprint` mismatch; reference phase count `!= 49` (`REFERENCE_WINDOW_COVERAGE_FAILED`); startup reference RV non-finite or negative (`REFERENCE_RV_INVALID`). |
| **2** | `CAUSAL_AVAILABILITY_VIOLATION` | `false` | `false` | `49` | `null` | `max(first_seen_at_ms) > request_time_ms`; `evaluation_now_ms < request_time_ms` (`REQUEST_CLOCK_REGRESSION`); any bar `first_seen_at_ms < close_time_ms`; any bar `close_time_ms >= request_time_ms` inside pinned/direct window (forming/future bar); backdating or post-`request_time_ms` fetch injection; return overlap with pinned archive (`window_start_ms < PINNED_CUTOFF_MS`, `OVERLAPPING_REFERENCE`). |
| **3** | `RAW_RECEIPT_UNVERIFIED` | `false` | `false` | `49` | `null` | Any `HISTORICAL_BACKFILL` bar lacks a verifiable immutable raw HTTP entity receipt; corrupt/unreadable sidecar or receipt; legacy batch provenance (`LEGACY_BATCH_PROHIBITED`); `wire_sha256` / sidecar hash mismatch; `http_status != 200`; `Accept-Encoding != "identity"`, duplicate `Content-Encoding` header, or non-identity `Content-Encoding`; URL/query/TLS/redirect/size violation; non-strict JSON (`NaN`/`Infinity`) or malformed 12-element kline / non-`type(x) is int`; path traversal / symlink escape / protected-root overlap; per-bar unfinalized REST backfill (`request_started_at_ms <= bar.close_time_ms`, `BACKFILL_BAR_UNFINALIZED_REQUEST`). |
| **4** | `CROSS_SOURCE_MISMATCH` | `false` | `false` | `49` | `null` | Any unresolved `VALUE_MISMATCH` across 7-field `Decimal` comparison (Native–REST, Native–Native, or Backfill–Backfill); any `UNCLOSED_NATIVE_SNAPSHOT` (`request_started_ms <= close_time_ms` with no finalized Native capture); earliest finalized Native blob SHA failure (`NATIVE_BLOB_SHA_MISMATCH`); Native loader vs raw-blob parity discrepancy. (`FORMAT_ONLY` does **not** trigger this status.) |
| **5** | `DISCONTINUOUS` | `false` | `false` | `49` | `null` | Empty candidate set (`NO_ELIGIBLE_BARS`); fewer than 289 consecutive 5m bars; grid gap (`!= 300_000 ms`), leading or interior off-grid candidate record within the pinned window span (`INTERIOR_OFF_GRID_RECORD`), or duplicate open timestamp; non-positive / non-finite OHLC or broken OHLC bounds; negative volume or non-integral `trade_count`; non-finite or negative **current** raw RV (`CURRENT_RV_NON_FINITE`, `CURRENT_RV_NEGATIVE`). |
| **6** | `STALE` | **`true`** | **`false`** | `49` | **`null`** (all 11 fields) | Gates 1–5 PASS, **but** latest closed bar fails live freshness (`request_time_ms - latest_closed_close_ms > max_age_seconds * 1000`, `LATEST_CLOSED_BAR_EXCEEDS_MAX_AGE`). Valid as offline historical description only; **never** served as live dashboard percentile. |
| **7** | `VALID_CURRENT` | **`true`** | **`true`** | `49` | Populated (neighbors `null` only at `rank=0` / `rank=49`) | Gates 1–6 PASS (`bar_age_ms <= max_age_seconds * 1000`). Eligible for separate read-only dashboard display **only** after separate product approval and with mandatory provenance badges. |

---

## 8. Isolation, Security & Cross-Contract Consistency

### 8.1 Hard Isolation Prohibitions (Non-Negotiable)
Any future implementation of this contract MUST enforce these absolute boundaries:
1. **Native-PIT Canonical Store:** Read-only (`?mode=ro`) access only. Zero writes, inserts, updates, deletes, or receipt files inside `D:\pit_forward_evidence\btc_native_pit_v1` (or any configured `--pit-root`).
2. **HAR-RV Forward Ledger:** Zero imports of `forward_har.py`, zero reads of `har_rv_forward.sqlite`, and explicit startup rejection if any receipt or archive root overlaps `--har-rv-root`.
3. **PIT Research & Calibration:** Reconstructed series MUST NOT enter walk-forward training, OOS validation, feature stores claiming Native-PIT first-seen provenance, or model calibration.
4. **Execution & Trading:** `LIVE_TRADING = DISABLED`; zero exchange credentials, order placement, or strategy recommendation logic.
5. **P5-D0 Native Gate:** Reconstructed `VALID_CURRENT` responses MUST include `"native_field_gate": "BLOCKED_NATIVE_PIT_FIELD_PARITY"` (until an independent Native-only audit changes that gate) and MUST NEVER be counted as Native-PIT field parity evidence.

### 8.2 Consistency Matrix with Existing Contracts

| Existing Contract | Consistency Requirement |
| --- | --- |
| **P4 `CURRENT_REQUEST` (`P4_LOCAL_RO_API_SPEC.md`)** | Loopback `127.0.0.1` only; `BoundedSemaphore(4)` pre-thread admission; server-only UTC `as_of_utc` (client override → `400`); `max_age_seconds` in `1..900` (default `900`); opt-in sibling block only — **zero mutation** to P4's Native-PIT `reference_price`, `display_state`, `snapshot_digest`, `stress_grid`, or `position_review`. When opt-in is off, P4 JSON bytes remain bit-for-bit identical. |
| **P5-C2 Historical Cache (`P5_C2_PINNED_ARCHIVE_API_UI_CONTRACT.md`)** | Adds a separate, immutable companion 288-phase RV cache bound to the exact same startup-verified 42 archive fingerprints and `generation_id`, with synchronized sticky invalidation (`ARCHIVE_CHANGED`), zero per-request ZIP/SHA rehash, protected-root exclusion, and `ARCHIVE_CUTOFF_AFTER_REQUEST`. Never mutates `VerifiedGeneration` semantics or existing `historical_context` 24H/72H fields, and never promotes 72H (`16/20`). |
| **P5-D0 Compatibility (`P5_D0_RV_PERCENTILE_COMPATIBILITY_CONTRACT.md`)** | Preserves exact 289-close/288-return direct `rv += r*r` formula, rejects prefix-sum, requires `effective_n == 49` across all 288 phases with zero reduced-n fallback, enforces `window_start_ms >= PINNED_CUTOFF_MS`, and uses `bisect_right` + oracle + `metric_fingerprint`. |
| **Network Fetch Boundary (Future Implementation)** | Any future Binance REST backfill acquisition MUST remain strictly outside synchronous P4 Native-PIT SQLite transactions and subject to explicit operator opt-in, bounded timeout/payload size (`<= 4 MB`), and immutable local receipt storage — never hidden inside `load_shared_market_snapshot()`. |

---

## 9. Canonical Response Schema & Illustrative Contract Fixtures (Design Only — Not Implemented)

> [!NOTE]
> The schema table locks exact field names, types, and nullability across **all** evaluator statuses. The JSON payloads in §9.1–§9.2 are **illustrative schema fixtures only**, not live outputs or authorized API endpoints.

### 9.0 Canonical Response Schema (`besttime-reconstructed-rv24h-context-v1`)

| Field Path | Type | `VALID_CURRENT` | `STALE` (`data_valid=true`) | Gate 1–5 Failure (`data_valid=false`) | Notes |
| --- | --- | --- | --- | --- | --- |
| `schema_version` | `string` | Required (`"besttime-reconstructed-rv24h-context-v1"`) | Required | Required | Constant |
| `status` | `enum` | `"VALID_CURRENT"` | `"STALE"` | Gate 1–5 status | Closed 7-value enum (§7) |
| `reason_code` | `string \| null` | `null` | `"LATEST_CLOSED_BAR_EXCEEDS_MAX_AGE"` | Required string | Non-null for all non-`VALID_CURRENT` |
| `data_valid` | `bool` | `true` | `true` | `false` | Analytical validity gate |
| `current_context_valid` | `bool` | `true` | `false` | `false` | Live dashboard eligibility gate |
| `source_mode` | `string` | Required (`"RECONSTRUCTED_CONTEXT_ONLY"`) | Required | Required | Constant |
| `assessment_kind` | `string` | Required (`"RETROSPECTIVE_OR_RECONSTRUCTED_DESCRIPTIVE_NOT_PIT"`) | Required | Required | Constant |
| `semantic_label` | `string` | Required (`"HISTORICAL_DESCRIPTIVE_NOT_PREDICTIVE"`) | Required | Required | Constant |
| `source_identity` | `object` | Required (7 locked keys) | Required | Required | Observed/configured `venue`, `instrument_type`, `symbol`, `feed`, `interval`, `source_endpoint`, `horizon` |
| `freshness.request_as_of_ms` | `int` | Required | Required | Required | Server UTC ms captured at request start |
| `freshness.evaluation_now_ms` | `int` | Required (`>= request_as_of_ms`) | Required (`>= request_as_of_ms`) | Required | Server UTC ms at end of evaluation; `< request_as_of_ms` -> `REQUEST_CLOCK_REGRESSION` |
| `freshness.window_start_ms` | `int \| null` | Required | Required | `int` if pinned, else `null` | `target_end_exclusive_ms - 86_400_000` |
| `freshness.window_end_exclusive_ms` | `int \| null` | Required | Required | `int` if pinned, else `null` | Exclusive window end |
| `freshness.latest_closed_close_ms` | `int \| null` | Required | Required | `int` if pinned, else `null` | `window_end_exclusive_ms - 1` |
| `freshness.bar_age_ms` | `int \| null` | Required (`<= max_age_ms`) | Required (`> max_age_ms`) | `int` if pinned, else `null` | `request_as_of_ms - latest_closed_close_ms` |
| `freshness.max_age_seconds` | `int` | Required (`1..900`) | Required (`1..900`) | Required (`1..900`) | Default `900` |
| `freshness.fresh_within_threshold` | `bool \| null` | `true` | `false` | `null` | Freshness not evaluated when Gates 1–5 fail |
| `freshness.max_source_first_seen_at_ms` | `int \| null` | Required (`<= request_as_of_ms`) | Required (`<= request_as_of_ms`) | `int` if computed, else `null` | Max `first_seen_at_ms` across window |
| `freshness.anti_backdating_ok` | `bool \| null` | `true` | `true` | `false` on Gate 2; `true` if Gate 2 passed; `null` on Gate 1 | Causal check outcome |
| `provenance.window_bar_count` | `int \| null` | `289` | `289` | `int` if counted, else `null` | Exact bar count evaluated |
| `provenance.native_bar_count` | `int \| null` | Required (`0..289`) | Required (`0..289`) | `int` if counted, else `null` | `native + backfill == 289` when `data_valid=true` |
| `provenance.backfill_bar_count` | `int \| null` | Required (`0..289`) | Required (`0..289`) | `int` if counted, else `null` | Exact count from verified receipts |
| `provenance.backfill_ratio` | `float \| null` | Required (`backfill / 289`) | Required (`backfill / 289`) | `null` | Exact ratio over 289 bars |
| `provenance.stitch_boundary_count` | `int \| null` | Required (`0..288`) | Required (`0..288`) | `null` | Transitions across 288 return pairs |
| `provenance.native_source_identity` | `string \| null` | Required | Required | `string` if opened, else `null` | Opaque read-only store ID (no OS path) |
| `provenance.skipped_unfinalized_native_capture_count` | `int` | Required (`>= 0`) | Required (`>= 0`) | Required (`>= 0`) | Unfinalized captures skipped for later finalized capture |
| `provenance.format_only_count` | `int` | Required (`>= 0`) | Required (`>= 0`) | Required (`>= 0`) | Across Native–REST, Native–Native, Backfill–Backfill |
| `provenance.value_mismatch_count` | `int` | `0` | `0` | Required (`>= 0`) | 7-field `Decimal` discrepancies |
| `provenance.uncertain_native_finality_count` | `int` | `0` | `0` | Required (`>= 0`) | `UNCLOSED_NATIVE_SNAPSHOT` count |
| `provenance.legacy_unverified_batches_used` | `bool` | `false` | `false` | Required (`bool`) | `true` only if legacy provenance detected |
| `provenance.raw_receipt_sha256_list` | `list[str]` | Required (unique, sorted) | Required (unique, sorted) | Required (`[]` if none selected) | Canonical name (replaces `raw_receipt_ids`); **winning** receipts only |
| `metric.phase_id` | `int \| null` | Required (`0..287`) | Required (`0..287`) | `int` if on-grid pinned, else `null` | `(window_end_exclusive_ms % 86_400_000) // 300_000` |
| `metric.metric_fingerprint` | `string \| null` | Required (64-hex) | Required (64-hex) | `string` if loaded, else `null` | Locked PR #13 `416f1170` descriptor SHA-256 |
| `metric.archive_generation_id` | `string \| null` | Required (64-hex) | Required (64-hex) | `string` if archive valid, else `null` | Canonical name (never `generation_id`) |
| `metric.prefix_sum_used` | `bool` | `false` | `false` | `false` | Permanently `false` |
| `metric.formula` | `string` | `"RIGHT_CONTINUOUS_ECDF_LE_V1"` | `"RIGHT_CONTINUOUS_ECDF_LE_V1"` | `"RIGHT_CONTINUOUS_ECDF_LE_V1"` | Constant |
| `metric.effective_n` | `int \| null` | `49` | `49` | `null` on Gate 1; `49` on Gates 2–5 | Strict 49; no reduced-n fallback |
| `metric.current_raw_rv` | `float \| null` | Required (`>= 0.0`, finite) | **`null`** | **`null`** | Unrounded direct `acc += r * r` |
| `metric.rank_count` | `int \| null` | Required (`0..49`) | **`null`** | **`null`** | `bisect_right` oracle count |
| `metric.percentile_unrounded` | `float \| null` | Required (`100.0 * rank_count / 49`) | **`null`** | **`null`** | Exact unrounded ECDF percent |
| `metric.percentile_rounded_ui` | `int \| null` | Required (`0..100`) | **`null`** | **`null`** | `round(percentile_unrounded)` |
| `metric.exact_tie` | `bool \| null` | Required | **`null`** | **`null`** | `rank_count > 0 and rv == ref[rank_count - 1]` |
| `metric.lower_reference` | `float \| null` | `float` if `rank_count > 0`, else `null` | **`null`** | **`null`** | `sorted_refs[rank_count - 1]` |
| `metric.upper_reference` | `float \| null` | `float` if `rank_count < 49`, else `null` | **`null`** | **`null`** | `sorted_refs[rank_count]` |
| `metric.lower_distance` | `float \| null` | `float` if `rank_count > 0`, else `null` | **`null`** | **`null`** | `current_raw_rv - lower_reference` |
| `metric.upper_distance` | `float \| null` | `float` if `rank_count < 49`, else `null` | **`null`** | **`null`** | `upper_reference - current_raw_rv` |
| `metric.minimum_reference` | `float \| null` | Required | **`null`** | **`null`** | `sorted_refs[0]` |
| `metric.maximum_reference` | `float \| null` | Required | **`null`** | **`null`** | `sorted_refs[48]` |
| `governance` | `object` | Required (6 locked keys) | Required | Required | `native_field_gate`, `p5_d1`, `historical_not_predictive`, `independent_oos`, `live_trading`, `har_rv_outcomes_access` |

### 9.1 `VALID_CURRENT` Example (Pure Synthetic Fixture — All Gates Pass)
> [!NOTE]
> **Purely synthetic fixture:** Uses synthetic timestamps (`2026-12-24T16:05:00Z .. 2026-12-25T16:05:00Z`, `phase_id = (16 * 60 + 5) / 5 = 193`), synthetic uniform 49-reference distribution `ref_k = 0.0001 * k` (`k = 1..49`, `[0.0001, ..., 0.0049]`), and synthetic `current_raw_rv = 0.00245` (`rank_count = 24 / 49`, `percentile_unrounded = 48.97959183673469`, `percentile_rounded_ui = 49`, `lower_reference = 0.0024`, `upper_reference = 0.0025`, `lower_distance = 0.00005`, `upper_distance = 0.00005`). Contains **zero** numbers copied from the real phase-118 field audit.

```json
{
  "schema_version": "besttime-reconstructed-rv24h-context-v1",
  "status": "VALID_CURRENT",
  "reason_code": null,
  "data_valid": true,
  "current_context_valid": true,
  "source_mode": "RECONSTRUCTED_CONTEXT_ONLY",
  "assessment_kind": "RETROSPECTIVE_OR_RECONSTRUCTED_DESCRIPTIVE_NOT_PIT",
  "semantic_label": "HISTORICAL_DESCRIPTIVE_NOT_PREDICTIVE",
  "source_identity": {
    "venue": "binance_um",
    "instrument_type": "usd_m_perpetual",
    "symbol": "BTCUSDT",
    "feed": "TRADE_PRICE_KLINES",
    "interval": "5m",
    "source_endpoint": "/fapi/v1/klines",
    "horizon": "24H"
  },
  "freshness": {
    "request_as_of_ms": 1798215000000,
    "evaluation_now_ms": 1798215000018,
    "window_start_ms": 1798128300000,
    "window_end_exclusive_ms": 1798214700000,
    "latest_closed_close_ms": 1798214699999,
    "bar_age_ms": 300001,
    "max_age_seconds": 900,
    "fresh_within_threshold": true,
    "max_source_first_seen_at_ms": 1798214705200,
    "anti_backdating_ok": true
  },
  "provenance": {
    "window_bar_count": 289,
    "native_bar_count": 210,
    "backfill_bar_count": 79,
    "backfill_ratio": 0.27335640138408306,
    "stitch_boundary_count": 2,
    "native_source_identity": "btc_native_pit_v1",
    "skipped_unfinalized_native_capture_count": 0,
    "format_only_count": 0,
    "value_mismatch_count": 0,
    "uncertain_native_finality_count": 0,
    "legacy_unverified_batches_used": false,
    "raw_receipt_sha256_list": ["<64-hex-wire-sha256>"]
  },
  "metric": {
    "phase_id": 193,
    "metric_fingerprint": "<64-hex-descriptor-sha256>",
    "archive_generation_id": "<64-hex-p5-c2-generation-id>",
    "prefix_sum_used": false,
    "formula": "RIGHT_CONTINUOUS_ECDF_LE_V1",
    "effective_n": 49,
    "current_raw_rv": 0.00245,
    "rank_count": 24,
    "percentile_unrounded": 48.97959183673469,
    "percentile_rounded_ui": 49,
    "exact_tie": false,
    "lower_reference": 0.0024,
    "upper_reference": 0.0025,
    "lower_distance": 0.00005,
    "upper_distance": 0.00005,
    "minimum_reference": 0.0001,
    "maximum_reference": 0.0049
  },
  "governance": {
    "native_field_gate": "BLOCKED_NATIVE_PIT_FIELD_PARITY",
    "p5_d1": "NOT_AUTHORIZED",
    "historical_not_predictive": true,
    "independent_oos": false,
    "live_trading": "DISABLED",
    "har_rv_outcomes_access": "NONE"
  }
}
```

### 9.2 `STALE` Example (Audited Phase-118 Timing + Illustrative V1 Provenance — Live & Rank Metrics Suppressed)
> [!NOTE]
> Timing reflects the audited `2026-12-25` phase-118 evaluation (`window_end_exclusive_ms = 1798192200000 = 2026-12-25T09:50:00Z`, `phase_id = 118`, `request_as_of_ms = 1798214167240 = 2026-12-25T15:56:07.240Z`, `bar_age_ms = 21967241 > 900000`). Provenance illustrates a compliant **re-captured V1 receipt** scenario (`native_bar_count = 173`, `backfill_bar_count = 116`, illustrative `stitch_boundary_count = 2` — *not* an asserted real-audit transition count); the six frozen legacy batches from `2026-12-25T09:53:35Z` remain permanently `RAW_RECEIPT_UNVERIFIED`. All 11 live/rank/reference/neighbor/distance metric fields are `null`.

```json
{
  "schema_version": "besttime-reconstructed-rv24h-context-v1",
  "status": "STALE",
  "reason_code": "LATEST_CLOSED_BAR_EXCEEDS_MAX_AGE",
  "data_valid": true,
  "current_context_valid": false,
  "source_mode": "RECONSTRUCTED_CONTEXT_ONLY",
  "assessment_kind": "RETROSPECTIVE_OR_RECONSTRUCTED_DESCRIPTIVE_NOT_PIT",
  "semantic_label": "HISTORICAL_DESCRIPTIVE_NOT_PREDICTIVE",
  "source_identity": {
    "venue": "binance_um",
    "instrument_type": "usd_m_perpetual",
    "symbol": "BTCUSDT",
    "feed": "TRADE_PRICE_KLINES",
    "interval": "5m",
    "source_endpoint": "/fapi/v1/klines",
    "horizon": "24H"
  },
  "freshness": {
    "request_as_of_ms": 1798214167240,
    "evaluation_now_ms": 1798214167255,
    "window_start_ms": 1798105800000,
    "window_end_exclusive_ms": 1798192200000,
    "latest_closed_close_ms": 1798192199999,
    "bar_age_ms": 21967241,
    "max_age_seconds": 900,
    "fresh_within_threshold": false,
    "max_source_first_seen_at_ms": 1798214165949,
    "anti_backdating_ok": true
  },
  "provenance": {
    "window_bar_count": 289,
    "native_bar_count": 173,
    "backfill_bar_count": 116,
    "backfill_ratio": 0.4013840830449827,
    "stitch_boundary_count": 2,
    "native_source_identity": "btc_native_pit_v1",
    "skipped_unfinalized_native_capture_count": 0,
    "format_only_count": 0,
    "value_mismatch_count": 0,
    "uncertain_native_finality_count": 0,
    "legacy_unverified_batches_used": false,
    "raw_receipt_sha256_list": ["<64-hex-wire-sha256-recaptured-v1-receipt>"]
  },
  "metric": {
    "phase_id": 118,
    "metric_fingerprint": "<64-hex-descriptor-sha256>",
    "archive_generation_id": "<64-hex-p5-c2-generation-id>",
    "prefix_sum_used": false,
    "formula": "RIGHT_CONTINUOUS_ECDF_LE_V1",
    "effective_n": 49,
    "current_raw_rv": null,
    "rank_count": null,
    "percentile_unrounded": null,
    "percentile_rounded_ui": null,
    "exact_tie": null,
    "lower_reference": null,
    "upper_reference": null,
    "lower_distance": null,
    "upper_distance": null,
    "minimum_reference": null,
    "maximum_reference": null
  },
  "governance": {
    "native_field_gate": "BLOCKED_NATIVE_PIT_FIELD_PARITY",
    "p5_d1": "NOT_AUTHORIZED",
    "historical_not_predictive": true,
    "independent_oos": false,
    "live_trading": "DISABLED",
    "har_rv_outcomes_access": "NONE"
  }
}
```

---

## 10. Acceptance Criteria & Mandatory Negative Test Matrix

### 10.1 Contract Acceptance Criteria
- **AC-RC-01 (Source & Origin Clarity):** Every bar in the 289-bar window is explicitly classified as `NATIVE_PIT_OBSERVED` or `HISTORICAL_BACKFILL`; provenance ratios are computed over that exact 289-bar window.
- **AC-RC-02 (Legacy Batch Freeze):** The 6 legacy backfill batches remain permanently `RAW_RECEIPT_UNVERIFIED` and cannot be accepted by any V1 evaluator.
- **AC-RC-03 (Raw Receipt Integrity & Per-Bar REST Finality):** For each backfill bar require HTTP 200 immutable entity/SHA/sidecar, strict identity encoding, validated headers, params, JSON, and `request_started_at_ms > bar.close_time_ms`; reject duplicate headers, query pollution, non-finite JSON and unfinalized trailing bars.
- **AC-RC-04 (All-Source Decimal Parity, Native Finality & Bitrot):** Compare all seven fields in Native–REST, Native–Native and Backfill–Backfill within the pinned 289-bar causal window. `FORMAT_ONLY` is allowed and counted; `VALUE_MISMATCH`, unresolved `UNCLOSED_NATIVE_SNAPSHOT`, and earliest finalized blob SHA failure must fail closed without changing P4 first-seen.
- **AC-RC-05 (Two-Tier Validity & Four-Step CURRENT_REQUEST Selection):** Separate `data_valid` and `current_context_valid`; execute Discover, Availability, Pin Target, Evaluate with no future fetch injection or defect-hiding backstep; flag corrupt unreadable receipts and all off-grid candidate records within the pinned window span (both leading and interior — never silently skipped outside the 289 expected keys), and exclude honest in-flight observations. `STALE` nulls all 11 live/rank/reference metric fields.
- **AC-RC-06 (Causal First-Seen & Evaluation Clock):** Enforce `max(first_seen_at_ms) <= request_time_ms <= evaluation_now_ms`, per-bar Native/REST request-start finality, and no backdating; capture `evaluation_now_ms` before response serialization and fail closed on `REQUEST_CLOCK_REGRESSION`.
- **AC-RC-07 (Exact RV, Companion Cache & ECDF Parity):** Direct 288-term `rv += r*r` loop only (no prefix-sum), companion 288-phase RV cache synchronized with P5-C2 `generation_id` and sticky invalidation, strict `effective_n == 49`, `window_start_ms >= PINNED_CUTOFF_MS`, `bisect_right` == explicit oracle, and `NaN`/`Inf`/negative guard before ranking.
- **AC-RC-08 (Fixed Precedence):** Simultaneous failures always yield the single highest-priority status from §7.
- **AC-RC-09 (P4 / P5-C2 Invariance):** Opt-out P4 responses are byte-identical; failures in reconstructed context never mutate or break Native-PIT operational outputs or P5-C2 `historical_context`.
- **AC-RC-10 (Strict Isolation):** Zero writes to Native-PIT, zero reads of HAR-RV outcomes, zero promotion to Native-PIT or P5-D0 PASS, `LIVE_TRADING = DISABLED`.

### 10.2 Mandatory Deterministic Offline Negative Test Matrix (For Any Future Implementation PR)

| Test ID | Scenario / Adversarial Input | Expected Status | Required Assertions |
| --- | --- | --- | --- |
| `NT-01` | Wrong symbol (`ETHUSDT`), wrong feed (`markPriceKlines`), or `horizon = 72H` | `INCOMPATIBLE_SOURCE` | `data_valid=false`, `percentile=null`, no BTC fallback |
| `NT-02` | P5-C2 archive file modified/deleted/symlink-swapped after startup (`ARCHIVE_CHANGED`) | `INCOMPATIBLE_SOURCE` | Sticky invalidation preserved; `percentile=null`; no stale cache fallback |
| `NT-03` | `request_time_ms < PINNED_CUTOFF_MS` (`2026-12-20T23:59:59Z`) | `INCOMPATIBLE_SOURCE` | `reason_code=ARCHIVE_CUTOFF_AFTER_REQUEST`, `percentile=null` |
| `NT-04` | Archive phase has `48` instead of `49` valid reference windows | `INCOMPATIBLE_SOURCE` | `reason_code=REFERENCE_WINDOW_COVERAGE_FAILED`, no reduced-n fallback |
| `NT-05` | Window return overlaps archive (`window_end_exclusive = 2026-12-21T12:00:00Z`) | `CAUSAL_AVAILABILITY_VIOLATION` | `reason_code=OVERLAPPING_REFERENCE`, `percentile=null` |
| `NT-06` | `max(first_seen_at_ms) > request_time_ms` (backdating attempt) | `CAUSAL_AVAILABILITY_VIOLATION` | `anti_backdating_ok=false`, `percentile=null` |
| `NT-07` | Window contains an unclosed / future bar (`close_time_ms >= request_time_ms`) | `CAUSAL_AVAILABILITY_VIOLATION` | Rejected before RV computation; `percentile=null` |
| `NT-08` | Any bar backed only by one of the 6 legacy gapfill batches | `RAW_RECEIPT_UNVERIFIED` | `legacy_unverified_batches_used=true` rejected; `percentile=null` |
| `NT-09` | 1-byte tamper in raw HTTP entity file, missing sidecar, `gzip` encoding, or `HTTP 429` | `RAW_RECEIPT_UNVERIFIED` | `wire_sha256` / sidecar / encoding gate fails closed; `percentile=null` |
| `NT-10` | 1-ULP / Decimal `VALUE_MISMATCH` in `close`, `volume`, `quote_volume`, or `trade_count` | `CROSS_SOURCE_MISMATCH` | `value_mismatch_count >= 1`, `percentile=null` |
| `NT-11` | `FORMAT_ONLY` difference (`"87500.0"` vs `"87500.00"`) with identical Decimal values and fresh clock | `VALID_CURRENT` | Allowed; `format_only_count >= 1`, `value_mismatch_count == 0` |
| `NT-12` | Native bar with `request_started_ms <= close_time_ms` (`UNCLOSED_NATIVE_SNAPSHOT`) | `CROSS_SOURCE_MISMATCH` | `uncertain_native_finality_count >= 1`, `percentile=null` |
| `NT-13` | 288 bars (1 missing bar), non-5m timestamp offset, `close <= 0`, or `NaN`/`Inf` RV | `DISCONTINUOUS` | Rejected before `bisect_right`; `percentile=null` |
| `NT-14` | Exact freshness boundary: `bar_age_ms == 900_000` vs `bar_age_ms == 900_001` | `VALID_CURRENT` then `STALE` | `900_000` populates percentile; `900_001` returns `data_valid=true`, `current_context_valid=false`, `percentile=null` |
| `NT-15` | 6-hour-old bar freshly downloaded 1 second ago (`response_received_at_ms = request_time_ms - 1000`) | `STALE` | Proves fetch-time cannot override candle-close freshness; `percentile=null` |
| `NT-16` | Multi-fault precedence: (`STALE` + `RAW_RECEIPT_UNVERIFIED`), (`DISCONTINUOUS` + `CAUSAL_AVAILABILITY_VIOLATION`), (`CROSS_SOURCE_MISMATCH` + `INCOMPATIBLE_SOURCE`) | `RAW_RECEIPT_UNVERIFIED`, `CAUSAL_AVAILABILITY_VIOLATION`, `INCOMPATIBLE_SOURCE` | Single deterministic highest-priority status per §7; never masked as `STALE` |
| `NT-17` | ECDF exact/repeated ties, rank 0 (< min), rank 49 (==max/>max), and `math.nextafter(x, ±inf)` | `VALID_CURRENT` | `bisect_right == explicit_oracle`, rank 0 has `lower_reference=null`; rank 49 has `upper_reference=null`; `exact_tie=true` at ==max, false at >max; `prefix_sum_used=false` |
| `NT-18` | Isolation & P4 invariance: adversarial HAR-RV path, read-only Native-PIT hash check, opt-out P4 byte diff | PASS | Zero Native-PIT writes, zero HAR-RV reads, identical opt-out P4 bytes, `LIVE_TRADING=DISABLED` |
| `NT-19` | Phase/timestamp consistency across `00:00Z -> p=0`, `00:05Z -> p=1`, `09:50Z -> p=118`, `16:05Z -> p=193`, `23:55Z -> p=287` and `23:59:59.999Z` vs `00:00:00.000Z` | `VALID_CURRENT` | Exact `phase_id = (window_end_exclusive_ms % 86_400_000) // 300_000`; zero off-by-one from inclusive close or wall clock |
| `NT-20` | Native finality divergence vs P4 loader: earliest Native capture has `request_started_ms <= close_time_ms < response_received_ms`, followed by later finalized capture at `T_final` | `VALID_CURRENT` (if `request >= T_final`) / `CROSS_SOURCE_MISMATCH` (if `request < T_final`) | P4 `load_native_pit_bars()` untouched; evaluator skips unfinalized capture, uses `first_seen_at_ms = T_final` (never earlier unfinalized timestamp), records `skipped_unfinalized_native_capture_count >= 1`, and fails `UNCLOSED_NATIVE_SNAPSHOT` before `T_final` |
| `NT-21` | Deterministic window selection — no cherry-picking / no defect-hiding backstep: newest observed bar has unverified receipt (or `VALUE_MISMATCH` / gap), while `-5m` window would be clean | `RAW_RECEIPT_UNVERIFIED` / `CROSS_SOURCE_MISMATCH` / `DISCONTINUOUS` | Evaluator does **not** step back to `-5m` or another phase; fails closed on the single deterministic target window |
| `NT-22` | Post-`request_time_ms` fetch injection: backfill receipt arrives at `response_received_at_ms = request_time_ms + 1` | `CAUSAL_AVAILABILITY_VIOLATION` (if injected) or excluded from snapshot | Newly fetched bar cannot satisfy the already-started request; eligible only on a later request with `request_time_ms >= response_received_at_ms` |
| `NT-23` | Companion 288-phase RV cache synchronized sticky invalidation & P5-C2 `historical_context` invariance | `INCOMPATIBLE_SOURCE` (`ARCHIVE_CHANGED`) | Mutating any of the 42 archive files invalidates both P5-C2 and companion phase-RV caches together; old 288-phase RVs never served; valid P5-C2 `historical_context` schema unchanged |
| `NT-24` | HTTP `Content-Encoding` header variants: absent (`null`) vs `"identity"` vs `"gzip"` / `"br"` / `"identity, gzip"` | `VALID_CURRENT` (absent or `"identity"`) / `RAW_RECEIPT_UNVERIFIED` (compressed) | Absent header normalizes to `effective_content_encoding = "identity"` with `raw_content_encoding_header = null`; any non-identity encoding fails closed |
| `NT-25` | REST capture starts pre-close and arrives post-close | `RAW_RECEIPT_UNVERIFIED` | Affected unfinalized trailing bar fails; earlier finalized batch bars remain eligible |
| `NT-26` | Causal snapshot excludes newer receipt but keeps corrupt/off-grid candidate for failure | `DISCONTINUOUS / RAW_RECEIPT_UNVERIFIED` | No -5m fallback; injected later receipt directly evaluated fails causal Gate 2 |
| `NT-27` | Native–Native finalized revision differs in any of 7 Decimal fields | `CROSS_SOURCE_MISMATCH` | Compare only by request time; later revisions do not rewrite old verdict |
| `NT-28` | Backfill–Backfill equal/FORMAT_ONLY/conflict; same received timestamp | `VALID_CURRENT / CROSS_SOURCE_MISMATCH` | Tie-break `(response_received_at_ms,wire_sha256)` and sorted unique winning hashes; conflicts fail |
| `NT-29` | Earliest finalized Native blob corrupt, later finalized blob valid | `CROSS_SOURCE_MISMATCH` | `NATIVE_BLOB_SHA_MISMATCH`; no corruption-masking fallforward |
| `NT-30` | Full response schema and nullability for VALID_CURRENT, STALE and Gate 1–5 | `SCHEMA_PASS` | Provenance complete, 11 STALE metrics null, rank 0/49 neighbor boundaries |
| `NT-31` | NTP backward step makes evaluation_now_ms < request_time_ms | `CAUSAL_AVAILABILITY_VIOLATION` | `REQUEST_CLOCK_REGRESSION`, never clamp |
| `NT-32` | Duplicate HTTP header/query; malformed JSON, NaN/Inf, invalid slot types, symlink/parent traversal | `RAW_RECEIPT_UNVERIFIED` | Strict HTTP, TLS, no redirect, 4MB size, 12-slot JSON and protected-root rejection |
| `NT-33` | Reference RV invalid during companion startup vs current RV invalid at evaluation | `INCOMPATIBLE_SOURCE / DISCONTINUOUS` | Reference Gate 1; current Gate 5; no NaN in bisect |
| `NT-34` | Client as_of/max_age malformed vs server clock before cutoff | `HTTP 400/422 / INCOMPATIBLE_SOURCE` | HTTP validation before Gates; only server clock produces `ARCHIVE_CUTOFF_AFTER_REQUEST` |
| `NT-35` | V1 store attempts legacy JSON or six legacy batch IDs ingestion | `INGEST_REJECTED / RAW_RECEIPT_UNVERIFIED` | Legacy evidence never promoted to V1 raw receipt |
| `NT-36` | All 289 expected grid bars valid and newest bar on-grid, plus an extra interior off-grid candidate record inside `[anchor_open_ms, target_end_exclusive_ms)` | `DISCONTINUOUS` | `reason_code = "INTERIOR_OFF_GRID_RECORD"`, `data_valid = false`, `percentile = null`; evaluator scans all snapshot-available records in the pinned window span and never silently ignores off-grid records outside the 289 expected timestamps |

---

## 11. Review & Promotion Workflow

1. **Owner Draft Authorization (Completed):** Owner authorized drafting the standalone specification and publishing it to a docs-only Draft PR off `main@49429d1a3d02300e46653b3a2b0821ad3e0c7cf4` (distinct from technical PR review acceptance).
2. **PR #14 Technical Compatibility Review (Remediation Submitted — Awaiting Re-Review):** This docs-only amendment addresses 4 P1, 6 P2, interior off-grid record closure (§5.4 / `NT-36`), and the 3-seed audit header-multiplicity caveat (§3.3). Explicit reviewer sign-off remains pending.
3. **Docs-Only Merge Gate (Pending Review Sign-Off):** Only after PR #14 review PASS and explicit owner approval may this docs-only contract be marked Ready for review / merged into `main`.
4. **Separate Implementation Gate (Not Authorized):** Any future API/UI implementation requires an explicit, separate product-approval decision and workstream; approving or merging this contract does **not** authorize `P5-D1`, modify or merge PR #13, or enable live trading.
