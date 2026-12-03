"""Read-only as-observed views. Never backdate API availability to exchange timestamps."""
from __future__ import annotations
import hashlib
import json

from .config import canonical
from .storage import Storage


def oi_history_first_seen(store: Storage) -> list[dict]:
    """First observed receipt of an OI history period and observed revisions.

    An observation interval starts no earlier than the last comparable successful
    poll. This is NOT an exact exchange publication timestamp. Endpoint `limit=3`
    means absence of an older timestamp in a response is not proof of nonpublication.
    """
    results: dict[int, dict] = {}
    query = """SELECT capture_id,response_received_ms FROM captures
        WHERE stream_id='um_oi_hist5' AND capture_status='SUCCESS'
        ORDER BY response_received_ms,capture_id"""
    for row in store.db.execute(query):
        if row["response_received_ms"] is None:
            continue
        payload = json.loads(store.raw(row["capture_id"]))
        if not isinstance(payload, list):
            continue
        for point in payload:
            if not isinstance(point, dict) or type(point.get("timestamp")) is not int:
                continue
            timestamp = point["timestamp"]
            phash = hashlib.sha256(canonical(point)).hexdigest()
            if timestamp not in results:
                results[timestamp] = dict(timestamp_ms=timestamp,
                    first_seen_received_ms=row["response_received_ms"],
                    first_seen_capture_id=row["capture_id"],
                    distinct_observed_versions=[phash])
            elif phash not in results[timestamp]["distinct_observed_versions"]:
                results[timestamp]["distinct_observed_versions"].append(phash)
    return [dict(v, observed_versions_count=len(v["distinct_observed_versions"]))
            for _, v in sorted(results.items())]
