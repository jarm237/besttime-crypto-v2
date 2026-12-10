---
title: "Besttime-Crypto v2 — N3 Strong Price-Only Volatility Baseline Readiness Report"
date: "2026-12-06"
phase: "N3_STRONG_PRICE_ONLY_BASELINE_LABORATORY"
research_cycle: "G0_v2.1a_CLOSED_NO_CANDIDATE_FOR_T1"
---

# Besttime-Crypto v2 — N3 Strong Price-Only Volatility Baseline Readiness Report

## 1. Executive Verdict

```yaml
N3_IMPLEMENTATION: COMPLETE
BASELINE_MODELS: 6
NUMERICAL_PARITY: PASS
PIT_CAUSALITY: PASS
OFFLINE_TESTS: PASS
HISTORICAL_DEV_FIT: NOT_EVALUATED
INDEPENDENT_OOS: NOT_STARTED
PREDICTIVE_EDGE: NOT_EVALUATED
ECONOMIC_EFFECTIVENESS: NOT_EVALUATED
G4: NOT_STARTED
```

`HISTORICAL_DEV_FIT` is reported as `NOT_EVALUATED` (`NOT_EVALUATED_ON_REAL_DEV`) because no historical 5-minute BTCUSDT price archive exists in `D:\Workspaces\besttime-crypto-v2` (see Section 3). All six baseline models, target contracts, purge/embargo rules, and evaluation metrics were validated deterministically against hand-calculated and synthetic fixtures. No Funding, OI, Basis, or Deribit Options IV/DVOL predictors appear anywhere in the N3 baseline layer; no predictive edge or OOS ranking is claimed.

---

## 2. Baseline Model Definitions (Strictly Price-Only, 24/7 Calendar Days)

Implemented in `pit_research/baselines.py` using pure Python standard-library deterministic linear algebra (zero ML frameworks; zero hyperparameter tuning on test data):

| Model ID | Class | Mathematical Specification (Daily Variance Scale) | Distinguishing Notes |
|---|---|---|---|
| **B0** | `LastRVModel` | $\hat{y}_t = RV_t^{(1d)}$ | Zero fitted parameters; persistence baseline. |
| **B1** | `EWMAModel` | $h_0 = RV_{t_0},\; h_k = \lambda h_{k-1} + (1 - \lambda) RV_k,\; \lambda = 0.94$ | Fixed documented decay (never tuned on test data); fitted state is serialized and carried into subsequent chronological forecasts. A missing/non-contiguous day invalidates that day and the first reinitialization day; no forward-fill. |
| **B2** | `PureHARRVModel` | $\hat{y}_t = \beta_0 + \beta_1 RV_t^{(1d)} + \beta_7 RV_t^{(7d)} + \beta_{30} RV_t^{(30d)}$ | **Pure HAR-RV** on 1/7/30 24/7 calendar days (explicitly distinct from G0 v2.1a legacy `B0` which included `min(r_1d, 0)` leverage). |
| **B3** | `HARRSModel` | $\hat{y}_t = \beta_0 + \beta_1^+ RS_t^{+(1d)} + \beta_1^- RS_t^{-(1d)} + \beta_7 RV_t^{(7d)} + \beta_{30} RV_t^{(30d)}$ | Exact semivariance decomposition $RS_t^+ + RS_t^- = RV_t^{(1d)}$ (Patton & Sheppard 2015). |
| **B4** | `HARCJModel` | $\hat{y}_t = \beta_0 + \sum_{w \in \{1,7,30\}} \beta_{C,w} C_t^{(w)} + \sum_{w \in \{1,7,30\}} \beta_{J,w} J_t^{(w)}$ | Explicit nonnegative jump decomposition: $J_t = \max(RV_t - BV_t, 0)$, $C_t = RV_t - J_t = \min(RV_t, BV_t)$, $C_t + J_t = RV_t$ identically (Andersen, Bollerslev & Diebold 2007). |
| **B5** | `HARQModel` | $\hat{y}_t = \beta_0 + \beta_1 RV_t^{(1d)} + \beta_{1Q} (\sqrt{RQ_t^{(1d)}} - \mu_{Q,\text{train}}) RV_t^{(1d)} + \beta_7 RV_t^{(7d)} + \beta_{30} RV_t^{(30d)}$ | HARQ measurement-error interaction with train-only centering $\mu_{Q,\text{train}}$ (an intercept/`RV_1d` reparameterization). The optional study-style insanity filter replaces a forecast outside the train-target range with the unconditional train-target mean; it does not clamp to a boundary. |

