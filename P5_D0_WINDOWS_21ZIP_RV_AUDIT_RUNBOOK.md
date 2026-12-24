# P5-D0 — Windows read-only 21-ZIP field precheck runbook

**State:** research-only CLI and synthetic tests exist; **real 21-ZIP field precheck has not run**. Even a real archive PASS must remain **BLOCKED_NATIVE_PIT_FIELD_PARITY** until independent Native-PIT evidence. This runbook supports Windows PowerShell 5.1 and PowerShell 7+.

## A. Preflight: exact branch HEAD and preserved workspace

Inventory the previously observed five untracked files first. Never use destructive cleanup or stage the workspace. Stop if there are any modified tracked files or staged changes.

~~~powershell
$ErrorActionPreference = 'Stop'
cd D:\Workspaces\besttime-crypto-v2

git status --short
git ls-files --others --exclude-standard
git diff --quiet
if ($LASTEXITCODE -ne 0) { throw "Tracked changes present, stop" }
git diff --cached --quiet
if ($LASTEXITCODE -ne 0) { throw "Staged changes present, stop" }

$branch = 'research/p5-d0-rv-percentile-contract'
git fetch origin "+refs/heads/research/p5-d0-rv-percentile-contract:refs/remotes/origin/research/p5-d0-rv-percentile-contract"
if ($LASTEXITCODE -ne 0) { throw "Fetch failed" }

git show-ref --verify --quiet "refs/heads/$branch"
if ($LASTEXITCODE -eq 0) {
    git switch $branch
} else {
    git switch --track "origin/$branch"
}
if ($LASTEXITCODE -ne 0) { throw "Switch blocked: preserve workspace" }

git merge --ff-only "origin/$branch"
if ($LASTEXITCODE -ne 0) { throw "Fast-forward failed: stop, do NOT reset" }

$headSha = (git rev-parse HEAD).Trim()
$remoteSha = (git rev-parse "refs/remotes/origin/$branch").Trim()
if ($headSha -ne $remoteSha) { throw "HEAD != fetched origin branch" }

$gitStatus = @(git status --short)
$scriptBlobId = (git rev-parse 'HEAD:pit_research/p5_d0_rv_phase_audit.py').Trim()
"CURRENT_HEAD=$headSha"
"CURRENT_REMOTE_HEAD=$remoteSha"
"SCRIPT_GIT_BLOB_ID=$scriptBlobId"
git status --short
~~~

The originally tested tooling HEAD was 34c3eced, **not a permanent checkout target**. Later documentation/runbook edits advance this same research branch. Always match the full current local SHA to the fetched remote branch and PR #13 head. If a switch conflicts with untracked files, stop and resolve without deleting or overwriting them. A Git blob object ID is not the same as a SHA256 of a Windows working-tree file.

## B. Controlled, read-only Windows archive precheck

Replace only the archive path placeholder. Confirm that both the output directory and the operator report files are outside the pinned source, Native-PIT and HAR-RV directories. No archive refresh, download or write is authorized.

The CLI prints one JSON object on stdout and errors on stderr. Windows PowerShell 5.1 can encode the greater-than redirection operator output as UTF-16 LE with BOM. Therefore **capture stdout in memory, write UTF-8 without BOM explicitly, and validate the saved file**. Do not merge stderr into stdout.

~~~powershell
$archiveRoot = '<EXISTING_PINNED_21_ZIP_ARCHIVE_ROOT>'
$reportDir = Join-Path $env:TEMP 'besttime-p5-d0-reports'
New-Item -ItemType Directory -Force -Path $reportDir | Out-Null
if (-not (Test-Path -LiteralPath $archiveRoot -PathType Container)) {
    throw "Archive root does not exist; no automatic download"
}
$runId = Get-Date -Format 'yyyyMMdd_HHmmss'
$receipt = Join-Path $reportDir "p5_d0_21zip_rv_phase_audit_$runId.json"
$sidecar = Join-Path $reportDir "p5_d0_21zip_rv_phase_audit_$runId.meta.json"
if (Test-Path -LiteralPath $receipt) { throw "Receipt exists, refuse overwrite" }

if (Test-Path -LiteralPath '.\.venv\Scripts\python.exe') {
    $pythonExe = (Resolve-Path '.\.venv\Scripts\python.exe').Path
} else {
    $pythonExe = (Get-Command python -ErrorAction Stop).Source
}
$pythonResolved = (& $pythonExe -B -X utf8 -c "import sys; print(sys.executable)").Trim()
$pythonVersion = (& $pythonExe --version | Out-String).Trim()
"PYTHON=$pythonResolved"
"PYTHON_VERSION=$pythonVersion"

$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[Console]::OutputEncoding = $utf8NoBom

$raw = & $pythonExe -B -X utf8 -m pit_research.p5_d0_rv_phase_audit --archive-root "$archiveRoot"
$auditExitCode = $LASTEXITCODE
"FIELD_AUDIT_EXIT_CODE=$auditExitCode"
if ([string]::IsNullOrWhiteSpace(($raw -join [Environment]::NewLine))) {
    throw "Auditor produced no JSON stdout; review visible stderr (exit $auditExitCode)"
}

$jsonText = ($raw -join [Environment]::NewLine) + [Environment]::NewLine
[System.IO.File]::WriteAllText($receipt, $jsonText, $utf8NoBom)

