"""Strictly read-only BTC Market Risk & Native-PIT Operational Brief CLI.

Unifies existing read-only capabilities across `pit_collector` and `pit_research`
without modifying collector contracts, databases, or live runtime state:
1. Native-PIT collector data quality: per-stream expected cadence (from `streams.json`),
   latest capture timestamp/age, contract-based freshness status
   (`HEALTHY`, `STALE`, `DEGRADED`, `MISSING_CAPTURE`, `UNKNOWN`), missing-slot
   reasons and recovery status, error counts, daily seal status, SQLite integrity,
   and `worker.lock` state.
2. Live BTC market telemetry (Spot/Perp close, basis, funding, OI, Deribit 30D DVOL
   index & option-chain quote health) strictly timestamped by `response_received_ms`.
3. Frozen HAR-RV 1D/3D forward forecast & outcome visibility (`mode=ro`): latest
   forecast & deadline status, model identity/artifact hashes, outcome maturity
   eligibility, realized RV once matured, causal `B0_Last_RV` error comparison
   (never inferring model skill from a single forecast), ledger integrity, and
   missed runs.

Strictly read-only monitoring — no trading signals, no alpha claims, no DB mutations,
and no horizon-mismatched comparison between 1D/3D HAR-RV and 30D DVOL.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import statistics
from typing import Any

from pit_collector.config import Stream, canonical, parse_stamp, stamp, utc_ms
from .dataset import _extract_observations, _open_readonly_db, _read_verified_blob
from .forward_har import (
    FEATURE_READY,
    SCHEDULE_META_FILENAME,
    load_schedule_meta,
)

DAILY_PERIODS_PER_YEAR = 365.0
FUNDING_PERIODS_PER_YEAR = 3.0 * 365.0
OUTCOME_MATURATION_BUFFER_MS = 10 * 60_000 + 1  # 00:04:59.999Z -> 00:15:00.000Z
MISSING_CLUSTER_GAP_MS = 70 * 60_000  # >70m separates distinct outage/gap clusters

STATUS_SEVERITY = {
    "HEALTHY": 0,
    "UNKNOWN": 1,
    "DEGRADED": 2,
    "STALE": 3,
    "MISSING_CAPTURE": 4,
}

TELEMETRY_STREAMS = (
    "spot_kline_5m",
    "um_kline_5m",
    "um_premium",
    "um_funding_settled",
    "um_oi_now",
    "deribit_dvol_btc",
    "deribit_opt_summary_btc",
)


def _open_readonly_sqlite(db_path: Path) -> sqlite3.Connection:
    resolved = db_path.resolve()
    if not resolved.is_file():
        raise FileNotFoundError(f"SQLite file not found: {resolved}")
    conn = sqlite3.connect(f"file:{resolved.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _annualized_vol_pct(daily_rv: float | None) -> float | None:
    if daily_rv is None or not math.isfinite(daily_rv) or daily_rv < 0.0:
        return None
    return round(math.sqrt(daily_rv * DAILY_PERIODS_PER_YEAR) * 100.0, 2)


def _qlike_loss(realized_rv: float, forecast_rv: float) -> float | None:
    if (
        not math.isfinite(realized_rv)
        or not math.isfinite(forecast_rv)
        or realized_rv <= 0.0
        or forecast_rv <= 0.0
    ):
        return None
    ratio = realized_rv / forecast_rv
    return ratio - math.log(ratio) - 1.0


def _load_streams_readonly(evidence_root: Path) -> tuple[dict[str, Stream], str | None]:
    """Read `streams.json` strictly read-only without creating `configs/` snapshots."""
    path = evidence_root / "streams.json"
    if not path.is_file():
        return {}, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        streams: dict[str, Stream] = {}
        for item in data.get("streams", []):
            st = Stream(**item)
            st.validate(require_activation=True)
            streams[st.stream_id] = st
        digest = hashlib.sha256(canonical(data)).hexdigest()
        return streams, digest
    except Exception:
        return {}, None


def _load_reconciler_cursor_readonly(
    evidence_root: Path,
    config_sha256: str | None,
) -> dict[str, int]:
    path = evidence_root / "reconciler_state.json"
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if config_sha256 is not None and raw.get("config_sha256") != config_sha256:
            return {}
        return {k: int(v) for k, v in raw.get("last_evaluated_slot_ms", {}).items()}
    except Exception:
        return {}


def _expected_latest_sealable_day(streams: dict[str, Stream], now_ms: int) -> str | None:
    """Exact collector sealing eligibility rule: D+1 00:01:00Z gate."""
    if not streams:
        return None
    first_day = datetime.fromtimestamp(
        min(s.activation_ms for s in streams.values()) / 1000.0, timezone.utc
    ).date()
    eligible_day = (
        datetime.fromtimestamp((now_ms - 60_000) / 1000.0, timezone.utc).date()
        - timedelta(days=1)
    )
    return eligible_day.isoformat() if eligible_day >= first_day else None


def _latest_seal_summary(
    evidence_root: Path,
    streams: dict[str, Stream],
    now_ms: int,
) -> dict[str, Any]:
    seals_dir = evidence_root / "seals"
    expected_day = _expected_latest_sealable_day(streams, now_ms)
    base = {
        "sealed_days_count": 0,
        "latest_sealed_day_utc": None,
        "latest_sealed_record_count": None,
        "latest_chain_hash": None,
        "expected_latest_sealable_day_utc": expected_day,
        "seal_up_to_date": (True if expected_day is None else False) if streams else None,
    }
    if not seals_dir.is_dir():
        return base
    day_files = sorted(
        p for p in seals_dir.glob("*.jsonl")
        if not p.name.endswith(".rows.jsonl")
    )
    if not day_files:
        return base
    latest = day_files[-1]
    chain_hash = None
    record_count = None
    try:
        lines = [ln for ln in latest.read_text(encoding="utf-8").splitlines() if ln.strip()]
        if lines:
            obj = json.loads(lines[-1])
            chain_hash = obj.get("chain_hash")
            record_count = obj.get("record_count")
    except (OSError, json.JSONDecodeError):
        pass
    latest_day = latest.stem
    seal_ok = (latest_day >= expected_day) if expected_day is not None else True
    return {
        "sealed_days_count": len(day_files),
        "latest_sealed_day_utc": latest_day,
        "latest_sealed_record_count": record_count,
        "latest_chain_hash": chain_hash,
        "expected_latest_sealable_day_utc": expected_day,
        "seal_up_to_date": seal_ok,
    }


def _classify_missing_slots(
    conn: sqlite3.Connection,
    latest_success_slot_by_stream: dict[str, int | None],
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Forensically classify every `MISSING_CAPTURE` row using SQLite attempt history."""
    missing_rows = conn.execute(
        """
        SELECT stream_id, scheduled_slot_ms
        FROM captures
        WHERE capture_status = 'MISSING_CAPTURE'
        ORDER BY scheduled_slot_ms ASC, stream_id ASC
        """
    ).fetchall()

    # Load all non-MISSING_CAPTURE rows that share a (stream_id, scheduled_slot_ms)
    sibling_rows = conn.execute(
        """
        SELECT c.stream_id, c.scheduled_slot_ms, c.capture_status, c.capture_origin, c.error_class
        FROM captures c
        INNER JOIN (
            SELECT DISTINCT stream_id, scheduled_slot_ms
            FROM captures
            WHERE capture_status = 'MISSING_CAPTURE'
        ) m
          ON c.stream_id = m.stream_id AND c.scheduled_slot_ms = m.scheduled_slot_ms
        WHERE c.capture_status <> 'MISSING_CAPTURE'
        """
    ).fetchall()

    siblings: dict[tuple[str, int], list[sqlite3.Row]] = {}
    for sr in sibling_rows:
        siblings.setdefault((sr["stream_id"], int(sr["scheduled_slot_ms"])), []).append(sr)

    per_stream: dict[str, dict[str, Any]] = {}
    classified_events: list[dict[str, Any]] = []
    tot_no_att = 0
    tot_err_att = 0
    tot_late_rec = 0
    global_err_classes: dict[str, int] = {}

    for mr in missing_rows:
        sid = mr["stream_id"]
        slot_ms = int(mr["scheduled_slot_ms"])
        sibs = siblings.get((sid, slot_ms), [])
        has_late_succ = any(x["capture_status"] == "SUCCESS" for x in sibs)
        err_sibs = [x for x in sibs if x["capture_status"] not in ("SUCCESS", "MISSING_CAPTURE")]

        st_entry = per_stream.setdefault(
            sid,
            {
                "total_missing_captures": 0,
                "reasons": {
                    "no_attempt_worker_or_host_offline": 0,
                    "attempt_exhausted_upstream_error": 0,
                    "error_class_breakdown": {},
                },
                "late_recovered_count": 0,
                "first_missing_slot_ms": slot_ms,
                "last_missing_slot_ms": slot_ms,
                "first_missing_slot_utc": stamp(slot_ms),
                "last_missing_slot_utc": stamp(slot_ms),
                "recovery_status": "UNRECOVERED",
            },
        )
        st_entry["total_missing_captures"] += 1
        if slot_ms < st_entry["first_missing_slot_ms"]:
            st_entry["first_missing_slot_ms"] = slot_ms
            st_entry["first_missing_slot_utc"] = stamp(slot_ms)
        if slot_ms > st_entry["last_missing_slot_ms"]:
            st_entry["last_missing_slot_ms"] = slot_ms
            st_entry["last_missing_slot_utc"] = stamp(slot_ms)

        slot_err_classes: set[str] = set()
        if has_late_succ:
            st_entry["late_recovered_count"] += 1
            tot_late_rec += 1
            reason = "LATE_SUCCESS_RECOVERED"
        elif err_sibs:
            st_entry["reasons"]["attempt_exhausted_upstream_error"] += 1
            tot_err_att += 1
            reason = "ATTEMPT_EXHAUSTED_UPSTREAM_ERROR"
            for es in err_sibs:
                ec = es["error_class"] or es["capture_status"]
                slot_err_classes.add(ec)
            for ec in slot_err_classes:
                eb = st_entry["reasons"]["error_class_breakdown"]
                eb[ec] = eb.get(ec, 0) + 1
                global_err_classes[ec] = global_err_classes.get(ec, 0) + 1
        else:
            st_entry["reasons"]["no_attempt_worker_or_host_offline"] += 1
            tot_no_att += 1
            reason = "NO_ATTEMPT_WORKER_OR_HOST_OFFLINE"

        classified_events.append({
            "stream_id": sid,
            "slot_ms": slot_ms,
            "reason": reason,
            "error_classes": sorted(slot_err_classes),
        })

    for sid, st_entry in per_stream.items():
        latest_succ = latest_success_slot_by_stream.get(sid)
        if latest_succ is not None and latest_succ > st_entry["last_missing_slot_ms"]:
            st_entry["recovery_status"] = "RECOVERED"
        else:
            st_entry["recovery_status"] = "UNRECOVERED"

    # Group contiguous outage/gap clusters across streams
    clusters: list[dict[str, Any]] = []
    for ev in classified_events:
        if not clusters or ev["slot_ms"] - clusters[-1]["end_slot_ms"] > MISSING_CLUSTER_GAP_MS:
            clusters.append({
                "start_slot_ms": ev["slot_ms"],
                "end_slot_ms": ev["slot_ms"],
                "missing_slot_count": 0,
                "streams": set(),
                "reason_counts": {},
                "error_classes": set(),
            })
        cl = clusters[-1]
        cl["end_slot_ms"] = max(cl["end_slot_ms"], ev["slot_ms"])
        cl["missing_slot_count"] += 1
        cl["streams"].add(ev["stream_id"])
        cl["reason_counts"][ev["reason"]] = cl["reason_counts"].get(ev["reason"], 0) + 1
        cl["error_classes"].update(ev["error_classes"])

    formatted_clusters: list[dict[str, Any]] = []
    for cl in clusters:
        affected = sorted(cl["streams"])
        all_recovered = all(
            (latest_success_slot_by_stream.get(s) is not None and latest_success_slot_by_stream[s] > cl["end_slot_ms"])
            for s in affected
        )
        primary_reason = max(cl["reason_counts"].items(), key=lambda kv: kv[1])[0]
        formatted_clusters.append({
            "start_slot_utc": stamp(cl["start_slot_ms"]),
            "end_slot_utc": stamp(cl["end_slot_ms"]),
            "span_hours": round((cl["end_slot_ms"] - cl["start_slot_ms"]) / 3_600_000.0, 2),
            "missing_slot_count": cl["missing_slot_count"],
            "affected_streams_count": len(affected),
            "affected_streams": affected,
            "primary_reason": primary_reason,
            "reason_counts": cl["reason_counts"],
            "error_classes": sorted(cl["error_classes"]),
            "recovery_status": "RECOVERED" if all_recovered else "UNRECOVERED",
        })

    global_summary = {
        "total_missing_captures": len(missing_rows),
        "no_attempt_worker_or_host_offline": tot_no_att,
        "attempt_exhausted_upstream_error": tot_err_att,
        "late_recovered_count": tot_late_rec,
        "error_class_breakdown": global_err_classes,
        "clusters": formatted_clusters,
        "all_clusters_recovered": all(c["recovery_status"] == "RECOVERED" for c in formatted_clusters),
    }
    return per_stream, global_summary


