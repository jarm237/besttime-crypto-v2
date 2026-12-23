# P5-C1-B — Archive-only historical risk metrics, Windows field gate

**State: STAGED CODE; REAL 50-DAY FIELD PILOT PENDING.** No P4/React integration, Native-PIT mutation, HAR-RV or trading.

## Source and pinned UTC cutoff

Use **Binance USD-M perpetual BTCUSDT trade-price 5m** exact feed:

- Nov 2026 monthly ZIP + official named .CHECKSUM: 8,640 bars if complete.
- Daily **Dec 01 through Dec 20 inclusive**: 20 × 288 = 5,760 bars if complete. Dec 01 is the indispensable monthly→daily bridge; Dec 02–07 have not yet been verified by the previously supplied Windows receipts.
- All 21 source ZIP + named .CHECKSUM files must be independently checksum-verified. A complete 50-day chain has 14,400 bars. The pinned exclusive as-of is **2026-12-21T00:00:00Z**; last included open **2026-12-20T23:55:00Z**. Trailing 30D opens at **2026-11-20T23:55:00Z**, exactly 8,641 bars. An absent Dec 01 introduces 288 missing bars and blocks EWMA eligibility.

Use a distinct staging folder under %TEMP%, separate from the Native-PIT root. Preserve prior source-original B1/B2 ZIP bytes, acquire/checksum Dec02..07 from Binance Vision USD-M daily BTCUSDT 5m, and log download URL, UTC time, ZIP SHA256 and checksum-file hash. Do not write any derived output into the archive root.

Example PowerShell invocation (one line, stdout redirected outside the archive and evidence):

    $env:PYTHONDONTWRITEBYTECODE = "1"
    $archiveRoot = Join-Path $env:TEMP "besttime-p5-c1b-archives"
    $reportDir = Join-Path $env:TEMP "besttime-p5-c1b-reports"
    New-Item -ItemType Directory -Force -Path $reportDir | Out-Null
    python -B -m pit_research.p5_c1_archive_stats_cli --archive-root "$archiveRoot" --native-pit-root "D:\pit_forward_evidence\btc_native_pit_v1" --monthly 2026-11 --daily-start 2026-12-01 --daily-end 2026-12-20 --archive-cutoff-utc "2026-12-21T00:00:00Z" | Set-Content -LiteralPath (Join-Path $reportDir "p5_c1b_20261220.json") -Encoding utf8
    if ($LASTEXITCODE -ne 0) { throw "P5-C1-B pilot failed" }

## Preserve original P2 math

- RV: reuse `risk_geometry.compute_realized_volatility`, 24H or 72H. A retrospective descriptor that is `VALID` does not change Native-PIT operational status.
- EWMA: reuse `risk_geometry.compute_ewma_reference`, with original 4H RV recursion and seed from **the earliest 4H RV block supplied**. Input 14,400 vs 8,641 bars may change the result. **5,759** pre-window bars are loaded, but 4H block alignment means only **5,712** are actually consumed as effective P2 warmup (299 complete 4H RV blocks vs 180 in 30D); the first 47 input bars do not participate. Report `pre_window_loaded_bar_count=5759`, `warmup_bar_count=5712` and `metric_window_bar_count=8641` separately. Output `BASELINE_ONLY`, never assert model calibration or live risk.
- Excursion: reuse `risk_geometry.compute_excursion_distribution`, strictly matured **non-overlapping** UTC horizon windows. Perfect 50-day Nov01..Dec20 data at Dec21 cutoff yield **49 24H** and **16 72H** windows. At minimum N=20, 72H remains `INSUFFICIENT_DATA`. Never substitute sliding overlapping samples.
- No direct native overlap receipts are read: `direct_overlap_match_count=null` and `source_presence_audit_status=NOT_EVALUATED_NO_NATIVE_RECEIPT_INPUT`. Source-included B2 dates are not direct-overlap matches absent per-bar native evidence.

## Gate / cache follow-up

`C1B_REAL_50D_ARCHIVE_FIELD=NOT_VERIFIED` until verified on the actual 21 archives at the pinned cutoff with source receipts and report SHA256. Fixture/unit tests alone do not establish real-source availability.

Future P4 cache key must bind **both** ZIP and .CHECKSUM metadata and SHA256 (including checksum declared filename), exact period/feed and source receipt. Load/verify once per immutable generation; HTTP requests must not repeatedly rehash archives. File metadata alone is not cryptographic integrity verification.

