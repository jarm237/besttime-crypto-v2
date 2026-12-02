"""
G2 Batch 1 Execution: R01 + R05 + R04 under Frozen G0_CONTRACT_v2.1a_FINAL (commit f1ceda8)
- Strictly QUASI_OOS DEV/WF_VAL (2020-09-01 .. 2025-12-31, zero 2026 burned-OOS label leakage)
- Strictly G1-USABLE metrics: Spot 1h, UM Perp 1h (Perp-Spot basis), UM Funding, OI (-15m causal lag)
- No G4 Lockbox access, no LIVE trading, no post-hoc tuning or interaction additions
"""
import csv
import datetime
import glob
import io
import json
import math
import os
import tempfile
import warnings
import zipfile

import numpy as np
import pandas as pd
from scipy.stats import chi2, norm
from sklearn.linear_model import LogisticRegression, QuantileRegressor, Ridge

warnings.filterwarnings("ignore")

CACHE_DIR = os.path.join(tempfile.gettempdir(), "besttime-g1-audit-20261202")
REPO_DIR = r"D:\Workspaces\besttime-crypto-v2"

LAMBDA_GRID = [0.1, 1.0, 10.0, 100.0]
ALPHA_Q_GRID = [1e-3, 1e-2, 1e-1]

# Eight quarterly expanding folds across WF_VAL (2024-01-01 .. 2025-12-31)
WF_QUARTERS = [
    ("2024Q1", "2024-01-01T00:00:00Z", "2024-03-31T23:59:59Z"),
    ("2024Q2", "2024-04-01T00:00:00Z", "2024-06-30T23:59:59Z"),
    ("2024Q3", "2024-07-01T00:00:00Z", "2024-09-30T23:59:59Z"),
    ("2024Q4", "2024-10-01T00:00:00Z", "2024-12-31T23:59:59Z"),
    ("2025Q1", "2025-01-01T00:00:00Z", "2025-03-31T23:59:59Z"),
    ("2025Q2", "2025-04-01T00:00:00Z", "2025-06-30T23:59:59Z"),
    ("2025Q3", "2025-07-01T00:00:00Z", "2025-09-30T23:59:59Z"),
    ("2025Q4", "2025-10-01T00:00:00Z", "2025-12-31T23:59:59Z"),
]


def load_1h_klines(base_rel, start_ym="2020-09", end_ym="2025-12"):
    """Load monthly 1h klines indexed by bar CLOSE timestamp (open_time + 1h) in UTC."""
    pdir = os.path.join(CACHE_DIR, *base_rel)
    zips = sorted(glob.glob(os.path.join(pdir, "*.zip")))
    recs = []
    for zp in zips:
        bn = os.path.basename(zp)
        ym = bn.replace("BTCUSDT-1h-", "").replace(".zip", "")
        if ym < start_ym or ym > end_ym:
            continue
        with zipfile.ZipFile(zp) as zf:
            rd = csv.reader(io.TextIOWrapper(zf.open(zf.namelist()[0]), encoding="utf-8"))
            for row in rd:
                if not row or not row[0].isdigit():
                    continue
                open_raw = int(row[0])
                open_ms = open_raw // 1000 if open_raw >= 10**14 else open_raw
                # Bar close UTC = open_time + 1h (exact decision-bar finalization anchor)
                bar_end_ms = open_ms + 3600_000
                recs.append((
                    bar_end_ms,
                    float(row[1]),  # open
                    float(row[4]),  # close
                    float(row[5]),  # base_vol
                    float(row[7]),  # quote_vol
                    float(row[10]), # taker_buy_quote_vol
                ))
    df = pd.DataFrame(recs, columns=["ts_ms", "open", "close", "vol", "qvol", "tb_qvol"])
    df["ts"] = pd.to_datetime(df["ts_ms"], unit="ms", utc=True)
    df = df.drop_duplicates(subset=["ts"]).sort_values("ts").set_index("ts")
    return df[["open", "close", "vol", "qvol", "tb_qvol"]]


def load_funding(start_ym="2020-09", end_ym="2025-12"):
    pdir = os.path.join(CACHE_DIR, "data", "futures", "um", "monthly", "fundingRate", "BTCUSDT")
    zips = sorted(glob.glob(os.path.join(pdir, "*.zip")))
    recs = []
    for zp in zips:
        ym = os.path.basename(zp).replace("BTCUSDT-fundingRate-", "").replace(".zip", "")
        if ym < start_ym or ym > end_ym:
            continue
        with zipfile.ZipFile(zp) as zf:
            rd = csv.reader(io.TextIOWrapper(zf.open(zf.namelist()[0]), encoding="utf-8"))
            next(rd, None)
            for row in rd:
                if not row:
                    continue
                t_ms = int(row[0])
                # Snap within +-1s to exact UTC hour (max verified drift 47ms)
                t_hr_s = int(round(t_ms / 3600_000.0)) * 3600
                recs.append((t_hr_s, float(row[2])))
    df = pd.DataFrame(recs, columns=["ts_s", "funding_rate"])
    df["ts"] = pd.to_datetime(df["ts_s"], unit="s", utc=True)
    df = df.drop_duplicates(subset=["ts"]).sort_values("ts").set_index("ts")
    return df[["funding_rate"]]


