# Besttime-Crypto — Data Procurement Gate & Non-Paid Independent Research Report

- **Generated (UTC):** `2026-12-10T10:55:00Z` (`2026-12-10T17:55:00+07:00`)
- **Repository:** `D:\Workspaces\besttime-crypto-v2`
- **Prior Checkpoints Preserved:** C4 (`328b866`), F1 (`c1ba1af`), F2/O1 (`5dd29d0`), 18-Candidate Triage & Track A Holdout (`bca0ac3`)
- **Mode:** `PAPER / RESEARCH ONLY` (`LIVE_TRADING: DISABLED`; zero purchases, zero Tardis HTTP 429 retries)

---

## 0. Final Procurement Gate & Parallel Research Decision

```yaml
DERIBIT:
  current_evidence: INSUFFICIENT_FOR_PROMOTION
  minimum_dataset: >
    4-year daily Tardis deribit/options_chain L1 CSVs (BTC+ETH, 2022-2026, ~1,460 days)
    still only achieves 80% power for MDE_Sharpe >= 1.33 (n_eff=53 monthly 28D or 231 weekly 7D
    at BTC/ETH rho=0.80); 1-year quarterly plan (n_eff=13 monthly / 58 weekly) has MDE_Sharpe=2.66.
  verified_cost: >
    Tardis.dev All-Exchanges/Options: Solo $1,200/mo ($1,200/4m monthly, $3,600/12m quarterly,
    $14,400/4y yearly); Academic $650/mo ($1,950/12m quarterly, $7,800/4y yearly; .edu required);
    Professional $2,200/mo; Free 10-day trial (days 1-10 of prior month, no CC).
  purchase_recommendation: DO_NOT_BUY

TOKEN_UNLOCK:
  pro_pit_access: VERIFIED
  historical_version_coverage: "Pro: +-1y ($69-$99/mo, personal); Standard: +-2y ($450-$600/mo); Elite: +-3y ($600-$800/mo)"
  trial_available: true
  purchase_recommendation: DO_NOT_BUY

NEW_RESEARCH:
  hypotheses_screened: 2
  eligible_experiments: 2
  empirical_results: >
    BOTH REJECTED (NO_GO):
    (1) M1_FOMC_SCHEDULED_EVENT (55 official Fed FOMC meetings 2020-2026 vs 308 non-FOMC Wed):
        Pre-FOMC 24h drift collapsed from +148.7 bps DEV (p=0.021) to +3.5 bps EVAL (-6.5 bps net10, p=0.94);
        Post-FOMC +24h continuation >=25bps failed DEV (+63.8 bps, p=0.49; 4h -80.6 bps) despite EVAL +175.2 bps (n=15, ~5 trades/yr).
    (2) M2_US_EQUITY_CLOSE_TO_BTC_OVERNIGHT_AND_SESSION (1,804 FRED SP500/NASDAQ/VIX + 727k BTC 5m bars):
        Zero OOS equity-close lead-lag (EVAL R2 = -0.0168 to +0.0035; all threshold rules -13.5 to -27.3 bps net10);
        UTC session timing deeply negative net of 10 bps daily switching (EVAL US -12.4 bps/d, Non-US -1.5 bps/d vs BH +6.1 bps/d).

HAR_RV_FORWARD: UNTOUCHED
NATIVE_PIT: UNTOUCHED
LIVE_TRADING: DISABLED
```

---

## 1. Section A — Forensic Audit of Existing Deribit Bounded Replay

All 3 free Tardis 2022 L1 snapshots (`2022-01-01`, `2022-03-01`, `2022-05-01`) and results (`deribit_tardis_l1_feasibility_screen.json`) are preserved intact without retrying Tardis HTTP 429 endpoints. `DERIBIT_ECONOMIC_EDGE` remains `INCONCLUSIVE` (`n = 3` is strictly diagnostic).

**Verified Trade-Level Accounting & Limitations:**
- **Hedge Turnover & Friction Verified Exact:** Across the 12 audited BTC/ETH `7D` & `28D` ATM short straddles, hourly BS delta hedging (`2%` delta deadband, `3 bps` one-way Perp cost) generated **`6.35×`–`7.46×`** turnover on `7D` (`19.4–22.4 bps` hedge cost) and **`5.69×`–`16.04×`** turnover on `28D` (`15.5–47.4 bps` hedge cost), plus `7.0–7.6 bps` Deribit entry/delivery fees and `10.0–25.1 bps` L1 half-spread. Perp hedge funding ranged from `-5.2` to `+14.1 bps`.
- **Two Material Conservative Limitations Confirmed:**
  1. **Intrabar Liquidation & Margin Stress Not Yet Enforced:** Real underlying 1h spot excursions hit **`-28.9%` to `-29.2%`** on BTC `28D` and **`-37.3%` to `-41.5%`** on ETH `28D` (`2022-01` & `2022-05`). On coin-margined Deribit portfolios, `-40%` drops inflict severe convexity/margin calls before expiration.
  2. **Sticky-Entry-IV Delta & Severe L1 Depth Bottlenecks:** Using entry `mark_iv` for hourly BS delta understates vol-spike hedge turnover. Furthermore, top-of-book L1 depth on `28D` ATM collapsed to **`$2,725`–`$4,316`** on 3 of 6 `28D` observations (`2022-01` ETH `$3,676`, `2022-03` BTC `$4,316`, `2022-05` ETH `$2,725`), exposing acute capacity limits.

