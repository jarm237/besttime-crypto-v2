# P5-A Windows field verification — operator runbook

> State: \`FIELD_EVIDENCE_NOT_YET_SUPPLIED\` for Draft PR #7.
> This is a **reproducible procedure**, not a claim that the agent remotely ran a Windows Native-PIT collector.
> Keep Native-PIT and HAR-RV forward collectors as they are; no P4/Vite start is required.

## 1. Preconditions and no-write boundary

At \`D:\...\besttime-crypto-v2\` on the Windows host, use PowerShell:

\`\`\`powershell
git switch feat/p5-historical-risk-context
git pull --ff-only origin feat/p5-historical-risk-context
git status --short
git diff origin/main...HEAD -- HAR_RV_FORWARD_EVAL_PROTOCOL_V1.md HAR_RV_FORWARD_EVAL_PROTOCOL_V1_LOCK.yaml pit_research/forward_har.py pit_collector/
\`\`\`

Expected: git diff above is empty; do not discard local untracked evidence. Ensure no source code or runtime mutations are made to HAR-RV, collector, \`manifest.db\`, raw blobs or seals.

**Read-only proof:** \`p5_readiness_cli\` calls \`p2_engine.load_shared_market_snapshot(..., evidence_root=root)\`, then \`native_pit_bars.load_native_pit_bars\`. That calls \`dataset._open_readonly_db\`, which opens SQLite URI \`?mode=ro\`, not \`immutable=1\`. SQLite WAL clients may open/create/use the \`-shm\` sidecar as part of legitimate concurrent read behavior. Never require live \`-wal/-shm\` bytes, sizes or mtimes to be unchanged while the collector is writing.

## 2. Run the A1/A2 diagnostic on real Windows evidence

\`\`\`powershell
$root = "D:\pit_forward_evidence\btc_native_pit_v1"
$env:PYTHONDONTWRITEBYTECODE = "1"
$evidenceDir = Join-Path $env:TEMP "besttime-p5-a-field"
New-Item -Path $evidenceDir -ItemType Directory -Force | Out-Null
$beforeSidecars = Get-ChildItem -LiteralPath $root -Filter "manifest.db*" |
  Select-Object Name, Length, LastWriteTimeUtc

# No report is written inside the Native-PIT evidence root.
& python -B -m pit_research.p5_readiness_cli --pit-root "$root" --horizon 24H |
  Set-Content -Path (Join-Path $evidenceDir "p5_a_native_btc_24h.json") -Encoding utf8
if ($LASTEXITCODE -ne 0) { throw "P5-A CLI failed ($LASTEXITCODE)" }

$result = Get-Content -Raw (Join-Path $evidenceDir "p5_a_native_btc_24h.json") | ConvertFrom-Json
$result | Select-Object as_of_utc, snapshot_digest, data_provenance, freshness_status,
  closed_bars_loaded, missing_bars_within_observed_span, trailing_contiguous_bars
$result.rv_contiguity_diagnostic
$result.ewma_warmup_diagnostic
$result.p2_actual_block_statuses
$result.last_contiguous_run
$result.per_bar_archive_vs_native_origin
$afterSidecars = Get-ChildItem -LiteralPath $root -Filter "manifest.db*" |
  Select-Object Name, Length, LastWriteTimeUtc
$beforeSidecars; $afterSidecars
\`\`\`

The previous snapshot (2026-12-21T11:06:23Z) reported 2,922 closed 5m bars, 896 gaps and 76.53% span coverage. **Do not expect the same numbers today**; the live collector continues to append observations. Inspect:
- \`rv_contiguity_diagnostic.required_bars=289\` for 24H, and compare to \`last_contiguous_run.bar_count\`.
- Distinguish \`TOTAL_BARS_BELOW_HORIZON_MINIMUM\` from \`RECENT_INTERNAL_GAP_BREAKS_TRAILING_WINDOW\`; compare \`freshness_status\` separately.
- \`ewma_warmup_diagnostic.required_bars=8641\` for BTCUSDT USD-M 24H; distinguish total available bars from trailing continuous bars. Counts are **not** proof that P2 marked EWMA/RV \`VALID\`.
- \`per_bar_source_receipts_available=false\`: per-bar classification is **not proven by the P2 snapshot**. Any archive/mixed/unknown source must remain \`UNKNOWN_UNVERIFIED\` at this layer.
- First/last closed timestamps must be strictly earlier than \`as_of_utc\`; \`snapshot_digest\` must be present; no future/incomplete bar accepted.

### Snapshot watermarks and per-stream read timing

**One snapshot object is reused by P5-A and P2, but its construction is not guaranteed to be one SQLite read transaction across all streams.** The kline reader and derivatives reader can open short-lived independent read-only connections. Never infer a common SQL transaction solely from identical \`snapshot_digest\` and \`as_of_utc\`.

- Capture \`as_of_utc\`, \`snapshot_digest\`, \`last_bar_close_utc\` and the last native bar's \`bar_availability_utc\` from the same report. \`p2_actual_block_statuses\` comes from that same snapshot, so a separate P2 fetch is **not** needed and would introduce a second cutoff.
- If a 5-minute candle boundary, the hourly collector capture, or a new derivatives capture happens while the CLI is building the snapshot, inspect the *source-specific* last \`response_received_ms\` watermarks in the **Native-PIT manifest only**, using a short-lived read-only SQLite query. Current P2 output does not expose a verified per-stream capture watermark for every source. Do not invent one by treating a kline close timestamp as a derivatives capture timestamp.
- Repeat the CLI once **away from a 5-minute UTC close and from the collector's scheduled hourly capture slot**; compare as-of, retained bar count, last close, availability and stream freshness. Two runs have different as-of times by design; they need not have equal digests or the same count if the collector genuinely advanced.
- A different derivative watermark from the latest kline does **not** inherently imply corruption. Record each stream's own cadence, latest observed receipt and any source-specific stale flag. Escalate only an impossible causal ordering, a mismatch within a single immutable bundle, or a database/reader error.

### Meaning of \`UNKNOWN_UNVERIFIED\` and rejected bars

\`UNKNOWN_UNVERIFIED\` / \`UNKNOWN_UNVERIFIED_MIXED_PER_BAR\` is a **snapshot-level provenance ceiling**, **not a per-bar population count**. P2's retained \`SharedMarketSnapshot\` intentionally omits rejected capture records and per-bar source receipts. It cannot report reliable counts of malformed, off-grid, pre-close or metadata-invalid raw candles.

- A rejected bar **may** leave an internal gap, lower \`missing_bars_within_observed_span\` coverage or truncate \`last_contiguous_run\`; the gaps are indirect symptoms, **not proof of a specific rejection reason**. Invalid candles before the first retained bar, after the last retained bar, or outside the lookback can leave no visible gap in this diagnostic.
- If an abnormal missing-data pattern or a claimed zero-rejection count arises, inspect \`captures\` source/endpoint/params, actual raw payloads, \`request_started_ms\`, \`response_received_ms\`, \`schema_drift_detected\` and capture-origin fields in a **separate, bounded, read-only Native-PIT audit**. Do not infer \`UNKNOWN_UNVERIFIED=0\` from a normal-looking snapshot.
- Never label the entire capture population \`VALID_NATIVE_PIT\` solely because P5-A displayed \`data_provenance=NATIVE_PIT_OBSERVED\`; that is the provenance of the **retained series**, not a raw-capture error-free attestation.

### Operator run timing, edge timestamps, and clean evidence destination

For the first real field receipt, prefer UTC minute **:02 or :03 within a 5-minute interval**, while also avoiding the actual hourly collector scheduled capture. Record start/end UTC timestamps instead of assuming a 5-minute label guarantees no concurrent writer.

\`\`\`powershell
$root = "D:\pit_forward_evidence\btc_native_pit_v1"
$evidenceDir = Join-Path $env:TEMP "besttime-p5-a-field"
New-Item -ItemType Directory -Path $evidenceDir -Force | Out-Null
$runId = (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ")
$output = Join-Path $evidenceDir "p5_a_$runId.json"
$beforeRoot = @(Get-ChildItem -LiteralPath $root -Force | Select-Object -ExpandProperty Name)
$startUtc = (Get-Date).ToUniversalTime().ToString("o")
& python -B -m pit_research.p5_readiness_cli --pit-root "$root" --horizon 24H |
    Set-Content -LiteralPath $output -Encoding utf8
$cliExit = $LASTEXITCODE
$endUtc = (Get-Date).ToUniversalTime().ToString("o")
if ($cliExit -ne 0) { throw "P5-A CLI failed: $cliExit" }
$result = Get-Content -LiteralPath $output -Raw | ConvertFrom-Json
[pscustomobject]@{
    started_utc = $startUtc
    ended_utc = $endUtc
    report_file_outside_evidence = $output
    as_of_utc = $result.as_of_utc
    first_bar_open_utc = $result.first_bar_open_utc
    last_bar_close_utc = $result.last_bar_close_utc
    freshness_status = $result.freshness_status
    snapshot_digest = $result.snapshot_digest
    missing_bars = $result.missing_bars_within_observed_span
    trailing_run = $result.last_contiguous_run.bar_count
    p2_rv_status = $result.p2_actual_block_statuses.realized_volatility
} | Format-List
$afterRoot = @(Get-ChildItem -LiteralPath $root -Force | Select-Object -ExpandProperty Name)
Compare-Object -ReferenceObject $beforeRoot -DifferenceObject $afterRoot
\`\`\`

The diagnostic JSON is stored only under \`$env:TEMP\`, never the Native-PIT evidence root. A new native capture, WAL/SHM sidecar or raw blob generated by the **collector** during the run is not proof that P5-A wrote it. Investigate unfamiliar names and corroborate with collector logs/capture receipts; do not assume an unchanged top-level inventory proves no writes in nested directories.

- \`first_bar_open_utc\` and \`last_bar_close_utc\` are mandatory edge markers. A rejected candle outside their span (or an older one past lookback) may not contribute to \`missing_bars_within_observed_span\`. A missing most-recent candle may appear through the last-close age and \`freshness_status\` instead.
- Compare P5-A readiness and \`p2_actual_block_statuses\` **within the same JSON report**, not two runs. Use the 2026-12-21 76.53% baseline only as historical context, not a fixed pass threshold.
- Capture the collector's latest per-stream receipt timestamps independently only if investigating inconsistent freshness; do not conflate them with bar close times or claim a single cross-stream SQLite transaction.
- For a clear WAL acceptance receipt, also record a **normal collector cycle after the CLI invocation**; no need to manually trigger another collector job or read HAR-RV outcomes.

## 3. WAL safety and governance verification

Use the existing verified health commands and permitted blinded operational metadata; do not query HAR-RV outcomes.

\`\`\`powershell
# Confirm no accidental runtime daemons were spawned by P5-A.
Get-NetTCPConnection -LocalPort 8765,5173 -State Listen -ErrorAction SilentlyContinue

# Inspect collector's normal next scheduled capture and recent warning/error logs.
# A few minutes without new captures is NOT proof of a lock: the collector is hourly.
# Log collector counts before/after the next naturally scheduled slot; do not force a writer.

git diff --exit-code origin/main...HEAD -- pit_collector/ pit_research/forward_har.py HAR_RV_FORWARD_EVAL_PROTOCOL_V1.md HAR_RV_FORWARD_EVAL_PROTOCOL_V1_LOCK.yaml
\`\`\`

Require: no \`SQLITE_BUSY\` or unexpected collector lock errors; manifest health \`quick_check=ok\` from an independent **read-only** check; no new auxiliary output under the Native-PIT evidence root attributable to the CLI. Capture pre/post file inventory and manifest capture counters as needed, distinguishing the collector's legitimate WAL and blob changes from reader-side writes. Do not hash a live WAL and demand byte-for-byte stability.

## 4. Field receipt and closure

Attach the JSON saved under the user's *temp directory*, the CLI SHA, Windows/Python version, pre/post collector success capture counts and any warnings to PR #7. Redact absolute machine paths if publishing outside a private repository. Verify A1/A2 against actual counts and source labels.

Only after an actual local result supports all gates may the operator change:
\`P5_A_FIELD=NOT_VERIFIED\` → \`P5_A_FIELD=PASS\`.

GitHub offline CI PASS alone does not authorize changing this status or merging PR #7. Keep P5-B in a separate PR.
