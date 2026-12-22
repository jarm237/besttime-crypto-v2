"""P5-B2 reproducible, read-only Native-PIT vs verified-archive overlap audit.

Reads verified local Binance USD-M 5m kline archives via ``archive_verified`` and
raw Native-PIT ``um_kline_5m`` captures strictly read-only (``?mode=ro``,
``PRAGMA query_only=ON``, SHA-256 verified zstd blobs), then delegates comparison
to ``p5_b2_overlap_contract.audit_native_archive_overlap``.

Explicit boundaries:
  - Never writes to Native-PIT or HAR-RV; archive root must be disjoint.
  - Never backfills inner Native-PIT gaps or treats archive-only bars as PIT.
  - Never authorizes P2/P4 archive integration or live trading.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import json
import math
from pathlib import Path
import sqlite3
import sys
from typing import Any, Sequence

from .archive_verified import (
    BAR_MS,
    VerifiedKline,
    VerifiedMonthlyKlines,
    audit_verified_period_sequence,
    load_verified_daily_klines,
    load_verified_monthly_klines,
)
from .dataset import _read_verified_blob
from .p5_b2_overlap_contract import (
    NativeFirstSeenKline,
    audit_native_archive_overlap,
)
from .risk_contract import format_utc_ms, parse_utc_iso_to_ms

_EXPECTED_VENUE = "binance_um"
_EXPECTED_INSTRUMENT_TYPE = "usd_m_perpetual"
_EXPECTED_SYMBOL = "BTCUSDT"
_EXPECTED_INTERVAL = "5m"
_EXPECTED_ENDPOINT = "/fapi/v1/klines"
_EXPECTED_STREAM_STEM = "um_kline_5m"

_COMPARED_FIELDS = (
    "open",
    "high",
    "low",
    "close",
    "volume",
    "quote_volume",
    "trade_count",
    "taker_buy_base_volume",
    "taker_buy_quote_volume",
)
_PRICE_FIELDS = frozenset({"open", "high", "low", "close"})
_VOLUME_FIELDS = frozenset({
    "volume",
    "quote_volume",
    "trade_count",
    "taker_buy_base_volume",
    "taker_buy_quote_volume",
})


def _is_overlapping_path(a: Path, b: Path) -> bool:
    ra, rb = a.expanduser().resolve(), b.expanduser().resolve()
    return ra == rb or ra in rb.parents or rb in ra.parents


def _open_strict_readonly_db(root: Path) -> sqlite3.Connection:
    db_path = (root / "manifest.db").resolve()
    if not db_path.is_file():
        raise FileNotFoundError(f"Native-PIT manifest.db not found under {root}")
    options: dict[str, Any] = {"uri": True, "timeout": 2.0}
    if sys.version_info >= (3, 12):
        options["autocommit"] = True
    else:
        options["isolation_level"] = None
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", **options)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=2000")
    conn.execute("PRAGMA query_only=ON")
    return conn


def _parse_period_label(text: str, *, kind: str) -> tuple[int, ...]:
    fmt = "%Y-%m" if kind == "monthly" else "%Y-%m-%d"
    try:
        parsed = datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
    except ValueError as exc:
        raise ValueError(f"Invalid {kind} UTC period label: {text!r}") from exc
    if parsed.strftime(fmt) != text:
        raise ValueError(f"Non-canonical {kind} UTC date: {text!r}")
    if kind == "monthly":
        return (parsed.year, parsed.month)
    return (parsed.year, parsed.month, parsed.day)


def expand_daily_range(start_day: str, end_day: str) -> tuple[str, ...]:
    """Return inclusive strictly increasing YYYY-MM-DD UTC labels."""
    s_parts = _parse_period_label(start_day, kind="daily")
    e_parts = _parse_period_label(end_day, kind="daily")
    cur = datetime(s_parts[0], s_parts[1], s_parts[2], tzinfo=timezone.utc)
    end = datetime(e_parts[0], e_parts[1], e_parts[2], tzinfo=timezone.utc)
    if cur > end:
        raise ValueError(f"daily range start {start_day!r} is after end {end_day!r}")
    out: list[str] = []
    while cur <= end:
        out.append(cur.strftime("%Y-%m-%d"))
        cur += timedelta(days=1)
    return tuple(out)


def _parse_finite_float(raw: Any, *, strictly_positive: bool) -> float | None:
    if isinstance(raw, bool):
        return None
    try:
        val = float(raw)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(val):
        return None
    if strictly_positive and val <= 0.0:
        return None
    if not strictly_positive and val < 0.0:
        return None
    return val


def _parse_nonnegative_int(raw: Any) -> int | None:
    if type(raw) is not int or raw < 0:
        return None
    return raw


def load_native_first_seen_um_klines(
    evidence_root: Path,
    *,
    window_start_ms: int,
    window_end_ms: int,
    as_of_ms: int,
) -> dict[str, Any]:
    """Read raw verified Native-PIT ``um_kline_5m`` blobs strictly read-only.

    Orders captures deterministically by ``(response_received_ms ASC, capture_id ASC)``,
    verifies every zstd raw payload against ``raw_payload_sha256``, enforces strict
    closed-bar availability (``close_time_ms < response_received_ms <= as_of_ms`` and
    ``close_time_ms < as_of_ms``), keeps the earliest valid observation immutable, and
    records any subsequent closed-bar revision observed in later captures.
    """
    if window_start_ms > window_end_ms:
        raise ValueError("window_start_ms must be <= window_end_ms")
    root = Path(evidence_root).expanduser().resolve()
    conn = _open_strict_readonly_db(root)
    try:
        conn.execute("BEGIN DEFERRED")
        rows = conn.execute(
            """
            SELECT capture_id, stream_id, source, endpoint, request_params_json,
                   capture_origin, response_received_ms, request_started_ms,
                   raw_blob_path, raw_payload_sha256, schema_drift_detected
            FROM captures
            WHERE source = ?
              AND endpoint = ?
              AND (stream_id = ? OR stream_id GLOB ?)
              AND capture_origin IN ('NATIVE_REALTIME', 'NATIVE_LATE')
              AND capture_status = 'SUCCESS'
              AND response_received_ms IS NOT NULL
              AND response_received_ms <= ?
              AND raw_blob_path IS NOT NULL
              AND raw_payload_sha256 IS NOT NULL
            ORDER BY response_received_ms ASC, capture_id ASC
            """,
            (
                _EXPECTED_VENUE,
                _EXPECTED_ENDPOINT,
                _EXPECTED_STREAM_STEM,
                _EXPECTED_STREAM_STEM + "_*",
                as_of_ms,
            ),
        ).fetchall()
    finally:
        try:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
        finally:
            conn.close()

    first_by_open: dict[int, NativeFirstSeenKline] = {}
    revisions: list[dict[str, Any]] = []
    verified_captures = 0
    skipped_schema_drift = 0
    skipped_non_matching_params = 0
    skipped_incoherent_clock = 0
    skipped_in_progress_or_cutoff = 0
    skipped_malformed_or_off_grid = 0
    total_valid_observations_in_window = 0

    for row in rows:
        if row["schema_drift_detected"] == 1:
            skipped_schema_drift += 1
            continue
        try:
            params: Any = json.loads(row["request_params_json"])
        except (TypeError, ValueError):
            skipped_non_matching_params += 1
            continue
        if (
            not isinstance(params, dict)
            or params.get("symbol") != _EXPECTED_SYMBOL
            or params.get("interval") != _EXPECTED_INTERVAL
        ):
            skipped_non_matching_params += 1
            continue
        received = int(row["response_received_ms"])
        if row["request_started_ms"] is None or int(row["request_started_ms"]) > received:
            skipped_incoherent_clock += 1
            continue

        raw_rel = Path(str(row["raw_blob_path"]))
        raw_target = (root / raw_rel).resolve()
        if raw_rel.is_absolute() or not raw_target.is_relative_to(root):
            raise ValueError("Native-PIT raw blob path escapes evidence root")
        raw_sha = str(row["raw_payload_sha256"]).lower()
        raw_bytes = _read_verified_blob(root, str(raw_rel), raw_sha)
        payload = json.loads(raw_bytes)
        if not isinstance(payload, list):
            skipped_malformed_or_off_grid += 1
            continue

        verified_captures += 1
        capture_id = str(row["capture_id"])
        capture_origin = str(row["capture_origin"])

        for item in payload:
            if not isinstance(item, list) or len(item) < 11:
                skipped_malformed_or_off_grid += 1
                continue
            if type(item[0]) is not int or type(item[6]) is not int:
                skipped_malformed_or_off_grid += 1
                continue
            ot, ct = int(item[0]), int(item[6])
            if ot % BAR_MS != 0 or ct != ot + BAR_MS - 1:
                skipped_malformed_or_off_grid += 1
                continue
            if ot < window_start_ms or ot > window_end_ms:
                continue
            # Strictly closed before capture receipt AND strictly before audit as_of_ms.
            if not (ct < received <= as_of_ms and ct < as_of_ms):
                skipped_in_progress_or_cutoff += 1
                continue

            o = _parse_finite_float(item[1], strictly_positive=True)
            h = _parse_finite_float(item[2], strictly_positive=True)
            lo = _parse_finite_float(item[3], strictly_positive=True)
            c = _parse_finite_float(item[4], strictly_positive=True)
            vol = _parse_finite_float(item[5], strictly_positive=False)
            qvol = _parse_finite_float(item[7], strictly_positive=False)
            trades = _parse_nonnegative_int(item[8])
            tbbv = _parse_finite_float(item[9], strictly_positive=False)
            tbqv = _parse_finite_float(item[10], strictly_positive=False)
            if (
                None in (o, h, lo, c, vol, qvol, trades, tbbv, tbqv)
                or not (lo <= min(o, c) <= max(o, c) <= h)
            ):
                skipped_malformed_or_off_grid += 1
                continue

            assert (
                o is not None
                and h is not None
                and lo is not None
                and c is not None
                and vol is not None
                and qvol is not None
                and trades is not None
                and tbbv is not None
                and tbqv is not None
            )
            bar = NativeFirstSeenKline(
                venue=_EXPECTED_VENUE,
                instrument_type=_EXPECTED_INSTRUMENT_TYPE,
                symbol=_EXPECTED_SYMBOL,
                interval=_EXPECTED_INTERVAL,
                open_time_ms=ot,
                close_time_ms=ct,
                open=o,
                high=h,
                low=lo,
                close=c,
                volume=vol,
                quote_volume=qvol,
                trade_count=trades,
                taker_buy_base_volume=tbbv,
                taker_buy_quote_volume=tbqv,
                received_ms=received,
                capture_id=capture_id,
                raw_payload_sha256=raw_sha,
                capture_origin=capture_origin,
            )
            total_valid_observations_in_window += 1

            prev = first_by_open.get(ot)
            if prev is None:
                first_by_open[ot] = bar
            else:
                diffs: dict[str, dict[str, Any]] = {}
                for field_name in _COMPARED_FIELDS:
                    pv = getattr(prev, field_name)
                    nv = getattr(bar, field_name)
                    if pv != nv:
                        diffs[field_name] = {"first_seen": pv, "later": nv}
                if diffs:
                    revisions.append({
                        "open_time_ms": ot,
                        "open_time_utc": format_utc_ms(ot),
                        "first_capture_id": prev.capture_id,
                        "first_received_ms": prev.received_ms,
                        "later_capture_id": bar.capture_id,
                        "later_received_ms": bar.received_ms,
                        "diffs": diffs,
                    })

    ordered_bars = tuple(first_by_open[t] for t in sorted(first_by_open))
    return {
        "bars": ordered_bars,
        "verified_um_kline_captures_scanned": verified_captures,
        "total_closed_bar_observations_in_window": total_valid_observations_in_window,
        "unique_first_seen_closed_bars_in_window": len(ordered_bars),
        "skipped_schema_drift_captures": skipped_schema_drift,
        "skipped_non_matching_params_captures": skipped_non_matching_params,
        "skipped_incoherent_clock_captures": skipped_incoherent_clock,
        "skipped_in_progress_or_cutoff_bars": skipped_in_progress_or_cutoff,
        "skipped_malformed_or_off_grid_bars": skipped_malformed_or_off_grid,
        "native_internal_closed_bar_revision_count": len(revisions),
        "native_internal_closed_bar_revisions_sample": revisions[:20],
    }


def _load_archive_sequence(
    archive_root: Path,
    *,
    monthly_periods: Sequence[str],
    daily_dates: Sequence[str],
    as_of_ms: int,
) -> tuple[tuple[VerifiedMonthlyKlines, ...], list[dict[str, Any]]]:
    parsed_monthly = [_parse_period_label(m, kind="monthly") for m in monthly_periods]
    parsed_daily = [_parse_period_label(d, kind="daily") for d in daily_dates]
    if not parsed_monthly and not parsed_daily:
        raise ValueError("At least one --monthly or --daily archive period is required")
    if parsed_monthly != sorted(set(parsed_monthly)):
        raise ValueError("Monthly archive periods must be unique and strictly increasing")
    if parsed_daily != sorted(set(parsed_daily)):
        raise ValueError("Daily archive periods must be unique and strictly increasing")
    if parsed_monthly and parsed_daily and parsed_daily[0][:2] <= parsed_monthly[-1]:
        raise ValueError("Daily periods must be strictly after completed monthly periods")

    loaded_list: list[VerifiedMonthlyKlines] = []
    file_meta: list[dict[str, Any]] = []
    for parts in parsed_monthly:
        label = f"{parts[0]:04d}-{parts[1]:02d}"
        name = f"{_EXPECTED_SYMBOL}-5m-{label}.zip"
        zpath = archive_root / "monthly" / name
        cpath = archive_root / "monthly" / f"{name}.CHECKSUM"
        loaded = load_verified_monthly_klines(
            zpath, cpath, venue=_EXPECTED_VENUE, symbol=_EXPECTED_SYMBOL,
            year=parts[0], month=parts[1],
        )
        loaded_list.append(loaded)
        file_meta.append({
            "period_kind": "monthly",
            "period": label,
            "archive_filename": name,
            "zip_sha256": loaded.zip_sha256,
            "checksum_matched": True,
            "bars_loaded": len(loaded.bars),
            "expected_bars_in_calendar_period": loaded.expected_bar_count,
            "missing_bars_in_calendar_period": loaded.missing_bar_count,
            "exact_duplicate_rows": loaded.duplicate_exact_count,
            "header_present": loaded.header_present,
            "timestamp_unit": loaded.timestamp_unit,
        })
    for parts in parsed_daily:
        label = f"{parts[0]:04d}-{parts[1]:02d}-{parts[2]:02d}"
        name = f"{_EXPECTED_SYMBOL}-5m-{label}.zip"
        zpath = archive_root / "daily" / name
        cpath = archive_root / "daily" / f"{name}.CHECKSUM"
        loaded = load_verified_daily_klines(
            zpath, cpath, venue=_EXPECTED_VENUE, symbol=_EXPECTED_SYMBOL,
            year=parts[0], month=parts[1], day=parts[2], as_of_ms=as_of_ms,
        )
        loaded_list.append(loaded)
        file_meta.append({
            "period_kind": "daily",
            "period": label,
            "archive_filename": name,
            "zip_sha256": loaded.zip_sha256,
            "checksum_matched": True,
            "bars_loaded": len(loaded.bars),
            "expected_bars_in_calendar_period": loaded.expected_bar_count,
            "missing_bars_in_calendar_period": loaded.missing_bar_count,
            "exact_duplicate_rows": loaded.duplicate_exact_count,
            "header_present": loaded.header_present,
            "timestamp_unit": loaded.timestamp_unit,
        })
    return tuple(loaded_list), file_meta


def run_b2_overlap_audit(
    archive_root: Path,
    native_pit_root: Path,
    *,
    daily_dates: Sequence[str] = (),
    monthly_periods: Sequence[str] = (),
    as_of_utc: str | None = None,
    min_overlap: int = 100,
    max_price_error_bps: float = 0.0,
    max_volume_error_bps: float = 0.0,
    max_boundary_return_error_bps: float = 0.0,
    max_native_internal_revisions: int = 0,
) -> dict[str, Any]:
    """Execute end-to-end read-only P5-B2 overlap audit and deterministic verdict."""
    aroot = Path(archive_root).expanduser().resolve()
    nroot = Path(native_pit_root).expanduser().resolve()
    if not aroot.is_dir():
        raise FileNotFoundError(f"Archive root does not exist: {aroot}")
    if not nroot.is_dir():
        raise FileNotFoundError(f"Native-PIT root does not exist: {nroot}")
    if _is_overlapping_path(aroot, nroot):
        raise ValueError("archive_root must be strictly isolated from native_pit_root")
    if (aroot / "manifest.db").exists():
        raise ValueError("archive_root must not contain a Native-PIT manifest.db")

    for name, val in (
        ("max_price_error_bps", max_price_error_bps),
        ("max_volume_error_bps", max_volume_error_bps),
        ("max_boundary_return_error_bps", max_boundary_return_error_bps),
    ):
        if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(val) or val < 0.0:
            raise ValueError(f"{name} must be a finite nonnegative number")
    if type(max_native_internal_revisions) is not int or max_native_internal_revisions < 0:
        raise ValueError("max_native_internal_revisions must be a nonnegative integer")

    started_utc = datetime.now(timezone.utc).isoformat()
    if as_of_utc is not None:
        as_of_ms = parse_utc_iso_to_ms(as_of_utc)
    else:
        as_of_ms = int(datetime.now(timezone.utc).timestamp() * 1000)

    archives, file_meta = _load_archive_sequence(
        aroot, monthly_periods=monthly_periods, daily_dates=daily_dates, as_of_ms=as_of_ms,
    )
    sequence = audit_verified_period_sequence(archives, as_of_ms=as_of_ms)
    archive_bars: tuple[VerifiedKline, ...] = tuple(
        bar for period in archives for bar in period.bars
    )
    if not archive_bars:
        raise ValueError("Verified archive sequence contains zero bars")

    window_start_ms = archive_bars[0].open_time_ms
    window_end_ms = archive_bars[-1].open_time_ms

    native_result = load_native_first_seen_um_klines(
        nroot,
        window_start_ms=window_start_ms,
        window_end_ms=window_end_ms,
        as_of_ms=as_of_ms,
    )
    native_bars: tuple[NativeFirstSeenKline, ...] = native_result["bars"]

    contract = audit_native_archive_overlap(
        native_bars,
        archive_bars,
        as_of_ms=as_of_ms,
        min_overlap=min_overlap,
    )

    # Evaluate explicit documented tolerances independently of contract zero-mismatch flag.
    tolerance_failures: list[str] = []
    if contract["overlap_total"] < min_overlap:
        tolerance_failures.append(
            f"overlap_total={contract['overlap_total']} < min_overlap={min_overlap}"
        )
    if native_result["native_internal_closed_bar_revision_count"] > max_native_internal_revisions:
        tolerance_failures.append(
            "native_internal_closed_bar_revision_count="
            f"{native_result['native_internal_closed_bar_revision_count']} > {max_native_internal_revisions}"
        )
    per_field = contract["per_field"]
    for field_name in _PRICE_FIELDS:
        err_bps = per_field[field_name]["max_relative_error_bps"]
        if err_bps is not None and err_bps > max_price_error_bps:
            tolerance_failures.append(f"{field_name}.max_relative_error_bps={err_bps} > {max_price_error_bps}")
        if per_field[field_name]["relative_error_unavailable_zero_denominator_count"] > 0:
            tolerance_failures.append(f"{field_name}.zero_denominator_mismatch")
    for field_name in _VOLUME_FIELDS:
        err_bps = per_field[field_name]["max_relative_error_bps"]
        if err_bps is not None and err_bps > max_volume_error_bps:
            tolerance_failures.append(f"{field_name}.max_relative_error_bps={err_bps} > {max_volume_error_bps}")
        if per_field[field_name]["relative_error_unavailable_zero_denominator_count"] > 0:
            tolerance_failures.append(f"{field_name}.zero_denominator_mismatch")
    b_err = contract["max_hypothetical_boundary_return_error_bps"]
    if b_err is not None and b_err > max_boundary_return_error_bps:
        tolerance_failures.append(
            f"max_hypothetical_boundary_return_error_bps={b_err} > {max_boundary_return_error_bps}"
        )

    if contract["overlap_total"] < min_overlap:
        verdict = "INSUFFICIENT_OVERLAP_EVIDENCE"
    elif tolerance_failures:
        verdict = "SOURCE_MISMATCH_OR_REVISION_EXCEEDS_TOLERANCE"
    else:
        verdict = "B2_REPRODUCIBLE_OVERLAP_PASS_OBSERVED_WINDOW_ONLY"

    ended_utc = datetime.now(timezone.utc).isoformat()
    return {
        "schema_version": "besttime-p5-b2-reproducible-overlap-audit-v1",
        "audit_verdict": verdict,
        "tolerance_failures": tolerance_failures,
        "audit_started_utc": started_utc,
        "audit_ended_utc": ended_utc,
        "as_of_utc": format_utc_ms(as_of_ms),
        "as_of_ms": as_of_ms,
        "instrument": {
            "venue": _EXPECTED_VENUE,
            "instrument_type": _EXPECTED_INSTRUMENT_TYPE,
            "symbol": _EXPECTED_SYMBOL,
            "interval": _EXPECTED_INTERVAL,
        },
        "feed_identity": "TRADE_KLINES_OFFICIAL_FUTURES_UM_VS_NATIVE_PIT_FAPI_V1_KLINES",
        "source_verification": "LOCAL_CHECKSUM_MATCHED_UPSTREAM_RECEIPT_SEPARATE",
        "window_utc": {
            "first_open_utc": format_utc_ms(window_start_ms),
            "last_open_utc": format_utc_ms(window_end_ms),
            "last_close_utc": format_utc_ms(window_end_ms + BAR_MS - 1),
        },
        "tolerances_declared": {
            "min_overlap": min_overlap,
            "max_price_error_bps": max_price_error_bps,
            "max_volume_error_bps": max_volume_error_bps,
            "max_boundary_return_error_bps": max_boundary_return_error_bps,
            "max_native_internal_revisions": max_native_internal_revisions,
        },
        "archive_files": file_meta,
        "archive_sequence_audit": asdict(sequence),
        "native_pit_raw_scan": {
            k: v for k, v in native_result.items() if k != "bars"
        },
        "overlap_contract_audit": contract,
        "archive_only_provenance": "RECONSTRUCTED_HISTORY_NO_VERIFIED_FIRST_SEEN",
        "native_only_gaps_policy": "DO_NOT_BACKFILL_INNER_NATIVE_GAPS",
        "p2_p4_integration": "NOT_AUTHORIZED",
        "har_rv_outcomes_access": "NONE",
        "live_trading": "DISABLED",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="P5-B2 reproducible read-only Native-PIT vs verified-archive overlap audit"
    )
    parser.add_argument("--archive-root", type=Path, required=True)
    parser.add_argument("--native-pit-root", type=Path, required=True)
    parser.add_argument("--monthly", action="append", default=[],
                        help="Optional completed YYYY-MM archive period")
    parser.add_argument("--daily", action="append", default=[],
                        help="YYYY-MM-DD daily archive period (repeatable)")
    parser.add_argument("--daily-range", nargs=2, metavar=("START_DAY", "END_DAY"),
                        help="Inclusive YYYY-MM-DD start and end daily archive range")
    parser.add_argument("--as-of-utc", help="Optional explicit UTC ISO8601 cutoff")
    parser.add_argument("--min-overlap", type=int, default=100)
    parser.add_argument("--max-price-error-bps", type=float, default=0.0)
    parser.add_argument("--max-volume-error-bps", type=float, default=0.0)
    parser.add_argument("--max-boundary-return-error-bps", type=float, default=0.0)
    parser.add_argument("--max-native-internal-revisions", type=int, default=0)
    parser.add_argument("--out", type=Path,
                        help="Optional JSON output path strictly outside native-pit-root")
    args = parser.parse_args(argv)

    daily_list = list(args.daily)
    if args.daily_range:
        try:
            daily_list.extend(expand_daily_range(args.daily_range[0], args.daily_range[1]))
        except ValueError as exc:
            parser.error(str(exc))

    out_path: Path | None = None
    if args.out is not None:
        out_path = args.out.expanduser().resolve()
        nroot = args.native_pit_root.expanduser().resolve()
        aroot = args.archive_root.expanduser().resolve()
        if _is_overlapping_path(out_path, nroot) or _is_overlapping_path(out_path, aroot):
            parser.error("--out must be strictly outside both native-pit-root and archive-root")

    try:
        report = run_b2_overlap_audit(
            args.archive_root,
            args.native_pit_root,
            daily_dates=daily_list,
            monthly_periods=args.monthly,
            as_of_utc=args.as_of_utc,
            min_overlap=args.min_overlap,
            max_price_error_bps=args.max_price_error_bps,
            max_volume_error_bps=args.max_volume_error_bps,
            max_boundary_return_error_bps=args.max_boundary_return_error_bps,
            max_native_internal_revisions=args.max_native_internal_revisions,
        )
    except (FileNotFoundError, ValueError) as exc:
        parser.error(str(exc))

    serialized = json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n"
    if out_path is not None:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(serialized, encoding="utf-8")
    else:
        print(serialized, end="")
    return 0 if report["audit_verdict"] == "B2_REPRODUCIBLE_OVERLAP_PASS_OBSERVED_WINDOW_ONLY" else 2


if __name__ == "__main__":
    raise SystemExit(main())
