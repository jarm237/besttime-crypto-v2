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
