import csv
import datetime
import glob
import io
import json
import os
import tempfile
import zipfile

import numpy as np
import requests

OUT_DIR = os.path.join(tempfile.gettempdir(), "besttime-g1-audit-20261202")


def check_github_issue_491(s):
    r_iss = s.get("https://api.github.com/repos/binance/binance-public-data/issues/491", timeout=20)
    out = {"status": r_iss.status_code}
    if r_iss.status_code == 200:
        iss = r_iss.json()
        out["title"] = iss.get("title")
        out["state"] = iss.get("state")
        out["created_at"] = iss.get("created_at")
        out["updated_at"] = iss.get("updated_at")
        out["author"] = iss.get("user", {}).get("login")
        out["author_association"] = iss.get("author_association")
        out["body"] = (iss.get("body") or "")[:3000]
        r_com = s.get("https://api.github.com/repos/binance/binance-public-data/issues/491/comments", timeout=20)
        out["comments"] = []
        if r_com.status_code == 200:
            for c in r_com.json()[:10]:
                out["comments"].append({
                    "author": c.get("user", {}).get("login"),
                    "author_association": c.get("author_association"),
                    "created_at": c.get("created_at"),
                    "body": (c.get("body") or "")[:1500],
                })
    return out


def scan_all_boundaries():
    m_dir = os.path.join(OUT_DIR, "data", "futures", "um", "daily", "metrics", "BTCUSDT")
    zips = sorted(glob.glob(os.path.join(m_dir, "*.zip")))
    non_standard = []
    boundary_exact_dups = []
    # Also check any within-day exact adjacent duplicates (same OI & OIV at t and t+5m)
    within_day_exact_dups_by_year = {}
    prev_day = None
    prev_last = None

    for zp in zips:
        dt = os.path.basename(zp).replace("BTCUSDT-metrics-", "").replace(".zip", "")
        rows = {}
        with zipfile.ZipFile(zp) as zf:
            rd = csv.reader(io.TextIOWrapper(zf.open(zf.namelist()[0]), encoding="utf-8"))
            next(rd, None)
            for row in rd:
                if not row:
                    continue
                rows[row[0].strip()] = (float(row[2]), float(row[3]))
        if not rows:
            continue
        ts_sorted = sorted(rows.keys())
        first_t, last_t = ts_sorted[0], ts_sorted[-1]
        if not first_t.endswith("00:00:00") or not last_t.endswith("23:55:00"):
            non_standard.append({"date": dt, "first": first_t, "last": last_t, "rows": len(rows)})

        # Check within-day adjacent exact duplicates
        for i in range(1, len(ts_sorted)):
            a, b = rows[ts_sorted[i - 1]], rows[ts_sorted[i]]
            if a[0] > 0 and abs(a[0] - b[0]) < 1e-8 and abs(a[1] - b[1]) < 1e-4:
                yr = dt[:4]
                within_day_exact_dups_by_year[yr] = within_day_exact_dups_by_year.get(yr, 0) + 1

        if prev_day is not None and prev_last is not None:
            d0 = datetime.date.fromisoformat(prev_day)
            d1 = datetime.date.fromisoformat(dt)
            if (d1 - d0).days == 1 and (dt + " 00:00:00") in rows:
                t_prev, (oi_p, oiv_p) = prev_last
                oi_c, oiv_c = rows[dt + " 00:00:00"]
                if oi_p > 0 and abs(oi_p - oi_c) < 1e-8 and abs(oiv_p - oiv_c) < 1e-4:
                    boundary_exact_dups.append({"prev_day": prev_day, "curr_day": dt, "oi": oi_p, "oiv": oiv_p})

        prev_day = dt
        prev_last = (dt + " 23:55:00", rows[dt + " 23:55:00"]) if (dt + " 23:55:00") in rows else None

    return {
        "total_files": len(zips),
        "non_standard_time_bounds_count": len(non_standard),
        "non_standard_time_bounds_sample": non_standard[:20],
        "boundary_2355_to_0000_exact_dups": boundary_exact_dups,
        "within_day_adjacent_exact_dups_by_year": within_day_exact_dups_by_year,
    }


