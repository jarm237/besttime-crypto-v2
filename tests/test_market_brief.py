"""Offline deterministic tests for pit_research.market_brief (strictly read-only)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sqlite3

from pit_collector.compression import compress
from pit_collector.config import VERSION, canonical, defaults, deribit_defaults, stamp, to_payload
from pit_collector.storage import DDL
from pit_research.forward_har import FEATURE_READY, ForwardForecastLedger, save_schedule_meta
from pit_research.market_brief import build_market_brief, main, render_market_brief_text
from dataclasses import replace


def _write_streams_json(root: Path, activation_utc: str) -> str:
    streams = [replace(s, active_from_utc=activation_utc) for s in (defaults() + deribit_defaults())]
    payload = to_payload(streams)
    encoded = canonical(payload)
    (root / "streams.json").write_bytes(encoded + b"\n")
    return hashlib.sha256(encoded).hexdigest()


def _insert_capture(
    conn: sqlite3.Connection,
    root: Path,
    *,
    capture_id: str,
    stream_id: str,
    slot_ms: int,
    status: str = "SUCCESS",
    origin: str = "NATIVE_REALTIME",
    attempt_no: int = 1,
    req_ms: int | None = None,
    obs_ms: int | None = None,
    payload_obj: object | None = None,
    params: dict | None = None,
    error_class: str | None = None,
    schema_drift: int = 0,
    config_sha: str = "cfg",
) -> None:
    raw_sha = None
    rel = None
    payload_bytes = None
    if payload_obj is not None:
        raw = json.dumps(payload_obj).encode("utf-8")
        raw_sha = hashlib.sha256(raw).hexdigest()
        rel = f"blobs/{raw_sha[:2]}/{raw_sha}.zst"
        blob_path = root / rel
        blob_path.parent.mkdir(parents=True, exist_ok=True)
        blob_path.write_bytes(compress(raw))
        payload_bytes = len(raw)

    inserted = obs_ms if obs_ms is not None else slot_ms + 200_000
    conn.execute(
        """
        INSERT INTO captures (
            capture_id, collector_version, config_sha256, stream_id, source, endpoint,
            request_params_json, scheduled_slot_ms, attempt_no, capture_origin,
            capture_status, request_started_ms, response_received_ms, rtt_ms,
            http_status, payload_bytes, raw_payload_sha256, raw_blob_path,
            schema_drift_detected, error_class, inserted_ms
        ) VALUES (?, ?, ?, ?, 'test', '/test', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            capture_id,
            VERSION,
            config_sha,
            stream_id,
            json.dumps(params or {}),
            slot_ms,
            attempt_no,
            origin,
            status,
            req_ms,
            obs_ms,
            40.0 if obs_ms is not None else None,
            200 if status == "SUCCESS" else None,
            payload_bytes,
            raw_sha,
            rel,
            schema_drift if status == "SUCCESS" else None,
            error_class,
            inserted,
        ),
    )


