from dataclasses import replace
from datetime import datetime, timezone
import json
import sqlite3
import subprocess
import sys
import threading
import time

import httpx
import pytest

from pit_collector.client import CaptureClient
from pit_collector.config import activate, load, utc_ms
from pit_collector.reconciler import Reconciler
from pit_collector.sealer import Sealer
from pit_collector.storage import Storage
from pit_collector.worker import (
    backup,
    due_once,
    exclusive_worker,
    health,
    is_worker_active,
    main,
    maintenance_tick,
    request_stop,
    run_loop,
    stop_request_path,
)


def test_activated_config_cannot_change_without_migration(tmp_path):
    root = tmp_path / "evidence"
    activate(root, at_ms=utc_ms() - 1_000)
    load(root)
    data = json.loads((root / "streams.json").read_text("utf-8"))
    data["streams"][0]["offset_s"] += 1
    (root / "streams.json").write_text(json.dumps(data), encoding="utf-8")

    with pytest.raises(ValueError, match="migration"):
        load(root)


def test_scheduler_does_not_repeat_terminal_http_error(tmp_path):
    root = tmp_path / "evidence"
    activate(root, at_ms=utc_ms() - 1_000)
    streams, config_sha = load(root)
    stream = next(x for x in streams if x.stream_id == "um_oi_now")
    now = utc_ms()
    stream = replace(
        stream,
        active_from_utc="2026-01-01T00:00:00Z",
        offset_s=(now // 1_000) % stream.cadence_s,
    )
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(400, content=b'{"error":"terminal"}')

    with Storage(root) as store:
        with httpx.Client(transport=httpx.MockTransport(handler)) as http:
            with CaptureClient(store, config_sha, client=http) as capture:
                due_once((stream,), capture, now)
                due_once((stream,), capture, now)
                due_once((stream,), capture, now)

    assert len(calls) == 1


def test_backup_cli_participates_in_worker_lock(tmp_path):
    root = tmp_path / "evidence"
    activate(root, at_ms=utc_ms() - 1_000)
    load(root)
    with Storage(root):
        pass

    with exclusive_worker(root):
        with pytest.raises(RuntimeError, match="already active"):
            main(["backup", "--root", str(root),
                  "--backup-to", str(tmp_path / "backup")])


def test_backup_rejects_recursive_target_inside_copied_tree(tmp_path):
    root = tmp_path / "evidence"
    with Storage(root) as store:
        with pytest.raises(ValueError, match="being copied"):
            backup(store, root / "raw" / "nested-backup")


def test_health_exposes_required_operational_metrics(tmp_path):
    with Storage(tmp_path / "evidence") as store:
        result = health(store)

    required = {
        "last_receipt_age_ms",
        "missing_blob_reference_count",
        "rtt_median_ms",
        "rtt_p95_ms",
    }
    assert required <= result.keys()


def test_host_cooldown_survives_client_restart(tmp_path):
    root = tmp_path / "evidence"
    activate(root, at_ms=utc_ms() - 1_000)
    streams, config_sha = load(root)
    now = utc_ms()
    stream = next(x for x in streams if x.stream_id == "um_oi_now")
    stream = replace(
        stream,
        active_from_utc="2026-01-01T00:00:00Z",
        offset_s=(now // 1_000) % stream.cadence_s,
    )
    slot = stream.slot_at_or_before(now)
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(418, content=b"banned", headers={"retry-after": "120"})

    with Storage(root) as store:
        with httpx.Client(transport=httpx.MockTransport(handler)) as http:
            with CaptureClient(store, config_sha, client=http) as first:
                assert len(first.capture_slot(stream, slot)) == 1
            with CaptureClient(store, config_sha, client=http) as restarted:
                assert restarted.capture_slot(stream, slot) == []

    assert len(calls) == 1


def test_health_coverage_pct_bounded_to_overdue_slots(tmp_path):
    root = tmp_path / "evidence"
    # Activate before 00:00:08Z so first slot is 00:00:08Z (cadence 300s).
    activate(root, at_ms=1_700_000_100_000)
    streams, config_sha = load(root)
    stream = next(x for x in streams if x.stream_id == "um_oi_now")
    slot1 = next(stream.expected_slots(stream.activation_ms, stream.activation_ms + stream.cadence_ms))
    slot2 = slot1 + stream.cadence_ms
    with Storage(root) as store:
        for slot in (slot1, slot2):
            store.save(
                stream, config_sha, slot, 1, "NATIVE_REALTIME", "SUCCESS",
                body=b'{"symbol":"BTCUSDT","openInterest":"1.0"}',
                parsed={"symbol": "BTCUSDT", "openInterest": "1.0"},
                request_started_ms=slot + 100, response_received_ms=slot + 200,
                rtt_ms=100.0, http_status=200, headers={}, inserted_ms=slot + 200,
            )
        # Evaluate right after slot2 succeeds (slot1 is overdue, slot2 is still within grace+retry window).
        report = health(store, (stream,), now_ms=slot2 + 30_000)

    cov = report["stream_coverage"]["um_oi_now"]
    assert cov["expected_overdue_slots"] == 1
    assert cov["ontime_success_slots"] == 2
    assert cov["ontime_success_pct"] == 100.0
    assert cov["late_success_pct"] == 0.0
    assert cov["missing_pct"] == 0.0


def test_daily_seal_runs_after_0001_utc_without_waiting_for_0100(tmp_path):
    def ms(iso: str) -> int:
        return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)

    root = tmp_path / "evidence"
    activate(root, at_ms=ms("2026-12-04T23:50:00Z"))
    streams, config_sha = load(root)
    stream = next(x for x in streams if x.stream_id == "um_oi_now")

    with Storage(root) as store:
        store.save(
            stream, config_sha, ms("2026-12-04T23:55:08Z"), 1, "NATIVE_REALTIME", "SUCCESS",
            body=b'{"symbol":"BTCUSDT","openInterest":"1.0"}',
            parsed={"symbol": "BTCUSDT", "openInterest": "1.0"},
            request_started_ms=ms("2026-12-04T23:55:08.100Z"),
            response_received_ms=ms("2026-12-04T23:55:08.200Z"),
            rtt_ms=100.0, http_status=200, headers={},
            inserted_ms=ms("2026-12-04T23:55:08.200Z"),
        )
        rec = Reconciler(store, (stream,), config_sha)
        sealer = Sealer(store)

        last_hour, last_sealed = maintenance_tick(
            rec, sealer, (stream,), ms("2026-12-04T23:59:50Z"), None, None
        )
        assert not (root / "seals" / "2026-12-04.jsonl").exists()

        # Hour rolls to 00:00Z (before 00:01:00Z seal gate): reconcile runs, day not sealed yet.
        last_hour, last_sealed = maintenance_tick(
            rec, sealer, (stream,), ms("2026-12-05T00:00:05Z"), last_hour, last_sealed
        )
        assert last_hour == "2026-12-05T00"
        assert last_sealed is None
        assert not (root / "seals" / "2026-12-04.jsonl").exists()

        # Still before 00:01:00Z.
        last_hour, last_sealed = maintenance_tick(
            rec, sealer, (stream,), ms("2026-12-05T00:00:59Z"), last_hour, last_sealed
        )
        assert last_sealed is None
        assert not (root / "seals" / "2026-12-04.jsonl").exists()

        # Immediately after 00:01:00Z (still in hour 00): seals 2026-12-04 without waiting for 01:00Z.
        last_hour, last_sealed = maintenance_tick(
            rec, sealer, (stream,), ms("2026-12-05T00:01:02Z"), last_hour, last_sealed
        )
        assert last_sealed == "2026-12-04"
        seal_file = root / "seals" / "2026-12-04.jsonl"
        assert seal_file.is_file()
        original_seal_bytes = seal_file.read_bytes()
        assert sealer.verify()["days"] == 1

        # Later ticks in hour 00 and hour 01 do not alter the sealed historical record.
        last_hour, last_sealed = maintenance_tick(
            rec, sealer, (stream,), ms("2026-12-05T00:05:00Z"), last_hour, last_sealed
        )
        last_hour, last_sealed = maintenance_tick(
            rec, sealer, (stream,), ms("2026-12-05T01:00:05Z"), last_hour, last_sealed
        )
        assert seal_file.read_bytes() == original_seal_bytes

        # Next UTC day seals cleanly after 00:01:00Z chained onto 2026-12-04.
        last_hour, last_sealed = maintenance_tick(
            rec, sealer, (stream,), ms("2026-12-06T00:01:02Z"), last_hour, last_sealed
        )
        assert last_sealed == "2026-12-05"
        assert seal_file.read_bytes() == original_seal_bytes
        assert sealer.verify()["days"] == 2


def test_graceful_shutdown_while_idle_subprocess_windows(tmp_path):
    """Real OS subprocess idle shutdown via `worker stop` releases lock and exits 0."""
    root = tmp_path / "idle_subproc"
    # Activate 1 hour in the future so no network requests are due during offline test.
    activate(root, at_ms=utc_ms() + 3_600_000)

    proc = subprocess.Popen(
        [sys.executable, "-u", "-m", "pit_collector.worker", "run",
         "--root", str(root), "--allow-network"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        deadline = time.monotonic() + 10.0
        while time.monotonic() < deadline and not is_worker_active(root):
            assert proc.poll() is None, f"worker exited early: {proc.stderr.read()}"
            time.sleep(0.05)
        assert is_worker_active(root)

        stop_rc = main(["stop", "--root", str(root), "--wait-s", "10"])
        assert stop_rc == 0
        exit_code = proc.wait(timeout=10)
        assert exit_code == 0
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=5)

    assert not is_worker_active(root)
    assert not stop_request_path(root).exists()
    with exclusive_worker(root):
        pass
    with Storage(root) as store:
        assert store.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert store.db.execute("SELECT COUNT(*) FROM captures").fetchone()[0] == 0
        assert store.orphan_blobs() == []
        assert store.missing_blob_references() == []
        assert Sealer(store).verify()["blobs"] == 0


def _iso_utc(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def test_graceful_shutdown_drains_inflight_and_skips_new_due_work(tmp_path):
    """In-flight capture commits atomically; queued second stream does not start."""
    root = tmp_path / "inflight"
    # Deterministic clock anchored close to activation so no historical seals/gaps accumulate.
    grid_ms = 1_796_400_000_000  # 2026-12-04T16:00:00.000Z (multiple of 300s)
    act_ms = grid_ms - 10_000
    now_ms = grid_ms + 40_000  # Both s1 (+8s) and s2 (+35s) are due and inside 120s grace.
    activate(root, at_ms=act_ms)
    streams, config_sha = load(root)
    s1 = replace(
        next(x for x in streams if x.stream_id == "um_oi_now"),
        active_from_utc=_iso_utc(act_ms),
        offset_s=8,
    )
    s2 = replace(
        next(x for x in streams if x.stream_id == "um_premium"),
        active_from_utc=_iso_utc(act_ms),
        offset_s=35,
    )

    entered_inflight = threading.Event()
    release_inflight = threading.Event()
    calls: list[str] = []

    def handler(request):
        calls.append(request.url.path)
        entered_inflight.set()
        assert release_inflight.wait(timeout=5.0)
        return httpx.Response(
            200,
            content=b'{"symbol":"BTCUSDT","openInterest":"123.45","time":1796400040000}',
        )

    result_box: dict[str, object] = {}

    def worker_thread():
        try:
            with exclusive_worker(root):
                with Storage(root) as store:
                    rec = Reconciler(store, (s1, s2), config_sha)
                    sealer = Sealer(store)
                    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
                        with CaptureClient(store, config_sha, client=http, now_fn=lambda: now_ms) as client:
                            result_box["rc"] = run_loop(
                                root, (s1, s2), client, rec, sealer,
                                poll_interval_s=0.1, sleep_step_s=0.02,
                                now_fn=lambda: now_ms, install_signals=False,
                                max_iterations=5,
                            )
        except BaseException as exc:
            result_box["exc"] = exc

    t = threading.Thread(target=worker_thread, daemon=True)
    t.start()
    assert entered_inflight.wait(timeout=5.0)
    assert is_worker_active(root)

    # Request stop while s1's HTTP request is mid-flight, then allow s1 to finish.
    stop_res = request_stop(root, wait_s=0)
    assert stop_res["status"] == "stop_requested"
    release_inflight.set()
    t.join(timeout=5.0)
    assert not t.is_alive()
    assert "exc" not in result_box, repr(result_box.get("exc"))
    assert result_box["rc"] == 0
    assert not is_worker_active(root)
    assert not stop_request_path(root).exists()

    # Only s1 executed; s2 was not accepted after stop was requested.
    assert calls == ["/fapi/v1/openInterest"]

    with Storage(root) as store:
        assert store.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        rows = store.db.execute(
            "SELECT stream_id, capture_status, attempt_no FROM captures ORDER BY inserted_ms"
        ).fetchall()
        assert [(r[0], r[1], r[2]) for r in rows] == [("um_oi_now", "SUCCESS", 1)]
        assert store.orphan_blobs() == []
        assert store.missing_blob_references() == []
        assert Sealer(store).verify()["blobs"] == 1


def test_graceful_shutdown_timeout_inflight_no_retry_no_fabricated_capture(tmp_path):
    """If an in-flight attempt times out during shutdown, commit TIMEOUT and skip retries."""
    root = tmp_path / "inflight_timeout"
    grid_ms = 1_796_400_000_000
    act_ms = grid_ms - 10_000
    now_ms = grid_ms + 15_000
    activate(root, at_ms=act_ms)
    streams, config_sha = load(root)
    s1 = replace(
        next(x for x in streams if x.stream_id == "um_oi_now"),
        active_from_utc=_iso_utc(act_ms),
        offset_s=8,
    )
    stop_event = threading.Event()
    calls = []

    def handler(request):
        calls.append(request.url.path)
        stop_event.set()
        raise httpx.ConnectTimeout("simulated timeout during shutdown")

    with exclusive_worker(root):
        with Storage(root) as store:
            rec = Reconciler(store, (s1,), config_sha)
            sealer = Sealer(store)
            with httpx.Client(transport=httpx.MockTransport(handler)) as http:
                with CaptureClient(
                    store, config_sha, client=http, sleeper=lambda _: None, now_fn=lambda: now_ms
                ) as client:
                    rc = run_loop(
                        root, (s1,), client, rec, sealer,
                        poll_interval_s=0.1, sleep_step_s=0.02,
                        stop_event=stop_event, now_fn=lambda: now_ms,
                        install_signals=False, max_iterations=5,
                    )
    assert rc == 0
    assert len(calls) == 1
    assert not is_worker_active(root)

    with Storage(root) as store:
        assert store.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        rows = store.db.execute(
            "SELECT stream_id, capture_status, attempt_no, error_class, raw_payload_sha256 FROM captures"
        ).fetchall()
        assert [(r[0], r[1], r[2], r[3], r[4]) for r in rows] == [
            ("um_oi_now", "TIMEOUT", 1, "ConnectTimeout", None)
        ]
        assert Sealer(store).verify()["blobs"] == 0


def test_restart_after_graceful_shutdown_no_duplicate_native_and_idempotent_reconcile(tmp_path):
    """Restarting after graceful shutdown skips captured slot and reconciles idempotently."""
    root = tmp_path / "restart"
    grid_ms = 1_796_400_000_000  # 2026-12-04T16:00:00.000Z
    act_ms = grid_ms - 10_000
    now_run = grid_ms + 40_000  # Both s1 (+8s) and s2 (+35s) are due and within 120s grace.
    activate(root, at_ms=act_ms)
    streams, config_sha = load(root)
    s1 = replace(
        next(x for x in streams if x.stream_id == "um_oi_now"),
        active_from_utc=_iso_utc(act_ms),
        offset_s=8,
    )
    s2 = replace(
        next(x for x in streams if x.stream_id == "um_premium"),
        active_from_utc=_iso_utc(act_ms),
        offset_s=35,
    )

    calls: list[str] = []
    stop_first = threading.Event()

    def handler_run1(request):
        calls.append(request.url.path)
        stop_first.set()  # Stop immediately after s1 completes.
        return httpx.Response(200, content=b'{"symbol":"BTCUSDT","openInterest":"100"}')

    with exclusive_worker(root):
        with Storage(root) as store:
            rec = Reconciler(store, (s1, s2), config_sha)
            sealer = Sealer(store)
            with httpx.Client(transport=httpx.MockTransport(handler_run1)) as http:
                with CaptureClient(store, config_sha, client=http, now_fn=lambda: now_run) as client:
                    rc1 = run_loop(
                        root, (s1, s2), client, rec, sealer,
                        poll_interval_s=0.1, sleep_step_s=0.02,
                        stop_event=stop_first, now_fn=lambda: now_run,
                        install_signals=False, max_iterations=5,
                    )
    assert rc1 == 0
    assert calls == ["/fapi/v1/openInterest"]

    # Restart on the same root and same slot window: s1 must NOT repeat; s2 captures once.
    stop_second = threading.Event()
    now_restart = now_run + 5_000

    def handler_run2(request):
        calls.append(request.url.path)
        stop_second.set()
        return httpx.Response(200, content=b'{"symbol":"BTCUSDT","markPrice":"50000"}')

    with exclusive_worker(root):
        with Storage(root) as store:
            rec = Reconciler(store, (s1, s2), config_sha)
            sealer = Sealer(store)
            with httpx.Client(transport=httpx.MockTransport(handler_run2)) as http:
                with CaptureClient(store, config_sha, client=http, now_fn=lambda: now_restart) as client:
                    rc2 = run_loop(
                        root, (s1, s2), client, rec, sealer,
                        poll_interval_s=0.1, sleep_step_s=0.02,
                        stop_event=stop_second, now_fn=lambda: now_restart,
                        install_signals=False, max_iterations=5,
                    )
            # Reconcile twice after overdue cutoff: must remain idempotent with 0 missing slots.
            after_overdue = grid_ms + 240_000  # Past both (+8s + 165s) and (+35s + 165s), before next +300s slot.
            r_first = rec.reconcile(after_overdue)
            r_second = rec.reconcile(after_overdue)
            assert r_first == {"um_oi_now": 0, "um_premium": 0}
            assert r_second == {"um_oi_now": 0, "um_premium": 0}

            assert store.db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            rows = store.db.execute(
                "SELECT stream_id, capture_status, COUNT(*) FROM captures GROUP BY stream_id, capture_status ORDER BY stream_id"
            ).fetchall()
            assert [(r[0], r[1], r[2]) for r in rows] == [
                ("um_oi_now", "SUCCESS", 1),
                ("um_premium", "SUCCESS", 1),
            ]
            assert Sealer(store).verify()["blobs"] == 2

    assert rc2 == 0
    assert calls == ["/fapi/v1/openInterest", "/fapi/v1/premiumIndex"]


def test_stop_command_when_not_running_is_clean_and_leaves_no_sentinel(tmp_path):
    root = tmp_path / "not_running"
    activate(root, at_ms=utc_ms())
    assert main(["stop", "--root", str(root), "--wait-s", "1"]) == 0
    assert not stop_request_path(root).exists()
