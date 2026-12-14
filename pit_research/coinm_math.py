"""Self-contained pure COIN-M inverse futures accounting formulas.

Contains only three audited pure deterministic functions so P1 remains completely
independent of research-branch modules:
  - ``round_coinm_notional_usd``
  - ``inverse_short_equity_btc``
  - ``inverse_short_equity_to_notional``
"""
from __future__ import annotations

import math


def _require_finite_number(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be numeric")
    out = float(value)
    if not math.isfinite(out):
        raise ValueError(f"{name} must be finite")
    return out


def round_coinm_notional_usd(
    btc_collateral: float,
    f_entry_usd: float,
    contract_size_usd: float,
) -> float:
    """Q = floor(B * F_entry / contract_size_usd) * contract_size_usd."""
    b = _require_finite_number(btc_collateral, "btc_collateral")
    e = _require_finite_number(f_entry_usd, "f_entry_usd")
    c = _require_finite_number(contract_size_usd, "contract_size_usd")
    if b < 0.0 or e <= 0.0 or c <= 0.0:
        raise ValueError("Invalid collateral, entry price, or contract_size_usd")
    n_contracts = math.floor((b * e) / c)
    return float(n_contracts) * c


def inverse_short_equity_btc(
    btc_collateral: float,
    short_notional_usd: float,
    f_entry_usd: float,
    f_mark_usd: float,
) -> float:
    """Equity_BTC(P) = B + Q * (1 / P - 1 / E)."""
    b = _require_finite_number(btc_collateral, "btc_collateral")
    q = _require_finite_number(short_notional_usd, "short_notional_usd")
    e = _require_finite_number(f_entry_usd, "f_entry_usd")
    p = _require_finite_number(f_mark_usd, "f_mark_usd")
    if e <= 0.0 or p <= 0.0:
        raise ValueError("Futures prices must be positive")
    return b + q * (1.0 / p - 1.0 / e)


def inverse_short_equity_to_notional(
    btc_collateral: float,
    short_notional_usd: float,
    f_entry_usd: float,
    f_mark_usd: float,
) -> float:
    """Equity_to_Notional(P) = Equity_BTC(P) / (Q / P) = 1 + (P / Q) * (B - Q / E)."""
    b = _require_finite_number(btc_collateral, "btc_collateral")
    q = _require_finite_number(short_notional_usd, "short_notional_usd")
    e = _require_finite_number(f_entry_usd, "f_entry_usd")
    p = _require_finite_number(f_mark_usd, "f_mark_usd")
    if q <= 0.0 or e <= 0.0 or p <= 0.0:
        raise ValueError("Notional and prices must be positive")
    return 1.0 + (p / q) * (b - q / e)
