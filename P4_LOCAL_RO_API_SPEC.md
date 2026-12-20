# P4 — Local Read-Only API: contract-first specification

> **State:** `SPEC_FOR_REVIEW / NOT_MERGED / NO_IMPLEMENTATION`  
> **Basis:** `main@291917c71deb6da1aca38041d438ae4c847fe37b` (P1–P3 `CLOSED_PASS`, PR #4 documentation merge).  
> **Proposed product milestone:** P4 Local Read-Only API, independent of P3 and frozen research/collector writers.  
> **Purpose:** Replace repeated manual Python CLI + JSON re-import with an **explicitly local, read-only computation endpoint** while preserving the P3 manual-file workflow. This document does not enable any service.

## 1. Scope and immutable boundaries

**In scope for a future implementation PR:** single-process Python standard-library HTTP interface, reusable P2 computations and P3 exporter, localhost-only access, stateless hypothetical position review, precise source freshness, transparent degraded responses, opt-in React local API mode, offline regression tests.

**Not in scope:** public/LAN API, authentication/accounts, exchange credentials, trades, orders, brokers, background collector or forecast jobs, Python financial math rewritten in TS, new database, persistent position storage, historical-to-native promotion, HAR-RV outcome access, real-time push/WebSockets, auto-generated recommendations, hosting/deploy infrastructure.

The implementation MUST NOT import or call `forward_har.py` outcome functionality; MUST NOT accept `--forecast-root` and MUST NOT read `har_rv_forward.sqlite`. The prospective forward stream remains blinded through **2027-06-13T00:30:00Z**. `LIVE_TRADING=DISABLED` and `opportunity_status=NO_VALIDATED_OPPORTUNITY` remain immutable product outputs.

Proposed backend: stdlib `ThreadingHTTPServer` bound exclusively to IPv4 `127.0.0.1`, port given at startup (0 only in tests). Admission uses non-blocking `threading.BoundedSemaphore(4)` **before per-connection worker creation**, a finite `request_queue_size=8`, and socket read/write timeout (e.g. 5s); timeout does not cancel Python/SQLite/zstd work. No additional framework is required; no server exists in this spec PR.

## 2. Canonical sources and reusable Python interfaces

The implementation MUST reuse (not duplicate or approximate):

- `pit_research.p2_contracts`: `MarketRiskBriefRequest`, `StressGridRequest`, `PositionRiskReviewRequest`, standard statuses and default symmetric shocks.
- `pit_research.risk_contract`: `InstrumentIdentity`, `HypotheticalPosition`, `CostAssumptions`, exact venue/type/symbol/margin models and validations.
- `pit_research.p2_engine`: `load_shared_market_snapshot()`, `build_market_risk_brief()`, `build_objective_stress_grid()` and `build_position_risk_review()`.
- `pit_research.web_export`: `build_web_bundle()`, `serialize_web_bundle()` and `besttime-p3-web-bundle-v1`.
- `pit_research.native_pit_bars`: exact 5m closed native-capture bar, first-available response and per-bar timestamp rules.

`MarketRiskBriefRequest.historical_replay_mode` defaults to `True` in the existing Python dataclass; **P4 operational calls MUST explicitly supply `historical_replay_mode=False`**. Otherwise an implicit replay mode could silently reject dates after the P1 historical cutoff.

Both market and position endpoints MUST load **one shared immutable snapshot per request** and reuse it across market brief, stress and optional position review. Never generate a new time, price or snapshot between those assessment calls. Keep separate request digests inside the P3 bundle. A *per-request* shared snapshot does **not** imply a transaction spanning independent HTTP GET/POST calls: there is **no cross-request SQLite read transaction, lock, or implicit bundle merge**. For multiple manifest reads within one HTTP request, prefer one bounded read transaction on the same read-only connection, closed promptly; if existing Native-PIT helpers instead use independent short-lived connections, do not claim SQL-level atomicity across those connections. Require validated common `as_of_utc`, causal PIT cutoffs and source lineage; document/test collector commits between reads and never mix a newly received bar into P2 assessments midway.

The API response body for both report endpoints is the **entire P3 web bundle**: no invented wrapper, flattened assessment, extra market price or frontend-calculated PnL. Keep exactly the canonical fields (`bundle_schema_version`, `as_of_utc`, `instrument`, `horizon`, `snapshot_digest`, `code_version`, `request_digests`, `display_state`, `opportunity_status`, `live_trading`, `market_brief`, `stress_grid`, `position_review`).

## 3. Wire protocol

- Base: `http://127.0.0.1:<port>/api/v1`. Paths and parameter names are case-sensitive. Responses `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Vary: Origin`. Never send `Access-Control-Allow-Credentials: true` or wildcard CORS.
- `GET` must not change persistent state. `POST /position-review` is a computation-only RPC: no position saved, no account database, no orders/side effects.
- No fallback from a refused/missing native reference price to archive price, BTC price for ETH, or another contract. `STALE` and `MISSING` are **successful fail-closed report states**, not invented upstream HTTP 500s.
- Parse query once, reject duplicate/unknown parameters; URL decode once; reject invalid control characters, path traversal and overly long query (2 KiB cap). Reject non-finite numbers and bool-as-number.
- Capture one **server-side UTC CURRENT_REQUEST `as_of_utc`** at request start; reuse unchanged across that request's P2/P3 assessments. P4 v1 rejects client-provided `as_of_utc` in query or JSON (400), and has no as-of mode header or replay mode. Optional injected Python `clock_fn` belongs to the application factory **only for deterministic offline tests**, never HTTP input.

### 3.1. `GET /api/v1/health`

No body or query parameters. Health is explicitly scoped to **BTCUSDT / binance_um / usd_m_perpetual** only (returned in `instrument`), not ETH or Spot. Read only the configured startup `--pit-root/manifest.db` via SQLite URI `mode=ro`. Health is diagnostic, not authentication, and never reveals absolute paths.

**HTTP 200** if service can open the native manifest read-only, even when its data is STALE or MISSING; **503** only if the configured store is unavailable/corrupt/inaccessible. Reply shape:

```json
{
  "schema_version": "besttime-p4-health-v1",
  "service_status": "OK",
  "data_status": "STALE",
  "instrument": {
    "venue": "binance_um",
    "instrument_type": "usd_m_perpetual",
    "symbol": "BTCUSDT"
  },
  "latest_capture_received_utc": "2026-12-17T10:01:15Z",
  "last_closed_bar_utc": "2026-12-17T09:59:59.999Z",
  "bar_age_seconds": 935,
  "max_age_seconds": 900,
  "code_version": "<P2 resolved code version>",
  "live_trading": "DISABLED",
  "har_rv_forward_access": "BLINDED_NO_OUTCOME_READ"
}
```

The example timestamps are **illustrative fixtures, not actual current health**. Data status derives from a fully closed, causally received **native** candle; never treat `MAX(response_received_ms)` alone as candle freshness. `latest_capture_received_utc` and `last_closed_bar_utc` may legitimately differ. If none exist, timestamps/age are `null` and `data_status="MISSING"`. This endpoint must not open the HAR ledger even for a health read.

### 3.2. `GET /api/v1/market-risk`

Required query fields: `venue`, `instrument_type`, `symbol`, `horizon`. Supported horizons exactly `4H`, `24H`, `72H`. Canonical instrument validation rejects cross-market aliases; a valid but uncollected ETH instrument yields safe missing reports, **never BTC substitution**.

Optional `max_age_seconds` defaults to `900` and must be an integer in **1..900**. Bad numeric syntax yields 400; outside range yields 422. `freshness_seconds` is not an alias and is rejected (400 unknown query key). `as_of_utc` and historical/replay selectors from client are rejected (400); the server uses CURRENT_REQUEST time and MUST NOT backdate to last capture or switch to archive-only P2 replay. Archive supplementation is disabled in P4 v1; a separately approved future option can add **older historical context only**, never operational reference price.

```http
GET /api/v1/market-risk?venue=binance_um&instrument_type=usd_m_perpetual&symbol=BTCUSDT&horizon=24H
Accept: application/json
```

**HTTP 200** body: exact `serialize_web_bundle(build_web_bundle(brief, stress))` UTF-8 bytes, with `position_review=null`. The response itself retains statuses when RV/excursion/derivatives are incomplete. Stale price must produce `display_state="STALE"`, unavailable reference and no valid shocked price calculations.

P3 bundle is the **self-contained audit artifact**. `as_of_utc` always records that request's server UTC instant and survives JSON copy/download/manual P3 import without external header or hidden UI context. Never rewrite `as_of_utc` or `code_version` to make stale data appear fresh.

### 3.3. `POST /api/v1/position-review`

**JSON body** (UTF-8, `Content-Type: application/json`, one JSON object, 16 KiB maximum including bytes). All market fields match `GET /market-risk`. Requires `decision_origin` from the existing P2 enum (`HYPOTHETICAL_USER_PLAN`, `PENDING_ORDER`, `EXTERNAL_POSITION`), `position` as canonical `HypotheticalPosition` and optional `cost_assumptions` with canonical `CostAssumptions` field names and **decimal fractional rates** (e.g. `0.0004` = 4 bps). Do not silently convert arbitrary percentages to fractions. Position example:

```json
{
  "venue": "binance_um",
  "instrument_type": "usd_m_perpetual",
  "symbol": "BTCUSDT",
  "horizon": "24H",
  "max_age_seconds": 900,
  "decision_origin": "HYPOTHETICAL_USER_PLAN",
  "position": {
    "side": "LONG",
    "entry_price": 60000,
    "quantity_base": 0.1,
    "stop_loss_price": 58000,
    "take_profit_price": 64000,
    "margin_model": "isolated",
    "collateral_currency": "USDT",
    "collateral_amount": 1000,
    "maintenance_margin_rate": 0.004,
    "mark_price_convention": "USER_ASSUMED_MARK_PRICE_FOR_SCENARIO"
  },
  "cost_assumptions": {
    "entry_fee_rate": 0.0004,
    "exit_fee_rate": 0.0004,
    "entry_slippage_rate": 0.0002,
    "sl_exit_slippage_rate": 0.0002,
    "tp_exit_slippage_rate": 0.0002,
    "half_spread_rate": 0.0001,
    "liquidation_fee_rate": 0.0004
  }
}
```

The example inputs are **hypothetical test assumptions**, not Binance fees or a suggested trade. The API must never infer account balance, order status, mark-price convention, funding, collateral or risk budget. No default for omitted slippage: explicit `0` is allowed, missing/null means **unavailable**. Keep the P2 per-block distinction between complete and incomplete cost adjusted results; never mark a partial result complete.

- **HTTP 200**: exact P3 bundle with `position_review` containing P2 output, including `INSUFFICIENT_DATA` where costs/funding/liquidation assumptions are missing but the request is otherwise structurally valid. HTTP status 200 does not imply the model block is `VALID`.
- **HTTP 422**: syntactically valid JSON that violates domain/schema constraints (missing required position keys, invalid enum, negative price, out-of-range numeric, unsupported cross-venue combination). Non-standard JSON `NaN`/`Infinity` tokens are malformed JSON (400); well-formed numeric values failing finite/domain validation are 422. Do not invent a position.

Client `as_of_utc` is forbidden (400). A GET at T1 and POST at T2 can differ in `as_of_utc`, `snapshot_digest` or freshness (including a new candle or crossing 900s). Each response is **one internally consistent** P3 bundle, built from one P2 snapshot. React MUST NOT join a Position Review from T2 into Market Brief from T1; display the Position Review's **own `as_of_utc` and accompanying market/stress results**, or warn explicitly about the mismatch, preserving both raw bundles if both are retained. **T1/T2 mismatch is a normal client-side presentation state, not an HTTP error**: independently successful requests return 200 (potentially with degraded blocks). Do not issue 409 or misuse 503 for an expected time/digest mismatch; there is no cross-request read transaction.

### 3.4. Error envelope and HTTP status matrix

All errors (unlike valid STALE/MISSING assessment bundles) use a sanitized fixed envelope:

```json
{"error": {"code": "INVALID_INPUT", "message": "Thông số không hợp lệ."}}
```

| HTTP | Conditions | Example / requirement |
|---|---|---|
| **200 OK** | Valid input, even when individual blocks are degraded | STALE >900s, absent ETH stream, optional FT-02 funding/cost/liquidation inputs missing → `INSUFFICIENT_DATA`; no fabricated price or zero assumptions |
| **400 Bad Request** | Malformed JSON/query/framing or unsupported wire parameter | Broken JSON, duplicate keys, nonnumeric `max_age_seconds=abc`, unknown key, client `as_of_utc`, negative/duplicate/non-numeric `Content-Length`, `Transfer-Encoding` together with `Content-Length` |
| **403 Forbidden** | Unapproved Origin/Host | Foreign `Origin` / `Origin: null`; invalid loopback Host/port |
| **404 Not Found** | Unknown route | `GET /api/v1/unknown` |
| **405 Method Not Allowed** | Wrong verb on existing route | `GET /api/v1/position-review`; return route-specific `Allow` header |
| **411 Length Required** | Missing POST `Content-Length` only | No `Content-Length` header; malformed/duplicate/negative length is 400 |
| **413 Payload Too Large** | POST `Content-Length` exceeds 16 KiB | Excessive JSON payload |
| **415 Unsupported Media Type** | Wrong POST Content-Type | `text/plain` |
| **422 Unprocessable Entity** | Structurally well-formed input violates P2/P4 domain/schema | `max_age_seconds` out of 1..900, quantity negative, invalid side, missing required position fields |
| **503 Service Unavailable** | Worker admission full, SQLite busy beyond timeout, or native store unavailable | `Retry-After: 1` for capacity or DB busy; sanitized service failure |
| **500 Internal Server Error** | Unexpected handler error | Sanitized, no traceback or private data |

Reject **any** `Transfer-Encoding` on POST (including chunked and TE+CL) with 400; reject duplicate/negative/non-numeric `Content-Length` with 400, use 411 only for absent length, and reject ambiguous framing **before** reading body bytes. HTTP/1.1 absent/malformed `Host` is 400; syntactically valid but foreign Host/port is 403. Validate Host/Origin ahead of parsing private position bodies where possible; a foreign Origin is 403. A 405 response includes `Allow` (e.g. `Allow: POST, OPTIONS`). Serve `OPTIONS` only for explicit allowlisted preflight routes. Errors always carry `Cache-Control: no-store` and a restricted CORS header **only** for an allowlisted Origin; never reflect arbitrary origins, leak position body, local paths, secrets, stack traces or HAR outcomes.

## 4. Local network security, concurrency and filesystem boundary

1. **Loopback and Host.** Bind only IPv4 `127.0.0.1`, never `0.0.0.0`, IPv6 `::`, or LAN. Accept Host authority only `127.0.0.1:<bound_port>` or `localhost:<bound_port>` (exact host and actual port); reject foreign/mismatched Host (403) to mitigate DNS rebinding. `--pit-root` is a trusted startup-only argument, never supplied by request.
2. **Origin + CORS.** Default allowlist: `http://127.0.0.1:5173` and `http://localhost:5173`; optional startup-only exact loopback-port allowlist. Reject unallowlisted `Origin` even for GET; browser POST requires allowlisted `Origin` and `application/json`. Reject `Origin: null`, remote hostnames, cookies/credentials and wildcard CORS. Host validation and bind rules must remain effective independently of CORS.
3. **Strict POST framing.** UTF-8 JSON only. Hard cap **16 KiB including bytes** for `Content-Length`; unknown/malformed/duplicate length is rejected, no chunked POST, no unbounded request-body streaming. Check duplicate JSON keys, unknown fields, non-finite numbers and bool-as-number. Apply 400/422/411/413/415 consistently. No logging personal position JSON or raw report bodies.
4. **SQLite connection lifetime under WAL.** Open a **short-lived connection per request** through SQLite URI `mode=ro`; configure a lock timeout **immediately on connect** (`sqlite3.connect(..., timeout=2.0)` and/or `PRAGMA busy_timeout=2000` milliseconds), **before** `PRAGMA query_only=ON` or other SQL; perform bounded reads, close reliably in `finally` even on error. Do not retain a read transaction across requests: it can delay writer checkpoints and inflate WAL. `query_only` adds a defensive layer, not a replacement for `mode=ro`. On SQLITE_BUSY after the timeout return 503 with `Retry-After: 1`. **Busy timeout limits each SQLite lock wait, not the entire HTTP request**; multiple SQL operations and zstd/SHA-256 decoding can keep one slot occupied longer than 2 seconds. No `immutable=1` when collector runs, no arbitrary SQL/`ATTACH`, temp write, reconciliation or sealing.
5. **WAL sidecars and field evidence.** SQLite `mode=ro` does not guarantee no filesystem-sidecar effects: live WAL readers can need/create/map `manifest.db-shm` and interact with `manifest.db-wal`, depending on OS, locking and permissions. Do **not** substitute `immutable=1` to hide sidecar friction or misread changing WAL. In isolated tests, compare DB/blob/seal content hashes and file inventories and set `PYTHONDONTWRITEBYTECODE=1`. Separately test the API while the **Windows collector writer is active**, recording `-wal`/`-shm` existence, size, timestamps/permissions and checkpoint behavior; distinguish legitimate collector-origin changes from reader-origin mutations (never demand invariant WAL bytes under a live writer). On inaccessible WAL sidecars return a visible 503 rather than bypassing locking.
6. **Bound thread creation, not only handler work.** `ThreadingHTTPServer` creates a thread per admitted connection by default. Override the **pre-thread admission path** (e.g. `process_request`) to acquire `threading.BoundedSemaphore(4)` with **`blocking=False`** *before* starting any worker; release exactly once from worker `finally`, **or from the admission exception path if thread creation/startup fails**. Never leak or double-release permits. When saturated, emit a minimal 503 + `Retry-After: 1` and close connection without starting/queueing another worker. Merely acquiring a semaphore *inside* the handler would still allow unbounded thread creation. Set `request_queue_size=8` as the server class attribute **before** socket initialization/`listen()` (not afterward). OS TCP listen backlog is separate from the four-slot application semaphore: backlog saturation can cause TCP connection refusal/timeout **without any HTTP response**; 503 + `Retry-After` is required for a connection accepted by the server but rejected at the application pre-thread admission gate.
7. **Network timeout ≠ compute timeout.** Set accepted socket timeout (e.g. `self.connection.settimeout(5)` in handler setup) to bound stalled `recv`/`send`. This does **not** cancel synchronous SQLite scans, SHA verification, `zstd` decompression or Python calculations. Bound lookback, blobs scanned, request data size and synchronous work; a disconnected client must not launch detached background jobs. Add deterministic saturation, timeout and slow-body tests.
8. **Isolation.** Reject `--forecast-root`. Never import/attach/read `har_rv_forward.sqlite` or outcomes (including in health); never use trading credentials. A readable manifest can yield service OK/data STALE or MISSING. Native store failure is 503.

## 5. React compatibility and immutable original JSON

- **Default remains the fully tested P3 manual import.** API mode is optional; no API running → clear Vietnamese connection notice and **manual JSON import still usable**, never hide a previously imported valid file because API is down.
- When API responds, read **raw UTF-8** via `response.text()`, validate using `parseRiskWebBundle(JSON.parse(raw))` and keep that exact original `raw` for view/copy/download. Never normalize/re-serialize with `JSON.stringify(parsed)`: downloaded UTF-8 bytes must match `serialize_web_bundle`. A saved P3 bundle must be self-contained without auxiliary HTTP metadata.
- Both export buttons retain P3 behavior. SHA-256 of downloaded file should equal SHA-256 of raw UTF-8 API response; Windows clipboard may normalize LF to CRLF, so compare normalized text without treating a newline platform convention as mutated JSON.
- Show the bundle's server `as_of_utc` and actual data-freshness status (observed **at** that time, not guaranteed real-time). If Position Review belongs to a separate request, show its own time/market context or warn on mismatch; **never merge** reports with different `as_of_utc` / `snapshot_digest`. No browser-side PnL/funding/liquidation calculations or invented `VALID` state.
- **P4 v1: Manual Refresh only, no auto-polling.** Each click creates one new CURRENT_REQUEST report; prevent out-of-order response overwrites. A future opt-in polling design requires separate review. If collector is scheduled approximately hourly, explain briefly in Vietnamese near `Dữ liệu đã cũ` that a 900s freshness threshold can expire between captures, without relaxing PIT or labeling stale values as fresh. Collector cadence belongs to a separate workstream.
- Position parameters are sent **only to loopback** on explicit action, not logged or persisted; no third-party analytics/remote upload. Avoid placing private reports under `web/public/data/`.

## 6. Offline acceptance matrix (implementation PR, not this spec PR)

Use fixed UTC fixtures, temp `manifest.db` with synthetic **provenance-labeled** public capture shapes, verified content-addressed zstd blobs and localhost `127.0.0.1:0` (chosen port surfaced to test). No Binance/Deribit network, no HAR-RV DB, no local production fixtures, no trading credentials.

| ID | Input / test | Required |
|---|---|---|
| P4-01 | `/health` healthy manifest; no recent bar | HTTP 200, service OK/data MISSING, no claim FRESH or HAR outcome read |
| P4-02 | Native BTC 5m freshly closed + received before as-of | Canonical P3 JSON bundle; FRESH, correct stress, no web financial calculation |
| P4-03 | Latest closed bar age **900 s exactly**, then **900 s + 1 ms** | Explicit boundary behavior per P2 timestamp precision; stale branch suppresses price/stress after threshold |
| P4-04 | Latest response received **after** `as_of_utc` | Not eligible even when bar close is earlier; no future peek |
| P4-05 | ETH missing / wrong venue / wrong instrument | MISSING, reference null, no BTC fallback or conflation |
| P4-06 | Historical archive available, Native absent/stale | Never substitute archive into operational reference price; archive optional only |
| P4-07 | POST valid explicit costs / no TP slippage / no mark convention | P2-computed values when complete; incomplete blocks fail closed, no implicit-zero |
| P4-08 | Invalid enums, duplicate keys, non-finite, bool number, unknown field | 400 or 422 defined errors; never 200 fabricated valid assessment |
| P4-09 | Foreign/malformed/missing Host and Origin, missing/duplicate/negative/non-numeric length, TE+CL/chunked, oversized body, wrong method | 400 malformed/framing, 403 foreign Host/Origin, 411 missing length only, 413 oversize, 405 with `Allow`, 415 wrong media; never read unbounded payload |
| P4-10 | Two requests with same immutable PIT snapshot and injected Python `clock_fn` | Identical bytes/SHA-256; no HTTP clock override; digests and code_version preserved |
| P4-11 | API file export + clipboard + manual import fallback | Raw download hash exact; clipboard LF normalized match; API outage does not break file import |
| P4-12 | Isolated fixture integrity plus Windows concurrent collector WAL probe | No API-caused DB/blob/seal mutation; record `-wal`/`-shm` sidecars, close in `finally`, 503 for busy/inaccessible store; attribute writer changes separately |
| P4-13 | Saturated permits, failed thread spawn, stalled socket, long compute, non-loopback bind, OS backlog exhaustion | Pre-thread non-blocking four-slot admission; release exactly once even if spawn fails; admitted overload returns 503 + `Retry-After: 1`; full OS backlog may drop/refuse TCP without HTTP; socket timeout cannot cancel Python work |
| P4-14 | Frozen HAR-RV artifact/forecast root absent or adversarial | No ledger/outcome read, `--forecast-root` rejected, `live_trading=DISABLED` |
| P4-15 | Client `as_of_utc` or clock override in HTTP query/body | 400, CURRENT_REQUEST only; injected `clock_fn` available only to offline Python test factory |
| P4-16 | Market GET at T1 then position POST at T2 across new candle/900s boundary; collector commits between internal reads | Independently valid 200 bundles (not 409/503); no cross-request transaction or mixed digest/as_of; position timestamp or warning; internal PIT cutoff/lineage consistency verified |
| P4-17 | API raw JSON download, copy, manual re-import | Exact downloaded UTF-8 SHA-256, normalized clipboard text equivalence, fully self-contained time semantics |

Target CI: current P1/P2/P3 suites remain green plus isolated P4 Python HTTP tests and React fallback/API-render tests. All tests offline and deterministic; avoid flaky wall-clock sleeps by fixing `as_of_utc` or injecting an explicit clock in test harness.

## 7. P4 v1 decisions resolved for specification review

The following choices are frozen in **this draft contract**, subject to reviewer approval/merge and **not** authorization for implementation:

1. **Partially specified cost/funding/liquidation assumptions:** HTTP 200 with P2 per-block `INSUFFICIENT_DATA` for valid input, versus 422 for invalid schema/domain; never implicitly fill absent inputs with zero.
2. **Freshness:** `max_age_seconds` defaults to 900, restricted to **integer 1..900**; no web-facing override to claim stale or archive prices are fresh.
3. **Refresh:** **Manual Refresh only** for P4 v1, without polling; P3 offline manual JSON import remains functional.
4. **Health:** explicitly instrument-scoped to default **BTCUSDT USD-M**, response always contains `instrument`; data STALE/MISSING need not imply service 503.
5. **Time:** server **CURRENT_REQUEST only**; client `as_of_utc` rejected (400), no replay-mode header, test-only Python `clock_fn`, no joining T1/T2 P3 bundles with distinct digest/time.

Gate to review: one-file documentation-only PR, latest-head Offline CI SUCCESS, manual Markdown render check, explicit reviewer acceptance. A subsequent implementation PR owns P4-01..P4-17 offline tests and later React integration.

**Gate:** `P4_SPEC=PROPOSED_FOR_REVIEW`; `P4_IMPLEMENTATION=NOT_STARTED`; `LIVE_TRADING=DISABLED`; `HAR_RV_FORWARD=BLINDED`. No implementation work authorized solely by merging this document.