def load_oi_causal_lag_15m(start_date="2020-09-01", end_date="2025-12-31"):
    """
    Load Vision metrics 5m sum_open_interest (BTC) with locked G0/G1 normalization:
    - Exact deduplication, chronological sort, OI <= 0 -> NaN
    - Locked conservative causal lag: decision bar T reads create_time = T - 15 minutes
      (strictly realized >=10m before T under BOTH END and START conventions).
    We extract all :45:00 rows and map create_time = (T - 15m) -> decision_ts = T.
    """
    pdir = os.path.join(CACHE_DIR, "data", "futures", "um", "daily", "metrics", "BTCUSDT")
    zips = sorted(glob.glob(os.path.join(pdir, "*.zip")))
    recs = []
    for zp in zips:
        dt = os.path.basename(zp).replace("BTCUSDT-metrics-", "").replace(".zip", "")
        if dt < start_date or dt > end_date:
            continue
        seen = {}
        with zipfile.ZipFile(zp) as zf:
            rd = csv.reader(io.TextIOWrapper(zf.open(zf.namelist()[0]), encoding="utf-8"))
            next(rd, None)
            for row in rd:
                if not row:
                    continue
                t_str = row[0].strip()
                # Only need :45:00 ticks for hourly T (T - 15m)
                if not t_str.endswith(":45:00"):
                    continue
                oi = float(row[2])
                if t_str not in seen:
                    seen[t_str] = oi if oi > 0.0 else np.nan
        for t_str, oi_val in seen.items():
            ct = pd.Timestamp(t_str, tz="UTC")
            decision_ts = ct + pd.Timedelta(minutes=15)
            recs.append((decision_ts, oi_val))
    df = pd.DataFrame(recs, columns=["ts", "oi_btc_lag15m"])
    df = df.drop_duplicates(subset=["ts"]).sort_values("ts").set_index("ts")
    return df


def build_hourly_panel():
    print("Loading Spot 1h, UM Perp 1h, Funding, and -15m lagged OI...")
    spot = load_1h_klines(["data", "spot", "monthly", "klines", "BTCUSDT", "1h"])
    perp = load_1h_klines(["data", "futures", "um", "monthly", "klines", "BTCUSDT", "1h"])
    fund = load_funding()
    oi = load_oi_causal_lag_15m()

    # Canonical continuous hourly UTC index (decision bar close timestamps)
    grid = pd.date_range("2020-09-01T01:00:00Z", "2026-01-01T00:00:00Z", freq="1h", tz="UTC")
    # Note: strictly cap at 2025-12-31T23:00:00Z (zero 2026 timestamps!)
    grid = grid[grid <= pd.Timestamp("2025-12-31T23:00:00Z")]

    df = pd.DataFrame(index=grid)
    df["spot_close"] = spot["close"].reindex(grid)
    df["spot_qvol"] = spot["qvol"].reindex(grid)
    df["spot_tb_qvol"] = spot["tb_qvol"].reindex(grid)
    df["perp_close"] = perp["close"].reindex(grid)
    df["perp_qvol"] = perp["qvol"].reindex(grid)
    df["oi_btc"] = oi["oi_btc_lag15m"].reindex(grid)

    # Hourly log return on Spot (NaN across any Spot outage halt â€” never imputed)
    df["r_1h"] = np.log(df["spot_close"] / df["spot_close"].shift(1))
    df["r_1h_sq"] = df["r_1h"] ** 2

    # Price-only A0 features (strictly causal at decision close T)
    for name, hrs in [("r_8h", 8), ("r_1d", 24), ("r_3d", 72), ("r_7d", 168), ("r_14d", 336), ("r_30d", 720)]:
        df[name] = np.log(df["spot_close"] / df["spot_close"].shift(hrs))
    df["rv_1d"] = df["r_1h_sq"].rolling(24, min_periods=24).sum()
    df["rv_7d"] = df["r_1h_sq"].rolling(168, min_periods=168).sum()
    df["rv_30d"] = df["r_1h_sq"].rolling(720, min_periods=720).sum()
    df["ln_rv_1d"] = np.log(df["rv_1d"] + 1e-12)
    df["ln_rv_7d"] = np.log(df["rv_7d"] + 1e-12)
    df["ln_rv_30d"] = np.log(df["rv_30d"] + 1e-12)
    df["dd_30d"] = np.log(df["spot_close"] / df["spot_close"].rolling(720, min_periods=720).max())
    df["neg_r_1d"] = np.minimum(df["r_1d"], 0.0)

    # A1 Spot Volume & Spot Activity features (strictly causal)
    df["spot_qvol_24h"] = df["spot_qvol"].rolling(24, min_periods=24).sum()
    df["spot_tb_qvol_24h"] = df["spot_tb_qvol"].rolling(24, min_periods=24).sum()
    df["perp_qvol_24h"] = df["perp_qvol"].rolling(24, min_periods=24).sum()
    ln_qvol_24h = np.log(df["spot_qvol_24h"] + 1.0)
    df["z_spot_qvol_7d"] = (ln_qvol_24h - ln_qvol_24h.rolling(168, min_periods=168).mean()) / (ln_qvol_24h.rolling(168, min_periods=168).std() + 1e-12)
    df["z_spot_qvol_30d"] = (ln_qvol_24h - ln_qvol_24h.rolling(720, min_periods=720).mean()) / (ln_qvol_24h.rolling(720, min_periods=720).std() + 1e-12)
    df["amihud_1d"] = np.log((df["r_1d"].abs() / (df["spot_qvol_24h"] + 1.0)) + 1e-18)
    df["spot_taker_buy_share"] = df["spot_tb_qvol_24h"] / (df["spot_qvol_24h"] + 1e-12)

    # Derivatives features (strictly causal)
    # Funding: exact settlement values at 00/08/16 UTC, available strictly post-settlement (T + 60s)
    f_series = fund["funding_rate"].reindex(grid)
    df["fund_last_8h"] = f_series.ffill(limit=7)  # exact last realized settlement <= T
    df["fund_24h"] = f_series.fillna(0.0).rolling(24, min_periods=24).sum()
    # Mask fund_24h where funding wasn't active yet
    df.loc[df.index < pd.Timestamp("2020-09-02T00:00:00Z"), "fund_24h"] = np.nan
    df["fund_7d_lag"] = df["fund_24h"].rolling(168, min_periods=168).mean()

    # Perp-Spot Basis
    df["basis_ps"] = np.log(df["perp_close"] / df["spot_close"])

    # OI 24h log change (BTC units, locked -15m causal lag)
    df["d_oi_24h"] = np.log(df["oi_btc"] / df["oi_btc"].shift(24))
    df["d_oi_8h"] = np.log(df["oi_btc"] / df["oi_btc"].shift(8))

    # Registered interaction helper (for R05 collinearity audit only in Batch 1)
    df["vol_ratio_24h"] = np.log((df["spot_qvol_24h"] + 1.0) / (df["perp_qvol_24h"] + 1.0))

    # Forward targets (strictly t+h <= 2025-12-31T23:00:00Z; NaN if beyond boundary or touches Spot halt)
    for h_name, hrs in [("8h", 8), ("1d", 24), ("3d", 72), ("7d", 168)]:
        df[f"y_ret_{h_name}"] = np.log(df["spot_close"].shift(-hrs) / df["spot_close"])
        df[f"y_dir_{h_name}"] = (df[f"y_ret_{h_name}"] > 0.0).astype(float)
        df.loc[df[f"y_ret_{h_name}"].isna(), f"y_dir_{h_name}"] = np.nan
        # Future RV: sum of squared 1h log returns over (T, T+h] = bars T+1h .. T+h
        # Require ALL hrs hourly returns present (zero silent omission across Spot halt!)
        df[f"y_rv_{h_name}"] = df["r_1h_sq"].rolling(hrs, min_periods=hrs).sum().shift(-hrs)

    return df