### Realized Variation Estimators (`pit_research/targets.py`, 288 Contiguous 5m Returns per Calendar Day)
- $RV_t^{(1d)} = \sum_{j=1}^{288} r_{t,j}^2$
- $RS_t^{+(1d)} = \sum_{j=1}^{288} r_{t,j}^2 \mathbf{1}_{\{r_{t,j} > 0\}}$, $RS_t^{-(1d)} = \sum_{j=1}^{288} r_{t,j}^2 \mathbf{1}_{\{r_{t,j} < 0\}}$
- $BV_t^{(1d)} = \frac{\pi}{2}\frac{288}{287}\sum_{j=2}^{288} |r_{t,j}||r_{t,j-1}|$
- $RQ_t^{(1d)} = \frac{288}{3}\sum_{j=1}^{288} r_{t,j}^4$, $\sqrt{RQ_t^{(1d)}} = \sqrt{RQ_t^{(1d)}}$
- Multi-day lookbacks: strictly **1, 7, and 30 calendar days** (`RV_t^{(w)} = (1/w) \sum_{k=0}^{w-1} RV_{t-k}`) — never equity-market 1/5/22 trading-day conventions.

---

## 3. Source Dataset Inventory & Provenance Separation

| Source | Present in Repo? | Resolution & Span | Provenance Label | Status for N3 |
|---|---|---|---|---|
| `pit_evidence_soak_24h` | Yes (read-only immutable) | 5m Spot & Perp klines, ~25h 07m (`2026-12-04T07:50Z`–`2026-12-05T09:01Z`) | `NATIVE_PIT` | Used for read-only readiness audit only (0 full UTC calendar days mature; no ranking/fit) |
| `pit_evidence_n2_smoke` | Yes (read-only immutable) | ~11m 45s smoke (no hourly kline slots due) | `NATIVE_PIT` | Preserved untouched |
| Historical Binance Vision archives (`g1_input_manifest_20261202.csv`) | **No** (`data/` directory absent) | Previously `1h` bars (`2020-09`–`2026-11`; DEV `2020-12`–`2023-12`; WF_VAL `2024`–`2025` `QUASI_OOS`; `2026-01`–`07` `BURNED`) | `HISTORICAL_NON_NATIVE_PIT_DEV` (if 5m DEV mounted later) | **`NOT_EVALUATED_ON_REAL_DEV`** |
| Deterministic synthetic 5m fixtures | In-memory tests | 1–90 calendar days | `SYNTHETIC_FIXTURE` | Used for numeric parity, PIT causality, purge, and engineering stability validation |

---

## 4. Forecast Horizons, Target Contract & Evaluation Metrics

- **Supported Horizons:** Next **1-day** (`horizon_days=1`) and next **3-day** (`horizon_days=3`) realized variance, both expressed on the consistent `daily_mean_rv` scale ($Y_{t,h} = \frac{1}{h}\sum_{d=1}^{h} RV_{t+d}^{(1d)}$).
- **Daily UTC Decision Schedule:** `YYYY-MM-DDT00:02:00Z` predicts `[YYYY-MM-DD 00:00:00Z .. +h*24h - 1ms]` using trailing calendar days ending `(YYYY-MM-DD - 1d) 23:59:59.999Z`.
- **Row Provenance Fields Preserved on Every `ForecastRow`:** `decision_at`, `feature_available_at`, `target_start`, `target_end`, `target_observed_at`, `horizon_days`, `stream_id`, `source_dataset_id`, `source_provenance`, `feature_lineage`, `coverage_status`.
- **Fail-Closed Provenance Selection:** `NATIVE_PIT` requires `native_only=True` and selects only native capture origins; `HISTORICAL_NON_NATIVE_PIT_DEV` requires `native_only=False` and selects only `BACKFILLED` records. The API rejects attempts to relabel backfilled observations as native.
- **Fit/Score Contract:** Training rejects future feature availability and mixed horizon, Spot/Perp stream, dataset, or provenance. Serialized models retain the source dataset and fitted EWMA state; scoring rejects rows that do not match the fitted horizon/stream/dataset/provenance contract.
- **Purging & Embargo (`purged_chronological_split`):** Training rows strictly require `decision_at <= train_cutoff_ms`, `target_end <= train_cutoff_ms` (purging overlapping 3-day labels crossing the cutoff), and `target_observed_at <= train_cutoff_ms`. Evaluation rows strictly start at `decision_at >= train_cutoff_ms + embargo_days * DAY_MS`.
- **Reusable Evaluator (`evaluate_forecasts`, `qlike_loss`):** Computes `MSE`, `MAE`, `QLIKE` ($y/\hat{y} - \ln(y/\hat{y}) - 1$), `valid_target_count`, `missing_or_not_ready_count`, `invalid_target_count`, and `coverage_rate`. Explicit QLIKE policy: forecasts floored at `forecast_floor > 0` (train-fold `p01` floored at `1e-12`), and non-positive/non-finite targets (`y <= 0` or `NaN`/`Inf`) strictly rejected (`REJECT_NON_POSITIVE_TARGETS`). Zero confirmatory p-values computed.

---

## 5. Readiness Audit on `pit_evidence_soak_24h` & Synthetic Engineering Check

