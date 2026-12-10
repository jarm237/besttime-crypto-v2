---
title: "Native-PIT Collector v1.0.1 — Controlled Soak & Verification Report"
date: "2026-12-04"
collector_version: "pit-collector-1.0.1"
base_commit: "fd9ccaf8ad61b057ed04fd81a600035c1ef7428d"
evidence_root: "pit_evidence_soak"
backup_root: "pit_evidence_soak_backup"
soak_24h_status: "INCOMPLETE"
evidence_integrity_status: "PASS"
backup_restore_status: "PASS"
research_cycle: "G0_v2.1a_CLOSED_NO_CANDIDATE_FOR_T1"
---

# Native-PIT Collector v1.0.1 — Controlled Soak & Phase S3 Report (2026-12-04)

## 1. Executive Summary & Honesty Statement

- **`SOAK_24H: INCOMPLETE`** — Actual elapsed UTC observation in this interactive session was **17m 32s** (`2026-12-04T07:11:28.577Z` to `2026-12-04T07:29:01Z`), not 24 hours. No interval was simulated, backdated, or extrapolated to claim 24-hour completion.
- **`EVIDENCE_INTEGRITY: PASS`** (over the observed window) — `9/9` attempts succeeded (`HTTP 200`), `0` missing slots, `0` orphan blobs, `0` missing blob references, `9/9` blob SHA-256 verifications passed, single-writer lock rejection verified live on Windows, and controlled stop/restart + reconciliation verified cleanly.
- **`BACKUP_RESTORE: PASS`** — `worker.py backup` created an atomic snapshot in `pit_evidence_soak_backup`, and independent `verify` + `health` confirmed `9/9` blob SHA-256 checks and exact row/hash parity (`capture_id` list and `raw_payload_sha256` multiset identical).
- **Daily UTC Seal (`seals/YYYY-MM-DD.jsonl`):** Not yet generated (`days: 0`) because UTC day `2026-12-04` has not ended (daily seals are gated until `2026-12-05T00:01:00Z`).
- **Smoke Evidence Preserved:** `pit_evidence_smoke/` was kept completely separate and untouched (`verify` re-confirmed `32/32` blobs PASS).

---

## 2. Observed Soak Execution Timeline

| UTC Timestamp | Event | Result |
|---|---|---|
| `2026-12-04T07:11:28.577Z` | `worker.py activate --root .\pit_evidence_soak` | Activated all 9 streams (`streams.json` + immutable config snapshot) |
| `2026-12-04T07:11:35Z` | Started `worker.py run --root .\pit_evidence_soak --allow-network` | Acquired `worker.lock` |
| `2026-12-04T07:11:51Z` | Single-writer lock test (`worker.py once --root .\pit_evidence_soak` while `run` active) | **PASS** — competing writer exited `1` (`RuntimeError: Collector already active (worker.lock)`); read-only `health` remained available |
| `2026-12-04T07:15:08Z`–`07:15:35Z` | Cycle 1 (`um_oi_now`, `um_oi_hist5`, `um_premium`) | 3/3 `SUCCESS` (`HTTP 200`, `NATIVE_REALTIME`) |
| `2026-12-04T07:20:08Z`–`07:20:36Z` | Cycle 2 (`um_oi_now`, `um_oi_hist5`, `um_premium`) | 3/3 `SUCCESS` (`HTTP 200`, `NATIVE_REALTIME`) |
| `2026-12-04T07:21:24Z` | Mid-soak `health` inspection | **Defect discovered:** `ontime_success_pct: 200.0` (see Section 5) |
| `2026-12-04T07:22:10Z` | Controlled worker stop | Lock cleanly released; no in-flight capture interrupted |
| `2026-12-04T07:22:35Z`–`07:23:04Z` | Targeted fix in `pit_collector/worker.py` + regression test in `tests/test_audit_regressions.py` | `pytest -q` **29/29 PASS**; `health` on `pit_evidence_soak` corrected to `100.0%` |
| `2026-12-04T07:23:12Z` | Controlled worker restart (`worker.py run --root .\pit_evidence_soak --allow-network`) | Lock cleanly re-acquired; startup reconciliation declared `0` missing slots |
| `2026-12-04T07:25:08Z`–`07:25:36Z` | Cycle 3 post-restart (`um_oi_now`, `um_oi_hist5`, `um_premium`) | 3/3 `SUCCESS` (`HTTP 200`, `NATIVE_REALTIME`) |
| `2026-12-04T07:29:01Z` | Controlled worker stop for Phase S3 | Clean exit; `0` active Python processes |
| `2026-12-04T07:29:09Z`–`07:29:14Z` | Phase S3: `reconcile`, `health`, `verify`, `backup`, independent backup `verify`/`health` | All 6 commands exited `0` |