No Native-PIT gap filling, no HAR-RV outcomes read, `LIVE_TRADING=DISABLED`.


## Exact JSON replay acceptance checks (do not infer from fixture CI)

The offline CLI now produces `pinned_field_gate.verdict` and `source_receipts` after checksum-first parsing. For the **pinned** Nov2026 + Dec01..20 window, require:

| Field | Expected |
|---|---|
| `pinned_field_gate.verdict` | `PASS_PINNED_50D_SOURCE_WINDOW`, failures=[] |
| `source_receipts` | **21 entries**: one Nov monthly and 20 Dec daily; every source ZIP **rehashed against parsed SHA** and every named `.CHECKSUM` also SHA-256 fingerprinted |
| `horizons["24H"].archive_input_bar_count` | **14,400**; zero source period, source-boundary or within-span missing bars |
| `archive_first_open_ms` / `archive_last_closed_open_ms` | **2026-11-01T00:00:00Z** / **2026-12-20T23:55:00Z** |
| `archive_last_closed_close_ms` | **2026-12-20T23:59:59.999Z** (exactly `archive_cutoff_ms - 1`) |
| `metric_window_bar_count` / `metric_window_missing_bars` | **8,641** / **0**, cutoff pinned at Dec21 00:00Z |
| `source_period_diagnostics` | For **each source**: `header_present`, `timestamp_unit=ms`, `zero_volume_bar_count`, `zero_trade_bar_count`, first/last open & last close, duplicate/missing count. **Zero-volume valid candles are counted, not rejected.** |
| Historical excursion | **49** non-overlapping matured 24H (valid) and **16** 72H (`INSUFFICIENT_DATA` at min 20) |
| EWMA | Both horizons keep **`BASELINE_ONLY`**; show input lengths, seed anchors, 4H blocks and actual numeric difference between 50D and exactly 30D input. |

The `.CHECKSUM` SHA-256 hashes in `source_receipts` refer to **checksum-file bytes**, not ZIP digests. Each receipt has the expected official Binance Vision URL, **which is not itself proof of the operator's actual download source/time**. Retain a separate download receipt containing observed URL, HTTP status, UTC download time and bytes/hash, then publish the locally generated JSON's original SHA-256. Do not store source or derived files under the Native-PIT or HAR-RV roots.

### Important EWMA lambda correction

Existing P2 uses `EWMA_LAMBDA_1D=0.94` and **`EWMA_LAMBDA_4H=0.94^(4/24)=0.9897404249`**. Thus for the 119 *extra complete* 4H RV blocks (299 vs 180), `lambda_4h^119 ≈ 0.29311346` (**29.31%**), **not** `0.94^119 ≈ 0.000634` (**0.0634%**). This retention factor does **not** by itself equal the final forecast's measured seed contribution; use `ewma_input_sensitivity` for the actual comparison of the P2 numerical reference on *50D vs exactly 30D*. The report records both annualized-vol percentages, difference in percentage points, relative percentage, 4H lambda and the precise effective input lengths. No changes to P2 seeding are permitted.

### Later display / scope (not part of PR #11)

React/P4 must label every historical metric by its **own** `archive_as_of_ms`, not "current RV". An archive cutoff at **2026-12-21T00:00:00Z** is **2026-12-21 07:00 ICT**; the displayed lag from Native-PIT/request must be calculated dynamically, not hardcoded as 2.3 days. Show `BASELINE_ONLY` and **16/20** for 72H, plus a clear contrast of **within B2 overlap scope (Dec08–20)** versus **Nov01–Dec07 checksum-only outside B2**; the offline PR #11 explicitly has **not** loaded native receipts and cannot label all bars in B2 dates as directly matched.

If 72H matured-window coverage is later a product priority, a **separate** optional October 2026 monthly verified source could extend complete history to 81 days. With P2's UTC anchoring that would mathematically yield **80 non-overlap 24H and 26 non-overlap 72H windows** (subject to real source continuity), clearing min 20 for 72H. **Do not add October to the current 21-file PR #11 pilot.**


### P2 4H phase and unrounded EWMA parity (additional required replay review)