def _extract_latest_stream_telemetry(
    conn: sqlite3.Connection,
    evidence_root: Path,
    stream_id: str,
) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT * FROM captures
        WHERE stream_id = ? AND capture_status = 'SUCCESS'
          AND capture_origin IN ('NATIVE_REALTIME', 'NATIVE_LATE')
          AND raw_blob_path IS NOT NULL AND raw_payload_sha256 IS NOT NULL
        ORDER BY response_received_ms DESC, capture_id DESC
        LIMIT 1
        """,
        (stream_id,),
    ).fetchone()
    if row is None:
        return None

    obs_ms = int(row["response_received_ms"])
    base = {
        "stream_id": stream_id,
        "capture_id": row["capture_id"],
        "observed_at_ms": obs_ms,
        "observed_at_utc": stamp(obs_ms),
        "raw_payload_sha256": row["raw_payload_sha256"],
    }
    try:
        raw = _read_verified_blob(evidence_root, row["raw_blob_path"], row["raw_payload_sha256"])
        parsed = json.loads(raw.decode("utf-8"))
        extracted = _extract_observations(row, parsed)
    except Exception as exc:
        base["parse_error"] = f"{type(exc).__name__}: {exc}"
        return base

    if stream_id in ("spot_kline_5m", "um_kline_5m"):
        finalized = [item for item in extracted if "IN_PROGRESS_BAR" not in item[4]]
        if not finalized:
            base["status"] = "NO_FINALIZED_BAR"
            return base
        _, _, ev_ms, vals, _ = max(finalized, key=lambda x: x[3]["open_time_ms"])
        base.update({
            "close": vals["close"],
            "open_time_utc": stamp(vals["open_time_ms"]),
            "close_time_utc": stamp(vals["close_time_ms"]),
            "exchange_event_utc": stamp(ev_ms) if ev_ms is not None else None,
            "volume": vals["volume"],
        })
        return base

    if stream_id == "um_premium" and extracted:
        _, _, ev_ms, vals, _ = extracted[-1]
        mark = vals.get("mark_price")
        idx = vals.get("index_price")
        lfr = vals.get("last_funding_rate")
        basis_bps = ((mark / idx) - 1.0) * 10_000.0 if (mark and idx and idx > 0.0) else None
        base.update({
            "mark_price": mark,
            "index_price": idx,
            "mark_index_basis_bps": round(basis_bps, 3) if basis_bps is not None else None,
            "predicted_funding_rate_bps_8h": round(lfr * 10_000.0, 4) if lfr is not None else None,
            "predicted_funding_ann_pct": round(lfr * FUNDING_PERIODS_PER_YEAR * 100.0, 2) if lfr is not None else None,
            "next_funding_time_utc": stamp(vals["next_funding_time_ms"]) if vals.get("next_funding_time_ms") else None,
            "exchange_event_utc": stamp(ev_ms) if ev_ms is not None else None,
        })
        return base

    if stream_id == "um_funding_settled" and extracted:
        _, _, ev_ms, vals, _ = max(extracted, key=lambda x: x[3]["funding_time_ms"])
        fr = vals.get("funding_rate")
        base.update({
            "funding_time_utc": stamp(vals["funding_time_ms"]),
            "settled_funding_rate_bps_8h": round(fr * 10_000.0, 4) if fr is not None else None,
            "settled_funding_ann_pct": round(fr * FUNDING_PERIODS_PER_YEAR * 100.0, 2) if fr is not None else None,
            "exchange_event_utc": stamp(ev_ms) if ev_ms is not None else None,
        })
        return base

    if stream_id == "um_oi_now" and extracted:
        _, _, ev_ms, vals, _ = extracted[-1]
        base.update({
            "open_interest_btc": vals.get("open_interest"),
            "exchange_event_utc": stamp(ev_ms) if ev_ms is not None else None,
        })
        return base

    if stream_id == "deribit_dvol_btc":
        finalized = [item for item in extracted if "IN_PROGRESS_BAR" not in item[4]]
        if not finalized:
            base["status"] = "NO_FINALIZED_CANDLE"
            return base
        _, _, ev_ms, vals, _ = max(finalized, key=lambda x: x[3]["open_time_ms"])
        base.update({
            "dvol_30d_index_pct": round(vals["close"], 2),
            "horizon_note": "30-day Deribit implied volatility index (not equivalent to 1D/3D RV)",
            "candle_open_utc": stamp(vals["open_time_ms"]),
            "candle_close_utc": stamp(vals["close_time_ms"]),
            "exchange_event_utc": stamp(ev_ms) if ev_ms is not None else None,
        })
        return base

    if stream_id == "deribit_opt_summary_btc":
        n_total = len(extracted)
        valid_iv = sum(1 for item in extracted if "MISSING_OR_INVALID_MARK_IV" not in item[4])
        missing_ba = sum(1 for item in extracted if "MISSING_BID_ASK" in item[4])
        crossed = sum(1 for item in extracted if "CROSSED_QUOTE" in item[4])
        malformed = sum(1 for item in extracted if "MALFORMED_INSTRUMENT_ID" in item[4])
        rel_spreads: list[float] = []
        for _, _, _, vals, flags in extracted:
            if "MISSING_BID_ASK" in flags or "CROSSED_QUOTE" in flags:
                continue
            bid, ask, mark = vals.get("bid_price"), vals.get("ask_price"), vals.get("mark_price")
            if bid is not None and ask is not None and mark is not None and mark > 0.0 and ask >= bid > 0.0:
                rel_spreads.append(((ask - bid) / mark) * 100.0)
        base.update({
            "instrument_count": n_total,
            "valid_mark_iv_count": valid_iv,
            "quoted_bid_ask_count": n_total - missing_ba,
            "crossed_quote_count": crossed,
            "malformed_id_count": malformed,
            "median_rel_spread_pct": round(statistics.median(rel_spreads), 2) if rel_spreads else None,
        })
        return base

    return base


def inspect_native_pit_readonly(
    evidence_root: Path | str,
    *,
    now_ms: int | None = None,
) -> dict[str, Any]:
    root = Path(evidence_root).resolve()
    now = utc_ms() if now_ms is None else now_ms
    cfg_streams, config_sha256 = _load_streams_readonly(root)
    reconciler_cursor = _load_reconciler_cursor_readonly(root, config_sha256)

    conn = _open_readonly_db(root)
    try:
        quick_check = conn.execute("PRAGMA quick_check").fetchone()[0]
        observed_stream_ids = {
            r["stream_id"]
            for r in conn.execute("SELECT DISTINCT stream_id FROM captures").fetchall()
        }
        all_stream_ids = sorted(set(cfg_streams.keys()) | observed_stream_ids)

        # Latest successful capture per stream
        latest_succ_row_by_stream: dict[str, sqlite3.Row | None] = {}
        latest_succ_slot_by_stream: dict[str, int | None] = {}
        for sid in all_stream_ids:
            row = conn.execute(
                """
                SELECT scheduled_slot_ms, response_received_ms, capture_origin,
                       attempt_no, schema_drift_detected
                FROM captures
                WHERE stream_id = ? AND capture_status = 'SUCCESS'
                ORDER BY scheduled_slot_ms DESC, response_received_ms DESC
                LIMIT 1
                """,
                (sid,),
            ).fetchone()
            latest_succ_row_by_stream[sid] = row
            latest_succ_slot_by_stream[sid] = int(row["scheduled_slot_ms"]) if row is not None else None

        missing_by_stream, missing_classification = _classify_missing_slots(
            conn, latest_succ_slot_by_stream
        )

        # Error breakdown by stream
        error_rows = conn.execute(
            """
            SELECT stream_id, capture_status, error_class, COUNT(*) AS cnt
            FROM captures
            WHERE capture_status NOT IN ('SUCCESS', 'MISSING_CAPTURE')
            GROUP BY stream_id, capture_status, error_class
            """
        ).fetchall()
        errors_by_stream: dict[str, dict[str, Any]] = {}
        for er in error_rows:
            sid = er["stream_id"]
            ent = errors_by_stream.setdefault(sid, {"total_error_attempts": 0, "by_type": {}})
            ent["total_error_attempts"] += int(er["cnt"])
            label = f"{er['capture_status']}:{er['error_class'] or 'UNKNOWN'}"
            ent["by_type"][label] = ent["by_type"].get(label, 0) + int(er["cnt"])

        streams_out: dict[str, dict[str, Any]] = {}
        status_counts_summary: dict[str, int] = {}

        for sid in all_stream_ids:
            st = cfg_streams.get(sid)
            succ_row = latest_succ_row_by_stream.get(sid)
            succ_count = int(
                conn.execute(
                    "SELECT COUNT(*) FROM captures WHERE stream_id = ? AND capture_status = 'SUCCESS'",
                    (sid,),
                ).fetchone()[0]
            )
            err_info = errors_by_stream.get(sid, {"total_error_attempts": 0, "by_type": {}})
            miss_info = missing_by_stream.get(
                sid,
                {
                    "total_missing_captures": 0,
                    "reasons": {
                        "no_attempt_worker_or_host_offline": 0,
                        "attempt_exhausted_upstream_error": 0,
                        "error_class_breakdown": {},
                    },
                    "late_recovered_count": 0,
                    "first_missing_slot_utc": None,
                    "last_missing_slot_utc": None,
                    "recovery_status": "NONE",
                },
            )
            # Strip internal ms keys from serialized missing_slots
            miss_clean = {
                k: v for k, v in miss_info.items()
                if k not in ("first_missing_slot_ms", "last_missing_slot_ms")
            }

            latest_obs_ms = int(succ_row["response_received_ms"]) if succ_row is not None else None
            latest_slot_ms = int(succ_row["scheduled_slot_ms"]) if succ_row is not None else None
            age_s = round(max(0.0, (now - latest_obs_ms) / 1000.0), 1) if latest_obs_ms is not None else None

            expected_overdue = None
            ontime_overdue = None
            late_overdue = None
            missing_overdue = None
            unreconciled_overdue = None
            last_expected_overdue_slot_ms = None
            freshness_status = "UNKNOWN"
            freshness_reason = "Stream contract missing from streams.json"

            if st is not None:
                first_slot = next(st.expected_slots(st.activation_ms, st.activation_ms + st.cadence_ms), None)
                overdue_cutoff = now - st.grace_ms - st.retry_budget_ms
                cand_last = st.slot_at_or_before(overdue_cutoff)
                if first_slot is not None and first_slot <= cand_last:
                    last_expected_overdue_slot_ms = cand_last
                    expected_overdue = max(0, (cand_last - first_slot) // st.cadence_ms + 1)
                    ontime_overdue = int(
                        conn.execute(
                            """
                            SELECT COUNT(DISTINCT scheduled_slot_ms) FROM captures
                            WHERE stream_id = ? AND capture_status = 'SUCCESS'
                              AND capture_origin = 'NATIVE_REALTIME'
                              AND response_received_ms <= scheduled_slot_ms + ?
                              AND scheduled_slot_ms BETWEEN ? AND ?
                            """,
                            (sid, st.grace_ms, first_slot, cand_last),
                        ).fetchone()[0]
                    )
                    late_overdue = int(
                        conn.execute(
                            """
                            SELECT COUNT(DISTINCT scheduled_slot_ms) FROM captures
                            WHERE stream_id = ? AND capture_status = 'SUCCESS'
                              AND capture_origin = 'NATIVE_LATE'
                              AND scheduled_slot_ms BETWEEN ? AND ?
                            """,
                            (sid, first_slot, cand_last),
                        ).fetchone()[0]
                    )
                    missing_overdue = int(
                        conn.execute(
                            """
                            SELECT COUNT(DISTINCT scheduled_slot_ms) FROM captures
                            WHERE stream_id = ? AND capture_status = 'MISSING_CAPTURE'
                              AND scheduled_slot_ms BETWEEN ? AND ?
                            """,
                            (sid, first_slot, cand_last),
                        ).fetchone()[0]
                    )
                    accounted = int(
                        conn.execute(
                            """
                            SELECT COUNT(DISTINCT scheduled_slot_ms) FROM captures
                            WHERE stream_id = ?
                              AND capture_status IN ('SUCCESS', 'MISSING_CAPTURE')
                              AND scheduled_slot_ms BETWEEN ? AND ?
                            """,
                            (sid, first_slot, cand_last),
                        ).fetchone()[0]
                    )
                    unreconciled_overdue = max(0, expected_overdue - accounted)
                else:
                    expected_overdue = 0
                    ontime_overdue = 0
                    late_overdue = 0
                    missing_overdue = 0
                    unreconciled_overdue = 0

                if last_expected_overdue_slot_ms is None:
                    if succ_row is not None:
                        freshness_status = "HEALTHY"
                        freshness_reason = "Captured prior to first overdue cutoff"
                    else:
                        freshness_status = "UNKNOWN"
                        freshness_reason = "No overdue slot elapsed since activation"
                else:
                    # Check whether latest expected overdue slot is declared MISSING_CAPTURE
                    latest_overdue_missing = conn.execute(
                        """
                        SELECT 1 FROM captures
                        WHERE stream_id = ? AND scheduled_slot_ms = ? AND capture_status = 'MISSING_CAPTURE'
                        LIMIT 1
                        """,
                        (sid, last_expected_overdue_slot_ms),
                    ).fetchone() is not None

                    if latest_slot_ms is None or latest_slot_ms < last_expected_overdue_slot_ms:
                        if latest_overdue_missing:
                            freshness_status = "MISSING_CAPTURE"
                            freshness_reason = (
                                f"Latest expected slot {stamp(last_expected_overdue_slot_ms)} declared MISSING_CAPTURE"
                            )
                        else:
                            freshness_status = "STALE"
                            freshness_reason = (
                                f"Latest success precedes overdue slot {stamp(last_expected_overdue_slot_ms)} "
                                f"(past grace {st.grace_s}s + retry_budget {st.retry_budget_s}s)"
                            )
                    else:
                        # Latest expected overdue slot succeeded; check contract degradation
                        latest_late = (
                            succ_row["capture_origin"] == "NATIVE_LATE"
                            or int(succ_row["response_received_ms"]) > latest_slot_ms + st.grace_ms
                        )
                        latest_had_retry = int(succ_row["attempt_no"]) > 1
                        latest_drift = bool(succ_row["schema_drift_detected"])
                        reasons_deg: list[str] = []
                        if latest_late:
                            reasons_deg.append("latest_capture_exceeded_grace")
                        if latest_had_retry:
                            reasons_deg.append(f"latest_slot_required_attempt_{int(succ_row['attempt_no'])}")
                        if latest_drift:
                            reasons_deg.append("latest_slot_schema_drift")
                        if unreconciled_overdue and unreconciled_overdue > 0:
                            reasons_deg.append(f"unreconciled_overdue_slots={unreconciled_overdue}")
                        if reasons_deg:
                            freshness_status = "DEGRADED"
                            freshness_reason = "; ".join(reasons_deg)
                        else:
                            freshness_status = "HEALTHY"
                            freshness_reason = "On-time within collector cadence/grace contract"

            status_counts_summary[freshness_status] = status_counts_summary.get(freshness_status, 0) + 1
            cursor_ms = reconciler_cursor.get(sid)

            streams_out[sid] = {
                "expected_cadence_s": st.cadence_s if st is not None else None,
                "offset_s": st.offset_s if st is not None else None,
                "grace_s": st.grace_s if st is not None else None,
                "retry_budget_s": st.retry_budget_s if st is not None else None,
                "active_from_utc": st.active_from_utc if st is not None else None,
                "latest_success_observed_at_utc": stamp(latest_obs_ms) if latest_obs_ms is not None else None,
                "latest_success_slot_utc": stamp(latest_slot_ms) if latest_slot_ms is not None else None,
                "latest_capture_age_seconds": age_s,
                "last_expected_overdue_slot_utc": (
                    stamp(last_expected_overdue_slot_ms) if last_expected_overdue_slot_ms is not None else None
                ),
                "reconciler_cursor_slot_utc": stamp(cursor_ms) if cursor_ms is not None else None,
                "freshness_status": freshness_status,
                "freshness_reason": freshness_reason,
                "success_count": succ_count,
                "expected_overdue_slots": expected_overdue,
                "ontime_success_slots": ontime_overdue,
                "late_success_slots": late_overdue,
                "missing_overdue_slots": missing_overdue,
                "unreconciled_overdue_slots": unreconciled_overdue,
                "error_counts": err_info,
                "missing_slots": miss_clean,
            }

        clk = conn.execute(
            """
            SELECT response_received_ms, rtt_ms, offset_midpoint_ms, offset_error_bound_ms
            FROM clock_checks
            ORDER BY response_received_ms DESC
            LIMIT 1
            """
        ).fetchone()
        clock_latest = None
        if clk is not None:
            clock_latest = {
                "checked_at_utc": stamp(int(clk["response_received_ms"])),
                "rtt_ms": round(float(clk["rtt_ms"]), 2),
                "offset_midpoint_ms": round(float(clk["offset_midpoint_ms"]), 2),
                "offset_error_bound_ms": round(float(clk["offset_error_bound_ms"]), 2),
            }

        telemetry: dict[str, Any] = {}
        for sid in TELEMETRY_STREAMS:
            t = _extract_latest_stream_telemetry(conn, root, sid)
            if t is not None:
                telemetry[sid] = t

        spot_close = (telemetry.get("spot_kline_5m") or {}).get("close")
        perp_close = (telemetry.get("um_kline_5m") or {}).get("close")
        if spot_close and perp_close and spot_close > 0.0:
            telemetry["derived_perp_spot_kline_basis_bps"] = round(((perp_close / spot_close) - 1.0) * 10_000.0, 3)

        seals = _latest_seal_summary(root, cfg_streams, now)
        worker_lock_present = (root / "worker.lock").exists()

        # Overall collector operational status (contract-derived)
        if not streams_out:
            overall_status = "UNKNOWN"
        else:
            worst_stream = max(
                (v["freshness_status"] for v in streams_out.values()),
                key=lambda s: STATUS_SEVERITY.get(s, 1),
            )
            if quick_check != "ok" or not worker_lock_present or seals.get("seal_up_to_date") is False:
                overall_status = (
                    worst_stream
                    if STATUS_SEVERITY.get(worst_stream, 0) > STATUS_SEVERITY["DEGRADED"]
                    else "DEGRADED"
                )
            else:
                overall_status = worst_stream

        return {
            "evidence_root": str(root),
            "config_present": bool(cfg_streams),
            "config_sha256": config_sha256,
            "sqlite_quick_check": quick_check,
            "worker_lock_present": worker_lock_present,
            "overall_status": overall_status,
            "stream_status_counts": status_counts_summary,
            "seals": seals,
            "latest_clock_check": clock_latest,
            "summary": {
                "configured_streams": len(cfg_streams),
                "observed_streams": len(observed_stream_ids),
                "streams_with_success": sum(1 for v in streams_out.values() if v["success_count"] > 0),
                "total_success_captures": sum(v["success_count"] for v in streams_out.values()),
                "total_missing_captures": missing_classification["total_missing_captures"],
                "total_error_attempts": sum(v["error_counts"]["total_error_attempts"] for v in streams_out.values()),
            },
            "missing_slot_classification": missing_classification,
            "streams": streams_out,
            "market_telemetry": telemetry,
        }
    finally:
        conn.close()


def _load_frozen_model_meta_readonly(model_path: Path) -> dict[str, Any] | None:
    if not model_path.is_file():
        return None
    try:
        raw = model_path.read_bytes()
        obj = json.loads(raw.decode("utf-8"))
        return {
            "model_id": obj.get("model_id"),
            "model_version": obj.get("model_version"),
            "model_name": obj.get("model_name"),
            "horizon_days": obj.get("horizon_days"),
            "artifact_sha256": obj.get("artifact_sha256"),
            "model_fingerprint": obj.get("model_fingerprint"),
            "forecast_floor": obj.get("forecast_floor"),
            "frozen_training_start_utc": obj.get("frozen_training_start_utc"),
            "frozen_training_end_utc": obj.get("frozen_training_end_utc"),
        }
    except Exception:
        return None


def _readonly_absent_slots(
    conn: sqlite3.Connection,
    active_from_date_utc: str | None,
    now_ms: int,
) -> list[str]:
    if not active_from_date_utc:
        return []
    start_day = datetime.strptime(active_from_date_utc, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    now_dt = datetime.fromtimestamp(now_ms / 1000.0, tz=timezone.utc)
    recorded = {
        r["scheduled_decision_utc"]
        for r in conn.execute("SELECT scheduled_decision_utc FROM forecast_ledger").fetchall()
    }
    absent: list[str] = []
    cur = start_day
    while cur.date() <= now_dt.date():
        target_start_ms = int((cur + timedelta(minutes=5)).timestamp() * 1000)
        if now_ms >= target_start_ms:
            sched_utc = stamp(int((cur + timedelta(minutes=2)).timestamp() * 1000))
            if sched_utc not in recorded:
                absent.append(sched_utc)
        cur += timedelta(days=1)
    return absent


def inspect_forward_har_readonly(
    forecast_root: Path | str,
    *,
    db_name: str = "har_rv_forward.sqlite",
    model_1d: str = "har_rv_1d_frozen_v1.json",
    model_3d: str = "har_rv_3d_frozen_v1.json",
    now_ms: int | None = None,
    blinded: bool = True,
) -> dict[str, Any]:
    root = Path(forecast_root).resolve()
    now = utc_ms() if now_ms is None else now_ms
    db_path = root / db_name
    sched_meta = load_schedule_meta(root)
    active_from = sched_meta.get("active_from_date_utc") if sched_meta else None

    models_dir = root / "models"
    meta_1d = _load_frozen_model_meta_readonly(models_dir / model_1d)
    meta_3d = _load_frozen_model_meta_readonly(models_dir / model_3d)
    floor_by_h = {
        "1d": float(meta_1d["forecast_floor"]) if (meta_1d and meta_1d.get("forecast_floor") is not None) else 1e-12,
        "3d": float(meta_3d["forecast_floor"]) if (meta_3d and meta_3d.get("forecast_floor") is not None) else 1e-12,
    }

    conn = _open_readonly_sqlite(db_path)
    try:
        quick_check = conn.execute("PRAGMA quick_check").fetchone()[0]
        by_status = {
            r["run_status"]: int(r["cnt"])
            for r in conn.execute(
                "SELECT run_status, COUNT(*) AS cnt FROM forecast_ledger GROUP BY run_status"
            ).fetchall()
        }
        absent_slots = _readonly_absent_slots(conn, active_from, now)
        latest_row = conn.execute(
            """
            SELECT forecast_id, scheduled_decision_utc, actual_emitted_at_utc,
                   input_data_cutoff_utc, target_start_utc, target_end_1d_utc,
                   target_end_3d_utc, run_status, model_sha_1d, model_sha_3d,
                   input_provenance, rv_hat_1d, rv_hat_3d, detail_json
            FROM forecast_ledger
            ORDER BY scheduled_decision_utc DESC
            LIMIT 1
            """
        ).fetchone()

        latest_forecast = None
        if latest_row is not None:
            detail = {}
            if latest_row["detail_json"]:
                try:
                    detail = json.loads(latest_row["detail_json"])
                except json.JSONDecodeError:
                    detail = {}
            rv1 = float(latest_row["rv_hat_1d"]) if latest_row["rv_hat_1d"] is not None else None
            rv3 = float(latest_row["rv_hat_3d"]) if latest_row["rv_hat_3d"] is not None else None

            deadline_status = "UNKNOWN"
            deadline_margin_s = None
            if latest_row["actual_emitted_at_utc"] and latest_row["target_start_utc"]:
                emitted_ms = parse_stamp(latest_row["actual_emitted_at_utc"])
                target_start_ms = parse_stamp(latest_row["target_start_utc"])
                deadline_margin_s = round((target_start_ms - emitted_ms) / 1000.0, 3)
                if latest_row["run_status"] == "EMITTED" and emitted_ms < target_start_ms:
                    deadline_status = "ON_TIME_BEFORE_TARGET_START"
                else:
                    deadline_status = "MISSED_DEADLINE"
            elif latest_row["run_status"] == "MISSED":
                deadline_status = "MISSED_DEADLINE"

            latest_forecast = {
                "forecast_id": latest_row["forecast_id"],
                "run_status": latest_row["run_status"],
                "deadline_status": deadline_status,
                "deadline_margin_seconds": deadline_margin_s,
                "scheduled_decision_utc": latest_row["scheduled_decision_utc"],
                "actual_emitted_at_utc": latest_row["actual_emitted_at_utc"],
                "input_data_cutoff_utc": latest_row["input_data_cutoff_utc"],
                "target_start_utc": latest_row["target_start_utc"],
                "target_end_1d_utc": latest_row["target_end_1d_utc"],
                "target_end_3d_utc": latest_row["target_end_3d_utc"],
                "input_provenance": latest_row["input_provenance"],
                "model_sha_1d": latest_row["model_sha_1d"],
                "model_sha_3d": latest_row["model_sha_3d"],
                "rv_hat_1d": rv1,
                "rv_hat_3d": rv3,
                "ann_vol_1d_pct": _annualized_vol_pct(rv1),
                "ann_vol_3d_pct": _annualized_vol_pct(rv3),
                "input_features": detail.get("features"),
            }

        emitted_rows = conn.execute(
            """
            SELECT forecast_id, scheduled_decision_utc, target_end_1d_utc, target_end_3d_utc,
                   rv_hat_1d, rv_hat_3d, detail_json
            FROM forecast_ledger
            WHERE run_status = 'EMITTED'
            ORDER BY scheduled_decision_utc ASC
            """
        ).fetchall()
        emitted_by_id = {r["forecast_id"]: r for r in emitted_rows}

        outcomes: dict[str, Any] = {}
        for h_key in ("1d", "3d"):
            end_col = "target_end_1d_utc" if h_key == "1d" else "target_end_3d_utc"
            pred_col = "rv_hat_1d" if h_key == "1d" else "rv_hat_3d"
            o_rows = conn.execute(
                """
                SELECT forecast_id, outcome_observed_at, realized_rv, outcome_data_sha,
                       coverage_status, qlike, mse_contribution, mae_contribution
                FROM forecast_outcomes
                WHERE horizon = ?
                ORDER BY outcome_observed_at ASC, forecast_id ASC
                """,
                (h_key,),
            ).fetchall()
            done_ids = {r["forecast_id"] for r in o_rows}

            pending_not_mature = 0
            mature_awaiting_eval = 0
            next_end_ms: int | None = None
            next_elig_ms: int | None = None
            for er in emitted_rows:
                if er["forecast_id"] in done_ids:
                    continue
                t_end_ms = parse_stamp(er[end_col])
                elig_ms = t_end_ms + OUTCOME_MATURATION_BUFFER_MS
                if now >= elig_ms:
                    mature_awaiting_eval += 1
                else:
                    pending_not_mature += 1
                    if next_elig_ms is None or elig_ms < next_elig_ms:
                        next_end_ms = t_end_ms
                        next_elig_ms = elig_ms

            ready = [r for r in o_rows if r["coverage_status"] == FEATURE_READY]
            gaps = [r for r in o_rows if r["coverage_status"] != FEATURE_READY]
            n_ok = len(ready)
            invalid_val_count = sum(
                1 for r in ready
                if (
                    r["realized_rv"] is None
                    or not math.isfinite(float(r["realized_rv"]))
                    or float(r["realized_rv"]) < 0.0
                    or r["qlike"] is None
                    or not math.isfinite(float(r["qlike"]))
                )
            )

            if blinded:
                outcomes[h_key] = {
                    "monitoring_mode": "BLINDED_OPERATIONAL_ONLY",
                    "mature_valid_count": n_ok,
                    "coverage_gap_count": len(gaps),
                    "invalid_or_non_finite_outcome_count": invalid_val_count,
                    "pending_not_yet_mature_count": pending_not_mature,
                    "mature_eligible_awaiting_eval_count": mature_awaiting_eval,
                    "next_maturity_target_end_utc": stamp(next_end_ms) if next_end_ms is not None else None,
                    "next_maturation_eligible_utc": stamp(next_elig_ms) if next_elig_ms is not None else None,
                    "hours_until_next_maturity": (
                        round(max(0.0, (next_elig_ms - now) / 3_600_000.0), 2) if next_elig_ms is not None else None
                    ),
                    "latest_mature_outcome_observed_at": ready[-1]["outcome_observed_at"] if ready else None,
                    "latest_mature_outcome": None,
                    "mean_qlike": None,
                    "mean_mse": None,
                    "mean_mae": None,
                    "baseline_comparison": {
                        "status": "BLINDED_UNDER_HAR_RV_FORWARD_EVAL_V1",
                        "peeking_prohibited_until_utc": "2027-06-13T00:30:00Z",
                    },
                }
                continue

            latest_mature = None
            if ready:
                lr = ready[-1]
                parent = emitted_by_id.get(lr["forecast_id"])
                rv_real = float(lr["realized_rv"]) if lr["realized_rv"] is not None else None
                latest_mature = {
                    "forecast_id": lr["forecast_id"],
                    "scheduled_decision_utc": parent["scheduled_decision_utc"] if parent else None,
                    "outcome_observed_at": lr["outcome_observed_at"],
                    "predicted_rv": float(parent[pred_col]) if (parent and parent[pred_col] is not None) else None,
                    "realized_rv": rv_real,
                    "realized_ann_vol_pct": _annualized_vol_pct(rv_real),
                    "qlike": round(float(lr["qlike"]), 6) if lr["qlike"] is not None else None,
                    "mse_contribution": round(float(lr["mse_contribution"]), 8) if lr["mse_contribution"] is not None else None,
                    "mae_contribution": round(float(lr["mae_contribution"]), 6) if lr["mae_contribution"] is not None else None,
                    "coverage_status": lr["coverage_status"],
                }

            # Causal baseline comparison vs B0_Last_RV (detail_json.features.rv_1d),
            # never calculating or claiming model skill from n < 2 forecasts.
            paired_har_qlike: list[float] = []
            paired_b0_qlike: list[float] = []
            paired_har_mse: list[float] = []
            paired_b0_mse: list[float] = []
            paired_har_mae: list[float] = []
            paired_b0_mae: list[float] = []
            floor_h = floor_by_h[h_key]
            for r in ready:
                parent = emitted_by_id.get(r["forecast_id"])
                if parent is None or r["realized_rv"] is None or r["qlike"] is None:
                    continue
                det = {}
                if parent["detail_json"]:
                    try:
                        det = json.loads(parent["detail_json"])
                    except json.JSONDecodeError:
                        det = {}
                rv_1d_feat = (det.get("features") or {}).get("rv_1d")
                if rv_1d_feat is None:
                    continue
                b0_hat = max(floor_h, float(rv_1d_feat))
                y_real = float(r["realized_rv"])
                b0_q = _qlike_loss(y_real, b0_hat)
                if b0_q is None:
                    continue
                paired_har_qlike.append(float(r["qlike"]))
                paired_b0_qlike.append(b0_q)
                paired_har_mse.append(float(r["mse_contribution"]))
                paired_b0_mse.append((y_real - b0_hat) ** 2)
                paired_har_mae.append(float(r["mae_contribution"]))
                paired_b0_mae.append(abs(y_real - b0_hat))

            n_paired = len(paired_har_qlike)
            if n_paired == 0:
                baseline_cmp: dict[str, Any] = {
                    "causal_baseline": "B0_Last_RV (input rv_1d)",
                    "status": "PENDING_MATURE_OUTCOMES",
                    "paired_n": 0,
                    "mean_qlike_diff_vs_last_rv": None,
                    "skill_assessment": "NOT_EVALUABLE (0 mature outcomes)",
                }
            elif n_paired == 1:
                baseline_cmp = {
                    "causal_baseline": "B0_Last_RV (input rv_1d)",
                    "status": "SINGLE_OUTCOME_NO_SKILL_INFERENCE",
                    "paired_n": 1,
                    "single_observation_har_qlike": round(paired_har_qlike[0], 6),
                    "single_observation_last_rv_qlike": round(paired_b0_qlike[0], 6),
                    "mean_qlike_diff_vs_last_rv": None,
                    "skill_assessment": "INSUFFICIENT_SAMPLE (do not calculate model skill from a single forecast)",
                }
            else:
                h_q = sum(paired_har_qlike) / n_paired
                b_q = sum(paired_b0_qlike) / n_paired
                h_mse = sum(paired_har_mse) / n_paired
                b_mse = sum(paired_b0_mse) / n_paired
                h_mae = sum(paired_har_mae) / n_paired
                b_mae = sum(paired_b0_mae) / n_paired
                baseline_cmp = {
                    "causal_baseline": "B0_Last_RV (input rv_1d)",
                    "status": "ACCUMULATING_DESCRIPTIVE_ONLY",
                    "paired_n": n_paired,
                    "har_mean_qlike": round(h_q, 6),
                    "last_rv_mean_qlike": round(b_q, 6),
                    "mean_qlike_diff_vs_last_rv": round(h_q - b_q, 6),
                    "har_mean_mse": round(h_mse, 8),
                    "last_rv_mean_mse": round(b_mse, 8),
                    "har_mean_mae": round(h_mae, 6),
                    "last_rv_mean_mae": round(b_mae, 6),
                    "skill_assessment": f"DESCRIPTIVE_MONITORING_ONLY (n={n_paired}; not confirmatory)",
                }

            outcomes[h_key] = {
                "mature_valid_count": n_ok,
                "coverage_gap_count": len(gaps),
                "pending_not_yet_mature_count": pending_not_mature,
                "mature_eligible_awaiting_eval_count": mature_awaiting_eval,
                "next_maturity_target_end_utc": stamp(next_end_ms) if next_end_ms is not None else None,
                "next_maturation_eligible_utc": stamp(next_elig_ms) if next_elig_ms is not None else None,
                "hours_until_next_maturity": (
                    round(max(0.0, (next_elig_ms - now) / 3_600_000.0), 2) if next_elig_ms is not None else None
                ),
                "latest_mature_outcome": latest_mature,
                "mean_qlike": round(sum(float(r["qlike"]) for r in ready) / n_ok, 6) if n_ok >= 2 else None,
                "mean_mse": round(sum(float(r["mse_contribution"]) for r in ready) / n_ok, 8) if n_ok >= 2 else None,
                "mean_mae": round(sum(float(r["mae_contribution"]) for r in ready) / n_ok, 6) if n_ok >= 2 else None,
                "baseline_comparison": baseline_cmp,
            }

        recorded_missed = by_status.get("MISSED", 0)
        return {
            "forecast_root": str(root),
            "ledger_db_path": str(db_path),
            "monitoring_mode": "BLINDED_OPERATIONAL_ONLY" if blinded else "UNBLINDED_POST_EVAL",
            "sqlite_quick_check": quick_check,
            "schedule_meta_present": (root / SCHEDULE_META_FILENAME).is_file(),
            "schedule_active_from_date_utc": active_from,
            "models": {
                "1d": meta_1d,
                "3d": meta_3d,
                "ledger_hashes_match_artifacts": (
                    (latest_forecast["model_sha_1d"] == meta_1d["artifact_sha256"] and
                     latest_forecast["model_sha_3d"] == meta_3d["artifact_sha256"])
                    if (latest_forecast and meta_1d and meta_3d)
                    else None
                ),
            },
            "forecasts_emitted": by_status.get("EMITTED", 0),
            "recorded_missed_runs": recorded_missed,
            "absent_unrecorded_missed_runs": len(absent_slots),
            "absent_unrecorded_missed_slots": absent_slots,
            "total_missed_runs": recorded_missed + len(absent_slots),
            "skipped_data_quality_runs": by_status.get("SKIPPED_DATA_QUALITY", 0),
            "latest_forecast": latest_forecast,
            "outcomes": outcomes,
        }
    finally:
        conn.close()


def build_market_brief(
    *,
    evidence_root: Path | str | None = None,
    forecast_root: Path | str | None = None,
    now_ms: int | None = None,
    blinded: bool = True,
) -> dict[str, Any]:
    now = utc_ms() if now_ms is None else now_ms
    pit = inspect_native_pit_readonly(evidence_root, now_ms=now) if evidence_root is not None else None
    har = inspect_forward_har_readonly(forecast_root, now_ms=now, blinded=blinded) if forecast_root is not None else None

    return {
        "schema_version": "besttime-market-brief-v1.2",
        "generated_at_utc": stamp(now),
        "mode": "READ_ONLY_MONITORING",
        "governance": {
            "alpha_status": "NO_NEW_ALPHA_CANDIDATE",
            "eval_protocol": "HAR_RV_FORWARD_EVAL_V1",
            "outcome_monitoring_mode": "BLINDED_OPERATIONAL_ONLY" if blinded else "UNBLINDED_POST_EVAL",
            "live_trading": "DISABLED",
            "trading_signal": "NONE",
            "db_access_mode": "SQLITE_URI_MODE_RO",
        },
        "native_pit": pit,
        "har_rv_forward": har,
    }


def render_market_brief_text(brief: dict[str, Any]) -> str:
    lines = [
        f"=== Besttime-Crypto BTC Market Risk & PIT Operational Brief ({brief['generated_at_utc']}) ===",
        f"Mode: {brief['mode']} | Alpha: {brief['governance']['alpha_status']} | Live Trading: {brief['governance']['live_trading']}",
    ]
    pit = brief.get("native_pit")
    if pit:
        s = pit["summary"]
        seals = pit["seals"]
        mc = pit["missing_slot_classification"]
        clk = pit.get("latest_clock_check")
        clk_txt = (
            f"offset={clk['offset_midpoint_ms']}ms (+/-{clk['offset_error_bound_ms']}ms, rtt={clk['rtt_ms']}ms)"
            if clk else "NONE"
        )
        lines.extend([
            "",
            "[Native-PIT Collector Data Quality]",
            f"  Status={pit['overall_status']} | DB quick_check={pit['sqlite_quick_check']} | "
            f"worker.lock={pit['worker_lock_present']} | streams={s['streams_with_success']}/{s['configured_streams']} | "
            f"ok={s['total_success_captures']} missing={s['total_missing_captures']} err={s['total_error_attempts']}",
            f"  Seals: {seals['sealed_days_count']} day(s), latest={seals['latest_sealed_day_utc']} "
            f"(expected={seals['expected_latest_sealable_day_utc']}, up_to_date={seals['seal_up_to_date']}) | Clock: {clk_txt}",
            f"  Missing-Slot Classification (total={mc['total_missing_captures']}, all_recovered={mc['all_clusters_recovered']}): "
            f"offline_no_attempt={mc['no_attempt_worker_or_host_offline']}, "
            f"upstream_attempt_exhausted={mc['attempt_exhausted_upstream_error']} {mc['error_class_breakdown'] or ''}".rstrip(),
        ])
        for cl in mc["clusters"]:
            lines.append(
                f"    Cluster: {cl['start_slot_utc']} .. {cl['end_slot_utc']} ({cl['span_hours']}h) | "
                f"slots={cl['missing_slot_count']} streams={cl['affected_streams_count']} | "
                f"reason={cl['primary_reason']} | recovery={cl['recovery_status']}"
            )
        lines.append("  Per-Stream Status (cadence | age | status | missing/recovery | errors | latest_obs):")
        for sid, info in sorted(pit["streams"].items()):
            ms = info["missing_slots"]
            ec = info["error_counts"]["total_error_attempts"]
            lines.append(
                f"    {sid:<24} cad={str(info['expected_cadence_s'])+'s':<6} "
                f"age={str(info['latest_capture_age_seconds'])+'s':<8} "
                f"status={info['freshness_status']:<15} "
                f"miss={ms['total_missing_captures']}({ms['recovery_status']}) "
                f"err={ec:<3} obs={info['latest_success_observed_at_utc']}"
            )
        mt = pit.get("market_telemetry") or {}
        spot = mt.get("spot_kline_5m") or {}
        perp = mt.get("um_kline_5m") or {}
        prem = mt.get("um_premium") or {}
        fset = mt.get("um_funding_settled") or {}
        oi = mt.get("um_oi_now") or {}
        dvol = mt.get("deribit_dvol_btc") or {}
        opt = mt.get("deribit_opt_summary_btc") or {}
        lines.append("  Latest Observed Market Telemetry (by response_received_ms):")
        if spot.get("close") is not None or perp.get("close") is not None:
            lines.append(
                f"    BTC 5m Close: spot={spot.get('close')} perp={perp.get('close')} "
                f"kline_basis={mt.get('derived_perp_spot_kline_basis_bps')} bps "
                f"(obs {perp.get('observed_at_utc') or spot.get('observed_at_utc')})"
            )
        if prem:
            lines.append(
                f"    Perp Funding/Basis: mark_index_basis={prem.get('mark_index_basis_bps')} bps | "
                f"pred_funding={prem.get('predicted_funding_rate_bps_8h')} bps/8h "
                f"({prem.get('predicted_funding_ann_pct')}%/yr) | "
                f"settled={fset.get('settled_funding_rate_bps_8h')} bps/8h "
                f"(obs {prem.get('observed_at_utc')})"
            )
        if oi:
            lines.append(
                f"    Perp OI: {oi.get('open_interest_btc')} BTC (obs {oi.get('observed_at_utc')})"
            )
        if dvol or opt:
            lines.append(
                f"    Deribit Options/IV: 30D_DVOL={dvol.get('dvol_30d_index_pct')}% | "
                f"chain={opt.get('instrument_count')} inst, valid_iv={opt.get('valid_mark_iv_count')}, "
                f"quoted={opt.get('quoted_bid_ask_count')}, med_spread={opt.get('median_rel_spread_pct')}% "
                f"(obs {dvol.get('observed_at_utc') or opt.get('observed_at_utc')})"
            )

    har = brief.get("har_rv_forward")
    if har:
        lf = har.get("latest_forecast") or {}
        m1 = (har.get("models") or {}).get("1d") or {}
        m3 = (har.get("models") or {}).get("3d") or {}
        lines.extend([
            "",
            "[HAR-RV Forward Volatility Benchmark (Frozen B2 — 1D/3D Realized Variance)]",
            f"  DB quick_check={har['sqlite_quick_check']} | emitted={har['forecasts_emitted']} | "
            f"missed={har['total_missed_runs']} (recorded={har['recorded_missed_runs']}, absent={har['absent_unrecorded_missed_runs']}) | "
            f"hash_match={har['models'].get('ledger_hashes_match_artifacts')}",
        ])
        if m1 or m3:
            lines.append(
                f"  Models: 1D={m1.get('model_version')} (sha={str(m1.get('artifact_sha256'))[:12]}...) | "
                f"3D={m3.get('model_version')} (sha={str(m3.get('artifact_sha256'))[:12]}...)"
            )
        if lf:
            lines.append(
                f"  Latest ({lf['run_status']} / {lf['deadline_status']}, margin={lf['deadline_margin_seconds']}s): "
                f"cutoff={lf['input_data_cutoff_utc']} emitted={lf['actual_emitted_at_utc']}"
            )
            lines.append(
                f"    1D Forecast: rv_hat={lf['rv_hat_1d']} (ann_vol={lf['ann_vol_1d_pct']}%) | "
                f"3D Forecast: rv_hat={lf['rv_hat_3d']} (ann_vol={lf['ann_vol_3d_pct']}%)"
            )
        for h_key in ("1d", "3d"):
            o = har["outcomes"][h_key]
            bc = o["baseline_comparison"]
            if har.get("monitoring_mode") == "BLINDED_OPERATIONAL_ONLY":
                lines.append(
                    f"  Outcomes {h_key.upper()} [BLINDED]: mature_valid={o['mature_valid_count']} gaps={o['coverage_gap_count']} "
                    f"invalid={o['invalid_or_non_finite_outcome_count']} pending={o['pending_not_yet_mature_count']} "
                    f"awaiting_eval={o['mature_eligible_awaiting_eval_count']} "
                    f"(next_eligible={o['next_maturation_eligible_utc']}, in {o['hours_until_next_maturity']}h) | "
                    f"status={bc['status']}"
                )
            else:
                lm = o["latest_mature_outcome"]
                real_txt = f"latest_realized_rv={lm['realized_rv']}" if lm else "latest_realized_rv=PENDING"
                lines.append(
                    f"  Outcomes {h_key.upper()}: mature_valid={o['mature_valid_count']} gaps={o['coverage_gap_count']} "
                    f"pending={o['pending_not_yet_mature_count']} awaiting_eval={o['mature_eligible_awaiting_eval_count']} "
                    f"(next_eligible={o['next_maturation_eligible_utc']}, in {o['hours_until_next_maturity']}h) | "
                    f"{real_txt} | vs_B0_Last_RV: {bc['status']}"
                    + (f" (dQLIKE={bc['mean_qlike_diff_vs_last_rv']})" if bc.get("mean_qlike_diff_vs_last_rv") is not None else "")
                )
    return "\n".join(lines)


def _run_risk_profile_cli(args: argparse.Namespace, ap: argparse.ArgumentParser) -> int:
    """Opt-in P1 Descriptive-Only Risk & Scenario Profile CLI (read-only, zero HAR-RV access)."""
    if args.forecast_root is not None:
        ap.error("--forecast-root is prohibited with --risk-profile (HAR-RV forward outcomes are off-limits)")
    if not args.venue or not args.instrument_type or not args.symbol or not args.as_of_utc:
        ap.error("--risk-profile requires --venue, --instrument-type, --symbol, and --as-of-utc")

    from .risk_contract import (
        CostAssumptions,
        HypotheticalPosition,
        InstrumentIdentity,
        RiskProfileRequest,
    )
    from .risk_geometry import build_risk_profile, render_risk_profile_text

    def _bps_to_rate(val: float | None) -> float | None:
        return (val / 10_000.0) if val is not None else None

    position = None
    if args.side is not None or args.entry_price is not None:
        if args.side is None or args.entry_price is None:
            ap.error("Hypothetical position requires both --side and --entry-price")
        position = HypotheticalPosition(
            side=args.side,
            entry_price=args.entry_price,
            quantity_base=args.quantity_base,
            notional_usd=args.notional_usd,
            stop_loss_price=args.stop_loss,
            take_profit_price=args.take_profit,
            margin_model=args.margin_model,
            leverage=args.leverage,
            collateral_currency=args.collateral_currency,
            collateral_amount=args.collateral_amount,
            maintenance_margin_rate=args.mmr,
            fee_reserve_amount=args.fee_reserve,
            contract_size_usd=args.contract_size_usd,
            mark_price_convention=args.mark_price_convention,
        )

    cost_fields = (
        args.entry_fee_bps,
        args.exit_fee_bps,
        args.tp_exit_fee_bps,
        args.sl_exit_fee_bps,
        args.entry_slippage_bps,
        args.tp_exit_slippage_bps,
        args.sl_exit_slippage_bps,
        args.half_spread_bps,
        args.liq_fee_bps,
        args.funding_rate_bps_8h,
        args.holding_hours,
    )
    costs = None
    if any(x is not None for x in cost_fields):
        costs = CostAssumptions(
            entry_fee_rate=_bps_to_rate(args.entry_fee_bps),
            exit_fee_rate=_bps_to_rate(args.exit_fee_bps),
            tp_exit_fee_rate=_bps_to_rate(args.tp_exit_fee_bps),
            sl_exit_fee_rate=_bps_to_rate(args.sl_exit_fee_bps),
            entry_slippage_rate=_bps_to_rate(args.entry_slippage_bps),
            tp_exit_slippage_rate=_bps_to_rate(args.tp_exit_slippage_bps),
            sl_exit_slippage_rate=_bps_to_rate(args.sl_exit_slippage_bps),
            half_spread_rate=_bps_to_rate(args.half_spread_bps),
            liquidation_fee_rate=_bps_to_rate(args.liq_fee_bps),
            holding_funding_rate_per_8h=_bps_to_rate(args.funding_rate_bps_8h),
            holding_hours=args.holding_hours,
        )

    req = RiskProfileRequest(
        instrument=InstrumentIdentity(
            venue=args.venue,
            instrument_type=args.instrument_type,
            symbol=args.symbol,
        ),
        as_of_utc=args.as_of_utc,
        horizon=args.horizon,
        max_data_age_seconds=args.max_data_age_seconds,
        hypothetical_position=position,
        cost_assumptions=costs,
        historical_replay_mode=not args.operational_mode,
    )
    assessment = build_risk_profile(
        req,
        exports_root=args.exports_root,
        evidence_root=args.evidence_root,
        lookback_days=args.lookback_days,
    )
    if args.format == "json":
        print(assessment.to_json(indent=2))
    else:
        print(render_risk_profile_text(assessment))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Strictly read-only BTC Market Risk & Native-PIT Operational Brief CLI."
    )
    ap.add_argument("--evidence-root", type=Path, default=None, help="Native-PIT evidence root (read-only)")
    ap.add_argument("--forecast-root", type=Path, default=None, help="HAR-RV forward forecast root (read-only)")
    ap.add_argument("--format", choices=["text", "json"], default="text", help="Output format")
    ap.add_argument(
        "--unblind-post-eval",
        action="store_true",
        help="Reveal realized RV, QLIKE/MSE/MAE, and benchmark differentials (PROHIBITED before 2027-06-13T00:30:00Z)",
    )
    # Opt-in P1 Descriptive-Only Risk & Scenario Profile flags (default Market Brief unchanged)
    rp = ap.add_argument_group("P1 Descriptive Risk & Scenario Profile (opt-in --risk-profile)")
    rp.add_argument("--risk-profile", action="store_true", help="Run read-only P1 Descriptive Risk & Scenario Profile")
    rp.add_argument("--venue", type=str, default=None, help="Venue id (e.g. binance_um, binance_spot, binance_coinm)")
    rp.add_argument("--instrument-type", choices=["spot", "usd_m_perpetual", "coin_m_delivery"], default=None)
    rp.add_argument("--symbol", type=str, default=None, help="Exact symbol (e.g. BTCUSDT, BTCUSD_260626)")
    rp.add_argument("--as-of-utc", type=str, default=None, help="UTC ISO-8601 assessment timestamp")
    rp.add_argument("--horizon", choices=["4H", "24H", "72H"], default="24H")
    rp.add_argument("--max-data-age-seconds", type=int, default=900)
    rp.add_argument("--exports-root", type=Path, default=None, help="Local read-only historical exports root")
    rp.add_argument("--lookback-days", type=int, default=730)
    rp.add_argument("--operational-mode", action="store_true", help="Allow post-cutoff operational market data (never HAR-RV)")
    rp.add_argument("--side", choices=["LONG", "SHORT"], default=None, help="Hypothetical position side for calculation only")
    rp.add_argument("--entry-price", type=float, default=None)
    rp.add_argument("--quantity-base", type=float, default=None)
    rp.add_argument("--notional-usd", type=float, default=None)
    rp.add_argument("--stop-loss", type=float, default=None)
    rp.add_argument("--take-profit", type=float, default=None)
    rp.add_argument("--margin-model", choices=["cash_spot", "isolated", "cross", "portfolio"], default="isolated")
    rp.add_argument("--leverage", type=float, default=None)
    rp.add_argument("--collateral-currency", type=str, default=None)
    rp.add_argument("--collateral-amount", type=float, default=None)
    rp.add_argument("--mmr", type=float, default=None, help="Explicit maintenance margin rate (decimal, e.g. 0.004)")
    rp.add_argument("--fee-reserve", type=float, default=None)
    rp.add_argument("--contract-size-usd", type=float, default=None)
    rp.add_argument("--mark-price-convention", type=str, default=None)
    rp.add_argument("--entry-fee-bps", type=float, default=None)
    rp.add_argument("--exit-fee-bps", type=float, default=None)
    rp.add_argument("--tp-exit-fee-bps", type=float, default=None)
    rp.add_argument("--sl-exit-fee-bps", type=float, default=None)
    rp.add_argument("--entry-slippage-bps", type=float, default=None)
    rp.add_argument("--tp-exit-slippage-bps", type=float, default=None)
    rp.add_argument("--sl-exit-slippage-bps", type=float, default=None)
    rp.add_argument("--half-spread-bps", type=float, default=None)
    rp.add_argument("--liq-fee-bps", type=float, default=None)
    rp.add_argument("--funding-rate-bps-8h", type=float, default=None)
    rp.add_argument("--holding-hours", type=float, default=None)

    args = ap.parse_args(argv)
    if args.risk_profile:
        return _run_risk_profile_cli(args, ap)

    if args.evidence_root is None and args.forecast_root is None:
        ap.error("Provide at least one of --evidence-root or --forecast-root")

    brief = build_market_brief(
        evidence_root=args.evidence_root,
        forecast_root=args.forecast_root,
        blinded=not args.unblind_post_eval,
    )
    if args.format == "json":
        print(json.dumps(brief, indent=2, sort_keys=True))
    else:
        print(render_market_brief_text(brief))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
