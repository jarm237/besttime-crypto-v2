# P5-B1 — Real Binance ZIP field pilot (Windows, read-only)

State: NOT_EXECUTED_ON_REAL_ARCHIVES. Synthetic tests cannot establish upstream download authenticity or Native-PIT agreement. This operator procedure produces separate output outside every evidence root.

Official source: https://github.com/binance/binance-public-data — daily klines, monthly klines and paired checksum files, with new daily data normally available the following day and monthly data in the next month. The exact required feed is BTCUSDT, Binance USD-M perpetual *trade* klines, 5m, NOT Spot or mark/index prices.

## 1. Source download to isolated folder

The commands below run on the operator's Windows host with Internet access. Never target D:\pit_forward_evidence\btc_native_pit_v1 or its children.

    $archiveRoot = Join-Path $env:TEMP "besttime-p5-b1-archives"
    $reportRoot = Join-Path $env:TEMP "besttime-p5-b1-reports"
    $nativeRoot = "D:\pit_forward_evidence\btc_native_pit_v1"
    New-Item -ItemType Directory -Force -Path (Join-Path $archiveRoot "monthly") | Out-Null
    New-Item -ItemType Directory -Force -Path (Join-Path $archiveRoot "daily") | Out-Null
    New-Item -ItemType Directory -Force -Path $reportRoot | Out-Null
    $base = "https://data.binance.vision/data/futures/um"
    $files = @(
      @{ kind = "monthly"; name = "BTCUSDT-5m-2026-11.zip" },
      @{ kind = "daily"; name = "BTCUSDT-5m-2026-12-01.zip" }
    )
    $receipts = @()
    foreach ($item in $files) {
      $url = "$base/$($item.kind)/klines/BTCUSDT/5m/$($item.name)"
      $out = Join-Path (Join-Path $archiveRoot $item.kind) $item.name
      Invoke-WebRequest -Uri $url -OutFile $out -ErrorAction Stop
      Invoke-WebRequest -Uri "$url.CHECKSUM" -OutFile "$out.CHECKSUM" -ErrorAction Stop
      $receipts += [pscustomobject]@{
        url = $url
        checksum_url = "$url.CHECKSUM"
        retrieved_at_utc = (Get-Date).ToUniversalTime().ToString("o")
        file = $item.name
        zip_sha256 = (Get-FileHash -Algorithm SHA256 $out).Hash.ToLowerInvariant()
        checksum_file_sha256 = (Get-FileHash -Algorithm SHA256 "$out.CHECKSUM").Hash.ToLowerInvariant()
      }
    }
    $receipts | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $reportRoot "download_receipts.json") -Encoding utf8

If November monthly is confirmed unavailable, the daily-only fallback is to download BTCUSDT-5m-2026-11-30.zip and BTCUSDT-5m-2026-12-01.zip from the same official /futures/um/daily/klines/BTCUSDT/5m/ directory. Never treat a transient network error as proof an archive does not exist. Keep source URL and checksum receipts for both files. The parser accepts either two daily files or one completed monthly plus the next daily period.

## 2. Inspect local ZIPs and checksum without writing to Native-PIT

After syncing Draft PR #8 onto Windows, choose one of these command forms:

Monthly → daily:

    $env:PYTHONDONTWRITEBYTECODE = "1"
    $startUtc = (Get-Date).ToUniversalTime().ToString("o")
    & python -B -m pit_research.p5_archive_pilot_cli --archive-root "$archiveRoot" --native-pit-root "$nativeRoot" --venue binance_um --monthly 2026-11 --daily 2026-12-01 |
      Set-Content -LiteralPath (Join-Path $reportRoot "b1_monthly_daily.json") -Encoding utf8
    if ($LASTEXITCODE -ne 0) { throw "B1 archive QA failed" }
    $endUtc = (Get-Date).ToUniversalTime().ToString("o")
    Write-Host "start=$startUtc end=$endUtc"

Daily → daily fallback:

    & python -B -m pit_research.p5_archive_pilot_cli --archive-root "$archiveRoot" --native-pit-root "$nativeRoot" --venue binance_um --daily 2026-11-30 --daily 2026-12-01 |
      Set-Content -LiteralPath (Join-Path $reportRoot "b1_daily_daily.json") -Encoding utf8
    if ($LASTEXITCODE -ne 0) { throw "B1 archive QA failed" }

The pilot labels each ZIP as locally checksum-matched but source URL receipt NOT yet independently verified. It also exposes start/end UTC, monthly/daily source period, checksum, rows, missing 5m intervals, original ms/us timestamp unit and boundary gaps. No file is copied or written to Native-PIT or HAR-RV; JSON is in a separate report directory.

## 3. Conditions for a truthful B1 field verdict

- Native-PIT stream is binance_um/USD-M perpetual BTCUSDT 5m **trade-price klines**; archive must use the corresponding official futures/um klines path. Never substitute Spot, mark/index or premium series.
- Companion .CHECKSUM includes the exact named ZIP and matching SHA-256, with whitespace, tabs or CRLF tolerated. Checksum match alone cannot authenticate the original HTTPS source; retain URL, retrieval UTC, original checksum bytes/hash, and distinguish downloaded files from fixture-generated checksums.
- Empty-trade/zero-volume bars are allowed when OHLC remains finite, positive and structurally valid.
- For 2026-11-30 23:55Z → 2026-12-01 00:00Z, inspect whether both closed 5m bars exist. Audit must report a gap rather than fill one. For any cutoff, close_time_ms >= as_of_ms means the bar was not closed.
- Do not auto-enable historical P2 RV/EWMA, Native-PIT first-seen, prospective OOS or exchange execution.

Verdicts: source inaccessible = B1_REAL_ARCHIVE_BLOCKED_SOURCE_UNAVAILABLE; official bytes + checksum accessible but parser mismatch = B1_REAL_ARCHIVE_FAIL_SCHEMA_OR_DATA (keep bytes and receipt); successful audit = B1_REAL_ARCHIVE_PILOT_PASS_TESTED_FILES_ONLY. B1 is not globally complete and B2 native/archive OHLCV overlap has not been run.

## 4. B2 is separate

B2 still requires independent verified raw Native-PIT OHLCV receipts, exact timestamp overlap, trade-feed identity, bps/volume error distributions and source-boundary return diagnostics. A passing archive-only sequence is NOT source equivalence or a signal to enable live trading.
