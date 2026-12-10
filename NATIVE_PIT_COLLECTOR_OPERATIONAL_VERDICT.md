---
title: "Native-PIT Collector v1.0.1 - Operational Validation Verdict"
date: "2026-12-05"
last_reviewed_utc: "2026-12-05T13:15:00Z"
collector_version: "pit-collector-1.0.1"
integration_commit: "fd9ccaf8ad61b057ed04fd81a600035c1ef7428d"
research_cycle: "G0_v2.1a_CLOSED_NO_CANDIDATE_FOR_T1"
---

# Native-PIT Collector v1.0.1 - Operational Verdict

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

## Gate Summary

| Gate | Result | Evidence |
|---|---|---|
| Offline tests | `PASS` | **35/35 PASS** (`pytest -v` in `1.71s`: 22 acceptance + 13 audit/hardening regressions; `0` residual Python processes). |
| Graceful shutdown | `PASS` | Cooperative `<root>/stop.request` + `worker stop` CLI + `SIGINT`/`SIGTERM`/`SIGBREAK` handlers; drains in-flight request, commits atomically, suppresses retries after stop, closes SQLite, releases `worker.lock`, cleans up sentinel, exits `0`. 5/5 targeted tests pass (`0.79s`), including real Windows subprocess `run` + `stop`. |
| Spot-gap root cause | `VERIFIED` | Read-only analysis of `pit_evidence_soak_24h`: both gaps (`2026-12-05T04:01:05Z` & `05:01:05Z`) were isolated `api.binance.com` TCP/TLS `ConnectTimeout` outages (3×8s attempts, ~28s of 45s budget) while all 8 `fapi.binance.com` streams succeeded. 22 Spot 5m bars (`03:00Z`–`04:45Z`) never observed; 2 bars (`04:50Z`, `04:55Z`) first seen in `06:01:05Z` overlap at `06:01:05.147Z`. Historical gaps preserved untouched. |
| Clock sync | `BLOCKED` | `CLOCK_SYNC=BLOCKED_ADMIN`. `w32time` is `Stopped / Manual` (`IS_ADMIN=False`; `w32tm /query /status` returns `0x80070426`). 6 Binance `/fapi/v1/time` probes measured median offset `-414.25 ms` (range `-420.5` to `-394.0 ms`, max uncertainty `82.04 ms`). |
| Off-host replication | `BLOCKED` | `OFF_HOST_REPLICATION=BLOCKED_DESTINATION_NOT_PROVIDED`. No authorized off-host destination/credentials provided; concrete replication & restore-verification procedure documented in `NATIVE_PIT_PRODUCTION_HARDENING_REPORT_20261205.md`. |
| Source release | `READY_UNCOMMITTED` | `BUILD_MANIFEST_SHA256.txt` **16/16 SHA-256 MATCH**; `git diff --check` exit `0`; static GET-only audit verified (`self.client.get` only); all 5 evidence roots ignored by `.gitignore`. Uncommitted pending explicit authorization. |
| 24h soak & integrity | `COMPLETE / PASS` | `pit_evidence_soak_24h` immutable (`1,052` successes, `6` timeouts, `2` missing, `1` daily seal `2026-12-04` untouched, local backup/restore verified). |

## Remaining Blockers Before Production Activation

1. **`CLOCK_SYNC=BLOCKED_ADMIN`:** Configure persistent `w32time` (`Automatic` startup + NTP sync + `w32tm /query /status`) from an elevated Administrator PowerShell session outside UTC midnight seal boundaries.
2. **`OFF_HOST_REPLICATION=BLOCKED_DESTINATION_NOT_PROVIDED`:** Provision an authorized off-host destination (separate failure domain) and execute the replication + independent restore-verification procedure.
3. **Prospective Availability Policy:** Define explicit per-stream coverage thresholds prospectively before production deployment (do not derive SLOs post-hoc from the soak).
4. **Explicit Release Authorization:** Review diff and authorize commit/push of the hardened source and reports before production deployment.

`RESEARCH_G0_V2_1A: CLOSED` · `CANDIDATE_T1: NONE` · `TRADING: DISABLED`.