def check_implied_price_alignment(s, dates_to_test):
    # Compare implied_price(t) = OIV(t)/OI(t) against UM Perp 5m kline open(t) [= close(t-5m), end-of-period]
    # vs UM Perp 5m kline close(t) [= open(t+5m), start-of-period]!
    # Also check UM markPriceKlines 5m if available, or UM Perp 5m daily klines from Vision!
    results = []
    for dt in dates_to_test:
        # Load local metrics zip
        m_zp = os.path.join(OUT_DIR, "data", "futures", "um", "daily", "metrics", "BTCUSDT", f"BTCUSDT-metrics-{dt}.zip")
        if not os.path.exists(m_zp):
            results.append({"date": dt, "error": "metrics zip missing"})
            continue
        metrics = {}
        with zipfile.ZipFile(m_zp) as zf:
            rd = csv.reader(io.TextIOWrapper(zf.open(zf.namelist()[0]), encoding="utf-8"))
            next(rd, None)
            for row in rd:
                if not row:
                    continue
                t_s = int(datetime.datetime.strptime(row[0].strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=datetime.timezone.utc).timestamp())
                oi, oiv = float(row[2]), float(row[3])
                if oi > 0 and oiv > 0:
                    metrics[t_s] = oiv / oi

        # Download single daily 5m markPriceKlines ZIP (only ~12 KB!) to compare implied OI price directly against Mark Price!
        # Wait: Binance OI value = sum_open_interest * mark_price at snapshot time!
        url = f"https://data.binance.vision/data/futures/um/daily/markPriceKlines/BTCUSDT/5m/BTCUSDT-5m-{dt}.zip"
        r = s.get(url, timeout=20)
        if r.status_code != 200:
            # Fallback to UM klines 5m
            url = f"https://data.binance.vision/data/futures/um/daily/klines/BTCUSDT/5m/BTCUSDT-5m-{dt}.zip"
            r = s.get(url, timeout=20)
        if r.status_code != 200:
            results.append({"date": dt, "error": f"HTTP {r.status_code} for 5m klines"})
            continue

        bar_open = {}
        bar_close = {}
        with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
            rd = csv.reader(io.TextIOWrapper(zf.open(zf.namelist()[0]), encoding="utf-8"))
            for row in rd:
                if not row or not row[0].isdigit():
                    continue
                t_s = int(row[0]) // 1000
                bar_open[t_s] = float(row[1])   # price at T (end of [T-5m, T])
                bar_close[t_s] = float(row[4])  # price at T+5m (end of [T, T+5m])

        err_end_of_period = []    # |implied_px(T) - open(T)| (snapshot at T)
        err_start_of_period = []  # |implied_px(T) - close(T)| (snapshot at T+5m)
        err_prev_5m = []          # |implied_px(T) - open(T-5m)| (snapshot at T-5m)
        for t_s, ipx in sorted(metrics.items()):
            if t_s in bar_open and t_s in bar_close and (t_s - 300) in bar_open:
                err_end_of_period.append(abs(ipx - bar_open[t_s]) / bar_open[t_s] * 1e4)
                err_start_of_period.append(abs(ipx - bar_close[t_s]) / bar_close[t_s] * 1e4)
                err_prev_5m.append(abs(ipx - bar_open[t_s - 300]) / bar_open[t_s - 300] * 1e4)

        med_eop = float(np.median(err_end_of_period)) if err_end_of_period else None
        med_sop = float(np.median(err_start_of_period)) if err_start_of_period else None
        med_prev = float(np.median(err_prev_5m)) if err_prev_5m else None
        mean_eop = float(np.mean(err_end_of_period)) if err_end_of_period else None
        mean_sop = float(np.mean(err_start_of_period)) if err_start_of_period else None

        inferred = "END_OF_PERIOD (snapshot at T)" if med_eop < med_sop else "START_OF_PERIOD (snapshot at T+5m)"
        results.append({
            "date": dt,
            "source_5m": "markPriceKlines" if "markPriceKlines" in url else "klines",
            "n_bars": len(err_end_of_period),
            "median_err_bps_at_T_end_of_period": round(med_eop, 4),
            "median_err_bps_at_Tplus5m_start_of_period": round(med_sop, 4),
            "median_err_bps_at_Tminus5m": round(med_prev, 4),
            "mean_err_bps_at_T": round(mean_eop, 4),
            "mean_err_bps_at_Tplus5m": round(mean_sop, 4),
            "inferred_labeling": inferred,
        })
    return results


def main():
    s = requests.Session()
    s.headers.update({"User-Agent": "besttime-crypto-g1-oi-issue491/1.0", "Accept": "application/vnd.github+json"})

    print("=== 1. GITHUB ISSUE #491 ===")
    iss = check_github_issue_491(s)
    print(json.dumps(iss, indent=2))

    print("\n=== 2. ALL-HISTORY DAY BOUNDARIES ===")
    bnd = scan_all_boundaries()
    print(json.dumps(bnd, indent=2))

    print("\n=== 3. IMPLIED PRICE (OIV/OI) VS 5M MARK PRICE ALIGNMENT ===")
    # Test representative dates across 2021, 2022, 2023, 2024, 2025, early 2026, around 2026-06-25, around 2026-11-16
    dates = [
        "2021-06-15",
        "2022-06-15",
        "2023-06-15",
        "2024-03-15",
        "2024-09-15",
        "2025-01-15",
        "2025-07-15",
        "2025-08-02",
        "2025-08-03",
        "2025-09-30",
        "2025-10-01",
        "2025-10-02",
        "2025-10-15",
        "2025-12-15",
        "2026-03-15",
        "2026-06-23",
        "2026-06-24",
        "2026-06-25",
        "2026-06-26",
        "2026-09-15",
        "2026-11-14",
        "2026-11-15",
        "2026-11-16",
        "2026-11-17",
    ]
    align = check_implied_price_alignment(s, dates)
    for row in align:
        print(json.dumps(row))

    out = {"github_issue_491": iss, "boundaries": bnd, "implied_price_alignment": align}
    with open(os.path.join(OUT_DIR, "oi_issue491_verification.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)


if __name__ == "__main__":
    main()

