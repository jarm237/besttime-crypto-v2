"""Unit tests for Gate 1 (E1) Deribit inverse contract math and structural screens."""
from __future__ import annotations

import pytest

from pit_research.e1_deribit_arb_screen import (
    OptionQuote,
    deribit_future_taker_fee_btc,
    deribit_option_taker_fee_btc,
    evaluate_snapshot_structural_screens,
    inverse_box_hedged_terminal_btc,
    inverse_pcp_hedged_terminal_btc,
    verify_e1b_mathematical_identities,
)


def test_e1b_inverse_pcp_and_box_spot_invariance() -> None:
    res = verify_e1b_mathematical_identities()
    assert res["status"] == "PASS"
    assert res["max_pcp_identity_error_btc"] < 1e-12
    assert res["max_box_identity_error_btc"] < 1e-12
    assert res["min_vertical_call_payoff_btc"] >= 0.0
    assert res["min_vertical_put_payoff_btc"] >= 0.0
    assert res["min_butterfly_call_payoff_btc"] >= 0.0
    assert res["min_butterfly_put_payoff_btc"] >= 0.0

    # Explicit multi-scenario check across extreme spot moves
    k1, k2, f_entry = 40000.0, 55000.0, 50000.0
    for s_t in (10000.0, 39999.0, 40000.0, 47500.0, 55000.0, 120000.0):
        assert inverse_pcp_hedged_terminal_btc(k1, f_entry, s_t) == pytest.approx(1.0 - k1 / f_entry, abs=1e-12)
        assert inverse_box_hedged_terminal_btc(k1, k2, f_entry, s_t) == pytest.approx((k2 - k1) / f_entry, abs=1e-12)


def test_deribit_fee_caps_and_structural_violation_detection() -> None:
    # Option fee cap: 12.5% of 0.001 BTC = 0.000125 < 0.0003
    assert deribit_option_taker_fee_btc(0.001) == pytest.approx(0.000125)
    # Standard fee: 0.0003 < 12.5% of 0.05 BTC
    assert deribit_option_taker_fee_btc(0.05) == pytest.approx(0.0003)
    assert deribit_future_taker_fee_btc(50000.0, 50000.0) == pytest.approx(0.0005)

    # Synthetic snapshot with one clear vertical call violation and one clear butterfly violation
    f_mark = 50000.0
    quotes = [
        OptionQuote("BTC-25DEC26-45000-C", "25DEC26", 1, 45000.0, "C", 0.10, 0.11, None, None, "BTC-25DEC26", f_mark, 1, True),
        # K=50000 bid=0.12 > K=45000 ask=0.11 -> vertical dominance violation (+0.01 BTC gross, > fees)
        OptionQuote("BTC-25DEC26-50000-C", "25DEC26", 1, 50000.0, "C", 0.12, 0.13, None, None, "BTC-25DEC26", f_mark, 1, True),
        OptionQuote("BTC-25DEC26-55000-C", "25DEC26", 1, 55000.0, "C", 0.02, 0.03, None, None, "BTC-25DEC26", f_mark, 1, True),
    ]
    sr = evaluate_snapshot_structural_screens(quotes, "test-snap")
    assert sr["vertical_call"]["net_viol"] == 1
    assert sr["vertical_call"]["max_net_btc"] == pytest.approx(0.01 - 0.0006)
    # Butterfly (45k, 50k, 55k) with alpha=0.5: 0.5*0.11 + 0.5*0.03 = 0.07 < bid2=0.12 -> violation
    assert sr["butterfly_call"]["net_viol"] == 1
    assert sr["butterfly_call"]["max_net_btc"] == pytest.approx(0.05 - 0.0006)
