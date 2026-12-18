"""Read-only, causally bounded 5-minute OHLC bars from Native-PIT captures.

Only captures for the exact source/endpoint/symbol/interval are eligible.
Raw blobs are zstd-decoded and SHA-256 verified by the existing dataset helper.
For each closed bar, the first valid native response wins; later revisions
cannot retroactively replace what was first available. No exchange API calls.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .dataset import NATIVE_ORIGINS, _open_readonly_db, _read_verified_blob
from .risk_contract import InstrumentIdentity, InstrumentType, format_utc_ms, parse_utc_iso_to_ms
from .risk_geometry import BarSeries, FIVE_MIN_MS, OhlcBar


def _stream_contract(instrument: InstrumentIdentity) -> tuple[str, str, str] | None:
    if instrument.venue == "binance_spot" and instrument.instrument_type == InstrumentType.SPOT.value:
        return "spot_kline_5m", "binance_spot", "/api/v3/klines"
    if instrument.venue == "binance_um" and instrument.instrument_type == InstrumentType.USD_M_PERPETUAL.value:
        return "um_kline_5m", "binance_um", "/fapi/v1/klines"
    return None


def load_native_pit_bars(
    instrument: InstrumentIdentity,
    evidence_root: Path,
    as_of_utc: str,
    *,
    lookback_days: int = 365,
) -> BarSeries | None:
    """Return exact-instrument closed bars observed by as_of, or None.

    Native source identity and availability are proven by each row's captured
    source/path/params + response_received_ms and verified raw SHA, never by
    exchange_event_time or by an optional archive. Requires manifest.db in root.
    """
    contract = _stream_contract(instrument)
    if contract is None:
        return None  # No authorized COIN-M native kline stream in this collector.
    if lookback_days <= 0:
        raise ValueError("lookback_days must be positive")
    stem, expected_source, expected_path = contract
    as_of_ms = parse_utc_iso_to_ms(as_of_utc)
    start_ms = as_of_ms - lookback_days * 86_400_000
    root = Path(evidence_root).resolve()
    conn = _open_readonly_db(root)
    try:
        rows = conn.execute(
            """
            SELECT capture_id, stream_id, source, endpoint, request_params_json,
                   response_received_ms, request_started_ms, raw_blob_path,
                   raw_payload_sha256, schema_drift_detected
            FROM captures
            WHERE source = ? AND endpoint = ?
              AND (stream_id = ? OR stream_id LIKE ?)
              AND capture_origin IN ('NATIVE_REALTIME','NATIVE_LATE')
              AND capture_status = 'SUCCESS'
              AND response_received_ms IS NOT NULL
              AND response_received_ms <= ?
              AND response_received_ms >= ?
              AND raw_blob_path IS NOT NULL
              AND raw_payload_sha256 IS NOT NULL
            ORDER BY response_received_ms ASC, capture_id ASC
            """,
            (expected_source, expected_path, stem, stem + "_%", as_of_ms,
             start_ms - 3_600_000),
        ).fetchall()
    finally:
        conn.close()

    # Key = open_time; value = (first received time, first capture, bar).
    # SQL order means setdefault selects the earliest causally available
    # *closed* native response, including the first time a candle became final.
    first: dict[int, tuple[int, str, OhlcBar]] = {}
    eligible_capture_ids: list[str] = []
    for row in rows:
        if row["schema_drift_detected"] == 1:
            continue
        try:
            params: Any = json.loads(row["request_params_json"])
        except (TypeError, ValueError):
            continue
        if not isinstance(params, dict) or (
            params.get("symbol") != instrument.symbol
            or params.get("interval") != "5m"
        ):
            continue
        received = int(row["response_received_ms"])
        if row["request_started_ms"] is None or int(row["request_started_ms"]) > received:
            continue  # An incoherent capture clock cannot establish availability.
        raw = _read_verified_blob(root, row["raw_blob_path"], row["raw_payload_sha256"])
        payload = json.loads(raw)
        if not isinstance(payload, list):
            continue
        captured_one = False
        for item in payload:
            if not isinstance(item, list) or len(item) < 7:
                continue
            if type(item[0]) is not int or type(item[6]) is not int:
                continue
            ot, ct = int(item[0]), int(item[6])
            # Binance close time is inclusive end at open+5m-1ms.
            # P1 additionally requires close_time < as_of_ms.
            if ct != ot + FIVE_MIN_MS - 1:
                continue
            if ot < start_ms or ct >= as_of_ms or ct > received:
                continue
            if ot in first:
                continue
            try:
                bar = OhlcBar(
                    open_time_ms=ot, close_time_ms=ct,
                    open=float(item[1]), high=float(item[2]),
                    low=float(item[3]), close=float(item[4]),
                )
            except (TypeError, ValueError, OverflowError):
                continue
            first[ot] = (received, str(row["capture_id"]), bar)
            captured_one = True
        if captured_one:
            eligible_capture_ids.append(str(row["capture_id"]))
    if not first:
        return None
    ordered = tuple(first[t][2] for t in sorted(first))
    available_ms = tuple(first[t][0] for t in sorted(first))
    evidence_key = hashlib.sha256(json.dumps(
        [(t, first[t][0], first[t][1]) for t in sorted(first)],
        separators=(",", ":"),
    ).encode("utf-8")).hexdigest()
    most_recent_received = max(available_ms)
    return BarSeries(
        instrument=instrument,
        bar_interval_ms=FIVE_MIN_MS,
        bars=ordered,
        source_identity=(
            f"native_pit_ro({root.name}/{stem}/{instrument.symbol};"
            f"verified_captures={len(eligible_capture_ids)};"
            f"bar_first_seen_sha256={evidence_key})"
        ),
        data_provenance="NATIVE_PIT_OBSERVED",
        publication_lag_ms=0,  # Availability already checked per bar at capture time.
        observed_at_utc=format_utc_ms(most_recent_received),
        bar_available_at_ms=available_ms,
    )
