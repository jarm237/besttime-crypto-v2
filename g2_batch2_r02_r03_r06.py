"""
G2 Batch 2 Execution: R02 (I1-I6), R03 (Causal 2-State Regime), R06 (Fixed 0.5/0.5 Late Fusion)
Authoritative Contract: G0_CONTRACT_v2.1a_FINAL_20261202.md (Freeze commit f1ceda87e2adf29893b5845bc3d5d91167a1d942)
- Reuses exact data loader, panel, folds, purging/embargo, scalers, estimators & tests from g2_batch1_r01_r05_r04.py
- Strictly QUASI_OOS WF_VAL (2024-01-01 .. 2025-12-31, zero burned H1-2026 labels)
- No post-hoc interactions/horizons/features, no architectural search, no G4/LIVE access
"""
import datetime
import hashlib
import json
import math
import os
import warnings

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression, Ridge

import g2_batch1_r01_r05_r04 as b1

warnings.filterwarnings("ignore")

REPO_DIR = b1.REPO_DIR
CONTRACT_PATH = os.path.join(REPO_DIR, "G0_CONTRACT_v2.1a_FINAL_20261202.md")
EXPECTED_CONTRACT_SHA256 = "bf131c0c07966120ab3fa6b92dbe5647f15797df7b9bbfda2bd4624ca32079bf"

A0_COLS = ["r_1h", "r_8h", "r_1d", "r_3d", "r_7d", "r_14d", "r_30d", "ln_rv_1d", "ln_rv_7d", "ln_rv_30d", "dd_30d"]
B0_COLS = ["ln_rv_1d", "ln_rv_7d", "ln_rv_30d", "neg_r_1d"]
D0_COLS = ["fund_24h", "basis_ps", "d_oi_24h"]


def verify_frozen_contract():
    got = hashlib.sha256(open(CONTRACT_PATH, "rb").read()).hexdigest()
    assert got == EXPECTED_CONTRACT_SHA256, f"Contract hash mismatch: {got} != {EXPECTED_CONTRACT_SHA256}"
    return got


def fit_fund_resid_infold(tr_df, te_df):
    """Fit fund_resid = fund_24h - OLS(1, basis_ps, fund_7d_lag) strictly on tr_df."""
    X_tr = np.column_stack([np.ones(len(tr_df)), tr_df["basis_ps"].values, tr_df["fund_7d_lag"].values])
    y_tr = tr_df["fund_24h"].values
    beta, _, _, _ = np.linalg.lstsq(X_tr, y_tr, rcond=None)
    res_tr = y_tr - X_tr @ beta
    X_te = np.column_stack([np.ones(len(te_df)), te_df["basis_ps"].values, te_df["fund_7d_lag"].values])
    res_te = te_df["fund_24h"].values - X_te @ beta
    return res_tr, res_te


def build_fold_design(tr_df, te_df, base_cols, add_fund_resid=False, inter_pair=None):
    """
    Build strictly in-fold standardized & winsorized (+-4 sigma) design matrices.
    If add_fund_resid=True, fits fund_resid strictly on tr_df and appends it before scaling.
    If inter_pair=(colA, colB), computes z_tr(colA)*z_tr(colB) from train-fold z-scores,
    then standardizes & winsorizes the interaction column using train-fold stats only.
    """
    tr_dict = {c: tr_df[c].values.astype(float) for c in base_cols}
    te_dict = {c: te_df[c].values.astype(float) for c in base_cols}
    col_order = list(base_cols)

    if add_fund_resid:
        fr_tr, fr_te = fit_fund_resid_infold(tr_df, te_df)
        tr_dict["fund_resid"] = fr_tr
        te_dict["fund_resid"] = fr_te
        col_order.append("fund_resid")

    X_tr = np.column_stack([tr_dict[c] for c in col_order])
    X_te = np.column_stack([te_dict[c] for c in col_order])
    Z_tr, Z_te = b1.fit_scale_winsor(X_tr, X_te)

    if inter_pair is not None:
        c1, c2 = inter_pair
        i1, i2 = col_order.index(c1), col_order.index(c2)
        prod_tr = (Z_tr[:, i1] * Z_tr[:, i2]).reshape(-1, 1)
        prod_te = (Z_te[:, i1] * Z_te[:, i2]).reshape(-1, 1)
        zp_tr, zp_te = b1.fit_scale_winsor(prod_tr, prod_te)
        Z_tr = np.hstack([Z_tr, zp_tr])
        Z_te = np.hstack([Z_te, zp_te])
        col_order.append(f"{c1}_x_{c2}")

    return Z_tr, Z_te, col_order


