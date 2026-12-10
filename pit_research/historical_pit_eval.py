"""HAR-RV Parallel Historical PIT Replay, Predictive & Economic Evaluation, and Phase F Candidates.

Read-only historical research engine strictly isolated from:
- D:\\pit_forward_forecasts (live forward HAR-RV ledger, frozen artifacts, warmup, runtime)
- D:\\pit_forward_evidence  (running 11-stream Native-PIT collector)
- E:\\pit_forward_backup    (collector backup)

Reuses existing `pit_research` contracts (`compute_daily_realized_metrics`, `load_binance_5m_archive`,
`verify_archive_checksum`, `build_binance_monthly_urls`, `load_frozen_har_rv_artifact`, `qlike_loss`,
`PureHARRVModel`, `LastRVModel`, `EWMAModel`, `purged_chronological_split`) with zero trading or
live execution.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import random
import sqlite3
from typing import Any, Callable, Sequence

import httpx

from pit_collector.config import canonical, parse_stamp, stamp, utc_ms
from .baselines import (
    DEFAULT_EWMA_DECAY,
    DEFAULT_FORECAST_FLOOR,
    DEFAULT_RIDGE_EPS,
    _fit_ols_deterministic,
    _quantile_sorted,
    qlike_loss,
)
from .dataset import FIVE_MIN_MS, ObservationRecord
from .features import FEATURE_READY
from .forward_har import (
    FORBIDDEN_COLLECTOR_ROOTS,
    TARGET_START_OFFSET_MS,
    load_frozen_har_rv_artifact,
)
from .historical import (
    ArchiveProvenanceRecord,
    BINANCE_VISION_BASE_URL,
    HISTORICAL_ASSUMED_OFFSET_MS,
    _guard_outside_evidence_roots,
    build_binance_monthly_urls,
    download_monthly_archives,
    historical_assumed_available_at_ms,
    iter_year_months,
    load_binance_5m_archive,
    parse_official_checksum,
    verify_archive_checksum,
)
from .targets import BARS_PER_DAY, DAY_MS, compute_daily_realized_metrics

# Explicit PIT provenance tiers (Phase B)
PIT_VERIFIED = "PIT_VERIFIED"
PIT_RECONSTRUCTED = "PIT_RECONSTRUCTED"
PIT_UNVERIFIED = "PIT_UNVERIFIED"

# Explicit OOS eligibility tiers (Phase C)
OOS_ELIGIBLE = "OOS_ELIGIBLE"
DIAGNOSTIC_ONLY = "DIAGNOSTIC_ONLY"
BLOCKED = "BLOCKED"

# Isolated forbidden paths: never write into live forward runtime/ledger or collector roots
FORBIDDEN_PARALLEL_WRITE_ROOTS = FORBIDDEN_COLLECTOR_ROOTS + (
    Path(r"D:\pit_forward_forecasts"),
)

# Pre-registered lag sensitivity scenarios for PIT_RECONSTRUCTED 5m klines
REPLAY_LAG_SCENARIOS_MS: dict[str, int] = {
    "LAG_75S_COLLECTOR_MIRROR": 75_000,   # Mirrors live hourly collector :01:15Z <= 00:05:00Z
    "LAG_15M_CONSERVATIVE": 15 * 60_000,  # 00:15:00Z > 00:05:00Z (forces 1-day stale fallback if strict)
    "LAG_60M_CONSERVATIVE": 60 * 60_000,  # 01:00:00Z > 00:05:00Z (forces 1-day stale fallback if strict)
}

# Pre-registered friction grid (one-way total fee + spread + slippage in bps)
FRICTION_GRID_BPS: tuple[float, ...] = (0.0, 5.0, 10.0, 20.0)
PRIMARY_FRICTION_BPS: float = 10.0

REPLAY_DDL = """
CREATE TABLE IF NOT EXISTS replay_forecasts (
    replay_key             TEXT PRIMARY KEY,
    model_id               TEXT NOT NULL,
    model_sha256           TEXT NOT NULL,
    model_fingerprint      TEXT NOT NULL,
    horizon_days           INTEGER NOT NULL CHECK (horizon_days IN (1, 3)),
    lag_scenario           TEXT NOT NULL,
    pit_class              TEXT NOT NULL CHECK (pit_class IN ('PIT_VERIFIED', 'PIT_RECONSTRUCTED', 'PIT_UNVERIFIED')),
    window_tag             TEXT NOT NULL,
    as_of_utc              TEXT NOT NULL,
    event_time_utc         TEXT NOT NULL,
    published_at_utc       TEXT NOT NULL,
    observed_at_utc        TEXT,
    available_at_utc       TEXT NOT NULL,
    ingested_at_utc        TEXT NOT NULL,
    target_start_utc       TEXT NOT NULL,
    target_end_utc         TEXT NOT NULL,
    rv_1d                  REAL NOT NULL,
    rv_7d                  REAL NOT NULL,
    rv_30d                 REAL NOT NULL,
    rv_hat                 REAL NOT NULL CHECK (rv_hat > 0.0),
    raw_rv_hat             REAL NOT NULL,
    clamped                INTEGER NOT NULL CHECK (clamped IN (0, 1)),
    realized_rv            REAL,
    target_mature          INTEGER NOT NULL CHECK (target_mature IN (0, 1)),
    target_status          TEXT NOT NULL,
    qlike                  REAL,
    fwd_return             REAL,
    fwd_return_delay5m     REAL,
    trail_ret_30d          REAL,
    CHECK (available_at_utc <= as_of_utc AND as_of_utc <= target_start_utc)
);

