"""One-process UTC scheduler. Public GET only; no automatic network action on import."""
from __future__ import annotations
import argparse
from contextlib import contextmanager, nullcontext
import os
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import shutil
import sqlite3
import statistics
import time

from .client import CaptureClient
from .config import activate, load, utc_ms
from .reconciler import Reconciler
from .sealer import Sealer
from .storage import Storage



@contextmanager
def exclusive_worker(root: Path):
    """Nonblocking cross-platform advisory lock for *all* mutating commands.

    Keep the descriptor open through the command lifetime; lock file persists.
    """
    root.mkdir(parents=True, exist_ok=True)
    fd = os.open(root / "worker.lock", os.O_CREAT | os.O_RDWR, 0o600)
    try:
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            try:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            except OSError as exc:
                raise RuntimeError("Collector already active (worker.lock)") from exc
        else:
            import fcntl
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError("Collector already active (worker.lock)") from exc
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        os.close(fd)


def due_once(streams, capture: CaptureClient, now_ms: int | None = None) -> dict:
    now_ms = utc_ms() if now_ms is None else now_ms
    done: dict[str,int] = {}
    for stream in sorted(streams, key=lambda s: s.offset_s):
        slot = stream.slot_at_or_before(now_ms)
        if slot < stream.activation_ms or now_ms > slot + stream.grace_ms:
            continue
        if capture.store.has_terminal_native_attempt(stream.stream_id, slot):
            continue
        if capture.store.next_attempt(stream.stream_id, slot) > stream.max_attempts:
            continue
        n = len(capture.capture_slot(stream, slot))
        if n:
            done[stream.stream_id] = n
    return done


