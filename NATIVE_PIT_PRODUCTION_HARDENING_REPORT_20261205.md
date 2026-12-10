---
title: "Native-PIT Collector v1.0.1 — Production Hardening Report"
date: "2026-12-05"
collector_version: "pit-collector-1.0.1"
base_commit: "fd9ccaf8ad61b057ed04fd81a600035c1ef7428d"
phase: "PIT_COLLECTOR_PRODUCTION_HARDENING"
research_cycle: "G0_v2.1a_CLOSED_NO_CANDIDATE_FOR_T1"
---

# Native-PIT Collector v1.0.1 — Production Hardening Report (2026-12-05)

## 1. Executive Summary

```yaml
ANTIGRAVITY_HUB: RUNNING
STALLED_PYTEST: STOPPED
STALLED_TEST_ROOT_CAUSE: VERIFIED

OFFLINE_TESTS: PASS
GRACEFUL_SHUTDOWN: PASS
GAP_ROOT_CAUSE: VERIFIED
CLOCK_SYNC: BLOCKED
OFF_HOST_REPLICATION: BLOCKED
SOURCE_RELEASE: READY_UNCOMMITTED

SOAK_24H: COMPLETE
SOAK_VERDICT: PASS_WITH_OBSERVED_NETWORK_GAPS
EVIDENCE_INTEGRITY: PASS
PRODUCTION_READINESS: BLOCKED
PRODUCTION_DEPLOYMENT: NOT_STARTED
TRADING: DISABLED
```

All five immutable evidence roots (`pit_evidence_smoke`, `pit_evidence_soak`, `pit_evidence_soak_backup`, `pit_evidence_soak_24h`, `pit_evidence_soak_24h_backup`) remained untouched (`seals/2026-12-04.jsonl` SHA-256 `6d43fae7b592af6219cd6d46111ac087e6c70c9ffca521aaa1fd4759dadcdeb0`; `verify` = `days: 1, captures: 661, clock_checks: 15, blobs: 1052`).

---

## 2. Stalled Test Recovery & Root Cause

### 2.1 Process State
- Inspected `Win32_Process` prior to recovery: `0` residual `pytest`/`python.exe` processes remained (previous stalled pytest process tree had already terminated on hub restart/task cancellation); `agy.exe` (PID `24612`) remained running and preserved; temporary `worker.lock` files under `%TEMP%\pytest-of-admin\pytest-1896` were confirmed unlocked (`is_worker_active == False`).

### 2.2 Verified Root Cause (Confirmed on `%TEMP%\pytest-of-admin\pytest-1896`)
1. **Stalled test (`test_restart_after_graceful_shutdown_no_duplicate_native_and_idempotent_reconcile`):**
   - Test injected `now_fn` around `2026-12-04T16:00Z` into `run_loop()`, while `CaptureClient.capture_slot()` independently called real `utc_ms()` (`2026-12-05T13:08Z`).
   - `capture_slot()` rejected the synthetic slot as expired (`now > slot_ms + stream.grace_ms`) and returned `[]`, so `handler_run1` never fired `stop_first.set()`, leaving `run_loop()` looping indefinitely (`capture_counts = []`).
2. **Slow/failing sibling tests (`test_graceful_shutdown_drains_inflight_and_skips_new_due_work`, `test_graceful_shutdown_timeout_inflight_no_retry_no_fabricated_capture`):**
   - Both set `active_from_utc="2026-01-01T00:00:00Z"` (~11 months in the past), causing startup `maintenance_tick` to emit `20,000`–`40,000` `MISSING_CAPTURE` rows and `676` daily seal files (338 days × 2).

### 2.3 Fix Applied
- Added optional `now_fn=utc_ms` to `CaptureClient.__init__` in `pit_collector/client.py` (used consistently in `_restore_cooldowns()` and `capture_slot()`, passing `inserted_ms=received` to `store.save()`, zero behavioral change when default `utc_ms` is used).
- Added optional `max_iterations: int | None = None` safety bound to `run_loop()` in `pit_collector/worker.py` (unlimited in production; bounded in unit tests so failures raise instead of hanging).
- Anchored all graceful-shutdown tests in `tests/test_audit_regressions.py` to deterministic timestamps within seconds of activation, sharing one `now_fn` across `CaptureClient` and `run_loop`.

---

## 3. Workstream 1 — Windows Clock Synchronization (`CLOCK_SYNC: BLOCKED`)

