# P5-C2 — Windows C2-4 field acceptance report (2026-12-24 ICT)

## Provenance, authority and verdict

- **Scope:** `jarm237/besttime-crypto-v2`, PR #12, tested code HEAD `cbc2d9ba38e26abd847d4b19cd076e805abffca2` (documentation-only follow-up `5b782a531d0435a1aadc2a4d5496d435dfd264c2` shares identical Python/React source). This document is evidence-only; documentation commits do not alter runtime code.
- **Operator-reported original C2-4 result:** `C2_4_WINDOWS_FIELD_ACCEPTANCE_PASS`, harness exit code `0`.
- **Comparative latency follow-up result (2026-12-24 ICT):** Controlled ABBA opt-out vs opt-in benchmark completed cleanly (`BENCH_EXIT_CODE=0`, `90/90` matched pairs across 3 endpoints, `0` parity failures, `0` per-request ZIP/checksum calls).
- **Evidence strength:** Both the original C2-4 run and the comparative latency benchmark were executed directly on the Windows operator host against the real 21-ZIP archive set and live Native-PIT SQLite WAL store; local ZIP bytes and local receipt JSON files remain outside Git and are referenced by SHA-256.
- **Relative-latency acceptance decision:** **No numeric relative-latency threshold was pre-agreed** in `P4_LOCAL_RO_API_SPEC.md` or `P5_C2_PINNED_ARCHIVE_API_UI_CONTRACT.md`. Measured deltas and 95% confidence intervals are reported below; the final sign-off on relative performance remains **`PENDING_EXPLICIT_OWNER_REVIEW`** (no threshold invented).
- **Risk controls:** read-only P4; no archive-to-Native-PIT substitution or gap stitching; no HAR-RV outcomes accessed; `LIVE_TRADING=DISABLED`.

## Local original receipt (not committed)

- Operator-local file: `C:\Users\admin\AppData\Local\Temp\besttime-p5-c2-reports\p5_c2_windows_field_receipt.json`.
- Operator-reported receipt SHA256: `dadf80304bdf1d87cdc4957522b33ddf9a746577c0823b7af86d1528739c2f75`.
- `HARNESS_EXIT_CODE=0`. Source ZIPs, SQLite stores, local receipt and temporary mutated test copy are **not** attached to this Markdown report; no sensitive root should be added to Git.

## Git and test preflight

- Windows operator reported `git status` tracked-clean at `cbc2d9ba...`, branch `feat/p5-c2-pinned-historical-context`.
- Existing five untracked paths were inventoried and preserved:
  - `BESTTIME_CRYPTO_V2_CANONICAL_RESEARCH_DIAGRAMS (1).md`
  - `BESTTIME_CRYPTO_V2_CANONICAL_RESEARCH_DIAGRAMS.md`
  - `BESTTIME_CRYPTO_V2_CANONICAL_RESEARCH_DIAGRAMS_COMPACT.md`
  - `besttime_crypto_v2_current_architecture_2026-12-15.md`
  - `web/package-lock.json`