---

## 2. Section B — Corrected Official Commercial Pricing & Capabilities

### 2.1 Tardis.dev (Verified Official Pricing)
- **Scope Required:** Deribit Options requires the **All Exchanges / Derivatives & Options** plan (lower-cost Perpetuals plan excludes options). Internal research/backtesting/trading permitted; no raw redistribution; downloaded data remains licensed post-subscription.
- **Tiers & Historical Depth (Tied Strictly to Billing Interval):**
  - **Academic** (`.edu`/`.ac.*` required, CSV only, quarterly/yearly only): `$650/mo` → **`$1,950`** (quarterly = `12m` depth) / **`$7,800`** (yearly = `4y` depth).
  - **Solo** (CSV only): `$1,200/mo` → **`$1,200`** (monthly = `4m` depth) / **`$3,600`** (quarterly = `12m` depth) / **`$14,400`** (yearly = `4y` depth).
  - **Professional** (adds Raw Replay API & Tardis Machine): `$2,200/mo`.
- **Free Trial:** 1-month no-credit-card trial granting **days 1–10 of the previous calendar month** (10 days only — adequate for parser/L2 verification, unusable for multi-regime economic testing).

### 2.2 Tokenomist (Corrected Pro Permissions & Free Trial)
- **Correction to Prior Assumption:** Official `tokenomist.ai` documentation confirms **Tokenomist Pro (`$69–$99/mo`, `1,000` calls/mo, personal use only) DOES include basic Point-in-Time capabilities (`±1 year` vesting schedule window)**, AND a **requestable Free Trial (`1,000` API calls/mo)** exists! Elite is **not** mandatory merely to verify PIT schema/provenance.
- **Tier Comparison:**
  - **Free Trial:** `$0` (requestable), `1,000` calls/mo, limited evaluation access.
  - **Pro:** `$69–$99/mo` (`~$828/yr`), `1,000` calls/mo, `±1y` schedule window, basic PIT, personal-use license only.
  - **Standard:** `$450–$600/mo` (`~$5,400/yr`), `50,000` calls/mo, `±2y` window, standard PIT, internal business license.
  - **Elite:** `$600–$800/mo` (`~$7,200/yr`), `500,000` calls/mo, full `±3y` Point-in-Time history / token versioning, internal business license.

---

## 3. Section C — Minimum Economically Useful Dataset, Power & Purchase Decision

### 3.1 Deribit Options Power & MDE (`purchase_recommendation: DO_NOT_BUY`)

At two-sided `α = 0.05` and `80%` power (`z = 2.80`), accounting for BTC/ETH cross-asset correlation (`ρ ≈ 0.80` → `n_eff = 2 / (1 + ρ) = 1.11×` single-asset `n`):

| Structure (Non-Overlapping) | Est. Trade SD | Friction (`bps`) | `1y` ($3,600 Solo Qtr): `n_eff` / `MDE_net` / `MDE_Sharpe` | `4y` ($14,400 Solo Yr): `n_eff` / `MDE_net` / `MDE_Sharpe` |
|---|---:|---:|---|---|
| `7D` Weekly ATM Straddle (`52/yr`) | `120 bps` | `42 bps` | `n_eff = 58` / **`+44.2 bps`** (gross `86.2`) / **`Sh = 2.66`** | `n_eff = 231` / **`+22.1 bps`** (gross `64.1`) / **`Sh = 1.33`** |
| `28D` Monthly ATM Straddle (`12/yr`) | `220 bps` | `49 bps` | `n_eff = 13` / **`+168.8 bps`** (gross `217.8`) / **`Sh = 2.66`** | `n_eff = 53` / **`+84.4 bps`** (gross `133.4`) / **`Sh = 1.33`** |
| `28D` Monthly `25Δ` Skew RR (`12/yr`) | `180 bps` | `29 bps` | `n_eff = 13` / **`+138.1 bps`** (gross `167.1`) / **`Sh = 2.66`** | `n_eff = 53` / **`+69.1 bps`** (gross `98.1`) / **`Sh = 1.33`** |

**Why `DO_NOT_BUY`:** A `$3,600` 12-month Solo plan is statistically blind (`MDE_Sharpe = 2.66`). Even a `$14,400` 4-year Solo plan requires an implausible `Sharpe >= 1.33` net of `29–49 bps` friction for 80% power while carrying `-170` to `-452 bps` crash tails and `$2.7k–$4.3k` thin-book depth — and our live `$0` `NATIVE_PIT` collector is already recording Deribit chains natively.

