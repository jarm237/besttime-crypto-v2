# RECONSTRUCTED_CONTEXT_SOURCE_CONTRACT_V1

> - **Document State:** `DRAFT_PR_UNDER_REVIEW / DOCS_ONLY / NO_IMPLEMENTATION`
> - **Review Status:** Owner authorized drafting and docs-only Draft PR publication; PR #14 technical compatibility review is **in progress** (remediating 4 P1 + 2 P2 review findings — not yet review-accepted or merged).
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
2. When both sources exist for a bar key `(venue, instrument_type, symbol, interval, open_time_ms)`, `NATIVE_PIT_OBSERVED` is authoritative for provenance classification **only after** cross-source parity (§4) passes with zero `VALUE_MISMATCH` and finalized Native capture; any conflict fails closed (§7).
3. Every response MUST report exact window-level provenance counts computed over the **exact 289 bars** entering the calculation (never copied constants from prior audits):
   - `native_bar_count` (integer `0..289`)
   - `backfill_bar_count` (integer `0..289`, with `native_bar_count + backfill_bar_count == 289` when `DATA_VALID = true`)
   - `backfill_ratio = backfill_bar_count / 289`
   - `stitch_boundary_count` (exact count of `NATIVE_PIT_OBSERVED <-> HISTORICAL_BACKFILL` transitions across the 288 return pairs)
   - `native_source_identity`, `skipped_unfinalized_native_capture_count`, and `raw_receipt_ids` (all raw HTTP receipt hashes backing the `backfill_bar_count` bars)

### 1.4 Independent Finalized-Native Selection vs. Existing P4 Loader
Existing `pit_research/native_pit_bars.py` (`load_native_pit_bars`, lines 92–123 on `main@49429d1a`) accepts the earliest Native capture satisfying `request_started_ms <= response_received_ms`, `close_time_ms <= response_received_ms`, and `close_time_ms < as_of_ms`; it does **not** require `request_started_ms > close_time_ms`. Consequently, a capture started just before bar close and received shortly after bar close can be admitted by P4's existing loader while failing this contract's stricter finalized-capture rule.

