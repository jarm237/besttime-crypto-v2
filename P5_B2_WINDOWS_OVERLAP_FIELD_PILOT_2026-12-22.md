# P5-B2 — Windows native/archive overlap field pilot, 2026-12-22

> **Operator-reported verdict:** `B2_FIELD_PILOT=PASS_REPORTED_TESTED_WINDOW`.
> **Reproducible release gate:** `B2_CODE_REVIEW_AND_INDEPENDENT_REPLAY=PENDING`.
> Data source: user-provided Windows run output. Original `p5_b2_overlap_audit.py` and `p5_b2_overlap_audit.json` exist on the operator host, **not in this PR**. Values below are not an independent audit of their underlying source bytes.
> Repository at time of field run: `main@3fe11f9ec1798fc98a7368d668d08a7628b8adfc`; PR #8 remains Draft. No consumer or trading integration.

## 1. Source identities and scope

- Binance Vision official archive family: `data/futures/um/daily/klines/BTCUSDT/5m/`; 2026-12-08 through 2026-12-20 inclusive.
- 13/13 daily ZIPs downloaded and matched the separate official `.CHECKSUM` files, operator-reported. Archive bars: 3,744/3,744, zero internal missing and exact duplicate rows.
- Native-PIT source: `binance_um / usd_m_perpetual / BTCUSDT / 5m`, endpoint `/fapi/v1/klines`, 261 `um_kline_5m` captures, reader `manifest.db?mode=ro`, zstd raw blobs verified with SHA256, 3,290 closed-bar observations, 2,836 distinct first-seen closed bars. User reports `native_internal_closed_bar_revision_count=0`.
- Actual UTC overlap window: `2026-12-08T04:50:00Z` to `2026-12-20T19:55:00Z`.
- Local source/download and output files live under separate Windows `%TEMP%\besttime-p5-b2-archives` and `%TEMP%\besttime-p5-b2-reports` roots, not in Native-PIT evidence.

## 2. Reported overlap statistics

| Measure | Field result |
|---|---|
| Archive total | 3,744 |
| Native first-seen unique inside period | 2,836 |
| Overlap | **2,836** |
| Native-only in archive coverage | **0** |
| Archive-only (Native-PIT lacks evidence) | **908** |
| Common close time exact agreement | 2,836/2,836 |
| Open/high/low/close exact agreement, each field | 2,836/2,836; median/p99/max deviation 0.0 USD/0.0 bps |
| Base volume/quote volume exact agreement | 2,836/2,836 |
| Trade count and taker base/quote volume agreement | 2,836/2,836 |
| Closed-candle changes across subsequent captures | 0 reported |
| Source-label transitions in hypothetical full-archive series | 16: 8 archive→native and 8 native→archive |
| Max boundary return discrepancy vs original archive | 0.0 bps |
| Max consecutive 5m return difference vs original archive | 0.0 bps |
| 13-day squared log-return sum | both 0.014533392321224026 (same reported binary representation) |

**Interpretation:** Excellent evidence that archived official USD-M BTCUSDT **trade-price OHLCV** values agree with the Native-PIT captures at observed common timestamps in this 13-day window, subject to reviewing the locally generated audit logic and original JSON receipts.

## 3. Explicit limits: do not confuse source equality with PIT or permission to backfill

- The 908 archive-only bars were **not captured natively**. Their exchange close times and checksums do not establish original first-seen availability. Provenance stays `ARCHIVE_VERIFIED_HISTORICAL` (not `NATIVE_PIT_OBSERVED`).
- The reported `16` source switches and equality of full-archive/stitch squared returns are from a **diagnostic hypothetical full-archive series**. They **do not authorize plugging 908 gaps** in Native-PIT for P2/P4, do not qualify them as prospective model or HAR-RV data, and do not change P2 `INSUFFICIENT_DATA`.
- P5-B v1 join policy remains **verified archives only strictly before the first native closed bar**. Internal Native-PIT gaps remain missing until an independently reviewed causal, provenance and product-contract policy. `native` wins every overlap timestamp.
- The zero-boundary-error comparison is partly mathematically implied by identical overlapping prices; it does not by itself independently establish that the 908 unobserved historical candles were available at collector decision time.
- P5-A's current snapshot was stale at the measured instant; B2 source equality does not change its `FRESH` rule or allow an archive to supply a current reference price.

