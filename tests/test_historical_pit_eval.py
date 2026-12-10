"""Targeted Phase G verification tests for HAR-RV historical PIT replay, economic utility & Phase F."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sqlite3

import pytest

from pit_collector.config import stamp
from pit_research.baselines import PureHARRVModel
from pit_research.dataset import FIVE_MIN_MS
from pit_research.features import FEATURE_READY
from pit_research.forward_har import (
    build_frozen_har_rv_artifact,
    compute_har_features_for_cutoff,
    validate_and_index_5m_klines,
)
from pit_research.historical_pit_eval import (
    FORBIDDEN_PARALLEL_WRITE_ROOTS,
    HistoricalReplayStore,
    LogSpaceHARModel,
    PIT_RECONSTRUCTED,
    WLSQlikeHARModel,
    build_phase_f_rows,
    evaluate_vol_target_strategy,
    precompute_daily_metrics_table,
    run_frozen_historical_pit_replay,
    run_phase_f_purged_selection_and_eval,
)
from pit_research.targets import BARS_PER_DAY, DAY_MS, PROVENANCE_HISTORICAL_DEV, build_forecast_panel, build_synthetic_5m_dataset

BASE_DAY_MS = int(datetime(2026, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)


def _make_synth_bars(n_days: int, start_ms: int = BASE_DAY_MS):
    raw_klines = []
    px = 80_000.0
    for d in range(n_days):
        scale = 0.0008 + 0.0003 * math.sin(d * 0.25) + 0.0002 * ((d % 7) / 6.0)
        for j in range(BARS_PER_DAY):
            ot = start_ms + d * DAY_MS + j * FIVE_MIN_MS
            ct = ot + FIVE_MIN_MS - 1
            r = (1.05 * scale) if ((d + j) % 2 == 0) else (-1.02 * scale)
            o_px = px
            c_px = px * math.exp(r)
            px = c_px
            raw_klines.append([
                ot, f"{o_px:.4f}", f"{max(o_px, c_px)*1.0002:.4f}",
                f"{min(o_px, c_px)*0.9998:.4f}", f"{c_px:.4f}", "10.0", ct,
                "800000.0", 40, "5.0", "400000.0", "0",
            ])
    end_excl = start_ms + n_days * DAY_MS
    bars, _ = validate_and_index_5m_klines(
        raw_klines, start_ms=start_ms, upper_bound_excl_ms=end_excl,
        now_ms=end_excl + 120_000, observed_at_ms=end_excl + 120_000,
    )
    open_px = {int(r[0]): float(r[1]) for r in raw_klines}
    return raw_klines, bars, open_px


def _make_frozen_models(tmp_path: Path, raw_klines):
    bars_tuples = [(int(r[0]), float(r[4]), int(r[6]) + 75_000) for r in raw_klines]
    ds = build_synthetic_5m_dataset(bars_tuples, stream_id="um_kline_5m", origin="BACKFILLED")
    decs = [BASE_DAY_MS + d * DAY_MS + 5 * 60_000 for d in range(31, 46)]
    out = {}
    for h in (1, 3):
        panel = build_forecast_panel(
            ds, stream_id="um_kline_5m", decision_times_ms=decs, horizon_days=h,
            source_dataset_id="syn_dev", source_provenance=PROVENANCE_HISTORICAL_DEV,
            native_only=False, enforce_causal_target_start=True,
        )
        ready = [r for r in panel if r.coverage_status == FEATURE_READY and r.target_value is not None]
        m = PureHARRVModel().fit(ready)
        art = build_frozen_har_rv_artifact(
            m,
            train_start_utc=stamp(ready[0].decision_at),
            train_end_utc=stamp(ready[-1].decision_at),
            source_manifest_sha256="b" * 64,
            source_dataset_id="syn_dev",
        )
        p = tmp_path / f"frozen_{h}d.json"
        p.write_text(json.dumps(art, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        out[h] = (p, m, art)
    return out


# 1, 2, 3, 4 & 6. No lookahead, publication-delay enforcement, feature parity, artifact tamper & replay idempotency
def test_replay_causality_lag_enforcement_feature_parity_and_idempotency(tmp_path: Path):
    raw_klines, bars, open_px = _make_synth_bars(55)
    models = _make_frozen_models(tmp_path, raw_klines)
    p1, _, _ = models[1]
    p3, _, _ = models[3]
    daily = precompute_daily_metrics_table(bars)

    start_day = stamp(BASE_DAY_MS + 35 * DAY_MS)[:10]
    end_day = stamp(BASE_DAY_MS + 50 * DAY_MS)[:10]

    with HistoricalReplayStore(tmp_path / "replay.sqlite", forbidden_roots=()) as store:
        r1 = run_frozen_historical_pit_replay(
            store=store, bars_by_open=bars, open_px_by_open=open_px, daily_table=daily,
            artifact_1d_path=p1, artifact_3d_path=p3,
            start_day_utc=start_day, end_day_utc=end_day,
            ingested_at_utc="2026-12-10T00:00:00.000Z",
            lag_scenarios=("LAG_75S_COLLECTOR_MIRROR", "LAG_15M_CONSERVATIVE"),
            pit_class=PIT_RECONSTRUCTED,
        )
        assert r1["inserted_rows"] > 0 and r1["skipped_existing_idempotent_rows"] == 0

        # Idempotent resume inserts 0 duplicates
        r2 = run_frozen_historical_pit_replay(
            store=store, bars_by_open=bars, open_px_by_open=open_px, daily_table=daily,
            artifact_1d_path=p1, artifact_3d_path=p3,
            start_day_utc=start_day, end_day_utc=end_day,
            ingested_at_utc="2026-12-10T00:00:00.000Z",
            lag_scenarios=("LAG_75S_COLLECTOR_MIRROR", "LAG_15M_CONSERVATIVE"),
            pit_class=PIT_RECONSTRUCTED,
        )
        assert r2["inserted_rows"] == 0
        assert r2["skipped_existing_idempotent_rows"] == r1["inserted_rows"]

        # Verify publication-delay enforcement: LAG_75S uses D-1; LAG_15M causally steps back to D-2!
        rows_75s = store.fetch_rows(model_id="FROZEN_B2_HAR_RV_1D", horizon_days=1, lag_scenario="LAG_75S_COLLECTOR_MIRROR")
        rows_15m = store.fetch_rows(model_id="FROZEN_B2_HAR_RV_1D", horizon_days=1, lag_scenario="LAG_15M_CONSERVATIVE")
        assert len(rows_75s) == len(rows_15m)
        for a, b in zip(rows_75s, rows_15m):
            assert a["available_at_utc"] <= a["as_of_utc"] <= a["target_start_utc"]
            assert b["available_at_utc"] <= b["as_of_utc"] <= b["target_start_utc"]
            assert a["observed_at_utc"] is None  # Never fabricated for PIT_RECONSTRUCTED!
            # LAG_15M event_time must be strictly earlier than LAG_75S event_time (1 day step-back)
            assert b["event_time_utc"] < a["event_time_utc"]

        # Exact feature parity vs compute_har_features_for_cutoff
        sample_row = rows_75s[0]
        cutoff_ms = int(datetime.strptime(sample_row["as_of_utc"][:10], "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
        feats_ref, st_ref, _ = compute_har_features_for_cutoff(bars, cutoff_ms)
        assert st_ref == FEATURE_READY and feats_ref is not None
        assert sample_row["rv_1d"] == pytest.approx(feats_ref["rv_1d"], rel=1e-15)
        assert sample_row["rv_7d"] == pytest.approx(feats_ref["rv_7d"], rel=1e-15)
        assert sample_row["rv_30d"] == pytest.approx(feats_ref["rv_30d"], rel=1e-15)

    # Tampered frozen artifact fails closed before replay inference
    tampered = json.loads(p1.read_text(encoding="utf-8"))
    tampered["coefficients"]["intercept"] += 0.1
    bad_p = tmp_path / "bad_1d.json"
    bad_p.write_text(json.dumps(tampered), encoding="utf-8")
    with HistoricalReplayStore(tmp_path / "replay_bad.sqlite", forbidden_roots=()) as store:
        with pytest.raises(ValueError, match="SHA-256 mismatch"):
            run_frozen_historical_pit_replay(
                store=store, bars_by_open=bars, open_px_by_open=open_px, daily_table=daily,
                artifact_1d_path=bad_p, artifact_3d_path=p3,
                start_day_utc=start_day, end_day_utc=start_day,
                ingested_at_utc="2026-12-10T00:00:00.000Z",
            )


# 8. Exact friction and intra-period drift accounting
def test_economic_friction_and_drift_accounting():
    dates = [f"2026-01-{d:02d}" for d in range(1, 21)]
    rv_hats = [0.0004 if (i % 2 == 0) else 0.0016 for i in range(20)]
    rets = [0.01 if (i % 3 != 0) else -0.015 for i in range(20)]

    s0 = evaluate_vol_target_strategy(
        dates_utc=dates, rv_hats=rv_hats, fwd_returns=rets,
        sigma_target_daily=0.02, horizon_days=1, friction_bps=0.0,
    )
    s10 = evaluate_vol_target_strategy(
        dates_utc=dates, rv_hats=rv_hats, fwd_returns=rets,
        sigma_target_daily=0.02, horizon_days=1, friction_bps=10.0,
    )
    s20 = evaluate_vol_target_strategy(
        dates_utc=dates, rv_hats=rv_hats, fwd_returns=rets,
        sigma_target_daily=0.02, horizon_days=1, friction_bps=20.0,
    )
    assert s0["gross_cum_return"] == pytest.approx(s0["net_cum_return"], rel=1e-12)
    assert s0["total_fee_drag_sum"] == 0.0
    assert s10["net_cum_return"] < s0["net_cum_return"]
    assert s20["net_cum_return"] < s10["net_cum_return"]
    assert s20["total_fee_drag_sum"] == pytest.approx(2.0 * s10["total_fee_drag_sum"], rel=1e-12)

    # 3D non-overlapping rebalance uses exactly ceil(20/3) = 7 periods (no overlapping double counting)
    s3d = evaluate_vol_target_strategy(
        dates_utc=dates, rv_hats=rv_hats, fwd_returns=rets,
        sigma_target_daily=0.02, horizon_days=3, friction_bps=10.0,
    )
    assert s3d["n_periods"] == 7


# 5 & 9. Phase F positive variance guarantee + live forward/collector path protection
def test_phase_f_strict_positivity_and_live_root_write_guard(tmp_path: Path):
    _, bars, open_px = _make_synth_bars(45)
    daily = precompute_daily_metrics_table(bars)
    pf_rows = build_phase_f_rows(
        bars, open_px, daily, horizon_days=1,
        start_day_utc=stamp(BASE_DAY_MS + 32 * DAY_MS)[:10],
        end_day_utc=stamp(BASE_DAY_MS + 43 * DAY_MS)[:10],
    )
    assert len(pf_rows) >= 8
    m_log = LogSpaceHARModel("C1", ("log_rv_1d", "log_rv_7d", "log_rv_30d"), ridge_alpha=1.0).fit(pf_rows)
    m_wls = WLSQlikeHARModel("C4", ("rv_1d", "rv_7d", "rv_30d"), ridge_alpha=0.1).fit(pf_rows)
    for r in pf_rows:
        assert m_log.predict_one(r.features) > 0.0
        assert m_wls.predict_one(r.features) > 0.0

    # Guard MUST reject writing into D:\pit_forward_forecasts or D:\pit_forward_evidence
    for forbidden in FORBIDDEN_PARALLEL_WRITE_ROOTS:
        with pytest.raises(ValueError, match="cannot reside inside"):
            HistoricalReplayStore(forbidden / "evil_replay.sqlite")
