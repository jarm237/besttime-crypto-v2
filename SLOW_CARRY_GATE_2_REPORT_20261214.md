# Besttime-Crypto — Slow Carry Gate 2 Historical Feasibility Report (Binance COIN-M BTC Quarterly)

- **Generated (UTC):** `2026-12-14T06:10:00Z` (`2026-12-14T13:10:00+07:00`)
- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **Base `main` Preserved:** `72ed6b3b2e88d34be74b37c4272697e92b9b2330`
- **Research Branch:** `research/slow-carry-historical-20261214` (pushed to `origin`, not merged into `main`)
- **Mode:** `PAPER / RESEARCH ONLY` (`HISTORICAL_DIAGNOSTIC`, `EXECUTION_EVIDENCE: PROXY_ONLY`, `LIVE_TRADING: DISABLED`)

---

## 0. Final Gate 2 Decision

```yaml
SLOW_CARRY_GATE_2:
  primary: BINANCE_COIN_M_BTC_QUARTERLY
  pilot: Q2_2021_TO_Q2_2026
  contracts_requested: 6
  contracts_verified: 6
  historical_archives_downloaded: 30
  checksum_status: PASS

ACCOUNTING:
  inverse_math: PASS
  contract_specs: VERIFIED_DAPI_EXCHANGE_INFO_100USD
  margin_model: VERIFIED_1X_BTC_COLLATERAL_SEPARATE_FEE_RESERVE_2P5PCT_MAINT
  settlement_quality: "5/6 OFFICIAL_DELIVERY_PRICE (2022-2026) + 1/6 PROXY_INDEX_KLINE (2021, calibrated <1 bps)"
  quote_currency_proxy: BTCUSDT_VS_BTCUSD

ECONOMICS:
  tested_expiry_cycles: 6
  annualized_gross_basis_by_year:
    "2021": 9.08
    "2022": 1.83
    "2023": 5.21
    "2024": 12.64
    "2025": 8.04
    "2026": 0.49
  annualized_net_roe_by_year:
    "2021": 6.75
    "2022": 0.21
    "2023": 1.24
    "2024": 5.75
    "2025": -0.01
    "2026": -4.31
  usd_hurdle_by_year:
    "2021": 0.02
    "2022": 1.07
    "2023": 5.34
    "2024": 5.46
    "2025": 4.36
    "2026": 3.68
  excess_return_by_year:
    "2021": 6.73
    "2022": -0.86
    "2023": -4.10
    "2024": 0.29
    "2025": -4.37
    "2026": -7.99
  recent_period_excess_return: "B1_OPTIMISTIC: +0.45%/yr | B2_ROLL_OPT_REF: +0.94%/yr | B1_CONSERVATIVE: -4.02%/yr (2024-2026 mean vs DGS3MO)"
  liquidation_risk: LOW_FULLY_COLLATERALIZED_1X_SHORT_NO_SHORTFALL_OBSERVED
  execution_evidence: PROXY_ONLY

FINAL:
  verdict: NO_GO_SAMPLED
  full_historical_expansion: NOT_AUTOMATIC
  next_action: CLOSE_SLOW_CARRY_PILOT_NO_EXPANSION

HAR_RV_FORWARD: UNTOUCHED
NATIVE_PIT: UNTOUCHED
LIVE_TRADING: DISABLED
```

*(Note: `annualized_net_roe_by_year` and `excess_return_by_year` above report `B1_CONSERVATIVE_TAKER`; `B1_OPTIMISTIC_MAKER` and `B2_ROLL_OPTIMISTIC_REF` are tabulated in Section 3 below — ALL three fail the pre-registered Gate 2C recent-period hurdle of `DGS3MO + 2.00%/yr`.)*

---

## 1. Gate 2A — Minimal Official Acquisition & Settlement Calibration

- **Verified Q2 Contracts (from official `data.binance.vision` S3 catalog + `dapi/v1/exchangeInfo`):**
  `BTCUSD_210625`, `BTCUSD_220624`, `BTCUSD_230630`, `BTCUSD_240628`, `BTCUSD_250627`, `BTCUSD_260626` (`contractSize = 100` USD, `marginAsset = BTC`, `quoteAsset = USD`, `maintMarginPercent = 2.5%`, expiry `08:00:00 UTC`).
- **Downloaded Minimal Archives (`pit_research_exports/slow_carry_gate2/`, `.gitignore`d):**
  - `30 / 30` official Binance Vision monthly ZIPs (`12` `cm_klines_5m`, `12` `cm_markPriceKlines_5m`, `6` `cm_indexPriceKlines_1m` for June `2021–2026`) — **`30 / 30` `.CHECKSUM` SHA-256 PASS**.
  - Reused existing local verified `BTCUSDT` Spot 5m ZIPs (`0` spot downloads).
  - Downloaded official `dapi/v1/exchangeInfo`, `futures/data/delivery-price?pair=BTCUSD` (18 quarters `2022-03..2026-06`), and official FRED `DGS3MO` CSV (`eligible_obs_date <= entry_date_utc - 2 calendar days`, investment-yield par curve, zero `DTB3` mixing).
