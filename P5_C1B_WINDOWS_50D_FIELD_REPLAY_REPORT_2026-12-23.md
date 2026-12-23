# P5-C1-B — Windows 50-Day Actual Archive Field Replay (operator-reported)

> **Evidence date:** 2026-12-23 ICT (operator report supplied 2026-12-24 ICT).  
> **Canonical source code:** `feat/p5-c1b-verified-historical-statistics@405c3294f8ff34d500366b12948bc7dc24e9d635`.  
> **Scope-limited verdict:** `C1B_REAL_50D_ARCHIVE_FIELD=PASS_TESTED_WINDOW` **based on the operator's pinned Windows field transcript**.  
> **Evidence quality:** `OPERATOR_REPORTED_PINNED_FIELD_RESULT`; original JSON/ZIP/.CHECKSUM bytes are located on Windows and **have not been independently opened or rehashed by the GitHub reviewer**. This is not a native-first-seen PIT certification, a P2/P4 readiness promotion or trading approval.

## 1. Exact program identity and source gates

| Check | Reported result | Reviewer interpretation |
|---|---|---|
| HEAD | `405c3294f8ff34d500366b12948bc7dc24e9d635` | Matches pinned code after PR #11 CI success [#51313181168](https://github.com/jarm237/besttime-crypto-v2/actions/runs/51313181168). |
| Working tree | Tracked files clean; **5 local untracked files disclosed** | Do **not** describe the entire worktree as clean. Names, potential import shadowing and contents of those five files were not supplied. |
| Source preflight | 21/21 ZIP and 21/21 named `.CHECKSUM`, 0 missing | 15 source pairs reused from P5-B1/B2; six pairs daily Dec02..07 newly acquired; ZIPs and checksums reported SHA-matched. |
| CLI | `python -B -m pit_research.p5_c1_archive_stats_cli` exit **0** | One *subsequent secondary extraction command* reportedly failed (exit 1), then a rerun extracted metrics; this is distinct from the successful CLI replay. |
| Cutoff | `2026-12-21T00:00:00Z` | Input BTCUSDT USD-M Futures trade-price 5m, Nov monthly + Dec01..20 dailies. |
| `pinned_field_gate.verdict` | `PASS_PINNED_50D_SOURCE_WINDOW`, `failures=[]` | Source-window calculation gate passed **in operator transcript**. |
| Native/HAR-RV integrity | Both `quick_check=ok`; `native_pit_access=NONE`; `har_rv_outcomes_access=NONE`; `live_trading=DISABLED` | Operator-reported safeguards; no input into Native-PIT/P4; no HAR-RV outcome read or live orders. |

**Original generated JSON (Windows-only):** `%TEMP%\besttime-p5-c1b-reports\p5_c1b_20261220.json`.  
**Operator-reported original-file SHA-256:** `c32ed53cca4caf3331f9fa9217a8ce0fb18dc8dc5fe3758b0f8170eca6f2bf79`.  
**Reproducibility boundary:** This SHA-256 is a durable locator/claim from the operator transcript, **not** a reviewer-calculated hash of the source JSON. The same limitation applies to 21 hashes below. There is no raw JSON in the PR and no reason to invent a sandbox path or claim GitHub contains it.

## 2. Pinned 50D source and UTC boundary

- Period: `2026-11-01T00:00:00Z` to final 5m bar opening `2026-12-20T23:55:00Z`; last inclusive close `2026-12-20T23:59:59.999Z`.
- `expected_5m_bar_count=14400`, `expected_30d_ewma_bars=8641`, `expected_archive_zip_count=21`, `failures=[]`.
- November monthly to **December 1 daily** and all subsequent daily boundaries are reported covered with no source-window gap. No internal Native-PIT gap (including the 908 B2 archive-only timestamps) is retrospectively reclassified as a native capture.
- `pinned_field_gate.native_overlap_first_seen_validation=NOT_PERFORMED`. This is **archive-only retrospective statistical source validation**, not an archived-to-live PIT restoration.
- The operator excerpt does **not** supply all 21 `source_period_diagnostics` rows for header flags, timestamp units, or per-period zero-volume/zero-trade counts. The verified parser's execution is supported by the exit-zero field gate, but these per-file diagnostics cannot be independently inspected from this pasted excerpt.