## 4. Reproducibility and next required work

1. Commit the **exact Windows `p5_b2_overlap_audit.py` source** (after removing absolute machine paths and side effects) or provide its complete source for review. Ensure it selects first valid native response by `(response_received_ms,capture_id)`, validates each raw SHA256 and request identity, handles in-progress bars and all OHLCV fields, and closes SQLite read transactions.
2. Retain original 13 URL/ZIP/checksum hashes, capture-range counts, original report JSON and invocation args under a separate immutable/source-receipt path, or attach redacted artifacts to the private PR. Plain text reconstruction in this document alone is **not** a byte-level evidence seal.
3. Add negative tests: native duplicate revision conflicts, wrong Spot/mark/index feed, checksum mismatch, off-grid/in-progress candle, 1ms cutoff, zero-volume candles, sparse overlap, missing 908 bars and source-boundary return spike.
4. Produce a separate peer-readable deterministic B2 verdict with denominator, sampling as-of, source hashes, `min_overlap_n` and documented tolerances. Do not silently use `0 mismatch` as a substitute for declared thresholds.
5. Only after CI + source review + independent Windows replay: `B2_REPRODUCIBLE_RELEASE_GATE=PASS`. P5-C must not be opened for archive integration before that gate.

## 5. Committed Reproducible CLI & Independent Windows Replay

The reproducible read-only audit CLI and offline regression suite are now committed in this PR:

- CLI module: `pit_research/p5_b2_overlap_audit.py` (reuses `archive_verified.py` checksum-first loaders, `_read_verified_blob` zstd SHA-256 verification, strict `?mode=ro` + `PRAGMA query_only=ON` SQLite transactions, deterministic `(response_received_ms ASC, capture_id ASC)` first-seen selection, explicit `close_time_ms < response_received_ms <= as_of_ms` closed-bar filtering, internal closed-bar revision tracking, and `p5_b2_overlap_contract.audit_native_archive_overlap` with declared tolerances).
- Offline regression suite: `tests/test_p5_b2_overlap_audit.py` (7 end-to-end SQLite+zstd+ZIP scenarios covering exact overlap, zero-volume valid OHLC, inner gaps, in-progress/1ms-cutoff/off-grid rejection, Spot/mark/ETH/schema-drift exclusion, native closed-bar revision conflict detection, boundary return spike detection, sparse overlap exit code 2, checksum/raw-blob corruption fail-closed, and archive/native path isolation).

### Reproducible Invocation (Windows Host, 13 Cached Official Daily ZIPs)

```powershell
python -B -m pit_research.p5_b2_overlap_audit `
  --archive-root "$env:TEMP\besttime-p5-b2-archives" `
  --native-pit-root "$nativeRoot" `
  --daily-range 2026-12-08 2026-12-20 `
  --min-overlap 100 `
  --out "$env:TEMP\besttime-p5-b2-reports\p5_b2_reproducible_replay.json"