def _seed_pit_root_all_states(root: Path) -> tuple[Path, int]:
    """Seed an isolated PIT evidence root exercising HEALTHY, DEGRADED, STALE, MISSING_CAPTURE, UNKNOWN."""
    root.mkdir(parents=True, exist_ok=True)
    # Activation: 2026-12-10T10:00:00.000Z
    act_ms = 1_796_896_800_000
    now_ms = act_ms + 900_000  # 2026-12-10T10:15:00.000Z
    cfg_sha = _write_streams_json(root, stamp(act_ms))
    (root / "worker.lock").write_text("pid=1234", encoding="utf-8")

    db_path = root / "manifest.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(DDL)

    # 1) um_oi_now (cadence 300s, offset 8s): slots 10:00:08, 10:05:08, 10:10:08 are overdue at 10:15:00
    #    Make 10:00:08 missing (offline no attempt), 10:05:08 & 10:10:08 healthy on-time -> HEALTHY & RECOVERED
    s0 = act_ms + 8_000
    _insert_capture(conn, root, capture_id="oi_m0", stream_id="um_oi_now", slot_ms=s0,
                    status="MISSING_CAPTURE", origin="GAP_RECONCILED", attempt_no=0, config_sha=cfg_sha)
    for idx, off in enumerate((300_000, 600_000), start=1):
        sl = s0 + off
        _insert_capture(conn, root, capture_id=f"oi_ok_{idx}", stream_id="um_oi_now", slot_ms=sl,
                        req_ms=sl + 100, obs_ms=sl + 500,
                        payload_obj={"symbol": "BTCUSDT", "openInterest": "90000.5", "time": sl},
                        config_sha=cfg_sha)

    # 2) um_premium (cadence 300s, offset 35s): all 3 overdue slots ok, latest succeeded on attempt_no=2 -> DEGRADED
    p0 = act_ms + 35_000
    for idx, off in enumerate((0, 300_000, 600_000), start=1):
        sl = p0 + off
        _insert_capture(conn, root, capture_id=f"prem_ok_{idx}", stream_id="um_premium", slot_ms=sl,
                        attempt_no=2 if idx == 3 else 1, req_ms=sl + 100, obs_ms=sl + 500,
                        payload_obj={
                            "symbol": "BTCUSDT", "markPrice": "100040.0", "indexPrice": "100000.0",
                            "estimatedSettlePrice": "100010.0", "lastFundingRate": "0.0001",
                            "interestRate": "0.0001", "nextFundingTime": sl + 3_600_000, "time": sl,
                        }, config_sha=cfg_sha)

    # 3) um_oi_hist5 (cadence 300s, offset 20s): only slot 10:00:20 captured, 10:05:20 & 10:10:20 unrecorded -> STALE
    h0 = act_ms + 20_000
    _insert_capture(conn, root, capture_id="oih_ok_0", stream_id="um_oi_hist5", slot_ms=h0,
                    req_ms=h0 + 100, obs_ms=h0 + 500,
                    payload_obj=[{"symbol": "BTCUSDT", "timestamp": h0, "sumOpenInterest": "90000", "sumOpenInterestValue": "9e9"}],
                    config_sha=cfg_sha)

    # 4) spot_kline_5m (cadence 3600s, offset 65s): overdue slot 10:01:05 failed with ConnectTimeout x3 + MISSING_CAPTURE -> MISSING_CAPTURE
    sp0 = act_ms + 65_000
    for att in (1, 2, 3):
        _insert_capture(conn, root, capture_id=f"sp_err_{att}", stream_id="spot_kline_5m", slot_ms=sp0,
                        status="TIMEOUT", origin="NATIVE_REALTIME", attempt_no=att,
                        req_ms=sp0 + att * 1000, obs_ms=sp0 + att * 1000 + 8000,
                        error_class="ConnectTimeout", config_sha=cfg_sha)
    _insert_capture(conn, root, capture_id="sp_miss", stream_id="spot_kline_5m", slot_ms=sp0,
                    status="MISSING_CAPTURE", origin="GAP_RECONCILED", attempt_no=0, config_sha=cfg_sha)

    # 5) deribit_dvol_btc (cadence 300s, offset 45s): all 3 overdue slots ok -> HEALTHY
    d0 = act_ms + 45_000
    for idx, off in enumerate((0, 300_000, 600_000), start=1):
        sl = d0 + off
        _insert_capture(conn, root, capture_id=f"dvol_{idx}", stream_id="deribit_dvol_btc", slot_ms=sl,
                        req_ms=sl + 100, obs_ms=sl + 500,
                        payload_obj={"result": {"data": [[sl - 60_000, 52.0, 52.5, 51.8, 52.2]], "continuation": None}},
                        params={"currency": "BTC", "resolution": "60"}, config_sha=cfg_sha)

    # 6) Extra stream not in streams.json -> UNKNOWN
    _insert_capture(conn, root, capture_id="unk_1", stream_id="unconfigured_stream", slot_ms=act_ms,
                    req_ms=act_ms + 100, obs_ms=act_ms + 500, payload_obj={"ok": True}, config_sha=cfg_sha)

    # 7) Clock check
    _insert_capture(conn, root, capture_id="clk_cap", stream_id="um_clock", slot_ms=act_ms,
                    req_ms=act_ms + 100, obs_ms=act_ms + 500, payload_obj={"serverTime": act_ms + 300}, config_sha=cfg_sha)
    conn.execute(
        """
        INSERT INTO clock_checks (
            clock_check_id, capture_id, request_started_ms, response_received_ms,
            server_time_ms, rtt_ms, offset_midpoint_ms, offset_error_bound_ms, inserted_ms
        ) VALUES ('clk1', 'clk_cap', ?, ?, ?, 40.0, -5.5, 20.0, ?)
        """,
        (act_ms + 100, act_ms + 500, act_ms + 300, act_ms + 500),
    )
    conn.commit()
    conn.close()

    # Reconciler cursor
    (root / "reconciler_state.json").write_text(
        json.dumps({"config_sha256": cfg_sha, "last_evaluated_slot_ms": {"um_oi_now": s0 + 600_000}}),
        encoding="utf-8",
    )
    return root, now_ms