- **Date-Dependent Settlement Calibration (`PROXY_INDEX_KLINE` vs `OFFICIAL_DELIVERY_PRICE`):**
  - `5/6` cycles (`2022–2026`) use **`OFFICIAL_DELIVERY_PRICE`** directly from Binance.
  - Across `2022–2026`, our date-dependent `1m` index close mean (`60m` pre-`2024-11-11`, `30m` from `2024-11-11`) matched Binance's official delivery price within **`-0.94` to `+0.37 bps`** (`2022: +0.37`, `2023: +0.12`, `2024: -0.42`, `2025: -0.94`, `2026: -0.85 bps`), calibrating `2021` `PROXY_INDEX_KLINE` (`34,183.81`).

---

## 2. Gate 2B — Contract & Accounting Verification (`PASS`)

Verified deterministically in `tests/test_slow_carry_gate2.py` (`4/4 PASS`):
- Exact rounding `Q = floor(B * F_entry / contract_size_usd) * contract_size_usd` (tested with non-100 contract sizes as well as verified `100` USD).
- `Equity_BTC(t)` and `Equity_to_Notional(t)` verified to `1e-12` across `10×` rallies; under-collateralized edge case (`B < Q / F_entry`) explicitly detected; B2 roll collateral & notional recomputation verified (no fake multi-quarter roll backtest constructed across isolated Q2 contracts).
- Across all 6 cycles (`5m` `markPriceKlines` path), `min_equity_to_notional = 1.00033..1.00061` (`0` margin shortfalls or liquidations).

---

## 3. Gate 2C & 2D — Economic Screen Across All 6 Q2 Cycles (`NO_GO_SAMPLED`)

Entry at first causal 5m bar starting `>= expiry - 30d + 5m` (`DTE = 29.9965d`); exit at expiry `08:00:00Z` settlement + first realizable `BTCUSDT` spot 5m open (`QUOTE_CURRENCY_PROXY_LIMITATION` disclosed).

| Year | Contract | Settle Class | Gross Ann Basis | `DGS3MO` (`-2d` obs) | Exit Spot/Settle Basis (`bps`) | `B1_OPT` Net / Excess | `B2_ROLL_OPT` Excess | **`B1_CONS` Net / Excess** | `B1_STRESS` Excess |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| `2021` | `BTCUSD_210625` | `PROXY_INDEX_KLINE` (60m) | `+9.08%` | `0.02%` (`05-24`) | `+28.54` | `+11.57% / +11.55%` | `+12.04%` | `+6.75% / +6.73%` | `+3.36%` |
| `2022` | `BTCUSD_220624` | `OFFICIAL_DELIVERY_PRICE` | `+1.83%` | `1.07%` (`05-23`) | `+32.35` | `+4.67% / +3.60%` | `+4.09%` | `+0.21% / -0.86%` | `-3.91%` |
| `2023` | `BTCUSD_230630` | `OFFICIAL_DELIVERY_PRICE` | `+5.21%` | `5.34%` (`05-26`) | `+11.62` | `+5.76% / +0.42%` | `+0.91%` | `+1.24% / -4.10%` | `-7.20%` |
| `2024` | `BTCUSD_240628` | `OFFICIAL_DELIVERY_PRICE` | `+12.64%` | `5.46%` (`05-24`) | `-9.44` | `+10.51% / +5.05%` | `+5.54%` | `+5.75% / +0.29%` | `-3.03%` |
| `2025` | `BTCUSD_250627` | `OFFICIAL_DELIVERY_PRICE` | `+8.04%` | `4.36%` (`05-23`) | `-21.82` | `+4.44% / +0.08%` | `+0.56%` | `-0.01% / -4.37%` | `-7.42%` |
| `2026` | `BTCUSD_260626` | `OFFICIAL_DELIVERY_PRICE` | `+0.49%` | `3.68%` (`05-22`) | `+3.59` | `-0.09% / -3.77%` | `-3.28%` | `-4.31% / -7.99%` | `-10.82%` |
| **`2024–2026` Mean** | *(Recent Period)* | `3/3 OFFICIAL` | **`+7.06%`** | **`4.50%`** | `-9.22` | **`+4.95% / +0.45%`** | **`+0.94%`** | **`+0.48% / -4.02%`** | **`-7.09%`** |

### Why `NO_GO_SAMPLED` (Pre-Registered Gate 2C Stop Rule Triggered)
1. **Even the Optimistic Upper Bound Fails `DGS3MO + 2.00%/yr`:** Across `2024–2026`, `B1_OPTIMISTIC_MAKER` averages only **`+0.45%/yr`** above `DGS3MO` (and even theoretical zero-spot-cost `B2_ROLL_OPTIMISTIC_REF` averages only **`+0.94%/yr`** above `DGS3MO`), failing the pre-registered `+2.00%/yr` recent-period feasibility hurdle.
2. **Conservative & Stress Economics Are Deeply Negative:** Under `B1_CONSERVATIVE_TAKER` (`41.5 bps` cycle friction including `10 bps` USDT/USD FX stress + `5%` reserve buffer), `2024–2026` mean excess return is **`-4.02%/yr`** (`2024: +0.29%`, `2025: -4.37%`, `2026: -7.99%`; stress `-7.09%/yr`), and settlement timing + `BTCUSDT`/`BTCUSD` exit basis dragged `2024–2025` by `-9.4` to `-21.8 bps` per cycle.
3. **Decision:** Close Slow Carry pilot as **`NO_GO_SAMPLED`** without automatic full-quarter expansion (`full_historical_expansion: NOT_AUTOMATIC`).