- **Privilege Check:** `IS_ADMIN=False` (non-elevated session).
- **Service State:** `w32time` is `Stopped` / `StartType = Manual`.
- **`w32tm /query /status` & `/query /configuration`:** Both exit `-2147023834` (`0x80070426`: *The service has not been started*).
- **Windows Time Event Logs (`Microsoft-Windows-Time-Service`):** Windows started `w32time` transiently on `2026-12-04 22:34:05+07:00`, `2026-12-05 02:51:45+07:00`, and `2026-12-05 07:24:49+07:00` (syncing to `time.windows.com,0x9`, stratum 5), then stopped the service, allowing crystal drift between transient triggers.
- **6 Independent Binance `/fapi/v1/time` Probes (`2026-12-05T10:51:50Z`–`10:51:53Z`):**

| Sample | Receipt (UTC) | HTTP | RTT (ms) | Midpoint Offset (ms) | Uncertainty Bound (ms) |
|---:|---|---:|---:|---:|---:|
| 1 | `10:51:50.305Z` | 200 | 164.07 | -394.0 | 82.04 |
| 2 | `10:51:50.915Z` | 200 | 109.96 | -412.0 | 55.00 |
| 3 | `10:51:51.527Z` | 200 | 111.13 | -412.5 | 55.57 |
| 4 | `10:51:52.139Z` | 200 | 111.12 | -420.5 | 55.56 |
| 5 | `10:51:52.745Z` | 200 | 105.95 | -416.0 | 53.00 |
| 6 | `10:51:53.358Z` | 200 | 112.24 | -420.5 | 56.50 |

- **Summary:** Median offset **`-414.25 ms`** (range `-420.5` to `-394.0 ms`, span `26.5 ms`); median RTT **`111.12 ms`** (range `105.95`–`164.07 ms`); median uncertainty **`55.56 ms`**, max **`82.04 ms`**.
- **Sealed-Evidence Protection:** `Storage._check_time_not_sealed()` fails closed (`CLOCK_ROLLBACK_OR_PRIOR_DAY_INSERT`) if local time ever enters a sealed UTC day; `2026-12-04` seals remain completely unaltered.
- **Required Administrator Action (`CLOCK_SYNC=BLOCKED_ADMIN`):** Run from an **elevated Administrator PowerShell** (outside `23:55Z`–`00:05Z` UTC seal boundary):
  ```powershell
  Set-Service w32time -StartupType Automatic
  Start-Service w32time
  w32tm /config /manualpeerlist:"time.windows.com,0x9 time.cloudflare.com,0x9" /syncfromflags:manual /reliable:NO /update
  w32tm /resync /force
  w32tm /query /status
  w32tm /query /configuration
  ```

---

## 4. Workstream 2 — Read-Only Root-Cause Analysis of Both Spot Gaps (`GAP_ROOT_CAUSE: VERIFIED`)

Read-only SQLite URI (`?mode=ro`) inspection of `pit_evidence_soak_24h` without mutating any data:

### 4.1 Exact Attempt Timelines

| Slot (UTC) | Attempt | Request Started (UTC) | Response / Timeout (UTC) | RTT (ms) | Backoff Before Next | Error / Outcome |
|---|---:|---|---|---:|---:|---|
| `2026-12-05T04:01:05.000Z` | 1 | `04:01:06.601Z` (`+1.601s`) | `04:01:14.617Z` | 8,015.89 | 1.573s | `ConnectTimeout` |
| `2026-12-05T04:01:05.000Z` | 2 | `04:01:16.190Z` | `04:01:24.202Z` | 8,012.03 | 2.646s | `ConnectTimeout` |
| `2026-12-05T04:01:05.000Z` | 3 | `04:01:26.848Z` | `04:01:34.869Z` | 8,020.58 | — | `ConnectTimeout` (`max_attempts=3`) |
| `2026-12-05T04:01:05.000Z` | 0 | — | — | — | — | `MISSING_CAPTURE` reconciled `05:00:00.228Z` |
| `2026-12-05T05:01:05.000Z` | 1 | `05:01:06.975Z` (`+1.975s`) | `05:01:14.980Z` | 8,004.76 | 1.495s | `ConnectTimeout` |
| `2026-12-05T05:01:05.000Z` | 2 | `05:01:16.475Z` | `05:01:24.485Z` | 8,009.67 | 2.032s | `ConnectTimeout` |
| `2026-12-05T05:01:05.000Z` | 3 | `05:01:26.517Z` | `05:01:34.533Z` | 8,016.05 | — | `ConnectTimeout` (`max_attempts=3`) |
| `2026-12-05T05:01:05.000Z` | 0 | — | — | — | — | `MISSING_CAPTURE` reconciled `06:00:00.344Z` |