- GitHub Actions run [#51412889641](https://github.com/jarm237/besttime-crypto-v2/actions/runs/51412889641): **completed/success, 3/3** (`p4-windows-protocol`, `offline-tests`, `web-tests`) on **exact** tested head `cbc2d9ba...`; independently verified through GitHub API.
- Local Windows regression, operator-reported: `tests/test_p4_local_api.py` + `tests/test_p5_c2_archive_context.py` **34 passed, 1 skipped** (Windows symlink permission); React `typecheck` PASS, Vitest **25/25 PASS**, Vite build PASS.
- Do not use `git add -A` and do not treat the untracked files as release artifacts.

## Pinned dataset and field behavior

- **Exact source identity:** Binance USD-M perpetual BTCUSDT trade-price klines 5m; November 2026 monthly ZIP + December 01–20 daily ZIPs: **21 ZIPs + 21 matching .CHECKSUMs**; exclusive cutoff `2026-12-21T00:00:00Z`.
- **Precomputed archive:** 14,400 contiguous 5m bars / 50D, exact 30D metric window 8,641 bars. `generation_id=7742ed1c4ac1be611843f6258a5eff210d26fc53fdd98eb60763df6148fa5579`.
- **Opt-in server:** localhost `127.0.0.1:8765`. Health `OK/FRESH`, `bar_age_seconds=224.5`, `code_version=cbc2d9ba...`; `lag_minutes_vs_request=4023.75`, `lag_minutes_vs_native=4020.0`.
- **24H:** `AVAILABLE`; 49 independent matured windows, `VALID`.
- **72H:** `PARTIAL/INSUFFICIENT_MATURED_WINDOWS`; 16/20 independent matured windows, `INSUFFICIENT_DATA`; invalid percentiles not promoted.
- **EWMA source-input sensitivity (operator-displayed precision):** 50D `79.2202%` vs 30D `90.6916%`; displayed difference `-11.4714 pp`. At full precision the canonical historical reference is `-11.471336029168057 pp` (do not confuse the two decimal presentations). `warmup=5712`, `pre_window=5759`, `unused_initial_5m_returns=47`.
- **Three distinct provenance axes:** `source_presence_counts={}`, `source_presence_unassessed_count=14400`; `verification_status_counts={"UNVERIFIED":14400}`; `archive_integrity_counts={"CHECKSUM_VERIFIED":14400}`. `b2_per_bar_direct_match_count=null` and historical `first_seen_utc=null`. **This C2 adapter performed no Native-PIT per-bar receipt reconciliation.** B2's 2,836 direct matches and 908 archive-only bars remain separate evidence; 3,744 in-B2-date archive bars does not mean 3,744 matches.

## Additive API, fail-closed boundaries and isolation

- On frozen `clock_fn` and matching `as_of_utc/snapshot_digest`, market-risk 24H, market-risk 72H and position-review 24H output after removing the opt-in `historical_context` sibling reportedly matched the opt-out original JSON **byte for byte**. Opt-out had no `historical_context`.
- Unsupported `4H` and `ETHUSDT` returned `UNAVAILABLE/UNSUPPORTED_HISTORICAL_INSTRUMENT_OR_HORIZON`; before-cutoff request `2026-12-20T23:59:00Z` returned `UNAVAILABLE/ARCHIVE_CUTOFF_AFTER_REQUEST`, `metrics=null`.
- Source-verification instrumentation: on startup **21** `archive_verified.verify_archive_checksum` calls and **21** `ZipFile` opens; over **25** subsequent served requests **0** checksum-verification calls and **0** ZIP opens. This evidence directly covers named functions and ZIP opens; code inspection supports metadata-only request-path checks, but it is not a cryptographic proof of every possible filesystem operation.
- On an **isolated copy**, modifying the December 20 .CHECKSUM changed only the historical sibling to `HTTP 200 / INVALID_ARCHIVE / ARCHIVE_CHANGED / metrics=null`; Native-PIT remained unchanged. Restoring original bytes and `mtime_ns` did not clear the sticky invalidation. The copy was deleted after testing; protected source roots stayed untouched.
- At completion, `OPEN_PORTS_8765_5173=0`; Native-PIT SQLite `PRAGMA quick_check=ok`, reported `success_captures=16053`, `native_pit_non_sidecar_dir_unchanged=True`; HAR-RV SQLite `PRAGMA quick_check=ok`, `har_rv_outcomes_accessed=False`.

## Performance measurements and controlled opt-out vs opt-in comparison

### Original C2-4 opt-in observation (preserved unchanged)

Original **25-request opt-in** observations at `cbc2d9ba` (receipt SHA256 `dadf80304bdf1d87cdc4957522b33ddf9a746577c0823b7af86d1528739c2f75`): startup/precompute `457.2 ms`, request latency `min=226.64 ms`, `p50=257.96 ms`, `p95=314.10 ms`, `max=321.71 ms`.

### Controlled ABBA comparative latency benchmark (2026-12-24 ICT, HEAD `5b782a53`)

- **Local benchmark receipt (outside protected roots):** `C:\Users\admin\AppData\Local\Temp\besttime-p5-c2-reports\p5_c2_latency_benchmark_20261224.json`
- **Benchmark receipt SHA256:** `af98489931dc733690eca417c0c98d4fdc61b85cda4a4170658582e26fcf9b23` (`BENCH_EXIT_CODE=0`)
- **Benchmark script:** `p5-c2-comparative-latency-benchmark-v1.0`, SHA256 `cdc33756982200961f564e0a5fc3d139d154f06992cf33fbad18429c2dc4622e`
- **Original C2-4 receipt verified unchanged:** SHA256 `dadf80304bdf1d87cdc4957522b33ddf9a746577c0823b7af86d1528739c2f75`
- **Methodology:** Identical code HEAD (`5b782a53`, identical Python/React source to `cbc2d9ba`), identical Native-PIT store, identical frozen `clock_fn` (`2026-12-23T19:50:10.304286+00:00`), identical `httpx.Client` loopback HTTP/1.1 (`Connection: close`) transport, Windows 11 / Python 3.14.5 (`16` logical CPUs). Startup measured separately (5 balanced trials each). Steady-state excluded 3 warm-up calls per endpoint per server and used balanced interleaved **ABBA** pairs (**30 pairs/endpoint × 3 endpoints = 90 matched pairs**, `0` unmatched pairs excluded, `0` Native-PIT JSON parity failures). Same nearest-rank percentile estimator (`ceil(p * n)`) for both A and B.
- **Instrumentation & DB health during benchmark:**
  - Startup opt-in: `21` `archive_verified.verify_archive_checksum` calls and `21` `ZipFile` opens on all 5/5 startup trials and steady-state server startup.
  - Steady-state across all **90 measured opt-in HTTP requests**: **`0`** checksum-verification calls and **`0`** `ZipFile` opens.
  - Live Native-PIT collector remained active and wrote `+3` captures (`16,095 → 16,098`, `19:50:09Z → 19:50:46Z`) into SQLite WAL with zero contention; `PRAGMA quick_check=ok` on both Native-PIT and HAR-RV before and after; `native_pit_non_sidecar_dir_unchanged=True`; `har_rv_outcomes_accessed=False`; `LIVE_TRADING=DISABLED`; `OPEN_PORTS_8765_5173=0`.

#### Startup overhead (separated from request path, 5 trials each)

| Phase | Opt-Out A (ms) | Opt-In B (ms) | Delta (B - A) | Relative Delta |
| --- | ---: | ---: | ---: | ---: |
| Startup mean (`sd`) | 3.974 (4.965) | 528.039 (30.063) | +524.065 ms | +13,187.34% |
| Startup p50 | 1.405 | 524.188 | +522.783 ms | +37,208.75% |
| Startup p95 | 12.747 | 565.480 | +552.733 ms | +4,336.18% |

#### Steady-state request latency (ABBA matched pairs, `delta = B - A`)

| Endpoint | Matched Pairs | Opt-Out A mean / p50 / p95 (sd) ms | Opt-In B mean / p50 / p95 (sd) ms | p50 Delta ms (%) | p95 Delta ms (%) | Paired `(B - A)` mean [95% CI] ms |
| --- | ---: | --- | --- | ---: | ---: | --- |
| `GET /api/v1/market-risk` (24H) | 30 | 260.42 / 253.71 / 315.47 (32.26) | 273.73 / 271.08 / 335.70 (29.36) | +17.37 (+6.85%) | +20.23 (+6.41%) | +13.31 [+5.92, +20.70] |
| `GET /api/v1/market-risk` (72H) | 30 | 238.78 / 230.44 / 308.86 (37.52) | 237.04 / 228.44 / 293.26 (31.33) | -2.00 (-0.87%) | -15.60 (-5.05%) | -1.74 [-15.63, +12.15] |
| `POST /api/v1/position-review` (24H) | 30 | 275.69 / 275.83 / 317.14 (19.09) | 271.67 / 267.39 / 308.83 (18.92) | -8.44 (-3.06%) | -8.30 (-2.62%) | -4.03 [-11.71, +3.66] |
| **Pooled (all 3 endpoints)** | **90** | **258.30 / 262.03 / 315.47 (33.89)** | **260.81 / 260.09 / 308.83 (31.68)** | **-1.94 (-0.74%)** | **-6.64 (-2.10%)** | **+2.52 [-3.47, +8.50]** |

- **Limitations & threshold status:** Measurements reflect single-host Windows scheduling variance alongside a live SQLite WAL collector (`sd` ~19–38 ms per request, dominated by Native-PIT SQLite + zstd decoding). Across all 90 matched pairs, pooled mean overhead is `+2.52 ms` (`+0.97%`, 95% CI straddling zero: `[-3.47, +8.50] ms`), while `GET 24H` alone showed `+17.37 ms (+6.85%)` at p50 and `+20.23 ms (+6.41%)` at p95. Because no numeric relative-latency ceiling was previously codified in the repo, **`C2_4_RELATIVE_LATENCY_EVIDENCE=MEASURED`**, and **`C2_4_RELATIVE_LATENCY_THRESHOLD_DECISION=PENDING_EXPLICIT_OWNER_REVIEW`**.

## Gate table and release boundaries

| Gate / Predicate | Result | Evidence qualification |
| --- | --- | --- |
| C2-0 fixed source and prior baseline | PASS | GitHub source/CI verified (`main@7c3c72c2`) |
| C2-1 immutable cache and invalidation | PASS (tested window) | Windows operator field report (`dadf8030...`) + synthetic CI |
| C2-2 API additive parity and fail-closed | PASS (tested window) | `90/90` matched ABBA pairs (`0` parity failures) + original field checks + CI |
| C2-3 React separation, tests/build | PASS | GitHub CI (`#51412889641`, `#51416878100`) + local Windows Vitest `25/25` |
| C2-4 startup-only SHA/ZIP & sticky invalidation | PASS | Startup `21/21`, per-request `0/90` (benchmark) & `0/25` (original); sticky tamper PASS |
| C2-4 Native-PIT & HAR-RV integrity / isolation | PASS | `PRAGMA quick_check=ok` before/after; live WAL `+3` captures; `LIVE_TRADING=DISABLED` |
| C2-4 comparative latency evidence | **MEASURED (90 ABBA pairs)** | Benchmark receipt `af984899...`; pooled p50 `-0.74%`, p95 `-2.10%`, `GET 24H` p50 `+6.85%` |
| C2-4 relative-latency threshold sign-off | **PENDING_EXPLICIT_OWNER_REVIEW** | No pre-agreed numeric threshold in repo; owner review required before merge |

**Consequence:** keep the P5-C2 50D historical window, cutoff and safety controls fixed. No derivation of Native first-seen PIT from archive checksums; no repair of 908 Native-PIT gaps; no HAR-RV unblinding, no live execution. All C2-4 technical evidence gaps are now closed; verify CI at the final documentation commit and obtain explicit owner sign-off on the measured latency deltas before merging PR #12.