def fit_predict_ridge_dynamic(tr_df, te_df, base_cols, y_col, h_td, embargo_td, add_fund_resid=False, inter_pair=None):
    """Ridge with strictly in-fold dynamic transforms (fund_resid + z-product) inside every inner CV split."""
    splits = b1.purged_inner_splits(tr_df.index, h_td, embargo_td)
    y_tr = tr_df[y_col].values.astype(float)
    best_lam, best_loss = b1.LAMBDA_GRID[0], float("inf")
    for lam in b1.LAMBDA_GRID:
        losses = []
        for tr_i, va_i in splits:
            Ztr, Zva, _ = build_fold_design(tr_df.iloc[tr_i], tr_df.iloc[va_i], base_cols, add_fund_resid, inter_pair)
            m = Ridge(alpha=lam)
            m.fit(Ztr, y_tr[tr_i])
            pred = m.predict(Zva)
            losses.append(float(np.mean((y_tr[va_i] - pred) ** 2)))
        avg_l = float(np.mean(losses)) if losses else float("inf")
        if avg_l < best_loss:
            best_loss, best_lam = avg_l, lam
    Ztr, Zte, col_order = build_fold_design(tr_df, te_df, base_cols, add_fund_resid, inter_pair)
    m = Ridge(alpha=best_lam)
    m.fit(Ztr, y_tr)
    inter_coef = float(m.coef_[-1]) if inter_pair is not None else None
    return m.predict(Zte), best_lam, inter_coef


def fit_predict_rv_qlike_dynamic(tr_df, te_df, base_cols, y_col, h_td, embargo_td, inter_pair=None):
    """HAR-RV Ridge on ln(RV) + train-only smearing & p01 floor, inner CV by QLIKE, with dynamic interaction."""
    splits = b1.purged_inner_splits(tr_df.index, h_td, embargo_td)
    y_rv_tr = tr_df[y_col].values.astype(float)
    y_log_tr = np.log(y_rv_tr + 1e-12)
    best_lam, best_loss = b1.LAMBDA_GRID[0], float("inf")
    for lam in b1.LAMBDA_GRID:
        losses = []
        for tr_i, va_i in splits:
            Ztr, Zva, _ = build_fold_design(tr_df.iloc[tr_i], tr_df.iloc[va_i], base_cols, False, inter_pair)
            m = Ridge(alpha=lam)
            m.fit(Ztr, y_log_tr[tr_i])
            resid = y_log_tr[tr_i] - m.predict(Ztr)
            smear = float(np.mean(np.exp(resid)))
            floor = float(np.percentile(y_rv_tr[tr_i], 1))
            pred_rv = np.maximum(np.exp(m.predict(Zva)) * smear, floor)
            ratio = np.maximum(y_rv_tr[va_i], 1e-12) / pred_rv
            losses.append(float(np.mean(ratio - np.log(ratio) - 1.0)))
        avg_l = float(np.mean(losses)) if losses else float("inf")
        if avg_l < best_loss:
            best_loss, best_lam = avg_l, lam
    Ztr, Zte, _ = build_fold_design(tr_df, te_df, base_cols, False, inter_pair)
    m = Ridge(alpha=best_lam)
    m.fit(Ztr, y_log_tr)
    resid = y_log_tr - m.predict(Ztr)
    smear = float(np.mean(np.exp(resid)))
    floor = float(np.percentile(y_rv_tr, 1))
    pred_rv = np.maximum(np.exp(m.predict(Zte)) * smear, floor)
    inter_coef = float(m.coef_[-1]) if inter_pair is not None else None
    return pred_rv, best_lam, inter_coef


def qlike_vec(y, yhat):
    r = np.maximum(y, 1e-12) / yhat
    return r - np.log(r) - 1.0