- **Retry Budget Consumption:** `28.268s / 45.0s` (`62.8%`) at `04:01Z` and `27.558s / 45.0s` (`61.2%`) at `05:01Z`. Both stopped cleanly at `max_attempts = 3`, NOT due to retry-budget exhaustion or grace expiration (`120s`).
- **Adjacent Stream Activity & Head-of-Line Assessment:**
  - Preceding stream `um_premium` (`:00:35Z`) finished `~28s` *before* `spot_kline_5m` in both hours (`04:00:36.581Z` and `05:00:36.937Z`). **Zero scheduler delay** affected `spot_kline_5m`.
  - All 8 Futures streams on `https://fapi.binance.com` (`um_clock`, `um_oi_now`, `um_oi_hist5`, `um_premium`, `um_kline_5m`, `um_funding_settled`, `um_funding_config`, `um_exchange_info`) succeeded in `123`–`584 ms` during both hours.
  - Because `spot_kline_5m` occupied the single worker thread for ~28s, immediately following `um_kline_5m` (`:01:15Z`) experienced bounded head-of-line start delays of `+21.871s` (`04:01:36.871Z`) and `+21.536s` (`05:01:36.536Z`), still succeeding on Attempt 1 in `137.1 ms` / `148.5 ms` well inside its 120s grace window.
- **Missing Candle & Overlap Analysis (`03:01Z` vs `06:01Z`):**
  - Last finalized bar before gaps (`03:01:05Z` capture): `02:55:00Z`–`02:59:59.999Z`.
  - Next successful capture (`06:01:05Z`, `recv = 2026-12-05T06:01:05.147Z`, `limit=15`, `14` finalized bars): returned `04:50:00Z` through `05:55:00Z`.
  - **2 bars** originally belonging to the missed `05:01:05Z` hour (`04:50:00Z` and `04:55:00Z`) appeared in the `06:01:05Z` overlap with true **`first_seen_received_utc = 2026-12-05T06:01:05.147Z`** (not backdated).
  - **22 five-minute Spot bars (`2026-12-05T03:00:00Z` through `04:45:00Z`, inclusive)** were never observed in any native Spot capture during the soak.
- **Conclusion:** Caused by **Binance Spot (`api.binance.com`) / network path TCP/TLS connectivity failure (`ConnectTimeout`)** isolated exclusively to `api.binance.com` (the only Spot host) while `fapi.binance.com` remained healthy. Not a collector defect, not retry-budget exhaustion, and not head-of-line blocking of `spot_kline_5m`.
- **Prospective Policy Note:** Do not set an availability SLO post-hoc from the observed `92%` (`23/25`); production availability thresholds require an explicit prospective policy.

---

## 5. Workstream 3 — Application-Level Graceful Shutdown (`GRACEFUL_SHUTDOWN: PASS`)

### 5.1 Mechanism Implemented
- Added cooperative stop support via root-scoped sentinel `<root>/stop.request` + CLI command `python -m pit_collector.worker stop --root <dir> [--wait-s 30]` (works identically under Windows Task Scheduler without requiring console signal delivery) alongside OS signal handlers (`SIGINT`, `SIGTERM`, `SIGBREAK`) in `run_loop()`.
- On shutdown request: `due_once()` stops accepting new due streams; an in-flight `CaptureClient.capture_slot()` request finishes (or reaches bounded `timeout_s`), commits atomically to blob store + SQLite, suppresses further retry attempts, deletes `stop.request`, closes SQLite cleanly, releases `worker.lock`, and exits with code **`0`**.

### 5.2 Deterministic & Integration Test Results (Strict External Timeouts)

| Test Run | Command | Result | Pytest Time | Wall Time |
|---|---|---|---:|---:|
| Previously stalled test | `.venv\Scripts\python.exe -m pytest -v tests/test_audit_regressions.py -k test_restart_after_graceful_shutdown_no_duplicate_native_and_idempotent_reconcile` | **1 passed** | 0.36s | 0.95s |
| All graceful-shutdown tests | `.venv\Scripts\python.exe -m pytest -v tests/test_audit_regressions.py -k "graceful_shutdown or stop_command"` | **5 passed** | 0.79s | 1.35s |
| Complete offline suite | `.venv\Scripts\python.exe -m pytest -v` | **35 passed** | 1.71s | 2.27s |

