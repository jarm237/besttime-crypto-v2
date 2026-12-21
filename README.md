# Native-PIT forward collector — Phase 1 Binance BTCUSDT

Offline-first Python worker, 9 public Binance streams, only GET requests, SQLite WAL, append-only evidence and raw zstd content-addressed blobs. **No execution, trading, backtesting, G4, ML, or native historical data claims.** Original research `G0 v2.1a` stays CLOSED / NO_CANDIDATE_FOR_T1.

## Windows / Linux setup

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Linux: source .venv/bin/activate
python -m pip install -e '.[test]'
python -m pytest -q
python -m pit_collector.worker activate --root ./pit_evidence
# Review and version ./pit_evidence/streams.json before launching
python -m pit_collector.worker once --root ./pit_evidence --allow-network
python -m pit_collector.worker run --root ./pit_evidence --allow-network
```

`activate` is explicit, one-time, persisted. It sets `active_from_utc` of every stream to activation wall time; the first eligible slot is the first **planned fire time >= activation**. You cannot re-activate an existing workspace. To operate later, `once`/`run` computes missed expected slots since the original activation and records gaps; never silently edits activation. Commit/archive `streams.json` together with `configs/<sha256>.json`. Do **not** place the evidence directory in transient temp storage.

Tests: **22/22 offline PASS** in the packaged release build. After repository audit and
integration hardening, the repository suite is **28/28 offline PASS** (the original
22 cases plus 6 regression cases). Binance smoke and 24-hour soak have not been performed.

The activated `streams.json` is anchored immediately in `configs/<sha256>.json`.
Changing it afterward fails closed until a controlled config migration exists; do not
edit the activated schedule in place. `backup` participates in the same `worker.lock`
as the collector and rejects targets inside trees it is copying.

The collector intentionally refuses network access unless `--allow-network` was supplied. It does not contain trading endpoints or credentials. Smoke and 24h soak need to be performed in a test evidence directory before turning on unattended schedule. When using `once`, call it near the scheduled time, otherwise it may find no due streams.

### Verification

```bash
python -m pit_collector.worker health --root ./pit_evidence
python -m pit_collector.worker reconcile --root ./pit_evidence
python -m pit_collector.worker seal --root ./pit_evidence
python -m pit_collector.worker verify --root ./pit_evidence
python -m pit_collector.worker backup --root ./pit_evidence --backup-to ./pit_evidence_backup
```

`verify` checks seal hash chain + captured raw blobs; if an unsealed current-day DB row was altered outside SQLite triggers, only the raw blob hash is checked until seal. Copy daily seals **off host**; same-machine hash cannot defeat a privileged filesystem attacker. On Windows, directory fsync is skipped where unsupported; keep the volume and backup semantics in mind.

`MISSING_CAPTURE` means no on-time success, not necessarily no HTTP attempt. A late success remains a distinct append-only observation. Historical backfills are **not** native PIT. Only `response_received_ms` establishes when the collector observed the body, regardless of `exchange_event_ms`.

### Dependencies/offline test

`zstandard` is the normal runtime codec. This deliverable was tested in an isolated environment without the Python wheel; `compression.py` supports installed `zstd` command line solely as a compatible fallback for offline tests. The Windows deployment should install the declared Python `zstandard` package.

### Known limits

- Sync single-process scheduling; slow/blocked API calls may cause missed slots (recorded as gaps rather than falsely backdated).
- Response HTTP content is client-decoded; not exact on-the-wire compressed bytes.
- 5-minute poll bounds publication visibility rather than pinpointing publication time.
- Kline `close_time < request_started` is necessary but not proof of exchange-side finalization.
- Exchange config endpoint is not a native historical ledger.
- Only offline tests run here. Live smoke and 24h soak remain **NOT_STARTED**.

### Read-only OI-history first-seen view

`pit_collector.views.oi_history_first_seen(store)` returns each OI period's first `response_received_ms` and count of distinct observed versions. This does **not** establish an exact publication timestamp. A three-point rolling history endpoint can omit older periods for reasons unrelated to Binance publication delay.

### Schedule + grace semantics

`scheduled_slot_ms` is the **planned fire** timestamp on a UTC cadence grid with stream-specific offset included. All configured streams use grace = 120 seconds from that planned fire, retry budget = 45 seconds and HTTP timeout = 8 seconds per attempt. The single process does not backdate `response_received_ms` even if a response is late. Gap reconciliation waits for grace + retry budget. A later missed slot is persisted as `MISSING_CAPTURE` with origin `GAP_RECONCILED`.

### Concurrency

`worker.lock` provides a nonblocking, OS-level advisory lock against two mutating worker processes on the same evidence root (`run`, `once`, `reconcile`, `seal`, `backup`). Do not share a SQLite database over a network filesystem.

## Repository documents

See [`RESEARCH_DOCUMENT_INDEX.md`](RESEARCH_DOCUMENT_INDEX.md) for the canonical
research, evidence, protocol and collector documents retained after consolidation.

## P4 — Local Read-Only API (optional)

P4 reuses the audited Python P2 risk assessments and P3 JSON serializer. It does **not** initiate trades, read HAR-RV forward outcomes, connect to exchanges, or write Native-PIT evidence.

Point the API to the already-running collector's Native-PIT evidence root with `manifest.db`. Start only the read-only server:

```bash
python -m pit_research.p4_local_api --pit-root ./pit_evidence --port 8765
```

The service binds **IPv4 127.0.0.1 only**. In `web/`, run `npm install` then `npm run dev`; select **Bật API** and **Làm mới thủ công**. Allowed browser origins default to `http://127.0.0.1:5173` and `http://localhost:5173`. There is no polling.

Offline tests: `python -m pytest -q tests/test_p4_local_api.py` and `cd web && npm test`.

Each report endpoint returns the complete P3 JSON bundle. The reference price is only fresh from an exact-instrument, causally received, closed native 5-minute bar. STALE/MISSING is never filled by historical archive or BTC proxy. Position review is hypothetical, with partial cost/funding blocks marked insufficient when assumptions are missing. Original JSON is preserved through download and P3 manual-file import.

**Governance:** `LIVE_TRADING=DISABLED`, `NO_VALIDATED_OPPORTUNITY`. There is no forecast-root option, client historical `as_of_utc`, exchange credential or order endpoint. Contract: [P4_LOCAL_RO_API_SPEC.md](P4_LOCAL_RO_API_SPEC.md). The offline fixture tests do **not** replace the Windows WAL sidecar probe with a concurrently running collector; full operational acceptance remains pending that field check.
