"""N7 Historical Binance USD-M Derivatives Adapter & Paired DEV Evaluator.

Minimal, auditable adapter for official `https://data.binance.vision` BTCUSDT USD-M
derivatives archives (`fundingRate`, `markPriceKlines`, `indexPriceKlines`,
`premiumIndexKlines`, and daily `metrics` OI statistics), evaluated against the
frozen N6 `B2_Pure_HAR_RV` price-only baseline.

Hard scientific & PIT invariants:
- All historical derivatives data are labeled `HISTORICAL_NON_NATIVE_PIT_DEV` with
  explicit `availability_class = "HISTORICAL_ASSUMED_PUBLICATION_LAG"` (`is_native=False`).
- Historical exchange-event timestamps are NEVER treated as verified native first-seen timestamps.
- Feature eligibility requires `event_end_ms + assumed_lag_ms <= decision_at`.
- Strictly preserves frozen N6 `B2_Pure_HAR_RV` (`PureHARRVModel`), `00:05:00Z` decision schedule,
  causal rolling targets (`target_start >= decision_at`), and horizon-aware purging.
- Never silently drops required features, never fills missing OI/funding rows, never executes
  confirmatory p-values, and never writes inside native-PIT evidence roots.
"""
from __future__ import annotations

from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
import csv
from dataclasses import asdict, dataclass
from datetime import date, datetime, timedelta, timezone
import hashlib
import io
import json
import math
from pathlib import Path
from typing import Any, Sequence
import zipfile

import httpx

from pit_collector.config import canonical, stamp
from .baselines import (
    DEFAULT_FORECAST_FLOOR,
    DEFAULT_RIDGE_EPS,
    ForecastPrediction,
    PureHARRVModel,
    _fit_ols_deterministic,
    _quantile_sorted,
    evaluate_forecasts,
    qlike_loss,
)
from .dataset import FIVE_MIN_MS
from .features import (
    FEATURE_NOT_READY_COVERAGE_GAP,
    FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
    FEATURE_READY,
)
from .historical import (
    BINANCE_VISION_BASE_URL,
    DEV_MAX_ALLOWED_YEAR_MONTH,
    _find_missing_intervals,
    _guard_outside_evidence_roots,
    month_bounds_utc_ms,
    parse_official_checksum,
    validate_epoch_ms,
    verify_archive_checksum,
)
from .targets import (
    BARS_PER_DAY,
    DAY_MS,
    ForecastRow,
    PROVENANCE_HISTORICAL_DEV,
    purged_chronological_split,
)

HOUR_MS = 3_600_000
EIGHT_HOUR_MS = 8 * HOUR_MS
DEV_MAX_ALLOWED_DATE = date(2023, 12, 31)

AVAILABILITY_CLASS_ASSUMED_LAG = "HISTORICAL_ASSUMED_PUBLICATION_LAG"

# Predefined conservative availability-lag sensitivity scenarios (locked prior to viewing metrics)
LAG_SCENARIOS_MS: dict[str, int] = {
    "LAG_15M": 15 * 60_000,
    "LAG_60M": 60 * 60_000,
    "LAG_24H": 24 * 60 * 60_000,
}

# Predefined N7 DEV variant identifiers & fixed feature whitelists (locked prior to viewing metrics)
VARIANT_A = "N7_A_FROZEN_B2_PURE_HAR_RV"
VARIANT_B1 = "N7_B1_PRICE_PLUS_FUNDING_BASIS"
VARIANT_B2 = "N7_B2_PRICE_PLUS_FUNDING_BASIS_OI"

N7_PRICE_FEATURES = ("rv_1d", "rv_7d", "rv_30d")
N7_FUNDING_BASIS_FEATURES = (
    "funding_settled_latest",
    "funding_settled_lag1",
    "funding_settled_abs_latest",
    "funding_settled_avg_1d",
    "funding_settled_change_1",
    "perp_mark_index_basis_bps",
    "premium_index_close_bps",
    "premium_index_avg_1d_bps",
)
N7_OI_FEATURES = (
    "oi_log_level",
    "oi_log_change_1h",
    "oi_log_change_1d",
    "oi_log_change_7d",
)

N7_VARIANT_FEATURES: dict[str, tuple[str, ...]] = {
    VARIANT_A: N7_PRICE_FEATURES,
    VARIANT_B1: N7_PRICE_FEATURES + N7_FUNDING_BASIS_FEATURES,
    VARIANT_B2: N7_PRICE_FEATURES + N7_FUNDING_BASIS_FEATURES + N7_OI_FEATURES,
}

N7_CONTRASTS = (
    ("B1_vs_A", VARIANT_A, VARIANT_B1, "Incremental historical Funding/Basis over frozen B2 Pure HAR-RV"),
    ("B2_vs_A", VARIANT_A, VARIANT_B2, "Incremental historical Funding/Basis/OI over frozen B2 Pure HAR-RV"),
    ("B2_vs_B1", VARIANT_B1, VARIANT_B2, "Incremental historical OI conditional on Funding/Basis"),
)


def build_derivatives_monthly_urls(
    dataset_type: str,
    year: int,
    month: int,
    *,
    symbol: str = "BTCUSDT",
    base_url: str = BINANCE_VISION_BASE_URL,
) -> tuple[str, str, str]:
    """Return (zip_url, checksum_url, filename) for official Binance Vision monthly UM derivatives."""
    base = base_url.rstrip("/")
    if dataset_type == "fundingRate":
        fname = f"{symbol}-fundingRate-{year:04d}-{month:02d}.zip"
        url = f"{base}/data/futures/um/monthly/fundingRate/{symbol}/{fname}"
    elif dataset_type in ("markPriceKlines", "indexPriceKlines", "premiumIndexKlines"):
        fname = f"{symbol}-5m-{year:04d}-{month:02d}.zip"
        url = f"{base}/data/futures/um/monthly/{dataset_type}/{symbol}/5m/{fname}"
    else:
        raise ValueError(f"Unsupported monthly derivatives dataset_type: {dataset_type}")
    return url, f"{url}.CHECKSUM", fname


def build_metrics_daily_urls(
    day: date,
    *,
    symbol: str = "BTCUSDT",
    base_url: str = BINANCE_VISION_BASE_URL,
) -> tuple[str, str, str]:
    """Return (zip_url, checksum_url, filename) for official Binance Vision daily UM metrics."""
    fname = f"{symbol}-metrics-{day.isoformat()}.zip"
    url = f"{base_url.rstrip('/')}/data/futures/um/daily/metrics/{symbol}/{fname}"
    return url, f"{url}.CHECKSUM", fname


def iter_dates_inclusive(start_day: date, end_day: date) -> list[date]:
    if start_day > end_day:
        raise ValueError(f"start_day {start_day} > end_day {end_day}")
    out: list[date] = []
    cur = start_day
    while cur <= end_day:
        out.append(cur)
        cur += timedelta(days=1)
    return out


