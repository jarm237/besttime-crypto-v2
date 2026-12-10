"""Read-only N1/N2 empirical evidence analyzer and sample dataset exporter."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import statistics
import time
from typing import Any

from pit_collector.config import stamp
from .dataset import build_dataset, export_dataset_sample
from .features import compute_features_as_of


def analyze_evidence_root(
    evidence_root: Path | str,
    *,
    export_dir: Path | str | None = None,
) -> dict[str, Any]:
    root = Path(evidence_root).resolve()

    t0 = time.monotonic()
    ds = build_dataset(root, include_backfilled=False, include_non_success=True, verify_blobs=True)
    build_s = time.monotonic() - t0

    native_success = [r for r in ds.records if r.is_native and r.is_success]
    decision_ms = max(r.observed_at for r in native_success)

    t1 = time.monotonic()
    snap = compute_features_as_of(ds, decision_ms)
    feat_s = time.monotonic() - t1

    t2 = time.monotonic()
    as_of_all = ds.as_of(decision_ms, native_only=True, success_only=True, finalized_only=True)
    query_s = time.monotonic() - t2

    # Per-stream normalization & coverage stats
    by_stream: dict[str, dict[str, Any]] = {}
    streams = sorted({r.stream_id for r in ds.records})
    for sid in streams:
        all_s = [r for r in ds.records if r.stream_id == sid]
        succ_s = [r for r in all_s if r.is_success and r.is_native]
        fin_s = [r for r in succ_s if r.is_finalized]
        non_dup = [r for r in fin_s if "DUPLICATE_OBSERVATION" not in r.data_quality_flags]
        unique_keys = {r.observation_key for r in fin_s}
        revs = sum(1 for r in fin_s if "PAYLOAD_REVISION" in r.data_quality_flags)
        dups = sum(1 for r in fin_s if "DUPLICATE_OBSERVATION" in r.data_quality_flags)
        in_prog = sum(1 for r in succ_s if not r.is_finalized)
        gaps = sum(1 for r in all_s if r.capture_status == "MISSING_CAPTURE")
        fails = sum(1 for r in all_s if r.capture_status not in ("SUCCESS", "MISSING_CAPTURE"))
        by_stream[sid] = {
            "total_records": len(all_s),
            "success_records": len(succ_s),
            "finalized_records": len(fin_s),
            "non_duplicate_finalized_records": len(non_dup),
            "unique_observation_keys": len(unique_keys),
            "duplicate_observations": dups,
            "payload_revisions": revs,
            "in_progress_bar_records": in_prog,
            "missing_capture_declarations": gaps,
            "failed_attempt_records": fails,
        }

    # OI first-seen lag distribution (post-activation native points only)
    oi_latest = ds.as_of(
        decision_ms,
        stream_id="um_oi_hist5",
        native_only=True,
        success_only=True,
        include_pre_activation=False,
        latest_revision_only=True,
    )
    oi_lags_s = sorted(
        (r.first_seen_at - int(r.exchange_event_time)) / 1000.0
        for r in oi_latest
        if r.exchange_event_time is not None
    )
    oi_lag_stats = None
    if oi_lags_s:
        n = len(oi_lags_s)
        oi_lag_stats = {
            "post_activation_points": n,
            "min_s": round(oi_lags_s[0], 3),
            "p25_s": round(oi_lags_s[int(0.25 * (n - 1))], 3),
            "median_s": round(statistics.median(oi_lags_s), 3),
            "p75_s": round(oi_lags_s[int(0.75 * (n - 1))], 3),
            "p95_s": round(oi_lags_s[int(0.95 * (n - 1))], 3),
            "max_s": round(oi_lags_s[-1], 3),
            "count_over_60s": sum(1 for x in oi_lags_s if x > 60.0),
            "pct_over_60s": round(100.0 * sum(1 for x in oi_lags_s if x > 60.0) / n, 2),
            "revisions": sum(1 for r in ds.records if r.stream_id == "um_oi_hist5" and "PAYLOAD_REVISION" in r.data_quality_flags),
        }

    missing_spot = ds.missing_5m_candle_intervals("spot_kline_5m", decision_ms)
    missing_perp = ds.missing_5m_candle_intervals("um_kline_5m", decision_ms)

    # Optional Deribit N2 summary diagnostics
    deribit_summary: dict[str, Any] = {}
    dvol_fin = ds.as_of(decision_ms, stream_id="deribit_dvol_btc", finalized_only=True, latest_revision_only=True)
    if dvol_fin:
        dvol_lags = sorted(
            (r.first_seen_at - int(r.exchange_event_time)) / 1000.0
            for r in dvol_fin
            if r.exchange_event_time is not None and not r.is_pre_activation_lookback
        )
        deribit_summary["dvol"] = {
            "finalized_unique_candles": len(dvol_fin),
            "post_activation_candles": len(dvol_lags),
            "median_lag_s": round(statistics.median(dvol_lags), 3) if dvol_lags else None,
            "revisions": sum(1 for r in ds.records if r.stream_id == "deribit_dvol_btc" and "PAYLOAD_REVISION" in r.data_quality_flags),
        }
    opt_recs = ds.as_of(decision_ms, stream_id="deribit_opt_summary_btc", finalized_only=True, latest_revision_only=False)
    if opt_recs:
        latest_obs, latest_cid = max((r.observed_at, r.capture_id) for r in opt_recs)
        latest_snap = [r for r in opt_recs if r.capture_id == latest_cid]
        deribit_summary["opt_summary_latest_snapshot"] = {
            "capture_id": latest_cid,
            "observed_at_utc": stamp(latest_obs),
            "instrument_count": len(latest_snap),
            "valid_mark_iv_count": sum(1 for r in latest_snap if "MISSING_OR_INVALID_MARK_IV" not in r.data_quality_flags),
            "malformed_id_count": sum(1 for r in latest_snap if "MALFORMED_INSTRUMENT_ID" in r.data_quality_flags),
            "missing_bid_ask_count": sum(1 for r in latest_snap if "MISSING_BID_ASK" in r.data_quality_flags),
            "crossed_quote_count": sum(1 for r in latest_snap if "CROSSED_QUOTE" in r.data_quality_flags),
            "zero_oi_count": sum(1 for r in latest_snap if "ZERO_OPEN_INTEREST" in r.data_quality_flags),
        }

    export_meta = None
    if export_dir is not None:
        export_meta = export_dataset_sample(
            ds,
            export_dir,
            decision_ms=decision_ms,
            feature_snapshot=snap.to_dict(),
            deduplicate_exact_repeats=True,
        )

    evidence_bytes = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
    return {
        "evidence_root": str(root),
        "decision_ms": decision_ms,
        "decision_utc": stamp(decision_ms),
        "timings_ms": {
            "build_dataset_ms": round(build_s * 1000, 2),
            "as_of_query_ms": round(query_s * 1000, 2),
            "compute_features_ms": round(feat_s * 1000, 2),
        },
        "storage": {
            "raw_evidence_bytes": evidence_bytes,
            "total_canonical_records": len(ds.records),
            "as_of_finalized_nondup_records": len(as_of_all),
        },
        "by_stream": by_stream,
        "oi_first_seen_lag": oi_lag_stats,
        "deribit_summary": deribit_summary or None,
        "missing_5m_candle_intervals": {
            "spot_kline_5m": missing_spot,
            "um_kline_5m": missing_perp,
        },
        "feature_summary_counts": snap.summary_counts(),
        "features": snap.to_dict()["features"],
        "export": export_meta,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only Native-PIT dataset analyzer and sample exporter")
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--export-dir", type=Path, default=None)
    args = parser.parse_args(argv)
    summary = analyze_evidence_root(args.root, export_dir=args.export_dir)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
