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

`HAR_RV_OUTCOMES_ACCESS=NONE`; `LIVE_TRADING=DISABLED`; `NO_VALIDATED_OPPORTUNITY`. No Native-PIT writer or HAR-RV protocol changes were reported.
