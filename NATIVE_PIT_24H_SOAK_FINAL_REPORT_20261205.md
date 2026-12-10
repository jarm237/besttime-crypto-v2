---
title: "Native-PIT Collector v1.0.1 - Final 24h Soak Report"
date: "2026-12-05"
collector_version: "pit-collector-1.0.1"
evidence_root: "pit_evidence_soak_24h"
backup_root: "pit_evidence_soak_24h_backup"
soak_24h_status: "COMPLETE"
soak_verdict: "PASS_WITH_OBSERVED_NETWORK_GAPS"
---

# Native-PIT Collector v1.0.1 - Final 24h Soak Report

## Result

The dedicated real-time soak completed. The worker was stopped in an idle
window after the 24-hour threshold, then reconciled, verified, backed up, and
independently verified from the backup root.

| Item | Actual result |
|---|---|
| Native activation | `2026-12-04T08:05:37.768Z` |
| Controlled stop | approximately `2026-12-05T09:12:33Z` |
| Activation-to-stop duration | approximately 25h 06m 55s |
| First request | `2026-12-04T08:07:01.360Z` |
| Last response | `2026-12-05T09:10:35.419Z` |
| Request/response span | 25h 03m 34s |
| Total manifest rows | 1,060 |
| Successful captures | 1,052 |
| Timeouts | 6 (`ConnectTimeout`) |
| Missing declarations | 2 |
| Clock checks | 25 |
| Unique content-addressed blobs | 973 |
| Schema drift / malformed payloads | 0 / 0 |
| Orphan / missing-reference blobs | 0 / 0 |
| Evidence-root size | 5,300,293 bytes |

## Stream coverage

| Stream | Success | Timeout attempts | Missing slots | On-time coverage |
|---|---:|---:|---:|---:|
| `um_oi_now` | 301 | 0 | 0 | 301/301 (100%) |
| `um_oi_hist5` | 301 | 0 | 0 | 301/301 (100%) |
| `um_premium` | 301 | 0 | 0 | 301/301 (100%) |
| `um_funding_settled` | 25 | 0 | 0 | 25/25 (100%) |
| `um_funding_config` | 25 | 0 | 0 | 25/25 (100%) |
| `um_exchange_info` | 26 | 0 | 0 | 26/26 (100%) |
| `spot_kline_5m` | 23 | 6 | 2 | 23/25 (92%) |
| `um_kline_5m` | 25 | 0 | 0 | 25/25 (100%) |
| `um_clock` | 25 | 0 | 0 | 25/25 (100%) |

The two missing Spot slots were `2026-12-05T04:01:05Z` and
`2026-12-05T05:01:05Z`. Each received three bounded attempts of about eight
seconds, all ending in `ConnectTimeout`. The rows and subsequent gap
declarations are retained as actual operational evidence.

## Daily seal rollover

The corrected schedule was validated both deterministically and live:

- Regression test proves no seal before `00:01:00Z`, automatic sealing just
  after `00:01:00Z` without waiting for `01:00Z`, and immutability on later
  ticks.
- Live files `seals/2026-12-04.jsonl` and
  `seals/2026-12-04.rows.jsonl` were created at exactly
  `2026-12-05T00:01:00Z`.
- The seal contains 661 capture rows and 15 clock checks for UTC day
  `2026-12-04`.
- Metadata reports `prior_seal_sha256=null`,
  `records_sha256=d2d8efd83e0d5df9b4d1e98738c7ace4dd1bc19d7d1ecffab2c329f8e41cd30b`,
  and `seal_sha256=71f30af6f4d96a536a3e3256617fd6ee7bb5980a62ded5157293801e13444001`.

Post-midnight `2026-12-05` rows remain intentionally unsealed because that UTC
day was still open at stop time. No sealed historical record was modified.

## Stop and finalization

- Scheduled Task `BesttimePitCollectorSoak24h` is `Ready`, not running.
- No `pit_collector.worker` process remains.
- The task was stopped with `Stop-ScheduledTask` between capture slots. Task
  Scheduler recorded `0x41306` (task terminated), not a normal in-process
  `KeyboardInterrupt` return. There was no in-flight request, and subsequent
  SQLite integrity, reconciliation, health, and verification checks all passed.
- Final idempotence check returned zero new reconciled gaps for all nine
  streams.
- Source `health`: 1,052 success, 6 timeout, 2 missing; zero orphan or missing
  blob references.
- Source `verify`: one daily seal, 661 sealed captures, 15 sealed clock checks,
  and 1,052 verified success references.
- Backup `health` and `verify` returned the same results.

## Independent backup comparison

The backup root was opened and checked independently:

- `PRAGMA integrity_check=ok` on source and backup.
- 1,060 capture rows with identical logical SHA-256
  `200d466ae34f68a990771067b2176550eb3985b1ddd4940c9d61f3b9e3b4cad3`.
- 25 clock-check rows with identical logical SHA-256
  `14beb16cb2b8ad0eb8fa067c7192a41be97338ce29ccd13eddcca18fe4a5f234`.
- 976 files under `raw/`, `seals/`, and `configs/` matched by relative path and
  SHA-256 with zero differences; `streams.json` also matched.

## Clock findings

Across the 25 hourly collector checks, the median midpoint offset was
`-231.5 ms`; the latest was `-350.0 ms` with `79.0 ms` uncertainty. The wider
range (`-2937.5 ms` to `+1097.5 ms`) includes observations around the Windows
clock correction. Five separate Binance probes after correction measured a
median offset of `-81.5 ms`, median RTT `111.21 ms`, and maximum uncertainty
`151 ms`.

Persistent host-time configuration is not closed: `w32time` is currently
`Stopped / Manual`, and an elevated Administrator session is required to make
and verify the supported persistent configuration.

## Source validation

- Offline suite: **30/30 PASS**.
- Build manifest: **16/16 SHA-256 PASS**.
- Static request-method audit: the only outbound call is
  `httpx.Client.get`; all nine configured routes are public Binance endpoints.
- `git diff --check`: no whitespace errors (only the existing Windows LF/CRLF
  advisory for `.gitignore`).
- Local source changes remain uncommitted and unpushed by restriction.

## Verdict

`SOAK_24H=COMPLETE` and
`SOAK_VERDICT=PASS_WITH_OBSERVED_NETWORK_GAPS`. Evidence integrity,
daily-seal rollover, and backup/restore are PASS. Production readiness remains
BLOCKED pending persistent Windows Time configuration, off-host evidence
replication, and approval of the local source patch. Production deployment was
not performed.