## 3. P2 30D vs 50D EWMA — real field metrics

Both `24H` and `72H` EWMA sensitivity blocks were reported equal, as expected because annualized 4H variance scaling is horizon-independent under the P2 formula.

| Exact real-field observation | 50D input | 30D input |
|---|---:|---:|
| 5m bars | 14,400 | 8,641 |
| 5m returns | 14,399 | 8,640 |
| Complete 4H blocks | 299 | 180 |
| Unused initial returns | 47 | 0 |
| First seed open (UTC) | Nov01 03:55 | Nov20 23:55 |
| First seed-block end open (UTC) | Nov01 07:55 | Nov21 03:55 |
| Unrounded first-seed 4H RV (sum of 48 squared 5m log returns) | `9.021097128877306e-06` | `0.0006673956483431877` |
| P2 annualized volatility percentage (4 decimal places) | **79.2202%** | **90.6916%** |
| Unrounded annualized volatility percentage | **79.22023876310014%** | **90.6915747922682%** |
| Original seed-state retention at final step | 4.6275387% (`lambda_4h^298`) | 15.7875340% (`lambda_4h^179`) |

- `unrounded_difference_percentage_points=-11.471336029168057` (**50D − 30D**); `unrounded_relative_difference_pct=-12.648733970540814`.
- `lambda_4h=0.9897404249173424`; `extra_complete_4h_blocks=119`; `lambda_extra_block_retention=0.29311346068913874`.
- `shared_trailing_4h_block_count=180`; `shared_trailing_4h_block_mismatch_count=0`; `shared_trailing_4h_blocks_exactly_aligned=true`; `precision_diagnostic_parity=MATCHES_P2_ROUNDED_4DP`.
- These two output percentages measure historical retrospective seed sensitivity, **not** an estimated trading edge or calibrated forecast. Keep P2 status **`BASELINE_ONLY`**. The seed difference is expressed in nonannualized 4H realized **variance**, while displayed percentages are annualized **standard deviation**; do not interpret 15.63% variance attenuation as 15.63% annualized-volatility delta.
- P2 alignment works backward from the last closed bar, so the 47 leading unused returns are a natural 48-return partition remainder, **not** missing Binance source candles.

## 4. Historical Excursion maturity gate

| Horizon | Status | Strictly matured independent windows | Other reported diagnostics |
|---|---|---:|---|
| 24H | `VALID` *retrospective only* | **49** | `observation_count=294`; `skipped_incomplete_windows=0`; `window_coverage_ratio=1.0`; archive-only provenance. |
| 72H | `INSUFFICIENT_DATA` | **16/20** | `observation_count=282`; `skipped_incomplete_windows=0`; keep P2 abstention. |

No sliding/overlapping replacement or lowering of the 20-window minimum. Neither retrospective status changes Native-PIT-only RV/EWMA/excursion block eligibility.

## 5. Operator-recorded 21 source file fingerprints

**Columns:** archive period; ZIP size; SHA-256 of ZIP rehashed against its named checksum; SHA-256 of companion `.CHECKSUM` **file bytes** (different from the ZIP hash). These 21 rows are **copied from the operator's field transcript**, not independently downloaded or hashed by the reviewer.

