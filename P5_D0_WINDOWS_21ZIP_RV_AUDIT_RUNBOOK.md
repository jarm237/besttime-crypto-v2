# P5-D0 — Windows read-only 21-ZIP field precheck runbook

**Current state:** audit CLI & synthetic tests staged on research branch. **Real archive field precheck NOT RUN**. This is archive-only evidence; it does not validate Native-PIT first-seen parity or authorize D1.

## Preflight — preserve operator workspace

Run in PowerShell from the operator Windows machine:

~~~powershell
cd D:\Workspaces\besttime-crypto-v2
git status --short
git ls-files --others --exclude-standard
git fetch origin main research/p5-d0-rv-percentile-contract
git switch research/p5-d0-rv-percentile-contract
git rev-parse HEAD
~~~

If checkout conflicts with the previously inventoried five untracked files or any operator change, **stop without deleting/resetting**. The branch is for read-only research code and docs, not an excuse to alter Native-PIT or HAR-RV roots.

## Run against already present verified source (no download)

~~~powershell
# Supply the real operator-owned archive directory containing monthly/ and daily/.
$archiveRoot = '<EXISTING_PINNED_21_ZIP_ARCHIVE_ROOT>'
$reportDir = Join-Path $env:TEMP 'besttime-p5-d0-reports'
New-Item -ItemType Directory -Force -Path $reportDir | Out-Null
$reportPath = Join-Path $reportDir 'p5_d0_21zip_rv_phase_audit.json'

# Confirm $reportDir is OUTSIDE archive, Native-PIT and HAR-RV roots.
python -B -m pit_research.p5_d0_rv_phase_audit --archive-root "$archiveRoot" > "$reportPath"
$exitCode = $LASTEXITCODE
"FIELD_AUDIT_EXIT_CODE=$exitCode"
Get-FileHash -Algorithm SHA256 "$reportPath"
Get-FileHash -Algorithm SHA256 'pit_research\p5_d0_rv_phase_audit.py'
git rev-parse HEAD
Get-Content -Raw "$reportPath" | ConvertFrom-Json |
  Select-Object archive_precheck, overall_d0_compatibility, reason_code
~~~

Only execute with a real, already existing checksum-verified archive source. No changes to source files are permitted. Review Windows process/filesystem permissions; if report directory overlaps protected roots, stop. The script performs checksum-first reads, repeats source digest receipt verification, computes 14,112 raw window RVs (288 phases × 49 windows), compares direct P2-style loops and \`risk_geometry\` against prefix/fSum diagnostics, tests full ECDF ties and ±1 ULP, and reports all per-phase descriptive distribution summaries.

**Do not treat \`exit_code=0\` as a full D0 PASS.** Even with \`archive_precheck=PASS\`, the script explicitly returns \`overall_d0_compatibility=BLOCKED_NATIVE_PIT_FIELD_PARITY\`: Native-PIT capture source, first-seen, freshness, 289-close availability and global-cutoff checks require **separate controlled Windows evidence**.

## Review receipt without retroactive rules

- Confirm SHA256 and archive-period receipt identities (21 ZIP + CHECKSUM), 14,400 closes, zero gaps/duplicates/non-finite values, report zero-volume candles rather than dropping them.
- Confirm \`phase_reference.all_288_exact_49=true\`, all 288 phase rows, \`numeric_parity.windows_compared=14112\`, \`risk_geometry_kernel_mismatches=0\`, \`q_direct_vs_p2_mismatches=0\`, \`direct_bisect_oracle_mismatches=0\`, and \`p2_utc_phase0_parity=true\`.
- \`prefix_rank_disagreements>0\` means **prefix optimization disqualified**; direct P2-compatible accumulation may still be viable, subject to separate D0 parity review. The script does not require prefix sums to be used in D1.
- Review \`phase_reference.phase_rows\` p0 dual 47-cohort diagnostics: \`core_j1_47\` relates to preceding p287, \`midnight_j0_46\` relates to following p1. These 47-window controls are analytical only and **cannot replace n=49**.
- Report \`elapsed_ms.archive_verified_load_and_receipt\` separately from \`elapsed_ms.phase_direct_and_diagnostic\`. They are *field precheck costs*, not API startup/p95 measurements.
- Preserve the P5-C2 closeout, receipt references and performance acceptance. D0 does not change 72H, P2/P3 outputs, React, Native-PIT, HAR-RV outcomes or LIVE_TRADING.

## Next gate

After this operator report exists, independently audit the Native-PIT raw source/capture and boundary rules with code and a controlled read-only field receipt. Record \`P5_D0_COMPATIBILITY_AUDIT=PASS|FAIL|BLOCKED\` only after *both* archive and Native-PIT evidence are inspected. Select C or B by the pre-locked method; do not create D1 API or UI code before D0 PASS. Do not merge the audit branch merely because synthetic CI is green.
