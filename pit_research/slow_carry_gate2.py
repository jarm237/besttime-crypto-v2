"""Slow Carry Gate 2 — Minimal Historical Fetch & Economic Falsification (Binance COIN-M BTC Quarterly).

Evaluates 6 predetermined historical Q2 expiry cycles (2021..2026) of Binance COIN-M
inverse BTC delivery futures (`BTCUSD_YYMMDD`) against reused local `BTCUSDT` Spot 5m
archives and official FRED `DGS3MO` Treasury yields under strict binding rules:
  - Section A: Verified `contract_size_usd` from `dapi/v1/exchangeInfo`, exact rounding
    `Q = floor(B * F_entry / contract_size_usd) * contract_size_usd`, inverse short
    accounting identities `Equity_BTC(t)` & `Equity_to_Notional(t)`, explicit reserve
    separation, and 5m mark-price maintenance-margin / liquidation checks.
  - Section B: Separate B1 (Single-Cycle Cash-Out) and B2 (Continuous Roll accounting
    identities; single-cycle roll-only reference only, no fake multi-quarter roll across
    isolated Q2 contracts).
  - Section C: Explicit `BTCUSDT_VS_BTCUSD` (`QUOTE_CURRENCY_PROXY_LIMITATION`) with
    depeg/conversion stress bounds.
  - Section D: Official Binance delivery prices (`OFFICIAL_DELIVERY_PRICE`) for 2022..2026
    and bounded 1m COIN-M `indexPriceKlines` (`PROXY_INDEX_KLINE`, 60m TWAP pre-2024-11-11
    vs 30m TWAP post-2024-11-11) for 2021 plus 2022..2026 empirical sampling-error calibration.
  - Section E: FRED `DGS3MO` with conservative `eligible_obs_date <= entry_date_utc - 2d`
    cutoff, bond-equivalent investment-yield conversion, zero `DTB3` mixing.

PAPER / RESEARCH ONLY (`LIVE_TRADING: DISABLED`, `HISTORICAL_DIAGNOSTIC`).
"""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import statistics
from typing import Any
import zipfile

import httpx

