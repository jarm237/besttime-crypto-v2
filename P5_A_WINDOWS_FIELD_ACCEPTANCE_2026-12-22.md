# P5-A Windows field acceptance receipt — 2026-12-22

> **Verdict: `P5_A_FIELD=PASS` for the tested Windows host and Native-PIT read-only scope.**
> Evidence source: operator's execution report supplied in conversation. The original local Windows JSON at `%TEMP%\besttime-p5-a-field\p5_a_20261222T163309Z.json` is **not mounted in this GitHub workspace**, so the following values are transcribed from the operator's report rather than independently replayed here.
> CLI code: `cf44ff0d1693b1bd3143d146e4c37b99df87d0a5` on `feat/p5-historical-risk-context`. This receipt commit only documents the field gate.

## Execution and no-write boundary

- Windows `Windows-11-10.0.26300-SP0`, Python `3.14.5`.
- CLI execution `START_UTC=2026-12-22T16:33:10.1072842Z`, `END_UTC=2026-12-22T16:33:12.3040020Z`, `CLI_EXIT=0`. This was between 5-minute boundaries, not a replay or a second P2 fetch.
- `tests/test_p5_readiness.py`: **18/18 PASS** locally. Source boundary `git diff` for collector, HAR forward, locked protocol: **empty / exit=0**.
- JSON written under Windows `%TEMP%\besttime-p5-a-field\`, outside `D:\pit_forward_evidence\btc_native_pit_v1`; `ROOT_DIR_DIFF_COUNT=0`. No listeners on ports 8765/5173.
- Field run used a single immutable P2 `SharedMarketSnapshot` for both P5-A diagnostics and P2 block statuses. This does not claim all independent stream reads used a single SQLite transaction.

## One-snapshot numbers

| Field | Observed value |
|---|---|
| `snapshot_digest` | `snap_71c6bc8eaec61ff8d1e5f0cca254b1ac58d815b434d308d032148638d05fbe76` |
| `as_of_utc` | `2026-12-22T16:33:10.562Z` |
| `first_bar_open_utc` | `2026-12-08T04:50:00Z` |
| `last_bar_close_utc` | `2026-12-22T15:59:59.999Z` |
| `freshness_status` | `STALE` (hourly cadence does not guarantee current price within 900s) |
| Loaded / expected 5m bars | **3,140 / 4,166** |
| `missing_bars_within_observed_span` | **1,026** across **9** gaps |
| `coverage_ratio_within_observed_span` | ~**75.37%** |
| `last_contiguous_run` | **122 bars**, open `2026-12-22T05:50:00Z` through close `2026-12-22T15:59:59.999Z` |
| `preceding_gap_last_open_utc` | `2026-12-22T05:45:00Z` |
| RV 24H | needs **289** contiguous bars; trailing **122**, missing **167**, reasons `RECENT_INTERNAL_GAP_BREAKS_TRAILING_WINDOW`, `OPERATIONAL_PRICE_NOT_FRESH` |
| P2 realized volatility | `INSUFFICIENT_DATA` |
| EWMA 30D | needs **8,641**; total deficit **5,501**, contiguous deficit **8,519** |
| P2 EWMA | `INSUFFICIENT_DATA` |
| P2 historical excursion | `INSUFFICIENT_DATA` (3 matured, minimum 20) |
| Per-bar source receipts | `false`; archive first-seen PIT `NOT_ESTABLISHED` |
| Live trading | `DISABLED` |

The previous 2026-12-21 snapshot's 76.53% coverage is **historical context**, not the target for today's coverage. `STALE` is an honest fail-closed operational price state, **not** a field-test failure. P5-A does not authorize overriding any P2 `INSUFFICIENT_DATA` block.

## Live SQLite WAL writer proof after CLI

| Time UTC | Success captures | Last success received | Notes |
|---|---:|---|---|
| Before CLI (~16:33:10) | 15,140 | `2026-12-22T16:31:41.857Z` | manifest WAL mtime ~16:31:41Z |
| Immediately after CLI (~16:33:12) | unchanged | unchanged | `manifest.db*` not changed during CLI |
| After natural :35 collector cycle (~16:36:02) | **15,144** | `2026-12-22T16:35:46.132Z` | **+4** successful collector captures, `non_success_since_1633Z=0` |

Independent read-only `PRAGMA quick_check=ok` for `manifest.db` and `har_rv_forward.sqlite`. HAR-RV outcomes were **not read**. New successful collector writes after the CLI are **writer activity**, not evidence of CLI mutation. No write regression or unexpected lock was reported.

## Acceptance decision and limitation

**A1/A2 on-host acceptance = PASS** for the code at `cf44ff0d`, supported by the provided CLI output summary and post-CLI writer continuity. PR #7 also has offline GitHub Actions CI #51085874171 SUCCESS.

No inference is made about error-free raw capture population from `UNKNOWN_UNVERIFIED`: it remains a **snapshot-level ceiling**, not a count of malformed inputs. File links using `file:///C:/Users/admin/...` are local to the operator host and cannot be opened from GitHub. For durable archival traceability, attach the original JSON and collector counts to the PR or an approved evidence store outside Native-PIT; this transcription alone is not a byte-level receipt of the JSON.

**P5-A field scope may be closed independently; P5-B1/B2 and archive/Native-PIT equivalence are separate gates.** `LIVE_TRADING=DISABLED` and `NO_VALIDATED_OPPORTUNITY`.