def _seed_forecast_root(root: Path, *, mature_outcomes_1d: int = 0) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    models_dir = root / "models"
    models_dir.mkdir(exist_ok=True)
    sha1 = "1" * 64
    sha3 = "3" * 64
    (models_dir / "har_rv_1d_frozen_v1.json").write_text(
        json.dumps({
            "model_id": "B2", "model_version": "B2_Pure_HAR_RV_v1.0", "model_name": "Pure HAR-RV",
            "horizon_days": 1, "artifact_sha256": sha1, "model_fingerprint": "fp1", "forecast_floor": 1e-5,
        }),
        encoding="utf-8",
    )
    (models_dir / "har_rv_3d_frozen_v1.json").write_text(
        json.dumps({
            "model_id": "B2", "model_version": "B2_Pure_HAR_RV_v1.0", "model_name": "Pure HAR-RV",
            "horizon_days": 3, "artifact_sha256": sha3, "model_fingerprint": "fp3", "forecast_floor": 1e-5,
        }),
        encoding="utf-8",
    )
    save_schedule_meta(root, active_from_date_utc="2026-12-09", forbidden_roots=())
    db_path = root / "har_rv_forward.sqlite"
    with ForwardForecastLedger(db_path, forbidden_roots=()) as ledger:
        for idx, (day, rv1_hat, rv_feat) in enumerate((
            ("2026-12-09", 0.0020, 0.0018),
            ("2026-12-10", 0.0025, 0.0022),
        ), start=1):
            next_1d = "2026-12-10" if day == "2026-12-09" else "2026-12-11"
            next_3d = "2026-12-12" if day == "2026-12-09" else "2026-12-13"
            ledger.insert_forecast({
                "forecast_id": f"f{idx}",
                "scheduled_decision_utc": f"{day}T00:02:00.000Z",
                "actual_emitted_at_utc": f"{day}T00:02:04.000Z",
                "input_data_cutoff_utc": f"{day}T00:00:00.000Z",
                "target_start_utc": f"{day}T00:05:00.000Z",
                "target_end_1d_utc": f"{next_1d}T00:04:59.999Z",
                "target_end_3d_utc": f"{next_3d}T00:04:59.999Z",
                "run_status": "EMITTED",
                "model_sha_1d": sha1,
                "model_sha_3d": sha3,
                "input_data_sha": "c" * 64,
                "input_provenance": "HISTORICAL_BACKFILL_WARMUP_PUBLIC_REST_NOT_NATIVE_PIT",
                "rv_hat_1d": rv1_hat,
                "rv_hat_3d": 0.0024,
                "detail_json": json.dumps({"features": {"rv_1d": rv_feat, "rv_7d": 0.003, "rv_30d": 0.0025}}),
            })
        if mature_outcomes_1d >= 1:
            ledger.insert_outcome({
                "forecast_id": "f1",
                "horizon": "1d",
                "outcome_observed_at": "2026-12-10T00:15:05.000Z",
                "realized_rv": 0.0022,
                "outcome_data_sha": "d" * 64,
                "coverage_status": FEATURE_READY,
                "qlike": (0.0022 / 0.0020) - __import__("math").log(0.0022 / 0.0020) - 1.0,
                "mse_contribution": (0.0022 - 0.0020) ** 2,
                "mae_contribution": abs(0.0022 - 0.0020),
            })
        if mature_outcomes_1d >= 2:
            ledger.insert_outcome({
                "forecast_id": "f2",
                "horizon": "1d",
                "outcome_observed_at": "2026-12-11T00:15:05.000Z",
                "realized_rv": 0.0024,
                "outcome_data_sha": "e" * 64,
                "coverage_status": FEATURE_READY,
                "qlike": (0.0024 / 0.0025) - __import__("math").log(0.0024 / 0.0025) - 1.0,
                "mse_contribution": (0.0024 - 0.0025) ** 2,
                "mae_contribution": abs(0.0024 - 0.0025),
            })
    return root