@dataclass(frozen=True)
class DerivativesArchiveRecord:
    dataset_type: str
    cadence: str  # "monthly" or "daily"
    period_label: str  # "YYYY-MM" or "YYYY-MM-DD"
    symbol: str
    filename: str
    zip_url: str
    checksum_url: str
    local_zip_path: str
    local_checksum_path: str
    downloaded_at_utc: str
    byte_size: int
    official_checksum_sha256: str
    computed_zip_sha256: str
    checksum_verified: bool
    reused_cached_verified: bool
    source_provenance: str = PROVENANCE_HISTORICAL_DEV
    availability_class: str = AVAILABILITY_CLASS_ASSUMED_LAG

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _download_single_verified(
    http: httpx.Client,
    *,
    dataset_type: str,
    cadence: str,
    period_label: str,
    symbol: str,
    zip_url: str,
    csum_url: str,
    fname: str,
    out_dir: Path,
    allow_404: bool = False,
) -> tuple[DerivativesArchiveRecord | None, dict[str, Any] | None]:
    zip_path = out_dir / fname
    csum_path = out_dir / f"{fname}.CHECKSUM"
    meta_path = out_dir / f"{fname}.download_meta.json"

    if zip_path.exists() and csum_path.exists():
        check = verify_archive_checksum(zip_path, csum_path)
        downloaded_at_utc = ""
        if meta_path.exists():
            try:
                downloaded_at_utc = json.loads(meta_path.read_text(encoding="utf-8")).get("downloaded_at_utc", "")
            except Exception:
                downloaded_at_utc = ""
        if not downloaded_at_utc:
            downloaded_at_utc = stamp(int(zip_path.stat().st_mtime * 1000))
        return (
            DerivativesArchiveRecord(
                dataset_type=dataset_type, cadence=cadence, period_label=period_label,
                symbol=symbol, filename=fname, zip_url=zip_url, checksum_url=csum_url,
                local_zip_path=str(zip_path.resolve()), local_checksum_path=str(csum_path.resolve()),
                downloaded_at_utc=downloaded_at_utc, byte_size=check["byte_size"],
                official_checksum_sha256=check["official_checksum_sha256"],
                computed_zip_sha256=check["computed_zip_sha256"],
                checksum_verified=True, reused_cached_verified=True,
            ),
            None,
        )

    r_csum = http.get(csum_url)
    if allow_404 and r_csum.status_code == 404:
        return None, {"dataset_type": dataset_type, "period_label": period_label, "url": csum_url, "http_status": 404}
    r_csum.raise_for_status()
    csum_bytes = r_csum.content

    r_zip = http.get(zip_url)
    if allow_404 and r_zip.status_code == 404:
        return None, {"dataset_type": dataset_type, "period_label": period_label, "url": zip_url, "http_status": 404}
    r_zip.raise_for_status()
    zip_bytes = r_zip.content

    expected_sha, listed_name = parse_official_checksum(csum_bytes.decode("utf-8"))
    if listed_name is not None and Path(listed_name).name != fname:
        raise ValueError(f"Checksum filename mismatch: {listed_name!r} != {fname!r}")
    actual_sha = hashlib.sha256(zip_bytes).hexdigest()
    if actual_sha != expected_sha:
        raise ValueError(f"Official SHA-256 mismatch for {fname}: expected {expected_sha}, got {actual_sha}")

    tmp_csum = out_dir / f".{fname}.CHECKSUM.tmp"
    tmp_zip = out_dir / f".{fname}.tmp"
    tmp_csum.write_bytes(csum_bytes)
    tmp_zip.write_bytes(zip_bytes)
    tmp_csum.replace(csum_path)
    tmp_zip.replace(zip_path)
    downloaded_at_utc = stamp(int(datetime.now(timezone.utc).timestamp() * 1000))
    check = verify_archive_checksum(zip_path, csum_path)
    meta_path.write_text(
        json.dumps(
            {
                "zip_url": zip_url, "checksum_url": csum_url,
                "downloaded_at_utc": downloaded_at_utc,
                "official_checksum_sha256": check["official_checksum_sha256"],
                "computed_zip_sha256": check["computed_zip_sha256"],
            },
            indent=2, sort_keys=True,
        ) + "\n",
        encoding="utf-8",
    )
    return (
        DerivativesArchiveRecord(
            dataset_type=dataset_type, cadence=cadence, period_label=period_label,
            symbol=symbol, filename=fname, zip_url=zip_url, checksum_url=csum_url,
            local_zip_path=str(zip_path.resolve()), local_checksum_path=str(csum_path.resolve()),
            downloaded_at_utc=downloaded_at_utc, byte_size=check["byte_size"],
            official_checksum_sha256=check["official_checksum_sha256"],
            computed_zip_sha256=check["computed_zip_sha256"],
            checksum_verified=True, reused_cached_verified=False,
        ),
        None,
    )


def download_monthly_derivatives_archives(
    dataset_type: str,
    year_months: Sequence[tuple[int, int]],
    archive_dir: Path | str,
    *,
    symbol: str = "BTCUSDT",
    max_allowed_year_month: tuple[int, int] | None = DEV_MAX_ALLOWED_YEAR_MONTH,
    forbidden_evidence_roots: Sequence[Path | str] = (),
    timeout_s: float = 60.0,
    client: httpx.Client | None = None,
) -> list[DerivativesArchiveRecord]:
    out_dir = Path(archive_dir)
    _guard_outside_evidence_roots(out_dir, forbidden_evidence_roots)
    out_dir.mkdir(parents=True, exist_ok=True)
    for ym in year_months:
        if max_allowed_year_month is not None and ym > max_allowed_year_month:
            raise ValueError(f"Month {ym[0]:04d}-{ym[1]:02d} exceeds DEV guard {max_allowed_year_month}")

    own = client is None
    http = client if client is not None else httpx.Client(timeout=timeout_s, follow_redirects=True)
    out: list[DerivativesArchiveRecord] = []
    try:
        for y, m in sorted(year_months):
            zurl, curl, fname = build_derivatives_monthly_urls(dataset_type, y, m, symbol=symbol)
            rec, _ = _download_single_verified(
                http, dataset_type=dataset_type, cadence="monthly", period_label=f"{y:04d}-{m:02d}",
                symbol=symbol, zip_url=zurl, csum_url=curl, fname=fname, out_dir=out_dir, allow_404=False,
            )
            assert rec is not None
            out.append(rec)
    finally:
        if own:
            http.close()
    return out


def download_daily_metrics_archives(
    days: Sequence[date],
    archive_dir: Path | str,
    *,
    symbol: str = "BTCUSDT",
    max_allowed_date: date | None = DEV_MAX_ALLOWED_DATE,
    forbidden_evidence_roots: Sequence[Path | str] = (),
    timeout_s: float = 30.0,
    max_workers: int = 8,
) -> tuple[list[DerivativesArchiveRecord], list[dict[str, Any]]]:
    """Download & SHA-256 verify official daily UM metrics archives; report any genuine HTTP 404s."""
    out_dir = Path(archive_dir)
    _guard_outside_evidence_roots(out_dir, forbidden_evidence_roots)
    out_dir.mkdir(parents=True, exist_ok=True)
    ordered_days = sorted(days)
    for d in ordered_days:
        if max_allowed_date is not None and d > max_allowed_date:
            raise ValueError(f"Date {d.isoformat()} exceeds DEV guard {max_allowed_date.isoformat()}")

    records: list[DerivativesArchiveRecord] = []
    unavailable: list[dict[str, Any]] = []

    def _task(day: date) -> tuple[DerivativesArchiveRecord | None, dict[str, Any] | None]:
        zurl, curl, fname = build_metrics_daily_urls(day, symbol=symbol)
        return _download_single_verified(
            http, dataset_type="metrics", cadence="daily", period_label=day.isoformat(),
            symbol=symbol, zip_url=zurl, csum_url=curl, fname=fname, out_dir=out_dir, allow_404=True,
        )

    limits = httpx.Limits(max_connections=max_workers + 2, max_keepalive_connections=max_workers)
    with httpx.Client(timeout=timeout_s, follow_redirects=True, limits=limits) as http:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            for rec, miss in pool.map(_task, ordered_days):
                if rec is not None:
                    records.append(rec)
                if miss is not None:
                    unavailable.append(miss)
    records.sort(key=lambda r: r.period_label)
    unavailable.sort(key=lambda u: u["period_label"])
    return records, unavailable


