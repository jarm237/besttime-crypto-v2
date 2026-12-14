# Besttime-Crypto v2 — P1 Descriptive-Only Risk & Scenario Profile Report

**Date:** `2026-12-15`  
**Branch:** `feature/p1-descriptive-risk-profile-20261215` (isolated from `main` and all research branches; not merged or pushed)  
**Product Mode:** `RISK_INTELLIGENCE_DESCRIPTIVE_ONLY`  
**Governance:** Calibrated forecasts `NOT_AUTHORIZED`, BUY/SELL/HOLD recommendations `DISABLED`, live trading `DISABLED`, HAR-RV forward outcomes `UNTOUCHED`, Native-PIT collector `UNTOUCHED`.

---

## 1. Exact Changed & Added Files

- Added [`pit_research/coinm_math.py`](pit_research/coinm_math.py): Self-contained pure math module containing only the 3 audited inverse COIN-M helpers (`round_coinm_notional_usd`, `inverse_short_equity_btc`, `inverse_short_equity_to_notional`), eliminating any cross-branch dependency on Slow Carry Gate 2.
- Added [`pit_research/risk_contract.py`](pit_research/risk_contract.py): Frozen immutable typed data contract (`InstrumentIdentity`, `ObservationProvenance`, `QuantifiedMetric`, `CostAssumptions`, `HypotheticalPosition`, `RiskProfileRequest`, `AssessmentBlock`, `RiskProfileAssessment`), strict UTC & finite-number checks (zero NaN/Infinity in JSON), dependency classification (`REQUIRED`/`OPTIONAL`/`NOT_APPLICABLE`), and per-output validity statuses (`VALID`, `BASELINE_ONLY`, `INSUFFICIENT_DATA`, `NOT_AUTHORIZED`).
- Added [`pit_research/risk_geometry.py`](pit_research/risk_geometry.py): Pure deterministic historical risk engine (B1 realized variance/std/annualized vol & rolling 1D/7D/30D refs, B2 strictly matured `P50/P80/P90/P95` excursion distributions, B3 fixed `lambda_1d=0.94` EWMA reference restricted exclusively to `24H/72H` `binance_um/usd_m_perpetual/BTCUSDT`), deterministic scenario & friction geometry (C1–C7: linear USD-M/Spot, inverse COIN-M via self-contained [`pit_research/coinm_math.py`](pit_research/coinm_math.py), branch-specific TP/SL costs, break-even win rate, symmetric shock grid, conditional `ESTIMATED_LIQUIDATION_BOUNDARY`, instrument-specific funding), graceful 4-block degradation, and read-only local archive / Native-PIT loaders.
- Added [`.github/workflows/ci.yml`](.github/workflows/ci.yml): Minimal read-only GitHub Actions CI (`pull_request` / `push` to `main`, Python 3.11, `pip install -e ".[test]"`, targeted P1 tests + full offline `pytest tests/`, `permissions: contents: read`, no secrets or `pull_request_target`).
- Modified [`pit_research/market_brief.py`](pit_research/market_brief.py) (`+135/-0` lines): Added opt-in `--risk-profile` read-only CLI path while keeping existing default Market Brief behavior, schema (`besttime-market-brief-v1.2`), and blinding unchanged. Explicitly rejects `--forecast-root` when `--risk-profile` is active.
- Added [`tests/test_risk_profile_p1.py`](tests/test_risk_profile_p1.py): 31 targeted unit & integration tests covering Data/PIT (1–8), Scenario Geometry (9–18), Graceful Degradation (19–23), Runtime Isolation (24–28), and Final Acceptance Review regressions (29–31: Check 1 market-linked vs hypothetical-only validity, Check 2 COIN-M numeraire & liquidation residuals, Check 3 Native-PIT/snapshot `available_at_utc <= as_of_utc` causality).

---

## 2. Code Dependency Map

