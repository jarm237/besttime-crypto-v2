"""Targeted tests for C4_WLS_QLIKE_HAR shadow runner and Deribit IV-vs-RV volatility-economic discovery."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path

import pytest

from pit_collector.config import canonical, stamp
from pit_research.dataset import FIVE_MIN_MS
from pit_research.features import FEATURE_READY
from pit_research.forward_har import (
    ForwardForecastLedger,
    FrozenLinearRVArtifactModel,
    evaluate_mature_outcomes,
    load_frozen_har_rv_artifact,
    run_daily_forecast_slot,
)
from pit_research.targets import BARS_PER_DAY, DAY_MS
from pit_research.vol_econ_discovery import (
    bs_atm_straddle_price_btc,
    evaluate_straddle_policy,
    simulate_5m_delta_hedged_straddle,
)

BASE_DAY_MS = int(datetime(2026, 11, 1, tzinfo=timezone.utc).timestamp() * 1000)


def _make_c4_artifact(path: Path, horizon_days: int) -> dict:
    payload = {
        "artifact_schema_version": "phase-f-candidate-v1",
        "asset": "BTCUSDT",
        "candidate_id": "C4_WLS_QLIKE_HAR",
        "coefficients": {
            "intercept": 0.000206,
            "rv_1d": 0.667,
            "rv_7d": 0.265,
            "rv_30d": 0.002,
        },
        "feature_names": ["rv_1d", "rv_7d", "rv_30d"],
        "forecast_floor": 4.0e-5,
        "horizon_days": horizon_days,
        "model_family": "WLSQlikeHARModel_Patton2011",
        "n_train": 1429,
        "ridge_alpha": 0.0,
        "selection_meta": {"selection_rule": "test"},
        "stream_id": "um_kline_5m",
        "train_start_utc": "2020-02-01T00:05:00.000Z",
        "train_end_utc": "2023-12-30T00:05:00.000Z",
    }
    payload["artifact_sha256"] = hashlib.sha256(canonical(payload)).hexdigest()
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return payload


def _synth_klines(n_days: int) -> list[list]:
    rows = []
    px = 90_000.0
    for d in range(n_days):
        scale = 0.0008 + 0.0002 * math.sin(d * 0.3)
        for j in range(BARS_PER_DAY):
            ot = BASE_DAY_MS + d * DAY_MS + j * FIVE_MIN_MS
            ct = ot + FIVE_MIN_MS - 1
            r = scale if ((d + j) % 2 == 0) else (-0.98 * scale)
            o_px = px
            c_px = px * math.exp(r)
            px = c_px
            rows.append([ot, f"{o_px:.4f}", f"{max(o_px, c_px)*1.0001:.4f}", f"{min(o_px, c_px)*0.9999:.4f}", f"{c_px:.4f}", "10", ct, "900000", 50, "5", "450000", "0"])
    return rows


def test_c4_shadow_artifact_verification_and_end_to_end_slot_contract(tmp_path: Path):
    p1 = tmp_path / "c4_1d.json"
    p3 = tmp_path / "c4_3d.json"
    a1 = _make_c4_artifact(p1, 1)
    _make_c4_artifact(p3, 3)

    m1, meta1 = load_frozen_har_rv_artifact(p1)
    assert isinstance(m1, FrozenLinearRVArtifactModel)
    assert meta1["artifact_sha256"] == a1["artifact_sha256"]
    assert meta1["automatic_refit_enabled"] is False

    # Tampering fails closed
    bad = dict(a1)
    bad["coefficients"] = dict(a1["coefficients"], rv_1d=0.99)
    bad_p = tmp_path / "bad_c4.json"
    bad_p.write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        load_frozen_har_rv_artifact(bad_p)

    # Full shadow slot + mature outcome evaluation
    klines = _synth_klines(46)
    by_open = {int(r[0]): r for r in klines}

    def fetcher(*, start_ms: int, upper_bound_excl_ms: int, **_kw):
        return [by_open[t] for t in range(start_ms, upper_bound_excl_ms, FIVE_MIN_MS) if t in by_open]

    cutoff = BASE_DAY_MS + 40 * DAY_MS
    slot_day = stamp(cutoff)[:10]
    with ForwardForecastLedger(tmp_path / "c4_shadow.sqlite", forbidden_roots=()) as led:
        res = run_daily_forecast_slot(
            ledger=led, artifact_1d_path=p1, artifact_3d_path=p3,
            warmup_dir=tmp_path / "w", slot_day_utc=slot_day,
            now_fn=lambda: cutoff + 135_000, fetcher=fetcher, warmup_days=35,
        )
        assert res["action"] == "EMITTED"
        assert res["record"]["model_sha_1d"] == a1["artifact_sha256"]
        assert res["record"]["actual_emitted_at_utc"] < res["record"]["target_start_utc"]

        outs = evaluate_mature_outcomes(
            ledger=led, artifact_1d_path=p1, artifact_3d_path=p3,
            now_fn=lambda: cutoff + 4 * DAY_MS, fetcher=fetcher,
        )
        assert len(outs) == 2
        assert all(o["coverage_status"] == FEATURE_READY for o in outs)


def test_bs_straddle_pricing_delta_hedging_and_friction_accounting():
    # ATM straddle approx: sqrt(2/pi) * sigma * sqrt(T)
    sigma = 0.60
    t_yr = 1.0 / 365.0
    prem, delta = bs_atm_straddle_price_btc(100_000.0, 100_000.0, t_yr, sigma)
    approx = math.sqrt(2.0 / math.pi) * sigma * math.sqrt(t_yr)
    assert prem == pytest.approx(approx, rel=0.01)
    assert abs(delta) < 0.05

    # Flat underlying path -> short straddle captures full premium with near-zero hedge turnover
    t0 = BASE_DAY_MS
    flat_px = {t0 + k * 3_600_000: 100_000.0 for k in range(25)}
    sim_flat = simulate_5m_delta_hedged_straddle(flat_px, entry_ms=t0, horizon_days=1, dvol_pct=60.0)
    assert sim_flat is not None
    assert sim_flat["short_gross_frac"] == pytest.approx(prem, rel=1e-4)

    # Large jump -> long straddle wins, short straddle loses
    jump_px = {t0 + k * 3_600_000: (100_000.0 if k < 24 else 112_000.0) for k in range(25)}
    sim_jump = simulate_5m_delta_hedged_straddle(jump_px, entry_ms=t0, horizon_days=1, dvol_pct=60.0)
    assert sim_jump is not None
    assert sim_jump["long_gross_frac"] > 0.05 and sim_jump["short_gross_frac"] < -0.05

    # Friction strictly reduces net PnL
    recs = [{"straddle": sim_flat} for _ in range(10)]
    r0 = evaluate_straddle_policy(recs, horizon_days=1, direction_fn=lambda _: -1, option_friction_und_bps=0.0, perp_hedge_fee_bps=0.0)
    r1 = evaluate_straddle_policy(recs, horizon_days=1, direction_fn=lambda _: -1, option_friction_und_bps=17.5, perp_hedge_fee_bps=5.0)
    assert r1["net_cum_notional_pct"] < r0["net_cum_notional_pct"]
    assert r1["option_cost_cum_pct"] == pytest.approx(0.175 * 10.0, rel=1e-3)
