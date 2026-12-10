"""Strong price-only realized variance forecasting baselines (B0–B5) and evaluator (N3).

Models implemented (strictly price-only; zero Funding/OI/IV predictors permitted):
- B0 (LastRVModel): Persistence forecast using latest valid 1-day RV.
- B1 (EWMAModel): Fixed-decay (default lambda=0.94) strictly causal EWMA over contiguous daily RV.
- B2 (PureHARRVModel): Pure HAR-RV on 1/7/30 calendar days (distinct from legacy G0 v2.1a B0+leverage).
- B3 (HARRSModel): HAR-RS decomposing 1d RV into RS+ and RS- plus 7d/30d RV (Patton & Sheppard 2015).
- B4 (HARCJModel): HAR-CJ decomposing 1/7/30d RV into continuous C and nonnegative jump J (ABD 2007).
- B5 (HARQModel): HARQ with train-demeaned sqrt(RQ_1d) * RV_1d measurement-error interaction (BPQ 2016).

No ML frameworks, no hyperparameter tuning on test data, no confirmatory p-values.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import math
from typing import Any, Sequence

from pit_collector.config import canonical
from .features import FEATURE_NOT_READY_COVERAGE_GAP, FEATURE_NOT_READY_INSUFFICIENT_HISTORY, FEATURE_READY
from .targets import DAY_MS, ForecastRow

ALLOWED_PRICE_ONLY_FEATURES = frozenset({
    "rv_1d", "rv_7d", "rv_30d",
    "rs_pos_1d", "rs_neg_1d",
    "bv_1d", "c_1d", "c_7d", "c_30d",
    "j_1d", "j_7d", "j_30d",
    "rq_1d", "sqrt_rq_1d",
})

DEFAULT_EWMA_DECAY = 0.94
DEFAULT_FORECAST_FLOOR = 1e-12
DEFAULT_RIDGE_EPS = 1e-12


def _quantile_sorted(vals: list[float], q: float) -> float:
    if not vals:
        raise ValueError("Cannot compute quantile of empty list")
    idx = max(0, min(len(vals) - 1, int(math.floor(q * (len(vals) - 1)))))
    return vals[idx]


def _solve_linear_system(a: list[list[float]], b: list[float]) -> list[float]:
    """Deterministic Gaussian elimination with partial pivoting for small p x p normal equations."""
    n = len(b)
    mat = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(mat[r][col]))
        if abs(mat[pivot][col]) < 1e-30:
            raise ValueError(f"Singular design matrix at column {col}")
        if pivot != col:
            mat[col], mat[pivot] = mat[pivot], mat[col]
        piv_val = mat[col][col]
        for j in range(col, n + 1):
            mat[col][j] /= piv_val
        for r in range(n):
            if r == col:
                continue
            factor = mat[r][col]
            if factor != 0.0:
                for j in range(col, n + 1):
                    mat[r][j] -= factor * mat[col][j]
    return [mat[i][n] for i in range(n)]


def _fit_ols_deterministic(
    x_rows: list[list[float]],
    y_vals: list[float],
    *,
    ridge_alpha: float = 0.0,
) -> list[float]:
    """Fit intercept + slopes via exact normal equations (intercept is unpenalized)."""
    n = len(x_rows)
    if n == 0 or len(y_vals) != n:
        raise ValueError("Empty or misaligned training arrays")
    p = len(x_rows[0]) + 1  # +1 for intercept
    if n < p and ridge_alpha <= 0.0:
        raise ValueError(f"Insufficient training rows ({n}) for {p} parameters")

    design = [[1.0] + row for row in x_rows]
    xtx = [[0.0] * p for _ in range(p)]
    xty = [0.0] * p
    for row, y in zip(design, y_vals):
        for i in range(p):
            ri = row[i]
            xty[i] += ri * y
            for j in range(i, p):
                xtx[i][j] += ri * row[j]
    for i in range(p):
        for j in range(i):
            xtx[i][j] = xtx[j][i]

    # Try pure OLS if ridge_alpha == 0; if rank-deficient (e.g. zero-jump synthetic regime),
    # apply minimal deterministic ridge on slope diagonals only.
    if ridge_alpha > 0.0:
        for i in range(1, p):
            xtx[i][i] += ridge_alpha
        return _solve_linear_system(xtx, xty)
    try:
        return _solve_linear_system(xtx, xty)
    except ValueError:
        for i in range(1, p):
            xtx[i][i] += DEFAULT_RIDGE_EPS
        return _solve_linear_system(xtx, xty)


def _validate_train_rows(rows: Sequence[ForecastRow], required_keys: tuple[str, ...]) -> list[ForecastRow]:
    for key in required_keys:
        if key not in ALLOWED_PRICE_ONLY_FEATURES:
            raise ValueError(f"Non-price-only predictor rejected by N3 contract: {key}")
    if rows:
        contracts = {
            (r.horizon_days, r.stream_id, r.source_dataset_id, r.source_provenance)
            for r in rows
        }
        if len(contracts) != 1:
            raise ValueError("Training rows must have one horizon, stream, dataset, and provenance")
    valid: list[ForecastRow] = []
    for r in rows:
        if r.feature_available_at is not None and r.feature_available_at > r.decision_at:
            raise ValueError("PIT violation: feature_available_at exceeds decision_at")
        if r.target_observed_at is not None and r.target_observed_at < r.target_end:
            raise ValueError("PIT violation: target marked observed before its window ended")
        if r.target_observed_at is not None and r.target_observed_at <= r.decision_at:
            raise ValueError("PIT violation: future target must mature after decision_at")
        if r.target_value is None or not math.isfinite(r.target_value) or r.target_value <= 0.0:
            continue
        if r.target_observed_at is None:
            continue
        if any(r.features.get(k) is None or not math.isfinite(float(r.features[k])) for k in required_keys):
            continue
        valid.append(r)
    valid.sort(key=lambda r: (r.decision_at, r.target_start, r.target_end))
    return valid


def _row_feature_readiness(row: ForecastRow, required_keys: tuple[str, ...]) -> tuple[bool, str]:
    missing_keys = [k for k in required_keys if row.features.get(k) is None]
    if not missing_keys:
        return True, FEATURE_READY
    # Infer exact not-ready reason from window statuses
    need_windows = set()
    for k in missing_keys:
        if k.endswith("_30d"):
            need_windows.add("30d")
        elif k.endswith("_7d"):
            need_windows.add("7d")
        else:
            need_windows.add("1d")
    sts = {row.feature_statuses.get(w, FEATURE_NOT_READY_INSUFFICIENT_HISTORY) for w in need_windows}
    if FEATURE_NOT_READY_COVERAGE_GAP in sts:
        return False, FEATURE_NOT_READY_COVERAGE_GAP
    return False, FEATURE_NOT_READY_INSUFFICIENT_HISTORY


@dataclass(frozen=True)
class ForecastPrediction:
    model_id: str
    decision_at: int
    horizon_days: int
    stream_id: str
    raw_prediction: float | None
    prediction: float | None
    status: str
    clamped: bool = False
    detail: str = ""


class BaseVolatilityModel:
    model_id: str = ""
    model_name: str = ""
    required_features: tuple[str, ...] = ()

    def __init__(self, *, forecast_floor: float = DEFAULT_FORECAST_FLOOR):
        self.forecast_floor = float(forecast_floor)
        self.fitted = False
        self.horizon_days: int | None = None
        self.stream_id: str | None = None
        self.source_dataset_id: str | None = None
        self.source_provenance: str | None = None
        self.n_train_rows: int = 0
        self.train_cutoff_ms: int | None = None
        self.train_y_min: float | None = None
        self.train_y_max: float | None = None
        self.train_y_mean: float | None = None
        self.coefficients: dict[str, float] = {}

    def _record_fit_meta(self, valid_rows: list[ForecastRow]) -> None:
        ys = sorted(float(r.target_value) for r in valid_rows if r.target_value is not None)
        self.n_train_rows = len(valid_rows)
        self.horizon_days = valid_rows[0].horizon_days if valid_rows else None
        self.stream_id = valid_rows[0].stream_id if valid_rows else None
        self.source_dataset_id = valid_rows[0].source_dataset_id if valid_rows else None
        self.source_provenance = valid_rows[0].source_provenance if valid_rows else None
        self.train_cutoff_ms = max(r.target_observed_at for r in valid_rows if r.target_observed_at is not None) if valid_rows else None
        if ys:
            self.train_y_min = ys[0]
            self.train_y_max = ys[-1]
            self.train_y_mean = sum(ys) / len(ys)
            self.forecast_floor = max(DEFAULT_FORECAST_FLOOR, _quantile_sorted(ys, 0.01))
        self.fitted = True

    def model_fingerprint(self) -> str:
        payload = self.to_dict()
        payload.pop("model_fingerprint", None)
        return hashlib.sha256(canonical(payload)).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        d = {
            "model_id": self.model_id,
            "model_name": self.model_name,
            "required_features": list(self.required_features),
            "fitted": self.fitted,
            "horizon_days": self.horizon_days,
            "stream_id": self.stream_id,
            "source_dataset_id": self.source_dataset_id,
            "source_provenance": self.source_provenance,
            "n_train_rows": self.n_train_rows,
            "train_cutoff_ms": self.train_cutoff_ms,
            "forecast_floor": self.forecast_floor,
            "train_y_min": self.train_y_min,
            "train_y_max": self.train_y_max,
            "train_y_mean": self.train_y_mean,
            "coefficients": dict(self.coefficients),
        }
        d["model_fingerprint"] = hashlib.sha256(canonical(d)).hexdigest()
        return d

    def fit(self, train_rows: Sequence[ForecastRow]) -> "BaseVolatilityModel":
        raise NotImplementedError

    def predict_row(self, row: ForecastRow) -> ForecastPrediction:
        raise NotImplementedError

    def predict(self, rows: Sequence[ForecastRow]) -> list[ForecastPrediction]:
        return [self.predict_row(r) for r in rows]

    def _validate_prediction_contract(self, row: ForecastRow) -> None:
        if not self.fitted:
            return
        actual = (row.horizon_days, row.stream_id, row.source_dataset_id, row.source_provenance)
        expected = (self.horizon_days, self.stream_id, self.source_dataset_id, self.source_provenance)
        if actual != expected:
            raise ValueError(f"Prediction row contract {actual} does not match fitted model {expected}")


class LastRVModel(BaseVolatilityModel):
    """B0 — Persistence forecast using latest valid 1-day realized variance."""
    model_id = "B0"
    model_name = "Last-RV Persistence"
    required_features = ("rv_1d",)

    def fit(self, train_rows: Sequence[ForecastRow]) -> "LastRVModel":
        valid = _validate_train_rows(train_rows, self.required_features)
        if not valid:
            raise ValueError("B0 requires at least one valid mature training row")
        self.coefficients = {"rv_1d": 1.0}
        self._record_fit_meta(valid)
        return self

    def predict_row(self, row: ForecastRow) -> ForecastPrediction:
        self._validate_prediction_contract(row)
        ok, st = _row_feature_readiness(row, self.required_features)
        if not ok:
            return ForecastPrediction(self.model_id, row.decision_at, row.horizon_days, row.stream_id, None, None, st)
        raw = float(row.features["rv_1d"])
        pred = max(raw, self.forecast_floor)
        return ForecastPrediction(
            self.model_id, row.decision_at, row.horizon_days, row.stream_id,
            raw, pred, FEATURE_READY, clamped=(pred != raw),
        )


class EWMAModel(BaseVolatilityModel):
    """B1 — Fixed-decay strictly causal EWMA over contiguous daily RV sequence."""
    model_id = "B1"
    model_name = "EWMA Fixed Decay"
    required_features = ("rv_1d",)

    def __init__(self, *, decay: float = DEFAULT_EWMA_DECAY, min_days: int = 1, forecast_floor: float = DEFAULT_FORECAST_FLOOR):
        super().__init__(forecast_floor=forecast_floor)
        if not (0.0 < decay < 1.0):
            raise ValueError("EWMA decay must be strictly inside (0, 1)")
        if min_days < 1:
            raise ValueError("min_days must be >= 1")
        self.decay = float(decay)
        self.min_days = int(min_days)
        self.ewma_state: float | None = None
        self.ewma_last_day_anchor: int | None = None
        self.ewma_run_len: int = 0

    def fit(self, train_rows: Sequence[ForecastRow]) -> "EWMAModel":
        valid = _validate_train_rows(train_rows, self.required_features)
        if not valid:
            raise ValueError("B1 requires at least one valid mature training row")
        state: float | None = None
        previous_anchor: int | None = None
        run_len = 0
        for row in sorted(valid, key=lambda r: r.decision_at):
            anchor = (row.decision_at // DAY_MS) * DAY_MS
            rv = float(row.features["rv_1d"])
            if state is None or previous_anchor is None or anchor - previous_anchor != DAY_MS:
                state = rv
                run_len = 1
            else:
                state = self.decay * state + (1.0 - self.decay) * rv
                run_len += 1
            previous_anchor = anchor
        self.ewma_state = state
        self.ewma_last_day_anchor = previous_anchor
        self.ewma_run_len = run_len
        self.coefficients = {"decay": self.decay}
        self._record_fit_meta(valid)
        return self

    def predict_series(self, rows: Sequence[ForecastRow]) -> list[ForecastPrediction]:
        """Strictly causal recursion across chronological daily ForecastRows.

        - Never looks forward; never bridges gaps in the daily RV sequence.
        - If a day is missing `rv_1d` (gap), resets recursion cleanly and reports not-ready
          for that day rather than forward-filling or interpolating.
        """
        ordered = sorted(rows, key=lambda r: r.decision_at)
        out: list[ForecastPrediction] = []
        use_fitted_state = bool(
            ordered
            and self.fitted
            and self.ewma_last_day_anchor is not None
            and (ordered[0].decision_at // DAY_MS) * DAY_MS > self.ewma_last_day_anchor
        )
        state = self.ewma_state if use_fitted_state else None
        prev_day_anchor = self.ewma_last_day_anchor if use_fitted_state else None
        run_len = self.ewma_run_len if use_fitted_state else 0
        gap_pending = False

        for r in ordered:
            self._validate_prediction_contract(r)
            ok, st = _row_feature_readiness(r, self.required_features)
            day_anchor = (r.decision_at // DAY_MS) * DAY_MS
            if not ok:
                state = None
                prev_day_anchor = day_anchor
                run_len = 0
                gap_pending = True
                out.append(ForecastPrediction(self.model_id, r.decision_at, r.horizon_days, r.stream_id, None, None, st))
                continue
            rv = float(r.features["rv_1d"])
            discontinuity = prev_day_anchor is not None and (day_anchor - prev_day_anchor) != DAY_MS
            if state is None or prev_day_anchor is None or discontinuity:
                state = rv
                run_len = 1
            else:
                state = self.decay * state + (1.0 - self.decay) * rv
                run_len += 1
            prev_day_anchor = day_anchor
            if gap_pending or discontinuity:
                gap_pending = False
                out.append(
                    ForecastPrediction(
                        self.model_id, r.decision_at, r.horizon_days, r.stream_id,
                        None, None, FEATURE_NOT_READY_COVERAGE_GAP,
                        detail="EWMA recursion reset after a non-contiguous daily gap",
                    )
                )
            elif run_len < self.min_days:
                out.append(
                    ForecastPrediction(
                        self.model_id, r.decision_at, r.horizon_days, r.stream_id,
                        None, None, FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
                        detail=f"contiguous EWMA run length {run_len} < min_days {self.min_days}",
                    )
                )
            else:
                pred = max(state, self.forecast_floor)
                out.append(
                    ForecastPrediction(
                        self.model_id, r.decision_at, r.horizon_days, r.stream_id,
                        state, pred, FEATURE_READY, clamped=(pred != state),
                    )
                )
        return out

    def predict(self, rows: Sequence[ForecastRow]) -> list[ForecastPrediction]:
        return self.predict_series(rows)

    def predict_row(self, row: ForecastRow) -> ForecastPrediction:
        return self.predict_series([row])[0]

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        d["decay"] = self.decay
        d["min_days"] = self.min_days
        d["ewma_state"] = self.ewma_state
        d["ewma_last_day_anchor"] = self.ewma_last_day_anchor
        d["ewma_run_len"] = self.ewma_run_len
        d.pop("model_fingerprint", None)
        d["model_fingerprint"] = hashlib.sha256(canonical(d)).hexdigest()
        return d


class _LinearHARBase(BaseVolatilityModel):
    def __init__(self, *, ridge_alpha: float = 0.0, forecast_floor: float = DEFAULT_FORECAST_FLOOR):
        super().__init__(forecast_floor=forecast_floor)
        self.ridge_alpha = float(ridge_alpha)

    def _feature_vector(self, row: ForecastRow) -> list[float]:
        return [float(row.features[k]) for k in self.required_features]

    def _coef_names(self) -> list[str]:
        return ["intercept"] + list(self.required_features)

    def fit(self, train_rows: Sequence[ForecastRow]) -> "_LinearHARBase":
        valid = _validate_train_rows(train_rows, self.required_features)
        if len(valid) < len(self._coef_names()):
            raise ValueError(
                f"{self.model_id} requires at least {len(self._coef_names())} valid mature training rows, got {len(valid)}"
            )
        self._prepare_fit(valid)
        x_rows = [self._feature_vector(r) for r in valid]
        y_vals = [float(r.target_value) for r in valid]
        beta = _fit_ols_deterministic(x_rows, y_vals, ridge_alpha=self.ridge_alpha)
        self.coefficients = {name: float(val) for name, val in zip(self._coef_names(), beta)}
        self._record_fit_meta(valid)
        return self

    def _prepare_fit(self, valid_rows: list[ForecastRow]) -> None:
        return None

    def predict_row(self, row: ForecastRow) -> ForecastPrediction:
        if not self.fitted:
            raise RuntimeError(f"{self.model_id} must be fitted before predict")
        self._validate_prediction_contract(row)
        ok, st = _row_feature_readiness(row, self.required_features)
        if not ok:
            return ForecastPrediction(self.model_id, row.decision_at, row.horizon_days, row.stream_id, None, None, st)
        vec = self._feature_vector(row)
        names = self._coef_names()
        raw = self.coefficients["intercept"] + sum(self.coefficients[n] * v for n, v in zip(names[1:], vec))
        pred, clamped, detail = self._postprocess_prediction(raw)
        return ForecastPrediction(
            self.model_id, row.decision_at, row.horizon_days, row.stream_id,
            raw, pred, FEATURE_READY, clamped=clamped, detail=detail,
        )

    def _postprocess_prediction(self, raw: float) -> tuple[float, bool, str]:
        if raw < self.forecast_floor:
            return self.forecast_floor, True, f"floored_below_min({self.forecast_floor:.3e})"
        return raw, False, ""

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        d["ridge_alpha"] = self.ridge_alpha
        d.pop("model_fingerprint", None)
        d["model_fingerprint"] = hashlib.sha256(canonical(d)).hexdigest()
        return d


class PureHARRVModel(_LinearHARBase):
    """B2 — Pure HAR-RV (1/7/30 calendar days, NO leverage term; distinct from G0 v2.1a B0)."""
    model_id = "B2"
    model_name = "Pure HAR-RV (1/7/30 Calendar Days, No Leverage)"
    required_features = ("rv_1d", "rv_7d", "rv_30d")


class HARRSModel(_LinearHARBase):
    """B3 — HAR-RS with 1d positive/negative semivariance + 7d/30d RV (Patton & Sheppard 2015)."""
    model_id = "B3"
    model_name = "HAR-RS (Semivariance Decomposition)"
    required_features = ("rs_pos_1d", "rs_neg_1d", "rv_7d", "rv_30d")


class HARCJModel(_LinearHARBase):
    """B4 — HAR-CJ with continuous C and nonnegative jump J over 1/7/30 calendar days (ABD 2007)."""
    model_id = "B4"
    model_name = "HAR-CJ (Continuous + Jump Variation)"
    required_features = ("c_1d", "c_7d", "c_30d", "j_1d", "j_7d", "j_30d")


class HARQModel(_LinearHARBase):
    """B5 — HARQ with train-demeaned sqrt(RQ_1d) * RV_1d interaction (BPQ 2016)."""
    model_id = "B5"
    model_name = "HARQ (Realized Quarticity Interaction)"
    required_features = ("rv_1d", "sqrt_rq_1d", "rv_7d", "rv_30d")

    def __init__(
        self,
        *,
        ridge_alpha: float = 0.0,
        forecast_floor: float = DEFAULT_FORECAST_FLOOR,
        use_insanity_filter: bool = True,
    ):
        super().__init__(ridge_alpha=ridge_alpha, forecast_floor=forecast_floor)
        self.rq_train_mean: float = 0.0
        self.use_insanity_filter = bool(use_insanity_filter)

    def _prepare_fit(self, valid_rows: list[ForecastRow]) -> None:
        # Center sqrt(RQ_1d) strictly on the training set (zero test leakage).
        qs = [float(r.features["sqrt_rq_1d"]) for r in valid_rows]
        self.rq_train_mean = sum(qs) / float(len(qs))

    def _coef_names(self) -> list[str]:
        return ["intercept", "rv_1d", "rv_1d_x_sqrt_rq_1d_centered", "rv_7d", "rv_30d"]

    def _feature_vector(self, row: ForecastRow) -> list[float]:
        rv1 = float(row.features["rv_1d"])
        q1 = float(row.features["sqrt_rq_1d"])
        interaction = (q1 - self.rq_train_mean) * rv1
        return [rv1, interaction, float(row.features["rv_7d"]), float(row.features["rv_30d"])]

    def _postprocess_prediction(self, raw: float) -> tuple[float, bool, str]:
        # Study-style insanity filter: outside the train-target range, replace the
        # forecast with the unconditional train mean ("insanity" -> "ignorance").
        if (
            self.use_insanity_filter
            and self.train_y_min is not None
            and self.train_y_max is not None
            and self.train_y_mean is not None
        ):
            lo = max(self.forecast_floor, self.train_y_min)
            hi = self.train_y_max
            if raw < lo or raw > hi:
                replacement = max(self.forecast_floor, self.train_y_mean)
                return replacement, True, f"insanity_filter_to_train_mean(range=[{lo:.3e},{hi:.3e}])"
        return super()._postprocess_prediction(raw)

    def to_dict(self) -> dict[str, Any]:
        d = super().to_dict()
        d["rq_train_mean"] = self.rq_train_mean
        d["use_insanity_filter"] = self.use_insanity_filter
        d.pop("model_fingerprint", None)
        d["model_fingerprint"] = hashlib.sha256(canonical(d)).hexdigest()
        return d


MODEL_REGISTRY = {
    "B0": LastRVModel,
    "B1": EWMAModel,
    "B2": PureHARRVModel,
    "B3": HARRSModel,
    "B4": HARCJModel,
    "B5": HARQModel,
}


def model_from_dict(data: dict[str, Any]) -> BaseVolatilityModel:
    """Reconstruct a fitted baseline model deterministically from serialized JSON dict."""
    supplied_fingerprint = data.get("model_fingerprint")
    if supplied_fingerprint is not None:
        payload = dict(data)
        payload.pop("model_fingerprint", None)
        actual = hashlib.sha256(canonical(payload)).hexdigest()
        if actual != supplied_fingerprint:
            raise ValueError("Serialized model fingerprint mismatch")
    mid = data["model_id"]
    if mid not in MODEL_REGISTRY:
        raise ValueError(f"Unknown baseline model_id: {mid}")
    cls = MODEL_REGISTRY[mid]
    if mid == "B1":
        model = cls(decay=data["decay"], min_days=data.get("min_days", 1), forecast_floor=data["forecast_floor"])
        model.ewma_state = data.get("ewma_state")
        model.ewma_last_day_anchor = data.get("ewma_last_day_anchor")
        model.ewma_run_len = int(data.get("ewma_run_len", 0))
    elif mid == "B5":
        model = cls(
            ridge_alpha=data.get("ridge_alpha", 0.0),
            forecast_floor=data["forecast_floor"],
            use_insanity_filter=data.get("use_insanity_filter", True),
        )
        model.rq_train_mean = float(data["rq_train_mean"])
    elif issubclass(cls, _LinearHARBase):
        model = cls(ridge_alpha=data.get("ridge_alpha", 0.0), forecast_floor=data["forecast_floor"])
    else:
        model = cls(forecast_floor=data["forecast_floor"])
    model.fitted = bool(data["fitted"])
    model.horizon_days = data.get("horizon_days")
    model.stream_id = data.get("stream_id")
    model.source_dataset_id = data.get("source_dataset_id")
    model.source_provenance = data.get("source_provenance")
    model.n_train_rows = int(data["n_train_rows"])
    model.train_cutoff_ms = data.get("train_cutoff_ms")
    model.train_y_min = data.get("train_y_min")
    model.train_y_max = data.get("train_y_max")
    model.train_y_mean = data.get("train_y_mean")
    model.coefficients = {k: float(v) for k, v in data["coefficients"].items()}
    return model


def qlike_loss(
    target: float,
    forecast: float,
    *,
    forecast_floor: float = DEFAULT_FORECAST_FLOOR,
) -> float:
    """Deterministic QLIKE loss: y/y_hat - ln(y/y_hat) - 1.

    Explicit policy:
    - Rejects non-positive or non-finite realized target variance (`target <= 0` -> ValueError).
    - Floors forecast at `forecast_floor > 0` (`y_hat = max(forecast, forecast_floor)`).
    """
    if forecast_floor <= 0.0 or not math.isfinite(forecast_floor):
        raise ValueError("forecast_floor must be strictly positive and finite")
    if target is None or not math.isfinite(target) or target <= 0.0:
        raise ValueError(f"Invalid realized variance target for QLIKE (must be > 0 and finite): {target}")
    if forecast is None or not math.isfinite(forecast):
        raise ValueError(f"Invalid forecast for QLIKE: {forecast}")
    y_hat = max(float(forecast), float(forecast_floor))
    ratio = float(target) / y_hat
    return ratio - math.log(ratio) - 1.0


@dataclass(frozen=True)
class EvaluationSummary:
    model_id: str
    horizon_days: int | None
    total_requested_count: int
    valid_target_count: int
    missing_or_not_ready_count: int
    invalid_target_count: int
    coverage_rate: float
    mse: float | None
    mae: float | None
    qlike: float | None
    forecast_floor: float
    zero_target_policy: str = "REJECT_NON_POSITIVE_TARGETS"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_forecasts(
    rows: Sequence[ForecastRow],
    predictions: Sequence[ForecastPrediction],
    *,
    forecast_floor: float = DEFAULT_FORECAST_FLOOR,
) -> EvaluationSummary:
    """Reusable deterministic evaluation metrics (MSE, MAE, QLIKE, coverage); no p-values."""
    if len(rows) != len(predictions):
        raise ValueError("rows and predictions must have identical length")
    total = len(rows)
    model_id = predictions[0].model_id if predictions else "UNKNOWN"
    horizon = rows[0].horizon_days if rows else None

    sq_errs: list[float] = []
    abs_errs: list[float] = []
    qlikes: list[float] = []
    missing_cnt = 0
    invalid_target_cnt = 0

    for row, pred in zip(rows, predictions):
        if row.decision_at != pred.decision_at:
            raise ValueError("Misaligned decision_at between ForecastRow and ForecastPrediction")
        if row.horizon_days != pred.horizon_days or row.stream_id != pred.stream_id:
            raise ValueError("Misaligned horizon or stream between ForecastRow and ForecastPrediction")
        if pred.model_id != model_id:
            raise ValueError("Predictions contain mixed model IDs")
        if pred.status != FEATURE_READY or pred.prediction is None or row.target_value is None:
            missing_cnt += 1
            continue
        y = float(row.target_value)
        if not math.isfinite(y) or y <= 0.0:
            invalid_target_cnt += 1
            continue
        yh = float(pred.prediction)
        if not math.isfinite(yh):
            missing_cnt += 1
            continue
        err = yh - y
        sq_errs.append(err * err)
        abs_errs.append(abs(err))
        qlikes.append(qlike_loss(y, yh, forecast_floor=forecast_floor))

    valid = len(qlikes)
    cov = (valid / total) if total > 0 else 0.0
    return EvaluationSummary(
        model_id=model_id,
        horizon_days=horizon,
        total_requested_count=total,
        valid_target_count=valid,
        missing_or_not_ready_count=missing_cnt,
        invalid_target_count=invalid_target_cnt,
        coverage_rate=cov,
        mse=(sum(sq_errs) / valid) if valid else None,
        mae=(sum(abs_errs) / valid) if valid else None,
        qlike=(sum(qlikes) / valid) if valid else None,
        forecast_floor=float(forecast_floor),
    )