def run_r02_interactions(df_1d):
    """Execute exact 6 prespecified R02 interactions I1-I6 per frozen G0 §4 & Appendix A §A5."""
    # Identical COMMON_SAMPLE dropna mask matching Batch 1 + I5/I6 helpers
    S0_COLS = A0_COLS + ["z_spot_qvol_7d", "z_spot_qvol_30d", "amihud_1d", "spot_taker_buy_share"]
    helper_cols = ["fund_24h", "basis_ps", "d_oi_24h", "vol_ratio_24h", "fund_7d_lag", "neg_r_1d"]

    specs = [
        {
            "id": "I1",
            "name": "Funding x dOI",
            "g4_claim": None,
            "overlap_note": "Partially overlaps I6; not independent discovery",
            "horizon": "1d",
            "h_td": pd.Timedelta(days=1),
            "hac_lag": 1,
            "target_type": "return_mse",
            "y_col": "y_ret_1d",
            "base_cols": A0_COLS + ["fund_24h", "d_oi_24h"],
            "add_fund_resid": False,
            "inter_pair": ("fund_24h", "d_oi_24h"),
        },
        {
            "id": "I2",
            "name": "Perp-Spot Basis x dOI",
            "g4_claim": "C3",
            "overlap_note": "None (fixed as G4 Claim C3)",
            "horizon": "1d",
            "h_td": pd.Timedelta(days=1),
            "hac_lag": 1,
            "target_type": "return_mse",
            "y_col": "y_ret_1d",
            "base_cols": A0_COLS + ["basis_ps", "d_oi_24h"],
            "add_fund_resid": False,
            "inter_pair": ("basis_ps", "d_oi_24h"),
        },
        {
            "id": "I3",
            "name": "dOI x Prior Price Return",
            "g4_claim": None,
            "overlap_note": "None",
            "horizon": "1d",
            "h_td": pd.Timedelta(days=1),
            "hac_lag": 1,
            "target_type": "return_mse",
            "y_col": "y_ret_1d",
            "base_cols": A0_COLS + ["d_oi_24h"],
            "add_fund_resid": False,
            "inter_pair": ("d_oi_24h", "r_1d"),
        },
        {
            "id": "I4",
            "name": "Funding x Lagged RV",
            "g4_claim": None,
            "overlap_note": "None",
            "horizon": "3d",
            "h_td": pd.Timedelta(days=3),
            "hac_lag": 4,
            "target_type": "rv_qlike",
            "y_col": "y_rv_3d",
            "base_cols": B0_COLS + ["fund_24h"],
            "add_fund_resid": False,
            "inter_pair": ("fund_24h", "ln_rv_7d"),
        },
        {
            "id": "I5",
            "name": "Spot/Perp Vol Ratio x Basis",
            "g4_claim": None,
            "overlap_note": "None",
            "horizon": "3d",
            "h_td": pd.Timedelta(days=3),
            "hac_lag": 4,
            "target_type": "return_mse",
            "y_col": "y_ret_3d",
            "base_cols": A0_COLS + ["vol_ratio_24h", "basis_ps"],
            "add_fund_resid": False,
            "inter_pair": ("vol_ratio_24h", "basis_ps"),
        },
        {
            "id": "I6",
            "name": "Funding Residual x dOI",
            "g4_claim": None,
            "overlap_note": "Partially overlaps I1; not independent discovery",
            "horizon": "1d",
            "h_td": pd.Timedelta(days=1),
            "hac_lag": 1,
            "target_type": "return_mse",
            "y_col": "y_ret_1d",
            "base_cols": A0_COLS + ["d_oi_24h"],
            "add_fund_resid": True,
            "inter_pair": ("fund_resid", "d_oi_24h"),
        },
    ]

    results = {}
    for sp in specs:
        h_name = sp["horizon"]
        h_td = sp["h_td"]
        embargo_td = max(h_td, pd.Timedelta(days=7))
        req = list(dict.fromkeys(S0_COLS + helper_cols + [sp["y_col"], f"y_ret_{h_name}", f"y_rv_{h_name}"]))
        sub = df_1d.loc["2020-12-01":, req].dropna().copy()
        assert sub.index.max() + h_td <= pd.Timestamp("2025-12-31T23:59:59Z")

        y_all, pred_comp_all, pred_cand_all = [], [], []
        lams_comp, lams_cand, coefs_inter = [], [], []

        for q_name, q_start, q_end in b1.WF_QUARTERS:
            qs, qe = pd.Timestamp(q_start), pd.Timestamp(q_end)
            val_df = sub.loc[(sub.index >= qs) & (sub.index <= qe)]
            tr_df = sub.loc[sub.index <= (qs - h_td - embargo_td)]
            if len(val_df) == 0:
                continue
            y_all.append(val_df[sp["y_col"]].values)
            if sp["target_type"] == "return_mse":
                pc, lc, _ = fit_predict_ridge_dynamic(
                    tr_df, val_df, sp["base_cols"], sp["y_col"], h_td, embargo_td,
                    add_fund_resid=sp["add_fund_resid"], inter_pair=None
                )
                pi, li, ci = fit_predict_ridge_dynamic(
                    tr_df, val_df, sp["base_cols"], sp["y_col"], h_td, embargo_td,
                    add_fund_resid=sp["add_fund_resid"], inter_pair=sp["inter_pair"]
                )
            else:
                pc, lc, _ = fit_predict_rv_qlike_dynamic(
                    tr_df, val_df, sp["base_cols"], sp["y_col"], h_td, embargo_td, inter_pair=None
                )
                pi, li, ci = fit_predict_rv_qlike_dynamic(
                    tr_df, val_df, sp["base_cols"], sp["y_col"], h_td, embargo_td, inter_pair=sp["inter_pair"]
                )
            pred_comp_all.append(pc)
            pred_cand_all.append(pi)
            lams_comp.append(lc)
            lams_cand.append(li)
            coefs_inter.append(round(ci, 6))

        y_true = np.concatenate(y_all)
        p_comp = np.concatenate(pred_comp_all)
        p_cand = np.concatenate(pred_cand_all)

        if sp["target_type"] == "return_mse":
            l_comp = (y_true - p_comp) ** 2
            l_cand = (y_true - p_cand) ** 2
            m_comp, m_cand = float(np.mean(l_comp)), float(np.mean(l_cand))
            dm = b1.dm_hac_test(l_comp, l_cand, sp["hac_lag"])
            cw = b1.clark_west_test(y_true, p_comp, p_cand, sp["hac_lag"])
            rel_imp_pct = round(100.0 * (m_comp - m_cand) / m_comp, 4)
            results[sp["id"]] = {
                "name": sp["name"],
                "g4_claim": sp["g4_claim"],
                "overlap_note": sp["overlap_note"],
                "horizon": h_name,
                "target": sp["y_col"],
                "primary_metric": "MSE",
                "wf_val_n": int(len(y_true)),
                "hac_lag": sp["hac_lag"],
                "comparator_mse": round(m_comp, 8),
                "interaction_mse": round(m_cand, 8),
                "rel_mse_reduction_pct": rel_imp_pct,
                "dm_hac": dm,
                "cw_diag": cw,
                "fold_inter_coefs": coefs_inter,
                "mean_inter_coef": round(float(np.mean(coefs_inter)), 6),
                "fold_lambdas_comp": lams_comp,
                "fold_lambdas_cand": lams_cand,
            }
        else:
            l_comp = qlike_vec(y_true, p_comp)
            l_cand = qlike_vec(y_true, p_cand)
            m_comp, m_cand = float(np.mean(l_comp)), float(np.mean(l_cand))
            ln_mse_comp = float(np.mean((np.log(y_true + 1e-12) - np.log(p_comp + 1e-12)) ** 2))
            ln_mse_cand = float(np.mean((np.log(y_true + 1e-12) - np.log(p_cand + 1e-12)) ** 2))
            dm = b1.dm_hac_test(l_comp, l_cand, sp["hac_lag"])
            rel_imp_pct = round(100.0 * (m_comp - m_cand) / m_comp, 4)
            results[sp["id"]] = {
                "name": sp["name"],
                "g4_claim": sp["g4_claim"],
                "overlap_note": sp["overlap_note"],
                "horizon": h_name,
                "target": sp["y_col"],
                "primary_metric": "QLIKE",
                "wf_val_n": int(len(y_true)),
                "hac_lag": sp["hac_lag"],
                "comparator_qlike": round(m_comp, 6),
                "interaction_qlike": round(m_cand, 6),
                "rel_qlike_reduction_pct": rel_imp_pct,
                "comparator_ln_rv_mse": round(ln_mse_comp, 6),
                "interaction_ln_rv_mse": round(ln_mse_cand, 6),
                "dm_hac": dm,
                "fold_inter_coefs": coefs_inter,
                "mean_inter_coef": round(float(np.mean(coefs_inter)), 6),
                "fold_lambdas_comp": lams_comp,
                "fold_lambdas_cand": lams_cand,
            }
    return results