def health(store: Storage, streams=None) -> dict:
    now = utc_ms()
    rows = store.db.execute("SELECT capture_status, COUNT(*) FROM captures GROUP BY capture_status").fetchall()
    last = store.db.execute("SELECT MAX(response_received_ms) FROM captures").fetchone()[0]
    latest = store.db.execute("SELECT offset_midpoint_ms,offset_error_bound_ms FROM clock_checks ORDER BY inserted_ms DESC LIMIT 1").fetchone()
    rtts = sorted(float(x[0]) for x in store.db.execute(
        "SELECT rtt_ms FROM captures WHERE rtt_ms IS NOT NULL"
    ))
    p95 = rtts[math.ceil(len(rtts) * 0.95) - 1] if rtts else None
    result = dict(status_counts={x[0]:x[1] for x in rows},
                total=store.db.execute("SELECT COUNT(*) FROM captures").fetchone()[0],
                clock_checks=store.db.execute("SELECT COUNT(*) FROM clock_checks").fetchone()[0],
                last_receipt_ms=last, orphan_blob_count=len(store.orphan_blobs()),
                last_receipt_age_ms=max(0, now-last) if last is not None else None,
                missing_blob_reference_count=len(store.missing_blob_references()),
                rtt_median_ms=statistics.median(rtts) if rtts else None,
                rtt_p95_ms=p95,
                latest_clock_offset_midpoint_ms=latest[0] if latest else None,
                latest_clock_uncertainty_ms=latest[1] if latest else None)
    if streams:
        coverage = {}
        for st in streams:
            first = next(st.expected_slots(st.activation_ms, st.activation_ms + st.cadence_ms), None)
            last_expected = st.slot_at_or_before(now-st.grace_ms-st.retry_budget_ms)
            expected = max(0, (last_expected-first)//st.cadence_ms + 1) if first is not None and first <= last_expected else 0
            ontime = store.db.execute("SELECT COUNT(DISTINCT scheduled_slot_ms) FROM captures WHERE stream_id=? AND capture_status='SUCCESS' AND capture_origin='NATIVE_REALTIME' AND response_received_ms<=scheduled_slot_ms+?", (st.stream_id,st.grace_ms)).fetchone()[0]
            late = store.db.execute("SELECT COUNT(DISTINCT scheduled_slot_ms) FROM captures WHERE stream_id=? AND capture_status='SUCCESS' AND capture_origin='NATIVE_LATE'", (st.stream_id,)).fetchone()[0]
            missing = store.db.execute("SELECT COUNT(*) FROM captures WHERE stream_id=? AND capture_status='MISSING_CAPTURE'", (st.stream_id,)).fetchone()[0]
            drift = store.db.execute("SELECT COUNT(*) FROM captures WHERE stream_id=? AND schema_drift_detected=1",(st.stream_id,)).fetchone()[0]
            attempts = store.db.execute("SELECT COUNT(*) FROM captures WHERE stream_id=? AND attempt_no>0", (st.stream_id,)).fetchone()[0]
            malformed = store.db.execute("SELECT COUNT(*) FROM captures WHERE stream_id=? AND capture_status='DECODE_ERROR'", (st.stream_id,)).fetchone()[0]
            coverage[st.stream_id]=dict(expected_overdue_slots=expected, ontime_success_slots=ontime,
                                        late_success_slots=late, missing_declarations=missing,
                                        schema_drift_events=drift,
                                        malformed_attempts=malformed,
                                        ontime_success_pct=(100.0*ontime/expected) if expected else None,
                                        late_success_pct=(100.0*late/expected) if expected else None,
                                        missing_pct=(100.0*missing/expected) if expected else None,
                                        malformed_pct=(100.0*malformed/attempts) if attempts else None)
        result["stream_coverage"] = coverage
    return result


def backup(store: Storage, target: Path) -> dict:
    source_resolved = store.root.resolve()
    target_resolved = target.resolve()
    copied_trees = tuple((source_resolved / name) for name in ("raw", "seals", "configs"))
    if target_resolved == source_resolved or any(
            target_resolved == tree or tree in target_resolved.parents
            for tree in copied_trees):
        raise ValueError("Backup target must not be inside an evidence tree being copied")
    if target.exists() and not target.is_dir():
        raise FileExistsError("Backup target must be a directory")
    if target.exists() and any(target.iterdir()):
        raise FileExistsError("Backup target must be empty")
    target.mkdir(parents=True, exist_ok=True)
    dest = sqlite3.connect(target/"manifest.db")
    try:
        store.db.backup(dest)
    finally:
        dest.close()
    for rel in ("raw", "seals", "configs"):
        src = store.root / rel
        if src.exists():
            shutil.copytree(src, target / rel, dirs_exist_ok=True)
    if (store.root / "streams.json").exists():
        shutil.copy2(store.root/"streams.json", target/"streams.json")
    if (store.root / "reconciler_state.json").exists():
        shutil.copy2(store.root/"reconciler_state.json", target/"reconciler_state.json")
    with Storage(target) as restored:
        checks = Sealer(restored).verify(verify_blobs=True)
    return checks


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only Binance BTCUSDT PIT evidence worker")
    parser.add_argument("command", choices=["activate","once","run","reconcile","seal","verify","health","backup"])
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--allow-network", action="store_true", help="required for once/run")
    parser.add_argument("--backup-to", type=Path)
    args = parser.parse_args(argv)
    if args.command == "activate":
        print(f"activated: {activate(args.root)}")
        print("Confirm streams.json activation times and commit/version the config before running.")
        return 0
    streams, config_sha = load(args.root)
    guard = exclusive_worker(args.root) if args.command in {"once", "run", "reconcile", "seal", "backup"} else nullcontext()
    with guard:
        with Storage(args.root) as store:
            if args.command == "verify":
                print(json.dumps(Sealer(store).verify(), indent=2))
                return 0
            if args.command == "health":
                print(json.dumps(health(store, streams), indent=2))
                return 0
            if args.command == "backup":
                if args.backup_to is None:
                    parser.error("backup requires --backup-to")
                print(json.dumps(backup(store, args.backup_to), indent=2))
                return 0
            rec = Reconciler(store, streams, config_sha)
            seal = Sealer(store)
            if args.command == "reconcile":
                print(json.dumps(rec.reconcile(), indent=2))
                return 0
            if args.command == "seal":
                print(json.dumps(seal.seal_completed(streams), indent=2))
                return 0
            if not args.allow_network:
                parser.error("Network is disabled by default: add --allow-network for once/run")
            with CaptureClient(store, config_sha) as client:
                if args.command == "once":
                    print(json.dumps(due_once(streams, client), indent=2))
                    print(json.dumps(rec.reconcile(), indent=2))
                    seal.seal_completed(streams)
                    return 0
                print("Collector started: public GET only, no trading, no research/G4")
                last_hour = None
                # No daemon/background tasks: process remains foreground until stopped.
                rec.reconcile()
                seal.seal_completed(streams)
                try:
                    while True:
                        now = utc_ms()
                        key = datetime.fromtimestamp(now/1000, timezone.utc).strftime("%Y-%m-%dT%H")
                        if key != last_hour:
                            rec.reconcile(now)
                            seal.seal_completed(streams, now)
                            last_hour = key
                        done = due_once(streams, client, now)
                        for name,count in done.items():
                            print(json.dumps({"stream_id":name,"attempts":count,"utc_ms":utc_ms()}), flush=True)
                        time.sleep(2)
                except KeyboardInterrupt:
                    print("Stopped; append-only evidence retained")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
