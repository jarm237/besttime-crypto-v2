from dataclasses import replace
import json

import httpx
import pytest

from pit_collector.client import CaptureClient
from pit_collector.config import activate, load, utc_ms
from pit_collector.storage import Storage
from pit_collector.worker import backup, due_once, exclusive_worker, health, main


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
