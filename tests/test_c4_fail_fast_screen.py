"""Targeted tests for fail-fast 14D-30D screen & non-trading risk scoring utilities."""
from __future__ import annotations

import pytest

from pit_research.c4_fail_fast_screen import (
    evaluate_circuit_breaker,
    fz0_var_es_loss,
    kupiec_pof_pvalue,
    pinball_loss,
    roc_and_pr_auc,
)


def test_tail_risk_scoring_rules_and_classification_metrics():
    # Pinball loss is strictly nonnegative and 0 on exact hit
    assert pinball_loss(-0.05, -0.05, 0.05) == 0.0
    assert pinball_loss(-0.10, -0.05, 0.05) > pinball_loss(-0.02, -0.05, 0.05)

    # FZ0 loss penalizes missed deep tail breaches more than non-breaches
    l_breach = fz0_var_es_loss(-0.12, -0.04, -0.06, 0.05)
    l_safe = fz0_var_es_loss(0.01, -0.04, -0.06, 0.05)
    assert l_breach > l_safe

    # Kupiec exact rate -> p == 1.0; severe miss -> p < 0.001
    assert kupiec_pof_pvalue(1000, 50, 0.05) == pytest.approx(1.0, abs=1e-6)
    assert kupiec_pof_pvalue(1000, 120, 0.05) < 1e-6

    # Perfect separation -> ROC-AUC == 1.0, PR-AUC == 1.0
    roc, pr = roc_and_pr_auc([1, 1, 0, 0], [0.9, 0.8, 0.2, 0.1])
    assert roc == pytest.approx(1.0)
    assert pr == pytest.approx(1.0)


def test_hysteresis_circuit_breaker_suppresses_whipsaw_turnover():
    dates = [f"2026-01-{d:02d}" for d in range(1, 16)]
    # Single spike on day 3 -> enters stress; stays in stress until 3 consecutive calm days (< 0.02)
    vols = [0.015, 0.015, 0.050, 0.025, 0.015, 0.015, 0.015, 0.015, 0.015, 0.015, 0.015, 0.015, 0.015, 0.015, 0.015]
    rets = [0.005] * 15
    res = evaluate_circuit_breaker(
        dates_utc=dates, vol_hats=vols, fwd_returns=rets,
        enter_high_vol_th=0.04, exit_low_vol_th=0.02, reduced_weight=0.5, cooldown_days=3, friction_bps=10.0,
    )
    assert res["regime_switches"] == 2  # Entered once on day 3, exited once on day 7 (after 3 calm days 5,6,7)
    assert res["pct_days_in_stress"] == pytest.approx(4 / 15 * 100.0, abs=0.1)
