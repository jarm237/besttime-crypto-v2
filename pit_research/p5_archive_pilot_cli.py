"""P5-B1 operator pilot: checksum-verified BTC 5m monthly→daily history.

Reads only local archive ZIPs, writes JSON to stdout. Archive provenance
cannot establish Binance network-source authenticity or native first-seen PIT.
No collector, SQLite, exchange APIs or execution.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path

from .archive_verified import (
    audit_verified_period_sequence,
    load_verified_daily_klines,
    load_verified_monthly_klines,
)
from .risk_contract import format_utc_ms, parse_utc_iso_to_ms


def _period(text: str, *, kind: str) -> tuple[int, ...]:
    fmt = "%Y-%m" if kind == "monthly" else "%Y-%m-%d"
    try:
        parsed = datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise ValueError(f"Invalid {kind} UTC calendar label: {text!r}") from exc
    if parsed.strftime(fmt) != text:
        raise ValueError(f"Non-canonical {kind} UTC date: {text!r}")
    return (parsed.year, parsed.month) if kind == "monthly" else (
        parsed.year, parsed.month, parsed.day,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="P5-B1 strict local archive monthly/daily QA, no PIT or SQL writes"
    )
    parser.add_argument("--archive-root", type=Path, required=True)
    parser.add_argument("--native-pit-root", type=Path, required=True,
                        help="Safety-only forbidden evidence tree; is NEVER opened")
    parser.add_argument("--venue", choices=("binance_um", "binance_spot"),
                        default="binance_um")
    parser.add_argument("--monthly", help="Optional completed YYYY-MM, e.g. 2026-11")
    parser.add_argument("--daily", action="append", required=True,
                        help="YYYY-MM-DD; repeat for several daily archives")
    args = parser.parse_args(argv)
    root = args.archive_root.expanduser().resolve()
    native = args.native_pit_root.expanduser().resolve()
    if not root.is_dir():
        parser.error("Archive root does not exist")
    if root == native or root in native.parents or native in root.parents:
        parser.error("Archive root must be isolated from Native-PIT evidence tree")
    if (root / "manifest.db").exists():
        parser.error("Archive root must not be a Native-PIT manifest directory")
    try:
        monthly = _period(args.monthly, kind="monthly") if args.monthly else None
        daily_dates = [_period(s, kind="daily") for s in args.daily]
    except ValueError as exc:
        parser.error(str(exc))
    if daily_dates != sorted(set(daily_dates)):
        parser.error("Daily source periods must be unique and strictly increasing")
    if monthly is not None and daily_dates[0][:2] <= monthly:
        parser.error("Daily periods must be after the completed monthly period")

    now = datetime.now(timezone.utc)
    as_of_ms = int(now.timestamp() * 1000)
    files: list[dict[str, object]] = []
    archives = []
    all_periods = (
        ([(monthly, "monthly")] if monthly is not None else [])
        + [(day, "daily") for day in daily_dates]
    )
    for date_parts, kind in all_periods:
        label = "-".join(
            [f"{date_parts[0]:04d}", f"{date_parts[1]:02d}"]
            + ([f"{date_parts[2]:02d}"] if kind == "daily" else [])
        )
        name = f"BTCUSDT-5m-{label}.zip"
        file = root / kind / name
        csum = root / kind / (name + ".CHECKSUM")
        kwargs = {
            "venue": args.venue, "symbol": "BTCUSDT",
            "year": date_parts[0], "month": date_parts[1],
        }
        if kind == "monthly":
            loaded = load_verified_monthly_klines(file, csum, **kwargs)
        else:
            loaded = load_verified_daily_klines(
                file, csum, **kwargs, day=date_parts[2], as_of_ms=as_of_ms,
            )
        archives.append(loaded)
        files.append({
            "period_kind": kind,
            "period": label,
            "archive_filename": name,
            "zip_sha256": loaded.zip_sha256,
            "checksum_matched": True,
            "source_url_receipt_verified": False,
            "bars_loaded": len(loaded.bars),
            "expected_bars_in_calendar_period": loaded.expected_bar_count,
            "missing_bars_in_calendar_period": loaded.missing_bar_count,
            "exact_duplicate_rows": loaded.duplicate_exact_count,
            "header_present": loaded.header_present,
            "timestamp_unit": loaded.timestamp_unit,
        })
    sequence = audit_verified_period_sequence(tuple(archives), as_of_ms=as_of_ms)
    output = {
        "schema_version": "besttime-p5-b1-local-archive-pilot-v1",
        "as_of_utc": format_utc_ms(as_of_ms),
        "venue": args.venue,
        "instrument": "BTCUSDT",
        "interval": "5m",
        "feed": "TRADE_KLINES_NOT_MARK_OR_INDEX",
        "source_verification": "LOCAL_CHECKSUM_ONLY_UPSTREAM_RECEIPT_PENDING",
        "native_pit_access": "NONE",
        "har_rv_outcomes_access": "NONE",
        "live_trading": "DISABLED",
        "p2_statistical_integration": "NOT_AUTHORIZED",
        "files": files,
        "sequence_audit": asdict(sequence),
    }
    print(json.dumps(output, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
