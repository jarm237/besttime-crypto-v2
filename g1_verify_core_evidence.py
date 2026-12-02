#!/usr/bin/env python3
"""Reproduce the bounded BTCUSDT G1 core-audit evidence from a local cache.

This verifier intentionally covers only the series admitted by the G0 candidate:
Spot OHLCV, UM Perp/Funding/Perp-Spot basis, and UM Open Interest.  It does not
inventory the other factor groups and it does not run any G2 experiment.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import urllib.parse
import urllib.request
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path


UTC = timezone.utc
COMMON_START_MS = int(datetime(2020, 9, 1, tzinfo=UTC).timestamp() * 1000)
COMMON_END_MS = int(datetime(2026, 12, 1, tzinfo=UTC).timestamp() * 1000)
OI_SHIFT_BOUNDARY_MS = int(datetime(2026, 11, 16, tzinfo=UTC).timestamp() * 1000)


def epoch_ms(value: str) -> int:
    raw = int(float(value))
    return raw // 1000 if raw >= 100_000_000_000_000 else raw


def oi_time_ms(value: str) -> int:
    dt = datetime.strptime(value.strip(), "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    return int(dt.timestamp() * 1000)


def zip_rows(path: Path):
    with zipfile.ZipFile(path) as archive:
        bad = archive.testzip()
        if bad is not None:
            raise ValueError(f"CRC failure in {path}: {bad}")
        members = [name for name in archive.namelist() if not name.endswith("/")]
        if len(members) != 1:
            raise ValueError(f"Expected one CSV member in {path}, found {len(members)}")
        with archive.open(members[0]) as stream:
            for raw in stream:
                line = raw.decode("utf-8-sig").strip()
                if line:
                    yield next(csv.reader([line]))


def kline_audit(paths: list[Path], interval_ms: int) -> tuple[dict, dict[int, tuple]]:
    records: dict[int, tuple] = {}
    duplicate_rows = 0
    conflicting_duplicates = 0
    ohlc_violations = 0
    bad_numeric_rows = 0
    headers = 0
    rows = 0
    unsorted_files = 0

    for path in paths:
        previous = None
        first = True
        file_unsorted = False
        for row in zip_rows(path):
            if first:
                first = False
                try:
                    epoch_ms(row[0])
                except (ValueError, IndexError):
                    headers += 1
                    continue
            if len(row) < 8:
                bad_numeric_rows += 1
                continue
            rows += 1
            ts = epoch_ms(row[0])
            if previous is not None and ts < previous:
                file_unsorted = True
            previous = ts
            try:
                opn, high, low, close, volume = map(float, row[1:6])
                quote_volume = float(row[7])
            except ValueError:
                bad_numeric_rows += 1
                continue
            if not all(math.isfinite(v) for v in (opn, high, low, close, volume, quote_volume)):
                bad_numeric_rows += 1
            if min(opn, high, low, close) <= 0 or min(volume, quote_volume) < 0:
                bad_numeric_rows += 1
            if not (high >= max(opn, close) and low <= min(opn, close)):
                ohlc_violations += 1
            value = tuple(row[1:])
            if ts in records:
                duplicate_rows += 1
                if records[ts] != value:
                    conflicting_duplicates += 1
            else:
                records[ts] = value
        if file_unsorted:
            unsorted_files += 1

    common = {ts for ts in records if COMMON_START_MS <= ts < COMMON_END_MS}
    expected = (COMMON_END_MS - COMMON_START_MS) // interval_ms
    return {
        "files": len(paths),
        "rows": rows,
        "unique_timestamps": len(records),
        "duplicate_rows": duplicate_rows,
        "conflicting_duplicates": conflicting_duplicates,
        "headers": headers,
        "unsorted_files": unsorted_files,
        "ohlc_violations": ohlc_violations,
        "bad_numeric_rows": bad_numeric_rows,
        "common_expected": expected,
        "common_observed": len(common),
        "common_coverage_pct": round(100 * len(common) / expected, 6),
    }, records


def funding_audit(paths: list[Path]) -> dict:
    records: dict[int, float] = {}
    duplicate_rows = 0
    conflicting_duplicates = 0
    interval_column = Counter()
    rows = 0
    for path in paths:
        for row in zip_rows(path):
            try:
                ts = epoch_ms(row[0])
            except (ValueError, IndexError):
                continue
            if len(row) < 3:
                continue
            rows += 1
            interval_column[row[1]] += 1
            rate = float(row[2])
            if ts in records:
                duplicate_rows += 1
                if records[ts] != rate:
                    conflicting_duplicates += 1
            else:
                records[ts] = rate
    ordered = sorted(records)
    diffs = Counter(round((b - a) / 3_600_000, 6) for a, b in zip(ordered, ordered[1:]))
    common = [ts for ts in ordered if COMMON_START_MS <= ts < COMMON_END_MS]
    return {
        "files": len(paths),
        "rows": rows,
        "unique_timestamps": len(records),
        "duplicate_rows": duplicate_rows,
        "conflicting_duplicates": conflicting_duplicates,
        "interval_column": dict(interval_column),
        "observed_diff_hours": {str(k): v for k, v in diffs.items()},
        "common_observed": len(common),
        "common_expected": (COMMON_END_MS - COMMON_START_MS) // (8 * 3_600_000),
    }


def oi_audit(paths: list[Path]) -> tuple[dict, dict[int, tuple[float, float]]]:
    records: dict[int, tuple[float, float]] = {}
    rows = 0
    duplicate_rows = 0
    conflicting_duplicates = 0
    nonpositive_rows = 0
    backward_order_files = 0
    non_strict_order_files = 0
    headers = 0

    for path in paths:
        previous = None
        first = True
        file_backward = False
        file_non_strict = False
        for row in zip_rows(path):
            if first:
                first = False
                try:
                    oi_time_ms(row[0])
                except (ValueError, IndexError):
                    headers += 1
                    continue
            if len(row) < 4:
                continue
            rows += 1
            ts = oi_time_ms(row[0])
            if previous is not None and ts <= previous:
                file_non_strict = True
            if previous is not None and ts < previous:
                file_backward = True
            previous = ts
            oi = float(row[2])
            oi_value = float(row[3])
            if oi <= 0 or oi_value <= 0:
                nonpositive_rows += 1
            value = (oi, oi_value)
            if ts in records:
                duplicate_rows += 1
                if records[ts] != value:
                    conflicting_duplicates += 1
            else:
                records[ts] = value
        if file_backward:
            backward_order_files += 1
        if file_non_strict:
            non_strict_order_files += 1

    common = {ts for ts in records if COMMON_START_MS <= ts < COMMON_END_MS}
    expected_5m = (COMMON_END_MS - COMMON_START_MS) // 300_000
    on_hour = {ts for ts in common if ts % 3_600_000 == 0}
    expected_hour = (COMMON_END_MS - COMMON_START_MS) // 3_600_000
    return {
        "files": len(paths),
        "rows": rows,
        "unique_timestamps": len(records),
        "duplicate_rows": duplicate_rows,
        "conflicting_duplicates": conflicting_duplicates,
        "nonpositive_rows": nonpositive_rows,
        "headers": headers,
        "backward_order_files": backward_order_files,
        "non_strict_order_files": non_strict_order_files,
        "common_5m_expected": expected_5m,
        "common_5m_observed": len(common),
        "common_5m_coverage_pct": round(100 * len(common) / expected_5m, 6),
        "common_hour_expected": expected_hour,
        "common_hour_observed": len(on_hour),
        "common_hour_coverage_pct": round(100 * len(on_hour) / expected_hour, 6),
    }, records


def rest_json(url: str):
    request = urllib.request.Request(url, headers={"User-Agent": "besttime-g1-verifier/1.0"})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def verify_oi_rest(oi_records: dict[int, tuple[float, float]]) -> dict:
    start = OI_SHIFT_BOUNDARY_MS
    end = int(datetime(2026, 12, 1, tzinfo=UTC).timestamp() * 1000) - 1
    rows = []
    cursor_end = end
    endpoint = "https://fapi.binance.com/futures/data/openInterestHist"
    while cursor_end >= start:
        query = urllib.parse.urlencode(
            {"symbol": "BTCUSDT", "period": "5m", "startTime": start, "endTime": cursor_end, "limit": 500}
        )
        page = rest_json(f"{endpoint}?{query}")
        if not page:
            break
        rows.extend(page)
        first = int(page[0]["timestamp"])
        if first > cursor_end:
            raise RuntimeError("REST pagination did not advance")
        cursor_end = first - 1
        if first <= start:
            break

    rows = sorted({int(row["timestamp"]): row for row in rows}.values(), key=lambda row: int(row["timestamp"]))

    matched = exact = 0
    max_abs_oi = 0.0
    for row in rows:
        ts = int(row["timestamp"])
        if ts not in oi_records:
            continue
        matched += 1
        archive_oi, archive_value = oi_records[ts]
        rest_oi = float(row["sumOpenInterest"])
        rest_value = float(row["sumOpenInterestValue"])
        max_abs_oi = max(max_abs_oi, abs(archive_oi - rest_oi))
        if archive_oi == rest_oi and archive_value == rest_value:
            exact += 1
    return {
        "window_start_utc": "2026-11-16T00:00:00Z",
        "window_end_utc": "2026-11-30T23:55:00Z",
        "rest_rows": len(rows),
        "matched": matched,
        "exact": exact,
        "max_abs_oi_btc": max_abs_oi,
    }


def files_for(root: Path, relative: str) -> list[Path]:
    return sorted((root / relative).glob("*.zip"))


def build_input_manifest(root: Path, output: Path) -> dict:
    files = sorted(path for path in root.rglob("*") if path.is_file())
    aggregate = hashlib.sha256()
    with output.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(["relative_path", "bytes", "sha256"])
        for path in files:
            rel = path.relative_to(root).as_posix()
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            writer.writerow([rel, path.stat().st_size, digest])
            aggregate.update(f"{rel}\0{path.stat().st_size}\0{digest}\n".encode())
    return {"files": len(files), "aggregate_sha256": aggregate.hexdigest()}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cache-root", type=Path, required=True)
    parser.add_argument("--expected-json", type=Path, required=True)
    parser.add_argument("--output-json", type=Path, required=True)
    parser.add_argument("--input-manifest", type=Path, required=True)
    parser.add_argument("--verify-rest", action="store_true")
    args = parser.parse_args()

    root = args.cache_root.resolve()
    if not root.is_dir():
        raise SystemExit(f"Cache root not found: {root}")

    manifest = build_input_manifest(root, args.input_manifest)
    expected = json.loads(args.expected_json.read_text(encoding="utf-8"))
    cached_part1 = json.loads((root / "g1_part1_spot_basis_funding.json").read_text(encoding="utf-8"))
    cached_part2 = json.loads((root / "g1_part2_oi_audit.json").read_text(encoding="utf-8"))

    spot = {}
    spot_records = {}
    for timeframe, interval_ms in (("1h", 3_600_000), ("8h", 28_800_000), ("1d", 86_400_000)):
        paths = files_for(root, f"data/spot/monthly/klines/BTCUSDT/{timeframe}")
        paths += files_for(root, f"data/spot/daily/klines/BTCUSDT/{timeframe}")
        spot[timeframe], spot_records[timeframe] = kline_audit(paths, interval_ms)

    um_paths = files_for(root, "data/futures/um/monthly/klines/BTCUSDT/1h")
    um_paths += files_for(root, "data/futures/um/daily/klines/BTCUSDT/1h")
    um_perp, um_records = kline_audit(um_paths, 3_600_000)

    mark_paths = files_for(root, "data/futures/um/monthly/markPriceKlines/BTCUSDT/1h")
    mark_paths += files_for(root, "data/futures/um/daily/markPriceKlines/BTCUSDT/1h")
    mark, mark_records = kline_audit(mark_paths, 3_600_000)

    index_paths = files_for(root, "data/futures/um/monthly/indexPriceKlines/BTCUSDT/1h")
    index_paths += files_for(root, "data/futures/um/daily/indexPriceKlines/BTCUSDT/1h")
    index, index_records = kline_audit(index_paths, 3_600_000)

    funding = funding_audit(files_for(root, "data/futures/um/monthly/fundingRate/BTCUSDT"))
    oi, oi_records = oi_audit(files_for(root, "data/futures/um/daily/metrics/BTCUSDT"))

    common_spot = {ts for ts in spot_records["1h"] if COMMON_START_MS <= ts < COMMON_END_MS}
    common_um = {ts for ts in um_records if COMMON_START_MS <= ts < COMMON_END_MS}
    common_mark = {ts for ts in mark_records if COMMON_START_MS <= ts < COMMON_END_MS}
    common_index = {ts for ts in index_records if COMMON_START_MS <= ts < COMMON_END_MS}

    result = {
        "schema": "besttime-crypto/g1-core-evidence-verification/v1",
        "generated_utc": datetime.now(UTC).isoformat(),
        "scope": "Bounded G1 evidence verification only; no non-core inventory and no G2.",
        "input_snapshot": manifest,
        "cached_summary_matches_repository_manifest": {
            "part1": cached_part1 == expected["part1_spot_basis_funding"],
            "part2": cached_part2 == expected["part2_oi_and_rest_parity"],
        },
        "spot": spot,
        "um_perp_1h": um_perp,
        "funding": funding,
        "perp_spot_common_pairs": len(common_spot & common_um),
        "mark_index_common_pairs": len(common_mark & common_index),
        "mark_index_common_expected": (COMMON_END_MS - COMMON_START_MS) // 3_600_000,
        "open_interest": oi,
        "rest_oi_parity_post_shift": verify_oi_rest(oi_records) if args.verify_rest else "NOT_REQUESTED",
    }
    args.output_json.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
