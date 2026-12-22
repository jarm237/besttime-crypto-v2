"""Offline regression tests for reproducible P5-B2 read-only overlap audit."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import zipfile

import pytest

from pit_collector.config import Stream
from pit_collector.storage import Storage
from pit_research.p5_b2_overlap_audit import (
    expand_daily_range,
    load_native_first_seen_um_klines,
    main,
    run_b2_overlap_audit,
)
from pit_research.risk_contract import format_utc_ms

DAY_STR = "2026-12-08"
DAY_START = int(datetime(2026, 12, 8, tzinfo=timezone.utc).timestamp() * 1000)
BAR = 300_000
AS_OF_MS = DAY_START + 86_400_000 + 600_000
AS_OF_UTC = format_utc_ms(AS_OF_MS)


def _row(
    idx: int,
    *,
    open_: str = "45000.0",
    high: str = "45100.0",
    low: str = "44900.0",
    close: str = "45050.0",
    volume: str = "12.5",
    quote_volume: str = "563125.0",
    trades: int = 42,
    taker_base: str = "6.25",
    taker_quote: str = "281562.5",
    close_offset_ms: int = BAR - 1,
) -> list:
    ot = DAY_START + idx * BAR
    return [
        ot, open_, high, low, close, volume,
        ot + close_offset_ms, quote_volume, trades, taker_base, taker_quote, "0",
    ]


def _write_daily_archive(
    archive_root: Path,
    day: str,
    rows: list[list],
    *,
    corrupt_checksum: bool = False,
    omit_checksum: bool = False,
) -> Path:
    daily_dir = archive_root / "daily"
    daily_dir.mkdir(parents=True, exist_ok=True)
    name = f"BTCUSDT-5m-{day}.zip"
    csv_name = f"BTCUSDT-5m-{day}.csv"
    zpath = daily_dir / name
    header = "open_time,open,high,low,close,volume,close_time,quote_volume,count,taker_buy_volume,taker_buy_quote_volume,ignore\n"
    lines = [header] + [",".join(str(x) for x in r) + "\n" for r in rows]
    with zipfile.ZipFile(zpath, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(csv_name, "".join(lines))
    digest = hashlib.sha256(zpath.read_bytes()).hexdigest()
    if corrupt_checksum:
        digest = ("0" if digest[0] != "0" else "1") + digest[1:]
    if not omit_checksum:
        (daily_dir / f"{name}.CHECKSUM").write_text(f"{digest}  {name}\n", encoding="utf-8")
    return zpath


def _add_native_capture(
    root: Path,
    bars: list[list],
    *,
    received: int,
    symbol: str = "BTCUSDT",
    interval: str = "5m",
    stream_id: str = "um_kline_5m",
    source: str = "binance_um",
    endpoint: str = "/fapi/v1/klines",
    origin: str = "NATIVE_REALTIME",
) -> None:
    stream = Stream(
        stream_id=stream_id,
        source=source,
        host="https://fapi.binance.com" if source == "binance_um" else "https://api.binance.com",
        path=endpoint,
        params={"symbol": symbol, "interval": interval, "limit": 15},
        cadence_s=3600,
        offset_s=65,
    )
    body = json.dumps(bars).encode("utf-8")
    with Storage(root) as storage:
        storage.save(
            stream,
            "c" * 64,
            slot_ms=received,
            attempt_no=1,
            origin=origin,
            status="SUCCESS",
            body=body,
            parsed=bars,
            request_started_ms=received - 100,
            response_received_ms=received,
            rtt_ms=100,
            inserted_ms=received,
        )


def test_b2_reproducible_end_to_end_exact_overlap_zero_volume_and_inner_gaps(tmp_path: Path) -> None:
    archive_root = tmp_path / "archives"
    native_root = tmp_path / "native_pit"
    out_path = tmp_path / "reports" / "b2_out.json"

    # Build a 20-bar daily archive including a valid zero-volume bar (idx=3).
    arch_rows = [
        _row(i, close="45000.0", volume="0", quote_volume="0", trades=0, taker_base="0", taker_quote="0")
        if i == 3
        else _row(i, close=f"{45000.0 + i * 5.0:.1f}", high=f"{45200.0 + i * 5.0:.1f}")
        for i in range(20)
    ]
    _write_daily_archive(archive_root, DAY_STR, arch_rows)

    # Native-PIT captures bars 0..5 and 10..15 (leaving inner archive-only gap 6..9 and edges 16..19).
    # Also include an in-progress candle (idx=6) received BEFORE its close_time_ms -> MUST be excluded!
    _add_native_capture(native_root, arch_rows[0:7], received=DAY_START + 6 * BAR + 5_000)
    _add_native_capture(native_root, arch_rows[10:16], received=DAY_START + 16 * BAR + 5_000)
    # Distractor Spot & mark-price & ETH & schema-drifted captures MUST be ignored.
    _add_native_capture(
        native_root,
        [_row(7, close="99999.0", high="99999.0")],
        received=DAY_START + 8 * BAR + 5_000,
        source="binance_spot",
        endpoint="/api/v3/klines",
        stream_id="spot_kline_5m",
    )
    _add_native_capture(
        native_root,
        [_row(8, close="99999.0", high="99999.0")],
        received=DAY_START + 9 * BAR + 5_000,
        endpoint="/fapi/v1/markPriceKlines",
        stream_id="um_mark_5m",
    )
    _add_native_capture(
        native_root,
        [_row(9, close="99999.0", high="99999.0")],
        received=DAY_START + 10 * BAR + 5_000,
        symbol="ETHUSDT",
    )
    # Trigger genuine append-only schema_drift_detected=1 via an unexpected 13th column.
    _add_native_capture(
        native_root,
        [_row(9, close="88888.0", high="88888.0") + [{"unexpected_drift": 1}]],
        received=DAY_START + 10 * BAR + 6_000,
    )

    before_db_sha = hashlib.sha256((native_root / "manifest.db").read_bytes()).hexdigest()
    before_non_sidecar = sorted(
        p.name for p in native_root.iterdir() if p.name not in {"manifest.db-wal", "manifest.db-shm"}
    )
    rc = main([
        "--archive-root", str(archive_root),
        "--native-pit-root", str(native_root),
        "--daily", DAY_STR,
        "--as-of-utc", AS_OF_UTC,
        "--min-overlap", "10",
        "--out", str(out_path),
    ])
    assert rc == 0
    assert hashlib.sha256((native_root / "manifest.db").read_bytes()).hexdigest() == before_db_sha
    after_non_sidecar = sorted(
        p.name for p in native_root.iterdir() if p.name not in {"manifest.db-wal", "manifest.db-shm"}
    )
    assert after_non_sidecar == before_non_sidecar

    report = json.loads(out_path.read_text(encoding="utf-8"))
    assert report["audit_verdict"] == "B2_REPRODUCIBLE_OVERLAP_PASS_OBSERVED_WINDOW_ONLY"
    assert report["tolerance_failures"] == []
    assert report["native_pit_raw_scan"]["skipped_in_progress_or_cutoff_bars"] == 1
    assert report["native_pit_raw_scan"]["skipped_schema_drift_captures"] == 1
    assert report["native_pit_raw_scan"]["skipped_non_matching_params_captures"] == 1
    assert report["native_pit_raw_scan"]["native_internal_closed_bar_revision_count"] == 0

    contract = report["overlap_contract_audit"]
    assert contract["result"] == "EXACT_AGREEMENT_ON_OBSERVED_OVERLAP"
    assert contract["archive_total"] == 20
    assert contract["native_first_seen_total"] == 12
    assert contract["overlap_total"] == 12
    assert contract["archive_only"] == 8
    assert contract["native_only"] == 0
    assert contract["hypothetical_source_transitions"] == {
        "ARCHIVE_TO_NATIVE_PIT": 1,
        "NATIVE_PIT_TO_ARCHIVE": 2,
    }
    assert contract["max_hypothetical_boundary_return_error_bps"] == 0.0
    assert report["archive_only_provenance"] == "RECONSTRUCTED_HISTORY_NO_VERIFIED_FIRST_SEEN"
    assert report["native_only_gaps_policy"] == "DO_NOT_BACKFILL_INNER_NATIVE_GAPS"
    assert report["p2_p4_integration"] == "NOT_AUTHORIZED"
    assert report["har_rv_outcomes_access"] == "NONE"
    assert report["live_trading"] == "DISABLED"


def test_b2_detects_native_internal_closed_bar_revision_without_mutating_first_seen(tmp_path: Path) -> None:
    archive_root = tmp_path / "archives"
    native_root = tmp_path / "native_pit"
    arch_rows = [_row(i) for i in range(6)]
    _write_daily_archive(archive_root, DAY_STR, arch_rows)

    # First-seen capture matches archive; later capture revises bar 0 close -> flagged!
    _add_native_capture(native_root, arch_rows[0:4], received=DAY_START + 4 * BAR + 1_000)
    revised = list(arch_rows[0:4])
    revised[0] = _row(0, close="45099.0")
    _add_native_capture(native_root, revised, received=DAY_START + 5 * BAR + 1_000)

    report = run_b2_overlap_audit(
        archive_root, native_root, daily_dates=[DAY_STR], as_of_utc=AS_OF_UTC, min_overlap=4,
    )
    assert report["overlap_contract_audit"]["result"] == "EXACT_AGREEMENT_ON_OBSERVED_OVERLAP"
    assert report["native_pit_raw_scan"]["native_internal_closed_bar_revision_count"] == 1
    assert report["audit_verdict"] == "SOURCE_MISMATCH_OR_REVISION_EXCEEDS_TOLERANCE"
    assert any("native_internal_closed_bar_revision_count" in x for x in report["tolerance_failures"])


def test_b2_detects_price_mismatch_and_boundary_return_spike(tmp_path: Path) -> None:
    archive_root = tmp_path / "archives"
    native_root = tmp_path / "native_pit"
    arch_rows = [_row(i, close="45000.0") for i in range(6)]
    _write_daily_archive(archive_root, DAY_STR, arch_rows)

    # Bar 2 (at native->archive boundary 2->3) diverges by +100 USD -> boundary return spike!
    mutated = list(arch_rows[0:3])
    mutated[2] = _row(2, close="45100.0", high="45100.0")
    _add_native_capture(native_root, mutated, received=DAY_START + 4 * BAR + 1_000)

    report = run_b2_overlap_audit(
        archive_root, native_root, daily_dates=[DAY_STR], as_of_utc=AS_OF_UTC, min_overlap=3,
    )
    assert report["audit_verdict"] == "SOURCE_MISMATCH_OR_REVISION_EXCEEDS_TOLERANCE"
    assert report["overlap_contract_audit"]["result"] == "SOURCE_MISMATCH"
    assert report["overlap_contract_audit"]["max_hypothetical_boundary_return_error_bps"] > 20.0
    assert any("close.max_relative_error_bps" in x for x in report["tolerance_failures"])
    assert any("max_hypothetical_boundary_return_error_bps" in x for x in report["tolerance_failures"])


def test_b2_sparse_overlap_returns_insufficient_overlap_and_nonzero_exit(tmp_path: Path) -> None:
    archive_root = tmp_path / "archives"
    native_root = tmp_path / "native_pit"
    arch_rows = [_row(i) for i in range(6)]
    _write_daily_archive(archive_root, DAY_STR, arch_rows)
    _add_native_capture(native_root, arch_rows[0:2], received=DAY_START + 3 * BAR + 1_000)

    rc = main([
        "--archive-root", str(archive_root),
        "--native-pit-root", str(native_root),
        "--daily", DAY_STR,
        "--as-of-utc", AS_OF_UTC,
        "--min-overlap", "5",
    ])
    assert rc == 2


def test_b2_rejects_one_ms_unclosed_bar_and_off_grid_bar(tmp_path: Path) -> None:
    native_root = tmp_path / "native_pit"
    bar0 = _row(0)
    bar1_offgrid = _row(1, close_offset_ms=BAR)  # off by 1ms
    # Received at exact bar0.close_time_ms (NOT strictly after close!) -> rejected!
    _add_native_capture(native_root, [bar0, bar1_offgrid], received=DAY_START + BAR - 1)
    scan = load_native_first_seen_um_klines(
        native_root, window_start_ms=DAY_START, window_end_ms=DAY_START + 2 * BAR, as_of_ms=AS_OF_MS,
    )
    assert scan["unique_first_seen_closed_bars_in_window"] == 0
    assert scan["skipped_in_progress_or_cutoff_bars"] == 1
    assert scan["skipped_malformed_or_off_grid_bars"] == 1


def test_b2_fails_closed_on_checksum_mismatch_or_corrupt_native_blob(tmp_path: Path) -> None:
    archive_root = tmp_path / "archives"
    native_root = tmp_path / "native_pit"
    arch_rows = [_row(i) for i in range(3)]
    _write_daily_archive(archive_root, DAY_STR, arch_rows, corrupt_checksum=True)
    _add_native_capture(native_root, arch_rows, received=DAY_START + 4 * BAR)

    with pytest.raises(ValueError, match="checksum|mismatch|digest"):
        run_b2_overlap_audit(archive_root, native_root, daily_dates=[DAY_STR], as_of_utc=AS_OF_UTC, min_overlap=1)

    # Fix archive checksum, then corrupt a native zstd blob -> must fail closed on SHA-256!
    _write_daily_archive(archive_root, DAY_STR, arch_rows, corrupt_checksum=False)
    blobs = list((native_root / "raw").rglob("*.zst"))
    assert blobs
    blobs[0].write_bytes(b"corrupted-zstd-bytes")
    with pytest.raises(Exception):
        run_b2_overlap_audit(archive_root, native_root, daily_dates=[DAY_STR], as_of_utc=AS_OF_UTC, min_overlap=1)


def test_b2_rejects_overlapping_archive_and_native_roots_and_invalid_daily_range(tmp_path: Path) -> None:
    native_root = tmp_path / "native_pit"
    native_root.mkdir()
    with pytest.raises(ValueError, match="isolated"):
        run_b2_overlap_audit(native_root, native_root, daily_dates=[DAY_STR], as_of_utc=AS_OF_UTC)
    assert expand_daily_range("2026-12-08", "2026-12-10") == ("2026-12-08", "2026-12-09", "2026-12-10")
    with pytest.raises(ValueError, match="after end"):
        expand_daily_range("2026-12-10", "2026-12-08")



def test_b2_cli_never_writes_report_inside_archive_source_or_native_pit(tmp_path: Path) -> None:
    archive_root = tmp_path / "verified_archives"
    native_root = tmp_path / "native_pit"
    archive_root.mkdir()
    native_root.mkdir()
    archive_output = archive_root / "daily" / "BTCUSDT-5m-2026-12-08.zip"
    native_output = native_root / "p5-b2-report.json"
    for forbidden in (archive_output, native_output):
        with pytest.raises(SystemExit) as exc:
            main([
                "--archive-root", str(archive_root),
                "--native-pit-root", str(native_root),
                "--daily", DAY_STR,
                "--out", str(forbidden),
            ])
        assert exc.value.code == 2
        assert not forbidden.exists()



def _create_untrusted_manifest_fixture(
    root: Path, *, stream_id: str, raw_blob_path: str,
) -> None:
    """Minimal read-only reader fixture; never bypass real append-only triggers.

    Production captures are immutable. These negative tests construct separate
    disposable metadata from scratch instead of UPDATE-ing actual Storage rows.
    """
    root.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(root / "manifest.db") as conn:
        conn.execute("""
            CREATE TABLE captures (
                capture_id TEXT, stream_id TEXT, source TEXT, endpoint TEXT,
                request_params_json TEXT, capture_origin TEXT,
                capture_status TEXT, response_received_ms INTEGER,
                request_started_ms INTEGER, raw_blob_path TEXT,
                raw_payload_sha256 TEXT, schema_drift_detected INTEGER
            )
        """)
        received = DAY_START + BAR + 1_000
        conn.execute(
            "INSERT INTO captures VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "capture-fixture-1", stream_id, "binance_um", "/fapi/v1/klines",
                '{"symbol":"BTCUSDT","interval":"5m"}',
                "NATIVE_REALTIME", "SUCCESS", received, received - 100,
                raw_blob_path, "a" * 64, 0,
            ),
        )


def test_b2_rejects_native_raw_blob_path_outside_evidence_root(tmp_path: Path) -> None:
    native_root = tmp_path / "native_pit"
    _create_untrusted_manifest_fixture(
        native_root, stream_id="um_kline_5m",
        raw_blob_path="../outside-raw-blob.zst",
    )
    with pytest.raises(ValueError, match="escapes evidence root"):
        load_native_first_seen_um_klines(
            native_root, window_start_ms=DAY_START,
            window_end_ms=DAY_START, as_of_ms=AS_OF_MS,
        )


def test_b2_native_feed_stream_prefix_uses_literal_underscores(tmp_path: Path) -> None:
    native_root = tmp_path / "native_pit"
    # SQLite LIKE's unescaped underscores could match this lookalike ID.
    # A literal GLOB stream match must skip it *before* opening a nonexistent
    # raw blob: if old LIKE behavior returns the row, the test fails.
    _create_untrusted_manifest_fixture(
        native_root, stream_id="umXklineX5m_lookalike",
        raw_blob_path="raw/should-not-be-read.zst",
    )
    scanned = load_native_first_seen_um_klines(
        native_root, window_start_ms=DAY_START,
        window_end_ms=DAY_START, as_of_ms=AS_OF_MS,
    )
    assert scanned["verified_um_kline_captures_scanned"] == 0
    assert scanned["unique_first_seen_closed_bars_in_window"] == 0