def test_market_brief_all_statuses_and_strict_readonly(tmp_path: Path) -> None:
    pit_root, now_ms = _seed_pit_root_all_states(tmp_path / "pit")
    har_root = _seed_forecast_root(tmp_path / "har", mature_outcomes_1d=0)

    pit_db = pit_root / "manifest.db"
    har_db = har_root / "har_rv_forward.sqlite"
    pit_before = (pit_db.stat().st_mtime_ns, pit_db.stat().st_size)
    har_before = (har_db.stat().st_mtime_ns, har_db.stat().st_size)
    assert not (pit_root / "configs").exists()

    brief = build_market_brief(evidence_root=pit_root, forecast_root=har_root, now_ms=now_ms, blinded=False)

    # Strictly read-only: DBs untouched and `configs/` NOT created
    assert (pit_db.stat().st_mtime_ns, pit_db.stat().st_size) == pit_before
    assert (har_db.stat().st_mtime_ns, har_db.stat().st_size) == har_before
    assert not (pit_root / "configs").exists()

    # Governance & no horizon-mismatched 1D HAR vs 30D DVOL comparison
    assert brief["governance"]["alpha_status"] == "NO_NEW_ALPHA_CANDIDATE"
    assert brief["governance"]["live_trading"] == "DISABLED"
    assert "cross_market_risk_monitor" not in brief

    # All 5 stream statuses verified against collector contract
    st = brief["native_pit"]["streams"]
    assert st["um_oi_now"]["freshness_status"] == "HEALTHY"
    assert st["um_oi_now"]["missing_slots"]["recovery_status"] == "RECOVERED"
    assert st["um_oi_now"]["missing_slots"]["reasons"]["no_attempt_worker_or_host_offline"] == 1
    assert st["um_premium"]["freshness_status"] == "DEGRADED"
    assert st["um_oi_hist5"]["freshness_status"] == "STALE"
    assert st["spot_kline_5m"]["freshness_status"] == "MISSING_CAPTURE"
    assert st["spot_kline_5m"]["missing_slots"]["reasons"]["attempt_exhausted_upstream_error"] == 1
    assert st["spot_kline_5m"]["missing_slots"]["reasons"]["error_class_breakdown"] == {"ConnectTimeout": 1}
    assert st["spot_kline_5m"]["missing_slots"]["recovery_status"] == "UNRECOVERED"
    assert st["unconfigured_stream"]["freshness_status"] == "UNKNOWN"

    mc = brief["native_pit"]["missing_slot_classification"]
    assert mc["total_missing_captures"] == 2
    assert mc["no_attempt_worker_or_host_offline"] == 1
    assert mc["attempt_exhausted_upstream_error"] == 1
    assert mc["all_clusters_recovered"] is False

    # HAR-RV deadline, hashes, maturity eligibility (f1 1D is eligible at 10:15Z, f2 1D pending)
    har = brief["har_rv_forward"]
    assert har["models"]["ledger_hashes_match_artifacts"] is True
    assert har["latest_forecast"]["deadline_status"] == "ON_TIME_BEFORE_TARGET_START"
    assert har["latest_forecast"]["deadline_margin_seconds"] == 176.0
    assert har["outcomes"]["1d"]["mature_eligible_awaiting_eval_count"] == 1
    assert har["outcomes"]["1d"]["pending_not_yet_mature_count"] == 1
    assert har["outcomes"]["1d"]["baseline_comparison"]["status"] == "PENDING_MATURE_OUTCOMES"


