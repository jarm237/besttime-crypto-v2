"""Crash-consistent, append-only SQLite manifest plus content-addressed zstd blobs."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from typing import Any
from uuid import uuid4

from .compression import compress, decompress
from .config import Stream, VERSION, canonical, utc_ms
from .schema_fp import fingerprint

DDL = """
CREATE TABLE IF NOT EXISTS captures (
  capture_id            TEXT PRIMARY KEY,
  collector_version     TEXT NOT NULL,
  config_sha256         TEXT NOT NULL,
  stream_id             TEXT NOT NULL,
  source                TEXT NOT NULL,
  endpoint              TEXT NOT NULL,
  request_params_json   TEXT NOT NULL,
  scheduled_slot_ms     INTEGER NOT NULL,
  attempt_no            INTEGER NOT NULL CHECK (attempt_no >= 0),
  capture_origin        TEXT NOT NULL CHECK (capture_origin IN
                           ('NATIVE_REALTIME','NATIVE_LATE','BACKFILLED','GAP_RECONCILED')),
  capture_status        TEXT NOT NULL CHECK (capture_status IN
                           ('SUCCESS','HTTP_ERROR','NETWORK_ERROR','TIMEOUT',
                            'DECODE_ERROR','MISSING_CAPTURE')),
  request_started_ms    INTEGER,
  response_received_ms  INTEGER,
  rtt_ms                REAL,
  http_status           INTEGER,
  http_date_header      TEXT,
  response_headers_json TEXT,
  content_encoding      TEXT,
  exchange_event_ms     INTEGER,
  payload_bytes         INTEGER,
  raw_payload_sha256    TEXT,
  raw_blob_path         TEXT,
  schema_fingerprint    TEXT,
  schema_drift_detected INTEGER CHECK(schema_drift_detected IN (0,1)),
  error_class           TEXT,
  inserted_ms           INTEGER NOT NULL,
  UNIQUE(stream_id, scheduled_slot_ms, attempt_no, capture_origin),
  CHECK (
      (capture_status = 'MISSING_CAPTURE' AND capture_origin = 'GAP_RECONCILED'
       AND attempt_no = 0 AND request_started_ms IS NULL
       AND response_received_ms IS NULL AND raw_payload_sha256 IS NULL)
      OR (capture_status <> 'MISSING_CAPTURE' AND attempt_no >= 1)
  ),
  CHECK (raw_payload_sha256 IS NULL OR
         (length(raw_payload_sha256) = 64 AND payload_bytes IS NOT NULL
          AND raw_blob_path IS NOT NULL)),
  CHECK (capture_status <> 'SUCCESS' OR
         (response_received_ms IS NOT NULL AND raw_payload_sha256 IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS idx_capture_stream_slot ON captures(stream_id, scheduled_slot_ms);
CREATE INDEX IF NOT EXISTS idx_capture_received ON captures(stream_id, response_received_ms);
CREATE INDEX IF NOT EXISTS idx_capture_hash ON captures(raw_payload_sha256);
CREATE INDEX IF NOT EXISTS idx_capture_inserted ON captures(inserted_ms);
CREATE TABLE IF NOT EXISTS clock_checks (
  clock_check_id         TEXT PRIMARY KEY,
  capture_id             TEXT NOT NULL UNIQUE REFERENCES captures(capture_id),
  request_started_ms     INTEGER NOT NULL,
  response_received_ms   INTEGER NOT NULL,
  server_time_ms         INTEGER NOT NULL,
  rtt_ms                 REAL NOT NULL,
  offset_midpoint_ms     REAL NOT NULL,
  offset_error_bound_ms  REAL NOT NULL,
  inserted_ms            INTEGER NOT NULL
);
CREATE TRIGGER IF NOT EXISTS captures_no_update BEFORE UPDATE ON captures
BEGIN SELECT RAISE(ABORT, 'append-only captures'); END;
CREATE TRIGGER IF NOT EXISTS captures_no_delete BEFORE DELETE ON captures
BEGIN SELECT RAISE(ABORT, 'append-only captures'); END;
CREATE TRIGGER IF NOT EXISTS clock_no_update BEFORE UPDATE ON clock_checks
BEGIN SELECT RAISE(ABORT, 'append-only clock_checks'); END;
CREATE TRIGGER IF NOT EXISTS clock_no_delete BEFORE DELETE ON clock_checks
BEGIN SELECT RAISE(ABORT, 'append-only clock_checks'); END;
"""


def fsync_dir(path: Path) -> None:
    """Best effort on OS where directory descriptors can be opened."""
    if os.name == "nt":
        return
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def atomic_write_new(path: Path, contents: bytes) -> None:
    """Create once, fsync then publish; refuse silently replacing sealed files."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        raise FileExistsError(path)
    fd, temp_name = tempfile.mkstemp(prefix=".tmp-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(contents)
            f.flush()
            os.fsync(f.fileno())
        if path.exists():
            raise FileExistsError(path)
        os.replace(temp_name, path)
        fsync_dir(path.parent)
    finally:
        if os.path.exists(temp_name):
            os.unlink(temp_name)


class Storage:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.root / "manifest.db", isolation_level=None,
                                  timeout=5.0)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(DDL)

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _blob(self, raw: bytes) -> tuple[str, str]:
        sha = hashlib.sha256(raw).hexdigest()
        rel = f"raw/sha256/{sha[:2]}/{sha[2:4]}/{sha}.body.zst"
        path = self.root / rel
        if not path.exists():
            atomic_write_new(path, compress(raw))  # fsync blob, THEN DB commit
        if hashlib.sha256(decompress(path.read_bytes())).hexdigest() != sha:
            raise IOError("Existing raw blob failed SHA-256 validation")
        return sha, rel

    def previous_schema(self, stream_id: str) -> str | None:
        row = self.db.execute("""SELECT schema_fingerprint FROM captures
          WHERE stream_id=? AND capture_status='SUCCESS' AND schema_fingerprint IS NOT NULL
          ORDER BY inserted_ms DESC, rowid DESC LIMIT 1""", (stream_id,)).fetchone()
        return row[0] if row else None

    def next_attempt(self, stream_id: str, slot_ms: int) -> int:
        row = self.db.execute("""SELECT MAX(attempt_no) FROM captures
            WHERE stream_id=? AND scheduled_slot_ms=? AND attempt_no>0""",
            (stream_id, slot_ms)).fetchone()
        return (row[0] or 0) + 1

    def has_terminal_native_attempt(self, stream_id: str, slot_ms: int) -> bool:
        """Return whether the latest native attempt must not be retried.

        The retry contract is deliberately narrow: only transport failures,
        timeouts, HTTP 429 and selected 5xx statuses are retryable.
        """
        row = self.db.execute("""SELECT capture_status,http_status FROM captures
            WHERE stream_id=? AND scheduled_slot_ms=? AND attempt_no>0
              AND capture_origin IN ('NATIVE_REALTIME','NATIVE_LATE')
            ORDER BY attempt_no DESC, inserted_ms DESC LIMIT 1""",
            (stream_id, slot_ms)).fetchone()
        if not row:
            return False
        status, http_status = row
        if status == "SUCCESS":
            return True
        if status == "DECODE_ERROR":
            return True
        if status == "HTTP_ERROR":
            return http_status not in {429, 500, 502, 503, 504}
        return False

    def missing_blob_references(self) -> list[str]:
        """Return manifest-relative blob paths that do not exist on disk."""
        refs = {x[0] for x in self.db.execute(
            "SELECT DISTINCT raw_blob_path FROM captures WHERE raw_blob_path IS NOT NULL"
        )}
        return sorted(rel for rel in refs if not (self.root / rel).is_file())

    def ontime_success(self, stream: Stream, slot_ms: int) -> bool:
        row = self.db.execute("""SELECT 1 FROM captures WHERE stream_id=? AND scheduled_slot_ms=?
             AND capture_status='SUCCESS' AND capture_origin='NATIVE_REALTIME'
             AND response_received_ms<=? LIMIT 1""",
             (stream.stream_id, slot_ms, slot_ms + stream.grace_ms)).fetchone()
        return bool(row)

    def has_gap(self, stream_id: str, slot_ms: int) -> bool:
        return bool(self.db.execute("""SELECT 1 FROM captures WHERE stream_id=? AND scheduled_slot_ms=?
            AND capture_status='MISSING_CAPTURE' LIMIT 1""", (stream_id, slot_ms)).fetchone())

    def _check_time_not_sealed(self, inserted_ms: int) -> None:
        """Fail closed if local wall clock rolled back into a sealed UTC day."""
        seal_dir = self.root / "seals"
        if not seal_dir.exists():
            return
        sealed = sorted(seal_dir.glob("????-??-??.jsonl"))
        if sealed and inserted_ms < _day_end_ms(sealed[-1].stem):
            raise RuntimeError("CLOCK_ROLLBACK_OR_PRIOR_DAY_INSERT: cannot mutate sealed day")

    def save(self, stream: Stream, config_sha256: str, slot_ms: int, attempt_no: int,
             origin: str, status: str, *, body: bytes | None = None,
             parsed: Any = None, request_started_ms: int | None = None,
             response_received_ms: int | None = None, rtt_ms: float | None = None,
             http_status: int | None = None, headers: dict | None = None,
             error_class: str | None = None, inserted_ms: int | None = None,
             pre_blob_hook=None, request_params: dict | None = None) -> str:
        inserted_ms = utc_ms() if inserted_ms is None else inserted_ms
        self._check_time_not_sealed(inserted_ms)
        sha = rel = None
        if body is not None:
            sha, rel = self._blob(body)
        if pre_blob_hook is not None:
            pre_blob_hook()  # fault injection to prove crash between blob and DB
        fp = fingerprint(parsed) if status == "SUCCESS" and parsed is not None else None
        prev_fp = self.previous_schema(stream.stream_id) if fp else None
        drift = int(prev_fp is not None and prev_fp != fp) if fp else None
        event_ms = None
        if isinstance(parsed, dict):
            for name in ("time", "serverTime", "timestamp"):
                if isinstance(parsed.get(name), int):
                    event_ms = parsed[name]
                    break
            if event_ms is None and isinstance(parsed.get("usOut"), int):
                event_ms = parsed["usOut"] // 1000
        if status == "MISSING_CAPTURE":
            assert origin == "GAP_RECONCILED" and attempt_no == 0 and body is None
        ident = str(uuid4())
        effective_params = stream.params if request_params is None else request_params
        values = dict(
            capture_id=ident, collector_version=VERSION, config_sha256=config_sha256,
            stream_id=stream.stream_id, source=stream.source, endpoint=stream.path,
            request_params_json=canonical(effective_params).decode("utf-8"),
            scheduled_slot_ms=slot_ms, attempt_no=attempt_no, capture_origin=origin,
            capture_status=status, request_started_ms=request_started_ms,
            response_received_ms=response_received_ms, rtt_ms=rtt_ms,
            http_status=http_status, http_date_header=(headers or {}).get("date"),
            response_headers_json=canonical(headers or {}).decode("utf-8") if headers is not None else None,
            content_encoding=(headers or {}).get("content-encoding"),
            exchange_event_ms=event_ms, payload_bytes=len(body) if body is not None else None,
            raw_payload_sha256=sha, raw_blob_path=rel, schema_fingerprint=fp,
            schema_drift_detected=drift, error_class=error_class, inserted_ms=inserted_ms
        )
        clock_values = None
        if stream.stream_id == "um_clock" and status == "SUCCESS":
            st = parsed.get("serverTime") if isinstance(parsed, dict) else None
            if not isinstance(st, int) or isinstance(st, bool):
                raise ValueError("Clock response lacks integer serverTime")
            if request_started_ms is None or response_received_ms is None or rtt_ms is None:
                raise ValueError("Clock requires start, receipt and RTT")
            mid = (request_started_ms + response_received_ms) / 2
            clock_values = dict(clock_check_id=str(uuid4()), capture_id=ident,
                request_started_ms=request_started_ms, response_received_ms=response_received_ms,
                server_time_ms=st, rtt_ms=rtt_ms, offset_midpoint_ms=st-mid,
                offset_error_bound_ms=max(rtt_ms / 2, (response_received_ms-request_started_ms)/2),
                inserted_ms=inserted_ms)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.db.execute(f"INSERT INTO captures ({','.join(values)}) VALUES ({','.join(':'+k for k in values)})", values)
            if clock_values:
                self.db.execute(f"INSERT INTO clock_checks ({','.join(clock_values)}) VALUES ({','.join(':'+k for k in clock_values)})", clock_values)
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        return ident

    def raw(self, capture_id: str) -> bytes:
        row = self.db.execute("SELECT raw_blob_path, raw_payload_sha256 FROM captures WHERE capture_id=?",
                              (capture_id,)).fetchone()
        if not row or not row[0]:
            raise KeyError(capture_id)
        raw = decompress((self.root / row[0]).read_bytes())
        if hashlib.sha256(raw).hexdigest() != row[1]:
            raise IOError("SHA-256 mismatch")
        return raw

    def orphan_blobs(self) -> list[Path]:
        refs = {x[0] for x in self.db.execute("SELECT DISTINCT raw_blob_path FROM captures WHERE raw_blob_path IS NOT NULL")}
        return [p for p in (self.root / "raw" / "sha256").rglob("*.body.zst")
                if p.relative_to(self.root).as_posix() not in refs] if (self.root / "raw").exists() else []


def _day_end_ms(day: str) -> int:
    from datetime import date, datetime, timezone, timedelta
    d = date.fromisoformat(day) + timedelta(days=1)
    return int(datetime.combine(d, datetime.min.time(), tzinfo=timezone.utc).timestamp()*1000)


def final_klines(raw: bytes, request_started_ms: int) -> list:
    """Derived view only: raw includes the current in-progress candle untouched."""
    arr = json.loads(raw)
    if not isinstance(arr, list):
        raise TypeError("Expected kline array")
    return [row for row in arr if isinstance(row, list) and len(row)>6 and
            isinstance(row[6], int) and row[6] < request_started_ms]