- Residual Python processes after tests: **`0`**.
- Verified all 12 acceptance criteria across temporary test roots (`PRAGMA integrity_check=ok`, `worker.lock` released, `stop.request` removed, exit code `0`, atomic commit of in-flight success/timeout, retry suppression after stop, no duplicate native captures on restart, idempotent reconciliation).

---

## 6. Workstream 4 — Off-Host Replication (`OFF_HOST_REPLICATION=BLOCKED_DESTINATION_NOT_PROVIDED`)

No explicitly authorized off-host destination or credentials were provided; no files were uploaded anywhere.

### Concrete Off-Host Replication & Restore-Verification Procedure (Ready to Execute Once Destination Is Authorized)

1. **Create consistent local snapshot (with worker gracefully stopped or via `backup`):**
   ```powershell
   .\.venv\Scripts\python.exe -m pit_collector.worker stop --root .\pit_evidence_prod --wait-s 30
   .\.venv\Scripts\python.exe -m pit_collector.worker reconcile --root .\pit_evidence_prod
   .\.venv\Scripts\python.exe -m pit_collector.worker seal --root .\pit_evidence_prod
   .\.venv\Scripts\python.exe -m pit_collector.worker backup --root .\pit_evidence_prod --backup-to .\staging_backup_YYYYMMDD
   ```
2. **Generate portable SHA-256 manifest of the snapshot before transfer:**
   ```powershell
   Get-ChildItem .\staging_backup_YYYYMMDD -Recurse -File |
     Sort-Object FullName |
     ForEach-Object {
       $rel = $_.FullName.Substring((Resolve-Path .\staging_backup_YYYYMMDD).Path.Length + 1).Replace('\','/')
       "$((Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLower())  $rel"
     } | Set-Content -Encoding utf8 .\staging_backup_YYYYMMDD_SHA256.txt
   ```
3. **Replicate off-host (immutable/versioned object bucket, e.g., S3/GCS/R2 with Object Lock, or separate host over SSH/SFTP):**
   - Upload `staging_backup_YYYYMMDD/` preserving exact relative paths (`manifest.db`, `streams.json`, `reconciler_state.json`, `configs/`, `seals/`, `raw/sha256/...`) AND upload `seals/YYYY-MM-DD.jsonl` + `seals/YYYY-MM-DD.rows.jsonl` + `staging_backup_YYYYMMDD_SHA256.txt` to the separate off-host account/bucket (distinct physical host/failure domain; same-disk copies do not qualify).
4. **Independent restore verification into a fresh local verification directory (`.\restore_verify_YYYYMMDD`):**
   - Download the snapshot from the off-host destination into `.\restore_verify_YYYYMMDD`.
   - Recompute every file SHA-256 against `staging_backup_YYYYMMDD_SHA256.txt` (require 100% byte-for-byte match).
   - Run:
     ```powershell
     .\.venv\Scripts\python.exe -m pit_collector.worker verify --root .\restore_verify_YYYYMMDD
     .\.venv\Scripts\python.exe -m pit_collector.worker health --root .\restore_verify_YYYYMMDD
     ```
   - Confirm `PRAGMA integrity_check=ok`, seal chain (`days`, `seal_sha256`, `prior_seal_sha256`), blob SHA-256 count, and logical table parity (`captures` & `clock_checks` ordered canonical SHA-256) match source.

---

## 7. Workstream 5 — Source-Release Readiness (`SOURCE_RELEASE: READY_UNCOMMITTED`)

- **Offline Test Suite:** **35/35 PASS** in `1.71s`.
- **Static Public GET-Only Audit:** Single outbound HTTP call in `pit_collector/`: `pit_collector/client.py:126` (`self.client.get`). Zero POST/PUT/DELETE/PATCH, zero API keys, zero private/order endpoints.
- **Build Manifest (`BUILD_MANIFEST_SHA256.txt`):** **16/16 SHA-256 MATCH** (updated for `pit_collector/client.py`, `pit_collector/worker.py`, `tests/test_audit_regressions.py`).
- **`git diff --check`:** Exit `0` (no whitespace errors).
- **Evidence Exclusion:** All 5 `pit_evidence_*` roots verified ignored via `git check-ignore -v`.
- **No commit, push, merge, tag, or production deployment performed** pending explicit user authorization.