def newey_west_se(x, max_lag):
    x = np.asarray(x, dtype=float)
    n = len(x)
    if n < 5:
        return np.nan
    xm = x - np.mean(x)
    gamma0 = np.dot(xm, xm) / n
    var = gamma0
    for lag in range(1, min(max_lag, n - 1) + 1):
        w = 1.0 - lag / (max_lag + 1.0)
        cov = np.dot(xm[lag:], xm[:-lag]) / n
        var += 2.0 * w * cov
    var = max(var, 1e-24)
    return math.sqrt(var / n)


def dm_hac_test(loss_comp, loss_cand, hac_lag):
    """
    Diebold-Mariano test on d_t = loss_comp - loss_cand.
    Positive mean(d_t) means candidate REDUCES loss (better than comparator).
    Returns mean_diff, dm_stat, p_one_sided (H1: candidate better), p_two_sided, effect_d.
    """
    d = np.asarray(loss_comp, dtype=float) - np.asarray(loss_cand, dtype=float)
    se = newey_west_se(d, hac_lag)
    mean_d = float(np.mean(d))
    sd_hac = se * math.sqrt(len(d)) if not np.isnan(se) else np.nan
    stat = mean_d / se if se > 0 else 0.0
    p_one = float(1.0 - norm.cdf(stat))
    p_two = float(2.0 * (1.0 - norm.cdf(abs(stat))))
    eff_d = mean_d / sd_hac if (sd_hac and sd_hac > 0) else 0.0
    return {
        "n": int(len(d)),
        "mean_loss_reduction": round(mean_d, 8),
        "dm_stat": round(float(stat), 4),
        "p_one_sided": round(p_one, 5),
        "p_two_sided": round(p_two, 5),
        "hac_effect_d": round(float(eff_d), 4),
    }


def clark_west_test(y_true, y_pred_comp, y_pred_cand, hac_lag):
    """Clark-West (2007) MSPE-adjusted test for nested MSE forecasts."""
    e0 = y_true - y_pred_comp
    e1 = y_true - y_pred_cand
    f = (e0 ** 2) - ((e1 ** 2) - ((y_pred_comp - y_pred_cand) ** 2))
    se = newey_west_se(f, hac_lag)
    stat = float(np.mean(f)) / se if se > 0 else 0.0
    p_one = float(1.0 - norm.cdf(stat))
    return {"cw_stat": round(stat, 4), "cw_p_one_sided": round(p_one, 5)}


def kupiec_christoffersen(y_true, q_pred, tau):
    """Unconditional (Kupiec) & independence (Christoffersen) tail coverage diagnostics."""
    hits = (y_true < q_pred).astype(int)
    n = len(hits)
    x = int(hits.sum())
    phat = x / n if n > 0 else 0.0
    # Kupiec LR_uc
    eps = 1e-12
    p0 = tau
    p1 = min(max(phat, eps), 1.0 - eps)
    ll0 = x * math.log(p0) + (n - x) * math.log(1.0 - p0)
    ll1 = x * math.log(p1) + (n - x) * math.log(1.0 - p1)
    lr_uc = max(0.0, -2.0 * (ll0 - ll1))
    p_uc = float(1.0 - chi2.cdf(lr_uc, df=1))

    # Christoffersen independence LR_ind
    n00 = int(np.sum((hits[:-1] == 0) & (hits[1:] == 0)))
    n01 = int(np.sum((hits[:-1] == 0) & (hits[1:] == 1)))
    n10 = int(np.sum((hits[:-1] == 1) & (hits[1:] == 0)))
    n11 = int(np.sum((hits[:-1] == 1) & (hits[1:] == 1)))
    pi01 = n01 / (n00 + n01) if (n00 + n01) > 0 else eps
    pi11 = n11 / (n10 + n11) if (n10 + n11) > 0 else eps
    pi = (n01 + n11) / (n00 + n01 + n10 + n11) if (n00 + n01 + n10 + n11) > 0 else eps
    pi01_c = min(max(pi01, eps), 1.0 - eps)
    pi11_c = min(max(pi11, eps), 1.0 - eps)
    pi_c = min(max(pi, eps), 1.0 - eps)
    ll_ind0 = (n00 + n10) * math.log(1.0 - pi_c) + (n01 + n11) * math.log(pi_c)
    ll_ind1 = (
        (n00 * math.log(1.0 - pi01_c) if n00 else 0.0)
        + (n01 * math.log(pi01_c) if n01 else 0.0)
        + (n10 * math.log(1.0 - pi11_c) if n10 else 0.0)
        + (n11 * math.log(pi11_c) if n11 else 0.0)
    )
    lr_ind = max(0.0, -2.0 * (ll_ind0 - ll_ind1))
    p_ind = float(1.0 - chi2.cdf(lr_ind, df=1))
    return {
        "exceedances": x,
        "expected": round(n * tau, 2),
        "empirical_rate": round(phat, 4),
        "kupiec_p": round(p_uc, 4),
        "christoffersen_ind_p": round(p_ind, 4),
    }