def count_episodes(state_bool, ts_index, min_sep_days=7):
    """
    Count contiguous runs of True in state_bool AND distinct episodes separated by >= min_sep_days.
    Two runs separated by fewer than min_sep_days calendar days are merged into a single episode.
    """
    runs = []
    in_run = False
    start_ts = None
    prev_ts = None
    for val, ts in zip(state_bool, ts_index):
        if val and not in_run:
            in_run = True
            start_ts = ts
            prev_ts = ts
        elif val and in_run:
            prev_ts = ts
        elif not val and in_run:
            runs.append((start_ts, prev_ts))
            in_run = False
    if in_run:
        runs.append((start_ts, prev_ts))

    # Merge runs separated by < min_sep_days
    merged = []
    for s_ts, e_ts in runs:
        if not merged:
            merged.append([s_ts, e_ts])
        else:
            gap_days = (s_ts - merged[-1][1]).total_seconds() / 86400.0
            if gap_days < min_sep_days:
                merged[-1][1] = e_ts
            else:
                merged.append([s_ts, e_ts])
    return len(runs), len(merged), [(str(a.date()), str(b.date())) for a, b in merged]


def hac_effective_n(series, hac_lag):
    """Effective sample size N_eff = N * (Var_iid / Var_HAC) capped at N."""
    x = np.asarray(series, dtype=float)
    n = len(x)
    if n < 5:
        return float(n)
    var_iid = float(np.var(x, ddof=0))
    se_hac = b1.newey_west_se(x, hac_lag)
    var_hac_unit = (se_hac ** 2) * n
    if var_hac_unit <= 0 or var_iid <= 0:
        return float(n)
    return round(min(float(n), float(n) * var_iid / var_hac_unit), 2)


