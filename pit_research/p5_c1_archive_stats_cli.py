"""P5-C1-B offline local checksum-first historical risk pilot; stdout JSON only.

No Native-PIT, HAR-RV, P4, exchange network or trading I/O.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path

from .archive_verified import BAR_MS, parse_official_checksum

from .p5_c_historical_stats import (
    calculate_archive_only_statistics, load_historical_archive_periods,
)
from .risk_contract import Horizon, parse_utc_iso_to_ms, format_utc_ms


def _rehash_source_receipts(root: Path, periods: tuple) -> list[dict]:
    """Rehash both ZIP and named CHECKSUM after B1 parsing, offline only.

    The expected Binance URL is source identity metadata, NOT evidence this
    operator actually downloaded bytes from the remote website.
    """
    root = root.resolve(strict=True)
    receipts = []
    for p in periods:
        period = (f"{p.year:04d}-{p.month:02d}" if p.day is None
                  else f"{p.year:04d}-{p.month:02d}-{p.day:02d}")
        kind = "monthly" if p.day is None else "daily"
        filename = f"BTCUSDT-5m-{period}.zip"
        zip_path = (root / kind / filename).resolve(strict=True)
        checksum_path = (root / kind / (filename + ".CHECKSUM")).resolve(strict=True)
        if not zip_path.is_relative_to(root) or not checksum_path.is_relative_to(root):
            raise ValueError("Source receipt path escapes verified archive root")
        zip_stat_before, checksum_stat_before = zip_path.stat(), checksum_path.stat()
        real_sha = sha256(zip_path.read_bytes()).hexdigest()
        checksum_bytes = checksum_path.read_bytes()
        checksum_sha = sha256(checksum_bytes).hexdigest()
        stated_sha, stated_name = parse_official_checksum(checksum_bytes.decode("utf-8"))
        if (real_sha != p.zip_sha256 or stated_sha != real_sha
            or stated_name != filename):
            raise ValueError(f"Archive or checksum changed after verified load: {period}")
        zip_stat_after, checksum_stat_after = zip_path.stat(), checksum_path.stat()
        if ((zip_stat_before.st_size, zip_stat_before.st_mtime_ns)
            != (zip_stat_after.st_size, zip_stat_after.st_mtime_ns)
            or (checksum_stat_before.st_size, checksum_stat_before.st_mtime_ns)
            != (checksum_stat_after.st_size, checksum_stat_after.st_mtime_ns)):
            raise ValueError(f"Archive source changed during receipt collection: {period}")
        receipts.append({
            "period": period,
            "relative_zip": (Path(kind) / filename).as_posix(),
            "relative_checksum": (Path(kind) / (filename + ".CHECKSUM")).as_posix(),
            "zip_sha256_rehashed": real_sha,
            "checksum_sha256": checksum_sha,
            "checksum_declared_name": stated_name,
            "checksum_declared_zip_sha256": stated_sha,
            "zip_size_bytes": zip_stat_after.st_size,
            "zip_mtime_ns": zip_stat_after.st_mtime_ns,
            "checksum_size_bytes": checksum_stat_after.st_size,
            "checksum_mtime_ns": checksum_stat_after.st_mtime_ns,
            "official_download_url_expected": (
                f"https://data.binance.vision/data/futures/um/{kind}/klines/"
                f"BTCUSDT/5m/{filename}"
            ),
            "actual_download_url_and_timestamp_receipt": "OPERATOR_SEPARATE_RECEIPT_REQUIRED",
        })
    return receipts


def _assess_pinned_50d_pilot(periods: tuple, results: dict) -> dict:
    """Deterministic field gate for exact Nov01-Dec20 complete history."""
    failures = []
    expected_end = int(datetime(2026, 12, 21, tzinfo=timezone.utc).timestamp() * 1000)
    expected_start = int(datetime(2026, 11, 1, tzinfo=timezone.utc).timestamp() * 1000)
    if len(periods) != 21:
        failures.append("REQUIRED_21_PERIODS_NOT_PRESENT")
    for h in ("24H", "72H"):
        result = results[h]
        if result["requested_archive_cutoff_ms"] != expected_end:
            failures.append(h + "_WRONG_ARCHIVE_CUTOFF")
        if (result["archive_input_bar_count"] != 14_400
            or result["archive_first_open_ms"] != expected_start
            or result["archive_last_closed_open_ms"] != expected_end - BAR_MS
            or result["archive_last_closed_close_ms"] != expected_end - 1
            or result["source_archive_gap_count"] != 0
            or result["source_boundary_missing_bars"] != 0):
            failures.append(h + "_ARCHIVE_COUNT_OR_BOUNDARY_INVALID")
        if (result["metric_window_bar_count"] != 8_641
            or result["metric_window_missing_bars"] != 0
            or result["ewma"]["status"] != "BASELINE_ONLY"):
            failures.append(h + "_EWMA_30D_GATE_INVALID")
    expected_exc = {"24H": ("VALID", 49), "72H": ("INSUFFICIENT_DATA", 16)}
    for h, (status, n) in expected_exc.items():
        ex = results[h]["historical_excursion"]
        if (ex.get("status") != status
            or ex.get("effective_non_overlapping_count") != n):
            failures.append(h + "_EXCURSION_MATURITY_INVALID")
    return {
        "verdict": "PASS_PINNED_50D_SOURCE_WINDOW" if not failures else "FAIL_PINNED_50D_SOURCE_WINDOW",
        "failures": failures,
        "expected_archive_zip_count": 21,
        "expected_5m_bar_count": 14_400,
        "expected_first_open_ms": expected_start,
        "expected_last_close_ms": expected_end - 1,
        "expected_30d_ewma_bars": 8_641,
        "expected_nonoverlap_windows": {"24H": 49, "72H": 16},
        "native_overlap_first_seen_validation": "NOT_PERFORMED",
    }


def _date(value: str, fmt: str) -> tuple[int, ...]:
    try:
        d = datetime.strptime(value, fmt).replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise ValueError(f"Invalid UTC source date: {value}") from exc
    if d.strftime(fmt) != value:
        raise ValueError(f"Non-canonical archive date: {value}")
    return (d.year, d.month) if fmt == "%Y-%m" else (d.year, d.month, d.day)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Offline P5-C1-B exact USD-M BTCUSDT historical descriptive stats, no Native-PIT"
    )
    parser.add_argument("--archive-root", type=Path, required=True)
    parser.add_argument("--native-pit-root", type=Path, required=True,
                        help="Safety-only exclusion path; never read or open it")
    parser.add_argument("--monthly", required=True, help="e.g. 2026-11")
    parser.add_argument("--daily-start", required=True, help="e.g. 2026-12-01")
    parser.add_argument("--daily-end", required=True, help="e.g. 2026-12-20")
    parser.add_argument("--archive-cutoff-utc", required=True,
                        help="Explicit historical cutoff e.g. 2026-12-21T00:00:00Z")
    args = parser.parse_args(argv)

    a = args.archive_root.expanduser().resolve()
    n = args.native_pit_root.expanduser().resolve()
    if a == n or a in n.parents or n in a.parents:
        parser.error("Archive root cannot overlap Native-PIT evidence root")
    try:
        month = _date(args.monthly, "%Y-%m")
        start = _date(args.daily_start, "%Y-%m-%d")
        end = _date(args.daily_end, "%Y-%m-%d")
        cutoff = parse_utc_iso_to_ms(args.archive_cutoff_utc)
        expected_cutoff = int(datetime(2026, 12, 21, tzinfo=timezone.utc).timestamp() * 1000)
        if (month != (2026, 11) or start != (2026, 12, 1)
            or end != (2026, 12, 20) or cutoff != expected_cutoff):
            raise ValueError("This C1-B field CLI only authorizes the pinned Nov2026 + Dec01..20 source window")
        periods = load_historical_archive_periods(
            a, monthly_year=month[0], monthly_month=month[1],
            daily_start=start, daily_end=end, archive_cutoff_ms=cutoff,
        )
        results = {
            h.value: calculate_archive_only_statistics(
                periods, archive_cutoff_ms=cutoff, horizon=h,
            ) for h in (Horizon.H24, Horizon.H72)
        }
        receipts = _rehash_source_receipts(a, periods)
        field_gate = _assess_pinned_50d_pilot(periods, results)
    except (OSError, ValueError, AssertionError) as exc:
        parser.exit(2, f"P5-C1-B fail closed: {exc}\n")
    print(json.dumps({
        "schema_version": "besttime-p5-c1b-offline-report-v1",
        "archive_cutoff_utc": format_utc_ms(cutoff),
        "source_identity": "binance_um/usd_m_perpetual/BTCUSDT/5m/trade",
        "source_integrity": "LOCAL_CHECKSUM_VERIFIED_REHASHED_OFFLINE_OPERATOR_RECEIPT_SEPARATE",
        "source_receipts": receipts,
        "pinned_field_gate": field_gate,
        "native_pit_access": "NONE",
        "har_rv_outcomes_access": "NONE",
        "live_trading": "DISABLED",
        "p2_p4_integration": "NOT_AUTHORIZED",
        "horizons": results,
    }, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if not field_gate["failures"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
