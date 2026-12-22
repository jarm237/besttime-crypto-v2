"""P5-C1-B offline local checksum-first historical risk pilot; stdout JSON only.

No Native-PIT, HAR-RV, P4, exchange network or trading I/O.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from .p5_c_historical_stats import (
    calculate_archive_only_statistics, load_historical_archive_periods,
)
from .risk_contract import Horizon, parse_utc_iso_to_ms, format_utc_ms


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
        periods = load_historical_archive_periods(
            a, monthly_year=month[0], monthly_month=month[1],
            daily_start=start, daily_end=end, archive_cutoff_ms=cutoff,
        )
        results = {
            h.value: calculate_archive_only_statistics(
                periods, archive_cutoff_ms=cutoff, horizon=h,
            ) for h in (Horizon.H24, Horizon.H72)
        }
    except (OSError, ValueError, AssertionError) as exc:
        parser.exit(2, f"P5-C1-B fail closed: {exc}\n")
    print(json.dumps({
        "schema_version": "besttime-p5-c1b-offline-report-v1",
        "archive_cutoff_utc": format_utc_ms(cutoff),
        "source_identity": "binance_um/usd_m_perpetual/BTCUSDT/5m/trade",
        "source_integrity": "LOCAL_CHECKSUM_VERIFIED_UPSTREAM_RECEIPT_REVIEW_SEPARATE",
        "native_pit_access": "NONE",
        "har_rv_outcomes_access": "NONE",
        "live_trading": "DISABLED",
        "p2_p4_integration": "NOT_AUTHORIZED",
        "horizons": results,
    }, sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