| Period | ZIP bytes | ZIP SHA-256 | .CHECKSUM-file SHA-256 |
|---|---:|---|---|
| 2026-11 | 394,401 B | `31f7e716ad098363e4ee8a16a62925e5832cc97d9e856a59149b79d96fccfca8` | `c9d78a421f70db17a2eb8b93db762e13acf2a8842c7b54bd7cff2d229e45b404` |
| 2026-12-01 | 13,957 B | `8d4e6a7707198f01e2a49e01a3dab018f0f642170204350b44260a1d53239231` | `c1426e9cbc2022510c71283556696c86a792cd5511818b10f268b08d33f1b6a4` |
| 2026-12-02 | 13,859 B | `a4caefe0f76cd39812a32502fa2233fb6d2f033f59902bee2abc2123428872a7` | `e14461ed7b6aa7186370f6d8366f5134ce527ec3d42df6ab129e45ff23d9160e` |
| 2026-12-03 | 14,652 B | `de3c7c269a509d7d730dd426b425e40fcb3886e6bd8a6942a2850cc949acd9dd` | `7f3be2b8b3a0b459e89b8c4feaecf1b25d4abc8ac5a53728bd93009edef2585e` |
| 2026-12-04 | 14,715 B | `61399338db704d7f71e9f4cde9713559383e8e365e37a9402621043f809555bc` | `a0819e8adee034b5d1f0056dd6b30aff07e0754adaf6f75f149c5da2ae77cb8f` |
| 2026-12-05 | 14,710 B | `a8cc3d655a4d7905a991398d5e9519c53094651b13c1a179a9397a05f4edff3b` | `d313cf41e664c7b7926eec04e68d009c5ef196dc98ee11a65a5d9bdf74b45f1a` |
| 2026-12-06 | 14,331 B | `4e0ae264c5ef93d806953807ddf8a6f365765f1f3c415eaeeab5532a12d7bc6e` | `e0ebddb5a01a4b5bafb9892cf869435d6cd7b17b46826b8008482d6ac7868b2f` |
| 2026-12-07 | 14,352 B | `046409721e6769b4edd103c3c7bb080adfc09a124be3de4a24d5ddbad34b9135` | `d7fe67fc87e8bb822285bf557267a9f1b8603b39a4e4eae02d448b0c4eb1a2e6` |
| 2026-12-08 | 14,159 B | `4a8413fee689b761a5964ff33ce440cd680deb25f754198ec2af79e78a503e8f` | `95632cb194ca0f9741f8bcd77c7b918e19292560fe0d60dcf228aa5fd8c67e0f` |
| 2026-12-09 | 14,318 B | `3d4c5a9464a04b4496b516972b237ba5987c3a740219dfd0d3805691a847686b` | `a69785bcbd6996f9d6ed096980c2741a9c3b920268848b29f54bfba6fad6f1df` |
| 2026-12-10 | 14,138 B | `bcec489100ac98f2811665ddc4d1521b753a1c767899288a4f32b06060ed4d70` | `38023ce11a466cb53969152e22aa3291d9041f7eed8e4682c96b9028e6966430` |
| 2026-12-11 | 13,921 B | `a23f2caa812d7b1d935fa26b808f78b27eca710d6a8c584042e36659c4c2171a` | `4f8c9925f5de7f2e8ec0a545e7bc35956f2e2716936d9cb90674ed33aaca5533` |
| 2026-12-12 | 13,615 B | `383ebf5b58d88eafaffea019dbbe34f114c1fe79a8f608e25c6f30f0f4705da3` | `5829b09b49a4c8ee8ece22825f6532f2d71165aba68c5e5356e79a7f1a7955f7` |
| 2026-12-13 | 13,656 B | `92f4e81ad2fc5078f01cda64f26240629a82773540a274a164bef55efceedf89` | `148532a74f6ecfa0b0dccc11fa73b021c959c1f27488055635c1a845541d1345` |
| 2026-12-14 | 13,941 B | `7d2e3c2a83d5454b5b8e1ed53d9a20cac705ec085db4296eaa7522b16fddb779` | `7d241d6eec6e19274175ccb83e20c8f57266167dbe9f8c2800e4d41c9fa2cdfe` |
| 2026-12-15 | 14,280 B | `d03f41f22594449e4b99eeb8395b724a48d09242f89ba90df12afa2c39a5aff0` | `b99f62e23549b78d5083fc4885de8bd72d1efadbc42e909579be9bff82acfa98` |
| 2026-12-16 | 14,232 B | `975717be3033be69cdb61d226fb386a65da965eb028c4b9d0cef01dbb02bbfc9` | `c0fad7fcfe657d145db66db34ffca6459844023d324eadadbb0c151269873da5` |
| 2026-12-17 | 14,100 B | `c39f7480c5d1246bf51a44ac56a482a0651c46c3add830ecd89accf0029ef138` | `c2e50014c0f1cec3c955c8f22412d4b964ce24f93913a321d33ea41f0db42da9` |
| 2026-12-18 | 14,138 B | `bfccb53f1104cf807b27b966d61dcea88b172873f7d78e2da21e94cab96970ab` | `0024d9666955122bb9b556c2a1bf91864462a7b65a5a0ceb411a448f2ed1e946` |
| 2026-12-19 | 13,782 B | `805cb68252ff23c4afb0877bc77c332016adb852f7b442e5b84aab5a7c7fd2b5` | `ac334e4d6e1cafe1e11eba4cd12bc11684fd47fbf8d2ae7ff5edf6281c5113a9` |
| 2026-12-20 | 13,720 B | `2d54edea3a75253ff43c281acb00cd5854471b7bee9562033f309d545de5bb7a` | `07c4d00a9886de0e29374d744c78ee03a33f3e5d974be6063c0f5fbe077a1277` |