### 3.2 Token Unlock PIT (`purchase_recommendation: DO_NOT_BUY`)
- Target liquid Binance tokens with known historical vesting revisions (`STRK`, `WLD`, `ARB`, `ENA`, `W`, `APT`, `OP`, `SUI`, `TIA`, `JUP`) require verified historical version timestamps (never present-day overwritten calendars).
- **Why `DO_NOT_BUY`:** Do **not** spend `$5,400–$7,200/yr` on Standard/Elite given the Oct 2026 SSRN 913-event null finding (`-0.14%`, `95% CI [-0.81%, +0.53%]`) and `211–1,550 bps` 7d short MAE. If ever audited further, request the **`$0` Free Trial** first to inspect `v5/point-in-time/versions` revision-timestamp provenance at zero cost.

---

## 4. Section D — Parallel Non-Paid Research: Two New Independent Experiments (Both Falsified)

Tested two genuinely different economic mechanisms on 100% free, officially timestamped historical PIT data (`727,488` verified Binance 5m `BTCUSDT` bars `2020–2026`, official `federalreserve.gov` FOMC calendars, and official FRED `SP500`/`NASDAQCOM`/`VIXCLS`; `DEV 2020–2023` vs locked `EVAL 2024–2026`; realistic `10 bps` VIP0 / `12 bps` retail Perp RT friction):

### 4.1 Experiment `M1_FOMC_SCHEDULED_EVENT` (`55` Scheduled Meetings: `31` DEV, `24` EVAL)

- **Alignment Check Passed:** Initial 5m `|move|` at `14:00 ET` (`18:00Z` EDT / `19:00Z` EST) was **`80.7 bps` (DEV) / `40.4 bps` (EVAL)** vs non-FOMC Wednesdays **`16.5 / 12.8 bps`** (3.2×–4.9× event spike).
- **Results (`REJECT / NO_GO`):**
  - `M1A_pre_fomc_24h_drift` (`[-24h, -5m]`): DEV **`+148.7 bps`** (`t = +2.31`, `p = 0.0208`, `win = 77.4%`) → **collapsed completely on EVAL to `+3.48 bps` (`net10 = -6.52 bps`, `t = +0.08`, `p = 0.940`, worse than non-FOMC Wednesdays `+44.69 bps`!)**.
  - `M1B_post_24h_continuation_ge25bps` (`[+5m, +24h]` when `|init 5m| >= 25 bps`): EVAL `n=15` showed `+175.2 bps` (`t = +2.36`, `p = 0.0184`), **but failed DEV (`n=19`: `+63.8 bps`, `t = +0.69`, `p = 0.4905`, `CI [-105.9, +248.8]`, with 4h negative `-80.6 bps`)** and yields only ~5 trades/year!

### 4.2 Experiment `M2_US_EQUITY_CLOSE_TO_BTC_OVERNIGHT_AND_SESSION` (`1,804` FRED Trading Days, `21:05Z` DST-Safe Decision)

- **Results (`REJECT / NO_GO`):**
  - `M2A` Cross-Market OLS (`DEV 2020–2023` → locked `EVAL 2024–2026`, `n = 730`): Zero OOS predictability on overnight `[21:05Z → 13:00Z]` (`R² = -0.0168` to `+0.0009`, `corr = -0.041` to `+0.049`) and `+24h` (`R² = -0.0101` to `+0.0035`). Every threshold rule (`|NASDAQ| >= 1%` or `|divergence| >= 2%`) was **deeply negative net of 10 bps RT in BOTH DEV (`-6.2` to `-24.8 bps`) and EVAL (`-13.5` to `-27.3 bps`)**.
  - `M2B` UTC Session Seasonality (`US [13:00–21:00Z]` vs `Non-US [21:00–13:00Z]`): Destroyed by `10 bps/day` switching friction (`DEV`: US `-1.80 bps/d`, Non-US `+0.16 bps/d` vs B&H `+18.46 bps/d`; `EVAL`: US **`-12.36 bps/d`**, Non-US **`-1.53 bps/d`** vs B&H `+6.09 bps/d`).

---

## 5. Reproducibility Artifacts

- Implementation & tests: `pit_research/m1_m2_macro_crossmarket_screen.py`, `tests/test_m1_m2_screen.py`
- Machine-readable outputs: `m1_m2_macro_crossmarket_screen.json`, `deribit_tardis_l1_feasibility_screen.json`
- Official free raw archives (ignored by Git): `pit_research_exports/m1_m2_macro_crossmarket/` (`fomc_calendars_raw.html`, `fomc_2020_raw.html`, `fred_SP500.csv`, `fred_NASDAQCOM.csv`, `fred_VIXCLS.csv`).