FIVE_MIN_MS = 300_000
ONE_MIN_MS = 60_000
DAY_MS = 86_400_000
ENTRY_LEAD_DAYS = 30
SETTLEMENT_RULE_CHANGE_MS = int(datetime(2024, 11, 11, 8, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)

# Discovered directly from official Binance Vision S3 catalog & dapi/v1/delivery-price
PILOT_Q2_CONTRACTS: tuple[tuple[int, str, str], ...] = (
    (2021, "BTCUSD_210625", "2021-06-25T08:00:00Z"),
    (2022, "BTCUSD_220624", "2022-06-24T08:00:00Z"),
    (2023, "BTCUSD_230630", "2023-06-30T08:00:00Z"),
    (2024, "BTCUSD_240628", "2024-06-28T08:00:00Z"),
    (2025, "BTCUSD_250627", "2025-06-27T08:00:00Z"),
    (2026, "BTCUSD_260626", "2026-06-26T08:00:00Z"),
)

# Official Binance COIN-M delivery fee (0.015% = 1.5 bps)
BINANCE_COINM_DELIVERY_FEE_RATE = 0.00015


# ---------------------------------------------------------------------------
# Section A & B — Binding COIN-M Inverse Accounting & Collateral Safety
# ---------------------------------------------------------------------------

def round_coinm_notional_usd(
    btc_collateral: float,
    f_entry_usd: float,
    contract_size_usd: float,
) -> float:
    """Q = floor(B * F_entry / contract_size_usd) * contract_size_usd."""
    if btc_collateral < 0.0 or f_entry_usd <= 0.0 or contract_size_usd <= 0.0:
        raise ValueError("Invalid collateral, entry price, or contract_size_usd")
    n_contracts = math.floor((btc_collateral * f_entry_usd) / contract_size_usd)
    return float(n_contracts) * contract_size_usd


def inverse_short_equity_btc(
    btc_collateral: float,
    short_notional_usd: float,
    f_entry_usd: float,
    f_mark_usd: float,
) -> float:
    """Equity_BTC(t) = B + Q * (1/F_mark(t) - 1/F_entry)."""
    if f_entry_usd <= 0.0 or f_mark_usd <= 0.0:
        raise ValueError("Futures prices must be positive")
    return btc_collateral + short_notional_usd * (1.0 / f_mark_usd - 1.0 / f_entry_usd)


def inverse_short_equity_to_notional(
    btc_collateral: float,
    short_notional_usd: float,
    f_entry_usd: float,
    f_mark_usd: float,
) -> float:
    """Equity_to_Notional(t) = 1 + (F_mark(t)/Q) * (B - Q/F_entry)."""
    if short_notional_usd <= 0.0 or f_entry_usd <= 0.0 or f_mark_usd <= 0.0:
        raise ValueError("Notional and prices must be positive")
    return 1.0 + (f_mark_usd / short_notional_usd) * (btc_collateral - short_notional_usd / f_entry_usd)


def verify_coinm_accounting_identities(contract_size_usd: float = 100.0) -> dict[str, Any]:
    """Deterministic verification of Section A & B inverse short identities and edge cases."""
    b_full = 2.0
    f_entry = 60_000.0
    q = round_coinm_notional_usd(b_full, f_entry, contract_size_usd)
    max_identity_err = 0.0
    for f_mark in (15_000.0, 30_000.0, 60_000.0, 120_000.0, 250_000.0):
        eq_btc = inverse_short_equity_btc(b_full, q, f_entry, f_mark)
        notional_btc = q / f_mark
        ratio_direct = eq_btc / notional_btc
        ratio_formula = inverse_short_equity_to_notional(b_full, q, f_entry, f_mark)
        max_identity_err = max(max_identity_err, abs(ratio_direct - ratio_formula))

    # Explicit under-collateralized edge case when fee deductions make B < Q / F_entry
    b_deducted = (q / f_entry) - 0.005  # fee eroded B below Q/F_entry
    ratio_rally = inverse_short_equity_to_notional(b_deducted, q, f_entry, 180_000.0)
    under_collat_drops_below_1 = ratio_rally < 1.0

    # B2 Continuous Roll single-step accounting check (BTC collateral changes across expiry!)
    p_settle = 90_000.0
    deliv_fee_btc = BINANCE_COINM_DELIVERY_FEE_RATE * (q / p_settle)
    b_after = inverse_short_equity_btc(b_full, q, f_entry, p_settle) - deliv_fee_btc
    f_next = 92_000.0
    q_next = round_coinm_notional_usd(b_after, f_next, contract_size_usd)
    # Retaining BTC changes USD hedge size Q_next != Q when settlement != entry!
    roll_notional_changed = (q_next != q) and (b_after < b_full)

    passed = (max_identity_err < 1e-12) and under_collat_drops_below_1 and roll_notional_changed
    return {
        "status": "PASS" if passed else "FAIL",
        "contract_size_usd_tested": contract_size_usd,
        "max_equity_ratio_identity_err": max_identity_err,
        "under_collateralized_rally_ratio_at_3x": round(ratio_rally, 6),
        "under_collateralized_detected": under_collat_drops_below_1,
        "b2_roll_recomputes_collateral_and_notional": roll_notional_changed,
    }


def settlement_averaging_minutes(expiry_utc_ms: int) -> int:
    """Historical Binance COIN-M index averaging rule: 60m before 2024-11-11 08:00Z, 30m from then."""
    return 60 if expiry_utc_ms < SETTLEMENT_RULE_CHANGE_MS else 30


# ---------------------------------------------------------------------------
# Section E — Causal DGS3MO Treasury Hurdle (eligible_obs_date <= entry - 2d)
# ---------------------------------------------------------------------------

def parse_fred_dgs3mo_csv(csv_text: str) -> dict[date, float]:
    out: dict[date, float] = {}
    for idx, row in enumerate(csv.reader(io.StringIO(csv_text))):
        if idx == 0 or len(row) < 2:
            continue
        val_s = row[1].strip()
        if not val_s or val_s == ".":
            continue
        try:
            d = date.fromisoformat(row[0].strip())
            v = float(val_s)
        except ValueError:
            continue
        if math.isfinite(v):
            out[d] = v
    return out


def select_causal_dgs3mo(
    dgs3mo_by_date: dict[date, float],
    entry_utc_ms: int,
    dte_days: float,
    *,
    lag_calendar_days: int = 2,
) -> dict[str, Any]:
    """Conservative causal cutoff: eligible_obs_date <= entry_date_utc - 2 calendar days."""
    entry_dt = datetime.fromtimestamp(entry_utc_ms / 1000.0, tz=timezone.utc)
    cutoff_date = entry_dt.date() - timedelta(days=lag_calendar_days)
    eligible = [d for d in dgs3mo_by_date if d <= cutoff_date]
    if not eligible:
        raise ValueError(f"No eligible DGS3MO observation <= {cutoff_date.isoformat()}")
    chosen_date = max(eligible)
    yield_pct = dgs3mo_by_date[chosen_date]
    # Investment-basis (bond-equivalent) holding-period hurdle over actual DTE
    holding_hurdle_frac = (yield_pct / 100.0) * (dte_days / 365.0)
    return {
        "entry_utc": entry_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cutoff_date_utc": cutoff_date.isoformat(),
        "selected_obs_date": chosen_date.isoformat(),
        "published_yield_pct": round(yield_pct, 4),
        "holding_period_days": round(dte_days, 4),
        "matched_period_hurdle_pct": round(holding_hurdle_frac * 100.0, 4),
        "annualized_hurdle_pct": round(yield_pct, 4),
        "quotation_convention": "FRED_DGS3MO_INVESTMENT_YIELD_PAR_CURVE_NO_DTB3_MIXING",
        "pit_provenance": "PIT_RECONSTRUCTED_NON_NATIVE_VINTAGE_MINUS_2D_CUTOFF",
    }


# ---------------------------------------------------------------------------
# Gate 2A — Bounded Official Acquisition (Only Missing COIN-M + DGS3MO Data)
# ---------------------------------------------------------------------------

def _norm_ms(raw: str) -> int:
    v = int(raw.strip())
    if v > 10**14:
        return v // 1000
    if v < 10**11:
        return v * 1000
    return v


def _download_binance_zip_with_checksum(
    client: httpx.Client,
    url: str,
    dest_zip: Path,
) -> dict[str, Any]:
    dest_zip.parent.mkdir(parents=True, exist_ok=True)
    dest_chk = Path(f"{dest_zip}.CHECKSUM")
    reused = dest_zip.is_file() and dest_chk.is_file()
    retrieved_utc = None
    if not reused:
        r_z = client.get(url)
        r_z.raise_for_status()
        r_c = client.get(url + ".CHECKSUM")
        r_c.raise_for_status()
        dest_zip.write_bytes(r_z.content)
        dest_chk.write_bytes(r_c.content)
        retrieved_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    expected = dest_chk.read_text(encoding="utf-8").strip().split()[0].lower()
    actual = hashlib.sha256(dest_zip.read_bytes()).hexdigest().lower()
    if actual != expected:
        raise IOError(f"SHA-256 mismatch for {dest_zip.name}: {actual} != {expected}")
    return {
        "url": url,
        "path": str(dest_zip),
        "sha256": actual,
        "checksum_verified": True,
        "status": "REUSED" if reused else "DOWNLOADED",
        "retrieved_utc": retrieved_utc,
    }


def _read_kline_zip(zip_path: Path) -> dict[int, tuple[float, float, float, float]]:
    bars: dict[int, tuple[float, float, float, float]] = {}
    with zipfile.ZipFile(zip_path, "r") as zf:
        cname = [n for n in zf.namelist() if n.lower().endswith(".csv")][0]
        with zf.open(cname, "r") as fh:
            for idx, cols in enumerate(csv.reader(io.TextIOWrapper(fh, encoding="utf-8"))):
                if not cols or (idx == 0 and cols[0].strip().lower() == "open_time"):
                    continue
                if len(cols) < 5:
                    continue
                oms = _norm_ms(cols[0])
                bars[oms] = (float(cols[1]), float(cols[2]), float(cols[3]), float(cols[4]))
    return bars


def fetch_gate2_minimal_datasets(cache_dir: Path) -> dict[str, Any]:
    """Download ONLY missing COIN-M Q2 2021..2026 archives, specs, delivery prices, and FRED DGS3MO."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    client = httpx.Client(timeout=25.0)
    try:
        # 1) Official dapi/v1/exchangeInfo snapshot
        ex_path = cache_dir / "dapi_exchange_info.json"
        if not ex_path.is_file():
            r_ex = client.get("https://dapi.binance.com/dapi/v1/exchangeInfo")
            r_ex.raise_for_status()
            ex_path.write_bytes(r_ex.content)
        ex_sha = hashlib.sha256(ex_path.read_bytes()).hexdigest()
        ex_obj = json.loads(ex_path.read_text(encoding="utf-8"))
        btc_specs = [s for s in ex_obj.get("symbols", []) if s.get("pair") == "BTCUSD"]
        contract_sizes = {s.get("contractSize") for s in btc_specs if s.get("contractType") != "PERPETUAL"}
        if len(contract_sizes) != 1:
            raise ValueError(f"Ambiguous COIN-M BTCUSD contractSize: {contract_sizes}")
        verified_contract_size = float(next(iter(contract_sizes)))
        maint_margin_pct = float(btc_specs[0].get("maintMarginPercent", "2.5")) / 100.0

        # 2) Official futures/data/delivery-price?pair=BTCUSD snapshot
        dp_path = cache_dir / "dapi_btcusd_delivery_prices.json"
        if not dp_path.is_file():
            r_dp = client.get("https://dapi.binance.com/futures/data/delivery-price", params={"pair": "BTCUSD"})
            r_dp.raise_for_status()
            dp_path.write_bytes(r_dp.content)
        dp_sha = hashlib.sha256(dp_path.read_bytes()).hexdigest()
        dp_rows = json.loads(dp_path.read_text(encoding="utf-8"))
        delivery_by_date: dict[str, float] = {}
        for row in dp_rows:
            dstr = datetime.fromtimestamp(row["deliveryTime"] / 1000.0, tz=timezone.utc).strftime("%Y-%m-%d")
            delivery_by_date[dstr] = float(row["deliveryPrice"])

        # 3) Official FRED DGS3MO CSV
        dgs_path = cache_dir / "fred_DGS3MO.csv"
        if not dgs_path.is_file():
            r_dgs = client.get("https://fred.stlouisfed.org/graph/fredgraph.csv", params={"id": "DGS3MO"})
            r_dgs.raise_for_status()
            dgs_path.write_bytes(r_dgs.content)
        dgs_sha = hashlib.sha256(dgs_path.read_bytes()).hexdigest()

        # 4) Minimal Binance Vision COIN-M archives for the 6 predetermined Q2 contracts (May + June)
        for yr, sym, _exp_utc in PILOT_Q2_CONTRACTS:
            for mo in ("05", "06"):
                ym = f"{yr}-{mo}"
                # Contract 5m klines
                u_k = f"https://data.binance.vision/data/futures/cm/monthly/klines/{sym}/5m/{sym}-5m-{ym}.zip"
                p_k = cache_dir / "archives" / "cm_klines_5m" / sym / f"{sym}-5m-{ym}.zip"
                rec_k = _download_binance_zip_with_checksum(client, u_k, p_k)
                records.append({"year": yr, "symbol": sym, "dataset": "cm_klines_5m", "ym": ym, **rec_k})

                # Contract 5m markPriceKlines
                u_m = f"https://data.binance.vision/data/futures/cm/monthly/markPriceKlines/{sym}/5m/{sym}-5m-{ym}.zip"
                p_m = cache_dir / "archives" / "cm_markPriceKlines_5m" / sym / f"{sym}-5m-{ym}.zip"
                rec_m = _download_binance_zip_with_checksum(client, u_m, p_m)
                records.append({"year": yr, "symbol": sym, "dataset": "cm_markPriceKlines_5m", "ym": ym, **rec_m})

            # Expiry-month 1m COIN-M BTCUSD indexPriceKlines (for 2021 settlement proxy & 2022-2026 calibration)
            ym_exp = f"{yr}-06"
            u_i = f"https://data.binance.vision/data/futures/cm/monthly/indexPriceKlines/BTCUSD/1m/BTCUSD-1m-{ym_exp}.zip"
            p_i = cache_dir / "archives" / "cm_indexPriceKlines_1m" / f"BTCUSD-1m-{ym_exp}.zip"
            rec_i = _download_binance_zip_with_checksum(client, u_i, p_i)
            records.append({"year": yr, "symbol": "BTCUSD", "dataset": "cm_indexPriceKlines_1m", "ym": ym_exp, **rec_i})
    finally:
        client.close()

    manifest = {
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "verified_contract_size_usd": verified_contract_size,
        "exchange_info_maint_margin_rate": maint_margin_pct,
        "dapi_exchange_info_sha256": ex_sha,
        "dapi_delivery_prices_sha256": dp_sha,
        "fred_dgs3mo_sha256": dgs_sha,
        "official_delivery_prices_by_date": delivery_by_date,
        "total_archives": len(records),
        "downloaded_count": sum(1 for r in records if r["status"] == "DOWNLOADED"),
        "reused_count": sum(1 for r in records if r["status"] == "REUSED"),
        "checksum_verified_count": sum(1 for r in records if r["checksum_verified"]),
        "records": records,
    }
    (cache_dir / "slow_carry_gate2_manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8", newline="\n"
    )
    return manifest


def _load_local_btcusdt_spot_5m_for_months(repo_root: Path, yms: set[str]) -> dict[int, tuple[float, float, float, float]]:
    """Reuse existing local verified BTCUSDT Spot 5m ZIPs (zero spot downloads)."""
    search_dirs = [
        repo_root / "pit_research_exports/n5_historical_dev/archives/spot_kline_5m",
        repo_root / "pit_research_exports/f1_funding_carry/archives/spot_kline_5m",
    ]
    bars: dict[int, tuple[float, float, float, float]] = {}
    found_yms: set[str] = set()
    for ym in sorted(yms):
        zname = f"BTCUSDT-5m-{ym}.zip"
        for d in search_dirs:
            cand = d / zname
            if cand.is_file():
                bars.update(_read_kline_zip(cand))
                found_yms.add(ym)
                break
    missing = sorted(yms - found_yms)
    if missing:
        raise FileNotFoundError(f"Missing local BTCUSDT Spot 5m archives for months: {missing}")
    return bars


# ---------------------------------------------------------------------------
# Gate 2C — Single-Cycle Cash-Out (B1) & Roll-Only Reference Simulation
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class CostScenario:
    name: str
    spot_entry_bps: float       # spot buy fee + half-spread
    spot_exit_bps: float        # spot sell fee + half-spread (0 for B2 roll-only reference)
    fut_entry_bps: float        # COIN-M futures entry fee + half-spread
    fut_delivery_bps: float     # COIN-M delivery fee (1.5 bps official)
    fx_stress_bps: float        # USDT/USD conversion/depeg stress
    reserve_buffer_frac: float  # extra USD cash reserve as fraction of spot BTC capital
    maint_margin_rate: float    # exchange maintenance margin rate


SCENARIOS: dict[str, CostScenario] = {
    "B1_OPTIMISTIC_MAKER": CostScenario(
        name="B1_OPTIMISTIC_MAKER",
        spot_entry_bps=2.0,
        spot_exit_bps=2.0,
        fut_entry_bps=2.0,
        fut_delivery_bps=1.5,
        fx_stress_bps=0.0,
        reserve_buffer_frac=0.0,
        maint_margin_rate=0.025,
    ),
    "B2_ROLL_OPTIMISTIC_REF": CostScenario(
        name="B2_ROLL_OPTIMISTIC_REF",
        spot_entry_bps=0.0,
        spot_exit_bps=0.0,
        fut_entry_bps=2.0,
        fut_delivery_bps=1.5,
        fx_stress_bps=0.0,
        reserve_buffer_frac=0.0,
        maint_margin_rate=0.025,
    ),
    "B1_CONSERVATIVE_TAKER": CostScenario(
        name="B1_CONSERVATIVE_TAKER",
        spot_entry_bps=12.5,   # 10 bps VIP0 taker + 2.5 bps spread/slip
        spot_exit_bps=12.5,
        fut_entry_bps=7.5,     # 5 bps COIN-M taker + 2.5 bps spread/slip
        fut_delivery_bps=1.5,
        fx_stress_bps=10.0,    # 10 bps USDT/USD conversion/basis stress
        reserve_buffer_frac=0.05,
        maint_margin_rate=0.025,
    ),
    "B1_STRESS_DEPEG_AND_RESERVE": CostScenario(
        name="B1_STRESS_DEPEG_AND_RESERVE",
        spot_entry_bps=15.0,
        spot_exit_bps=15.0,
        fut_entry_bps=10.0,
        fut_delivery_bps=1.5,
        fx_stress_bps=30.0,    # 30 bps USDT/USD depeg stress
        reserve_buffer_frac=0.10,
        maint_margin_rate=0.025,
    ),
}


def simulate_coinm_cycle(
    *,
    spot_entry_usd: float,
    spot_exit_usd: float,
    fut_entry_usd: float,
    settle_price_usd: float,
    mark_highs_usd: list[float],
    dte_days: float,
    contract_size_usd: float,
    scenario: CostScenario,
    initial_spot_notional_usd: float = 100_000.0,
    settle_error_bps: float = 0.0,
) -> dict[str, Any]:
    """Exact Section A/B COIN-M inverse short + spot BTC accounting over one cycle."""
    # Acquire B BTC spot; entry fees paid from explicit fee reserve so full B enters COIN-M
    b_btc = initial_spot_notional_usd / spot_entry_usd
    q_usd = round_coinm_notional_usd(b_btc, fut_entry_usd, contract_size_usd)
    if q_usd <= 0.0:
        raise ValueError("Rounded contract notional Q must be > 0")

    # Separate fee reserve + emergency margin buffer (never silently eroding B < Q/F_entry)
    spot_entry_fee_usd = initial_spot_notional_usd * (scenario.spot_entry_bps / 1e4)
    fut_entry_fee_btc = (q_usd / fut_entry_usd) * (scenario.fut_entry_bps / 1e4)
    fut_entry_fee_usd = fut_entry_fee_btc * spot_entry_usd
    margin_buffer_usd = initial_spot_notional_usd * scenario.reserve_buffer_frac

    c_init_usd = initial_spot_notional_usd + spot_entry_fee_usd + fut_entry_fee_usd + margin_buffer_usd
    # Verify collateral ratio along entire 5m mark-price path
    max_mark_high = max(mark_highs_usd) if mark_highs_usd else fut_entry_usd
    min_eq_btc = inverse_short_equity_btc(b_btc, q_usd, fut_entry_usd, max_mark_high)
    min_eq_to_notional = inverse_short_equity_to_notional(b_btc, q_usd, fut_entry_usd, max_mark_high)
    # Note: because B >= Q / F_entry, Equity_to_Notional >= 1.0 even as F_mark -> infinity!
    under_collat = b_btc < (q_usd / fut_entry_usd)
    margin_shortfall = min_eq_to_notional <= scenario.maint_margin_rate

    # Settlement with optional settlement-price stress
    p_settle_eff = settle_price_usd * (1.0 + settle_error_bps / 1e4)
    fut_pnl_btc = q_usd * (1.0 / p_settle_eff - 1.0 / fut_entry_usd)
    delivery_fee_btc = (q_usd / p_settle_eff) * (scenario.fut_delivery_bps / 1e4)
    b_final = b_btc + fut_pnl_btc - delivery_fee_btc

    # Cash-out conversion to USD/USDT (or mark-to-spot liquidation value for B2 reference)
    gross_terminal_btc_usd = b_final * spot_exit_usd
    spot_exit_fee_usd = gross_terminal_btc_usd * (scenario.spot_exit_bps / 1e4)
    fx_cost_usd = gross_terminal_btc_usd * (scenario.fx_stress_bps / 1e4)
    v_final_usd = (gross_terminal_btc_usd - spot_exit_fee_usd - fx_cost_usd) + margin_buffer_usd

    cycle_roe = (v_final_usd - c_init_usd) / c_init_usd
    ann_roe_simple = cycle_roe * (365.0 / dte_days)
    residual_delta_btc = b_btc - (q_usd / fut_entry_usd)

    return {
        "scenario": scenario.name,
        "initial_btc_collateral": round(b_btc, 8),
        "rounded_short_notional_usd": round(q_usd, 2),
        "residual_unhedged_btc": round(residual_delta_btc, 8),
        "under_collateralized_entry": under_collat,
        "initial_committed_capital_usd": round(c_init_usd, 2),
        "peak_committed_capital_usd": round(c_init_usd, 2),
        "margin_buffer_usd": round(margin_buffer_usd, 2),
        "max_mark_high_usd": round(max_mark_high, 2),
        "min_equity_btc": round(min_eq_btc, 8),
        "min_equity_to_notional": round(min_eq_to_notional, 6),
        "margin_shortfall_or_liquidation": margin_shortfall,
        "final_btc_after_delivery": round(b_final, 8),
        "terminal_usd_value": round(v_final_usd, 2),
        "cycle_net_roe_pct": round(cycle_roe * 100.0, 4),
        "annualized_net_roe_pct": round(ann_roe_simple * 100.0, 2),
    }


def run_slow_carry_gate2(repo_root: Path | str, cache_dir: Path | str) -> dict[str, Any]:
    rroot = Path(repo_root).resolve()
    cdir = Path(cache_dir).resolve()

    manifest = fetch_gate2_minimal_datasets(cdir)
    contract_size = float(manifest["verified_contract_size_usd"])
    accounting_check = verify_coinm_accounting_identities(contract_size)

    dgs3mo = parse_fred_dgs3mo_csv((cdir / "fred_DGS3MO.csv").read_text(encoding="utf-8"))
    spot_yms = {f"{yr}-{mo}" for yr, _, _ in PILOT_Q2_CONTRACTS for mo in ("05", "06")}
    spot_bars = _load_local_btcusdt_spot_5m_for_months(rroot, spot_yms)

    official_dp = manifest["official_delivery_prices_by_date"]
    cycles: list[dict[str, Any]] = []
    proxy_calibration_errors_bps: list[dict[str, Any]] = []

    for yr, sym, exp_utc in PILOT_Q2_CONTRACTS:
        exp_dt = datetime.strptime(exp_utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        exp_ms = int(exp_dt.timestamp() * 1000)
        exp_date_str = exp_dt.strftime("%Y-%m-%d")
        target_entry_ms = exp_ms - ENTRY_LEAD_DAYS * DAY_MS

        # Load contract 5m klines & 5m markPriceKlines
        fut_bars: dict[int, tuple[float, float, float, float]] = {}
        mark_bars: dict[int, tuple[float, float, float, float]] = {}
        for mo in ("05", "06"):
            ym = f"{yr}-{mo}"
            fut_bars.update(_read_kline_zip(cdir / "archives" / "cm_klines_5m" / sym / f"{sym}-5m-{ym}.zip"))
            mark_bars.update(_read_kline_zip(cdir / "archives" / "cm_markPriceKlines_5m" / sym / f"{sym}-5m-{ym}.zip"))

        # Load 1m COIN-M BTCUSD indexPriceKlines for expiry month
        idx_1m = _read_kline_zip(cdir / "archives" / "cm_indexPriceKlines_1m" / f"BTCUSD-1m-{yr}-06.zip")
        avg_mins = settlement_averaging_minutes(exp_ms)
        twap_start_ms = exp_ms - avg_mins * ONE_MIN_MS
        twap_closes = [idx_1m[t][3] for t in range(twap_start_ms, exp_ms, ONE_MIN_MS) if t in idx_1m]
        proxy_twap = statistics.mean(twap_closes) if len(twap_closes) == avg_mins else None

        if exp_date_str in official_dp:
            settle_px = official_dp[exp_date_str]
            settle_class = "OFFICIAL_DELIVERY_PRICE"
            if proxy_twap is not None:
                err_bps = ((proxy_twap / settle_px) - 1.0) * 1e4
                proxy_calibration_errors_bps.append({
                    "year": yr, "symbol": sym, "avg_mins": avg_mins,
                    "official_delivery_price": settle_px,
                    "proxy_1m_index_mean": round(proxy_twap, 4),
                    "proxy_minus_official_bps": round(err_bps, 4),
                })
        elif proxy_twap is not None:
            settle_px = proxy_twap
            settle_class = "PROXY_INDEX_KLINE"
        else:
            raise RuntimeError(f"Settlement price UNAVAILABLE for {sym}")

        # Fixed causal entry: first 5m bar >= target_entry_ms where prior bar was observable
        # (use bar opening at target_entry_ms + 5m so entry decision at target_entry_ms uses strictly prior closes!)
        entry_exec_ms = None
        for ts in range(target_entry_ms + FIVE_MIN_MS, exp_ms, FIVE_MIN_MS):
            if ts in spot_bars and ts in fut_bars and (ts - FIVE_MIN_MS) in spot_bars and (ts - FIVE_MIN_MS) in fut_bars:
                entry_exec_ms = ts
                break
        if entry_exec_ms is None:
            raise RuntimeError(f"No valid entry bar for {sym}")

        # Realizable spot exit at/after expiry 08:00Z
        exit_spot_ms = None
        for ts in range(exp_ms, exp_ms + 6 * FIVE_MIN_MS, FIVE_MIN_MS):
            if ts in spot_bars:
                exit_spot_ms = ts
                break
        if exit_spot_ms is None:
            raise RuntimeError(f"No valid spot exit bar at expiry for {sym}")

        spot_entry = spot_bars[entry_exec_ms][0]
        fut_entry = fut_bars[entry_exec_ms][0]
        spot_exit = spot_bars[exit_spot_ms][0]
        dte_days = (exp_ms - entry_exec_ms) / float(DAY_MS)
        gross_basis_pct = ((fut_entry / spot_entry) - 1.0) * 100.0
        gross_ann_basis_pct = gross_basis_pct * (365.0 / dte_days)

        # Mark-price path across [entry_exec_ms, exp_ms)
        mark_highs = [v[1] for t, v in mark_bars.items() if entry_exec_ms <= t < exp_ms]

        hurdle = select_causal_dgs3mo(dgs3mo, entry_exec_ms, dte_days)
        scen_out: dict[str, Any] = {}
        for s_name, scen in SCENARIOS.items():
            sim = simulate_coinm_cycle(
                spot_entry_usd=spot_entry,
                spot_exit_usd=spot_exit,
                fut_entry_usd=fut_entry,
                settle_price_usd=settle_px,
                mark_highs_usd=mark_highs,
                dte_days=dte_days,
                contract_size_usd=contract_size,
                scenario=scen,
            )
            sim["excess_over_dgs3mo_pct"] = round(sim["annualized_net_roe_pct"] - hurdle["annualized_hurdle_pct"], 2)
            scen_out[s_name] = sim

        # Settlement-error sensitivity (+-15 bps on B1_CONSERVATIVE_TAKER)
        sim_settle_plus = simulate_coinm_cycle(
            spot_entry_usd=spot_entry, spot_exit_usd=spot_exit, fut_entry_usd=fut_entry,
            settle_price_usd=settle_px, mark_highs_usd=mark_highs, dte_days=dte_days,
            contract_size_usd=contract_size, scenario=SCENARIOS["B1_CONSERVATIVE_TAKER"], settle_error_bps=15.0,
        )
        sim_settle_minus = simulate_coinm_cycle(
            spot_entry_usd=spot_entry, spot_exit_usd=spot_exit, fut_entry_usd=fut_entry,
            settle_price_usd=settle_px, mark_highs_usd=mark_highs, dte_days=dte_days,
            contract_size_usd=contract_size, scenario=SCENARIOS["B1_CONSERVATIVE_TAKER"], settle_error_bps=-15.0,
        )

        cycles.append({
            "year": yr,
            "symbol": sym,
            "expiry_utc": exp_utc,
            "entry_exec_utc": datetime.fromtimestamp(entry_exec_ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "exit_spot_utc": datetime.fromtimestamp(exit_spot_ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "dte_days": round(dte_days, 4),
            "spot_entry_btcusdt": spot_entry,
            "spot_exit_btcusdt": spot_exit,
            "fut_entry_btcusd": fut_entry,
            "settlement_price_usd": settle_px,
            "settlement_classification": settle_class,
            "settlement_averaging_minutes": avg_mins,
            "spot_vs_settlement_exit_basis_bps": round(((spot_exit / settle_px) - 1.0) * 1e4, 2),
            "gross_cycle_basis_pct": round(gross_basis_pct, 4),
            "annualized_gross_basis_pct": round(gross_ann_basis_pct, 2),
            "mark_bars_in_holding_period": len(mark_highs),
            "dgs3mo_hurdle": hurdle,
            "scenarios": scen_out,
            "settlement_stress_15bps_conservative_ann_roe": {
                "plus_15bps": sim_settle_plus["annualized_net_roe_pct"],
                "minus_15bps": sim_settle_minus["annualized_net_roe_pct"],
            },
        })

    # Gate 2C Decision Rule on recent period (2024..2026)
    recent = [c for c in cycles if c["year"] >= 2024]
    recent_opt_b1_excess = round(statistics.mean(c["scenarios"]["B1_OPTIMISTIC_MAKER"]["excess_over_dgs3mo_pct"] for c in recent), 2)
    recent_opt_b2_excess = round(statistics.mean(c["scenarios"]["B2_ROLL_OPTIMISTIC_REF"]["excess_over_dgs3mo_pct"] for c in recent), 2)
    recent_cons_b1_excess = round(statistics.mean(c["scenarios"]["B1_CONSERVATIVE_TAKER"]["excess_over_dgs3mo_pct"] for c in recent), 2)
    recent_stress_b1_excess = round(statistics.mean(c["scenarios"]["B1_STRESS_DEPEG_AND_RESERVE"]["excess_over_dgs3mo_pct"] for c in recent), 2)

    # Pre-registered Gate 2C stop rule:
    # If even optimistic return fails to clear Treasury + 2.0 pp/yr on recent 2024-2026 -> NO_GO_SAMPLED.
    # If optimistic clears +2pp/yr, check whether conservative also remains positive / defensible.
    any_margin_shortfall = any(
        c["scenarios"]["B1_CONSERVATIVE_TAKER"]["margin_shortfall_or_liquidation"] for c in cycles
    )
    if recent_opt_b1_excess < 2.0 and recent_opt_b2_excess < 2.0:
        verdict = "NO_GO_SAMPLED"
        next_action = "CLOSE_SLOW_CARRY_PILOT_NO_EXPANSION"
    elif recent_cons_b1_excess > 0.0 and not any_margin_shortfall:
        verdict = "PROMISING_DIAGNOSTIC"
        next_action = "EXPAND_TO_ALL_COMPLETED_QUARTERS_2024_2026_VS_2021_2023"
    else:
        verdict = "NO_GO_SAMPLED"
        next_action = "CLOSE_SLOW_CARRY_PILOT_CONSERVATIVE_FAIL"

    return {
        "schema_version": "slow-carry-gate2-v1",
        "evidence_classification": "HISTORICAL_DIAGNOSTIC",
        "quote_currency_proxy": "BTCUSDT_VS_BTCUSD (QUOTE_CURRENCY_PROXY_LIMITATION)",
        "execution_evidence": "PROXY_ONLY (5m OHLC bars; no L1 bid/ask or guaranteed maker fills)",
        "manifest_summary": {k: v for k, v in manifest.items() if k != "records"},
        "accounting_verification": accounting_check,
        "proxy_1m_vs_official_delivery_calibration": proxy_calibration_errors_bps,
        "cycles": cycles,
        "summary_by_year": {
            "annualized_gross_basis_by_year": {str(c["year"]): c["annualized_gross_basis_pct"] for c in cycles},
            "annualized_net_roe_b1_optimistic_by_year": {str(c["year"]): c["scenarios"]["B1_OPTIMISTIC_MAKER"]["annualized_net_roe_pct"] for c in cycles},
            "annualized_net_roe_b1_conservative_by_year": {str(c["year"]): c["scenarios"]["B1_CONSERVATIVE_TAKER"]["annualized_net_roe_pct"] for c in cycles},
            "usd_hurdle_by_year": {str(c["year"]): c["dgs3mo_hurdle"]["annualized_hurdle_pct"] for c in cycles},
            "excess_b1_optimistic_by_year": {str(c["year"]): c["scenarios"]["B1_OPTIMISTIC_MAKER"]["excess_over_dgs3mo_pct"] for c in cycles},
            "excess_b1_conservative_by_year": {str(c["year"]): c["scenarios"]["B1_CONSERVATIVE_TAKER"]["excess_over_dgs3mo_pct"] for c in cycles},
            "excess_b2_roll_opt_ref_by_year": {str(c["year"]): c["scenarios"]["B2_ROLL_OPTIMISTIC_REF"]["excess_over_dgs3mo_pct"] for c in cycles},
        },
        "recent_2024_2026_summary": {
            "b1_optimistic_mean_excess_pct": recent_opt_b1_excess,
            "b2_roll_opt_ref_mean_excess_pct": recent_opt_b2_excess,
            "b1_conservative_mean_excess_pct": recent_cons_b1_excess,
            "b1_stress_mean_excess_pct": recent_stress_b1_excess,
            "clears_hurdle_plus_2pp_b1_optimistic": recent_opt_b1_excess >= 2.0,
            "clears_hurdle_plus_2pp_b2_roll_opt_ref": recent_opt_b2_excess >= 2.0,
        },
        "liquidation_risk": "LOW_FULLY_COLLATERALIZED_1X_SHORT_NO_SHORTFALL_OBSERVED" if not any_margin_shortfall else "MARGIN_SHORTFALL_DETECTED",
        "verdict": verdict,
        "next_action": next_action,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Slow Carry Gate 2 Minimal Historical Fetch & Economic Screen.")
    ap.add_argument("--repo-root", type=Path, default=Path("."), help="Repository root containing local BTCUSDT spot archives")
    ap.add_argument("--cache-dir", type=Path, required=True, help="Research-only cache dir (ignored by Git)")
    ap.add_argument("--out-json", type=Path, default=None, help="Optional output JSON report path")
    args = ap.parse_args(argv)
    report = run_slow_carry_gate2(args.repo_root, args.cache_dir)
    encoded = json.dumps(report, indent=2, sort_keys=True)
    if args.out_json is not None:
        args.out_json.write_text(encoded + "\n", encoding="utf-8", newline="\n")
    print(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