```text
pit_research/market_brief.py  (opt-in --risk-profile CLI; default unchanged)
  └── (lazy import on --risk-profile only)
       ├── pit_research/risk_contract.py   [Python stdlib only]
       └── pit_research/risk_geometry.py   [Python stdlib only]
             ├── pit_research/risk_contract.py
             ├── pit_research/coinm_math.py
             │     (self-contained pure math only: round_coinm_notional_usd,
             │      inverse_short_equity_btc, inverse_short_equity_to_notional)
             └── pit_research/dataset.py (_open_readonly_db, _read_verified_blob,
                   _extract_observations; operational mode only, SQLite URI mode=ro,
                   strict `response_received_ms <= as_of_ms`; ZERO HAR-RV reads)
```

- Zero v1 imports (`AgentOrchestrator`, `WorldState`, `EventBus`, `ExecutionAgent`, `AutoTrader` verified absent via AST test).
- Zero new databases, workers, collectors, API servers, network calls, or model training.

---

## 3. Validation Results

| Suite | Command | Result |
|---|---|---|
| Targeted P1 suite | `.\.venv\Scripts\python.exe -m pytest -v tests/test_risk_profile_p1.py` | **31/31 PASS** (`0.87s`) |
| Core regression (`market_brief`) | `.\.venv\Scripts\python.exe -m pytest -q tests/test_market_brief.py` | **4/4 PASS** |
| Full repository offline suite (clean PR branch off `main`) | `.\.venv\Scripts\python.exe -m pytest -q tests/` | **158/158 PASS** |
| Live SQLite read-only integrity (`PRAGMA quick_check`) | `har_rv_forward.sqlite` & `btc_native_pit_v1/manifest.db` | **`ok` / `ok`** (zero HAR-RV outcome reads) |

---

## 4. Real Read-Only Examples

### A. Full Linear USD-M Profile (`binance_um/usd_m_perpetual/BTCUSDT`, `2026-11-30T00:00:00Z`, `24H`)

Command:
```powershell
.\.venv\Scripts\python.exe -m pit_research.market_brief --risk-profile `
  --venue binance_um --instrument-type usd_m_perpetual --symbol BTCUSDT `
  --as-of-utc 2026-11-30T00:00:00Z --horizon 24H --exports-root pit_research_exports --lookback-days 365 `
  --side LONG --entry-price 60000 --quantity-base 0.5 --stop-loss 57600 --take-profit 64800 `
  --margin-model isolated --collateral-amount 6000 --collateral-currency USDT `
  --mmr 0.004 --liq-fee-bps 50 --mark-price-convention last_closed_5m_mark_proxy `
  --entry-fee-bps 4 --tp-exit-fee-bps 2 --sl-exit-fee-bps 5 `
  --entry-slippage-bps 1 --sl-exit-slippage-bps 3 --half-spread-bps 1 --format json