### 5.1 Read-Only Audit of `pit_evidence_soak_24h` (At Daily Anchor `2026-12-05T00:02:00Z`)
- **`um_kline_5m` (1d & 3d):** `coverage_status = TARGET_NOT_MATURE`; `feature_statuses = {"1d": FEATURE_NOT_READY_INSUFFICIENT_HISTORY, "7d": INSUFFICIENT_HISTORY, "30d": INSUFFICIENT_HISTORY}` (first bar starts `2026-12-04T07:50:00Z`, so full calendar day `2026-12-04` is incomplete and `2026-12-05` ends at `09:01Z`).
- **`spot_kline_5m` (1d & 3d):** Same `TARGET_NOT_MATURE` / `INSUFFICIENT_HISTORY` at `00:02:00Z` (and as established in N1, the rolling 24h window ending `09:01Z` fails closed with `FEATURE_NOT_READY_COVERAGE_GAP` due to `22` missing 5m bars in `03:00Z`–`04:45Z`).
- **Model Readiness on 25h Native Data:** `0/6` models ready for daily UTC fitting/scoring (`B0`–`B5` all properly fail closed; zero silent fallback or interpolation).

### 5.2 Deterministic Synthetic 90-Day Engineering Stability Check (`SYNTHETIC_FIXTURE` — NOT Real DEV / NOT OOS)
Evaluated on an in-memory 90-day synthetic 5m fixture (`25,921` bars, `56` daily anchors, `train_cutoff` at day 70) solely to verify numerical stability, purging, and JSON serialization parity across all 6 models. For EWMA, purged/embargo rows are passed only as chronological feature-state context; their targets are never fitted or scored:
- **`h = 1d`:** `train = 39`, `purged = 2`, `eval = 15`; all 6 models (`B0`–`B5`) fit deterministically with finite coefficients, `15/15` valid predictions, zero `NaN`/`Inf`, and bit-for-bit serialization round-trip parity.
- **`h = 3d`:** `train = 37`, `purged = 6` (overlapping 3-day targets + 3-day embargo strictly purged), `eval = 13`; all 6 models (`B0`–`B5`) fit deterministically with `13/13` valid predictions and exact serialization parity.

---

## 6. Offline Validation Tests (`65/65 PASS`)

All **65/65** tests pass in the final audit (`pytest -q` on `2026-12-06`):
- `tests/test_acceptance.py`: **22/22 PASS**
- `tests/test_audit_regressions.py`: **13/13 PASS**
- `tests/test_pit_research.py`: **6/6 PASS**
- `tests/test_deribit_n2.py`: **11/11 PASS**
- `tests/test_baselines_n3.py`: **13/13 PASS** (covering all 14 Section 8 requirements plus regression checks for fit-state EWMA continuation, strict provenance selection, homogeneous fit/split contracts, serialized-model fingerprint validation, and the train-mean insanity-filter rule).

The sealed `2026-12-04` record hash remains `6d43fae7b592af6219cd6d46111ac087e6c70c9ffca521aaa1fd4759dadcdeb0`. Read-only SQLite inspection refreshed only the ephemeral `manifest.db-shm`/empty `manifest.db-wal` sidecars; it did not modify `manifest.db`, raw blobs, configuration, or seals.

---

## 7. Remaining Prerequisites for Independent Evaluation (N4 / Future Prospective Study)

1. **Multi-Month Native-PIT Accumulation:** Fitting HAR-family models (`B2`–`B5`) on native-PIT 5m bars requires **30 calendar days** of feature warmup plus sufficient mature daily training observations (e.g., `>= 60`–`90` mature days) before prospective scoring can begin.
2. **Optional Historical 5m DEV Verification:** If historical 5-minute BTCUSDT klines for the authorized DEV span (`2020-12-01`–`2023-12-31`) are mounted locally, run an engineering-only fit strictly tagged `HISTORICAL_NON_NATIVE_PIT_DEV` (never touching burned `2026` data or relabeling `2024`–`2025` `QUASI_OOS` as fresh OOS).
3. **Separate Pre-Registered N4 Protocol:** Any future comparison of `Price-only (B0–B5)` vs `Price + Funding/OI` vs `Price + Funding/OI + Deribit IV/DVOL` must be prospectively registered with explicit power/MDE, fixed horizon/metric rules, and untouched prospective outcomes.

## 8. Method References Used for Definition Checks

- [Patton & Sheppard (2015), *Good Volatility, Bad Volatility*](https://doi.org/10.1162/REST_a_00503): the selected HAR-RS specification decomposes the daily lag into positive/negative realized semivariance while retaining weekly/monthly RV components.
- [Bollerslev, Patton & Quaedvlieg (2016), *Exploiting the Errors*](https://doi.org/10.1016/j.jeconom.2015.10.007): HARQ uses the `sqrt(RQ) × RV` measurement-error interaction; forecasts outside the train-target range are replaced by the unconditional train mean under the study's optional insanity filter.