# ---------------------------------------------------------------------------
# Strict archive parsers & QA auditors (zero silent repairs / zero synthetic fill)
# ---------------------------------------------------------------------------

def load_funding_rate_archives(
    archives: Sequence[DerivativesArchiveRecord],
) -> tuple[dict[int, tuple[int, float, int]], dict[str, Any]]:
    """Parse verified monthly `fundingRate` ZIPs.

    Returns:
      by_slot_ms: mapping canonical 8h slot_ms -> (raw_calc_time_ms, funding_rate, interval_hours)
      qa: exact completeness, jitter, interval, duplicate, and anomaly summary.
    """
    by_slot: dict[int, tuple[int, float, int]] = {}
    raw_rows = 0
    dup_exact = 0
    nonmono = 0
    non_8h_intervals = 0
    invalid_values = 0
    drift_violations = 0
    max_abs_jitter_ms = 0
    monthly_qa: list[dict[str, Any]] = []

    for arc in sorted(archives, key=lambda a: a.period_label):
        verify_archive_checksum(Path(arc.local_zip_path), Path(arc.local_checksum_path))
        y, m = (int(x) for x in arc.period_label.split("-"))
        m_start, m_end, _ = month_bounds_utc_ms(y, m)
        expected_slots = list(range(m_start, m_end, EIGHT_HOUR_MS))
        m_present: set[int] = set()
        prev_ts: int | None = None

        with zipfile.ZipFile(arc.local_zip_path, "r") as zf:
            cname = [n for n in zf.namelist() if n.lower().endswith(".csv")][0]
            with zf.open(cname, "r") as raw_fh:
                for idx, cols in enumerate(csv.reader(io.TextIOWrapper(raw_fh, encoding="utf-8"))):
                    if not cols:
                        continue
                    if idx == 0 and cols[0].strip().lower() == "calc_time":
                        continue
                    if len(cols) < 3:
                        raise ValueError(f"Malformed fundingRate row {idx} in {arc.filename}")
                    raw_rows += 1
                    calc_ms = validate_epoch_ms(cols[0], "calc_time")
                    if prev_ts is not None and calc_ms <= prev_ts:
                        nonmono += 1
                    prev_ts = calc_ms

                    try:
                        interval_h = int(cols[1].strip()) if cols[1].strip() else 8
                        rate = float(cols[2].strip())
                    except ValueError:
                        invalid_values += 1
                        continue
                    if not math.isfinite(rate) or abs(rate) > 0.25:
                        invalid_values += 1
                        continue
                    if interval_h != 8:
                        non_8h_intervals += 1

                    # Snap canonical 8h settlement slot while retaining exact raw calc_time_ms
                    slot_ms = round(calc_ms / EIGHT_HOUR_MS) * EIGHT_HOUR_MS
                    jitter_ms = calc_ms - slot_ms
                    if abs(jitter_ms) > max_abs_jitter_ms:
                        max_abs_jitter_ms = abs(jitter_ms)
                    if jitter_ms < -5_000 or jitter_ms > 60_000:
                        drift_violations += 1
                        continue

                    payload = (calc_ms, rate, interval_h)
                    if slot_ms in by_slot:
                        if by_slot[slot_ms][1] == rate and by_slot[slot_ms][2] == interval_h:
                            dup_exact += 1
                        else:
                            raise ValueError(f"Conflicting duplicate fundingRate at slot {stamp(slot_ms)}")
                        continue
                    by_slot[slot_ms] = payload
                    if m_start <= slot_ms < m_end:
                        m_present.add(slot_ms)

        missing_slots = [stamp(s) for s in expected_slots if s not in m_present]
        monthly_qa.append({
            "year_month": arc.period_label,
            "expected_settlements": len(expected_slots),
            "observed_settlements": len(m_present),
            "missing_settlements": missing_slots,
        })

    qa = {
        "dataset_type": "fundingRate",
        "source_provenance": PROVENANCE_HISTORICAL_DEV,
        "availability_class": AVAILABILITY_CLASS_ASSUMED_LAG,
        "archive_count": len(archives),
        "raw_row_count": raw_rows,
        "unique_valid_settlements": len(by_slot),
        "duplicate_exact_count": dup_exact,
        "nonmonotonic_count": nonmono,
        "non_8h_interval_count": non_8h_intervals,
        "invalid_value_count": invalid_values,
        "drift_violation_count": drift_violations,
        "max_abs_settlement_jitter_ms": max_abs_jitter_ms,
        "total_missing_settlements": sum(len(q["missing_settlements"]) for q in monthly_qa),
        "first_slot_utc": stamp(min(by_slot)) if by_slot else None,
        "last_slot_utc": stamp(max(by_slot)) if by_slot else None,
        "monthly_qa": monthly_qa,
    }
    return by_slot, qa


def load_5m_aux_kline_archives(
    archives: Sequence[DerivativesArchiveRecord],
    *,
    allow_non_positive_close: bool = False,
) -> tuple[dict[int, tuple[int, float]], dict[str, Any]]:
    """Parse verified monthly 5m markPrice/indexPrice/premiumIndex kline ZIPs.

    Returns:
      by_open_ms: open_time_ms -> (close_time_ms, close_value)
      qa: exact completeness, duplicates, alignment, and anomalies.
    """
    by_open: dict[int, tuple[int, float]] = {}
    raw_rows = 0
    dup_exact = 0
    nonmono = 0
    misaligned = 0
    bad_close_time = 0
    invalid_val = 0
    monthly_qa: list[dict[str, Any]] = []
    ds_type = archives[0].dataset_type if archives else "unknown"

    for arc in sorted(archives, key=lambda a: a.period_label):
        verify_archive_checksum(Path(arc.local_zip_path), Path(arc.local_checksum_path))
        y, m = (int(x) for x in arc.period_label.split("-"))
        m_start, m_end, expected_bars = month_bounds_utc_ms(y, m)
        m_present: set[int] = set()
        prev_open: int | None = None

        with zipfile.ZipFile(arc.local_zip_path, "r") as zf:
            cname = [n for n in zf.namelist() if n.lower().endswith(".csv")][0]
            with zf.open(cname, "r") as raw_fh:
                for idx, cols in enumerate(csv.reader(io.TextIOWrapper(raw_fh, encoding="utf-8"))):
                    if not cols:
                        continue
                    if idx == 0 and cols[0].strip().lower() == "open_time":
                        continue
                    if len(cols) < 7:
                        raise ValueError(f"Malformed 5m aux kline row {idx} in {arc.filename}")
                    raw_rows += 1
                    open_ms = validate_epoch_ms(cols[0], "open_time")
                    close_ms = validate_epoch_ms(cols[6], "close_time")
                    if prev_open is not None and open_ms <= prev_open:
                        nonmono += 1
                    prev_open = open_ms
                    if open_ms % FIVE_MIN_MS != 0:
                        misaligned += 1
                        continue
                    if close_ms != open_ms + FIVE_MIN_MS - 1:
                        bad_close_time += 1
                        continue
                    try:
                        c_val = float(cols[4])
                    except ValueError:
                        invalid_val += 1
                        continue
                    if not math.isfinite(c_val) or (not allow_non_positive_close and c_val <= 0.0):
                        invalid_val += 1
                        continue
                    if open_ms in by_open:
                        if by_open[open_ms] == (close_ms, c_val):
                            dup_exact += 1
                        else:
                            raise ValueError(f"Conflicting duplicate {ds_type} at {stamp(open_ms)}")
                        continue
                    by_open[open_ms] = (close_ms, c_val)
                    if m_start <= open_ms < m_end:
                        m_present.add(open_ms)

        miss_cnt, miss_ivs = _find_missing_intervals(m_present, m_start, m_end)
        monthly_qa.append({
            "year_month": arc.period_label,
            "expected_bars": expected_bars,
            "valid_bars": len(m_present),
            "missing_bars": miss_cnt,
            "missing_intervals": miss_ivs,
        })

    qa = {
        "dataset_type": ds_type,
        "source_provenance": PROVENANCE_HISTORICAL_DEV,
        "availability_class": AVAILABILITY_CLASS_ASSUMED_LAG,
        "archive_count": len(archives),
        "raw_row_count": raw_rows,
        "unique_valid_bars": len(by_open),
        "total_expected_bars": sum(q["expected_bars"] for q in monthly_qa),
        "total_missing_bars": sum(q["missing_bars"] for q in monthly_qa),
        "duplicate_exact_count": dup_exact,
        "nonmonotonic_count": nonmono,
        "misaligned_5m_count": misaligned,
        "unexpected_close_time_count": bad_close_time,
        "invalid_value_count": invalid_val,
        "months_with_missing_bars": [q["year_month"] for q in monthly_qa if q["missing_bars"] > 0],
        "first_bar_open_utc": stamp(min(by_open)) if by_open else None,
        "last_bar_open_utc": stamp(max(by_open)) if by_open else None,
        "monthly_qa": monthly_qa,
    }
    return by_open, qa


