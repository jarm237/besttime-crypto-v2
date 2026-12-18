# P4 — Local Read-Only API: contract-first specification

> **State:** `DRAFT_SPEC / NOT_APPROVED / NO_IMPLEMENTATION`  
> **Basis:** `main@291917c71deb6da1aca38041d438ae4c847fe37b` (P1–P3 `CLOSED_PASS`, PR #4 documentation merge).  
> **Proposed product milestone:** P4 Local Read-Only API, independent of P3 and frozen research/collector writers.  
> **Purpose:** Replace repeated manual Python CLI + JSON re-import with an **explicitly local, read-only computation endpoint** while preserving the P3 manual-file workflow. This document does not enable any service.

## 1. Scope and immutable boundaries

**In scope for a future implementation PR:** single-process Python standard-library HTTP interface, reusable P2 computations and P3 exporter, localhost-only access, stateless hypothetical position review, precise source freshness, transparent degraded responses, opt-in React local API mode, offline regression tests.

**Not in scope:** public/LAN API, authentication/accounts, exchange credentials, trades, orders, brokers, background collector or forecast jobs, Python financial math rewritten in TS, new database, persistent position storage, historical-to-native promotion, HAR-RV outcome access, real-time push/WebSockets, auto-generated recommendations, hosting/deploy infrastructure.

The implementation MUST NOT import or call `forward_har.py` outcome functionality; MUST NOT accept `--forecast-root` and MUST NOT read `har_rv_forward.sqlite`. The prospective forward stream remains blinded through **2027-06-13T00:30:00Z**. `LIVE_TRADING=DISABLED` and `opportunity_status=NO_VALIDATED_OPPORTUNITY` remain immutable product outputs.

Proposed backend: stdlib `ThreadingHTTPServer` only, bound **exclusively to IPv4 `127.0.0.1`**; port specified on startup (e.g. 8765; `0` only in tests), with bounded concurrent handlers and read timeouts. No additional runtime framework dependency. The actual launch/module path is an implementation decision, not proof that the server exists.

## 2. Canonical sources and reusable Python interfaces

The implementation MUST reuse (not duplicate or approximate):

- `pit_research.p2_contracts`: `MarketRiskBriefRequest`, `StressGridRequest`, `PositionRiskReviewRequest`, standard statuses and default symmetric shocks.
- `pit_research.risk_contract`: `InstrumentIdentity`, `HypotheticalPosition`, `CostAssumptions`, exact venue/type/symbol/margin models and validations.
- `pit_research.p2_engine`: `load_shared_market_snapshot()`, `build_market_risk_brief()`, `build_objective_stress_grid()` and `build_position_risk_review()`.
- `pit_research.web_export`: `build_web_bundle()`, `serialize_web_bundle()` and `besttime-p3-web-bundle-v1`.
- `pit_research.native_pit_bars`: exact 5m closed native-capture bar, first-available response and per-bar timestamp rules.

`MarketRiskBriefRequest.historical_replay_mode` defaults to `True` in the existing Python dataclass; **P4 operational calls MUST explicitly supply `historical_replay_mode=False`**. Otherwise an implicit replay mode could silently reject dates after the P1 historical cutoff.

Both market and position endpoints MUST load **one shared immutable snapshot per request** and reuse it across market brief, stress and optional position review. Never generate a new time, price or snapshot between those assessment calls. Keep separate request digests inside the P3 bundle.

The API response body for both report endpoints is the **entire P3 web bundle**: no invented wrapper, flattened assessment, extra market price or frontend-calculated PnL. Keep exactly the canonical fields (`bundle_schema_version`, `as_of_utc`, `instrument`, `horizon`, `snapshot_digest`, `code_version`, `request_digests`, `display_state`, `opportunity_status`, `live_trading`, `market_brief`, `stress_grid`, `position_review`).

## 3. Wire protocol

- Base: `http://127.0.0.1:<port>/api/v1`. Paths and parameter names are case-sensitive. Responses `Content-Type: application/json; charset=utf-8`, `Cache-Control: no-store`, `X-Content-Type-Options: nosniff`, `Vary: Origin`. Never send `Access-Control-Allow-Credentials: true` or wildcard CORS.
- `GET` must not change persistent state. `POST /position-review` is a computation-only RPC: no position saved, no account database, no orders/side effects.
- No fallback from a refused/missing native reference price to archive price, BTC price for ETH, or another contract. `STALE` and `MISSING` are **successful fail-closed report states**, not invented upstream HTTP 500s.
- Parse query once, reject duplicate/unknown parameters; URL decode once; reject invalid control characters, path traversal and overly long query (2 KiB cap). Reject non-finite numbers and bool-as-number.
- Capture a single UTC request `as_of_utc` at request start (not the time of last capture); propagate unchanged through P2/P3 outputs. Explicit client-supplied `as_of_utc` triggers **EXPLICIT_AS_OF** display semantics even if the candle is FRESH relative to that old timestamp.

### 3.1. `GET /api/v1/health`

No body, no parameter. Fixed-source health check reads only the configured `--pit-root/manifest.db` through SQLite URI `mode=ro`. Health is **diagnostic, not authentication** and must not leak local absolute paths.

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

Optional: `max_age_seconds` defaults to `900`. For the operational product this may be made stricter (`1..900`) but may **not** be raised above 900 by an untrusted browser request. An explicit `as_of_utc` must be a strict UTC ISO-8601 instant not later than current server UTC, with no clock-cutoff peeking. Arbitrary replay before the native collector began will return missing data; it is **not** permission to switch to the archive-only P2 replay path. Archive supplement is disabled in initial P4 implementation; a separately reviewed option may add **historical context only**, without changing the reference price.

```http
GET /api/v1/market-risk?venue=binance_um&instrument_type=usd_m_perpetual&symbol=BTCUSDT&horizon=24H
Accept: application/json
```

**HTTP 200** body: exact `serialize_web_bundle(build_web_bundle(brief, stress))` UTF-8 bytes, with `position_review=null`. The response itself retains statuses when RV/excursion/derivatives are incomplete. Stale price must produce `display_state="STALE"`, unavailable reference and no valid shocked price calculations.

Response header `X-Besttime-As-Of-Mode: CURRENT_REQUEST` for omitted `as_of_utc`, or `EXPLICIT_AS_OF` when supplied; for the latter the web UI must explicitly say **“Xem lại mốc dữ liệu đã chọn — không phải giá hiện tại”**. Never rewrite `as_of_utc` or `code_version` to make old data look fresh.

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
- **HTTP 422**: malformed or inconsistent position/instrument/model contract (missing required keys, invalid enum, negative price, non-finite number, unsupported cross-venue combination). Do not invent a position.
- `as_of_utc` optional: same explicit-as-of rules/header as market-risk. Refreshing the market report and the position report separately may result in distinct snapshots; P3 renderer MUST NOT merge the two unless metadata and digest match. A single `POST` emits its own self-consistent market, stress and position bundle.

### 3.4. Error envelope

All errors (not valid `STALE`/`MISSING` reports) use:

```json
{"error": {"code": "INVALID_INPUT", "message": "Thông số không hợp lệ."}}
```

Fixed code set and status: `BAD_REQUEST` (400, malformed JSON/query), `MISSING_CONTENT_LENGTH` (411), `PAYLOAD_TOO_LARGE` (413), `UNSUPPORTED_MEDIA_TYPE` (415), `FORBIDDEN_ORIGIN` (403), `INVALID_INPUT` (422), `NOT_FOUND` (404), `METHOD_NOT_ALLOWED` (405), `DATA_SOURCE_UNAVAILABLE` (503), `INTERNAL_ERROR` (500, sanitized). `OPTIONS` serves only allowed preflight routes. Errors contain no stack trace, local file path, secret, position payload or HAR metadata. Error response also includes `Cache-Control: no-store` and a restricted CORS header only when the origin is allowed.

## 4. Local network security, concurrency and filesystem boundary

1. Hardbind to `127.0.0.1` (not `0.0.0.0`, `::` or LAN). Verify `Host` is exactly an allowed loopback authority (`127.0.0.1:<port>` or explicitly documented equivalent) to mitigate DNS rebinding. Reject any path/request-supplied filesystem root; `--pit-root` is trusted **startup-only** configuration, never a query/body field.
2. CORS allowlist defaults to explicit local UI origins `http://127.0.0.1:5173` and `http://localhost:5173`, optionally configured through a strict localhost-port allowlist at startup. For requests with `Origin`, reject any not on this list, **including GET**. For browser `POST` require an allowed `Origin` and `Content-Type: application/json`; disallow `Origin: null`. No credentials, cookies, bearer secrets, wildcard CORS, remote hostname or reflective origins. CORS alone is **not** authorization: bind, Host/Origin and request parsing are independently enforced.
3. Enforce `Content-Length` exactly for `POST`; reject chunked transfer/body over 16 KiB, duplicate JSON keys and unknown top-level/position/cost fields. Apply socket read timeout, handler concurrency budget and compact error logging; do not log personal position body, credentials or raw reports.
4. Every DB read: SQLite URI `mode=ro`, no `immutable=1` shortcut if WAL visibility might be affected, no temporary writes/seals/reconciliation, never `ATTACH` arbitrary DB or execute caller-provided SQL. Enforce verified blob roots and source identity. For strict “no writes” test use isolated temp evidence fixture, monitor DB + blob hashes and file list, and disable Python bytecode writes for test process (`PYTHONDONTWRITEBYTECODE=1`).
5. `--forecast-root` is not accepted by this service. No import/read from `har_rv_forward.sqlite` or blind outcome query path, even in `/health`. No API tokens or exchange credentials.
6. Health should not be interpreted as market freshness: data can be STALE with service status OK. An unexpected DB error returns 503; missing native captures return an assessment with safe `MISSING` status when the manifest is readable.

## 5. React compatibility and immutable original JSON

- **Default remains the fully tested P3 manual import.** API mode is optional; no API running → clear Vietnamese connection notice and **manual JSON import still usable**, never hide a previously imported valid file because API is down.
- When API responds, obtain **raw UTF-8 text with `response.text()` first**; validate via `parseRiskWebBundle(JSON.parse(raw))` but keep the **original unmodified `raw` string** for rendering, copying and downloading. Do not reserialize via `JSON.stringify(parsed)` or reorder keys; the byte sequence must be the one produced by `serialize_web_bundle`.
- Both export buttons retain P3 behavior. SHA-256 of downloaded file should equal SHA-256 of raw UTF-8 API response; Windows clipboard may normalize LF to CRLF, so compare normalized text without treating a newline platform convention as mutated JSON.
- Explicit as-of label must be visible in API mode and cannot change the stored `as_of_utc` in response or UI. No browser-side PnL, funding, liquidation computation or invented `VALID` state.
- If refresh/polling is implemented in P4, it must be **opt-in or clearly visible**, no more frequent than a documented minimum (proposed ≥60 seconds), never silently backdate `as_of`, never cache stale prices. Out-of-order responses must not overwrite a newer user-selected instrument/horizon. A “Refresh” button can ship before automatic polling.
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
| P4-09 | Origin/Host foreign or `null`; POST wrong media/missing length/oversized body | Appropriate 403/411/413/415; no permissive CORS |
| P4-10 | Two requests with same fixed Native-PIT snapshot/as-of | Identical canonical bytes and SHA-256; code_version and request hashes retained |
| P4-11 | API file export + clipboard + manual import fallback | Raw download hash exact; clipboard LF normalized match; API outage does not break file import |
| P4-12 | Source integrity before/after GET/POST, simulated DB failure | No writes to manifest/blobs/seals/forecast; 503 on genuine source failure |
| P4-13 | Concurrency, timeout, oversized query, non-loopback binding attempt | Bounded resource use; refuse off-host listener; clear sanitized errors |
| P4-14 | Frozen HAR-RV artifact/forecast root absent or adversarial | No attempt to read ledger/outcome; `--forecast-root` rejected; `live_trading=DISABLED` |

Target CI: current P1/P2/P3 suites remain green plus isolated P4 Python HTTP tests and React fallback/API-render tests. All tests offline and deterministic; avoid flaky wall-clock sleeps by fixing `as_of_utc` or injecting an explicit clock in test harness.

## 7. Design decisions to approve BEFORE implementation

This is a contract proposal, not a mandate to begin coding. During the separate P4 design review, explicitly ratify:

1. Whether HTTP 200 with per-block `INSUFFICIENT_DATA` is accepted for every otherwise-valid but partially cost-specified `position-review` (recommended to preserve P2 semantics), distinct from 422 schema errors.
2. Whether `max_age_seconds` must be strictly capped at 900 (recommended) versus allowing an explicitly flagged diagnostic override which **must never** claim the operational reference is fresh.
3. Whether v1 ships manual refresh only or an opt-in ≥60s polling mode; preserve static JSON manual import in both.
4. Whether health reports only default BTCUSDT USD-M or provides an instrument-scoped optional view; no ARBITRARY file path parameter.
5. Whether provenance/audit headers (`X-Besttime-As-Of-Mode`) and frontend labels are sufficient to distinguish explicit historical as-of from present-time observation without modifying P3 bundle schema.

**Gate:** `P4_SPEC=PROPOSED`; `P4_IMPLEMENTATION=NOT_STARTED`; `LIVE_TRADING=DISABLED`; `HAR_RV_FORWARD=BLINDED`. No implementation work authorized solely by merging this document.