def run_r03_causal_regime(df_1d):
    """
    R03: 2-state strictly causal volatility regime per frozen G0 §4:
    HIGH_VOL(t) = 1[RV_7d(t) > Q_0.70_train(RV_7d)], else LOW_VOL(t).
    Mandatory power floor: >= 15 episodes separated by >= 7d AND >= 150 HAC-effective obs per state.
    If power floor fails, verdict MUST be INCONCLUSIVE_LOW_POWER (never relax thresholds).
    """
    S0_COLS = A0_COLS + ["z_spot_qvol_7d", "z_spot_qvol_30d", "amihud_1d", "spot_taker_buy_share"]
    req = list(dict.fromkeys(S0_COLS + D0_COLS + ["rv_7d", "neg_r_1d", "y_ret_1d", "y_rv_1d"]))
    sub = df_1d.loc["2020-12-01":, req].dropna().copy()
    h_td = pd.Timedelta(days=1)
    embargo_td = pd.Timedelta(days=7)

    states, ts_list = [], []
    fold_thresholds = {}
    y_ret_all, p_a0_all, p_a0d0_all = [], [], []
    y_rv_all, p_b0_all, p_b0d0_all = [], [], []

    for q_name, q_start, q_end in b1.WF_QUARTERS:
        qs, qe = pd.Timestamp(q_start), pd.Timestamp(q_end)
        val_df = sub.loc[(sub.index >= qs) & (sub.index <= qe)]
        tr_df = sub.loc[sub.index <= (qs - h_td - embargo_td)]
        if len(val_df) == 0:
            continue
        q70 = float(np.quantile(tr_df["rv_7d"].values, 0.70))
        fold_thresholds[q_name] = round(q70, 8)
        st = (val_df["rv_7d"].values > q70)
        states.append(st)
        ts_list.extend(val_df.index)

        # Also evaluate C1 (A0 vs A0+D0) and C4 (B0 vs B0+D0) loss differentials for HAC N_eff check
        p_a0, _ = b1.fit_predict_ridge(tr_df[A0_COLS].values, tr_df["y_ret_1d"].values, tr_df.index, val_df[A0_COLS].values, h_td, embargo_td)
        p_a0d0, _ = b1.fit_predict_ridge(tr_df[A0_COLS + D0_COLS].values, tr_df["y_ret_1d"].values, tr_df.index, val_df[A0_COLS + D0_COLS].values, h_td, embargo_td)
        p_b0, _ = b1.fit_predict_rv_qlike(tr_df[B0_COLS].values, tr_df["y_rv_1d"].values, tr_df.index, val_df[B0_COLS].values, h_td, embargo_td)
        p_b0d0, _ = b1.fit_predict_rv_qlike(tr_df[B0_COLS + D0_COLS].values, tr_df["y_rv_1d"].values, tr_df.index, val_df[B0_COLS + D0_COLS].values, h_td, embargo_td)

        y_ret_all.append(val_df["y_ret_1d"].values)
        p_a0_all.append(p_a0)
        p_a0d0_all.append(p_a0d0)
        y_rv_all.append(val_df["y_rv_1d"].values)
        p_b0_all.append(p_b0)
        p_b0d0_all.append(p_b0d0)

    is_high = np.concatenate(states)
    is_low = ~is_high
    y_ret = np.concatenate(y_ret_all)
    p_a0 = np.concatenate(p_a0_all)
    p_a0d0 = np.concatenate(p_a0d0_all)
    y_rv = np.concatenate(y_rv_all)
    p_b0 = np.concatenate(p_b0_all)
    p_b0d0 = np.concatenate(p_b0d0_all)

    d_c1 = ((y_ret - p_a0) ** 2) - ((y_ret - p_a0d0) ** 2)
    d_c4 = qlike_vec(y_rv, p_b0) - qlike_vec(y_rv, p_b0d0)

    hi_raw_runs, hi_ep_7d, hi_ep_list = count_episodes(is_high, ts_list, min_sep_days=7)
    lo_raw_runs, lo_ep_7d, lo_ep_list = count_episodes(is_low, ts_list, min_sep_days=7)

    hi_n = int(np.sum(is_high))
    lo_n = int(np.sum(is_low))
    hi_neff_c1 = hac_effective_n(d_c1[is_high], hac_lag=1)
    lo_neff_c1 = hac_effective_n(d_c1[is_low], hac_lag=1)
    hi_neff_c4 = hac_effective_n(d_c4[is_high], hac_lag=1)
    lo_neff_c4 = hac_effective_n(d_c4[is_low], hac_lag=1)

    # Check frozen power gate strictly: BOTH states must meet >=15 episodes (>=7d sep) AND >=150 HAC-effective obs
    passes_episodes = (hi_ep_7d >= 15) and (lo_ep_7d >= 15)
    passes_neff_c1 = (hi_neff_c1 >= 150) and (lo_neff_c1 >= 150)
    passes_neff_c4 = (hi_neff_c4 >= 150) and (lo_neff_c4 >= 150)
    passes_power_floor = passes_episodes and passes_neff_c1 and passes_neff_c4

    out = {
        "regime_definition": "HIGH_VOL = 1[RV_7d(t) > Q_0.70_train(RV_7d)] strictly causal per expanding fold",
        "wf_val_n": int(len(is_high)),
        "fold_q70_thresholds": fold_thresholds,
        "HIGH_VOL": {
            "raw_n": hi_n,
            "share_pct": round(100.0 * hi_n / len(is_high), 2),
            "raw_contiguous_runs": hi_raw_runs,
            "episodes_separated_ge_7d": hi_ep_7d,
            "episode_dates": hi_ep_list,
            "hac_eff_n_C1_mse_diff": hi_neff_c1,
            "hac_eff_n_C4_qlike_diff": hi_neff_c4,
        },
        "LOW_VOL": {
            "raw_n": lo_n,
            "share_pct": round(100.0 * lo_n / len(is_high), 2),
            "raw_contiguous_runs": lo_raw_runs,
            "episodes_separated_ge_7d": lo_ep_7d,
            "episode_dates": lo_ep_list,
            "hac_eff_n_C1_mse_diff": lo_neff_c1,
            "hac_eff_n_C4_qlike_diff": lo_neff_c4,
        },
        "power_gate": {
            "required_episodes_ge_7d_per_state": 15,
            "required_hac_eff_n_per_state": 150,
            "passes_episodes": passes_episodes,
            "passes_neff_c1": passes_neff_c1,
            "passes_neff_c4": passes_neff_c4,
            "passes_power_floor": passes_power_floor,
        },
        "r03_verdict": "POWER_SUFFICIENT" if passes_power_floor else "INCONCLUSIVE_LOW_POWER",
    }

    # Only run formal regime hypothesis test if power floor passes; otherwise explicitly withhold inferential claim
    if passes_power_floor:
        out["regime_tests"] = {
            "C1_HIGH_VOL": b1.dm_hac_test(((y_ret - p_a0) ** 2)[is_high], ((y_ret - p_a0d0) ** 2)[is_high], 1),
            "C1_LOW_VOL": b1.dm_hac_test(((y_ret - p_a0) ** 2)[is_low], ((y_ret - p_a0d0) ** 2)[is_low], 1),
            "C4_HIGH_VOL": b1.dm_hac_test(qlike_vec(y_rv, p_b0)[is_high], qlike_vec(y_rv, p_b0d0)[is_high], 1),
            "C4_LOW_VOL": b1.dm_hac_test(qlike_vec(y_rv, p_b0)[is_low], qlike_vec(y_rv, p_b0d0)[is_low], 1),
        }
    else:
        out["regime_tests"] = "WITHHELD_INCONCLUSIVE_LOW_POWER_PER_FROZEN_G0_RULE"
    return out