def _parse_metrics_utc_ms(raw: str) -> int:
    s = raw.strip()
    dt = datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    return int(dt.timestamp() * 1000)


def load_metrics_oi_archives(
    archives: Sequence[DerivativesArchiveRecord],
    *,
    expected_symbol: str = "BTCUSDT",
) -> tuple[dict[int, tuple[float, float]], dict[str, Any]]:
    """Parse verified daily UM `metrics` OI ZIPs (5m period-end aggregated OI statistics).

    Distinct from native live `/fapi/v1/openInterest` (`um_oi_now`):
    - Preserves exact raw `sum_open_interest` (BTC contracts) and `sum_open_interest_value` (USDT).
    - Records period-end `create_time` in UTC epoch ms; NEVER treats it as a native first-seen timestamp.
    - Detects missing 5m bars, duplicates, stale runs (>=6 identical 5m OI readings), and large jumps.
    """
    by_ts: dict[int, tuple[float, float]] = {}
    raw_rows = 0
    dup_exact = 0
    nonmono = 0
    wrong_symbol = 0
    misaligned_5m = 0
    invalid_oi = 0
    total_missing_bars = 0
    days_with_missing_bars: list[dict[str, Any]] = []

    for arc in sorted(archives, key=lambda a: a.period_label):
        verify_archive_checksum(Path(arc.local_zip_path), Path(arc.local_checksum_path))
        day_dt = datetime.strptime(arc.period_label, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        day_start_ms = int(day_dt.timestamp() * 1000)
        day_end_ms = day_start_ms + DAY_MS
        day_present: set[int] = set()
        prev_ts: int | None = None

        with zipfile.ZipFile(arc.local_zip_path, "r") as zf:
            cname = [n for n in zf.namelist() if n.lower().endswith(".csv")][0]
            with zf.open(cname, "r") as raw_fh:
                for idx, cols in enumerate(csv.reader(io.TextIOWrapper(raw_fh, encoding="utf-8"))):
                    if not cols:
                        continue
                    if idx == 0 and cols[0].strip().lower() == "create_time":
                        continue
                    if len(cols) < 4:
                        raise ValueError(f"Malformed metrics row {idx} in {arc.filename}")
                    raw_rows += 1
                    ts_ms = _parse_metrics_utc_ms(cols[0])
                    if prev_ts is not None and ts_ms <= prev_ts:
                        nonmono += 1
                    prev_ts = ts_ms
                    sym = cols[1].strip()
                    if sym != expected_symbol:
                        wrong_symbol += 1
                        continue
                    if ts_ms % FIVE_MIN_MS != 0:
                        misaligned_5m += 1
                        continue
                    try:
                        oi_btc = float(cols[2].strip())
                        oi_usdt = float(cols[3].strip())
                    except ValueError:
                        invalid_oi += 1
                        continue
                    if not (math.isfinite(oi_btc) and math.isfinite(oi_usdt) and oi_btc > 0.0 and oi_usdt > 0.0):
                        invalid_oi += 1
                        continue
                    if ts_ms in by_ts:
                        if by_ts[ts_ms] == (oi_btc, oi_usdt):
                            dup_exact += 1
                        else:
                            raise ValueError(f"Conflicting duplicate metrics OI at {stamp(ts_ms)}")
                        continue
                    by_ts[ts_ms] = (oi_btc, oi_usdt)
                    if day_start_ms <= ts_ms < day_end_ms:
                        day_present.add(ts_ms)

        miss_cnt, miss_ivs = _find_missing_intervals(day_present, day_start_ms, day_end_ms)
        if miss_cnt > 0:
            total_missing_bars += miss_cnt
            days_with_missing_bars.append({
                "date": arc.period_label,
                "missing_bars": miss_cnt,
                "intervals": miss_ivs,
            })

    # Stale-run & large-jump diagnostics across contiguous 5m OI points
    ordered_ts = sorted(by_ts.keys())
    stale_runs: list[dict[str, Any]] = []
    large_5m_jumps: list[dict[str, Any]] = []
    run_len = 1
    run_start = ordered_ts[0] if ordered_ts else 0
    for i in range(1, len(ordered_ts)):
        t_prev, t_cur = ordered_ts[i - 1], ordered_ts[i]
        oi_prev, oi_cur = by_ts[t_prev][0], by_ts[t_cur][0]
        if t_cur - t_prev == FIVE_MIN_MS:
            if oi_cur == oi_prev:
                run_len += 1
            else:
                if run_len >= 6:
                    stale_runs.append({
                        "start_utc": stamp(run_start), "end_utc": stamp(t_prev),
                        "consecutive_bars": run_len, "oi_btc": oi_prev,
                    })
                run_len = 1
                run_start = t_cur
            dl = math.log(oi_cur / oi_prev)
            if abs(dl) >= 0.05:
                large_5m_jumps.append({
                    "utc": stamp(t_cur), "prev_oi_btc": oi_prev, "oi_btc": oi_cur,
                    "log_change_5m": round(dl, 6),
                })
        else:
            if run_len >= 6:
                stale_runs.append({
                    "start_utc": stamp(run_start), "end_utc": stamp(t_prev),
                    "consecutive_bars": run_len, "oi_btc": oi_prev,
                })
            run_len = 1
            run_start = t_cur
    if ordered_ts and run_len >= 6:
        stale_runs.append({
            "start_utc": stamp(run_start), "end_utc": stamp(ordered_ts[-1]),
            "consecutive_bars": run_len, "oi_btc": by_ts[ordered_ts[-1]][0],
        })

    qa = {
        "dataset_type": "metrics",
        "oi_semantics": "5M_PERIOD_END_AGGREGATED_STATISTICS_NOT_LIVE_SNAPSHOT",
        "oi_unit": "BTC_CONTRACTS_AND_USDT_NOTIONAL",
        "source_provenance": PROVENANCE_HISTORICAL_DEV,
        "availability_class": AVAILABILITY_CLASS_ASSUMED_LAG,
        "archive_count": len(archives),
        "raw_row_count": raw_rows,
        "unique_valid_points": len(by_ts),
        "total_expected_points": len(archives) * BARS_PER_DAY,
        "total_missing_points_in_loaded_days": total_missing_bars,
        "days_with_missing_bars_count": len(days_with_missing_bars),
        "days_with_missing_bars_sample": days_with_missing_bars[:20],
        "duplicate_exact_count": dup_exact,
        "nonmonotonic_count": nonmono,
        "wrong_symbol_count": wrong_symbol,
        "misaligned_5m_count": misaligned_5m,
        "invalid_oi_count": invalid_oi,
        "stale_runs_ge_30m_count": len(stale_runs),
        "stale_runs_sample": stale_runs[:10],
        "large_5m_jumps_ge_5pct_count": len(large_5m_jumps),
        "large_5m_jumps_sample": large_5m_jumps[:15],
        "first_point_utc": stamp(ordered_ts[0]) if ordered_ts else None,
        "last_point_utc": stamp(ordered_ts[-1]) if ordered_ts else None,
    }
    return by_ts, qa


# ---------------------------------------------------------------------------
# Causal N7 feature panel builder under explicit assumed availability lag
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class N7DevRow:
    decision_at: int
    feature_available_at: int | None
    target_start: int
    target_end: int
    target_observed_at: int | None
    horizon_days: int
    stream_id: str
    source_dataset_id: str
    source_provenance: str
    availability_class: str
    lag_scenario_id: str
    assumed_lag_ms: int
    price_row: ForecastRow
    features: dict[str, float | None]
    feature_statuses: dict[str, str]
    variant_readiness: dict[str, str]
    target_value: float | None
    target_status: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision_at": self.decision_at,
            "decision_at_utc": stamp(self.decision_at),
            "feature_available_at": self.feature_available_at,
            "feature_available_at_utc": stamp(self.feature_available_at) if self.feature_available_at else None,
            "target_start": self.target_start,
            "target_start_utc": stamp(self.target_start),
            "target_end": self.target_end,
            "target_end_utc": stamp(self.target_end),
            "target_observed_at": self.target_observed_at,
            "target_observed_at_utc": stamp(self.target_observed_at) if self.target_observed_at else None,
            "horizon_days": self.horizon_days,
            "stream_id": self.stream_id,
            "source_dataset_id": self.source_dataset_id,
            "source_provenance": self.source_provenance,
            "availability_class": self.availability_class,
            "lag_scenario_id": self.lag_scenario_id,
            "assumed_lag_ms": self.assumed_lag_ms,
            "features": dict(self.features),
            "feature_statuses": dict(self.feature_statuses),
            "variant_readiness": dict(self.variant_readiness),
            "target_value": self.target_value,
            "target_status": self.target_status,
        }


