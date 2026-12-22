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