```

### Independent Replay Output Summary (`as_of_utc = 2026-12-22T18:13:37.320Z`, exit code `0`)

- `audit_verdict`: `B2_REPRODUCIBLE_OVERLAP_PASS_OBSERVED_WINDOW_ONLY` (`tolerance_failures = []`, declared tolerances: `min_overlap=100`, `max_price_error_bps=0.0`, `max_volume_error_bps=0.0`, `max_boundary_return_error_bps=0.0`, `max_native_internal_revisions=0`).
- Verified archive sequence: `13/13` daily ZIPs (`2026-12-08`..`2026-12-20`), `3,744 / 3,744` unique 5m bars, `0` missing bars across the 13-day span.
- Raw Native-PIT scan (`?mode=ro`): `262` verified `um_kline_5m` captures scanned, `3,290` closed-bar observations in window, `2,836` unique first-seen closed bars, `235` in-progress/unclosed bars cleanly skipped, `0` malformed/off-grid bars, `0` schema-drift/incoherent-clock captures, `0` internal closed-bar revisions.
- Overlap contract audit: `EXACT_AGREEMENT_ON_OBSERVED_OVERLAP`, `overlap_total = 2,836`, `archive_only = 908`, `native_only = 0`, `hypothetical_source_transitions = {ARCHIVE_TO_NATIVE_PIT: 8, NATIVE_PIT_TO_ARCHIVE: 8}`, `max_hypothetical_boundary_return_error_bps = 0.0`, `max_hypothetical_any_step_return_error_bps = 0.0`, `close/volume max_relative_error_bps = 0.0`.
- Verified daily archive SHA-256 digests (`data/futures/um/daily/klines/BTCUSDT/5m/BTCUSDT-5m-YYYY-MM-DD.zip`):
  - `2026-12-08`: `4a8413fee689b761a5964ff33ce440cd680deb25f754198ec2af79e78a503e8f`
  - `2026-12-09`: `3d4c5a9464a04b4496b516972b237ba5987c3a740219dfd0d3805691a847686b`
  - `2026-12-10`: `bcec489100ac98f2811665ddc4d1521b753a1c767899288a4f32b06060ed4d70`
  - `2026-12-11`: `a23f2caa812d7b1d935fa26b808f78b27eca710d6a8c584042e36659c4c2171a`
  - `2026-12-12`: `383ebf5b58d88eafaffea019dbbe34f114c1fe79a8f608e25c6f30f0f4705da3`
  - `2026-12-13`: `92f4e81ad2fc5078f01cda64f26240629a82773540a274a164bef55efceedf89`
  - `2026-12-14`: `7d2e3c2a83d5454b5b8e1ed53d9a20cac705ec085db4296eaa7522b16fddb779`
  - `2026-12-15`: `d03f41f22594449e4b99eeb8395b724a48d09242f89ba90df12afa2c39a5aff0`
  - `2026-12-16`: `975717be3033be69cdb61d226fb386a65da965eb028c4b9d0cef01dbb02bbfc9`
  - `2026-12-17`: `c39f7480c5d1246bf51a44ac56a482a0651c46c3add830ecd89accf0029ef138`
  - `2026-12-18`: `bfccb53f1104cf807b27b966d1dcea88b172873f7d78e2da21e94cab96970ab`
  - `2026-12-19`: `805cb68252ff23c4afb0877bc77c332016adb52f7b442e5b84aab5a7c7fd2b5`
  - `2026-12-20`: `2d54edea3a75253ff43c281acb00cd5854471b7bee9562033f309d545de5bb7a`

`HAR_RV_OUTCOMES_ACCESS=NONE`; `LIVE_TRADING=DISABLED`; `NO_VALIDATED_OPPORTUNITY`. No Native-PIT writer or HAR-RV protocol changes were made. PR #8 remains Draft; the final pinned-as-of replay receipt and scoped gate decision are recorded in Section 6.

## 6. Final pinned-as-of replay and B2 tested-window release decision (2026-12-22 UTC / 2026-12-23 ICT)

**Final scoped verdict: `B2_REPRODUCIBLE_RELEASE_GATE=PASS_TESTED_WINDOW`.**

This is a **scoped source-agreement/reproducibility gate**, not authorization to classify reconstructed archive history as Native-PIT, fill Native-PIT gaps, merge PR #8 or enable the P5-C UI/API consumer. The final field measurements below are **operator-reported**; their original Windows JSON bytes were not mounted in the reviewer environment. The operator furnished a SHA-256 fingerprint so the final result can be checked independently when the file is attached.

### Pinned code, time and evidence fingerprint

- **Audited HEAD:** `ba94eff02f8637f47a1651b4c5e0112b22ac87a9` (includes final reviewer path-containment, output-isolation and literal stream-match hardening).
- **Pinned as-of:** `2026-12-22T18:13:37.320Z`; actual historical replay uses the already-downloaded 13 official Binance Vision USD-M BTCUSDT *trade-price* 5m daily ZIPs for `2026-12-08..2026-12-20`. The run does **not** need to query an exchange API or write Native-PIT.
- **Operator's exact-head local tests:** `25/25 PASS` for B2 audit+contract; **CLI exit `0`**.
- **Original output (operator-local only):** `%TEMP%\\besttime-p5-b2-reports\\p5_b2_final_head_replay.json`.
- **Operator-reported SHA-256 of output JSON:** `78e7f78d44dcecef427ca9cda6c62cad65e71e3fcd710eaabe179ac2d2da795c`.
- **GitHub CI on the identical pre-receipt code HEAD:** [#51134832523](https://github.com/jarm237/besttime-crypto-v2/actions/runs/51134832523), `completed/success`, Linux offline Python + Windows P4/P5-B2 + React `3/3`.
- **Code review:** PR #8 review `6465980783` analyzed raw SQL `mode=ro`, byte-hash-verified zstd blobs, first-seen ordering, return comparison, output containment and the negative fixtures without disabling append-only capture triggers.

### Replay result (same 13-day observed window)

| Contract field | Final exact-HEAD outcome |
|---|---|
| `audit_verdict` | `B2_REPRODUCIBLE_OVERLAP_PASS_OBSERVED_WINDOW_ONLY` |
| `tolerance_failures` | `[]` |
| `min_overlap` / price / volume / boundary / revisions tolerances | 100 / 0.0 bps / 0.0 bps / 0.0 bps / 0 |
| Archive ZIPs / bars / missing | 13/13 / 3,744/3,744 / 0 |
| Native captured / closed observations | 262 / 3,290 |
| Native unique first-seen / unclosed filtered / revised | 2,836 / 235 / 0 |
| Native/archive overlap | **2,836** |
| Archive-only / native-only | **908 / 0** |
| All 9 OHLCV/volume/trade fields | **0 mismatches, 0.0 bps** |
| Hypothetical source transitions | 16 (8 archive→native; 8 native→archive) |
| Boundary and any-step return divergence | **0.0 bps / 0.0 bps** |
| `PRAGMA quick_check` of operational stores | Native-PIT `ok` / HAR-RV `ok` (operator report) |

### Explicit scope of PASS

1. **Pass:** these checksum-verified 13 archive daily files match the read-only source-qualified Native-PIT captures at the 2,836 common timestamps, and the hardened audited CLI reproduces the original overlap result at the same pinned cutoff.
2. **Not passed or authorized:** verifying prospective first-seen of the 908 archive-only candles, backfilling Native-PIT internal gaps, promoting `INSUFFICIENT_DATA` to `VALID`, reusing reconstructed history for HAR-RV forward outcomes, broad multi-asset/other-market equivalence or auto/live trading.
3. **Evidence handling:** the committed source report and this receipt transcribe the operator-run result and SHA. The local JSON original is not attached to GitHub, so byte-level independent inspection remains a future archival task and **must not** be described as already independently verified.
4. **PR state:** #8 remains **Draft / unmerged**. P5-C can be scoped separately only after explicitly approving a source-aware historical statistics integration contract. Current safe v1 policy retains archive strictly before first Native-PIT bar; **908 internal Native-PIT gaps remain unfilled**.

`HAR_RV_OUTCOMES_ACCESS=NONE`; `LIVE_TRADING=DISABLED`; `NO_VALIDATED_OPPORTUNITY`.