**Actual-download source lineage:** The operator reused Nov monthly + Dec01 (P5-B1) and Dec08..20 (P5-B2) source originals; Dec02..07 was reportedly downloaded from `data.binance.vision` into an independent Windows staging root. The new six-day operator receipt is `%TEMP%\besttime-p5-c1b-reports\download_receipts_dec02_07.json` (local-only); earlier B1/B2 downloads have their separate previous receipts. `source_receipts[].official_download_url_expected` from the CLI is an **expected URL template**, not independent proof of the actual URL, HTTP status or download timestamp. The original local receipt JSON was **not provided** for independent inspection.

## 6. Release decision and safety boundaries

**Reviewer assessment of supplied transcript:** The pinned 21-source retrospective **data coverage, P2 parity, historical Excursion abstention and source SHA declaration** satisfy the scoped `PASS_TESTED_WINDOW` *operator-reported* field criteria. The local-byte/source acquisition verification limits remain disclosed. This is **not** a blanket `PASS`, Native-PIT proof, economic effectiveness claim, or authorization for P4/React activation.

- `C1B_REAL_50D_ARCHIVE_FIELD=PASS_TESTED_WINDOW` **(operator-reported; original bytes not independently verified here)**.
- `C1B_EVIDENCE_LEVEL=OPERATOR_REPORTED_ORIGINAL_JSON_SHA_AND_SOURCE_RECEIPTS`.
- `P5_C1B_CODE_VERIFICATION=CI_PASS` on replay HEAD `405c3294f8ff34d500366b12948bc7dc24e9d635`.
- `NATIVE_PIT_FIRST_SEEN_FOR_ARCHIVE=NOT_ESTABLISHED`.
- `HAR_RV_OUTCOMES_ACCESS=NONE`; `LIVE_TRADING=DISABLED`; `P2_P4_INTEGRATION=NOT_AUTHORIZED`.
- **Unresolved local inspection notes:** 5 untracked Windows files not enumerated and no original binary/JSON provided; do not represent the entire Windows worktree or on-disk JSON SHA as independently verified.
- **Merge policy:** any subsequent PR #11 commit must change only this Markdown report (or another explicitly scoped Markdown release note), not the previously replayed Python/CI/test code. Require current-head CI success and exact `PASS_TESTED_WINDOW` merge description. P5-C2 must remain separate and preserve Native-only price/freshness/status with independent historical context and archive cache.

**Decision scope:** Accept a scoped, reproducible *historical archive statistical evaluation on the reported Windows run*, without presenting its original local evidence as GitHub-verified. No additional live observation or months of forward waiting is required for this historical gate.