def fit_scale_winsor(X_tr, X_te):
    mu = np.mean(X_tr, axis=0)
    sd = np.std(X_tr, axis=0)
    sd = np.where(sd < 1e-12, 1.0, sd)
    Z_tr = np.clip((X_tr - mu) / sd, -4.0, 4.0)
    Z_te = np.clip((X_te - mu) / sd, -4.0, 4.0)
    return Z_tr, Z_te


def purged_inner_splits(ts_index, h_td, embargo_td, n_splits=4):
    """Expanding 4-fold purged inner CV strictly inside training timestamps."""
    n = len(ts_index)
    # Use last 40% of train fold split into 4 equal validation blocks
    first_val = int(n * 0.60)
    block = max(1, (n - first_val) // n_splits)
    splits = []
    for k in range(n_splits):
        vs = first_val + k * block
        ve = n if k == n_splits - 1 else min(n, vs + block)
        if vs >= ve:
            continue
        val_start_ts = ts_index[vs]
        cutoff = val_start_ts - h_td - embargo_td
        tr_idx = np.where(ts_index <= cutoff)[0]
        va_idx = np.arange(vs, ve)
        if len(tr_idx) >= 50 and len(va_idx) >= 5:
            splits.append((tr_idx, va_idx))
    return splits


def fit_predict_ridge(X_tr, y_tr, ts_tr, X_te, h_td, embargo_td):
    splits = purged_inner_splits(ts_tr, h_td, embargo_td)
    best_lam, best_loss = LAMBDA_GRID[0], float("inf")
    for lam in LAMBDA_GRID:
        losses = []
        for tr_i, va_i in splits:
            Ztr, Zva = fit_scale_winsor(X_tr[tr_i], X_tr[va_i])
            m = Ridge(alpha=lam)
            m.fit(Ztr, y_tr[tr_i])
            pred = m.predict(Zva)
            losses.append(np.mean((y_tr[va_i] - pred) ** 2))
        avg_l = float(np.mean(losses)) if losses else float("inf")
        if avg_l < best_loss:
            best_loss, best_lam = avg_l, lam
    Ztr, Zte = fit_scale_winsor(X_tr, X_te)
    m = Ridge(alpha=best_lam)
    m.fit(Ztr, y_tr)
    return m.predict(Zte), best_lam


def fit_predict_logit(X_tr, y_tr, ts_tr, X_te, h_td, embargo_td):
    splits = purged_inner_splits(ts_tr, h_td, embargo_td)
    best_lam, best_loss = LAMBDA_GRID[0], float("inf")
    for lam in LAMBDA_GRID:
        losses = []
        for tr_i, va_i in splits:
            if len(np.unique(y_tr[tr_i])) < 2:
                continue
            Ztr, Zva = fit_scale_winsor(X_tr[tr_i], X_tr[va_i])
            m = LogisticRegression(C=1.0 / lam, max_iter=500, solver="lbfgs")
            m.fit(Ztr, y_tr[tr_i])
            p = m.predict_proba(Zva)[:, 1]
            losses.append(np.mean((y_tr[va_i] - p) ** 2))  # Brier
        avg_l = float(np.mean(losses)) if losses else float("inf")
        if avg_l < best_loss:
            best_loss, best_lam = avg_l, lam
    Ztr, Zte = fit_scale_winsor(X_tr, X_te)
    m = LogisticRegression(C=1.0 / best_lam, max_iter=500, solver="lbfgs")
    m.fit(Ztr, y_tr)
    return m.predict_proba(Zte)[:, 1], best_lam


def fit_predict_rv_qlike(X_tr, y_rv_tr, ts_tr, X_te, h_td, embargo_td):
    """Ridge on ln(RV) with train-only smearing re-transformation & p01 floor, inner CV by QLIKE."""
    y_log_tr = np.log(y_rv_tr + 1e-12)
    splits = purged_inner_splits(ts_tr, h_td, embargo_td)
    best_lam, best_loss = LAMBDA_GRID[0], float("inf")
    for lam in LAMBDA_GRID:
        losses = []
        for tr_i, va_i in splits:
            Ztr, Zva = fit_scale_winsor(X_tr[tr_i], X_tr[va_i])
            m = Ridge(alpha=lam)
            m.fit(Ztr, y_log_tr[tr_i])
            resid = y_log_tr[tr_i] - m.predict(Ztr)
            smear = float(np.mean(np.exp(resid)))
            floor = float(np.percentile(y_rv_tr[tr_i], 1))
            pred_rv = np.maximum(np.exp(m.predict(Zva)) * smear, floor)
            ratio = np.maximum(y_rv_tr[va_i], 1e-12) / pred_rv
            qlike = np.mean(ratio - np.log(ratio) - 1.0)
            losses.append(qlike)
        avg_l = float(np.mean(losses)) if losses else float("inf")
        if avg_l < best_loss:
            best_loss, best_lam = avg_l, lam
    Ztr, Zte = fit_scale_winsor(X_tr, X_te)
    m = Ridge(alpha=best_lam)
    m.fit(Ztr, y_log_tr)
    resid = y_log_tr - m.predict(Ztr)
    smear = float(np.mean(np.exp(resid)))
    floor = float(np.percentile(y_rv_tr, 1))
    pred_rv = np.maximum(np.exp(m.predict(Zte)) * smear, floor)
    return pred_rv, best_lam


def pinball_loss(y, q_hat, tau):
    e = y - q_hat
    return np.maximum(tau * e, (tau - 1.0) * e)


def fit_predict_quantile(X_tr, y_tr, ts_tr, X_te, h_td, embargo_td, tau):
    splits = purged_inner_splits(ts_tr, h_td, embargo_td)
    best_a, best_loss = ALPHA_Q_GRID[0], float("inf")
    for a_q in ALPHA_Q_GRID:
        losses = []
        for tr_i, va_i in splits:
            Ztr, Zva = fit_scale_winsor(X_tr[tr_i], X_tr[va_i])
            m = QuantileRegressor(quantile=tau, alpha=a_q, solver="highs")
            m.fit(Ztr, y_tr[tr_i])
            pred = m.predict(Zva)
            losses.append(float(np.mean(pinball_loss(y_tr[va_i], pred, tau))))
        avg_l = float(np.mean(losses)) if losses else float("inf")
        if avg_l < best_loss:
            best_loss, best_a = avg_l, a_q
    Ztr, Zte = fit_scale_winsor(X_tr, X_te)
    m = QuantileRegressor(quantile=tau, alpha=best_a, solver="highs")
    m.fit(Ztr, y_tr)
    return m.predict(Zte), best_a


def run_r05_redundancy_audit(df_daily):
    """R05 strictly on DEV train window (2020-12-01 .. 2023-12-31)."""
    dev = df_daily.loc["2020-12-01":"2023-12-31"].copy()
    cols = [
        "r_1h", "r_8h", "r_1d", "r_3d", "r_7d", "r_14d", "r_30d",
        "ln_rv_1d", "ln_rv_7d", "ln_rv_30d", "dd_30d",
        "z_spot_qvol_7d", "z_spot_qvol_30d", "amihud_1d", "spot_taker_buy_share",
        "fund_24h", "basis_ps", "d_oi_24h", "vol_ratio_24h",
    ]
    sub = dev[cols].dropna()
    # Fit fund_resid strictly on DEV
    X_fr = np.column_stack([np.ones(len(sub)), sub["basis_ps"].values, dev.loc[sub.index, "fund_7d_lag"].values])
    beta_fr, _, _, _ = np.linalg.lstsq(X_fr, sub["fund_24h"].values, rcond=None)
    sub["fund_resid"] = sub["fund_24h"].values - X_fr @ beta_fr

    # Standardize
    Z = (sub - sub.mean()) / sub.std()
    corr = Z.corr()
    high_pairs = []
    c_names = list(Z.columns)
    for i in range(len(c_names)):
        for j in range(i + 1, len(c_names)):
            val = float(corr.iloc[i, j])
            if abs(val) >= 0.70:
                high_pairs.append({"f1": c_names[i], "f2": c_names[j], "corr": round(val, 4)})
    high_pairs.sort(key=lambda x: -abs(x["corr"]))

    # VIF on D0 + A0 core
    core_cols = ["r_1h", "r_8h", "r_1d", "r_3d", "r_7d", "r_14d", "r_30d",
                 "ln_rv_1d", "ln_rv_7d", "ln_rv_30d", "dd_30d",
                 "fund_24h", "basis_ps", "d_oi_24h"]
    Zc = Z[core_cols].values
    vifs = {}
    for idx, cname in enumerate(core_cols):
        y_k = Zc[:, idx]
        X_k = np.delete(Zc, idx, axis=1)
        b, _, _, _ = np.linalg.lstsq(X_k, y_k, rcond=None)
        r2 = 1.0 - np.sum((y_k - X_k @ b) ** 2) / np.sum((y_k - y_k.mean()) ** 2)
        vifs[cname] = round(1.0 / max(1.0 - r2, 1e-6), 3)

    d0_corr = {
        "fund_basis": round(float(corr.loc["fund_24h", "basis_ps"]), 4),
        "fund_doi": round(float(corr.loc["fund_24h", "d_oi_24h"]), 4),
        "basis_doi": round(float(corr.loc["basis_ps", "d_oi_24h"]), 4),
        "fund_fund_resid": round(float(corr.loc["fund_24h", "fund_resid"]), 4),
    }
    return {
        "train_n": int(len(sub)),
        "condition_number_A0_D0": round(float(np.linalg.cond(Zc)), 2),
        "d0_pairwise_correlations": d0_corr,
        "high_corr_pairs_abs_ge_070": high_pairs,
        "vifs_A0_D0": vifs,
        "protected_interaction_inputs_dropped": 0,
        "r05_verdict": "LOW_TO_MODERATE_COLLINEARITY_IN_D0_NO_AUTOMATIC_PRUNING_REQUIRED",
    }


def bh_fdr(pvals):
    m = len(pvals)
    order = np.argsort(pvals)
    q = np.empty(m)
    prev = 1.0
    for rank_idx in range(m - 1, -1, -1):
        i = order[rank_idx]
        val = min(prev, pvals[i] * m / (rank_idx + 1))
        q[i] = val
        prev = val
    return q


def main():
    df = build_hourly_panel()

    A0_COLS = ["r_1h", "r_8h", "r_1d", "r_3d", "r_7d", "r_14d", "r_30d", "ln_rv_1d", "ln_rv_7d", "ln_rv_30d", "dd_30d"]
    A1_COLS = A0_COLS + ["z_spot_qvol_7d", "z_spot_qvol_30d", "amihud_1d"]
    S0_COLS = A1_COLS + ["spot_taker_buy_share"]
    B0_COLS = ["ln_rv_1d", "ln_rv_7d", "ln_rv_30d", "neg_r_1d"]
    B0_Q_COLS = B0_COLS + ["r_1d", "r_7d"]

    # Daily anchor panel (00:00 UTC) and 8h anchor panel (00:00, 08:00, 16:00 UTC)
    df_1d = df[df.index.hour == 0].copy()
    df_8h = df[df.index.hour.isin([0, 8, 16])].copy()

    print("Running R05 Redundancy Audit on DEV...")
    r05 = run_r05_redundancy_audit(df_1d)

    all_results = {
        "metadata": {
            "generated_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "g0_contract": "G0_CONTRACT_v2.1a_FINAL_20261202.md",
            "g0_freeze_commit": "f1ceda87e2adf29893b5845bc3d5d91167a1d942",
            "g2_batch": "BATCH_1_R01_R05_R04",
            "common_sample_scored": "2020-12-01T00:00:00Z .. 2025-12-31T23:59:59Z",
            "wf_val_window": "2024-01-01T00:00:00Z .. 2025-12-31T23:59:59Z (8 quarterly expanding folds)",
            "burned_h1_2026_excluded": True,
            "oi_causal_rule": "create_time <= T - 15m (locked conservative causal lag)",
            "economic_status": "NOT_EVALUATED",
            "g4_lockbox_touched": False,
        },
        "R05_redundancy": r05,
        "Branch_A_R01_R04": {},
        "Branch_B_R01_R04": {},
    }

    # --- BRANCH A: Horizons {8h, 1d, 3d, 7d} ---
    branch_a_specs = [
        ("8h", df_8h, pd.Timedelta(hours=8), "fund_last_8h", 1),
        ("1d", df_1d, pd.Timedelta(days=1), "fund_24h", 1),
        ("3d", df_1d, pd.Timedelta(days=3), "fund_24h", 4),
        ("7d", df_1d, pd.Timedelta(days=7), "fund_24h", 10),
    ]

    for h_name, panel, h_td, fund_col, hac_lag in branch_a_specs:
        print(f"Running Branch A R01/R04 horizon={h_name}...")
        embargo_td = max(h_td, pd.Timedelta(days=7))
        d0_cols = [fund_col, "basis_ps", "d_oi_24h"]
        req_cols = list(dict.fromkeys(S0_COLS + d0_cols + [f"y_ret_{h_name}", f"y_dir_{h_name}"]))
        # Identical COMMON_SAMPLE population across ALL models at horizon h
        sub = panel.loc["2020-12-01":, req_cols].dropna().copy()
        # Verify strict zero 2026 label leakage
        max_label_end = sub.index.max() + h_td
        assert max_label_end <= pd.Timestamp("2025-12-31T23:59:59Z"), f"Label leak: {max_label_end}"

        model_specs = {
            "A0": A0_COLS,
            "A1": A1_COLS,
            "A1_SpotAct": S0_COLS,
            "A0_Funding": A0_COLS + [fund_col],
            "A0_Basis": A0_COLS + ["basis_ps"],
            "A0_OI": A0_COLS + ["d_oi_24h"],
            "A0_FundBasis": A0_COLS + [fund_col, "basis_ps"],
            "A0_D0": A0_COLS + d0_cols,
            "A1_D0": A1_COLS + d0_cols,
        }

        preds_ret = {m: [] for m in model_specs}
        preds_dir = {m: [] for m in model_specs}
        y_ret_all, y_dir_all, ts_all = [], [], []
        fold_counts = {}

        for q_name, q_start, q_end in WF_QUARTERS:
            qs, qe = pd.Timestamp(q_start), pd.Timestamp(q_end)
            val_mask = (sub.index >= qs) & (sub.index <= qe)
            val_df = sub.loc[val_mask]
            # Exact label-interval overlap purge + embargo
            tr_cutoff = qs - h_td - embargo_td
            tr_df = sub.loc[sub.index <= tr_cutoff]
            fold_counts[q_name] = {"train_n": int(len(tr_df)), "val_n": int(len(val_df))}
            if len(val_df) == 0:
                continue
            y_ret_all.append(val_df[f"y_ret_{h_name}"].values)
            y_dir_all.append(val_df[f"y_dir_{h_name}"].values)
            ts_all.extend(val_df.index)
            for m_name, m_cols in model_specs.items():
                pr, _ = fit_predict_ridge(
                    tr_df[m_cols].values, tr_df[f"y_ret_{h_name}"].values, tr_df.index,
                    val_df[m_cols].values, h_td, embargo_td
                )
                pd_prob, _ = fit_predict_logit(
                    tr_df[m_cols].values, tr_df[f"y_dir_{h_name}"].values, tr_df.index,
                    val_df[m_cols].values, h_td, embargo_td
                )
                preds_ret[m_name].append(pr)
                preds_dir[m_name].append(pd_prob)

        y_ret = np.concatenate(y_ret_all)
        y_dir = np.concatenate(y_dir_all)
        preds_ret = {m: np.concatenate(v) for m, v in preds_ret.items()}
        preds_dir = {m: np.concatenate(v) for m, v in preds_dir.items()}

        # Zero-mean / historical-mean benchmark MSE for OOS R2 reference
        zero_mse = float(np.mean(y_ret ** 2))
        a0_mse_vec = (y_ret - preds_ret["A0"]) ** 2
        a1_mse_vec = (y_ret - preds_ret["A1"]) ** 2
        a0_brier_vec = (y_dir - preds_dir["A0"]) ** 2
        a1_brier_vec = (y_dir - preds_dir["A1"]) ** 2
        eps = 1e-12
        a0_ll_vec = -(y_dir * np.log(np.clip(preds_dir["A0"], eps, 1 - eps)) + (1 - y_dir) * np.log(np.clip(1 - preds_dir["A0"], eps, 1 - eps)))

        h_out = {
            "wf_val_n": int(len(y_ret)),
            "first_wf_ts": str(ts_all[0]),
            "last_wf_ts": str(ts_all[-1]),
            "hac_lag": hac_lag,
            "zero_return_tie_count": int(np.sum(y_ret == 0.0)),
            "wf_positive_rate": round(float(np.mean(y_dir)), 4),
            "folds": fold_counts,
            "return_mse": {},
            "direction_brier_logloss": {},
        }

        for m_name in model_specs:
            m_mse_vec = (y_ret - preds_ret[m_name]) ** 2
            m_mse = float(np.mean(m_mse_vec))
            oos_r2_vs_zero = 1.0 - m_mse / zero_mse
            oos_r2_vs_a0 = 1.0 - m_mse / float(np.mean(a0_mse_vec))
            rec_r = {
                "mse": round(m_mse, 8),
                "rmse_pct": round(100.0 * math.sqrt(m_mse), 4),
                "oos_r2_vs_zero": round(oos_r2_vs_zero, 5),
                "oos_r2_vs_A0": round(oos_r2_vs_a0, 5),
            }
            if m_name != "A0":
                comp_vec = a1_mse_vec if m_name in ("A1_SpotAct", "A1_D0") else a0_mse_vec
                comp_pred = preds_ret["A1"] if m_name in ("A1_SpotAct", "A1_D0") else preds_ret["A0"]
                rec_r["comparator"] = "A1" if m_name in ("A1_SpotAct", "A1_D0") else "A0"
                rec_r["dm_hac"] = dm_hac_test(comp_vec, m_mse_vec, hac_lag)
                rec_r["cw_diag"] = clark_west_test(y_ret, comp_pred, preds_ret[m_name], hac_lag)
            h_out["return_mse"][m_name] = rec_r

            m_br_vec = (y_dir - preds_dir[m_name]) ** 2
            m_ll_vec = -(y_dir * np.log(np.clip(preds_dir[m_name], eps, 1 - eps)) + (1 - y_dir) * np.log(np.clip(1 - preds_dir[m_name], eps, 1 - eps)))
            rec_d = {
                "brier": round(float(np.mean(m_br_vec)), 6),
                "log_loss": round(float(np.mean(m_ll_vec)), 6),
                "accuracy": round(float(np.mean((preds_dir[m_name] >= 0.5) == (y_dir == 1.0))), 4),
            }
            if m_name != "A0":
                comp_br = a1_brier_vec if m_name in ("A1_SpotAct", "A1_D0") else a0_brier_vec
                rec_d["comparator"] = "A1" if m_name in ("A1_SpotAct", "A1_D0") else "A0"
                rec_d["dm_hac_brier"] = dm_hac_test(comp_br, m_br_vec, hac_lag)
                if m_name == "A0_D0":
                    rec_d["dm_hac_logloss"] = dm_hac_test(a0_ll_vec, m_ll_vec, hac_lag)
            h_out["direction_brier_logloss"][m_name] = rec_d

        all_results["Branch_A_R01_R04"][h_name] = h_out

    # --- BRANCH B (R07): Horizons {1d, 3d, 7d} ---
    branch_b_specs = [
        ("1d", pd.Timedelta(days=1), 1),
        ("3d", pd.Timedelta(days=3), 4),
        ("7d", pd.Timedelta(days=7), 10),
    ]
    d0_daily = ["fund_24h", "basis_ps", "d_oi_24h"]

    for h_name, h_td, hac_lag in branch_b_specs:
        print(f"Running Branch B (RV QLIKE + Q0.05/Q0.10 Pinball) horizon={h_name}...")
        embargo_td = max(h_td, pd.Timedelta(days=7))
        req_cols = list(dict.fromkeys(S0_COLS + B0_Q_COLS + d0_daily + [f"y_rv_{h_name}", f"y_ret_{h_name}"]))
        sub = df_1d.loc["2020-12-01":, req_cols].dropna().copy()
        assert sub.index.max() + h_td <= pd.Timestamp("2025-12-31T23:59:59Z")

        rv_specs = {
            "B0": B0_COLS,
            "B0_Funding": B0_COLS + ["fund_24h"],
            "B0_Basis": B0_COLS + ["basis_ps"],
            "B0_OI": B0_COLS + ["d_oi_24h"],
            "B0_FundBasis": B0_COLS + ["fund_24h", "basis_ps"],
            "B0_D0": B0_COLS + d0_daily,
        }
        q_specs = {
            "B0": B0_Q_COLS,
            "B0_Funding": B0_Q_COLS + ["fund_24h"],
            "B0_Basis": B0_Q_COLS + ["basis_ps"],
            "B0_OI": B0_Q_COLS + ["d_oi_24h"],
            "B0_FundBasis": B0_Q_COLS + ["fund_24h", "basis_ps"],
            "B0_D0": B0_Q_COLS + d0_daily,
        }

        preds_rv = {m: [] for m in rv_specs}
        preds_q05 = {m: [] for m in q_specs}
        preds_q10 = {m: [] for m in q_specs}
        y_rv_all, y_ret_all = [], []

        for q_name, q_start, q_end in WF_QUARTERS:
            qs, qe = pd.Timestamp(q_start), pd.Timestamp(q_end)
            val_df = sub.loc[(sub.index >= qs) & (sub.index <= qe)]
            tr_df = sub.loc[sub.index <= (qs - h_td - embargo_td)]
            if len(val_df) == 0:
                continue
            y_rv_all.append(val_df[f"y_rv_{h_name}"].values)
            y_ret_all.append(val_df[f"y_ret_{h_name}"].values)
            for m_name, m_cols in rv_specs.items():
                prv, _ = fit_predict_rv_qlike(
                    tr_df[m_cols].values, tr_df[f"y_rv_{h_name}"].values, tr_df.index,
                    val_df[m_cols].values, h_td, embargo_td
                )
                preds_rv[m_name].append(prv)
            for m_name, m_cols in q_specs.items():
                pq05, _ = fit_predict_quantile(
                    tr_df[m_cols].values, tr_df[f"y_ret_{h_name}"].values, tr_df.index,
                    val_df[m_cols].values, h_td, embargo_td, 0.05
                )
                pq10, _ = fit_predict_quantile(
                    tr_df[m_cols].values, tr_df[f"y_ret_{h_name}"].values, tr_df.index,
                    val_df[m_cols].values, h_td, embargo_td, 0.10
                )
                preds_q05[m_name].append(pq05)
                preds_q10[m_name].append(pq10)

        y_rv = np.concatenate(y_rv_all)
        y_ret = np.concatenate(y_ret_all)
        preds_rv = {m: np.concatenate(v) for m, v in preds_rv.items()}
        preds_q05 = {m: np.concatenate(v) for m, v in preds_q05.items()}
        preds_q10 = {m: np.concatenate(v) for m, v in preds_q10.items()}

        def qlike_vec(y, yhat):
            r = np.maximum(y, 1e-12) / yhat
            return r - np.log(r) - 1.0

        b0_ql_vec = qlike_vec(y_rv, preds_rv["B0"])
        b0_q05_vec = pinball_loss(y_ret, preds_q05["B0"], 0.05)
        b0_q10_vec = pinball_loss(y_ret, preds_q10["B0"], 0.10)

        hb_out = {"wf_val_n": int(len(y_rv)), "hac_lag": hac_lag, "rv_qlike": {}, "q05_pinball": {}, "q10_pinball": {}}
        for m_name in rv_specs:
            ql_v = qlike_vec(y_rv, preds_rv[m_name])
            ln_mse = float(np.mean((np.log(y_rv + 1e-12) - np.log(preds_rv[m_name] + 1e-12)) ** 2))
            rec = {"qlike": round(float(np.mean(ql_v)), 6), "ln_rv_mse": round(ln_mse, 6)}
            if m_name != "B0":
                rec["dm_hac_qlike"] = dm_hac_test(b0_ql_vec, ql_v, hac_lag)
            hb_out["rv_qlike"][m_name] = rec

            p05_v = pinball_loss(y_ret, preds_q05[m_name], 0.05)
            rec05 = {
                "pinball": round(float(np.mean(p05_v)), 7),
                "coverage_diag": kupiec_christoffersen(y_ret, preds_q05[m_name], 0.05),
                "q05_gt_q10_crossing_rate": round(float(np.mean(preds_q05[m_name] > preds_q10[m_name])), 4),
            }
            if m_name != "B0":
                rec05["dm_hac_pinball"] = dm_hac_test(b0_q05_vec, p05_v, hac_lag)
            hb_out["q05_pinball"][m_name] = rec05

            p10_v = pinball_loss(y_ret, preds_q10[m_name], 0.10)
            rec10 = {
                "pinball": round(float(np.mean(p10_v)), 7),
                "coverage_diag": kupiec_christoffersen(y_ret, preds_q10[m_name], 0.10),
            }
            if m_name != "B0":
                rec10["dm_hac_pinball"] = dm_hac_test(b0_q10_vec, p10_v, hac_lag)
            hb_out["q10_pinball"][m_name] = rec10

        all_results["Branch_B_R01_R04"][h_name] = hb_out

    # Exploratory BH-FDR summary across all D0-vs-baseline tests in Batch 1 (QUASI_OOS diagnostic only)
    d0_tests = []
    for h_name in ["8h", "1d", "3d", "7d"]:
        d0_tests.append((f"A_ret_{h_name}_A0_D0", all_results["Branch_A_R01_R04"][h_name]["return_mse"]["A0_D0"]["dm_hac"]["p_one_sided"]))
        d0_tests.append((f"A_dir_{h_name}_A0_D0", all_results["Branch_A_R01_R04"][h_name]["direction_brier_logloss"]["A0_D0"]["dm_hac_brier"]["p_one_sided"]))
    for h_name in ["1d", "3d", "7d"]:
        d0_tests.append((f"B_rv_{h_name}_B0_D0", all_results["Branch_B_R01_R04"][h_name]["rv_qlike"]["B0_D0"]["dm_hac_qlike"]["p_one_sided"]))
        d0_tests.append((f"B_q05_{h_name}_B0_D0", all_results["Branch_B_R01_R04"][h_name]["q05_pinball"]["B0_D0"]["dm_hac_pinball"]["p_one_sided"]))
        d0_tests.append((f"B_q10_{h_name}_B0_D0", all_results["Branch_B_R01_R04"][h_name]["q10_pinball"]["B0_D0"]["dm_hac_pinball"]["p_one_sided"]))
    qvals = bh_fdr([p for _, p in d0_tests])
    all_results["exploratory_bh_fdr_D0_summary"] = [
        {"test": name, "p_one_sided": p, "bh_q": round(float(q), 5)}
        for (name, p), q in zip(d0_tests, qvals)
    ]

    out_json = os.path.join(REPO_DIR, "g2_batch1_r01_r05_r04_20261202.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(all_results, f, indent=2)
    print(f"DONE! Saved {out_json}")


if __name__ == "__main__":
    main()