To prevent silent divergence or hidden first-seen rewriting:
1. **Do NOT modify `load_native_pit_bars()`** or alter P2/P3/P4 operational Native-PIT first-seen timestamps.
2. The reconstructed evaluator MUST independently scan raw Native captures in `manifest.db` (`?mode=ro`, ordered by `response_received_ms ASC, capture_id ASC`) + SHA-256 verified blobs, applying the canonical stream/instrument/drift/clock filters **plus** the strict finalized-capture predicate **`request_started_ms > close_time_ms`** (`close_time_ms < request_time_ms` and `response_received_ms <= request_time_ms`).
3. For each `open_time_ms`, the bar's `NATIVE_PIT_OBSERVED` `first_seen_at_ms` under this contract MUST be the `response_received_ms` of the **earliest valid finalized Native capture**. It MUST **never** be backdated to an earlier unfinalized capture's `response_received_ms` (nor may P4's earlier `first_seen` be silently overwritten or copied onto the finalized bar).
4. Whenever an earlier unfinalized capture (`request_started_ms <= close_time_ms`) is skipped in favor of a later valid finalized capture (`response_received_ms <= request_time_ms`), increment `skipped_unfinalized_native_capture_count` in provenance metadata.
5. If an unfinalized Native capture exists for a bar in the target 289-bar window and **no** finalized Native capture exists at or before `request_time_ms`, that bar is classified as `UNCLOSED_NATIVE_SNAPSHOT` and MUST fail closed (`CROSS_SOURCE_MISMATCH`, §4 & §7) — never silently promoted as finalized Native and never silently concealed by substituting backfill.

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

### 3.1 Permanent Freeze on Legacy Six Batches
> [!IMPORTANT]
> The six legacy backfill batches recorded inside `p5_d0_source_aware_gapfill_20261225T095335Z.json` (`SHA-256: 7e005bae47880942823e3c673cf8f7e892c6082e5dad8a028816e5a0280f7e5d`) **permanently remain `RAW_RECEIPT_UNVERIFIED`**.

- Although the 2026-12-25 cross-source audit confirmed `529/529` normalized float value agreement (`OLD_BACKFILL_VALUE_EQUAL_FLOAT`) against fresh Binance REST responses, float-level value agreement does **not** prove byte-level identity of the six unstored historical HTTP responses.
- No script, cache loader, or API endpoint may retroactively upgrade, re-authenticate, or accept those six legacy batches as verified raw evidence. Any reconstructed window relying on a bar whose sole backfill proof is one of the six legacy batches MUST fail closed with `RAW_RECEIPT_UNVERIFIED`.

### 3.2 Mandatory Raw HTTP Entity Receipt Specification (V1 Generation)
Every `HISTORICAL_BACKFILL` bar eligible under V1 MUST trace directly to an immutable raw HTTP entity artifact stored **outside** Native-PIT, HAR-RV, P5-C2 archive, and Git repository roots, bound by a cryptographic sidecar manifest:

| Required Receipt Field | Mandatory Validation Rule |
| --- | --- |
| `request_url` | Exact `https://fapi.binance.com/fapi/v1/klines?...` matching `BTCUSDT` & `5m` |
| `query_params` | `symbol == "BTCUSDT"`, `interval == "5m"`, integer `startTime`, `endTime`, bounded `limit` |
| `http_status` | Strictly `200` |
| `accept_encoding` | Request MUST explicitly send `Accept-Encoding: identity`. |
| `raw_content_encoding_header` & `effective_content_encoding` | Distinguish **absent header** from **invalid/compressed encoding**: an absent/empty `Content-Encoding` response header (`raw_content_encoding_header = null`) OR a case-insensitive `"identity"` header is **VALID** and normalizes to `effective_content_encoding = "identity"` (HTTP servers are not required to emit a literal `"identity"` header when returning an unencoded entity body). Any non-empty `Content-Encoding` other than `"identity"` (e.g. `gzip`, `br`, `deflate`, `zstd`, or comma-separated multi-codings such as `"identity, gzip"`) MUST fail closed with `RAW_RECEIPT_UNVERIFIED`. Receipt metadata MUST preserve both `raw_content_encoding_header` and `effective_content_encoding`, and document that hashed bytes are HTTP entity bytes read prior to JSON decode, not TLS/TCP frames. |
| `request_started_at_ms`, `response_received_at_ms` | Integer UTC ms, `request_started_at_ms <= response_received_at_ms` |
| `body_size_bytes` | Positive integer within hard upper cap (e.g., `<= 4_000_000` bytes) |
| `raw_entity_file` | Relative path resolved strictly inside the designated receipt directory (no traversal, no symlink escape) |
| `wire_sha256` | Lowercase 64-hex `SHA-256` of exact raw UTF-8 entity bytes on disk **prior to JSON parsing** |
| Sidecar binding | Sidecar manifest MUST exist in the same immutable receipt directory and match `report_sha256` and `raw_files_sha256[raw_entity_file] == wire_sha256 == sha256(disk_bytes)` |

### 3.3 Eligibility of the Three Fresh 2026-12-25 Raw Receipts
The three immutable raw HTTP entity files captured during the 2026-12-25 cross-source audit (`rest_entity_000.json`, `rest_entity_001.json`, `rest_entity_002.json`, covering `1,271` bars with verified `wire_sha256` and sidecar `fee1513c...`) conform to this receipt format and **may** serve as a seed dataset for a clean next-generation reconstructed store only after independent verification of immutability, bar span, provenance, and sidecar hashes — while keeping the six legacy batches permanently `RAW_RECEIPT_UNVERIFIED`.

---

## 4. Cross-Source Parity & Finality Contract

Whenever `NATIVE_PIT_OBSERVED` and `HISTORICAL_BACKFILL` overlap (or during cross-source verification of a reconstructed generation), comparison MUST evaluate all **7 canonical fields** using exact `Decimal` arithmetic (never approximate float tolerance):

- Checked fields: `open`, `high`, `low`, `close`, `volume`, `quote_volume`, `trade_count`.

| Bar Parity Class | Exact Condition | Contract Action |
| --- | --- | --- |
| `EXACT` | Raw string equal AND `Decimal(native) == Decimal(rest)` across all 7 fields | **PASS** |
| `FORMAT_ONLY` | Raw string differs on >= 1 field (e.g. trailing decimal zeros `"87500.0"` vs `"87500.00"`), while `Decimal(native) == Decimal(rest)` across all 7 fields | **PASS (Allowed)** — MUST be counted in `format_only_count` and surfaced in metadata |
| `VALUE_MISMATCH` | `Decimal(native) != Decimal(rest)` on any of the 7 fields | **FAIL-CLOSED (`CROSS_SOURCE_MISMATCH`)** — zero unresolved mismatches allowed |
| `UNCLOSED_NATIVE_SNAPSHOT` | Native capture has `request_started_ms <= close_time_ms` (in-flight / uncertified closed finality) | **FAIL-CLOSED (`CROSS_SOURCE_MISMATCH`)** — cannot be certified as closed canonical bar |

Additional invariant: for every selected finalized `NATIVE_PIT_OBSERVED` bar (§1.4), parsed OHLCV/volume/quote_volume/trade_count values MUST exactly match the underlying SHA-256 verified raw Native blob from that selected finalized capture (and match `load_native_pit_bars()` on all bars where P4's earliest capture also satisfies `request_started_ms > close_time_ms`); any blob/parse discrepancy fails closed with `CROSS_SOURCE_MISMATCH`. Intentional divergence where P4's loader selected an earlier unfinalized capture is governed strictly by §1.4 (never silently suppressed or merged).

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
1. **Clock Authority:** Identical to P4 (`P4_LOCAL_RO_API_SPEC.md`), the server captures one UTC `request_time_ms` (`as_of_utc`) at request start. Client-supplied `as_of_utc`, replay headers, or clock overrides are rejected (`HTTP 400`).
2. **Threshold:** `max_age_seconds` defaults to **`900`** (15 minutes) and MUST be an integer in **`1..900`** (identical to P4 `MAX_AGE = 900`; non-integer syntax → `400`, outside `1..900` → `422`).
3. **Age Definition (aligned with P4 `_read_health` and P2 freshness):**
   - `latest_closed_close_ms = window_end_exclusive_ms - 1`
   - `bar_age_ms = request_time_ms - latest_closed_close_ms`
   - Freshness passes **if and only if**:
     - `latest_closed_close_ms < request_time_ms` (strictly closed prior to request), **AND**
     - `bar_age_ms <= max_age_seconds * 1000` (exact boundary `bar_age_ms == 900_000` is fresh; `900_001` is `STALE`).
4. **Anti-Loophole Rule (Fetch-Time ≠ Market Freshness):** Freshness is measured strictly from `latest_closed_close_ms` (market candle close), **never** from `response_received_at_ms` of a recent backfill download. Fetching a 6-hour-old candle 1 second before the request does **not** make that candle fresh.
5. **Stale Output Behavior:** When `data_valid == true` and `bar_age_ms > max_age_seconds * 1000`:
   - `status = "STALE"`
   - `data_valid = true`, `current_context_valid = false`
   - **Live context metrics MUST be null:** `percentile = null`, `rank_count = null` (never recycle an expired percentile as live context).
   - *Concrete audited illustration:* Phase `118` (`2026-12-24T09:50:00Z .. 2026-12-25T09:50:00Z`, `raw_rv = 0.0013413712769642164`, `35/49 = 71%`) evaluated at `2026-12-25T15:56:07.240Z` had age `21,967,240 ms` (~6h 06m > 15m) → `data_valid = true` (valid offline historical descriptive statistic), `current_context_valid = false`, `status = "STALE"`, live `percentile = null`.

### 5.3 Causal First-Seen & Anti-Backdating Rules
Every bar `b` in the 289-bar window MUST satisfy all three causal inequalities:
1. `b.close_time_ms < request_time_ms` (no forming or future bars).
2. `b.first_seen_at_ms >= b.close_time_ms` (cannot be observed closed before close time; for `NATIVE_PIT_OBSERVED` also `b.request_started_ms > b.close_time_ms`).
3. `max(b.first_seen_at_ms for b in window_289) <= request_time_ms <= evaluation_now_ms`.

- Backdating `request_time_ms` to `window_end_exclusive_ms` or to an earlier timestamp to make stale or newly backfilled bars appear available earlier is strictly prohibited (`CAUSAL_AVAILABILITY_VIOLATION`).
- A reconstructed window is causally usable **only** at or after `max(first_seen_at_ms)` (`rank_only_usable_after_first_seen = true`).

### 5.4 Deterministic `CURRENT_REQUEST` Window Selection & No-Same-Request-Fetch Rule
To prevent cherry-picking phases, stepping backward over defective bars, or injecting post-request fetches into an in-flight request, the evaluator MUST execute the following deterministic selection algorithm for every `CURRENT_REQUEST`:

1. **Freeze Request Clock First:** Capture a single immutable server UTC `request_time_ms` at request start. Compute the latest closed 5m boundary strictly before `request_time_ms`:
   - `latest_possible_end_exclusive_ms = (request_time_ms // 300_000) * 300_000`
   - *(Exactness: a bar with `end_exclusive_ms = k * 300_000` has inclusive `close_time_ms = k * 300_000 - 1 < request_time_ms` if and only if `k * 300_000 <= request_time_ms`.)*
2. **Causal Snapshot-Only Read (No Same-Request Network Fetch Injection):** Read **only** observations already durably present in Native-PIT (`?mode=ro`) and the configured immutable raw-receipt store with `first_seen_at_ms <= request_time_ms`.
   - A `CURRENT_REQUEST` MUST **never** fetch new Binance REST data after `request_time_ms` has been captured and attach those newly received bars (`response_received_at_ms > request_time_ms`) to the same request.
   - Any newly acquired raw HTTP receipt with `response_received_at_ms > request_time_ms` is ineligible for the in-flight request (injecting it violates §5.3 → `CAUSAL_AVAILABILITY_VIOLATION`) and becomes eligible **only for subsequent requests** whose server `request_time_ms >= response_received_at_ms`.
3. **Single Deterministic Target-Window Anchor (No Cherry-Picking / No Defect-Hiding Backstep):**
   - Form the union of all observed candidate bars across Native-PIT and configured backfill storage with `open_time_ms < latest_possible_end_exclusive_ms` and `first_seen_at_ms <= request_time_ms` — **including** any bar whose receipt is unverified, whose Native capture is unfinalized, or whose cross-source parity fails.
   - If this candidate set is empty, fail closed with `DISCONTINUOUS` (`reason_code = "NO_ELIGIBLE_BARS"`).
   - Otherwise, fix the **unique deterministic target window**:
     - `target_end_exclusive_ms = max(bar.open_time_ms + 300_000 for bar in candidate_bars)`
     - `window_end_exclusive_ms = target_end_exclusive_ms`
     - `window_start_ms = target_end_exclusive_ms - 86_400_000`
     - `anchor_open_ms = window_start_ms - 300_000`
   - Evaluate gates 1–6 (§7) strictly on this single 289-bar grid `{anchor_open_ms, window_start_ms, ..., target_end_exclusive_ms - 300_000}`.
   - The evaluator MUST **never** step backward to an earlier `window_end_exclusive_ms` (or select another `phase_id`) because the latest observed bar has an unverified receipt, `UNCLOSED_NATIVE_SNAPSHOT`, `VALUE_MISMATCH`, a missing predecessor, or an unfavorable percentile. If the single deterministic target window has a defect, it MUST fail closed with its highest-priority error (§7). If all data gates pass (`data_valid = true`) but `request_time_ms - (target_end_exclusive_ms - 1) > max_age_seconds * 1000`, return `STALE` with live `percentile = null`.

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
  - On `main@49429d1a`, `pit_research/p5_c2_archive_context.py` defines `VerifiedGeneration(generation_id, root, sources, stats_24h_json, stats_72h_json, source_count)`; it does **not** currently store the `288 × 49` raw RV phase table.
  - Any future implementation MUST introduce a separate, immutable **companion phase-RV cache** (e.g., `VerifiedPhaseRvGeneration`) constructed **together** with `VerifiedGeneration` during controlled startup (or controlled process restart) from the exact same 42 verified archive file fingerprints (`sources`), yielding:
    1. An identical `generation_id` (`SHA-256` over the same 42 `(path, size_bytes, mtime_ns, sha256, kind)` fingerprints);
    2. Canonical `metric_fingerprint`;
    3. Immutable precomputed `288 × 49` sorted direct-loop raw RV tables (`tuple[tuple[float, ...], ...]`), verified for `effective_n == 49` across all 288 phases at startup.
  - **Zero per-request ZIP opens, decompression, or SHA-256 re-hashes.**
  - **Synchronized Sticky Invalidation:** Per-request stat/path/symlink checks over the 42 resolved archive files MUST be synchronized between P5-C2 `PinnedHistoricalCache` and the companion phase-RV cache. Whenever any source file changes, disappears, or retargets a symlink (`ARCHIVE_CHANGED`), **both** caches invalidate sticky-permanently (`INVALID_ARCHIVE` → `INCOMPATIBLE_SOURCE`); the companion cache MUST **never** serve stale 288-phase RVs after invalidation or across mismatched `generation_id`s.
  - **Zero mutation to P5-C2 `historical_context`:** Existing `historical_context` (`besttime-p5-c2-historical-context-v1`) fields, 24H/72H outputs, and serialized JSON MUST remain completely unchanged.
  - Reject any request with `request_time_ms < PINNED_CUTOFF_MS` (`ARCHIVE_CUTOFF_AFTER_REQUEST`).
- **Phase selection:** computed strictly from `window_end_exclusive_ms` (never wall-clock `request_time_ms` or inclusive `close_time_ms`):
  - `phase_id = (window_end_exclusive_ms % 86_400_000) // 300_000` (`phase_id in 0..287`).
- **Strict sample coverage:** `effective_n == 49` (`min_effective_n == 49`) for every phase `0..287`. **Zero reduced-n fallback** (even if `n = 48 >= 20`).
- **Global no-overlap cutoff:** `window_start_ms >= PINNED_CUTOFF_MS` (earliest full 24H `window_end_exclusive_ms >= 2026-12-22T00:00:00Z`). Sharing only the boundary anchor close (`2026-12-20T23:55:00Z`) is permitted **only** if that anchor bar itself has valid `NATIVE_PIT_OBSERVED` or raw-receipt-verified `HISTORICAL_BACKFILL` provenance — never copied from the archive ZIP. Any return interval starting `< PINNED_CUTOFF_MS` fails closed with `CAUSAL_AVAILABILITY_VIOLATION` (`reason_code = "OVERLAPPING_REFERENCE"`).

### 6.3 Exact ECDF Ranking & Identity Fingerprints
- Validate `math.isfinite(x) and x >= 0.0` on `current_raw_rv` and all 49 reference RVs **before** calling `bisect_right` (prevents silent Python `NaN` comparison corruption).
- `rank_count = bisect_right(sorted_refs, current_raw_rv)` MUST equal the explicit oracle `sum(ref <= current_raw_rv for ref in sorted_refs)`.
- `percentile_unrounded = 100.0 * rank_count / 49`; `percentile_rounded_ui = round(percentile_unrounded)` (UI renders integer percentage only; resolution ≈ `2.04` percentage points per sample).
- Report diagnostic neighbors: `lower_reference`, `upper_reference`, `lower_distance`, `upper_distance`, `exact_tie`, `minimum_reference`, `maximum_reference`.
- Carry three distinct lineage identifiers:
  1. `metric_fingerprint`: 64-hex `SHA-256` of canonical sorted-key semantic descriptor (matching P5-D0 §4, with `boundary_policy = "UTC_PHASE_MATCHED_5M"`).
  2. `archive_generation_id`: P5-C2 `VerifiedGeneration.generation_id`.
  3. `phase_id`: selected UTC 5-minute phase (`0..287`).

---

## 7. Canonical Statuses & Deterministic Fail-Closed Priority Order

When multiple conditions fail simultaneously, the evaluator MUST return **one deterministic status** according to the fixed priority table below. Structural, causal, receipt, parity, and continuity faults **strictly outrank** `STALE` so that corrupted or unverified data is never masked as mere staleness.

| Priority | Canonical Status | `data_valid` | `current_context_valid` | Live `percentile` & `rank_count` | Trigger Conditions & Canonical `reason_code` Examples |
| :---: | --- | :---: | :---: | :---: | --- |
| **1** | `INCOMPATIBLE_SOURCE` | `false` | `false` | `null` | Wrong `venue` / `instrument_type` / `symbol` / `feed` / `interval` / `endpoint`; `horizon != "24H"`; P5-C2 archive missing / corrupt / sticky-invalidated (`ARCHIVE_CHANGED`); `request_time_ms < PINNED_CUTOFF_MS` (`ARCHIVE_CUTOFF_AFTER_REQUEST`); `metric_fingerprint` mismatch; reference count `!= 49` (`REFERENCE_WINDOW_COVERAGE_FAILED`). |
| **2** | `CAUSAL_AVAILABILITY_VIOLATION` | `false` | `false` | `null` | `max(first_seen_at_ms) > request_time_ms`; `request_time_ms > evaluation_now_ms`; any bar `first_seen_at_ms < close_time_ms`; any bar `close_time_ms >= request_time_ms` (forming/future bar); client backdating attempt; return overlap with pinned archive (`window_start_ms < PINNED_CUTOFF_MS`, `OVERLAPPING_REFERENCE`). |
| **3** | `RAW_RECEIPT_UNVERIFIED` | `false` | `false` | `null` | Any `HISTORICAL_BACKFILL` bar lacks a verifiable immutable raw HTTP entity receipt; relies on any of the 6 legacy unverified batches (`LEGACY_BATCH_PROHIBITED`); `wire_sha256` or sidecar hash mismatch; `http_status != 200`; `Accept-Encoding != "identity"` or invalid non-empty `Content-Encoding` (anything other than absent or `"identity"`); path traversal / symlink escape. |
| **4** | `CROSS_SOURCE_MISMATCH` | `false` | `false` | `null` | Any unresolved `VALUE_MISMATCH` in 7-field `Decimal` comparison; any `UNCLOSED_NATIVE_SNAPSHOT` (`request_started_ms <= close_time_ms`); Native loader vs raw-blob parity discrepancy. (`FORMAT_ONLY` does **not** trigger this status.) |
| **5** | `DISCONTINUOUS` | `false` | `false` | `null` | Fewer than 289 consecutive 5m bars; any grid gap (`!= 300_000 ms`) or duplicate open timestamp; non-positive / non-finite OHLC or broken OHLC bounds; negative volume or non-integral `trade_count`; `NaN` / `Inf` / negative raw RV (current or reference). |
| **6** | `STALE` | **`true`** | **`false`** | **`null`** | All gates 1–5 PASS, **but** latest closed bar fails live freshness (`request_time_ms - latest_closed_close_ms > max_age_seconds * 1000`). Valid as offline historical description only; **never** served as live dashboard percentile. |
| **7** | `VALID_CURRENT` | **`true`** | **`true`** | Populated (`0..100`, `0..49`) | All gates 1–6 PASS (`bar_age_ms <= max_age_seconds * 1000`). Eligible for separate read-only dashboard display **only** after separate product approval and with mandatory provenance badges. |

```mermaid
flowchart TD
    Req["CURRENT_REQUEST (server UTC as_of_ms, max_age_seconds 1..900)"]
    G1{"1. Source, Archive &amp; Fingerprint Valid?"}
    G2{"2. Causal First-Seen &amp; Non-Overlap Valid?"}
    G3{"3. All Backfill Raw Receipts Verified?"}
    G4{"4. Cross-Source Decimal Parity &amp; Finality Valid?"}
    G5{"5. 289 Contiguous Bars &amp; Finite RV Valid?"}
    G6{"6. Freshness: bar_age_ms &lt;= max_age_ms?"}

    S1["INCOMPATIBLE_SOURCE (data_valid=false, percentile=null)"]
    S2["CAUSAL_AVAILABILITY_VIOLATION (data_valid=false, percentile=null)"]
    S3["RAW_RECEIPT_UNVERIFIED (data_valid=false, percentile=null)"]
    S4["CROSS_SOURCE_MISMATCH (data_valid=false, percentile=null)"]
    S5["DISCONTINUOUS (data_valid=false, percentile=null)"]
    S6["STALE (data_valid=true, current_context_valid=false, percentile=null)"]
    S7["VALID_CURRENT (data_valid=true, current_context_valid=true, percentile=bisect_right)"]

    Req --> G1
    G1 -- No --> S1
    G1 -- Yes --> G2
    G2 -- No --> S2
    G2 -- Yes --> G3
    G3 -- No --> S3
    G3 -- Yes --> G4
    G4 -- No --> S4
    G4 -- Yes --> G5
    G5 -- No --> S5
    G5 -- Yes --> G6
    G6 -- No --> S6
    G6 -- Yes --> S7
```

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

## 9. Illustrative Contract Payload Shape (Design Only — Not Implemented)

> [!NOTE]
> The JSON payloads below are **illustrative schema fixtures only**, not live outputs or authorized API endpoints.

### 9.1 `VALID_CURRENT` Example (Pure Synthetic Fixture — All Gates Pass)
> [!NOTE]
> **Purely synthetic fixture:** Uses synthetic timestamps (`2026-12-24T16:05:00Z .. 2026-12-25T16:05:00Z`, `phase_id = (16 * 60 + 5) / 5 = 193`), a synthetic uniform 49-reference distribution `ref_k = 0.0001 * k` (`k = 1..49`, `[0.0001, ..., 0.0049]`), and synthetic `current_raw_rv = 0.00245` (`rank_count = 24 / 49`, `percentile_unrounded = 48.97959...%`, `percentile_rounded_ui = 49`, `lower_reference = 0.0024`, `upper_reference = 0.0025`). Contains **zero** numbers copied from the real phase-118 field audit.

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
    "current_raw_rv": 0.00245,
    "rank_count": 24,
    "effective_n": 49,
    "percentile_rounded_ui": 49,
    "exact_tie": false,
    "lower_reference": 0.0024,
    "upper_reference": 0.0025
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

### 9.2 `STALE` Example (Anchored to Audited Phase-118 Timing — `data_valid = true`, `current_context_valid = false`, Live Percentile Suppressed)
> [!NOTE]
> Reflects the audited `2026-12-25` phase-118 timing (`window_end_exclusive_ms = 1798192200000 = 2026-12-25T09:50:00Z`, `phase_id = (9 * 60 + 50) / 5 = 118`, evaluated at `1798214167240 = 2026-12-25T15:56:07.240Z`, `bar_age_ms = 21,967,241 ms` > `900,000 ms`). Although offline analytical audit confirmed `raw_rv = 0.0013413712769642164` (`35/49 = 71%`) for that historical window, the live `CURRENT_REQUEST` response MUST suppress those numbers (`null`).
```json
{
  "schema_version": "besttime-reconstructed-rv24h-context-v1",
  "status": "STALE",
  "reason_code": "LATEST_CLOSED_BAR_EXCEEDS_MAX_AGE",
  "data_valid": true,
  "current_context_valid": false,
  "source_mode": "RECONSTRUCTED_CONTEXT_ONLY",
  "freshness": {
    "request_as_of_ms": 1798214167240,
    "window_start_ms": 1798105800000,
    "window_end_exclusive_ms": 1798192200000,
    "latest_closed_close_ms": 1798192199999,
    "bar_age_ms": 21967241,
    "max_age_seconds": 900,
    "fresh_within_threshold": false,
    "max_source_first_seen_at_ms": 1798214165949,
    "anti_backdating_ok": true
  },
  "metric": {
    "phase_id": 118,
    "metric_fingerprint": "<64-hex-descriptor-sha256>",
    "archive_generation_id": "<64-hex-p5-c2-generation-id>",
    "prefix_sum_used": false,
    "formula": "RIGHT_CONTINUOUS_ECDF_LE_V1",
    "current_raw_rv": null,
    "rank_count": null,
    "effective_n": 49,
    "percentile_rounded_ui": null,
    "exact_tie": null,
    "lower_reference": null,
    "upper_reference": null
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
- **AC-RC-03 (Raw Receipt Integrity):** Every `HISTORICAL_BACKFILL` bar traces to an immutable HTTP `200` raw entity file requested with `Accept-Encoding: identity` (response `Content-Encoding` absent or `"identity"`) whose disk `SHA-256` matches both `wire_sha256` and the sidecar manifest.
- **AC-RC-04 (Decimal Cross-Source Parity & Independent Native Finality):** All 7 OHLCV/volume/quote_volume/trade_count fields are compared via `Decimal`; `FORMAT_ONLY` is permitted and counted, while any `VALUE_MISMATCH` or `UNCLOSED_NATIVE_SNAPSHOT` fails closed. The evaluator independently selects finalized Native captures (`request_started_ms > close_time_ms`) without modifying P4's `load_native_pit_bars()` or backdating `first_seen_at_ms`.
- **AC-RC-05 (Two-Tier Validity, Freshness & Deterministic Window Selection):** `data_valid` and `current_context_valid` are tracked independently; window selection is uniquely anchored to the latest observed causal bar (`<= (request_time_ms // 300_000) * 300_000`) with zero cherry-picking, zero defect-hiding backstep, and zero same-request post-`request_time_ms` fetch injection; `bar_age_ms > max_age_seconds * 1000` returns `STALE` with `percentile = null` and `rank_count = null`.
- **AC-RC-06 (Causal First-Seen):** `max(first_seen_at_ms) <= request_time_ms <= evaluation_now_ms`, `first_seen_at_ms >= close_time_ms`, and `close_time_ms < request_time_ms` are enforced with zero backdating.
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
| `NT-17` | ECDF exact tie, repeated tie, `min`, `max`, `math.nextafter(x, ±inf)` | `VALID_CURRENT` | `bisect_right == explicit_oracle`, exact `exact_tie` boolean, `prefix_sum_used=false` |
| `NT-18` | Isolation & P4 invariance: adversarial HAR-RV path, read-only Native-PIT hash check, opt-out P4 byte diff | PASS | Zero Native-PIT writes, zero HAR-RV reads, identical opt-out P4 bytes, `LIVE_TRADING=DISABLED` |
| `NT-19` | Phase/timestamp consistency across `00:00Z -> p=0`, `00:05Z -> p=1`, `09:50Z -> p=118`, `16:05Z -> p=193`, `23:55Z -> p=287` and `23:59:59.999Z` vs `00:00:00.000Z` | `VALID_CURRENT` | Exact `phase_id = (window_end_exclusive_ms % 86_400_000) // 300_000`; zero off-by-one from inclusive close or wall clock |
| `NT-20` | Native finality divergence vs P4 loader: earliest Native capture has `request_started_ms <= close_time_ms < response_received_ms`, followed by later finalized capture at `T_final` | `VALID_CURRENT` (if `request >= T_final`) / `CROSS_SOURCE_MISMATCH` (if `request < T_final`) | P4 `load_native_pit_bars()` untouched; evaluator skips unfinalized capture, uses `first_seen_at_ms = T_final` (never earlier unfinalized timestamp), records `skipped_unfinalized_native_capture_count >= 1`, and fails `UNCLOSED_NATIVE_SNAPSHOT` before `T_final` |
| `NT-21` | Deterministic window selection — no cherry-picking / no defect-hiding backstep: newest observed bar has unverified receipt (or `VALUE_MISMATCH` / gap), while `-5m` window would be clean | `RAW_RECEIPT_UNVERIFIED` / `CROSS_SOURCE_MISMATCH` / `DISCONTINUOUS` | Evaluator does **not** step back to `-5m` or another phase; fails closed on the single deterministic target window |
| `NT-22` | Post-`request_time_ms` fetch injection: backfill receipt arrives at `response_received_at_ms = request_time_ms + 1` | `CAUSAL_AVAILABILITY_VIOLATION` (if injected) or excluded from snapshot | Newly fetched bar cannot satisfy the already-started request; eligible only on a later request with `request_time_ms >= response_received_at_ms` |
| `NT-23` | Companion 288-phase RV cache synchronized sticky invalidation & P5-C2 `historical_context` invariance | `INCOMPATIBLE_SOURCE` (`ARCHIVE_CHANGED`) | Mutating any of the 42 archive files invalidates both P5-C2 and companion phase-RV caches together; old 288-phase RVs never served; valid P5-C2 `historical_context` schema unchanged |
| `NT-24` | HTTP `Content-Encoding` header variants: absent (`null`) vs `"identity"` vs `"gzip"` / `"br"` / `"identity, gzip"` | `VALID_CURRENT` (absent or `"identity"`) / `RAW_RECEIPT_UNVERIFIED` (compressed) | Absent header normalizes to `effective_content_encoding = "identity"` with `raw_content_encoding_header = null`; any non-identity encoding fails closed |

---

## 11. Review & Promotion Workflow

1. **Owner Draft Authorization (Completed):** Owner authorized drafting the standalone specification and publishing it to a docs-only Draft PR off `main@49429d1a3d02300e46653b3a2b0821ad3e0c7cf4` (distinct from technical PR review acceptance).
2. **PR #14 Technical Compatibility Review (Current Step — In Progress):** Remediate the 4 P1 and 2 P2 review findings on Draft PR #14 (`docs/reconstructed-context-source-contract-v1`) and submit for reviewer re-verification; contract compatibility review remains **open** until explicit reviewer sign-off.
3. **Docs-Only Merge Gate (Pending Review Sign-Off):** Only after PR #14 review PASS and explicit owner approval may this docs-only contract be marked Ready for review / merged into `main`.
4. **Separate Implementation Gate (Not Authorized):** Any future API/UI implementation requires an explicit, separate product-approval decision and workstream; approving or merging this contract does **not** authorize `P5-D1`, modify or merge PR #13, or enable live trading.
