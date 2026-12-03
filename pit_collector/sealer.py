"""Daily UTC INSERT-time capture/clock seals chained across days; immutable on disk."""
from __future__ import annotations
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path

from .config import Stream, canonical, utc_ms
from .storage import Storage, _day_end_ms, atomic_write_new


def _day_start_ms(day: str) -> int:
    return _day_end_ms((date.fromisoformat(day)-timedelta(days=1)).isoformat())


def _iso_day(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, timezone.utc).date().isoformat()


class Sealer:
    def __init__(self, store: Storage):
        self.store = store
        self.dir = store.root / "seals"
        self.dir.mkdir(exist_ok=True)

    def _rows(self, day: str) -> tuple[bytes, int, int]:
        start, end = _day_start_ms(day), _day_end_ms(day)
        entries = []
        counts = {}
        for table, id_name in (("captures", "capture_id"), ("clock_checks", "clock_check_id")):
            rows = self.store.db.execute(
                f"SELECT * FROM {table} WHERE inserted_ms>=? AND inserted_ms<? ORDER BY inserted_ms,{id_name}",
                (start,end)).fetchall()
            counts[table] = len(rows)
            for row in rows:
                entries.append((row["inserted_ms"], table, row[id_name],
                                {"table":table,"row":dict(row)}))
        entries.sort(key=lambda x: (x[0],x[1],x[2]))
        data = b"".join(canonical(item[3])+b"\n" for item in entries)
        return data, counts["captures"], counts["clock_checks"]

    def _prior_hash(self, day: str) -> str | None:
        files = sorted(p for p in self.dir.glob("????-??-??.jsonl") if p.stem < day)
        if not files:
            return None
        prev = json.loads(files[-1].read_text("utf-8"))
        return prev["seal_sha256"]

    def seal_day(self, day: str, now_ms: int | None = None) -> dict:
        now_ms = utc_ms() if now_ms is None else now_ms
        if now_ms < _day_end_ms(day) + 60_000:
            raise RuntimeError("Daily seal allowed after UTC day-end + 60 seconds")
        rows, nc, nk = self._rows(day)
        rows_hash = hashlib.sha256(rows).hexdigest()
        rows_path = self.dir / f"{day}.rows.jsonl"
        seal_path = self.dir / f"{day}.jsonl"
        record = dict(version=1, utc_day=day, captures_count=nc, clock_checks_count=nk,
                      records_sha256=rows_hash, prior_seal_sha256=self._prior_hash(day))
        seal_sha = hashlib.sha256(canonical(record)).hexdigest()
        record["seal_sha256"] = seal_sha
        seal_bytes = canonical(record)+b"\n"
        if rows_path.exists():
            if rows_path.read_bytes() != rows:
                raise ValueError("Previously written day rows mismatch DB")
        else:
            atomic_write_new(rows_path, rows)
        if seal_path.exists():
            if seal_path.read_bytes() != seal_bytes:
                raise ValueError("Immutable day seal differs from current data")
        else:
            atomic_write_new(seal_path, seal_bytes)
        return record

    def seal_completed(self, streams: tuple[Stream, ...], now_ms: int | None = None) -> list[dict]:
        now_ms = utc_ms() if now_ms is None else now_ms
        if not streams:
            return []
        first_day = _iso_day(min(s.activation_ms for s in streams))
        last_day = _iso_day(now_ms-60_000)
        if _day_end_ms(last_day) + 60_000 > now_ms:
            last_day = (date.fromisoformat(last_day)-timedelta(days=1)).isoformat()
        d = date.fromisoformat(first_day)
        out = []
        while d <= date.fromisoformat(last_day):
            out.append(self.seal_day(d.isoformat(), now_ms))
            d += timedelta(days=1)
        return out

    def verify(self, verify_blobs: bool = True) -> dict:
        files = sorted(self.dir.glob("????-??-??.jsonl"))
        previous_hash = None
        prev_day = None
        counts = {"days":0,"captures":0,"clock_checks":0,"blobs":0}
        for path in files:
            rec = json.loads(path.read_bytes())
            if rec["utc_day"] != path.stem:
                raise ValueError("Seal day filename mismatch")
            if prev_day and (date.fromisoformat(path.stem)-date.fromisoformat(prev_day)).days != 1:
                raise ValueError("Seal chain missing calendar days")
            if rec["prior_seal_sha256"] != previous_hash:
                raise ValueError("Seal chain predecessor mismatch")
            expect = hashlib.sha256(canonical({k:v for k,v in rec.items() if k!="seal_sha256"})).hexdigest()
            if expect != rec["seal_sha256"]:
                raise ValueError("Seal record SHA mismatch")
            rows, nc, nk = self._rows(path.stem)
            rows_path = self.dir / f"{path.stem}.rows.jsonl"
            if hashlib.sha256(rows).hexdigest() != rec["records_sha256"] or rows != rows_path.read_bytes():
                raise ValueError("Seal rows mismatch database or file")
            if nc != rec["captures_count"] or nk != rec["clock_checks_count"]:
                raise ValueError("Seal row counts mismatch")
            previous_hash, prev_day = rec["seal_sha256"], path.stem
            counts["days"] += 1
            counts["captures"] += nc
            counts["clock_checks"] += nk
        if verify_blobs:
            for row in self.store.db.execute("SELECT capture_id,raw_blob_path FROM captures WHERE raw_blob_path IS NOT NULL"):
                self.store.raw(row["capture_id"])
                counts["blobs"] += 1
        return counts