def run_r06_fixed_late_fusion(df_1d):
    """
    R06: Single fixed 0.5/0.5 Late Fusion fallback between TWO separate forecast models on identical target/horizon:
    - Model A0: Price-only Ridge / L2-Logistic trained on A0_COLS -> forecast y_hat_A0(t)
    - Model D0: Derivatives-only Ridge / L2-Logistic trained on D0_COLS -> forecast y_hat_D0(t)
    - Late Fusion (0.5/0.5): y_hat_LF(t) = 0.5 * y_hat_A0(t) + 0.5 * y_hat_D0(t)
    Evaluated on Branch A 1d: r(1d) (MSE) & y_dir(1d) (Brier / log-loss).
    NO architectural search, NO weight tuning, NO swap with C3=I2.
    """
    S0_COLS = A0_COLS + ["z_spot_qvol_7d", "z_spot_qvol_30d", "amihud_1d", "spot_taker_buy_share"]
    req = list(dict.fromkeys(S0_COLS + D0_COLS + ["y_ret_1d", "y_dir_1d"]))
    sub = df_1d.loc["2020-12-01":, req].dropna().copy()
    h_td = pd.Timedelta(days=1)
    embargo_td = pd.Timedelta(days=7)

    y_ret_all, y_dir_all = [], []
    pa0_r, pd0_r, pa0d0_r = [], [], []
    pa0_d, pd0_d, pa0d0_d = [], [], []

    for q_name, q_start, q_end in b1.WF_QUARTERS:
        qs, qe = pd.Timestamp(q_start), pd.Timestamp(q_end)
        val_df = sub.loc[(sub.index >= qs) & (sub.index <= qe)]
        tr_df = sub.loc[sub.index <= (qs - h_td - embargo_td)]
        if len(val_df) == 0:
            continue
        y_ret_all.append(val_df["y_ret_1d"].values)
        y_dir_all.append(val_df["y_dir_1d"].values)

        r_a0, _ = b1.fit_predict_ridge(tr_df[A0_COLS].values, tr_df["y_ret_1d"].values, tr_df.index, val_df[A0_COLS].values, h_td, embargo_td)
        r_d0, _ = b1.fit_predict_ridge(tr_df[D0_COLS].values, tr_df["y_ret_1d"].values, tr_df.index, val_df[D0_COLS].values, h_td, embargo_td)
        r_early, _ = b1.fit_predict_ridge(tr_df[A0_COLS + D0_COLS].values, tr_df["y_ret_1d"].values, tr_df.index, val_df[A0_COLS + D0_COLS].values, h_td, embargo_td)

        d_a0, _ = b1.fit_predict_logit(tr_df[A0_COLS].values, tr_df["y_dir_1d"].values, tr_df.index, val_df[A0_COLS].values, h_td, embargo_td)
        d_d0, _ = b1.fit_predict_logit(tr_df[D0_COLS].values, tr_df["y_dir_1d"].values, tr_df.index, val_df[D0_COLS].values, h_td, embargo_td)
        d_early, _ = b1.fit_predict_logit(tr_df[A0_COLS + D0_COLS].values, tr_df["y_dir_1d"].values, tr_df.index, val_df[A0_COLS + D0_COLS].values, h_td, embargo_td)

        pa0_r.append(r_a0)
        pd0_r.append(r_d0)
        pa0d0_r.append(r_early)
        pa0_d.append(d_a0)
        pd0_d.append(d_d0)
        pa0d0_d.append(d_early)

    y_ret = np.concatenate(y_ret_all)
    y_dir = np.concatenate(y_dir_all)
    r_a0 = np.concatenate(pa0_r)
    r_d0 = np.concatenate(pd0_r)
    r_early = np.concatenate(pa0d0_r)
    r_lf = 0.5 * r_a0 + 0.5 * r_d0

    d_a0 = np.concatenate(pa0_d)
    d_d0 = np.concatenate(pd0_d)
    d_early = np.concatenate(pa0d0_d)
    d_lf = 0.5 * d_a0 + 0.5 * d_d0

    # Strict verification that A0 and D0 are distinct same-target forecast models
    assert r_a0.shape == r_d0.shape == r_lf.shape == y_ret.shape
    assert d_a0.shape == d_d0.shape == d_lf.shape == y_dir.shape
    assert np.all((d_lf >= 0.0) & (d_lf <= 1.0))
    assert not np.allclose(r_a0, r_d0)

    eps = 1e-12
    def ll_vec(y, p):
        pc = np.clip(p, eps, 1.0 - eps)
        return -(y * np.log(pc) + (1.0 - y) * np.log(1.0 - pc))

    mse_a0 = (y_ret - r_a0) ** 2
    mse_d0 = (y_ret - r_d0) ** 2
    mse_early = (y_ret - r_early) ** 2
    mse_lf = (y_ret - r_lf) ** 2

    br_a0 = (y_dir - d_a0) ** 2
    br_d0 = (y_dir - d_d0) ** 2
    br_early = (y_dir - d_early) ** 2
    br_lf = (y_dir - d_lf) ** 2

    ll_a0 = ll_vec(y_dir, d_a0)
    ll_lf = ll_vec(y_dir, d_lf)

    return {
        "model_verification": {
            "A0_model": "Price-only Ridge/L2-Logistic on 11 A0_COLS",
            "D0_model": "Derivatives-only Ridge/L2-Logistic on 3 D0_COLS (fund_24h, basis_ps, d_oi_24h)",
            "fusion_rule": "Fixed 0.5 * y_hat_A0 + 0.5 * y_hat_D0 (zero weight tuning)",
            "forecast_corr_A0_D0_return": round(float(np.corrcoef(r_a0, r_d0)[0, 1]), 4),
            "forecast_corr_A0_D0_dir": round(float(np.corrcoef(d_a0, d_d0)[0, 1]), 4),
        },
        "wf_val_n": int(len(y_ret)),
        "horizon": "1d",
        "return_mse": {
            "A0_mse": round(float(np.mean(mse_a0)), 8),
            "D0_only_mse": round(float(np.mean(mse_d0)), 8),
            "Early_A0_D0_mse": round(float(np.mean(mse_early)), 8),
            "LateFusion_05_05_mse": round(float(np.mean(mse_lf)), 8),
            "oos_r2_LF_vs_A0": round(1.0 - float(np.mean(mse_lf)) / float(np.mean(mse_a0)), 5),
            "dm_hac_LF_vs_A0": b1.dm_hac_test(mse_a0, mse_lf, 1),
            "dm_hac_D0_vs_A0": b1.dm_hac_test(mse_a0, mse_d0, 1),
            "dm_hac_LF_vs_Early": b1.dm_hac_test(mse_early, mse_lf, 1),
        },
        "direction_brier_logloss": {
            "A0_brier": round(float(np.mean(br_a0)), 6),
            "D0_only_brier": round(float(np.mean(br_d0)), 6),
            "Early_A0_D0_brier": round(float(np.mean(br_early)), 6),
            "LateFusion_05_05_brier": round(float(np.mean(br_lf)), 6),
            "A0_logloss": round(float(np.mean(ll_a0)), 6),
            "LateFusion_05_05_logloss": round(float(np.mean(ll_lf)), 6),
            "dm_hac_brier_LF_vs_A0": b1.dm_hac_test(br_a0, br_lf, 1),
            "dm_hac_logloss_LF_vs_A0": b1.dm_hac_test(ll_a0, ll_lf, 1),
            "dm_hac_brier_D0_vs_A0": b1.dm_hac_test(br_a0, br_d0, 1),
        },
    }