---

## 3. Phase S3 Quantitative Metrics (`pit_evidence_soak`)

### 3.1 Summary Metrics

| Metric | Observed Value |
|---|---|
| Actual Elapsed Observation Duration | **17m 32s** (`07:11:28.577Z` → `07:29:01Z`) |
| Total Captured Attempts | **9** (`9 SUCCESS`, `0 HTTP_ERROR`, `0 TIMEOUT`, `0 NETWORK_ERROR`, `0 DECODE_ERROR`, `0 MISSING_CAPTURE`) |
| HTTP Error Distribution | `{200: 9}` (0 `4xx`/`5xx`/`418`/`429`) |
| RTT Median / p95 | **135.31 ms** / **171.80 ms** (range `124.79`–`171.80 ms`) |
| Clock Offset Statistics (`pit_evidence_soak`) | `clock_checks = 0` (window `07:11Z`–`07:29Z` did not cross an `:00:00Z` hourly slot; see Phase S1 smoke measurement: `-2784.0 ms ± 66.20 ms` at `07:00:01Z`) |
| Schema Drift Events | **0** |
| Unique Raw Blobs / Deduplication | **8** unique `.body.zst` blobs across **9** successful captures (1 deduplicated identical `um_oi_hist5` payload between `07:15:21Z` and `07:20:21Z`) |
| Evidence Storage Size | **105,088 bytes** total (`manifest.db`: `65,536 bytes`, `raw/sha256`: `1,141 bytes` across 8 blobs) |
| Orphan Blobs / Missing Blob References | **0** / **0** |
| Explicit `reconcile` Result | `0` new missing declarations across all 9 streams |
| Seal Chain Validity | **0** daily seals (`days: 0`; current UTC day `2026-12-04` still open); `verify` exited `0` checking `9/9` blobs |
| Backup / Restore Verification | **PASS** — `backup` → `pit_evidence_soak_backup` exited `0` (`blobs: 9`); independent `verify` & `health` exited `0`; 100% parity on `capture_id`s, `raw_payload_sha256`s, and storage size (`105,088 bytes`) |

### 3.2 Coverage by Stream (as of `2026-12-04T07:29:10Z`)

| Stream ID | Cadence | Expected Overdue Slots | On-Time Success | Late Success | Missing | Drift | On-Time % | Status in Observed Window |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `um_oi_now` | 300s | 3 | 3 | 0 | 0 | 0 | 100.0% | Exercised (3 cycles, across restart) |
| `um_oi_hist5` | 300s | 3 | 3 | 0 | 0 | 0 | 100.0% | Exercised (3 cycles, across restart) |
| `um_premium` | 300s | 3 | 3 | 0 | 0 | 0 | 100.0% | Exercised (3 cycles, across restart) |
| `um_funding_settled` | 3600s | 0 | 0 | 0 | 0 | 0 | `null` | Not due within `07:11Z`–`07:29Z` |
| `um_funding_config` | 3600s | 0 | 0 | 0 | 0 | 0 | `null` | Not due within `07:11Z`–`07:29Z` |
| `um_exchange_info` | 3600s | 0 | 0 | 0 | 0 | 0 | `null` | Not due within `07:11Z`–`07:29Z` |
| `spot_kline_5m` | 3600s | 0 | 0 | 0 | 0 | 0 | `null` | Not due within `07:11Z`–`07:29Z` |
| `um_kline_5m` | 3600s | 0 | 0 | 0 | 0 | 0 | `null` | Not due within `07:11Z`–`07:29Z` |
| `um_clock` | 3600s | 0 | 0 | 0 | 0 | 0 | `null` | Not due within `07:11Z`–`07:29Z` |

---

## 4. OI History First-Seen Observations (`pit_evidence_soak`)

Derived via read-only `pit_collector.views.oi_history_first_seen()` (no claim made about exact Binance publication timestamp between polls):

| OI Timestamp (UTC) | `first_seen_received_utc` | Lag vs `timestamp` (s) | Observed Versions | Note |
|---|---|---:|---:|---|
| `2026-12-04T07:05:00.000Z` | `07:15:21.352Z` | 621.352 | 1 | Pre-activation lookback in `limit=3` |
| `2026-12-04T07:10:00.000Z` | `07:15:21.352Z` | 321.352 | 1 | Pre-activation lookback in `limit=3` |
| `2026-12-04T07:15:00.000Z` | `07:15:21.352Z` | 21.352 | 1 | Published before `+20s` poll |
| `2026-12-04T07:20:00.000Z` | `07:25:20.454Z` | 320.454 | 1 | Not yet published at `07:20:21Z` poll (payload identical to `07:15:21Z`, deduplicated) |

