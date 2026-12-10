# N4 Comparative Research Design & Causal Evaluation Harness Report

- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **Phase:** `N4 — Comparative Research Design & Causal Evaluation Harness`
- **G0 v2.1a Status:** `CLOSED / NO_CANDIDATE_FOR_T1` (unchanged; no G0 artifact modified)
- **Confirmatory Tests Executed:** `False` (design & harness validation only)
- **Predictive Edge / Economic Evaluation:** `NOT_EVALUATED`
- **G4 / Production / Trading:** `NOT_STARTED` / `DISABLED`

---

## 1. Executive Summary

N4 implements an executable, strictly causal comparative evaluation harness in [`pit_research/comparisons.py`](file:///d:/Workspaces/besttime-crypto-v2/pit_research/comparisons.py) with deterministic unit and integration verification in [`tests/test_comparative_n4.py`](file:///d:/Workspaces/besttime-crypto-v2/tests/test_comparative_n4.py).

The harness locks four nested feature arms (`A`, `B`, `C`, `D`) and four prespecified pairwise contrasts (`B_vs_A`, `C_vs_A`, `D_vs_C`, `D_vs_B`) to test whether Binance Funding/OI/basis features and/or Deribit Options IV/DVOL features add out-of-sample volatility forecasting value beyond strong price-only realized variance baselines (`N3`).

No confirmatory statistical tests were executed and no predictive claims are made. Real historical `DEV` 5m archives and multi-month native-PIT history are **not yet present** in this repository (`REAL_DEV_DATA: NOT_READY`). End-to-end harness execution was validated deterministically via offline unit tests (`76/76 PASS`) and an explicitly labeled `SYNTHETIC_FIXTURE` export written strictly outside all raw evidence roots.

---

## 2. Locked Research Contract (`N4ResearchContract`)

| Parameter | Locked Value | Rationale |
|---|---|---|
| Asset / Price Stream | `BTCUSDT` / `um_kline_5m` | Matches N3 primary futures volatility grid |
| Primary Benchmark (Arm A) | `B2_Pure_HAR_RV` (`rv_1d`, `rv_7d`, `rv_30d`) | Canonical 1/7/30 calendar-day 24/7 HAR-RV baseline |
| Robustness Benchmarks | `B0` (Last-RV), `B1` (EWMA), `B3` (HAR-RS), `B4` (HAR-CJ), `B5` (HARQ) | Carried forward from N3 for future sensitivity checks |
| Primary Horizon | `1d` (`288` 5-minute returns) | Primary volatility forecast horizon |
| Secondary Horizon | `3d` (`3 × 288` returns, `daily_mean_rv` scale) | Multi-day persistence check with horizon-aware purging |
| Primary Loss Metric | `QLIKE` (mean across matched timestamps) | Proper strictly consistent loss for variance forecasts |
| Secondary Loss Metrics | `MSE`, `MAE` | Scale/outlier diagnostics |
| Decision Timestamp (`decision_at`) | `YYYY-MM-DDT00:05:00.000Z` (`decision_offset_ms = 300_000`) | Strictly after hourly Binance `spot_kline_5m` (`:01:05Z`), `um_kline_5m` (`:01:15Z`), and `um_funding_settled` (`:03:00Z`) arrivals |
| Target Window | `[target_start, target_end]` where `target_start = decision_at` (5m grid) and `target_end = target_start + h*DAY_MS - 1` | Guarantees zero overlap between decision time and realized target window |
| Confirmatory Tests Executed | `False` | Locked off in N4; reserved for future pre-registered confirmatory phase |
| Auto-Promotion to OOS | `False` (`auto_promoted_arm = None`) | Hard invariant: no retrospective metric may promote a model |

### Locked Causal Timeline Invariant

Every row in `build_comparative_panel()` enforces:

```text
feature_available_at <= decision_at <= target_start < target_end < target_observed_at
```

- All predictor snapshots are computed exclusively through `pit_research.features.compute_features_as_of(..., cutoff_ms=decision_at, native_only=...)`, guaranteeing `observed_at <= decision_at`.
- Trailing HAR windows (`rv_1d`, `rv_7d`, `rv_30d`) close cleanly at UTC midnight `<= decision_at` using only bars finalized and observed at or before `decision_at`.
- Forward targets begin strictly at `target_start = decision_at` (e.g., `00:05:00.000Z` through next-day `00:04:59.999Z` for `h=1d`), never starting at `00:00:00.000Z` prior to `decision_at`.
- Expanding chronological splits (`purged_comparative_split()`) purge every training row whose `target_end >= train_cutoff_ms` or `target_observed_at > train_cutoff_ms`, and apply a post-cutoff embargo (`embargo_days >= horizon_days`) before evaluation begins.

---

## 3. Four Comparison Arms & Feature Whitelists

Cross-arm contamination is prevented by fixed feature whitelists (`arm_feature_list()`), deterministic feature-set fingerprints (`feature_set_fingerprint()`), and per-fold model fingerprints (`model_fingerprint()`).

| Arm ID | Name | Feature Count (`include_term_structure=True`) | Feature Whitelist |
|---|---|---|---|
| `A_PRICE_ONLY` | Price-only baseline | `3` | `rv_1d`, `rv_7d`, `rv_30d` |
| `B_PRICE_PLUS_DERIVATIVES` | Price + Binance Funding / OI / Basis | `13` (`3 + 10`) | Arm A + `funding_settled_latest`, `funding_settled_lag1`, `funding_settled_avg_1d`, `funding_settled_abs_dev_zero_1d`, `funding_settled_change_1`, `perp_mark_index_basis_bps`, `perp_spot_kline_basis_bps`, `oi_now_log_change_1d`, `oi_hist5_log_change_1h`, `oi_hist5_first_seen_lag_s` |
| `C_PRICE_PLUS_OPTIONS` | Price + Deribit Options IV / DVOL | `10` (`3 + 5 + 2`) | Arm A + Core (`dvol_level`, `dvol_change_1h`, `dvol_change_1d`, `atm_iv_7d`, `iv_skew_proxy`) + Term (`atm_iv_30d`, `iv_term_spread_30d_7d`) |
| `D_PRICE_PLUS_DERIVATIVES_PLUS_OPTIONS` | Full combined arm | `20` (`3 + 10 + 7`) | Arm A + Derivatives (10) + Options Core & Term (7) |

### Four Prespecified Pairwise Contrasts

| Contrast ID | Base Arm | Augmented Arm | Research Question |
|---|---|---|---|
| `B_vs_A` | `A_PRICE_ONLY` | `B_PRICE_PLUS_DERIVATIVES` | Incremental value of Binance Funding/OI/basis over price-only |
| `C_vs_A` | `A_PRICE_ONLY` | `C_PRICE_PLUS_OPTIONS` | Incremental value of Deribit DVOL/Options IV over price-only |
| `D_vs_C` | `C_PRICE_PLUS_OPTIONS` | `D_PRICE_PLUS_DERIVATIVES_PLUS_OPTIONS` | Incremental value of Derivatives conditional on Options |
| `D_vs_B` | `B_PRICE_PLUS_DERIVATIVES` | `D_PRICE_PLUS_DERIVATIVES_PLUS_OPTIONS` | Incremental value of Options conditional on Derivatives |

---

## 4. PIT Integrity, Missingness & Matched-Sample Policy

1. **DVOL vs ATM IV Non-Substitution:** `dvol_level` (from `deribit_dvol_btc`) and `atm_iv_7d` / `atm_iv_30d` (from `deribit_opt_summary_btc`) are distinct predictors. Missing `deribit_dvol_btc` marks `dvol_*` as `FEATURE_NOT_READY_COVERAGE_GAP` and never falls back to `atm_iv_30d`; missing 30d expiry options mark `atm_iv_30d` and `iv_term_spread_30d_7d` as `FEATURE_NOT_READY_COVERAGE_GAP` and never fall back to `dvol_level`.
2. **OI Freezes, Revisions & Lags:** `oi_hist5_first_seen_lag_s` records actual PIT observation delay; `oi_hist5_log_change_1h` and `oi_now_log_change_1d` fail closed on coverage gaps or insufficient history. Later revisions (`observed_at > decision_at`) are invisible to `compute_features_as_of(decision_at)`.
3. **Spot Kline Gaps:** `perp_spot_kline_basis_bps` fails closed if `spot_kline_5m` is missing at `decision_at`, marking Arms B and D not ready without imputing zero basis.
4. **Strict Paired Sample Enforcement:** `compare_arms_paired()` defaults to `require_identical_sample=True`, raising `ValueError` if base and augmented arms do not produce finite predictions on the exact same timestamps and target values. When `require_identical_sample=False` is explicitly requested for diagnostics, dropped counts (`dropped_base_only_count`, `dropped_aug_only_count`) are mandatorily reported (`sample_selection_difference_reported=True`).
5. **Train-Only Standardization & Forecast Floor:** `ComparativeArmModel` computes feature means, standard deviations, Ridge/OLS weights, and the `p01` positive forecast floor (`>= DEFAULT_FORECAST_FLOOR`) strictly on the training fold.

---

## 5. Dataset Source Classes & Real Data Readiness Audit

N4 enforces explicit separation of three dataset source classes (`VALID_SOURCE_CLASSES`):

| Source Class | Constant | Status in Current Workspace | Permitted Use |
|---|---|---|---|
| Native-PIT Forward | `NATIVE_PIT_FORWARD` | **NOT READY** (`0/4` arms ready; ~25h Binance soak, ~11m Deribit smoke, non-overlapping spans) | Future prospective OOS accumulation (`>= 180` mature days required for confirmatory OOS) |
| Historical DEV | `HISTORICAL_DEV` | **NOT READY** (`data/` 5m Binance/Deribit historical archives absent in repo; prior `2024–2025` WF_VAL windows are `QUASI_OOS` and `2026-01..07` is `BURNED`) | Future retrospective DEV model selection & hyperparameter freeze once clean 5m archives are ingested |
| Synthetic Fixture | `SYNTHETIC_FIXTURE` | **READY (Engineering Verification Only)** | Deterministic plumbing, causality, purging, and export verification only — **never** predictive evidence |

### Read-Only Audit of Existing Native-PIT Evidence Roots

Executed read-only via `build_dataset()` + `build_comparative_panel(..., native_only=True)` without modifying any evidence file:

| Evidence Root | Records | Observed Span (UTC) | Audit `decision_at` | Ready Features | Target Status | Arm Readiness (A/B/C/D) |
|---|---|---|---|---|---|---|
| `pit_evidence_soak_24h` | `2,809` | `2026-12-04T08:07:01.660Z` .. `2026-12-05T09:10:35.419Z` | `2026-12-05T00:05:00.000Z` | `7 / 20` | `TARGET_NOT_MATURE` | `0/4` (`FEATURE_NOT_READY_INSUFFICIENT_HISTORY`) |
| `pit_evidence_n2_smoke` | `1,290` | `2026-12-06T03:20:48.999Z` .. `2026-12-06T03:31:43.841Z` | `2026-12-06T00:05:00.000Z` | `0 / 20` | `TARGET_NOT_MATURE` | `0/4` (`FEATURE_NOT_READY_INSUFFICIENT_HISTORY`) |

**Assessment:** `REAL_DEV_DATA: NOT_READY`. Neither historical DEV 5m multi-source archives nor sufficient native-PIT forward history exist yet.

---

## 6. Future Confirmatory Statistical Protocol (Design Only — NOT Executed)

Once clean historical DEV development completes and an independent prospective native-PIT OOS window is frozen:

1. **Loss Differential Series:** For each contrast `(base, aug)` and matched timestamp `t`, compute `d_t = L_QLIKE(y_t, y_hat_base,t) - L_QLIKE(y_t, y_hat_aug,t)` (positive `d_t` favors the augmented arm).
2. **Test Statistic:** Two-sided / prespecified one-sided Diebold–Mariano statistic using Newey–West HAC variance with truncation lag `L >= horizon_days` (minimum `L = 1` for `h=1d`, `L >= 3` for `h=3d`, or Bartlett rule `floor(4*(T/100)^(2/9))` when larger).
3. **Multiplicity Control:** Holm–Bonferroni step-down FWER adjustment at `alpha = 0.05` across the four prespecified contrasts (`B_vs_A`, `C_vs_A`, `D_vs_C`, `D_vs_B`) on the primary `1d` horizon. `3d` horizon and secondary `MSE`/`MAE` metrics are diagnostic/secondary unless separately pre-registered.
4. **Hard Freeze Gate:** All arm feature sets, Ridge regularization, and `include_term_structure` settings must be frozen via `contract_sha256` and `model_fingerprint()` prior to unblinding the independent native-PIT OOS lockbox.

---

## 7. Deterministic Verification & Synthetic Example Provenance

### Offline Test Suite

Executed via `pytest -v` (bounded timeout, zero skipped tests):

- **N4 Targeted Suite (`tests/test_comparative_n4.py`):** **11 / 11 PASS** (`0.40s`) covering:
  - Arm definitions, feature whitelists, and cross-arm non-contamination.
  - Strict causal timeline (`feature_available_at <= decision_at <= target_start < target_end < target_observed_at`).
  - Future-leakage resistance (mutating post-`decision_at` klines, funding, OI, and Deribit records causes zero change to features).
  - Non-substitution of DVOL and ATM IV (missing DVOL or missing 30d expiry fails closed).
  - Horizon-aware purging & embargo for `h=1d` and `h=3d`.
  - Strict matched-sample enforcement (`require_identical_sample=True` raises `ValueError` on mismatched arms; `require_identical_sample=False` reports exact dropped counts).
  - Deterministic refit/serialization parity (`to_dict`/`from_dict`, identical `model_fingerprint`).
  - Export boundary guard refusing writes inside any raw evidence root.
  - Hard flags `confirmatory_tests_executed == False` and `auto_promoted_arm is None`.
- **Full Repository Suite:** **76 / 76 PASS** (`2.87s` across `test_acceptance`, `test_audit_regressions`, `test_baselines_n3`, `test_comparative_n4`, `test_deribit_n2`, `test_pit_research`).

### Synthetic Comparison Example (`SYNTHETIC_FIXTURE` — Non-Predictive)

Exported strictly outside all evidence roots under `pit_research_exports/n4_synthetic_comparison_example/` (Git-ignored under `pit_research_exports/`):

| Horizon | Folds | Matched Eval Rows / Contrast | Exported Differential Rows | `contract_sha256` | `n4_comparison_summary.json` SHA-256 | `n4_paired_loss_differentials.jsonl` SHA-256 |
|---|---|---|---|---|---|---|
| `h1d` | `3` | `30` (`0` dropped) | `120` (`4 × 30`) | `88bffa538fc39314c7a7f22ba6446b748fe334899d2c6cc300b8eb4bc491dd34` | `090e07e5645faa409c4cc2cc2934926c62d886c5c609bd318d6e7fe597c6852e` | `4297e20f45f63f311a00e2f2a93c670c9d318c31ad64d9de4399e93e23d44070` |
| `h3d` | `3` | `24` (`0` dropped; 2 overlapping days purged/fold) | `96` (`4 × 24`) | `d8535f2cc2cfeca1dd3e1652defab6a5795cdde1f5a0673df81cf0f6857daece` | `3f02051cc906ade18eaaba815698752235a1df60b35c1dc2fbb46030e7f8b526` | `e701d24bf88ab53cd4847cbd77ec9b156b2e7c54ab9640bc876b300bacaec086` |

> [!WARNING]
> All numbers in `pit_research_exports/n4_synthetic_comparison_example/` originate from a deterministic trigonometric synthetic fixture (`source_class = "SYNTHETIC_FIXTURE"`) constructed solely to verify paired loss accounting, horizon-aware purging, and export integrity. They carry **zero** empirical or predictive meaning.

---

## 8. Prerequisites Before Independent OOS Evaluation

1. **Continuous Native-PIT Collection:** Run the hardened collector continuously across all 11 streams (9 Binance + 2 Deribit) until at least `30` burn-in days plus the pre-registered prospective OOS evaluation window (`>= 180` mature days) are sealed with intact daily manifests.
2. **Clean Historical DEV Ingestion (Optional Pre-Freeze Calibration):** If retrospective DEV fitting is desired before locking OOS parameters, ingest clean 5m Binance + Deribit archives strictly disjoint from burned `2026-01..07` and `2024–2025 QUASI_OOS` validation windows, labeled `HISTORICAL_DEV`.
3. **Contract Ratification & Freeze:** Freeze `N4ResearchContract`, ridge hyperparameters, and arm definitions under a signed SHA-256 commit before evaluating any prospective native-PIT OOS sample.
4. **No Economic/Trading Activation:** Keep `G4: NOT_STARTED` and live trading `DISABLED` unless a future pre-registered OOS test survives Holm–Bonferroni FWER `alpha = 0.05` and passes separate economic cost validation.