def build_n7_derivatives_panel(
    price_rows: Sequence[ForecastRow],
    *,
    funding_by_slot: dict[int, tuple[int, float, int]],
    mark_by_open: dict[int, tuple[int, float]],
    index_by_open: dict[int, tuple[int, float]],
    premium_by_open: dict[int, tuple[int, float]],
    metrics_oi_by_ts: dict[int, tuple[float, float]],
    lag_scenario_id: str,
    assumed_lag_ms: int,
) -> list[N7DevRow]:
    """Attach strictly causal historical Funding/Basis/OI features under `event_end + assumed_lag <= decision_at`."""
    if assumed_lag_ms < 0:
        raise ValueError("assumed_lag_ms must be non-negative")

    # Pre-sort event keys for O(log N) lookup
    fund_slots_sorted = sorted(funding_by_slot.keys())
    fund_calc_times = [funding_by_slot[s][0] for s in fund_slots_sorted]
    earliest_fund = fund_calc_times[0] if fund_calc_times else None
    earliest_mark = min(mark_by_open) if mark_by_open else None
    earliest_index = min(index_by_open) if index_by_open else None
    earliest_prem = min(premium_by_open) if premium_by_open else None
    earliest_oi = min(metrics_oi_by_ts) if metrics_oi_by_ts else None

    out: list[N7DevRow] = []
    for pr in sorted(price_rows, key=lambda r: r.decision_at):
        if pr.source_provenance != PROVENANCE_HISTORICAL_DEV:
            raise ValueError(
                f"N7 historical derivatives panel requires {PROVENANCE_HISTORICAL_DEV}, got {pr.source_provenance}"
            )
        if pr.target_start < pr.decision_at:
            raise ValueError(
                f"Causal boundary violated: target_start ({stamp(pr.target_start)}) < decision_at ({stamp(pr.decision_at)})"
            )

        dec = pr.decision_at
        max_event_end = dec - assumed_lag_ms

        feats: dict[str, float | None] = {k: None for k in N7_VARIANT_FEATURES[VARIANT_B2]}
        f_st: dict[str, str] = {}
        avail_times: list[int] = []

        # 1. Price features (exact frozen N6 B2 features)
        for k, win in (("rv_1d", "1d"), ("rv_7d", "7d"), ("rv_30d", "30d")):
            feats[k] = pr.features.get(k)
            f_st[k] = pr.feature_statuses.get(win, FEATURE_NOT_READY_INSUFFICIENT_HISTORY)
        if pr.feature_available_at is not None:
            avail_times.append(pr.feature_available_at)

        # 2. Historical Funding features: strict `calc_time + assumed_lag_ms <= decision_at`
        idx_f = bisect_right(fund_calc_times, max_event_end) - 1
        if idx_f < 0:
            st_miss = FEATURE_NOT_READY_INSUFFICIENT_HISTORY if earliest_fund is None or earliest_fund > max_event_end else FEATURE_NOT_READY_COVERAGE_GAP
            for k in ("funding_settled_latest", "funding_settled_lag1", "funding_settled_abs_latest", "funding_settled_avg_1d", "funding_settled_change_1"):
                f_st[k] = st_miss
        else:
            slot_0 = fund_slots_sorted[idx_f]
            c0, r0, _ = funding_by_slot[slot_0]
            assert c0 + assumed_lag_ms <= dec
            feats["funding_settled_latest"] = r0
            feats["funding_settled_abs_latest"] = abs(r0)
            f_st["funding_settled_latest"] = FEATURE_READY
            f_st["funding_settled_abs_latest"] = FEATURE_READY
            avail_times.append(c0 + assumed_lag_ms)

            slot_1 = slot_0 - EIGHT_HOUR_MS
            slot_2 = slot_0 - 2 * EIGHT_HOUR_MS
            if slot_1 in funding_by_slot and funding_by_slot[slot_1][0] <= max_event_end:
                r1 = funding_by_slot[slot_1][1]
                feats["funding_settled_lag1"] = r1
                feats["funding_settled_change_1"] = r0 - r1
                f_st["funding_settled_lag1"] = FEATURE_READY
                f_st["funding_settled_change_1"] = FEATURE_READY
            else:
                st1 = FEATURE_NOT_READY_INSUFFICIENT_HISTORY if (earliest_fund is None or slot_1 < earliest_fund) else FEATURE_NOT_READY_COVERAGE_GAP
                f_st["funding_settled_lag1"] = st1
                f_st["funding_settled_change_1"] = st1

            if (
                slot_1 in funding_by_slot and funding_by_slot[slot_1][0] <= max_event_end
                and slot_2 in funding_by_slot and funding_by_slot[slot_2][0] <= max_event_end
            ):
                r2 = funding_by_slot[slot_2][1]
                feats["funding_settled_avg_1d"] = (r0 + funding_by_slot[slot_1][1] + r2) / 3.0
                f_st["funding_settled_avg_1d"] = FEATURE_READY
            else:
                st3 = FEATURE_NOT_READY_INSUFFICIENT_HISTORY if (earliest_fund is None or slot_2 < earliest_fund) else FEATURE_NOT_READY_COVERAGE_GAP
                f_st["funding_settled_avg_1d"] = st3

        # 3. 5m Basis & Premium features: latest 5m bar with `close_time <= max_event_end`
        # Since close_time = open_time + FIVE_MIN_MS - 1, bar is eligible iff open_time <= max_event_end - (FIVE_MIN_MS - 1)
        latest_bar_open = ((max_event_end - (FIVE_MIN_MS - 1)) // FIVE_MIN_MS) * FIVE_MIN_MS
        if latest_bar_open in mark_by_open and latest_bar_open in index_by_open:
            m_close_t, m_px = mark_by_open[latest_bar_open]
            i_close_t, i_px = index_by_open[latest_bar_open]
            assert m_close_t + assumed_lag_ms <= dec and i_close_t + assumed_lag_ms <= dec
            feats["perp_mark_index_basis_bps"] = 10_000.0 * (m_px - i_px) / i_px
            f_st["perp_mark_index_basis_bps"] = FEATURE_READY
            avail_times.append(max(m_close_t, i_close_t) + assumed_lag_ms)
        else:
            insuff = (
                earliest_mark is None or earliest_index is None
                or latest_bar_open < earliest_mark or latest_bar_open < earliest_index
            )
            f_st["perp_mark_index_basis_bps"] = FEATURE_NOT_READY_INSUFFICIENT_HISTORY if insuff else FEATURE_NOT_READY_COVERAGE_GAP

        if latest_bar_open in premium_by_open:
            p_close_t, p_val = premium_by_open[latest_bar_open]
            assert p_close_t + assumed_lag_ms <= dec
            feats["premium_index_close_bps"] = 10_000.0 * p_val
            f_st["premium_index_close_bps"] = FEATURE_READY
            avail_times.append(p_close_t + assumed_lag_ms)
        else:
            insuff = earliest_prem is None or latest_bar_open < earliest_prem
            f_st["premium_index_close_bps"] = FEATURE_NOT_READY_INSUFFICIENT_HISTORY if insuff else FEATURE_NOT_READY_COVERAGE_GAP

        prem_start_open = latest_bar_open - (BARS_PER_DAY - 1) * FIVE_MIN_MS
        if earliest_prem is None or prem_start_open < earliest_prem:
            f_st["premium_index_avg_1d_bps"] = FEATURE_NOT_READY_INSUFFICIENT_HISTORY
        else:
            prem_vals: list[float] = []
            for j in range(BARS_PER_DAY):
                t_bar = prem_start_open + j * FIVE_MIN_MS
                if t_bar not in premium_by_open:
                    prem_vals = []
                    break
                prem_vals.append(10_000.0 * premium_by_open[t_bar][1])
            if len(prem_vals) == BARS_PER_DAY:
                feats["premium_index_avg_1d_bps"] = sum(prem_vals) / float(BARS_PER_DAY)
                f_st["premium_index_avg_1d_bps"] = FEATURE_READY
            else:
                f_st["premium_index_avg_1d_bps"] = FEATURE_NOT_READY_COVERAGE_GAP

        # 4. Historical OI metrics (5m period-end `create_time <= max_event_end`)
        latest_oi_ts = (max_event_end // FIVE_MIN_MS) * FIVE_MIN_MS
        if latest_oi_ts in metrics_oi_by_ts:
            oi_now = metrics_oi_by_ts[latest_oi_ts][0]
            assert latest_oi_ts + assumed_lag_ms <= dec
            feats["oi_log_level"] = math.log(oi_now)
            f_st["oi_log_level"] = FEATURE_READY
            avail_times.append(latest_oi_ts + assumed_lag_ms)

            for fname, delta_ms in (
                ("oi_log_change_1h", HOUR_MS),
                ("oi_log_change_1d", DAY_MS),
                ("oi_log_change_7d", 7 * DAY_MS),
            ):
                t_prev = latest_oi_ts - delta_ms
                if t_prev in metrics_oi_by_ts:
                    feats[fname] = math.log(oi_now / metrics_oi_by_ts[t_prev][0])
                    f_st[fname] = FEATURE_READY
                else:
                    st_oi = FEATURE_NOT_READY_INSUFFICIENT_HISTORY if (earliest_oi is None or t_prev < earliest_oi) else FEATURE_NOT_READY_COVERAGE_GAP
                    f_st[fname] = st_oi
        else:
            st_oi = FEATURE_NOT_READY_INSUFFICIENT_HISTORY if (earliest_oi is None or latest_oi_ts < earliest_oi) else FEATURE_NOT_READY_COVERAGE_GAP
            for fname in N7_OI_FEATURES:
                f_st[fname] = st_oi

        feat_avail_at = max(avail_times) if avail_times else None
        if feat_avail_at is not None and feat_avail_at > dec:
            raise AssertionError("PIT violation: feature_available_at exceeded decision_at")

        # Per-variant strict fail-closed readiness
        var_ready: dict[str, str] = {}
        for vid, req in N7_VARIANT_FEATURES.items():
            sts = [f_st[k] for k in req]
            if all(s == FEATURE_READY for s in sts):
                var_ready[vid] = FEATURE_READY
            elif FEATURE_NOT_READY_COVERAGE_GAP in sts:
                var_ready[vid] = FEATURE_NOT_READY_COVERAGE_GAP
            else:
                var_ready[vid] = FEATURE_NOT_READY_INSUFFICIENT_HISTORY

        out.append(
            N7DevRow(
                decision_at=dec,
                feature_available_at=feat_avail_at,
                target_start=pr.target_start,
                target_end=pr.target_end,
                target_observed_at=pr.target_observed_at,
                horizon_days=pr.horizon_days,
                stream_id=pr.stream_id,
                source_dataset_id=pr.source_dataset_id,
                source_provenance=PROVENANCE_HISTORICAL_DEV,
                availability_class=AVAILABILITY_CLASS_ASSUMED_LAG,
                lag_scenario_id=lag_scenario_id,
                assumed_lag_ms=assumed_lag_ms,
                price_row=pr,
                features=feats,
                feature_statuses=f_st,
                variant_readiness=var_ready,
                target_value=pr.target_value,
                target_status=FEATURE_READY if pr.target_value is not None else pr.coverage_status,
            )
        )
    return out


# ---------------------------------------------------------------------------
# Fixed N7 DEV variant model & paired expanding fold evaluator
# ---------------------------------------------------------------------------

class _N7LinearVariantModel:
    """Train-standardized deterministic Ridge model for N7_B1 / N7_B2 (matches N4 ComparativeArmModel)."""

    def __init__(self, variant_id: str, *, ridge_alpha: float = 1e-4, forecast_floor: float = DEFAULT_FORECAST_FLOOR):
        if variant_id not in (VARIANT_B1, VARIANT_B2):
            raise ValueError(f"Expected B1 or B2 variant_id, got {variant_id}")
        self.variant_id = variant_id
        self.feature_names = N7_VARIANT_FEATURES[variant_id]
        self.ridge_alpha = float(ridge_alpha)
        self.forecast_floor = float(forecast_floor)
        self.feature_means: dict[str, float] = {}
        self.feature_stds: dict[str, float] = {}
        self.coefficients: dict[str, float] = {}
        self.n_train_rows: int = 0
        self.fitted: bool = False

    def fit(self, train_rows: Sequence[N7DevRow]) -> "_N7LinearVariantModel":
        valid = [
            r for r in train_rows
            if r.target_value is not None and math.isfinite(r.target_value) and r.target_value > 0.0
            and r.target_observed_at is not None
            and r.variant_readiness.get(self.variant_id) == FEATURE_READY
            and all(r.features.get(k) is not None and math.isfinite(float(r.features[k])) for k in self.feature_names)
        ]
        if len(valid) < 2:
            raise ValueError(f"{self.variant_id} requires >= 2 valid mature training rows, got {len(valid)}")
        n = len(valid)
        means: dict[str, float] = {}
        stds: dict[str, float] = {}
        for k in self.feature_names:
            col = [float(r.features[k]) for r in valid]
            mu = sum(col) / float(n)
            sd = math.sqrt(sum((v - mu) ** 2 for v in col) / float(n))
            means[k] = mu
            stds[k] = sd if sd > 1e-15 else 1.0
        x_std = [[(float(r.features[k]) - means[k]) / stds[k] for k in self.feature_names] for r in valid]
        y_vals = [float(r.target_value) for r in valid]
        alpha = max(self.ridge_alpha, DEFAULT_RIDGE_EPS) if n <= len(self.feature_names) else self.ridge_alpha
        beta = _fit_ols_deterministic(x_std, y_vals, ridge_alpha=alpha)

        self.feature_means = means
        self.feature_stds = stds
        self.coefficients = {"intercept": float(beta[0])}
        for name, val in zip(self.feature_names, beta[1:]):
            self.coefficients[name] = float(val)
        ys = sorted(y_vals)
        self.forecast_floor = max(DEFAULT_FORECAST_FLOOR, _quantile_sorted(ys, 0.01))
        self.n_train_rows = n
        self.fitted = True
        return self

    def predict(self, rows: Sequence[N7DevRow]) -> list[ForecastPrediction]:
        out: list[ForecastPrediction] = []
        for r in rows:
            st = r.variant_readiness.get(self.variant_id, FEATURE_NOT_READY_INSUFFICIENT_HISTORY)
            if st != FEATURE_READY or any(r.features.get(k) is None for k in self.feature_names):
                out.append(ForecastPrediction(self.variant_id, r.decision_at, r.horizon_days, r.stream_id, None, None, st))
                continue
            raw = self.coefficients["intercept"] + sum(
                self.coefficients[k] * ((float(r.features[k]) - self.feature_means[k]) / self.feature_stds[k])
                for k in self.feature_names
            )
            pred = max(raw, self.forecast_floor)
            out.append(
                ForecastPrediction(
                    self.variant_id, r.decision_at, r.horizon_days, r.stream_id,
                    raw, pred, FEATURE_READY, clamped=(pred != raw),
                )
            )
        return out

    def fingerprint(self) -> str:
        payload = {
            "variant_id": self.variant_id,
            "feature_names": list(self.feature_names),
            "ridge_alpha": self.ridge_alpha,
            "forecast_floor": self.forecast_floor,
            "n_train_rows": self.n_train_rows,
            "feature_means": self.feature_means,
            "feature_stds": self.feature_stds,
            "coefficients": self.coefficients,
        }
        return hashlib.sha256(canonical(payload)).hexdigest()


def _compare_pair_matched(
    rows: Sequence[N7DevRow],
    base_preds: Sequence[ForecastPrediction],
    aug_preds: Sequence[ForecastPrediction],
    *,
    contrast_id: str,
    base_floor: float,
    aug_floor: float,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Recompute base and aug strictly on identical matched eligible timestamps."""
    matched_idx: list[int] = []
    base_only = 0
    aug_only = 0
    target_excl = 0

    for i, (r, bp, ap) in enumerate(zip(rows, base_preds, aug_preds)):
        if r.target_value is None or not math.isfinite(r.target_value) or r.target_value <= 0.0:
            target_excl += 1
            continue
        b_ok = bp.status == FEATURE_READY and bp.prediction is not None and math.isfinite(bp.prediction)
        a_ok = ap.status == FEATURE_READY and ap.prediction is not None and math.isfinite(ap.prediction)
        if b_ok and a_ok:
            matched_idx.append(i)
        elif b_ok:
            base_only += 1
        elif a_ok:
            aug_only += 1

    m_price_rows = [rows[i].price_row for i in matched_idx]
    m_base_preds = [base_preds[i] for i in matched_idx]
    m_aug_preds = [aug_preds[i] for i in matched_idx]

    base_ev = evaluate_forecasts(m_price_rows, m_base_preds, forecast_floor=base_floor)
    aug_ev = evaluate_forecasts(m_price_rows, m_aug_preds, forecast_floor=aug_floor)

    paired_records: list[dict[str, Any]] = []
    for r_n7, bp, ap in zip((rows[i] for i in matched_idx), m_base_preds, m_aug_preds):
        y = float(r_n7.target_value)
        yb = float(bp.prediction)
        ya = float(ap.prediction)
        ql_b = qlike_loss(y, yb, forecast_floor=base_floor)
        ql_a = qlike_loss(y, ya, forecast_floor=aug_floor)
        mse_b = (yb - y) ** 2
        mse_a = (ya - y) ** 2
        mae_b = abs(yb - y)
        mae_a = abs(ya - y)
        paired_records.append({
            "contrast_id": contrast_id,
            "lag_scenario_id": r_n7.lag_scenario_id,
            "horizon_days": r_n7.horizon_days,
            "decision_at": r_n7.decision_at,
            "decision_at_utc": stamp(r_n7.decision_at),
            "target_value": y,
            "base_prediction": yb,
            "aug_prediction": ya,
            "base_qlike": ql_b,
            "aug_qlike": ql_a,
            "qlike_diff_aug_minus_base": ql_a - ql_b,
            "mse_diff_aug_minus_base": mse_a - mse_b,
            "mae_diff_aug_minus_base": mae_a - mae_b,
        })

    n = len(paired_records)
    summary = {
        "contrast_id": contrast_id,
        "requested_count": len(rows),
        "matched_count": n,
        "excluded_target_not_ready": target_excl,
        "excluded_base_only": base_only,
        "excluded_aug_only": aug_only,
        "base_qlike": base_ev.qlike,
        "aug_qlike": aug_ev.qlike,
        "qlike_diff_aug_minus_base": (aug_ev.qlike - base_ev.qlike) if (n and base_ev.qlike is not None and aug_ev.qlike is not None) else None,
        "qlike_improvement_base_minus_aug": (base_ev.qlike - aug_ev.qlike) if (n and base_ev.qlike is not None and aug_ev.qlike is not None) else None,
        "base_mse": base_ev.mse,
        "aug_mse": aug_ev.mse,
        "mse_diff_aug_minus_base": (aug_ev.mse - base_ev.mse) if (n and base_ev.mse is not None and aug_ev.mse is not None) else None,
        "base_mae": base_ev.mae,
        "aug_mae": aug_ev.mae,
        "mae_diff_aug_minus_base": (aug_ev.mae - base_ev.mae) if (n and base_ev.mae is not None and aug_ev.mae is not None) else None,
        "base_clamped_count": sum(1 for p in m_base_preds if p.clamped),
        "aug_clamped_count": sum(1 for p in m_aug_preds if p.clamped),
        "aug_non_positive_raw_count": sum(1 for p in m_aug_preds if p.raw_prediction is not None and p.raw_prediction <= 0.0),
        "confirmatory_test_executed": False,
        "auto_promoted": False,
    }
    return summary, paired_records


def evaluate_n7_paired_dev(
    n7_rows: Sequence[N7DevRow],
    *,
    fold_specs: Sequence[dict[str, Any]],
    embargo_days: int | None = None,
    ridge_alpha: float = 1e-4,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run expanding chronological DEV folds comparing N7_B1 & N7_B2 against frozen N6 B2_Pure_HAR_RV."""
    if not n7_rows:
        raise ValueError("Cannot evaluate N7 DEV on empty panel")
    ordered = sorted(n7_rows, key=lambda r: r.decision_at)
    horizon = ordered[0].horizon_days
    emb = horizon if embargo_days is None else embargo_days
    lag_id = ordered[0].lag_scenario_id

    price_rows_all = [r.price_row for r in ordered]
    n7_by_dec = {r.decision_at: r for r in ordered}

    fold_reports: list[dict[str, Any]] = []
    pooled_eval_rows: list[N7DevRow] = []
    pooled_preds: dict[str, list[ForecastPrediction]] = {VARIANT_A: [], VARIANT_B1: [], VARIANT_B2: []}
    pooled_floors: dict[str, list[float]] = {VARIANT_A: [], VARIANT_B1: [], VARIANT_B2: []}

    for spec in fold_specs:
        cutoff = int(spec["train_cutoff_ms"])
        ev_end = int(spec["eval_end_ms"]) if spec.get("eval_end_ms") is not None else None
        tr_p, purged_p, ev_p_all = purged_chronological_split(price_rows_all, train_cutoff_ms=cutoff, embargo_days=emb)
        ev_p = [r for r in ev_p_all if (ev_end is None or r.decision_at <= ev_end)]
        tr_n7 = [n7_by_dec[r.decision_at] for r in tr_p]
        ev_n7 = [n7_by_dec[r.decision_at] for r in ev_p]

        # Strict maturity invariant check
        for tr in tr_n7:
            if tr.target_end > cutoff or tr.target_observed_at is None or tr.target_observed_at > cutoff:
                raise AssertionError("Training label maturity violated in N7 expanding DEV fold")

        # Fit frozen N6 B2_Pure_HAR_RV (VARIANT_A) strictly on mature training price_rows
        mdl_a = PureHARRVModel().fit(tr_p)
        preds_a = mdl_a.predict(ev_p)

        mdl_b1 = _N7LinearVariantModel(VARIANT_B1, ridge_alpha=ridge_alpha).fit(tr_n7)
        preds_b1 = mdl_b1.predict(ev_n7)

        mdl_b2 = _N7LinearVariantModel(VARIANT_B2, ridge_alpha=ridge_alpha).fit(tr_n7)
        preds_b2 = mdl_b2.predict(ev_n7)

        preds_map = {VARIANT_A: preds_a, VARIANT_B1: preds_b1, VARIANT_B2: preds_b2}
        floor_map = {
            VARIANT_A: mdl_a.forecast_floor,
            VARIANT_B1: mdl_b1.forecast_floor,
            VARIANT_B2: mdl_b2.forecast_floor,
        }

        fold_contrasts = {}
        for cid, b_id, a_id, _ in N7_CONTRASTS:
            csum, _ = _compare_pair_matched(
                ev_n7, preds_map[b_id], preds_map[a_id],
                contrast_id=cid, base_floor=floor_map[b_id], aug_floor=floor_map[a_id],
            )
            fold_contrasts[cid] = csum

        pooled_eval_rows.extend(ev_n7)
        for vid in (VARIANT_A, VARIANT_B1, VARIANT_B2):
            pooled_preds[vid].extend(preds_map[vid])
            pooled_floors[vid].append(floor_map[vid])

        fold_reports.append({
            "fold_id": spec["fold_id"],
            "train_cutoff_utc": stamp(cutoff),
            "train_start_utc": stamp(tr_n7[0].decision_at) if tr_n7 else None,
            "train_end_utc": stamp(tr_n7[-1].decision_at) if tr_n7 else None,
            "eval_start_utc": stamp(ev_n7[0].decision_at) if ev_n7 else None,
            "eval_end_utc": stamp(ev_n7[-1].decision_at) if ev_n7 else None,
            "n_mature_train_total": len(tr_n7),
            "n_purged": len(purged_p),
            "n_eval_requested": len(ev_n7),
            "train_rows_used": {
                VARIANT_A: mdl_a.n_train_rows,
                VARIANT_B1: mdl_b1.n_train_rows,
                VARIANT_B2: mdl_b2.n_train_rows,
            },
            "model_fingerprints": {
                VARIANT_A: mdl_a.model_fingerprint(),
                VARIANT_B1: mdl_b1.fingerprint(),
                VARIANT_B2: mdl_b2.fingerprint(),
            },
            "contrasts": fold_contrasts,
        })

    pooled_contrasts: dict[str, Any] = {}
    all_paired_records: list[dict[str, Any]] = []
    for cid, b_id, a_id, desc in N7_CONTRASTS:
        csum, recs = _compare_pair_matched(
            pooled_eval_rows, pooled_preds[b_id], pooled_preds[a_id],
            contrast_id=cid,
            base_floor=min(pooled_floors[b_id]) if pooled_floors[b_id] else DEFAULT_FORECAST_FLOOR,
            aug_floor=min(pooled_floors[a_id]) if pooled_floors[a_id] else DEFAULT_FORECAST_FLOOR,
        )
        csum["description"] = desc
        pooled_contrasts[cid] = csum
        all_paired_records.extend(recs)

    # Feature-level readiness attrition across eval dates
    attrition: dict[str, dict[str, int]] = {}
    for k in N7_VARIANT_FEATURES[VARIANT_B2]:
        counts: dict[str, int] = {}
        for r in pooled_eval_rows:
            st = r.feature_statuses.get(k, "UNKNOWN")
            counts[st] = counts.get(st, 0) + 1
        attrition[k] = counts

    report = {
        "evaluation_class": "HISTORICAL_DEV_EXPLORATORY_ONLY",
        "source_provenance": PROVENANCE_HISTORICAL_DEV,
        "availability_class": AVAILABILITY_CLASS_ASSUMED_LAG,
        "historical_native_pit": False,
        "lag_scenario_id": lag_id,
        "assumed_lag_ms": ordered[0].assumed_lag_ms,
        "horizon_days": horizon,
        "embargo_days": emb,
        "ridge_alpha": ridge_alpha,
        "confirmatory_tests_executed": False,
        "independent_oos": False,
        "auto_promoted_model": None,
        "variant_features": {k: list(v) for k, v in N7_VARIANT_FEATURES.items()},
        "fold_count": len(fold_reports),
        "pooled_eval_requested": len(pooled_eval_rows),
        "feature_coverage_attrition_eval": attrition,
        "pooled_contrasts": pooled_contrasts,
        "folds": fold_reports,
    }
    return report, all_paired_records


def export_n7_paired_differentials_jsonl(
    records: Sequence[dict[str, Any]],
    output_path: Path | str,
    *,
    forbidden_evidence_roots: Sequence[Path | str] = (),
) -> dict[str, Any]:
    out = Path(output_path).resolve()
    _guard_outside_evidence_roots(out.parent, forbidden_evidence_roots)
    out.parent.mkdir(parents=True, exist_ok=True)
    raw = b"".join(canonical(r) + b"\n" for r in records)
    out.write_bytes(raw)
    return {
        "path": str(out),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "byte_size": len(raw),
        "row_count": len(records),
    }
