# Token Unlock F1–F5 — final verdict after F3 live and F4 measurement

**Decision date:** 2026-11-24  
**Final verdict:** `BLOCKED_DATA`

```yaml
F1_SOURCE_DISCOVERY: PARTIAL_PASS
F2_HISTORICAL_PIT: FAIL_NOT_PIT_CERTIFIED
F3_SCRIPT_OFFLINE_SELF_TEST: PASS
F3_LIVE_API_RETRIEVAL: PASS
F3_DEFINED_WINDOW_KLINE_COVERAGE: PASS_100_PERCENT
F3_FUNDING_INTERVAL_OBSERVATION: PASS_STRK_4H_WLD_ARB_8H
F3_ECONOMIC_EDGE: NOT_TESTED
F4_TWO_TOKEN_SCREEN: COMPLETE
F4_ENA: PARTIAL_PIT
F4_W: PARTIAL_PIT
F4_HUMAN_ENGINEER_COST: NOT_MEASURED
F5_FINAL_VERDICT: BLOCKED_DATA
V2_IMPLEMENTATION: NOT_AUTHORIZED
```

## Why F5 is BLOCKED_DATA

The market-data path is technically workable for the defined Binance windows, but the research hypothesis still lacks certified point-in-time event data:

1. The original F2 evidence has no record with `content_asof_validated=true`.
2. Both additional F4 cases are `PARTIAL_PIT`. ENA lacks an adequate 2024 immutable capture of the original schedule and the retrieved schedule-change evidence is an official retrospective recap. W has a pre-revision archive of the original schedule but no immutable capture of the 2025 revision page from the revision period.
3. Date-only announcements force the analysis anchor to the next UTC day, so intraday announcement reaction is intentionally omitted.
4. The measured F4 time is agent-assisted wall-clock, not human-engineer labor. It cannot support `NOT_WORTH_ENGINEERING` or a scaled build-cost estimate.

`FEASIBLE_FOR_BOUNDED_RESEARCH` is therefore not granted. `NOT_WORTH_ENGINEERING` is also not supported because human collection cost remains unmeasured. The governing failure is data provenance, so the final category is `BLOCKED_DATA`.

## F3 live results

The script completed 10 public Binance API requests and produced five event rows. All post-event 72-hour and 7-day windows have 100% 1h kline coverage.

| Symbol/event | Safe anchor UTC | Observed funding interval | 7d short funding, fixed-qty mark-adjusted (bps) | 7d short MAE (bps) |
|---|---:|---:|---:|---:|
| STRK schedule revision | 2024-02-23 00:00 | 4h | 157.83 | 1,301.02 |
| STRK post-revision unlock | 2024-04-16 00:00 | 4h | 10.63 | 211.77 |
| WLD schedule revision | 2024-07-17 00:00 | 8h | -62.79 | 1,550.12 |
| WLD scheduled unlock start | 2024-07-25 00:00 | 8h | -37.26 | 1,226.93 |
| ARB initial team/investor unlock | 2024-03-17 00:00 | 8h | 40.57 | 240.09 |

These figures are descriptive funding and adverse-excursion diagnostics. They exclude trade price return, fees, bid/ask, slippage, fills, margin, liquidation and execution PIT. They do not establish an economic edge. The observed ARBUSDT first 1h bucket is `2023-03-23T15:00:00Z`, replacing the earlier tentative announcement-based estimate.

## Integrity note

The script-generated `sha256_manifest.json` does not match the bytes written on Windows because the script hashes LF text before `Path.write_text` performs newline translation. A separate `MANIFEST.sha256` hashes the actual files on disk and includes `results.csv`. The original script and original handoff files were not modified.

## Minimum evidence needed to reopen

- Immutable source captures or versioned commits for the original and revised schedules, with content hashes and usable publication timestamps.
- A reviewed events JSON using those certified timestamps rather than default date-only anchors.
- Human-measured collection time for a pre-registered sample if engineering cost still affects the decision.
- A separate execution-aware backtest before making any claim about profitability.