def main():
    contract_sha = verify_frozen_contract()
    df = b1.build_hourly_panel()
    df_1d = df[df.index.hour == 0].copy()

    print("Running R02 (6 prespecified interactions I1-I6)...")
    r02 = run_r02_interactions(df_1d)

    print("Running R03 (2-state strictly causal filtered vol regime + power floor)...")
    r03 = run_r03_causal_regime(df_1d)

    print("Running R06 (single fixed 0.5/0.5 Late Fusion fallback: A0 model + D0 model)...")
    r06 = run_r06_fixed_late_fusion(df_1d)

    # Exploratory BH-FDR across the 6 R02 interaction tests (QUASI_OOS diagnostic only)
    r02_ids = ["I1", "I2", "I3", "I4", "I5", "I6"]
    r02_pvals = [r02[k]["dm_hac"]["p_one_sided"] for k in r02_ids]
    r02_qvals = b1.bh_fdr(r02_pvals)

    out = {
        "metadata": {
            "generated_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "g0_contract": "G0_CONTRACT_v2.1a_FINAL_20261202.md",
            "g0_contract_sha256": contract_sha,
            "g0_freeze_commit": "f1ceda87e2adf29893b5845bc3d5d91167a1d942",
            "g2_batch": "BATCH_2_R02_R03_R06",
            "wf_val_window": "2024-01-01T00:00:00Z .. 2025-12-31T23:59:59Z (8 quarterly expanding folds)",
            "burned_h1_2026_excluded": True,
            "oi_causal_rule": "create_time <= T - 15m (locked conservative causal lag; ARCHIVE_NOT_NATIVE_VINTAGE)",
            "economic_status": "NOT_EVALUATED",
            "g4_lockbox_touched": False,
            "live_trading_authorized": False,
        },
        "experiment_counts": {
            "R02_interaction_pairs": 6,
            "R02_wf_models_evaluated": 12,
            "R03_causal_regime_checks": 1,
            "R06_fixed_late_fusion_targets": 2,
            "R06_wf_models_evaluated": 6,
            "total_batch2_wf_models": 18,
            "total_batch2_primary_tests": 9,
        },
        "R02_prespecified_interactions": r02,
        "R02_exploratory_bh_fdr": [
            {"id": k, "p_one_sided": p, "bh_q": round(float(q), 5)}
            for k, p, q in zip(r02_ids, r02_pvals, r02_qvals)
        ],
        "R03_causal_regime": r03,
        "R06_fixed_late_fusion": r06,
    }

    out_path = os.path.join(REPO_DIR, "g2_batch2_r02_r03_r06_20261202.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    print(f"SAVED: {out_path}")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
