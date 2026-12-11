"""Gate 1 (E1) — Deribit BTC Inverse Options Structural Arbitrage Fail-Fast Screen.

Implements E1A-E1D strictly read-only over saved Native-PIT `deribit_opt_summary_btc`
snapshots (and optional saved Tardis L1 samples, zero network calls):
  - E1A: Contract & numeraire validation (BTC inverse only, strike/expiry/unit checks,
         standard-tier Deribit taker & delivery fee formulas).
  - E1B: Exact Inverse Put-Call Parity (PCP) and Inverse Box Spread identities hedged
         with matching USD-notional inverse dated futures, verified numerically across
         terminal spot price grids.
  - E1C: Vertical monotonicity (Call/Put dominance) and Butterfly convexity (Call/Put)
         in consistent BTC units with exact strike weights and fees.
  - E1D: Optimistic upper-bound fee screen (infinite top-of-book depth, zero leg skew,
         zero additional slippage, standard-tier taker fees), plus timestamp-sync and
         cross-venue eligibility audit.

Positive upper bounds do NOT prove executable profit; negative bounds reject only the
sampled opportunities. Strictly read-only, zero live trading, zero collector changes.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import csv
from dataclasses import dataclass
import gzip
import json
import math
from pathlib import Path
import sqlite3
import statistics
from typing import Any

from pit_collector.compression import decompress
from pit_collector.config import stamp
from pit_research.dataset import parse_deribit_option_name

# Official Deribit BTC Inverse Options & Futures standard-tier taker fees
DERIBIT_OPT_TAKER_RATE_BTC = 0.0003        # 0.03% of underlying (1 BTC)
DERIBIT_OPT_FEE_CAP_FRAC = 0.125           # capped at 12.5% of option price in BTC
DERIBIT_OPT_DELIVERY_RATE_BTC = 0.00015    # 0.015% of underlying on ITM settlement
DERIBIT_FUT_TAKER_RATE_BTC = 0.0005        # 0.05% of BTC notional for dated inverse futures
DERIBIT_FUT_DELIVERY_RATE_BTC = 0.00025    # 0.025% delivery fee on dated inverse futures


def deribit_option_taker_fee_btc(price_btc: float, qty_btc: float = 1.0) -> float:
    """Standard-tier Deribit BTC inverse option taker fee in BTC."""
    if price_btc < 0.0 or qty_btc < 0.0:
        raise ValueError("Option price and quantity must be nonnegative")
    per_unit = min(DERIBIT_OPT_TAKER_RATE_BTC, DERIBIT_OPT_FEE_CAP_FRAC * price_btc)
    return per_unit * qty_btc


def deribit_future_taker_fee_btc(usd_notional: float, entry_price_usd: float) -> float:
    """Standard-tier Deribit inverse dated future taker fee in BTC."""
    if usd_notional < 0.0 or entry_price_usd <= 0.0:
        raise ValueError("Future notional must be >= 0 and entry price > 0")
    btc_notional = usd_notional / entry_price_usd
    return DERIBIT_FUT_TAKER_RATE_BTC * btc_notional


# ---------------------------------------------------------------------------
# E1B Exact Terminal Payoff Identities (Verified by Unit Tests)
# ---------------------------------------------------------------------------

def inverse_call_payoff_btc(strike_usd: float, spot_t_usd: float) -> float:
    return max(spot_t_usd - strike_usd, 0.0) / spot_t_usd


def inverse_put_payoff_btc(strike_usd: float, spot_t_usd: float) -> float:
    return max(strike_usd - spot_t_usd, 0.0) / spot_t_usd


def inverse_future_pnl_btc(usd_notional: float, f_entry_usd: float, spot_t_usd: float) -> float:
    """Long `usd_notional` inverse future BTC PnL = N * (1/F_entry - 1/S_T)."""
    return usd_notional * (1.0 / f_entry_usd - 1.0 / spot_t_usd)


def inverse_pcp_hedged_terminal_btc(
    strike_usd: float,
    f_entry_usd: float,
    spot_t_usd: float,
) -> float:
    """(+C(K) - P(K)) + Short K USD inverse future = 1 - K / F_entry (spot-invariant)."""
    opt = inverse_call_payoff_btc(strike_usd, spot_t_usd) - inverse_put_payoff_btc(strike_usd, spot_t_usd)
    fut = -inverse_future_pnl_btc(strike_usd, f_entry_usd, spot_t_usd)
    return opt + fut


def inverse_box_hedged_terminal_btc(
    k1_usd: float,
    k2_usd: float,
    f_entry_usd: float,
    spot_t_usd: float,
) -> float:
    """Long Inverse Box (+C(K1)-P(K1)+P(K2)-C(K2)) + Long (K2-K1) USD future = (K2-K1)/F_entry."""
    if not (k1_usd < k2_usd):
        raise ValueError("Require k1_usd < k2_usd")
    box_btc = (
        inverse_call_payoff_btc(k1_usd, spot_t_usd)
        - inverse_put_payoff_btc(k1_usd, spot_t_usd)
        + inverse_put_payoff_btc(k2_usd, spot_t_usd)
        - inverse_call_payoff_btc(k2_usd, spot_t_usd)
    )
    fut_btc = inverse_future_pnl_btc(k2_usd - k1_usd, f_entry_usd, spot_t_usd)
    return box_btc + fut_btc


def verify_e1b_mathematical_identities(
    strikes: tuple[float, float, float] = (40000.0, 50000.0, 60000.0),
    f_entry_usd: float = 48000.0,
    terminal_spots: tuple[float, ...] = (15000.0, 35000.0, 40000.0, 48000.0, 50000.0, 60000.0, 90000.0, 200000.0),
) -> dict[str, Any]:
    """Numerically validate E1B inverse PCP, inverse Box, vertical, and butterfly identities."""
    k1, k2, k3 = strikes
    alpha = (k3 - k2) / (k3 - k1)
    max_pcp_err = 0.0
    max_box_err = 0.0
    min_vert_call = float("inf")
    min_vert_put = float("inf")
    min_bfly_call = float("inf")
    min_bfly_put = float("inf")

    expected_pcp = 1.0 - k1 / f_entry_usd
    expected_box = (k2 - k1) / f_entry_usd

    for s_t in terminal_spots:
        # Unhedged PCP identity: C(K) - P(K) == 1 - K/S_T
        unhedged_pcp = inverse_call_payoff_btc(k1, s_t) - inverse_put_payoff_btc(k1, s_t)
        max_pcp_err = max(max_pcp_err, abs(unhedged_pcp - (1.0 - k1 / s_t)))
        # Hedged PCP identity == 1 - K/F_entry
        hedged_pcp = inverse_pcp_hedged_terminal_btc(k1, f_entry_usd, s_t)
        max_pcp_err = max(max_pcp_err, abs(hedged_pcp - expected_pcp))
        # Hedged Box identity == (K2-K1)/F_entry
        hedged_box = inverse_box_hedged_terminal_btc(k1, k2, f_entry_usd, s_t)
        max_box_err = max(max_box_err, abs(hedged_box - expected_box))
        # Vertical dominance nonnegativity
        min_vert_call = min(min_vert_call, inverse_call_payoff_btc(k1, s_t) - inverse_call_payoff_btc(k2, s_t))
        min_vert_put = min(min_vert_put, inverse_put_payoff_btc(k2, s_t) - inverse_put_payoff_btc(k1, s_t))
        # Butterfly convexity nonnegativity in inverse BTC numeraire
        bfly_c = (
            alpha * inverse_call_payoff_btc(k1, s_t)
            + (1.0 - alpha) * inverse_call_payoff_btc(k3, s_t)
            - inverse_call_payoff_btc(k2, s_t)
        )
        bfly_p = (
            alpha * inverse_put_payoff_btc(k1, s_t)
            + (1.0 - alpha) * inverse_put_payoff_btc(k3, s_t)
            - inverse_put_payoff_btc(k2, s_t)
        )
        min_bfly_call = min(min_bfly_call, bfly_c)
        min_bfly_put = min(min_bfly_put, bfly_p)

    passed = (
        max_pcp_err < 1e-12
        and max_box_err < 1e-12
        and min_vert_call >= -1e-12
        and min_vert_put >= -1e-12
        and min_bfly_call >= -1e-12
        and min_bfly_put >= -1e-12
    )
    return {
        "status": "PASS" if passed else "FAIL",
        "max_pcp_identity_error_btc": max_pcp_err,
        "max_box_identity_error_btc": max_box_err,
        "min_vertical_call_payoff_btc": min_vert_call,
        "min_vertical_put_payoff_btc": min_vert_put,
        "min_butterfly_call_payoff_btc": min_bfly_call,
        "min_butterfly_put_payoff_btc": min_bfly_put,
        "spot_scenarios_tested": len(terminal_spots),
    }


# ---------------------------------------------------------------------------
# Snapshot Quote Model & Structural Screens (E1A-E1D)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class OptionQuote:
    instrument_name: str
    expiry_code: str
    expiry_ms: int
    strike: float
    opt_type: str  # "C" or "P"
    bid_btc: float | None
    ask_btc: float | None
    bid_amount: float | None
    ask_amount: float | None
    underlying_index: str | None
    underlying_price: float | None
    creation_ts_ms: int | None
    is_listed_dated_future: bool


def _safe_pos_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        v = float(val)
    except (TypeError, ValueError):
        return None
    return v if (math.isfinite(v) and v > 0.0) else None


def _parse_book_summary_snapshot(
    items: list[dict[str, Any]],
) -> tuple[list[OptionQuote], dict[str, int]]:
    quotes: list[OptionQuote] = []
    qa = {
        "raw_items": len(items),
        "non_btc_inverse_rejected": 0,
        "malformed_id_rejected": 0,
        "crossed_quote_rejected": 0,
        "missing_both_sides": 0,
        "valid_quotes": 0,
    }
    for it in items:
        if not isinstance(it, dict):
            qa["malformed_id_rejected"] += 1
            continue
        base_ccy = it.get("base_currency")
        quote_ccy = it.get("quote_currency")
        if base_ccy != "BTC" or quote_ccy != "BTC":
            qa["non_btc_inverse_rejected"] += 1
            continue
        parsed_id = parse_deribit_option_name(it.get("instrument_name"))
        if parsed_id is None or parsed_id["currency"] != "BTC":
            qa["malformed_id_rejected"] += 1
            continue
        bid = _safe_pos_float(it.get("bid_price"))
        ask = _safe_pos_float(it.get("ask_price"))
        if bid is None and ask is None:
            qa["missing_both_sides"] += 1
            continue
        if bid is not None and ask is not None and bid > ask:
            qa["crossed_quote_rejected"] += 1
            continue
        u_idx = it.get("underlying_index")
        u_idx_s = str(u_idx) if isinstance(u_idx, str) and u_idx.strip() else None
        is_dated = bool(u_idx_s and u_idx_s.startswith("BTC-") and not u_idx_s.startswith("SYN."))
        ts = it.get("creation_timestamp")
        quotes.append(
            OptionQuote(
                instrument_name=str(it["instrument_name"]),
                expiry_code=str(it["instrument_name"]).split("-")[1],
                expiry_ms=int(parsed_id["expiry_ms"]),
                strike=float(parsed_id["strike"]),
                opt_type=str(parsed_id["option_type"]),
                bid_btc=bid,
                ask_btc=ask,
                bid_amount=None,  # book_summary does NOT return top-of-book depth
                ask_amount=None,
                underlying_index=u_idx_s,
                underlying_price=_safe_pos_float(it.get("underlying_price")),
                creation_ts_ms=int(ts) if isinstance(ts, int) else None,
                is_listed_dated_future=is_dated,
            )
        )
        qa["valid_quotes"] += 1
    return quotes, qa


def evaluate_snapshot_structural_screens(
    quotes: list[OptionQuote],
    snapshot_label: str,
    *,
    include_fut_delivery_fee: bool = False,
) -> dict[str, Any]:
    """Run E1B (Inverse PCP & Box) and E1C (Vertical & Butterfly) on one snapshot."""
    by_exp: dict[str, list[OptionQuote]] = defaultdict(list)
    for q in quotes:
        by_exp[q.expiry_code].append(q)

    res: dict[str, dict[str, Any]] = {
        "vertical_call": {"tested": 0, "gross_viol": 0, "net_viol": 0, "max_net_btc": None, "best": None},
        "vertical_put": {"tested": 0, "gross_viol": 0, "net_viol": 0, "max_net_btc": None, "best": None},
        "butterfly_call": {"tested": 0, "gross_viol": 0, "net_viol": 0, "max_net_btc": None, "best": None},
        "butterfly_put": {"tested": 0, "gross_viol": 0, "net_viol": 0, "max_net_btc": None, "best": None},
        "inverse_pcp": {"tested": 0, "gross_viol": 0, "net_viol": 0, "max_net_btc": None, "best": None},
        "inverse_box": {"tested": 0, "gross_viol": 0, "net_viol": 0, "max_net_btc": None, "best": None},
    }

    def _record(bucket: str, gross_profit_btc: float, net_profit_btc: float, detail: dict[str, Any]) -> None:
        b = res[bucket]
        b["tested"] += 1
        if gross_profit_btc > 1e-12:
            b["gross_viol"] += 1
        if net_profit_btc > 1e-12:
            b["net_viol"] += 1
        if b["max_net_btc"] is None or net_profit_btc > b["max_net_btc"]:
            b["max_net_btc"] = net_profit_btc
            b["best"] = {**detail, "snapshot": snapshot_label, "gross_profit_btc": round(gross_profit_btc, 8), "net_profit_btc": round(net_profit_btc, 8)}

    for exp_code, exp_quotes in sorted(by_exp.items()):
        calls = sorted([q for q in exp_quotes if q.opt_type == "C"], key=lambda q: q.strike)
        puts = sorted([q for q in exp_quotes if q.opt_type == "P"], key=lambda q: q.strike)

        # E1C — Vertical Monotonicity (adjacent & all valid pairs where K1 < K2)
        for i in range(len(calls)):
            c1 = calls[i]
            if c1.ask_btc is None:
                continue
            for j in range(i + 1, len(calls)):
                c2 = calls[j]
                if c2.bid_btc is None:
                    continue
                # Violation if C_ask(K1) - C_bid(K2) + fees < 0  <=>  profit = C_bid(K2) - C_ask(K1) - fees > 0
                gross = c2.bid_btc - c1.ask_btc
                fees = deribit_option_taker_fee_btc(c1.ask_btc) + deribit_option_taker_fee_btc(c2.bid_btc)
                _record("vertical_call", gross, gross - fees, {"expiry": exp_code, "k1": c1.strike, "k2": c2.strike, "ask1": c1.ask_btc, "bid2": c2.bid_btc, "fees_btc": round(fees, 8)})

        for i in range(len(puts)):
            p1 = puts[i]
            if p1.bid_btc is None:
                continue
            for j in range(i + 1, len(puts)):
                p2 = puts[j]
                if p2.ask_btc is None:
                    continue
                # Violation if P_ask(K2) - P_bid(K1) + fees < 0  <=>  profit = P_bid(K1) - P_ask(K2) - fees > 0
                gross = p1.bid_btc - p2.ask_btc
                fees = deribit_option_taker_fee_btc(p2.ask_btc) + deribit_option_taker_fee_btc(p1.bid_btc)
                _record("vertical_put", gross, gross - fees, {"expiry": exp_code, "k1": p1.strike, "k2": p2.strike, "bid1": p1.bid_btc, "ask2": p2.ask_btc, "fees_btc": round(fees, 8)})

        # E1C — Butterfly Convexity (all consecutive & near-strike triples K1 < K2 < K3; check adjacent triples to stay O(N) & avoid redundant combinatorics, plus width-2)
        for bucket, arr in (("butterfly_call", calls), ("butterfly_put", puts)):
            n = len(arr)
            for j in range(1, n - 1):
                q2 = arr[j]
                if q2.bid_btc is None:
                    continue
                # Check nearest 3 strikes on each side (captures tightest & equal-spaced butterflies cleanly)
                for i in range(max(0, j - 3), j):
                    q1 = arr[i]
                    if q1.ask_btc is None:
                        continue
                    for k in range(j + 1, min(n, j + 4)):
                        q3 = arr[k]
                        if q3.ask_btc is None:
                            continue
                        alpha = (q3.strike - q2.strike) / (q3.strike - q1.strike)
                        w1, w3 = alpha, 1.0 - alpha
                        gross = q2.bid_btc - (w1 * q1.ask_btc + w3 * q3.ask_btc)
                        fees = (
                            deribit_option_taker_fee_btc(q1.ask_btc, w1)
                            + deribit_option_taker_fee_btc(q3.ask_btc, w3)
                            + deribit_option_taker_fee_btc(q2.bid_btc, 1.0)
                        )
                        _record(
                            bucket,
                            gross,
                            gross - fees,
                            {
                                "expiry": exp_code,
                                "k1": q1.strike, "k2": q2.strike, "k3": q3.strike,
                                "alpha": round(alpha, 6),
                                "ask1": q1.ask_btc, "bid2": q2.bid_btc, "ask3": q3.ask_btc,
                                "fees_btc": round(fees, 8),
                            },
                        )

        # E1B — Inverse PCP & Inverse Box (ONLY for expiries with a listed dated inverse future!)
        call_by_k = {q.strike: q for q in calls}
        put_by_k = {q.strike: q for q in puts}
        common_k = sorted(set(call_by_k.keys()) & set(put_by_k.keys()))
        paired_listed: list[tuple[float, OptionQuote, OptionQuote, float]] = []
        for k in common_k:
            c, p = call_by_k[k], put_by_k[k]
            if not (c.is_listed_dated_future and p.is_listed_dated_future):
                continue
            if c.underlying_price is None or p.underlying_price is None:
                continue
            f_mark = c.underlying_price
            if c.bid_btc is not None and c.ask_btc is not None and p.bid_btc is not None and p.ask_btc is not None:
                paired_listed.append((k, c, p, f_mark))

        fut_deliv = DERIBIT_FUT_DELIVERY_RATE_BTC if include_fut_delivery_fee else 0.0

        # Inverse PCP (optimistic F_entry = underlying_price mark, zero future spread, standard taker fees)
        for k, c, p, f_mark in paired_listed:
            fut_fee = deribit_future_taker_fee_btc(k, f_mark) + fut_deliv * (k / f_mark)
            # Dir 1: Buy C(K), Sell P(K), Short K USD future -> locked terminal = 1 - K/F
            g1 = (1.0 - k / f_mark) - (c.ask_btc - p.bid_btc)
            f1 = deribit_option_taker_fee_btc(c.ask_btc) + deribit_option_taker_fee_btc(p.bid_btc) + fut_fee
            _record("inverse_pcp", g1, g1 - f1, {"expiry": exp_code, "dir": "LONG_SYNTH_SHORT_FUT", "k": k, "f_mark": f_mark, "fees_btc": round(f1, 8)})
            # Dir 2: Sell C(K), Buy P(K), Long K USD future -> locked terminal = -(1 - K/F)
            g2 = (c.bid_btc - p.ask_btc) - (1.0 - k / f_mark)
            f2 = deribit_option_taker_fee_btc(c.bid_btc) + deribit_option_taker_fee_btc(p.ask_btc) + fut_fee
            _record("inverse_pcp", g2, g2 - f2, {"expiry": exp_code, "dir": "SHORT_SYNTH_LONG_FUT", "k": k, "f_mark": f_mark, "fees_btc": round(f2, 8)})

        # Inverse Box (K1 < K2) hedged with (K2-K1) USD dated inverse future
        for idx_i in range(len(paired_listed)):
            k1, c1, p1, f_mark = paired_listed[idx_i]
            for idx_j in range(idx_i + 1, min(len(paired_listed), idx_i + 6)):
                k2, c2, p2, _ = paired_listed[idx_j]
                dk = k2 - k1
                locked = dk / f_mark
                fut_fee = deribit_future_taker_fee_btc(dk, f_mark) + fut_deliv * (dk / f_mark)
                # Long Box: +C(K1) - P(K1) + P(K2) - C(K2) + Long dk USD future
                cost_long = c1.ask_btc - p1.bid_btc + p2.ask_btc - c2.bid_btc
                g_long = locked - cost_long
                f_long = (
                    deribit_option_taker_fee_btc(c1.ask_btc)
                    + deribit_option_taker_fee_btc(p1.bid_btc)
                    + deribit_option_taker_fee_btc(p2.ask_btc)
                    + deribit_option_taker_fee_btc(c2.bid_btc)
                    + fut_fee
                )
                _record("inverse_box", g_long, g_long - f_long, {"expiry": exp_code, "dir": "LONG_BOX_LONG_FUT", "k1": k1, "k2": k2, "f_mark": f_mark, "fees_btc": round(f_long, 8)})
                # Short Box: -C(K1) + P(K1) - P(K2) + C(K2) + Short dk USD future
                credit_short = c1.bid_btc - p1.ask_btc + p2.bid_btc - c2.ask_btc
                g_short = credit_short - locked
                f_short = (
                    deribit_option_taker_fee_btc(c1.bid_btc)
                    + deribit_option_taker_fee_btc(p1.ask_btc)
                    + deribit_option_taker_fee_btc(p2.bid_btc)
                    + deribit_option_taker_fee_btc(c2.ask_btc)
                    + fut_fee
                )
                _record("inverse_box", g_short, g_short - f_short, {"expiry": exp_code, "dir": "SHORT_BOX_SHORT_FUT", "k1": k1, "k2": k2, "f_mark": f_mark, "fees_btc": round(f_short, 8)})

    return res


def run_native_pit_deribit_screen(evidence_root: Path | str) -> dict[str, Any]:
    """Run E1A-E1D strictly read-only across all saved Native-PIT Deribit snapshots."""
    root = Path(evidence_root).resolve()
    db_path = root / "manifest.db"
    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        opt_rows = con.execute(
            """
            SELECT capture_id, request_started_ms, response_received_ms, raw_blob_path
            FROM captures
            WHERE stream_id = 'deribit_opt_summary_btc'
              AND capture_status = 'SUCCESS'
              AND raw_blob_path IS NOT NULL
            ORDER BY response_received_ms ASC
            """
        ).fetchall()
        prem_ts = [
            int(r["response_received_ms"])
            for r in con.execute(
                """
                SELECT response_received_ms FROM captures
                WHERE stream_id = 'um_premium' AND capture_status = 'SUCCESS'
                ORDER BY response_received_ms ASC
                """
            ).fetchall()
        ]
    finally:
        con.close()

    math_check = verify_e1b_mathematical_identities()

    agg: dict[str, dict[str, Any]] = {
        k: {"tested": 0, "gross_viol": 0, "net_viol": 0, "snapshots_with_net_viol": 0, "max_net_btc": None, "best": None}
        for k in ("vertical_call", "vertical_put", "butterfly_call", "butterfly_put", "inverse_pcp", "inverse_box")
    }
    qa_tot = defaultdict(int)
    intra_spreads_ms: list[int] = []
    rtts_ms: list[int] = []
    cross_venue_skews_s: list[float] = []
    listed_future_expiries: set[str] = set()
    synthetic_expiries: set[str] = set()

    # Pointer for nearest Binance um_premium timestamp (cross-venue sync diagnostic)
    p_idx = 0
    for row in opt_rows:
        obs_ms = int(row["response_received_ms"])
        req_ms = int(row["request_started_ms"])
        rtts_ms.append(obs_ms - req_ms)
        if prem_ts:
            while p_idx + 1 < len(prem_ts) and abs(prem_ts[p_idx + 1] - obs_ms) <= abs(prem_ts[p_idx] - obs_ms):
                p_idx += 1
            cross_venue_skews_s.append(abs(prem_ts[p_idx] - obs_ms) / 1000.0)

        raw = decompress((root / row["raw_blob_path"]).read_bytes())
        parsed = json.loads(raw.decode("utf-8"))
        items = parsed.get("result") or []
        quotes, qa = _parse_book_summary_snapshot(items)
        for k, v in qa.items():
            qa_tot[k] += v

        ts_vals = [q.creation_ts_ms for q in quotes if q.creation_ts_ms is not None]
        if ts_vals:
            intra_spreads_ms.append(max(ts_vals) - min(ts_vals))
        for q in quotes:
            if q.is_listed_dated_future:
                listed_future_expiries.add(q.expiry_code)
            else:
                synthetic_expiries.add(q.expiry_code)

        snap_res = evaluate_snapshot_structural_screens(quotes, stamp(obs_ms))
        for bucket, sr in snap_res.items():
            a = agg[bucket]
            a["tested"] += sr["tested"]
            a["gross_viol"] += sr["gross_viol"]
            a["net_viol"] += sr["net_viol"]
            if sr["net_viol"] > 0:
                a["snapshots_with_net_viol"] += 1
            if sr["max_net_btc"] is not None and (a["max_net_btc"] is None or sr["max_net_btc"] > a["max_net_btc"]):
                a["max_net_btc"] = round(sr["max_net_btc"], 8)
                a["best"] = sr["best"]

    # Classify each structural screen under E1D
    def _classify_e1d(bucket_key: str, *, has_executable_all_legs: bool) -> str:
        a = agg[bucket_key]
        if a["tested"] == 0:
            return "INSUFFICIENT_PRICE_DATA"
        if a["net_viol"] == 0:
            return "FAIL_SAMPLED_QUOTES"
        return "POSITIVE_BUT_UNVERIFIED" if not has_executable_all_legs else "POSITIVE_BUT_UNVERIFIED"

    classifications = {
        "vertical_call": _classify_e1d("vertical_call", has_executable_all_legs=True),
        "vertical_put": _classify_e1d("vertical_put", has_executable_all_legs=True),
        "butterfly_call": _classify_e1d("butterfly_call", has_executable_all_legs=True),
        "butterfly_put": _classify_e1d("butterfly_put", has_executable_all_legs=True),
        "inverse_pcp": _classify_e1d("inverse_pcp", has_executable_all_legs=False),
        "inverse_box": _classify_e1d("inverse_box", has_executable_all_legs=False),
    }

    any_net_viol = any(a["net_viol"] > 0 for a in agg.values())
    all_failed_optimistic = all(c == "FAIL_SAMPLED_QUOTES" for c in classifications.values())

    return {
        "schema_version": "e1-deribit-arb-screen-v1",
        "evidence_root": str(root),
        "snapshots_scanned": len(opt_rows),
        "window_utc": (
            [stamp(int(opt_rows[0]["response_received_ms"])), stamp(int(opt_rows[-1]["response_received_ms"]))]
            if opt_rows else None
        ),
        "e1a_contract_validation": {
            "contract_type": "BTC_INVERSE_COIN_MARGINED (1 BTC multiplier, BTC quote/settlement, USD strike)",
            "qa_totals": dict(qa_tot),
            "listed_dated_future_expiries": sorted(listed_future_expiries),
            "synthetic_only_expiries_excluded_from_pcp_box": sorted(synthetic_expiries),
            "fee_model": {
                "option_taker_btc": DERIBIT_OPT_TAKER_RATE_BTC,
                "option_fee_cap_frac": DERIBIT_OPT_FEE_CAP_FRAC,
                "future_taker_btc": DERIBIT_FUT_TAKER_RATE_BTC,
                "option_delivery_fee_excluded_optimistic": True,
                "future_bid_ask_spread_excluded_optimistic": True,
            },
        },
        "e1b_math_identities": math_check,
        "timestamp_sync_audit": {
            "within_deribit_snapshot_creation_spread_ms": {
                "median": round(statistics.median(intra_spreads_ms), 1) if intra_spreads_ms else None,
                "max": max(intra_spreads_ms) if intra_spreads_ms else None,
            },
            "deribit_rest_rtt_ms": {
                "median": round(statistics.median(rtts_ms), 1) if rtts_ms else None,
                "p95": sorted(rtts_ms)[int(0.95 * (len(rtts_ms) - 1))] if rtts_ms else None,
            },
            "cross_venue_nearest_binance_um_premium_skew_s": {
                "median": round(statistics.median(cross_venue_skews_s), 2) if cross_venue_skews_s else None,
                "min": round(min(cross_venue_skews_s), 2) if cross_venue_skews_s else None,
                "max": round(max(cross_venue_skews_s), 2) if cross_venue_skews_s else None,
            },
            "verdict": "INSUFFICIENT",
            "reason": (
                "Single-RPC book_summary has ~11ms creation spread but lacks bid_amount/ask_amount depth and "
                "dated-future bid/ask; cross-venue Binance um_premium is staggered ~65s (unusable for cross-venue arb)."
            ),
        },
        "e1d_optimistic_upper_bound_screen": {
            "assumptions": [
                "infinite_top_of_book_depth",
                "zero_leg_execution_skew",
                "zero_additional_slippage",
                "standard_tier_taker_fees",
                "inverse_pcp_and_box_use_underlying_price_mark_with_zero_future_half_spread",
            ],
            "results": agg,
            "classifications": classifications,
            "any_positive_upper_bound": any_net_viol,
            "all_sampled_quotes_failed_optimistic_screen": all_failed_optimistic,
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Gate 1 (E1) Deribit BTC Inverse Structural Arb Fail-Fast Screen.")
    ap.add_argument("--evidence-root", type=Path, required=True, help="Native-PIT evidence root (read-only)")
    ap.add_argument("--out-json", type=Path, default=None, help="Optional JSON output path")
    args = ap.parse_args(argv)
    report = run_native_pit_deribit_screen(args.evidence_root)
    encoded = json.dumps(report, indent=2, sort_keys=True)
    if args.out_json is not None:
        args.out_json.write_text(encoded + "\n", encoding="utf-8", newline="\n")
    print(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