P2 does **not** cut 4H blocks from the first element of an input list. `compute_ewma_reference` walks **backwards from the latest closed bar** in units of 48 five-minute returns, and reverses the resulting blocks. With both inputs ending at `2026-12-20T23:55:00Z`, the final **180** blocks of the full 50D recursion must equal **all 180** blocks of the exact 30D recursion, including each block's anchor and ending timestamp. On this pinned UTC window, anchor open timestamps have `mod 4H = 03:55`, and each block ends at an opening timestamp `03:55/07:55/11:55/15:55/19:55/23:55`. The inclusive close is four minutes 59.999 seconds after the opening timestamp; block-ending **close** aligns to `03:59:59.999` etc.

The audit now records `p2_4h_block_alignment=BACKWARD_FROM_LAST_CLOSED_BAR`, both seed-anchor phases, `shared_trailing_4h_block_count=180`, and `shared_trailing_4h_block_mismatch_count=0`; any disagreement or failure to reproduce P2's formatted outputs is a **hard code correctness failure**, not a data-fit threshold.

The original P2 public metric uses `clean_float(..., digits=4)` for the annualized EWMA volatility percentage. The separate **precision diagnostic** runs exactly the same backward 4H return-squared sums, recursion, lambda, horizon multiplier and variance floor *without quantizing the intermediate or final diagnostic*. It must still match both official P2 outputs **after their four-decimal formatting**. Preserve `full_input_unrounded_ann_vol_pct`, `short_input_unrounded_ann_vol_pct`, `unrounded_difference_percentage_points` and `unrounded_relative_difference_pct` alongside the original P2 formatted numbers. No arbitrary minimum effect size is required for the 50D-vs-30D comparison, and no parameter re-estimation is authorized.

For seed attenuation P2 actually performs **N−1** recursion updates after the first complete 4H block, so `lambda_4h^179` and `lambda_4h^298` are the precise original-initialization retention factors for 180 and 299 blocks, respectively; `lambda_4h^180=0.94^30` and `lambda_4h^300=0.94^50` are convenient calendar approximations, not the exact P2 step counts.

Native-PIT is not read by this CLI. No archive bar may be described as `DIRECT_NATIVE_ARCHIVE_MATCH` merely because it falls inside the B2 dates.


### Exact seed RV values and the 47-return prefix (2026-12-23 refinement)

Read `ewma_input_sensitivity` for each horizon. New scalar fields include
`full_seed_first_block_rv_4h` and `short_seed_first_block_rv_4h`, plus
`full_seed_first_block_end_open_ms` and `short_seed_first_block_end_open_ms`.
These are the **unrounded 4H realized-variance sums of 48 close-to-close
5m squared log returns** that P2 seeds into its recursive variance; they
are **not** annualized volatility percentages or calibrated risks.

At pinned cutoff `2026-12-21T00:00:00Z`:

- Full Nov01–Dec20 input: **14,400 bars, 14,399 available returns**, **299 complete 4H blocks = 14,352 used returns**, **47 unused initial returns**. The source bars from `2026-11-01T00:00:00Z` through `03:50:00Z` precede P2's first *used* anchor open at `03:55:00Z`; its seed block ends at the `07:55:00Z` bar open.
- Exact trailing 30D input: **8,641 bars, 8,640 returns**, **180 blocks = 8,640 used returns**, **zero unused prefix returns**, with seed anchor at `2026-11-20T23:55:00Z` and seed block ending at the `2026-11-21T03:55:00Z` bar open.
- The 47 unused returns are **not missing exchange candles**, a source gap, or an error at the November→December file boundary. The loader still must verify **14,400/14,400** candles with zero gaps.
- Compare the actual unrounded 4H RV values of these two seed blocks and the actual unrounded final annualized-vol references. Their difference is a descriptive observation, not a hard pass/fail economic threshold. Code integrity requires the 180 shared trailing blocks to match exactly and both unrounded diagnostics to round to P2's original 4-decimal outputs.
- Exact retention of the original seed after `N` complete blocks is `lambda_4h^(N-1)`: **~15.7875% for 180 blocks**, **~4.6275% for 299 blocks**. These weights are coefficients on the seed *variance state*, **not** percentages of final annualized-vol output or proof of convergence.

The single-source facts to check in real JSON are `full_total_5m_return_count=14399`, `full_complete_4h_return_count=14352`, `full_unused_initial_5m_return_count=47` and `short_unused_initial_5m_return_count=0`. Use `full_unused_prefix_first_open_ms` / `full_unused_prefix_last_open_ms` to distinguish a natural block remainder from missing archive days. Do not describe these unused 47 returns as 47 rejected/missing candles.