**Observed Revisions:** **0** (`observed_versions_count = 1` for all 4 OI timestamps).

---

## 5. Defect Discovered & Corrected (Section 5 Protocol)

1. **Observed Symptom:** During the `07:21:24Z` mid-soak health check on `pit_evidence_soak`, `worker.py health` reported `"expected_overdue_slots": 1, "ontime_success_slots": 2, "ontime_success_pct": 200.0` for `um_oi_now`, `um_oi_hist5`, and `um_premium`.
2. **Root Cause:** In `pit_collector/worker.py` (`health()`), `expected` counted only overdue scheduled slots in `[first, last_expected]` (where `last_expected = slot_at_or_before(now - grace_ms - retry_budget_ms)`), whereas the `ontime`, `late`, and `missing` percentage numerators counted all slots in `captures` without restricting `scheduled_slot_ms BETWEEN first AND last_expected`. Whenever a newer slot succeeded inside its active `grace + retry_budget` window, `ontime_success_pct` exceeded `100.0%`.
3. **Targeted Fix:** Updated `pit_collector/worker.py` (`health()`) to accept optional `now_ms` and compute `ontime_success_pct`, `late_success_pct`, and `missing_pct` strictly over `scheduled_slot_ms BETWEEN first AND last_expected` (preserving total `ontime_success_slots`, `late_success_slots`, and `missing_declarations` counts).
   - Post-patch SHA-256 (`pit_collector/worker.py`): `9a39cdce3e7ef2760dfcc86f4083c1b953c01ea23d583305e9d61d4b5df0b332`
4. **Regression Test Added:** `test_health_coverage_pct_bounded_to_overdue_slots` in `tests/test_audit_regressions.py`.
   - Post-patch SHA-256 (`tests/test_audit_regressions.py`): `1d2a8d46bef4da47ea508bf176dc0eaf352bb334e3920972be1708247151bc61`
5. **Re-Verification:** Full offline test suite re-run (`pytest -q`) → **29/29 PASS** (22 acceptance + 7 audit regression). Live `health` on `pit_evidence_soak` immediately corrected from `200.0%` to `100.0%`.
6. **Impact on Existing Evidence:** **None.** `health()` is strictly read-only; all existing `pit_evidence_smoke` (`32/32` blobs) and `pit_evidence_soak` (`9/9` blobs) records remain 100% valid and unmodified.

---

## 6. Reproducible Command to Complete the Full 24-Hour Soak

To execute a full **24+ hour continuous UTC soak** (crossing UTC midnight and `D+1 00:01:00Z` daily sealing) in a fresh persistent directory on a supervised Windows host (after synchronizing host clock via `w32tm /resync`):

```powershell
# 1. Activate a fresh dedicated 24h soak root at actual current UTC time
Set-Location D:\Workspaces\besttime-crypto-v2
.\.venv\Scripts\python.exe -m pit_collector.worker activate --root .\pit_evidence_soak_24h

# 2. Run foreground collector continuously for >= 24 elapsed UTC hours (spanning UTC 00:01:00Z daily seal)
.\.venv\Scripts\python.exe -u -m pit_collector.worker run --root .\pit_evidence_soak_24h --allow-network

# 3. After >= 24h elapsed UTC (stop cleanly with Ctrl+C outside active slot windows), verify & backup
.\.venv\Scripts\python.exe -m pit_collector.worker reconcile --root .\pit_evidence_soak_24h
.\.venv\Scripts\python.exe -m pit_collector.worker seal --root .\pit_evidence_soak_24h
.\.venv\Scripts\python.exe -m pit_collector.worker health --root .\pit_evidence_soak_24h
.\.venv\Scripts\python.exe -m pit_collector.worker verify --root .\pit_evidence_soak_24h
.\.venv\Scripts\python.exe -m pit_collector.worker backup --root .\pit_evidence_soak_24h --backup-to .\pit_evidence_soak_24h_backup
.\.venv\Scripts\python.exe -m pit_collector.worker verify --root .\pit_evidence_soak_24h_backup
```

*(Ensure `pit_evidence_soak_24h/` and `pit_evidence_soak_24h_backup/` are excluded in `.gitignore` before activation.)*
