"""Idempotent gap declarations with persistent per-stream cursor independent of DB MAX(slot)."""
from __future__ import annotations
import json
import os
from pathlib import Path
import tempfile

from .config import Stream, canonical, utc_ms
from .storage import Storage, fsync_dir


class Reconciler:
    def __init__(self, storage: Storage, streams: tuple[Stream, ...], config_sha: str):
        self.storage, self.streams, self.config_sha = storage, streams, config_sha
        self.cursor_file = storage.root / "reconciler_state.json"

    def _cursor(self) -> dict[str, int]:
        if not self.cursor_file.exists():
            return {}
        raw = json.loads(self.cursor_file.read_bytes())
        if raw.get("config_sha256") != self.config_sha:
            # New schedule/config must start from activation, not skip historical gaps.
            return {}
        return {k: int(v) for k, v in raw.get("last_evaluated_slot_ms", {}).items()}

    def _save_cursor(self, cursor: dict[str, int]):
        obj = {"config_sha256": self.config_sha, "last_evaluated_slot_ms": cursor}
        data = canonical(obj) + b"\n"
        fd, tmp = tempfile.mkstemp(dir=self.storage.root, prefix=".cursor-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.cursor_file)
            fsync_dir(self.storage.root)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)

    def reconcile(self, now_ms: int | None = None, max_slots_per_stream: int = 20000) -> dict[str, int]:
        now_ms = utc_ms() if now_ms is None else now_ms
        cursor = self._cursor()
        summary = {}
        for stream in self.streams:
            total, evaluated, last = 0, 0, cursor.get(stream.stream_id)
            start = stream.activation_ms if last is None else last + stream.cadence_ms
            # Conservative cutoff: wait for grace AND entire retry budget.
            end = now_ms - stream.grace_ms - stream.retry_budget_ms
            for slot in stream.expected_slots(start, end):
                if evaluated >= max_slots_per_stream:
                    break
                evaluated += 1
                if not self.storage.ontime_success(stream, slot) and not self.storage.has_gap(stream.stream_id, slot):
                    try:
                        self.storage.save(stream, self.config_sha, slot, 0,
                                          "GAP_RECONCILED", "MISSING_CAPTURE", inserted_ms=now_ms)
                        total += 1
                    except Exception:
                        # Do not advance cursor on failed insertion.
                        self._save_cursor(cursor)
                        raise
                cursor[stream.stream_id] = slot
            summary[stream.stream_id] = total
            self._save_cursor(cursor)
        return summary