def test_har_rv_no_skill_from_single_outcome_and_paired_at_two(tmp_path: Path) -> None:
    now_ms = 1_796_986_800_000  # 2026-12-11T11:00:00Z
    har1 = _seed_forecast_root(tmp_path / "har1", mature_outcomes_1d=1)
    b1 = build_market_brief(forecast_root=har1, now_ms=now_ms, blinded=False)
    o1 = b1["har_rv_forward"]["outcomes"]["1d"]
    assert o1["mature_valid_count"] == 1
    assert o1["latest_mature_outcome"]["realized_rv"] == 0.0022
    assert o1["mean_qlike"] is None
    assert o1["baseline_comparison"]["status"] == "SINGLE_OUTCOME_NO_SKILL_INFERENCE"
    assert o1["baseline_comparison"]["mean_qlike_diff_vs_last_rv"] is None

    har2 = _seed_forecast_root(tmp_path / "har2", mature_outcomes_1d=2)
    b2 = build_market_brief(forecast_root=har2, now_ms=now_ms, blinded=False)
    o2 = b2["har_rv_forward"]["outcomes"]["1d"]
    assert o2["mature_valid_count"] == 2
    assert o2["mean_qlike"] is not None
    assert o2["baseline_comparison"]["status"] == "ACCUMULATING_DESCRIPTIVE_ONLY"
    assert o2["baseline_comparison"]["mean_qlike_diff_vs_last_rv"] is not None


def test_market_brief_default_blinded_anti_peeking(tmp_path: Path, capsys) -> None:
    now_ms = 1_796_986_800_000
    har2 = _seed_forecast_root(tmp_path / "har_blind", mature_outcomes_1d=2)
    b = build_market_brief(forecast_root=har2, now_ms=now_ms)
    assert b["governance"]["outcome_monitoring_mode"] == "BLINDED_OPERATIONAL_ONLY"
    o1 = b["har_rv_forward"]["outcomes"]["1d"]
    assert o1["mature_valid_count"] == 2
    assert o1["invalid_or_non_finite_outcome_count"] == 0
    assert o1["latest_mature_outcome"] is None
    assert o1["mean_qlike"] is None
    assert o1["mean_mse"] is None
    assert o1["mean_mae"] is None
    assert o1["baseline_comparison"]["status"] == "BLINDED_UNDER_HAR_RV_FORWARD_EVAL_V1"
    assert "0.0022" not in json.dumps(o1)
    assert "0.0024" not in json.dumps(o1)

    text = render_market_brief_text(b)
    assert "BLINDED_UNDER_HAR_RV_FORWARD_EVAL_V1" in text
    assert "dQLIKE" not in text
    assert "latest_realized_rv" not in text

    assert main(["--forecast-root", str(har2), "--format", "json"]) == 0
    cli_out = json.loads(capsys.readouterr().out)
    assert cli_out["har_rv_forward"]["monitoring_mode"] == "BLINDED_OPERATIONAL_ONLY"


def test_market_brief_cli_text_and_json(tmp_path: Path, capsys) -> None:
    pit_root, _ = _seed_pit_root_all_states(tmp_path / "pit")
    har_root = _seed_forecast_root(tmp_path / "har", mature_outcomes_1d=1)
    assert main(["--evidence-root", str(pit_root), "--forecast-root", str(har_root), "--format", "json", "--unblind-post-eval"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema_version"] == "besttime-market-brief-v1.2"
    assert "dvol_minus_har1d_vol_pts" not in json.dumps(payload)

    text = render_market_brief_text(payload)
    assert "30D_DVOL=52.2%" in text
    assert "DVOL - HAR_1D" not in text
    assert "SINGLE_OUTCOME_NO_SKILL_INFERENCE" in text