```

Observed results (`assessment_id: rp1_307ac76f11bb431b`):
- `pit_data_health`: `VALID` — `105,121` closed `5m` bars (`coverage_ratio=1.0`, `missing_bars=0`), `last_close_price=59,983.7` at `2026-11-29T23:59:59.999Z`, `is_stale=false`, `HISTORICAL_NON_NATIVE_PIT_ARCHIVE`.
- `historical_volatility_excursion`: `VALID` — trailing 24H `rv=0.00080093`, `std=0.028301`, `ann_vol=54.0685%`; non-overlapping 24H excursions (`n_nonov=365`, `step_obs_n=2,185`, `2025-11-30..2026-11-30`): `|terminal| P50=1.13%, P90=3.58%`, `max_abs P50=2.23%, P90=4.86%, P95=6.53%`; `ewma_reference` = `BASELINE_ONLY` (`ann_vol=57.1449%` vs `RV_Persist=54.0685%`, `high_risk_warning=NOT_AUTHORIZED`, `calibrated_probability=NOT_AUTHORIZED`).
- `derivatives_context`: `VALID` — latest causally available settled funding `0.6961 bps/8h` (2026-11-29T16:00:00Z + 60s lag `<= 2026-11-30T00:00:00Z`, `is_stale=false`). Optional `mark_index_basis_bps`, `open_interest_base`, and `dvol_30d_pct` independently marked `INSUFFICIENT_DATA`.
- `deterministic_scenario_geometry`: `VALID` — `LONG` 0.5 BTC @ `60,000` (`entry_price_provenance=USER_SUPPLIED_HYPOTHETICAL_NOT_OBSERVED_MARKET_PRICE`), SL `-4.0%` (`57,600`), TP `+8.0%` (`64,800`), gross break-even `33.33%`, ex-funding net break-even `34.40%`, `ESTIMATED_LIQUIDATION_BOUNDARY=48,472.2503` (`-19.21%`, conditional isolated-margin estimate), `SL / hist_P50 = 1.7924x`, `SL / hist_P90 = 0.8228x` (descriptive ratio only).

### B. Missing-Data Graceful Degradation (`binance_um/usd_m_perpetual/ETHUSDT`)

- `overall_validity`: **`INSUFFICIENT_DATA`** | `assessment_scope`: **`HYPOTHETICAL_SCENARIO_ONLY`** (never misrepresents missing market prices as a valid market-linked assessment).
- `pit_data_health`: `INSUFFICIENT_DATA` (`Price Anchor: UNAVAILABLE`, zero BTC proxy substitution).
- `historical_volatility_excursion`: `INSUFFICIENT_DATA`; `ewma_reference`: `NOT_AUTHORIZED`.
- `derivatives_context`: `INSUFFICIENT_DATA`.
- `deterministic_scenario_geometry`: `VALID` (`SHORT` 5 ETH @ `3,200`, `entry_price_provenance=USER_SUPPLIED_HYPOTHETICAL_NOT_OBSERVED_MARKET_PRICE`, SL `3,360`, TP `2,880`, gross BE `33.33%`, ex-funding net BE `33.87%`, `ESTIMATED_LIQUIDATION_BOUNDARY=INSUFFICIENT_DATA` due to unprovided MMR/mark convention).

### C. Inverse COIN-M Delivery Geometry (`binance_coinm/coin_m_delivery/BTCUSD_260626`, `2026-06-01T00:00:00Z`)

- Matched local `BTCUSD_260626` `5m` archives (`last_close=73,702.8`, `n_nonov=30`, `24H ann_vol=21.72%`, `max_abs P50=1.95%, P90=2.79%`); `ewma_reference=NOT_AUTHORIZED`; perpetual funding `NOT_APPLICABLE`.
- **2x Leveraged Short** (`1.0 BTC` collateral, `Q=140,000 USD` @ `70,000`, `mmr=0.5%`, `liq_fee=0.5%`): gross BE `45.00%`, net BE `45.37%`, `ESTIMATED_LIQUIDATION_BOUNDARY=138,489.2086 USD` (`boundary_exists_in_positive_price_space=true`).
- **1x Fully Collateralized Short** (`2.05 BTC` collateral, `Q=147,400 USD` @ `73,700`, `B_eff > Q/E`): gross BE `45.00%`, net BE `45.37%`, `ESTIMATED_LIQUIDATION_BOUNDARY`: `status=VALID`, `boundary_exists_in_positive_price_space=false`, `estimated_liquidation_price=null`.

---

## 5. Provenance, Limitations & Partial-Validity Disclosure

- All local archive historical volatility/excursion figures carry `HISTORICAL_NON_NATIVE_PIT_ARCHIVE` provenance and are strictly `< 2026-12-01T00:00:00Z` in replay mode (`HISTORICAL_DIAGNOSTIC`, not clean OOS).
- `5m` OHLC sub-bars cannot establish intrabar stop-loss vs take-profit crossing order when both barriers lie inside the same bar.
- `ESTIMATED_LIQUIDATION_BOUNDARY` is a conditional isolated-margin estimate, not an exchange-exact liquidation price; cross/portfolio margin and missing MMR/fee/mark specifications return `INSUFFICIENT_DATA` without invented defaults.
- `HAR-RV` comparisons remain `BENCHMARK_NOT_EVALUABLE`; blinded forward outcomes were never accessed.
