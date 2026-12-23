# P5-C2 — Windows C2-4 field acceptance report (2026-12-24 ICT)

## Provenance, authority and verdict

- **Scope:** `jarm237/besttime-crypto-v2`, PR #12, tested code HEAD `cbc2d9ba38e26abd847d4b19cd076e805abffca2`. This document is evidence-only; the follow-up report commit is **not** the field-tested code HEAD.
- **Operator-reported result:** `C2_4_WINDOWS_FIELD_ACCEPTANCE_PASS`, harness exit code `0`.
- **Evidence strength:** operator's Windows observations and reported checksum, **not independently mounted or recomputed** in the GitHub documentation session. This report does not independently authenticate the local ZIP bytes, original JSON receipt, or Windows execution.
- **Acceptance limitation:** absolute opt-in p50/p95 were measured, but the contract's **same-condition opt-out vs opt-in latency comparison was not provided**. Therefore `C2_4_RELATIVE_LATENCY_BASELINE=NOT_EVIDENCED`; do not claim that adding historical context has a measured relative performance overhead. The field gate is **operator PASS within the tested window, with this explicit evidence exception**; an unqualified strict all-predicates PASS is not asserted here.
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

## Performance measurements and missing comparison

Operator's **25-request opt-in** observations: startup/precompute `457.2 ms`, request latency `min=226.64 ms`, `p50=257.96 ms`, `p95=314.10 ms`, `max=321.71 ms`.

These are absolute timings, **not** a controlled comparison with opt-out. The current field summary contains no opt-out request latency sample, matching p50/p95, relative delta, or regression threshold. Therefore the stricter "latency vs baseline" sub-claim is **not verified**. A later targeted report can add this without changing the sealed 50D dataset, altering Native-PIT, or reopening the broader feature scope.

## Gate table and release boundaries

| Gate | Reported result | Evidence qualification |
| --- | --- | --- |
| C2-0 fixed source and prior baseline | PASS | GitHub source/CI verified |
| C2-1 immutable cache and invalidation | PASS (tested window) | Windows operator field report + synthetic CI |
| C2-2 API additive parity and fail-closed | PASS (tested window) | Windows operator byte comparison + CI |
| C2-3 React separation, tests/build | PASS | GitHub CI independently verified; local operator results |
| C2-4 real Windows ZIP+Native-PIT integration | **OPERATOR_PASS_WITH_EVIDENCE_EXCEPTION** | Original local receipt unmounted; opt-out latency comparison not supplied |

**Consequence:** keep the P5-C2 50D historical window, cutoff and safety controls fixed. No derivation of Native first-seen PIT from archive checksums; no repair of 908 Native-PIT gaps; no HAR-RV unblinding, no live execution. A documentation-only commit of this report does not itself re-run the Windows live field harness. Before merge, verify CI at the new documentation head and document an explicit decision about the remaining relative-latency baseline criterion.