CREATE INDEX IF NOT EXISTS idx_replay_lookup
ON replay_forecasts(model_id, horizon_days, lag_scenario, as_of_utc);
"""


# ---------------------------------------------------------------------------
# Phase B: Official Binance Vision Archive Downloader (2024-2026 Isolated)
# ---------------------------------------------------------------------------

def download_replay_um_5m_archives(
    year_months: Sequence[tuple[int, int]],
    archive_dir: Path | str,
    *,
    timeout_s: float = 30.0,
    client: httpx.Client | None = None,
    forbidden_roots: Sequence[Path | str] = FORBIDDEN_PARALLEL_WRITE_ROOTS,
) -> list[ArchiveProvenanceRecord]:
    """Reuse `download_monthly_archives` with explicit replay guard (allows 2024-2026 outside live roots)."""
    return download_monthly_archives(
        "um_kline_5m",
        year_months,
        archive_dir,
        max_allowed_year_month=None,
        forbidden_evidence_roots=forbidden_roots,
        timeout_s=timeout_s,
        client=client,
    )


def load_verified_5m_bar_index(
    archives: Sequence[ArchiveProvenanceRecord],
) -> tuple[dict[int, ObservationRecord], dict[int, float], dict[str, Any]]:
    """Load verified monthly `um_kline_5m` ZIP archives via `load_binance_5m_archive` verbatim."""
    bars_by_open: dict[int, ObservationRecord] = {}
    open_px_by_open: dict[int, float] = {}
    monthly_qa: list[dict[str, Any]] = []
    total_missing = 0
    total_dups = 0
    total_anomalous = 0

    for arc in sorted(archives, key=lambda a: (a.year, a.month)):
        recs, qa = load_binance_5m_archive(
            Path(arc.local_zip_path),
            Path(arc.local_checksum_path),
            stream_id=arc.stream_id,
            year=arc.year,
            month=arc.month,
            symbol=arc.symbol,
        )
        monthly_qa.append(qa)
        total_missing += int(qa["missing_bar_count"])
        total_dups += int(qa["duplicate_exact_count"]) + int(qa["duplicate_conflict_count"])
        total_anomalous += int(qa["unexpected_close_time_count"]) + int(qa["misaligned_5m_count"])
        for r in recs:
            ot = int(r.values["open_time_ms"])
            bars_by_open[ot] = r
            open_px_by_open[ot] = float(r.values["open"])

    arc_digests = [
        {"ym": f"{a.year:04d}-{a.month:02d}", "sha256": a.computed_zip_sha256, "bytes": a.byte_size}
        for a in sorted(archives, key=lambda a: (a.year, a.month))
    ]
    summary = {
        "archive_count": len(archives),
        "first_ym": arc_digests[0]["ym"] if arc_digests else None,
        "last_ym": arc_digests[-1]["ym"] if arc_digests else None,
        "total_valid_bars": len(bars_by_open),
        "total_missing_bars": total_missing,
        "total_duplicate_timestamps": total_dups,
        "total_anomalous_close_times": total_anomalous,
        "archives_bundle_sha256": hashlib.sha256(canonical(arc_digests)).hexdigest(),
        "monthly_qa": monthly_qa,
    }
    return bars_by_open, open_px_by_open, summary


# ---------------------------------------------------------------------------
# Phase B/C: Independent Historical PIT Replay Store & Window Classifier
# ---------------------------------------------------------------------------

def classify_historical_window(day_utc: str) -> str:
    """Map UTC decision date to authoritative exposure/contamination window tag."""
    if day_utc <= "2023-12-31":
        return "2020_2023_IN_SAMPLE_TRAIN_DEV"
    if day_utc <= "2025-12-31":
        return "2024_2025_POST_TRAIN_G0_QUASI_OOS"
    if day_utc <= "2026-07-31":
        return "2026_01_07_POST_TRAIN_G0_BURNED"
    if day_utc <= "2026-11-30":
        return "2026_08_11_POST_TRAIN_PRE_FREEZE_UNMODELED"
    return "2026_12_PLUS_RECENT"


def _compute_reconstructed_available_ms(close_time_ms: int, lag_scenario: str) -> int:
    if lag_scenario == "LAG_75S_COLLECTOR_MIRROR":
        return historical_assumed_available_at_ms(close_time_ms, "um_kline_5m")
    lag_ms = REPLAY_LAG_SCENARIOS_MS[lag_scenario]
    return (close_time_ms + 1) + lag_ms


class HistoricalReplayStore:
    """Isolated, idempotent SQLite store for historical PIT replay rows."""

    def __init__(self, db_path: Path | str, *, forbidden_roots: Sequence[Path | str] = FORBIDDEN_PARALLEL_WRITE_ROOTS):
        self.db_path = Path(db_path).resolve()
        _guard_outside_evidence_roots(self.db_path.parent, forbidden_roots)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.db_path), timeout=30.0)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode = WAL")
        self.db.execute("PRAGMA synchronous = FULL")
        self.db.executescript(REPLAY_DDL)
        self.db.commit()

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> "HistoricalReplayStore":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def upsert_idempotent_batch(self, rows: Sequence[dict[str, Any]]) -> tuple[int, int]:
        """Insert rows idempotently by `replay_key`; verify identical payload on resume (zero duplicates)."""
        cols = (
            "replay_key", "model_id", "model_sha256", "model_fingerprint",
            "horizon_days", "lag_scenario", "pit_class", "window_tag",
            "as_of_utc", "event_time_utc", "published_at_utc", "observed_at_utc",
            "available_at_utc", "ingested_at_utc", "target_start_utc", "target_end_utc",
            "rv_1d", "rv_7d", "rv_30d", "rv_hat", "raw_rv_hat", "clamped",
            "realized_rv", "target_mature", "target_status", "qlike",
            "fwd_return", "fwd_return_delay5m", "trail_ret_30d",
        )
        placeholders = ",".join("?" for _ in cols)
        inserted = 0
        skipped_existing = 0
        with self.db:
            for r in rows:
                ex = self.db.execute(
                    "SELECT rv_hat, realized_rv FROM replay_forecasts WHERE replay_key = ?",
                    (r["replay_key"],),
                ).fetchone()
                if ex is not None:
                    if not math.isclose(float(ex["rv_hat"]), float(r["rv_hat"]), rel_tol=1e-12, abs_tol=1e-15):
                        raise ValueError(f"Non-deterministic replay mismatch for key {r['replay_key']}")
                    skipped_existing += 1
                    continue
                self.db.execute(
                    f"INSERT INTO replay_forecasts ({','.join(cols)}) VALUES ({placeholders})",
                    tuple(r[c] for c in cols),
                )
                inserted += 1
        return inserted, skipped_existing

    def fetch_rows(
        self,
        *,
        model_id: str,
        horizon_days: int,
        lag_scenario: str = "LAG_75S_COLLECTOR_MIRROR",
        start_utc: str | None = None,
        end_utc: str | None = None,
    ) -> list[dict[str, Any]]:
        q = (
            "SELECT * FROM replay_forecasts "
            "WHERE model_id = ? AND horizon_days = ? AND lag_scenario = ?"
        )
        params: list[Any] = [model_id, horizon_days, lag_scenario]
        if start_utc is not None:
            q += " AND as_of_utc >= ?"
            params.append(start_utc)
        if end_utc is not None:
            q += " AND as_of_utc <= ?"
            params.append(end_utc)
        q += " ORDER BY as_of_utc ASC"
        return [dict(r) for r in self.db.execute(q, params).fetchall()]


def precompute_daily_metrics_table(
    bars_by_open: dict[int, ObservationRecord],
) -> dict[int, dict[str, Any]]:
    """Precompute exact daily realized metrics (`rv`, `rs_pos`, `rs_neg`, `bv`, `c`, `j`, `rq`, `day_ret`)
    for every UTC calendar day in `bars_by_open` using `compute_daily_realized_metrics` verbatim.
    """
    if not bars_by_open:
        return {}
    earliest = min(bars_by_open.keys())
    latest = max(bars_by_open.keys())
    first_day = ((earliest // DAY_MS) + 1) * DAY_MS
    last_day = (latest // DAY_MS) * DAY_MS

    out: dict[int, dict[str, Any]] = {}
    d = first_day
    while d <= last_day:
        dm, st, det = compute_daily_realized_metrics(bars_by_open, d, earliest_open_ms=earliest)
        if st == FEATURE_READY and dm is not None:
            # Causal daily log-return over the exact same 288 5m returns: close(d+23:55) / close(d-00:05)
            prev_anchor = bars_by_open[d - FIVE_MIN_MS]
            last_bar = bars_by_open[d + DAY_MS - FIVE_MIN_MS]
            day_log_ret = math.log(float(last_bar.values["close"]) / float(prev_anchor.values["close"]))
            out[d] = {
                "day_start_ms": d,
                "event_time_ms": int(last_bar.values["close_time_ms"]),
                "close_px": float(last_bar.values["close"]),
                "day_log_ret": day_log_ret,
                "rv": dm.rv,
                "rs_pos": dm.rs_pos,
                "rs_neg": dm.rs_neg,
                "bv": dm.bv,
                "c": dm.c_var,
                "j": dm.j_var,
                "rq": dm.rq,
                "sqrt_rq": dm.sqrt_rq,
            }
        d += DAY_MS
    return out


def compute_rolling_target_rv(
    bars_by_open: dict[int, ObservationRecord],
    *,
    target_start_ms: int,
    horizon_days: int,
    horizon_end_limit_ms: int,
) -> tuple[float | None, bool, str]:
    """Compute exact N5/N6 rolling 1D (288 returns) or 3D (864 returns, daily_mean_rv) target.

    Enforces maturity: target is mature iff `target_end_ms + 60_000 <= horizon_end_limit_ms`.
    """
    target_end_ms = target_start_ms + horizon_days * DAY_MS - 1
    if target_end_ms + 60_000 > horizon_end_limit_ms:
        return None, False, "TARGET_NOT_MATURE"
    earliest = min(bars_by_open.keys()) if bars_by_open else None
    day_rvs: list[float] = []
    for d in range(horizon_days):
        dm, st, _ = compute_daily_realized_metrics(
            bars_by_open, target_start_ms + d * DAY_MS, earliest_open_ms=earliest
        )
        if st != FEATURE_READY or dm is None:
            return None, True, st
        day_rvs.append(dm.rv)
    return sum(day_rvs) / float(horizon_days), True, FEATURE_READY


def run_frozen_historical_pit_replay(
    *,
    store: HistoricalReplayStore,
    bars_by_open: dict[int, ObservationRecord],
    open_px_by_open: dict[int, float],
    daily_table: dict[int, dict[str, Any]],
    artifact_1d_path: Path | str,
    artifact_3d_path: Path | str,
    start_day_utc: str,
    end_day_utc: str,
    ingested_at_utc: str,
    lag_scenarios: Sequence[str] = tuple(REPLAY_LAG_SCENARIOS_MS.keys()),
    pit_class: str = PIT_RECONSTRUCTED,
) -> dict[str, Any]:
    """Execute idempotent historical PIT replay for frozen 1D and 3D HAR-RV artifacts."""
    m1, a1 = load_frozen_har_rv_artifact(artifact_1d_path)
    m3, a3 = load_frozen_har_rv_artifact(artifact_3d_path)
    models = {1: (m1, a1), 3: (m3, a3)}

    latest_bar_close_ms = max(int(b.values["close_time_ms"]) for b in bars_by_open.values())
    horizon_end_limit_ms = latest_bar_close_ms + 60_000  # Last bar in archive is finalized

    cur = datetime.strptime(start_day_utc, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    end_dt = datetime.strptime(end_day_utc, "%Y-%m-%d").replace(tzinfo=timezone.utc)

    rows_to_persist: list[dict[str, Any]] = []
    skipped_missing_features = 0
    stats_by_scenario: dict[str, dict[str, int]] = {}

    for lag_scen in lag_scenarios:
        stats_by_scenario[lag_scen] = {"eligible_1d": 0, "eligible_3d": 0, "skipped_features": 0}
        d_iter = cur
        while d_iter <= end_dt:
            day_str = d_iter.strftime("%Y-%m-%d")
            cutoff_ms = int(d_iter.timestamp() * 1000)       # D 00:00:00.000Z
            as_of_ms = cutoff_ms + TARGET_START_OFFSET_MS    # D 00:05:00.000Z
            target_start_ms = as_of_ms

            # Strict PIT availability: select the most recent completed UTC day whose
            # reconstructed `available_at_ms <= as_of_ms`!
            # Under LAG_75S_COLLECTOR_MIRROR: day D-1 closes at D 00:00Z -> available D 00:01:15Z <= 00:05:00Z.
            # Under LAG_15M / LAG_60M: day D-1 becomes available AFTER 00:05:00Z -> strictly causal fallback to D-2!
            latest_eligible_day = cutoff_ms - DAY_MS
            while latest_eligible_day >= cutoff_ms - 3 * DAY_MS:
                entry = daily_table.get(latest_eligible_day)
                if entry is not None:
                    avail = _compute_reconstructed_available_ms(entry["event_time_ms"], lag_scen)
                    if avail <= as_of_ms:
                        break
                latest_eligible_day -= DAY_MS
            else:
                stats_by_scenario[lag_scen]["skipped_features"] += 1
                skipped_missing_features += 1
                d_iter += timedelta(days=1)
                continue

            # Require 30 contiguous eligible completed UTC days ending at `latest_eligible_day`
            rvs: list[float] = []
            ok_30 = True
            for k in range(30):
                ent = daily_table.get(latest_eligible_day - k * DAY_MS)
                if ent is None:
                    ok_30 = False
                    break
                rvs.append(ent["rv"])
            if not ok_30:
                stats_by_scenario[lag_scen]["skipped_features"] += 1
                skipped_missing_features += 1
                d_iter += timedelta(days=1)
                continue

            newest_ent = daily_table[latest_eligible_day]
            event_time_ms = newest_ent["event_time_ms"]
            published_at_ms = event_time_ms + 1
            available_at_ms = _compute_reconstructed_available_ms(event_time_ms, lag_scen)
            assert available_at_ms <= as_of_ms, "PIT violation: available_at_ms > as_of_ms"

            rv_1d = rvs[0]
            rv_7d = sum(rvs[:7]) / 7.0
            rv_30d = sum(rvs[:30]) / 30.0

            # Causal trailing 30d BTC simple return for regime diagnostics
            anchor_30_ent = daily_table.get(latest_eligible_day - 30 * DAY_MS)
            trail_ret_30d = (
                (newest_ent["close_px"] / anchor_30_ent["close_px"] - 1.0)
                if anchor_30_ent is not None
                else None
            )

            win_tag = classify_historical_window(day_str)

            for h in (1, 3):
                mdl, art = models[h]
                raw = (
                    float(mdl.coefficients["intercept"])
                    + float(mdl.coefficients["rv_1d"]) * rv_1d
                    + float(mdl.coefficients["rv_7d"]) * rv_7d
                    + float(mdl.coefficients["rv_30d"]) * rv_30d
                )
                pred = max(raw, float(mdl.forecast_floor))
                clamped = 1 if pred != raw else 0

                target_end_ms = target_start_ms + h * DAY_MS - 1
                realized_rv, mature, t_status = compute_rolling_target_rv(
                    bars_by_open,
                    target_start_ms=target_start_ms,
                    horizon_days=h,
                    horizon_end_limit_ms=horizon_end_limit_ms,
                )
                ql = (
                    qlike_loss(realized_rv, pred, forecast_floor=float(mdl.forecast_floor))
                    if (mature and t_status == FEATURE_READY and realized_rv is not None and realized_rv > 0.0)
                    else None
                )

                # Causal execution returns: enter at `00:05:00Z` bar OPEN, exit at `+h*24h` (`00:05:00Z`) bar OPEN
                entry_px = open_px_by_open.get(target_start_ms)
                exit_px = open_px_by_open.get(target_start_ms + h * DAY_MS)
                fwd_ret = (exit_px / entry_px - 1.0) if (entry_px and exit_px and mature) else None

                # Conservative +5m delayed execution return (`00:10:00Z` open -> `+h*24h` `00:10:00Z` open)
                e5_px = open_px_by_open.get(target_start_ms + FIVE_MIN_MS)
                x5_px = open_px_by_open.get(target_start_ms + h * DAY_MS + FIVE_MIN_MS)
                fwd_ret_d5 = (x5_px / e5_px - 1.0) if (e5_px and x5_px and mature) else None

                r_key = hashlib.sha256(
                    f"{art['artifact_sha256']}|{h}|{lag_scen}|{stamp(as_of_ms)}".encode("utf-8")
                ).hexdigest()

                rows_to_persist.append({
                    "replay_key": r_key,
                    "model_id": f"FROZEN_B2_HAR_RV_{h}D",
                    "model_sha256": art["artifact_sha256"],
                    "model_fingerprint": art["model_fingerprint"],
                    "horizon_days": h,
                    "lag_scenario": lag_scen,
                    "pit_class": pit_class,
                    "window_tag": win_tag,
                    "as_of_utc": stamp(as_of_ms),
                    "event_time_utc": stamp(event_time_ms),
                    "published_at_utc": stamp(published_at_ms),
                    "observed_at_utc": None,  # Never fabricate native observation timestamp!
                    "available_at_utc": stamp(available_at_ms),
                    "ingested_at_utc": ingested_at_utc,
                    "target_start_utc": stamp(target_start_ms),
                    "target_end_utc": stamp(target_end_ms),
                    "rv_1d": rv_1d,
                    "rv_7d": rv_7d,
                    "rv_30d": rv_30d,
                    "rv_hat": pred,
                    "raw_rv_hat": raw,
                    "clamped": clamped,
                    "realized_rv": realized_rv,
                    "target_mature": 1 if mature else 0,
                    "target_status": t_status,
                    "qlike": ql,
                    "fwd_return": fwd_ret,
                    "fwd_return_delay5m": fwd_ret_d5,
                    "trail_ret_30d": trail_ret_30d,
                })
                stats_by_scenario[lag_scen][f"eligible_{h}d"] += 1

            d_iter += timedelta(days=1)

    inserted, skipped = store.upsert_idempotent_batch(rows_to_persist)
    return {
        "total_rows_generated": len(rows_to_persist),
        "inserted_rows": inserted,
        "skipped_existing_idempotent_rows": skipped,
        "skipped_missing_features": skipped_missing_features,
        "stats_by_scenario": stats_by_scenario,
    }


# ---------------------------------------------------------------------------
# Phase D: Statistical Predictive Evaluation (Block Bootstrap, HAC DM, N_eff)
# ---------------------------------------------------------------------------

def _rank_array(vals: Sequence[float]) -> list[float]:
    n = len(vals)
    indexed = sorted(enumerate(vals), key=lambda x: x[1])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_r = 0.5 * (i + j) + 1.0
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg_r
        i = j + 1
    return ranks


def _pearson(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    n = len(xs)
    if n < 3:
        return None
    mx = sum(xs) / n
    my = sum(ys) / n
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if vx <= 0.0 or vy <= 0.0:
        return None
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return cov / math.sqrt(vx * vy)


def _spearman(xs: Sequence[float], ys: Sequence[float]) -> float | None:
    if len(xs) < 3:
        return None
    return _pearson(_rank_array(xs), _rank_array(ys))


def newey_west_hac_variance(series: Sequence[float], max_lag: int) -> tuple[float, float]:
    """Return `(long_run_var_of_mean, n_eff)` using Bartlett-weighted Newey-West HAC."""
    n = len(series)
    if n < 3:
        return 0.0, float(n)
    mu = sum(series) / n
    centered = [x - mu for x in series]
    gamma0 = sum(c * c for c in centered) / n
    if gamma0 <= 0.0:
        return 0.0, float(n)
    lrv = gamma0
    lag_cap = min(max_lag, n - 2)
    for k in range(1, lag_cap + 1):
        w = 1.0 - (k / float(lag_cap + 1))
        gk = sum(centered[t] * centered[t - k] for t in range(k, n)) / n
        lrv += 2.0 * w * gk
    lrv = max(lrv, 1e-30)
    n_eff = max(1.0, min(float(n), n * (gamma0 / lrv)))
    return lrv / n, n_eff


def dm_hac_test(loss_model: Sequence[float], loss_base: Sequence[float], *, max_lag: int) -> dict[str, Any]:
    """Diebold-Mariano paired loss differential (`d = L_model - L_base`; negative favors model)."""
    diffs = [a - b for a, b in zip(loss_model, loss_base)]
    n = len(diffs)
    if n < 5:
        return {"n": n, "mean_diff": None, "hac_se": None, "t_stat": None, "p_two_sided": None, "n_eff": float(n)}
    mean_d = sum(diffs) / n
    var_mean, n_eff = newey_west_hac_variance(diffs, max_lag=max_lag)
    se = math.sqrt(max(var_mean, 1e-30))
    t_stat = mean_d / se
    # Normal two-sided p-value (exact erfc)
    p_two = math.erfc(abs(t_stat) / math.sqrt(2.0))
    return {
        "n": n,
        "mean_diff": mean_d,
        "hac_se": se,
        "t_stat": t_stat,
        "p_two_sided": p_two,
        "n_eff": n_eff,
    }


def circular_block_bootstrap_ci(
    values: Sequence[float],
    *,
    block_len: int,
    n_boot: int = 2000,
    seed: int = 20261210,
) -> dict[str, Any]:
    """Circular moving-block bootstrap preserving serial dependence (1D & overlapping 3D)."""
    n = len(values)
    if n < 5:
        return {"mean": None, "ci95_low": None, "ci95_high": None, "block_len": block_len, "n_boot": 0}
    rng = random.Random(seed)
    b_len = max(1, min(block_len, n))
    n_blocks = (n + b_len - 1) // b_len
    means: list[float] = []
    for _ in range(n_boot):
        s = 0.0
        cnt = 0
        for _ in range(n_blocks):
            start = rng.randrange(n)
            take = min(b_len, n - cnt)
            for j in range(take):
                s += values[(start + j) % n]
            cnt += take
        means.append(s / n)
    means.sort()
    lo_idx = int(math.floor(0.025 * (n_boot - 1)))
    hi_idx = int(math.ceil(0.975 * (n_boot - 1)))
    return {
        "mean": sum(values) / n,
        "ci95_low": means[lo_idx],
        "ci95_high": means[hi_idx],
        "block_len": b_len,
        "n_boot": n_boot,
    }


def compute_rv_metrics(
    y_true: Sequence[float],
    y_pred: Sequence[float],
    prev_rv: Sequence[float],
    *,
    forecast_floor: float,
    horizon_days: int,
) -> dict[str, Any]:
    """Comprehensive continuous realized-variance predictive metrics with serial-safe uncertainty."""
    n = len(y_true)
    if n == 0:
        return {"n": 0}
    ql_vec = [qlike_loss(y, p, forecast_floor=forecast_floor) for y, p in zip(y_true, y_pred)]
    err_vec = [p - y for y, p in zip(y_true, y_pred)]
    abs_vec = [abs(e) for e in err_vec]
    sq_vec = [e * e for e in err_vec]
    log_y = [math.log(max(y, 1e-12)) for y in y_true]
    log_p = [math.log(max(p, 1e-12)) for p in y_pred]
    log_err = [lp - ly for ly, lp in zip(log_y, log_p)]

    # Volatility-change directional accuracy: sign(rv_hat - rv_prev) vs sign(rv_true - rv_prev)
    dir_hits = 0
    dir_n = 0
    for y, p, rv0 in zip(y_true, y_pred, prev_rv):
        dy = y - rv0
        dp = p - rv0
        if dy != 0.0 and dp != 0.0:
            dir_n += 1
            if (dy > 0.0 and dp > 0.0) or (dy < 0.0 and dp < 0.0):
                dir_hits += 1

    # Mincer-Zarnowitz OLS: y_true = alpha + beta * y_pred
    mz_alpha, mz_beta, mz_r2 = None, None, None
    if n >= 5:
        try:
            b_mz = _fit_ols_deterministic([[p] for p in y_pred], list(y_true), ridge_alpha=0.0)
            mz_alpha, mz_beta = float(b_mz[0]), float(b_mz[1])
            my = sum(y_true) / n
            sst = sum((y - my) ** 2 for y in y_true)
            ssr = sum((y - (mz_alpha + mz_beta * p)) ** 2 for y, p in zip(y_true, y_pred))
            mz_r2 = 1.0 - (ssr / sst) if sst > 0.0 else None
        except ValueError:
            pass

    sorted_err = sorted(err_vec)
    block_len = 10 if horizon_days == 1 else 15
    hac_lag = 5 if horizon_days == 1 else 8
    _, n_eff = newey_west_hac_variance(ql_vec, max_lag=hac_lag)

    return {
        "n": n,
        "n_eff_qlike": round(n_eff, 2),
        "qlike": sum(ql_vec) / n,
        "qlike_boot_ci": circular_block_bootstrap_ci(ql_vec, block_len=block_len),
        "mse": sum(sq_vec) / n,
        "rmse": math.sqrt(sum(sq_vec) / n),
        "mae": sum(abs_vec) / n,
        "log_rv_rmse": math.sqrt(sum(e * e for e in log_err) / n),
        "log_rv_mae": sum(abs(e) for e in log_err) / n,
        "pearson_level": _pearson(y_true, y_pred),
        "pearson_log": _pearson(log_y, log_p),
        "spearman_rank": _spearman(y_true, y_pred),
        "vol_change_directional_accuracy": (dir_hits / dir_n) if dir_n else None,
        "mincer_zarnowitz": {"alpha": mz_alpha, "beta": mz_beta, "r2": mz_r2},
        "residuals": {
            "mean_bias_pred_minus_true": sum(err_vec) / n,
            "median_bias": _quantile_sorted(sorted_err, 0.50),
            "p05": _quantile_sorted(sorted_err, 0.05),
            "p95": _quantile_sorted(sorted_err, 0.95),
            "mean_ratio_pred_over_true": sum(p / y for y, p in zip(y_true, y_pred)) / n,
        },
        "_qlike_vec": ql_vec,
    }


def build_causal_ewma_series(
    daily_table: dict[int, dict[str, Any]],
    *,
    decay: float = DEFAULT_EWMA_DECAY,
) -> dict[int, float]:
    """Strictly causal recursive EWMA variance series across contiguous UTC calendar days."""
    if not daily_table:
        return {}
    out: dict[int, float] = {}
    prev_day: int | None = None
    ewma_val: float | None = None
    for d in sorted(daily_table.keys()):
        rv = daily_table[d]["rv"]
        if ewma_val is None or prev_day is None or d - prev_day != DAY_MS:
            ewma_val = rv
        else:
            ewma_val = decay * ewma_val + (1.0 - decay) * rv
        out[d] = ewma_val
        prev_day = d
    return out


# ---------------------------------------------------------------------------
# Phase E: Pre-Registered Volatility-Targeting Economic Utility Engine
# ---------------------------------------------------------------------------

def evaluate_vol_target_strategy(
    *,
    dates_utc: Sequence[str],
    rv_hats: Sequence[float],
    fwd_returns: Sequence[float],
    sigma_target_daily: float,
    horizon_days: int,
    friction_bps: float,
    w_max: float = 1.0,
    static_weight: float | None = None,
) -> dict[str, Any]:
    """Evaluate pre-registered long-only volatility-managed BTC allocation with drift & friction accounting.

    - For 1D: rebalanced daily at `00:05:00Z` open.
    - For 3D: non-overlapping 3-day rebalance every 3rd slot (zero overlapping double-counting).
    - Exact intra-period weight drift accounting before computing turnover `|w_t - w_drifted_{t-1}|`.
    """
    step = horizon_days
    sel_idx = list(range(0, len(dates_utc), step))
    if not sel_idx:
        return {"n_periods": 0}

    cost_rate = friction_bps / 10_000.0
    periods_per_year = 365.0 / float(horizon_days)

    gross_rets: list[float] = []
    net_rets: list[float] = []
    weights: list[float] = []
    turnovers: list[float] = []
    fee_drags: list[float] = []

    w_prev_drifted = 0.0
    for idx in sel_idx:
        r_asset = float(fwd_returns[idx])
        if static_weight is not None:
            w_t = float(static_weight)
        else:
            sigma_hat = math.sqrt(max(float(rv_hats[idx]), 1e-12))
            w_t = max(0.0, min(w_max, sigma_target_daily / sigma_hat))

        turnover = abs(w_t - w_prev_drifted)
        fee = cost_rate * turnover
        g_ret = w_t * r_asset
        n_ret = g_ret - fee

        gross_rets.append(g_ret)
        net_rets.append(n_ret)
        weights.append(w_t)
        turnovers.append(turnover)
        fee_drags.append(fee)

        denom = 1.0 + g_ret
        w_prev_drifted = (w_t * (1.0 + r_asset) / denom) if denom > 1e-9 else 0.0

    n = len(net_rets)
    eq_gross = 1.0
    eq_net = 1.0
    peak_net = 1.0
    max_dd = 0.0
    for g, nr in zip(gross_rets, net_rets):
        eq_gross *= (1.0 + g)
        eq_net *= (1.0 + nr)
        if eq_net > peak_net:
            peak_net = eq_net
        dd = (peak_net - eq_net) / peak_net if peak_net > 0.0 else 0.0
        if dd > max_dd:
            max_dd = dd

    years = (n * horizon_days) / 365.0
    cagr_gross = (eq_gross ** (1.0 / years) - 1.0) if (years > 0.0 and eq_gross > 0.0) else -1.0
    cagr_net = (eq_net ** (1.0 / years) - 1.0) if (years > 0.0 and eq_net > 0.0) else -1.0

    mean_n = sum(net_rets) / n
    var_n = sum((r - mean_n) ** 2 for r in net_rets) / max(1, n - 1)
    sd_n = math.sqrt(max(var_n, 0.0))
    ann_vol = sd_n * math.sqrt(periods_per_year)
    ann_ret_arith = mean_n * periods_per_year
    sharpe = (ann_ret_arith / ann_vol) if ann_vol > 1e-12 else 0.0

    downside = [min(0.0, r) for r in net_rets]
    down_sd = math.sqrt(sum(d * d for d in downside) / max(1, n - 1)) * math.sqrt(periods_per_year)
    sortino = (ann_ret_arith / down_sd) if down_sd > 1e-12 else 0.0

    pos_sum = sum(r for r in net_rets if r > 0.0)
    neg_sum = abs(sum(r for r in net_rets if r < 0.0))
    profit_factor = (pos_sum / neg_sum) if neg_sum > 1e-12 else (float("inf") if pos_sum > 0.0 else 0.0)

    avg_w = sum(weights) / n
    exposure_adj_ann_ret = (ann_ret_arith / avg_w) if avg_w > 1e-9 else 0.0
    ann_turnover = sum(turnovers) / years if years > 0.0 else 0.0
    total_fee_drag = sum(fee_drags)
    trade_count = sum(1 for t in turnovers if t > 1e-6)
    _, n_eff = newey_west_hac_variance(net_rets, max_lag=5)

    # Annualized quadratic utility (Fleming-Kirby-Ostdiek 2001): E[r] - 0.5 * gamma * Var(r)
    fko_util = {
        f"gamma_{g}": ann_ret_arith - 0.5 * g * (ann_vol ** 2)
        for g in (2, 4, 6)
    }
    target_ann_vol = sigma_target_daily * math.sqrt(365.0)

    return {
        "n_periods": n,
        "horizon_days": horizon_days,
        "n_eff_returns": round(n_eff, 2),
        "friction_bps_one_way": friction_bps,
        "gross_cum_return": eq_gross - 1.0,
        "net_cum_return": eq_net - 1.0,
        "gross_cagr": cagr_gross,
        "net_cagr": cagr_net,
        "ann_arith_net_return": ann_ret_arith,
        "ann_vol": ann_vol,
        "target_ann_vol": target_ann_vol,
        "vol_tracking_abs_error": abs(ann_vol - target_ann_vol),
        "sharpe": sharpe,
        "sortino": sortino,
        "calmar": (cagr_net / max_dd) if max_dd > 1e-12 else 0.0,
        "max_drawdown": max_dd,
        "profit_factor": profit_factor if math.isfinite(profit_factor) else None,
        "avg_exposure": avg_w,
        "exposure_adjusted_ann_return": exposure_adj_ann_ret,
        "ann_turnover": ann_turnover,
        "total_fee_drag_sum": total_fee_drag,
        "trade_count": trade_count,
        "fko_utility_ann": fko_util,
        "_net_rets": net_rets,
    }


def bootstrap_sharpe_diff(
    rets_a: Sequence[float],
    rets_b: Sequence[float],
    *,
    periods_per_year: float,
    block_len: int = 10,
    n_boot: int = 2000,
    seed: int = 20261210,
) -> dict[str, Any]:
    """Circular moving-block bootstrap 95% CI on annualized Sharpe difference `Sharpe(A) - Sharpe(B)`."""
    n = len(rets_a)
    if n < 10 or len(rets_b) != n:
        return {"diff": None, "ci95_low": None, "ci95_high": None}

    def _sr(rs: Sequence[float]) -> float:
        m = sum(rs) / len(rs)
        v = sum((x - m) ** 2 for x in rs) / max(1, len(rs) - 1)
        sd = math.sqrt(max(v, 0.0))
        return (m / sd) * math.sqrt(periods_per_year) if sd > 1e-12 else 0.0

    obs = _sr(rets_a) - _sr(rets_b)
    rng = random.Random(seed)
    b_len = max(1, min(block_len, n))
    n_blocks = (n + b_len - 1) // b_len
    diffs: list[float] = []
    for _ in range(n_boot):
        sa: list[float] = []
        sb: list[float] = []
        for _ in range(n_blocks):
            st = rng.randrange(n)
            take = min(b_len, n - len(sa))
            for j in range(take):
                idx = (st + j) % n
                sa.append(rets_a[idx])
                sb.append(rets_b[idx])
        diffs.append(_sr(sa) - _sr(sb))
    diffs.sort()
    return {
        "diff": obs,
        "ci95_low": diffs[int(math.floor(0.025 * (n_boot - 1)))],
        "ci95_high": diffs[int(math.ceil(0.975 * (n_boot - 1)))],
        "block_len": b_len,
        "n_boot": n_boot,
    }


# ---------------------------------------------------------------------------
# Phase F: New Volatility Candidate Models (Log-HAR / Semi-Var / WLS-QLIKE)
# ---------------------------------------------------------------------------

@dataclass
class PhaseFCandidateRow:
    day_utc: str
    as_of_ms: int
    target_start_ms: int
    target_end_ms: int
    horizon_days: int
    features: dict[str, float]
    target_rv: float
    fwd_return: float | None


class LogSpaceHARModel:
    """Strictly positive Log-RV HAR model with train-only QLIKE-optimal multiplicative calibration.

    Fits `ln(RV_target) = b0 + sum_k b_k * x_k` via deterministic Ridge/OLS strictly on training data,
    then sets `c_cal = mean_train(RV_target / exp(y_hat))` (which minimizes in-sample QLIKE exactly
    over scale c > 0!). Mathematically guaranteed `rv_hat > 0` with zero negative raw predictions.
    """

    def __init__(self, candidate_id: str, feature_names: tuple[str, ...], ridge_alpha: float = 0.0):
        self.candidate_id = candidate_id
        self.feature_names = feature_names
        self.ridge_alpha = float(ridge_alpha)
        self.coefficients: dict[str, float] = {}
        self.cal_scale: float = 1.0
        self.forecast_floor: float = DEFAULT_FORECAST_FLOOR
        self.n_train: int = 0
        self.horizon_days: int | None = None

    def fit(self, rows: Sequence[PhaseFCandidateRow]) -> "LogSpaceHARModel":
        if not rows:
            raise ValueError("Empty training rows")
        self.horizon_days = rows[0].horizon_days
        x_rows = [[float(r.features[k]) for k in self.feature_names] for r in rows]
        y_raw = [float(r.target_rv) for r in rows]
        y_log = [math.log(max(y, 1e-12)) for y in y_raw]

        betas = _fit_ols_deterministic(x_rows, y_log, ridge_alpha=self.ridge_alpha)
        self.coefficients = {"intercept": float(betas[0])}
        for name, b in zip(self.feature_names, betas[1:]):
            self.coefficients[name] = float(b)

        # Train-only QLIKE-optimal multiplicative calibration: argmin_c sum(y/(c*e^yhat) - ln(y/(c*e^yhat)))
        ratios: list[float] = []
        for x, y in zip(x_rows, y_raw):
            lp = self.coefficients["intercept"] + sum(
                self.coefficients[k] * v for k, v in zip(self.feature_names, x)
            )
            lp = max(-25.0, min(5.0, lp))
            ratios.append(y / math.exp(lp))
        self.cal_scale = max(1e-6, sum(ratios) / len(ratios))
        self.forecast_floor = max(DEFAULT_FORECAST_FLOOR, _quantile_sorted(sorted(y_raw), 0.01))
        self.n_train = len(rows)
        return self

    def predict_one(self, features: dict[str, float]) -> float:
        lp = self.coefficients["intercept"] + sum(
            self.coefficients[k] * float(features[k]) for k in self.feature_names
        )
        lp = max(-25.0, min(5.0, lp))
        return max(self.forecast_floor, self.cal_scale * math.exp(lp))

    def to_artifact_dict(self, *, train_start_utc: str, train_end_utc: str, selection_meta: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "artifact_schema_version": "phase-f-candidate-v1",
            "candidate_id": self.candidate_id,
            "model_family": "LogSpaceHARModel_QLIKE_Calibrated",
            "horizon_days": self.horizon_days,
            "asset": "BTCUSDT",
            "stream_id": "um_kline_5m",
            "feature_names": list(self.feature_names),
            "ridge_alpha": self.ridge_alpha,
            "coefficients": dict(self.coefficients),
            "qlike_calibration_scale": self.cal_scale,
            "forecast_floor": self.forecast_floor,
            "n_train": self.n_train,
            "train_start_utc": train_start_utc,
            "train_end_utc": train_end_utc,
            "selection_meta": selection_meta,
        }
        payload["artifact_sha256"] = hashlib.sha256(canonical(payload)).hexdigest()
        return payload


class WLSQlikeHARModel:
    """Iteratively Reweighted Least Squares (Patton 2011) HAR-RV optimizing QLIKE in variance space."""

    def __init__(self, candidate_id: str, feature_names: tuple[str, ...], ridge_alpha: float = 0.0, n_iter: int = 8):
        self.candidate_id = candidate_id
        self.feature_names = feature_names
        self.ridge_alpha = float(ridge_alpha)
        self.n_iter = int(n_iter)
        self.coefficients: dict[str, float] = {}
        self.forecast_floor: float = DEFAULT_FORECAST_FLOOR
        self.n_train: int = 0
        self.horizon_days: int | None = None

    def fit(self, rows: Sequence[PhaseFCandidateRow]) -> "WLSQlikeHARModel":
        if not rows:
            raise ValueError("Empty training rows")
        self.horizon_days = rows[0].horizon_days
        x_rows = [[float(r.features[k]) for k in self.feature_names] for r in rows]
        y_raw = [float(r.target_rv) for r in rows]
        floor = max(DEFAULT_FORECAST_FLOOR, _quantile_sorted(sorted(y_raw), 0.01))
        self.forecast_floor = floor
        self.n_train = len(rows)

        # Initialize weights from 1 / rv_7d^2 (strictly causal feature scale) then IRLS with 1 / yhat^2
        weights = [1.0 / max(float(r.features["rv_7d"]), floor) ** 2 for r in rows]
        betas: list[float] = []
        p = len(self.feature_names) + 1
        for _ in range(self.n_iter):
            xtx = [[0.0] * p for _ in range(p)]
            xty = [0.0] * p
            for x, y, w in zip(x_rows, y_raw, weights):
                design = [1.0] + x
                for i in range(p):
                    wi = w * design[i]
                    xty[i] += wi * y
                    for j in range(i, p):
                        xtx[i][j] += wi * design[j]
            for i in range(p):
                for j in range(i):
                    xtx[i][j] = xtx[j][i]
            if self.ridge_alpha > 0.0:
                mean_w = sum(weights) / len(weights)
                for i in range(1, p):
                    xtx[i][i] += self.ridge_alpha * mean_w
            try:
                from .baselines import _solve_linear_system
                betas = _solve_linear_system(xtx, xty)
            except ValueError:
                for i in range(1, p):
                    xtx[i][i] += DEFAULT_RIDGE_EPS
                from .baselines import _solve_linear_system
                betas = _solve_linear_system(xtx, xty)
            # Update IRLS weights `1 / max(floor, yhat)^2`
            new_w: list[float] = []
            for x in x_rows:
                yh = betas[0] + sum(b * v for b, v in zip(betas[1:], x))
                yh = max(floor, yh)
                new_w.append(1.0 / (yh * yh))
            weights = new_w

        self.coefficients = {"intercept": float(betas[0])}
        for name, b in zip(self.feature_names, betas[1:]):
            self.coefficients[name] = float(b)
        return self

    def predict_one(self, features: dict[str, float]) -> float:
        raw = self.coefficients["intercept"] + sum(
            self.coefficients[k] * float(features[k]) for k in self.feature_names
        )
        return max(self.forecast_floor, raw)

    def to_artifact_dict(self, *, train_start_utc: str, train_end_utc: str, selection_meta: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "artifact_schema_version": "phase-f-candidate-v1",
            "candidate_id": self.candidate_id,
            "model_family": "WLSQlikeHARModel_Patton2011",
            "horizon_days": self.horizon_days,
            "asset": "BTCUSDT",
            "stream_id": "um_kline_5m",
            "feature_names": list(self.feature_names),
            "ridge_alpha": self.ridge_alpha,
            "coefficients": dict(self.coefficients),
            "forecast_floor": self.forecast_floor,
            "n_train": self.n_train,
            "train_start_utc": train_start_utc,
            "train_end_utc": train_end_utc,
            "selection_meta": selection_meta,
        }
        payload["artifact_sha256"] = hashlib.sha256(canonical(payload)).hexdigest()
        return payload


PHASE_F_SPECS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("C1_Log_HAR_RV", "log", ("log_rv_1d", "log_rv_7d", "log_rv_30d")),
    ("C2_Log_HAR_RV_Lev", "log", ("log_rv_1d", "log_rv_7d", "log_rv_30d", "neg_ret_1d", "neg_ret_7d")),
    ("C3_Log_HAR_RS", "log", ("log_rs_pos_1d", "log_rs_neg_1d", "log_rv_7d", "log_rv_30d")),
    ("C4_WLS_QLIKE_HAR", "wls", ("rv_1d", "rv_7d", "rv_30d")),
)
PHASE_F_RIDGE_GRID: tuple[float, ...] = (0.0, 0.1, 1.0, 10.0)


def build_phase_f_rows(
    bars_by_open: dict[int, ObservationRecord],
    open_px_by_open: dict[int, float],
    daily_table: dict[int, dict[str, Any]],
    *,
    horizon_days: int,
    start_day_utc: str,
    end_day_utc: str,
) -> list[PhaseFCandidateRow]:
    """Build strictly causal Phase F feature + matured target rows (`available_at <= as_of == target_start`)."""
    latest_close = max(int(b.values["close_time_ms"]) for b in bars_by_open.values())
    limit_ms = latest_close + 60_000
    cur = datetime.strptime(start_day_utc, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    end_dt = datetime.strptime(end_day_utc, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    eps = 1e-12
    out: list[PhaseFCandidateRow] = []

    while cur <= end_dt:
        cutoff_ms = int(cur.timestamp() * 1000)
        as_of_ms = cutoff_ms + TARGET_START_OFFSET_MS
        prev_day = cutoff_ms - DAY_MS
        ents: list[dict[str, Any]] = []
        ok = True
        for k in range(30):
            e = daily_table.get(prev_day - k * DAY_MS)
            if e is None:
                ok = False
                break
            ents.append(e)
        if ok:
            # Verify reconstructed availability <= as_of_ms
            avail = _compute_reconstructed_available_ms(ents[0]["event_time_ms"], "LAG_75S_COLLECTOR_MIRROR")
            assert avail <= as_of_ms
            realized, mature, st = compute_rolling_target_rv(
                bars_by_open, target_start_ms=as_of_ms, horizon_days=horizon_days, horizon_end_limit_ms=limit_ms
            )
            if mature and st == FEATURE_READY and realized is not None and realized > 0.0:
                rv_1d = ents[0]["rv"]
                rv_7d = sum(e["rv"] for e in ents[:7]) / 7.0
                rv_30d = sum(e["rv"] for e in ents[:30]) / 30.0
                ret_1d = ents[0]["day_log_ret"]
                ret_7d = sum(e["day_log_ret"] for e in ents[:7])
                e_px = open_px_by_open.get(as_of_ms)
                x_px = open_px_by_open.get(as_of_ms + horizon_days * DAY_MS)
                fwd_ret = (x_px / e_px - 1.0) if (e_px and x_px) else None

                out.append(
                    PhaseFCandidateRow(
                        day_utc=cur.strftime("%Y-%m-%d"),
                        as_of_ms=as_of_ms,
                        target_start_ms=as_of_ms,
                        target_end_ms=as_of_ms + horizon_days * DAY_MS - 1,
                        horizon_days=horizon_days,
                        features={
                            "rv_1d": rv_1d,
                            "rv_7d": rv_7d,
                            "rv_30d": rv_30d,
                            "log_rv_1d": math.log(max(rv_1d, eps)),
                            "log_rv_7d": math.log(max(rv_7d, eps)),
                            "log_rv_30d": math.log(max(rv_30d, eps)),
                            "log_rs_pos_1d": math.log(max(ents[0]["rs_pos"], eps)),
                            "log_rs_neg_1d": math.log(max(ents[0]["rs_neg"], eps)),
                            "neg_ret_1d": min(0.0, ret_1d),
                            "neg_ret_7d": min(0.0, ret_7d),
                        },
                        target_rv=realized,
                        fwd_return=fwd_ret,
                    )
                )
        cur += timedelta(days=1)
    return out


def _instantiate_phase_f(cid: str, kind: str, fnames: tuple[str, ...], alpha: float):
    if kind == "log":
        return LogSpaceHARModel(cid, fnames, ridge_alpha=alpha)
    return WLSQlikeHARModel(cid, fnames, ridge_alpha=alpha)


def run_phase_f_purged_selection_and_eval(
    rows: Sequence[PhaseFCandidateRow],
    *,
    horizon_days: int,
    frozen_preds_by_day: dict[str, float],
    ewma_preds_by_day: dict[str, float],
    frozen_floor: float,
    sigma_target_daily: float,
    output_dir: Path | str,
) -> dict[str, Any]:
    """Run purged/embargoed nested walk-forward selection on 2020-2023 ONLY, lock ONE winner
    per horizon, then evaluate ONCE on post-lock 2024-01-01..2026-11-30 (both locked & expanding WF).
    """
    out_dir = Path(output_dir).resolve()
    _guard_outside_evidence_roots(out_dir, FORBIDDEN_PARALLEL_WRITE_ROOTS)
    out_dir.mkdir(parents=True, exist_ok=True)

    # Inner purged CV splits strictly inside 2020-2023 (NEVER touches 2024-2026!)
    # Fold 1: train <= 2021-12-31 (purged: target_end < 2022-01-01) -> val 2022
    # Fold 2: train <= 2022-12-31 (purged: target_end < 2023-01-01) -> val 2023
    inner_cutoffs = [
        ("2022-01-01", "2022-12-31"),
        ("2023-01-01", "2023-12-31"),
    ]
    embargo_ms = horizon_days * DAY_MS

    cv_leaderboard: list[dict[str, Any]] = []
    for cid, kind, fnames in PHASE_F_SPECS:
        for alpha in PHASE_F_RIDGE_GRID:
            ql_all: list[float] = []
            fold_ql: dict[str, float] = {}
            for v_start_s, v_end_s in inner_cutoffs:
                v_start_ms = int(datetime.strptime(v_start_s, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
                v_end_ms = int(datetime.strptime(v_end_s, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000) + DAY_MS - 1
                # Strict label-interval purge: train row's target_end < v_start_ms
                tr = [r for r in rows if r.target_end_ms < v_start_ms]
                va = [r for r in rows if (v_start_ms + embargo_ms) <= r.as_of_ms <= v_end_ms]
                mdl = _instantiate_phase_f(cid, kind, fnames, alpha).fit(tr)
                f_losses = [
                    qlike_loss(r.target_rv, mdl.predict_one(r.features), forecast_floor=mdl.forecast_floor)
                    for r in va
                ]
                fold_ql[v_start_s[:4]] = sum(f_losses) / len(f_losses)
                ql_all.extend(f_losses)
            cv_leaderboard.append({
                "candidate_id": cid,
                "kind": kind,
                "feature_names": list(fnames),
                "ridge_alpha": alpha,
                "inner_cv_qlike": sum(ql_all) / len(ql_all),
                "inner_cv_n": len(ql_all),
                "fold_qlike": fold_ql,
            })

    cv_leaderboard.sort(key=lambda d: d["inner_cv_qlike"])
    winner_cfg = cv_leaderboard[0]

    # Lock winner on full purged 2020-2023 training window (target_end < 2024-01-01T00:00:00Z)
    cutoff_2024_ms = int(datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
    full_train = [r for r in rows if r.target_end_ms < cutoff_2024_ms]
    locked_winner = _instantiate_phase_f(
        winner_cfg["candidate_id"],
        winner_cfg["kind"],
        tuple(winner_cfg["feature_names"]),
        winner_cfg["ridge_alpha"],
    ).fit(full_train)

    art_dict = locked_winner.to_artifact_dict(
        train_start_utc=stamp(full_train[0].as_of_ms),
        train_end_utc=stamp(full_train[-1].as_of_ms),
        selection_meta={
            "selection_rule": "argmin_inner_purged_cv_qlike_2022_2023",
            "inner_cv_qlike": winner_cfg["inner_cv_qlike"],
            "inner_cv_n": winner_cfg["inner_cv_n"],
        },
    )
    art_path = out_dir / f"phase_f_candidate_{horizon_days}d_v1.json"
    art_path.write_text(json.dumps(art_dict, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n")

    # Single-shot post-lock evaluation on 2024-01-01 .. 2026-11-30 (matched to frozen_preds_by_day!)
    eval_rows = [
        r for r in rows
        if r.day_utc >= "2024-01-01" and r.day_utc in frozen_preds_by_day and r.day_utc in ewma_preds_by_day
    ]

    # (a) Static locked 2020-2023 fit predictions
    locked_preds = [locked_winner.predict_one(r.features) for r in eval_rows]

    # (b) Expanding annual purged walk-forward predictions (refit strictly before each year start)
    wf_preds: list[float] = []
    wf_models_by_year: dict[int, Any] = {}
    for yr in (2024, 2025, 2026):
        yr_start_ms = int(datetime(yr, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
        tr_yr = [r for r in rows if r.target_end_ms < yr_start_ms]
        wf_models_by_year[yr] = _instantiate_phase_f(
            winner_cfg["candidate_id"],
            winner_cfg["kind"],
            tuple(winner_cfg["feature_names"]),
            winner_cfg["ridge_alpha"],
        ).fit(tr_yr)
    for r in eval_rows:
        yr = int(r.day_utc[:4])
        wf_preds.append(wf_models_by_year[yr].predict_one(r.features))

    y_true = [r.target_rv for r in eval_rows]
    prev_rv = [r.features["rv_1d"] for r in eval_rows]
    frozen_preds = [frozen_preds_by_day[r.day_utc] for r in eval_rows]
    ewma_preds = [ewma_preds_by_day[r.day_utc] for r in eval_rows]

    hac_lag = 5 if horizon_days == 1 else 8
    block_len = 10 if horizon_days == 1 else 15

    m_locked = compute_rv_metrics(y_true, locked_preds, prev_rv, forecast_floor=locked_winner.forecast_floor, horizon_days=horizon_days)
    m_wf = compute_rv_metrics(y_true, wf_preds, prev_rv, forecast_floor=locked_winner.forecast_floor, horizon_days=horizon_days)
    m_frozen = compute_rv_metrics(y_true, frozen_preds, prev_rv, forecast_floor=frozen_floor, horizon_days=horizon_days)
    m_ewma = compute_rv_metrics(y_true, ewma_preds, prev_rv, forecast_floor=frozen_floor, horizon_days=horizon_days)

    dm_locked_vs_frozen = dm_hac_test(m_locked["_qlike_vec"], m_frozen["_qlike_vec"], max_lag=hac_lag)
    dm_locked_vs_ewma = dm_hac_test(m_locked["_qlike_vec"], m_ewma["_qlike_vec"], max_lag=hac_lag)
    dm_wf_vs_frozen = dm_hac_test(m_wf["_qlike_vec"], m_frozen["_qlike_vec"], max_lag=hac_lag)

    boot_locked_vs_frozen = circular_block_bootstrap_ci(
        [a - b for a, b in zip(m_locked["_qlike_vec"], m_frozen["_qlike_vec"])], block_len=block_len
    )
    boot_locked_vs_ewma = circular_block_bootstrap_ci(
        [a - b for a, b in zip(m_locked["_qlike_vec"], m_ewma["_qlike_vec"])], block_len=block_len
    )

    # Economic comparison on matched rows with non-null fwd_return at primary 10 bps friction
    econ_rows = [
        (r, lp, wp, fp, ep)
        for r, lp, wp, fp, ep in zip(eval_rows, locked_preds, wf_preds, frozen_preds, ewma_preds)
        if r.fwd_return is not None
    ]
    e_dates = [x[0].day_utc for x in econ_rows]
    e_rets = [float(x[0].fwd_return) for x in econ_rows]
    econ_locked = evaluate_vol_target_strategy(
        dates_utc=e_dates, rv_hats=[x[1] for x in econ_rows], fwd_returns=e_rets,
        sigma_target_daily=sigma_target_daily, horizon_days=horizon_days, friction_bps=PRIMARY_FRICTION_BPS,
    )
    econ_wf = evaluate_vol_target_strategy(
        dates_utc=e_dates, rv_hats=[x[2] for x in econ_rows], fwd_returns=e_rets,
        sigma_target_daily=sigma_target_daily, horizon_days=horizon_days, friction_bps=PRIMARY_FRICTION_BPS,
    )
    econ_frozen = evaluate_vol_target_strategy(
        dates_utc=e_dates, rv_hats=[x[3] for x in econ_rows], fwd_returns=e_rets,
        sigma_target_daily=sigma_target_daily, horizon_days=horizon_days, friction_bps=PRIMARY_FRICTION_BPS,
    )

    def _strip_private(d: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in d.items() if not k.startswith("_")}

    return {
        "horizon_days": horizon_days,
        "evaluation_provenance": "WALK_FORWARD_QUASI_OOS_DIAGNOSTIC_PIT_RECONSTRUCTED",
        "inner_cv_leaderboard_2022_2023": cv_leaderboard,
        "selected_winner": {
            "candidate_id": winner_cfg["candidate_id"],
            "ridge_alpha": winner_cfg["ridge_alpha"],
            "artifact_path": str(art_path),
            "artifact_sha256": art_dict["artifact_sha256"],
            "coefficients": art_dict["coefficients"],
            "forecast_floor": art_dict["forecast_floor"],
        },
        "post_lock_eval_period": {
            "start_day_utc": eval_rows[0].day_utc if eval_rows else None,
            "end_day_utc": eval_rows[-1].day_utc if eval_rows else None,
            "n_matched": len(eval_rows),
        },
        "predictive_post_lock": {
            "candidate_locked_2020_2023": _strip_private(m_locked),
            "candidate_expanding_wf": _strip_private(m_wf),
            "frozen_b2_har_rv": _strip_private(m_frozen),
            "ewma_094": _strip_private(m_ewma),
            "paired_qlike_locked_vs_frozen": {
                "dm_hac": dm_locked_vs_frozen,
                "boot_ci": boot_locked_vs_frozen,
            },
            "paired_qlike_locked_vs_ewma": {
                "dm_hac": dm_locked_vs_ewma,
                "boot_ci": boot_locked_vs_ewma,
            },
            "paired_qlike_expanding_wf_vs_frozen": {
                "dm_hac": dm_wf_vs_frozen,
            },
        },
        "economic_post_lock_10bps": {
            "candidate_locked_2020_2023": _strip_private(econ_locked),
            "candidate_expanding_wf": _strip_private(econ_wf),
            "frozen_b2_har_rv": _strip_private(econ_frozen),
        },
    }


# ---------------------------------------------------------------------------
# End-to-End Orchestrator: Phases B -> C -> D -> E -> F
# ---------------------------------------------------------------------------

def _strip_priv(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _strip_priv(v) for k, v in obj.items() if not k.startswith("_")}
    if isinstance(obj, list):
        return [_strip_priv(x) for x in obj]
    return obj


def run_full_parallel_evaluation(
    *,
    repo_root: Path | str = Path(r"D:\Workspaces\besttime-crypto-v2"),
    source_commit: str = "fd9ccaf8ad61b057ed04fd81a600035c1ef7428d",
    artifact_1d_path: Path | str = Path(r"D:\pit_forward_forecasts\models\har_rv_1d_frozen_v1.json"),
    artifact_3d_path: Path | str = Path(r"D:\pit_forward_forecasts\models\har_rv_3d_frozen_v1.json"),
    dev_archive_dir: Path | str = Path(r"D:\Workspaces\besttime-crypto-v2\pit_research_exports\n5_historical_dev\archives\um_kline_5m"),
    work_dir: Path | str = Path(r"D:\Workspaces\besttime-crypto-v2\pit_research_exports\har_rv_parallel_eval"),
) -> dict[str, Any]:
    """Execute Phases B, C, D, E, and F end-to-end on real verified 2020-2026 Binance Vision 5m archives."""
    repo = Path(repo_root).resolve()
    wdir = Path(work_dir).resolve()
    _guard_outside_evidence_roots(wdir, FORBIDDEN_PARALLEL_WRITE_ROOTS)
    wdir.mkdir(parents=True, exist_ok=True)

    run_utc = stamp(utc_ms())
    m1, a1 = load_frozen_har_rv_artifact(artifact_1d_path)
    m3, a3 = load_frozen_har_rv_artifact(artifact_3d_path)

    # 1. Load verified 2020-2023 DEV archives (read-only) & download verified 2024-01..2026-11 archives
    arcs_2020_2023 = download_replay_um_5m_archives(
        iter_year_months((2020, 1), (2023, 12)),
        Path(dev_archive_dir),
    )
    arcs_2024_2026 = download_replay_um_5m_archives(
        iter_year_months((2024, 1), (2026, 11)),
        wdir / "archives" / "um_kline_5m",
    )
    all_arcs = arcs_2020_2023 + arcs_2024_2026
    bars_by_open, open_px_by_open, data_qa = load_verified_5m_bar_index(all_arcs)
    daily_table = precompute_daily_metrics_table(bars_by_open)
    ewma_by_day = build_causal_ewma_series(daily_table, decay=DEFAULT_EWMA_DECAY)

    # Compute frozen 2020-2023 training diagnostics (median daily vol for pre-registered vol target,
    # and median rv_30d for causal High/Low vol regime split) — strictly ZERO 2024-2026 data!
    train_day_start = int(datetime(2020, 2, 1, tzinfo=timezone.utc).timestamp() * 1000)
    train_day_end = int(datetime(2023, 12, 30, tzinfo=timezone.utc).timestamp() * 1000)
    train_daily_vols = sorted(
        math.sqrt(daily_table[d]["rv"])
        for d in sorted(daily_table.keys())
        if train_day_start <= d <= train_day_end
    )
    sigma_target_daily = _quantile_sorted(train_daily_vols, 0.50)

    train_rv30s: list[float] = []
    for d in sorted(daily_table.keys()):
        if train_day_start <= d <= train_day_end:
            vals30 = [daily_table[d - k * DAY_MS]["rv"] for k in range(30) if (d - k * DAY_MS) in daily_table]
            if len(vals30) == 30:
                train_rv30s.append(sum(vals30) / 30.0)
    train_rv30_median = _quantile_sorted(sorted(train_rv30s), 0.50)

    # 2. Phase C: Lock OOS Eligibility manifest BEFORE computing any post-train evaluation metrics
    oos_eligibility = {
        "generated_at_utc": run_utc,
        "source_commit": source_commit,
        "frozen_models": {
            "1d": {
                "model_version": a1["model_version"],
                "artifact_sha256": a1["artifact_sha256"],
                "model_fingerprint": a1["model_fingerprint"],
                "frozen_training_start_utc": a1["frozen_training_start_utc"],
                "frozen_training_end_utc": a1["frozen_training_end_utc"],
                "n_train_rows": a1["n_train_rows"],
            },
            "3d": {
                "model_version": a3["model_version"],
                "artifact_sha256": a3["artifact_sha256"],
                "model_fingerprint": a3["model_fingerprint"],
                "frozen_training_start_utc": a3["frozen_training_start_utc"],
                "frozen_training_end_utc": a3["frozen_training_end_utc"],
                "n_train_rows": a3["n_train_rows"],
            },
        },
        "overall_historical_oos_classification": {
            "status": DIAGNOSTIC_ONLY,
            "clean": False,
            "use_for_promotion": False,
            "reason": (
                "All pre-2026-12 BTCUSDT historical data is registered QUASI_OOS or BURNED in "
                "G0_EXPOSURE_REGISTER_20261202.csv and relies on PIT_RECONSTRUCTED exchange archives "
                "(ARCHIVE_NOT_NATIVE_VINTAGE). 2020-2023 is in-sample training/DEV; 2024-01..2026-11 is "
                "genuinely post-training for frozen B2_Pure_HAR_RV (never fitted on 2024-2026), making "
                "it high-value empirical diagnostic evidence, but ineligible as clean promotion OOS. "
                "Phase F new candidate research is therefore triggered immediately."
            ),
        },
        "windows": [
            {
                "window_id": "2020_2023_IN_SAMPLE_TRAIN_DEV",
                "start_utc": "2020-02-01T00:05:00.000Z",
                "end_utc": "2023-12-31T00:05:00.000Z",
                "pit_class": PIT_RECONSTRUCTED,
                "oos_status": DIAGNOSTIC_ONLY,
                "clean": False,
                "use_for_promotion": False,
                "contamination": "IN_SAMPLE_TRAINING_AND_N5_N8_BASELINE_SELECTION",
            },
            {
                "window_id": "2024_2025_POST_TRAIN_G0_QUASI_OOS",
                "start_utc": "2024-01-01T00:05:00.000Z",
                "end_utc": "2025-12-31T00:05:00.000Z",
                "pit_class": PIT_RECONSTRUCTED,
                "oos_status": DIAGNOSTIC_ONLY,
                "clean": False,
                "use_for_promotion": False,
                "contamination": "POST_TRAINING_FOR_FROZEN_B2_BUT_EXPOSED_AS_G0_V2_1A_WF_VAL_AND_QUASI_OOS_IN_EXPOSURE_REGISTER",
            },
            {
                "window_id": "2026_01_07_POST_TRAIN_G0_BURNED",
                "start_utc": "2026-01-01T00:05:00.000Z",
                "end_utc": "2026-07-31T00:05:00.000Z",
                "pit_class": PIT_RECONSTRUCTED,
                "oos_status": DIAGNOSTIC_ONLY,
                "clean": False,
                "use_for_promotion": False,
                "contamination": "EXPLICITLY_MARKED_BURNED_INELIGIBLE_NO_RETUNING_IN_G0_EXPOSURE_REGISTER_20261202",
            },
            {
                "window_id": "2026_08_11_POST_TRAIN_PRE_FREEZE_UNMODELED",
                "start_utc": "2026-08-01T00:05:00.000Z",
                "end_utc": "2026-11-30T00:05:00.000Z",
                "pit_class": PIT_RECONSTRUCTED,
                "oos_status": DIAGNOSTIC_ONLY,
                "clean": False,
                "use_for_promotion": False,
                "contamination": "NEVER_MODELED_IN_G0_OR_N5_N8_BUT_PRE_FREEZE_INDIRECT_EXPOSURE_AND_PIT_RECONSTRUCTED",
            },
            {
                "window_id": "2026_12_10_PLUS_PROSPECTIVE_FORWARD",
                "start_utc": "2026-12-10T00:02:00.000Z",
                "end_utc": "OPEN_PROSPECTIVE",
                "pit_class": PIT_VERIFIED,
                "oos_status": OOS_ELIGIBLE,
                "clean": True,
                "use_for_promotion": True,
                "contamination": "NONE_PENDING_FIRST_FORWARD_SLOT",
            },
        ],
        "locked_pre_evaluation_policy": {
            "economic_policy_name": "CAUSAL_VOLATILITY_MANAGED_LONG_ONLY_BTC",
            "formula": "w_t = clip(sigma_target_daily / sqrt(rv_hat_t), 0.0, 1.0)",
            "sigma_target_daily": sigma_target_daily,
            "sigma_target_annualized_pct": round(sigma_target_daily * math.sqrt(365.0) * 100.0, 4),
            "sigma_target_calibration_source": "2020-02-01..2023-12-30 training median daily sqrt(rv_1d) ONLY (zero 2024-2026 data)",
            "w_max": 1.0,
            "execution_timestamp": "00:05:00.000Z bar OPEN (strictly after 00:00Z cutoff and <00:05Z forecast commit)",
            "delayed_execution_check": "00:10:00.000Z bar OPEN (+5m delay check)",
            "friction_grid_one_way_bps": list(FRICTION_GRID_BPS),
            "primary_friction_one_way_bps": PRIMARY_FRICTION_BPS,
            "vol_regime_threshold_rv30d": train_rv30_median,
            "trend_regime_thresholds_30d_ret": {"bull_gt": 0.05, "bear_lt": -0.05},
        },
        "trigger_phase_f_new_candidate_research": True,
    }
    oos_elig_sha = hashlib.sha256(canonical(oos_eligibility)).hexdigest()
    oos_eligibility["manifest_sha256"] = oos_elig_sha
    (repo / "har_rv_oos_eligibility.json").write_text(
        json.dumps(oos_eligibility, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )

    # 3. Phase B: Execute independent, idempotent Historical PIT Replay (plus resume idempotency verify!)
    replay_db_path = wdir / "har_rv_historical_replay.sqlite"
    with HistoricalReplayStore(replay_db_path) as store:
        replay_pass1 = run_frozen_historical_pit_replay(
            store=store,
            bars_by_open=bars_by_open,
            open_px_by_open=open_px_by_open,
            daily_table=daily_table,
            artifact_1d_path=artifact_1d_path,
            artifact_3d_path=artifact_3d_path,
            start_day_utc="2020-02-01",
            end_day_utc="2026-11-30",
            ingested_at_utc=run_utc,
            lag_scenarios=tuple(REPLAY_LAG_SCENARIOS_MS.keys()),
            pit_class=PIT_RECONSTRUCTED,
        )
        # Verify idempotent resume immediately (must insert 0 duplicates!)
        replay_pass2 = run_frozen_historical_pit_replay(
            store=store,
            bars_by_open=bars_by_open,
            open_px_by_open=open_px_by_open,
            daily_table=daily_table,
            artifact_1d_path=artifact_1d_path,
            artifact_3d_path=artifact_3d_path,
            start_day_utc="2024-01-01",
            end_day_utc="2024-01-31",
            ingested_at_utc=run_utc,
            lag_scenarios=("LAG_75S_COLLECTOR_MIRROR",),
            pit_class=PIT_RECONSTRUCTED,
        )
        assert replay_pass2["inserted_rows"] == 0, "Idempotent resume inserted duplicates!"

        replay_integrity = store.db.execute("PRAGMA integrity_check").fetchone()[0]
        total_replay_rows = store.db.execute("SELECT COUNT(*) FROM replay_forecasts").fetchone()[0]

        replay_manifest = {
            "generated_at_utc": run_utc,
            "source_commit": source_commit,
            "oos_eligibility_manifest_sha256": oos_elig_sha,
            "replay_db_path": str(replay_db_path),
            "replay_db_integrity_check": replay_integrity,
            "total_replay_rows": total_replay_rows,
            "idempotent_resume_verified": (replay_pass2["inserted_rows"] == 0 and replay_pass2["skipped_existing_idempotent_rows"] > 0),
            "frozen_models": oos_eligibility["frozen_models"],
            "pit_source_classification": [
                {
                    "source_id": "binance_vision_um_kline_5m_2020_2023",
                    "pit_class": PIT_RECONSTRUCTED,
                    "checksum_verified_count": len(arcs_2020_2023),
                    "archive_note": "Official Binance Vision monthly ZIP + .CHECKSUM (ARCHIVE_NOT_NATIVE_VINTAGE)",
                },
                {
                    "source_id": "binance_vision_um_kline_5m_2024_2026",
                    "pit_class": PIT_RECONSTRUCTED,
                    "checksum_verified_count": len(arcs_2024_2026),
                    "archive_note": "Official Binance Vision monthly ZIP + .CHECKSUM (ARCHIVE_NOT_NATIVE_VINTAGE)",
                },
                {
                    "source_id": "native_pit_collector_btc_native_pit_v1",
                    "pit_class": PIT_VERIFIED,
                    "archive_note": "Live 11-stream native capture active since 2026-12-08T05:43:26Z (<31d warmup, untouched)",
                },
            ],
            "lag_scenarios_ms": REPLAY_LAG_SCENARIOS_MS,
            "dataset_qa_summary": {k: v for k, v in data_qa.items() if k != "monthly_qa"},
            "replay_pass1": replay_pass1,
            "replay_pass2_idempotency_check": replay_pass2,
            "trading": "DISABLED",
        }
        replay_manifest["manifest_sha256"] = hashlib.sha256(canonical(replay_manifest)).hexdigest()
        (repo / "har_rv_historical_replay_manifest.json").write_text(
            json.dumps(replay_manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
        )

        # 4. Phase D: Predictive Evaluation (1D and 3D separately)
        pred_eval: dict[str, Any] = {
            "generated_at_utc": run_utc,
            "source_commit": source_commit,
            "oos_eligibility_status": DIAGNOSTIC_ONLY,
            "pit_class": PIT_RECONSTRUCTED,
            "archives_bundle_sha256": data_qa["archives_bundle_sha256"],
            "missing_5m_bars_total_2020_2026": data_qa["total_missing_bars"],
            "cross_asset_note": "Frozen models strictly contract BTCUSDT um_kline_5m; ETH/altcoins are OUT_OF_MODEL_CONTRACT.",
            "horizons": {},
        }

        # 5. Phase E: Economic Utility Evaluation (1D and 3D separately)
        econ_eval: dict[str, Any] = {
            "generated_at_utc": run_utc,
            "source_commit": source_commit,
            "oos_eligibility_status": DIAGNOSTIC_ONLY,
            "pit_class": PIT_RECONSTRUCTED,
            "policy": oos_eligibility["locked_pre_evaluation_policy"],
            "trading": "DISABLED",
            "horizons": {},
        }

        frozen_preds_by_h: dict[int, dict[str, float]] = {}
        ewma_preds_by_h: dict[int, dict[str, float]] = {}
        floors_by_h = {1: float(m1.forecast_floor), 3: float(m3.forecast_floor)}
        const_mean_by_h = {1: float(a1["serialized_model"]["train_y_mean"]), 3: float(a3["serialized_model"]["train_y_mean"])}

        for h in (1, 3):
            h_key = f"{h}d"
            hac_lag = 5 if h == 1 else 8
            block_len = 10 if h == 1 else 15
            floor_h = floors_by_h[h]
            const_h = const_mean_by_h[h]

            # Primary lag scenario rows
            all_h_rows = store.fetch_rows(model_id=f"FROZEN_B2_HAR_RV_{h}D", horizon_days=h, lag_scenario="LAG_75S_COLLECTOR_MIRROR")
            mature_rows = [r for r in all_h_rows if r["target_mature"] == 1 and r["target_status"] == FEATURE_READY and r["realized_rv"] is not None]
            post_train = [r for r in mature_rows if r["as_of_utc"] >= "2024-01-01T00:00:00.000Z"]
            in_sample = [r for r in mature_rows if r["as_of_utc"] < "2024-01-01T00:00:00.000Z"]

            def _eval_subset(sub: Sequence[dict[str, Any]]) -> dict[str, Any]:
                if not sub:
                    return {"n": 0}
                ys = [float(r["realized_rv"]) for r in sub]
                ps_har = [float(r["rv_hat"]) for r in sub]
                prevs = [float(r["rv_1d"]) for r in sub]
                ps_const = [const_h for _ in sub]
                ps_pers = [max(floor_h, float(r["rv_1d"])) for r in sub]
                ps_rv30 = [max(floor_h, float(r["rv_30d"])) for r in sub]
                ps_ewma = [
                    max(floor_h, ewma_by_day[parse_stamp(r["event_time_utc"]) - (DAY_MS - 1)])
                    for r in sub
                ]
                m_har = compute_rv_metrics(ys, ps_har, prevs, forecast_floor=floor_h, horizon_days=h)
                m_const = compute_rv_metrics(ys, ps_const, prevs, forecast_floor=floor_h, horizon_days=h)
                m_pers = compute_rv_metrics(ys, ps_pers, prevs, forecast_floor=floor_h, horizon_days=h)
                m_ewma = compute_rv_metrics(ys, ps_ewma, prevs, forecast_floor=floor_h, horizon_days=h)
                m_rv30 = compute_rv_metrics(ys, ps_rv30, prevs, forecast_floor=floor_h, horizon_days=h)

                comps = {}
                for bname, bm in (
                    ("constant_climatology", m_const),
                    ("persistence_last_rv", m_pers),
                    ("ewma_094", m_ewma),
                    ("trailing_30d_mean_rv", m_rv30),
                ):
                    diffs = [a - b for a, b in zip(m_har["_qlike_vec"], bm["_qlike_vec"])]
                    comps[f"frozen_har_vs_{bname}"] = {
                        "delta_qlike_mean": sum(diffs) / len(diffs),
                        "delta_qlike_boot_ci": circular_block_bootstrap_ci(diffs, block_len=block_len),
                        "dm_hac": dm_hac_test(m_har["_qlike_vec"], bm["_qlike_vec"], max_lag=hac_lag),
                        "delta_rmse": m_har["rmse"] - bm["rmse"],
                        "delta_mae": m_har["mae"] - bm["mae"],
                    }

                return _strip_priv({
                    "n": len(sub),
                    "start_as_of_utc": sub[0]["as_of_utc"],
                    "end_as_of_utc": sub[-1]["as_of_utc"],
                    "clamped_count": sum(int(r["clamped"]) for r in sub),
                    "frozen_har_rv": m_har,
                    "baselines": {
                        "constant_climatology": m_const,
                        "persistence_last_rv": m_pers,
                        "ewma_094": m_ewma,
                        "trailing_30d_mean_rv": m_rv30,
                    },
                    "paired_comparisons_qlike_negative_favors_har": comps,
                })

            # Save lookup maps for Phase F matched comparison
            frozen_preds_by_h[h] = {r["as_of_utc"][:10]: float(r["rv_hat"]) for r in post_train}
            ewma_preds_by_h[h] = {
                r["as_of_utc"][:10]: max(floor_h, ewma_by_day[parse_stamp(r["event_time_utc"]) - (DAY_MS - 1)])
                for r in post_train
            }

            # Sub-period & regime breakdowns on post-training 2024-01-01..2026-11-30
            by_period = {
                "2024": _eval_subset([r for r in post_train if r["as_of_utc"].startswith("2024-")]),
                "2025": _eval_subset([r for r in post_train if r["as_of_utc"].startswith("2025-")]),
                "2026_01_07_BURNED": _eval_subset([r for r in post_train if r["window_tag"] == "2026_01_07_POST_TRAIN_G0_BURNED"]),
                "2026_08_11_PRE_FREEZE_UNMODELED": _eval_subset([r for r in post_train if r["window_tag"] == "2026_08_11_POST_TRAIN_PRE_FREEZE_UNMODELED"]),
            }
            by_trend = {
                "bull_ret30d_gt_5pct": _eval_subset([r for r in post_train if r["trail_ret_30d"] is not None and r["trail_ret_30d"] > 0.05]),
                "bear_ret30d_lt_neg5pct": _eval_subset([r for r in post_train if r["trail_ret_30d"] is not None and r["trail_ret_30d"] < -0.05]),
                "sideways_ret30d_within_5pct": _eval_subset([r for r in post_train if r["trail_ret_30d"] is not None and -0.05 <= r["trail_ret_30d"] <= 0.05]),
            }
            by_vol = {
                "high_vol_rv30d_gt_train_med": _eval_subset([r for r in post_train if float(r["rv_30d"]) > train_rv30_median]),
                "low_vol_rv30d_le_train_med": _eval_subset([r for r in post_train if float(r["rv_30d"]) <= train_rv30_median]),
            }

            # PIT_RECONSTRUCTED lag sensitivity across all 3 scenarios on post-train 2024-01..2026-11
            lag_sens = {}
            for lsc in REPLAY_LAG_SCENARIOS_MS:
                l_rows = [
                    r for r in store.fetch_rows(model_id=f"FROZEN_B2_HAR_RV_{h}D", horizon_days=h, lag_scenario=lsc)
                    if r["target_mature"] == 1 and r["target_status"] == FEATURE_READY and r["realized_rv"] is not None
                    and r["as_of_utc"] >= "2024-01-01T00:00:00.000Z"
                ]
                lm = compute_rv_metrics(
                    [float(r["realized_rv"]) for r in l_rows],
                    [float(r["rv_hat"]) for r in l_rows],
                    [float(r["rv_1d"]) for r in l_rows],
                    forecast_floor=floor_h,
                    horizon_days=h,
                )
                lag_sens[lsc] = {
                    "n": lm["n"],
                    "qlike": lm["qlike"],
                    "rmse": lm["rmse"],
                    "mae": lm["mae"],
                    "mean_bias": lm["residuals"]["mean_bias_pred_minus_true"],
                }

            pred_eval["horizons"][h_key] = {
                "post_training_2024_2026_pooled": _eval_subset(post_train),
                "in_sample_2020_2023_reference": _eval_subset(in_sample),
                "by_period": by_period,
                "by_trend_regime": by_trend,
                "by_vol_regime": by_vol,
                "pit_reconstructed_lag_sensitivity": lag_sens,
            }

            # Phase E: Economic evaluation on post-training 2024-01..2026-11 rows with valid causal open->open return
            econ_sub = [r for r in post_train if r["fwd_return"] is not None]
            e_dates = [r["as_of_utc"][:10] for r in econ_sub]
            e_rets = [float(r["fwd_return"]) for r in econ_sub]
            e_rets_d5 = [float(r["fwd_return_delay5m"]) for r in econ_sub if r["fwd_return_delay5m"] is not None]
            e_har = [float(r["rv_hat"]) for r in econ_sub]
            e_pers = [max(floor_h, float(r["rv_1d"])) for r in econ_sub]
            e_ewma = [max(floor_h, ewma_by_day[parse_stamp(r["event_time_utc"]) - (DAY_MS - 1)]) for r in econ_sub]
            e_rv30 = [max(floor_h, float(r["rv_30d"])) for r in econ_sub]

            # Primary 10 bps friction run to extract exact average exposure for Matched-Exposure B&H
            har_primary = evaluate_vol_target_strategy(
                dates_utc=e_dates, rv_hats=e_har, fwd_returns=e_rets,
                sigma_target_daily=sigma_target_daily, horizon_days=h, friction_bps=PRIMARY_FRICTION_BPS,
            )
            matched_w = har_primary["avg_exposure"]

            strat_by_friction = {}
            for fb in FRICTION_GRID_BPS:
                s_har = evaluate_vol_target_strategy(
                    dates_utc=e_dates, rv_hats=e_har, fwd_returns=e_rets,
                    sigma_target_daily=sigma_target_daily, horizon_days=h, friction_bps=fb,
                )
                s_bh = evaluate_vol_target_strategy(
                    dates_utc=e_dates, rv_hats=e_har, fwd_returns=e_rets,
                    sigma_target_daily=sigma_target_daily, horizon_days=h, friction_bps=fb, static_weight=1.0,
                )
                s_bh_matched = evaluate_vol_target_strategy(
                    dates_utc=e_dates, rv_hats=e_har, fwd_returns=e_rets,
                    sigma_target_daily=sigma_target_daily, horizon_days=h, friction_bps=fb, static_weight=matched_w,
                )
                s_cash = evaluate_vol_target_strategy(
                    dates_utc=e_dates, rv_hats=e_har, fwd_returns=e_rets,
                    sigma_target_daily=sigma_target_daily, horizon_days=h, friction_bps=fb, static_weight=0.0,
                )
                s_pers = evaluate_vol_target_strategy(
                    dates_utc=e_dates, rv_hats=e_pers, fwd_returns=e_rets,
                    sigma_target_daily=sigma_target_daily, horizon_days=h, friction_bps=fb,
                )
                s_ewma = evaluate_vol_target_strategy(
                    dates_utc=e_dates, rv_hats=e_ewma, fwd_returns=e_rets,
                    sigma_target_daily=sigma_target_daily, horizon_days=h, friction_bps=fb,
                )
                s_rv30 = evaluate_vol_target_strategy(
                    dates_utc=e_dates, rv_hats=e_rv30, fwd_returns=e_rets,
                    sigma_target_daily=sigma_target_daily, horizon_days=h, friction_bps=fb,
                )
                ppy = 365.0 / float(h)
                b_len_e = 10 if h == 1 else 5
                entry_f = {
                    "vol_managed_frozen_har_rv": _strip_priv(s_har),
                    "buy_and_hold_100pct": _strip_priv(s_bh),
                    "buy_and_hold_matched_exposure": _strip_priv(s_bh_matched),
                    "cash_0pct": _strip_priv(s_cash),
                    "vol_managed_persistence_last_rv": _strip_priv(s_pers),
                    "vol_managed_ewma_094": _strip_priv(s_ewma),
                    "vol_managed_trailing_30d": _strip_priv(s_rv30),
                }
                if fb == PRIMARY_FRICTION_BPS:
                    entry_f["sharpe_diff_boot_ci_har_vs_matched_bh"] = bootstrap_sharpe_diff(
                        s_har["_net_rets"], s_bh_matched["_net_rets"], periods_per_year=ppy, block_len=b_len_e
                    )
                    entry_f["sharpe_diff_boot_ci_har_vs_ewma"] = bootstrap_sharpe_diff(
                        s_har["_net_rets"], s_ewma["_net_rets"], periods_per_year=ppy, block_len=b_len_e
                    )
                    entry_f["fko_delta_ann_bps_har_vs_matched_bh"] = {
                        g: round((s_har["fko_utility_ann"][g] - s_bh_matched["fko_utility_ann"][g]) * 10_000.0, 2)
                        for g in ("gamma_2", "gamma_4", "gamma_6")
                    }
                    entry_f["fko_delta_ann_bps_har_vs_ewma"] = {
                        g: round((s_har["fko_utility_ann"][g] - s_ewma["fko_utility_ann"][g]) * 10_000.0, 2)
                        for g in ("gamma_2", "gamma_4", "gamma_6")
                    }
                strat_by_friction[f"friction_{int(fb)}bps"] = entry_f

            # +5m execution delay check at primary 10 bps friction
            delay5m_check = None
            if len(e_rets_d5) == len(e_dates):
                s_d5 = evaluate_vol_target_strategy(
                    dates_utc=e_dates, rv_hats=e_har, fwd_returns=e_rets_d5,
                    sigma_target_daily=sigma_target_daily, horizon_days=h, friction_bps=PRIMARY_FRICTION_BPS,
                )
                delay5m_check = _strip_priv(s_d5)

            econ_eval["horizons"][h_key] = {
                "eval_start_utc": e_dates[0] if e_dates else None,
                "eval_end_utc": e_dates[-1] if e_dates else None,
                "matched_exposure_weight": matched_w,
                "by_friction": strat_by_friction,
                "execution_delay_plus5m_10bps": delay5m_check,
            }

    # 6. Phase F: New Candidate Research Without Waiting (Purged CV 2020-2023 -> Locked & WF 2024-2026)
    phase_f_results: dict[str, Any] = {
        "generated_at_utc": run_utc,
        "source_commit": source_commit,
        "horizons": {},
    }
    for h in (1, 3):
        pf_rows = build_phase_f_rows(
            bars_by_open, open_px_by_open, daily_table,
            horizon_days=h, start_day_utc="2020-02-01", end_day_utc="2026-11-30",
        )
        phase_f_results["horizons"][f"{h}d"] = run_phase_f_purged_selection_and_eval(
            pf_rows,
            horizon_days=h,
            frozen_preds_by_day=frozen_preds_by_h[h],
            ewma_preds_by_day=ewma_preds_by_h[h],
            frozen_floor=floors_by_h[h],
            sigma_target_daily=sigma_target_daily,
            output_dir=wdir / "candidates",
        )

    pred_eval["phase_f_candidate_comparison"] = phase_f_results
    econ_eval["phase_f_candidate_economic_10bps"] = {
        hk: phase_f_results["horizons"][hk]["economic_post_lock_10bps"] for hk in ("1d", "3d")
    }

    (repo / "har_rv_predictive_evaluation.json").write_text(
        json.dumps(pred_eval, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    (repo / "har_rv_economic_evaluation.json").write_text(
        json.dumps(econ_eval, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    return {
        "oos_eligibility": oos_eligibility,
        "replay_manifest": replay_manifest,
        "predictive_evaluation": pred_eval,
        "economic_evaluation": econ_eval,
        "phase_f": phase_f_results,
    }


if __name__ == "__main__":
    res = run_full_parallel_evaluation()
    print(json.dumps({
        "replay_rows": res["replay_manifest"]["total_replay_rows"],
        "idempotent_resume_verified": res["replay_manifest"]["idempotent_resume_verified"],
        "missing_5m_bars_total": res["predictive_evaluation"]["missing_5m_bars_total_2020_2026"],
    }, indent=2))