# Validate UTF-8 JSON independently from PowerShell decoding.
& $pythonExe -B -X utf8 -c "import json,pathlib,sys; json.loads(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8')); print('JSON_UTF8_OK')" "$receipt"
$jsonParseExitCode = $LASTEXITCODE
if ($jsonParseExitCode -ne 0) { throw "Receipt is not valid UTF-8 JSON" }

$bytes = [System.IO.File]::ReadAllBytes($receipt)
if ($bytes.Length -ge 3 -and $bytes[0] -eq 239 -and $bytes[1] -eq 187 -and $bytes[2] -eq 191) {
    throw "Unexpected UTF-8 BOM"
}
if ($bytes.Length -ge 2 -and $bytes[0] -eq 255 -and $bytes[1] -eq 254) {
    throw "Unexpected UTF-16 LE BOM"
}

$receiptSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $receipt).Hash
$scriptPath = 'pit_research\p5_d0_rv_phase_audit.py'
$scriptSha256 = (Get-FileHash -Algorithm SHA256 -LiteralPath $scriptPath).Hash
$coreAutocrlf = (git config --get core.autocrlf | Out-String).Trim()

$meta = [ordered]@{
    audit_exit_code = $auditExitCode
    receipt_path = $receipt
    receipt_sha256 = $receiptSha256
    script_worktree_sha256 = $scriptSha256
    script_git_blob_id = $scriptBlobId
    git_head = $headSha
    origin_research_head = $remoteSha
    git_core_autocrlf = $coreAutocrlf
    git_status_short = $gitStatus
    python_executable = $pythonResolved
    python_version = $pythonVersion
    powershell_version = $PSVersionTable.PSVersion.ToString()
    generated_at_utc = [datetime]::UtcNow.ToString('o')
}
[System.IO.File]::WriteAllText(
    $sidecar, ($meta | ConvertTo-Json -Depth 5), $utf8NoBom
)
"RECEIPT_SHA256=$receiptSha256"
"SCRIPT_WORKTREE_SHA256=$scriptSha256"
"SIDECAR=$sidecar"

$report = Get-Content -LiteralPath $receipt -Raw -Encoding UTF8 | ConvertFrom-Json
$report | Select-Object archive_precheck, overall_d0_compatibility, reason_code
if ($auditExitCode -ne 0) {
    Write-Warning "Archive precheck failed (exit $auditExitCode). Preserve FAIL receipt and stderr."
}
~~~

Save the audit exit code **immediately after running the audit CLI**, because subsequent Python validation calls change LASTEXITCODE. Use a unique output file for each execution, and keep the JSON bytes plus SHA256 together with the separate metadata sidecar. When comparing the script against a Linux CI copy, Windows CRLF transformations can change its working-tree SHA256; compare the full Git HEAD, Git blob ID and working-tree status before assuming code drift.

## C. Read the resulting evidence in this order

1. **Source:** sidecar audit_exit_code; archive_scope.bar_count = 14400; archive_scope.return_count = 14399; exactly 21 authenticated period receipts (each ZIP and companion CHECKSUM), no duplicates, incorrect ordering, timestamp gaps, invalid OHLCV or close_time mismatches; archive_scope.zero_volume_bar_count reported rather than discarded. The CLI does not emit a literal MISSING_SOURCE_BARS=0 success field; these conditions are asserted during parsing and in the verified input counts.
2. **Coverage:** phase_reference.phase_count = 288, min_effective_n = max_effective_n = 49, all_288_exact_49 = true; numeric_parity.windows_compared = 14112.
3. **Numeric parity:** risk_geometry_kernel_mismatches = 0, q_direct_vs_p2_mismatches = 0, direct_bisect_oracle_mismatches = 0, p2_utc_phase0_parity = true. Compare max_abs_prefix_diff, max_rel_prefix_diff, max_abs_fsum_diff, rank_probe_count and prefix_rank_disagreements. Any positive prefix_rank_disagreements disqualifies prefix optimization regardless of the tiny float64 error.
4. **Phase sensitivity:** separately compare the 49-window full_p50_raw/full_p90_raw results, 47-window core_j1_47 control, and midnight_j0_46 alternative for phase 0. Report the p287-to-p0 and p0-to-p1 seam effects separately; the 47-core analytical controls are not production references and cannot lower required n=49.

Report elapsed_ms.archive_verified_load_and_receipt and elapsed_ms.phase_direct_and_diagnostic separately. These are operator precheck timings, not a new API p95 or startup acceptance threshold.

## D. Governance and next gate

**Do not promote exit=0 to full D0 PASS.** Even if archive_precheck=PASS, the CLI must report overall_d0_compatibility=BLOCKED_NATIVE_PIT_FIELD_PARITY until Native-PIT source/capture/first-seen, 289 close parity, freshness, and global cutoff are independently field-audited. No archived price may be substituted for a missing Native-PIT anchor. Never infer online PIT provenance from checksum validation.

Preserve P5-C2 closeout and owner acceptance of its measured latency overhead. This D0 research PR changes no P2/P3 operational fields, P4 API, React, Native collector, HAR-RV outcomes, 72H sample verdict or live trading. No D1 authorization or PR #13 merge from synthetic-only CI.
