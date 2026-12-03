from __future__ import annotations
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3

import httpx
import pytest

from pit_collector.client import CaptureClient
from pit_collector.config import Stream, activate, canonical, defaults, load, stamp, utc_ms
from pit_collector.reconciler import Reconciler
from pit_collector.schema_fp import fingerprint
from pit_collector.sealer import Sealer
from pit_collector.storage import Storage, final_klines
from pit_collector.worker import backup, due_once

SHA = "d"*64


@pytest.fixture
def s(tmp_path):
    with Storage(tmp_path) as store:
        yield store


def stream(stream_id="um_oi_now", **kw):
    base = next(x for x in defaults() if x.stream_id == stream_id)
    return replace(base, **({"active_from_utc": "2026-01-01T00:00:00Z"} | kw))


def insert(s, st, slot, body, *, attempt=1, origin="NATIVE_REALTIME", status="SUCCESS",
           inserted=None, started=None, received=None, parsed=None):
    received = received or utc_ms()
    started = started or received-10
    if parsed is None and body is not None and status == "SUCCESS":
        parsed = json.loads(body)
    return s.save(st, SHA, slot, attempt, origin, status, body=body, parsed=parsed,
                  request_started_ms=started, response_received_ms=received, rtt_ms=10.0,
                  http_status=200, headers={"date":"Wed, 01 Jan 2026 00:00:00 GMT"},
                  inserted_ms=inserted)


def test_01_raw_byte_fidelity_and_noncanonical_json(s):
    st = stream()
    raw = b'{  "b":2, "a": 1  }\n'
    x = insert(s, st, utc_ms()-1000, raw)
    assert s.raw(x) == raw
    assert s.db.execute("select raw_payload_sha256 from captures").fetchone()[0] == hashlib.sha256(raw).hexdigest()
    x2 = insert(s, st, utc_ms()-500, b'{"a":1,"b":2}', attempt=1)
    assert s.raw(x2) != s.raw(x)


def test_02_kline_in_progress_retained_and_filtered(s):
    start = 1_800_000_000_000
    rows = [[start-600_000,"1","1","1","1","1",start-300_001],
            [start-300_000,"1","1","1","1","1",start+299_999]]
    raw = json.dumps(rows).encode()
    x = insert(s, stream("spot_kline_5m"), start, raw, started=start)
    assert len(json.loads(s.raw(x))) == 2
    assert final_klines(s.raw(x), start) == [rows[0]]


def test_03_retry_429_timeout_success_all_attempt_rows(s):
    st = stream()
    sequence = [httpx.Response(429, content=b'{"msg":"limit"}', headers={"retry-after":"0"}),
                "timeout", httpx.Response(200, content=b'{"openInterest":"42","time":1800000000000}')]
    def handler(req):
        item=sequence.pop(0)
        if item == "timeout":
            raise httpx.ReadTimeout("fake timeout", request=req)
        return item
    client = httpx.Client(transport=httpx.MockTransport(handler))
    with CaptureClient(s, SHA, client=client, sleeper=lambda _:None, random_unit=lambda:0) as c:
        ids = c.capture_slot(st, utc_ms()-1500)
    assert len(ids) == 3
    assert [x[0] for x in s.db.execute("select capture_status from captures order by attempt_no")]==[
        "HTTP_ERROR","TIMEOUT","SUCCESS"]
    assert [x[0] for x in s.db.execute("select attempt_no from captures order by attempt_no")]==[1,2,3]


def test_04_restart_gap_reconcile_idempotent(s):
    st = stream(active_from_utc="2026-01-01T00:00:00Z")
    rec = Reconciler(s, (st,), SHA)
    start = 1767225600000  # 2026-01-01T00:00:00Z
    now = start + 21 * 60_000
    a=rec.reconcile(now)[st.stream_id]
    b=rec.reconcile(now)[st.stream_id]
    assert a >= 3 and b==0
    count=s.db.execute("select count(*) from captures where capture_status='MISSING_CAPTURE'").fetchone()[0]
    assert count==a
    assert s.db.execute("select min(scheduled_slot_ms) from captures").fetchone()[0] >= st.activation_ms
    # A restart uses cursor, not MAX(scheduled_slot) from unrelated captures.
    assert Reconciler(s,(st,),SHA).reconcile(now)[st.stream_id] == 0


def test_05_late_after_gap_retains_both(s):
    st=stream()
    slot=st.slot_at_or_before(1767225900000)
    rec=Reconciler(s,(st,),SHA)
    rec.reconcile(slot+st.grace_ms+st.retry_budget_ms+100)
    assert s.has_gap(st.stream_id,slot)
    cid=insert(s,st,slot,b'{"v":2}',origin="NATIVE_LATE",received=slot+st.grace_ms+1000)
    assert len(s.raw(cid))>0
    rows=s.db.execute("select capture_status,capture_origin from captures where scheduled_slot_ms=? order by attempt_no",(slot,)).fetchall()
    assert ("MISSING_CAPTURE","GAP_RECONCILED") in [tuple(r) for r in rows]
    assert ("SUCCESS","NATIVE_LATE") in [tuple(r) for r in rows]
    assert not s.ontime_success(st,slot)


def test_06_schema_fp_heterogeneous_array_permutation_and_drift(s):
    a={"symbols":[{"filters":[{"filterType":"LOT_SIZE","stepSize":"1"},{"filterType":"PRICE_FILTER","minPrice":"1"}]}]}
    b={"symbols":[{"filters":[{"filterType":"PRICE_FILTER","minPrice":"2"},{"filterType":"LOT_SIZE","stepSize":"2"}]},
                  {"filters":[{"filterType":"PRICE_FILTER","minPrice":"5"}]}]}
    assert fingerprint(a)==fingerprint(b)
    st=stream("um_exchange_info")
    slot=utc_ms()-1000
    insert(s,st,slot,json.dumps(a).encode())
    insert(s,st,slot+1000,json.dumps(b).encode())
    assert s.db.execute("select schema_drift_detected from captures order by rowid desc limit 1").fetchone()[0] == 0
    c={"symbols":[{"filters":[{"filterType":"PRICE_FILTER","minPrice":"1","newKey":True}]}]}
    insert(s,st,slot+2000,json.dumps(c).encode())
    assert s.db.execute("select schema_drift_detected from captures order by rowid desc limit 1").fetchone()[0] == 1


def test_07_crash_between_blob_and_db_orphan_allowed(s):
    st=stream()
    with pytest.raises(RuntimeError, match="simulated"):
        s.save(st,SHA,utc_ms()-500,1,"NATIVE_REALTIME","SUCCESS",
               body=b'{"v":4}',parsed={"v":4},request_started_ms=utc_ms()-100,
               response_received_ms=utc_ms(),pre_blob_hook=lambda: (_ for _ in ()).throw(RuntimeError("simulated")))
    assert s.db.execute("select count(*) from captures").fetchone()[0]==0
    assert len(s.orphan_blobs())==1


def test_08_blob_dedup_and_relative_paths(s):
    st=stream()
    x=insert(s,st,utc_ms()-3000,b'{"v":4}')
    y=insert(s,st,utc_ms()-2000,b'{"v":4}')
    assert x!=y
    hashes=s.db.execute("select distinct raw_blob_path from captures").fetchall()
    assert len(hashes)==1
    assert hashes[0][0].startswith("raw/sha256/")
    assert len(list((s.root/"raw").rglob("*.body.zst")))==1


def test_09_clockcheck_atomic_offset(s):
    st=stream("um_clock")
    mid=1800000000000
    x=insert(s,st,mid,b'{"serverTime":1800000000150}',started=mid-100,received=mid+100)
    row=s.db.execute("select offset_midpoint_ms,offset_error_bound_ms from clock_checks").fetchone()
    assert row[0]==150
    assert row[1]==100
    assert s.db.execute("select capture_id from clock_checks").fetchone()[0]==x


def test_10_read_only_whitelist_and_network_opt_in(s,tmp_path):
    st=stream()
    st.validate()
    with pytest.raises(ValueError):
        replace(st,path="/fapi/v1/order").validate()
    with pytest.raises(ValueError):
        replace(st,host="https://not-binance.example").validate()
    from pit_collector.worker import main
    activate(tmp_path/"root",at_ms=utc_ms()-1000)
    with pytest.raises(SystemExit):
        main(["once","--root",str(tmp_path/"root")])
    assert len(list((tmp_path/"root"/"raw").rglob("*.zst")))==0


def test_11_seal_chain_clock_rows_mutation_detection_and_time_fence(s):
    st=stream("um_clock")
    day="2026-01-01"
    start=1767225600000
    ident=insert(s,st,start,b'{"serverTime":1767225600150}',started=start,received=start+200,
                 inserted=start+20_000)
    seal=Sealer(s)
    rec=seal.seal_day(day,now_ms=start+2*86_400_000)
    assert rec["captures_count"]==1 and rec["clock_checks_count"]==1
    assert seal.verify()=={"days":1,"captures":1,"clock_checks":1,"blobs":1}
    with pytest.raises(sqlite3.DatabaseError,match="append-only"):
        s.db.execute("update captures set stream_id='x'")
    with pytest.raises(sqlite3.DatabaseError,match="append-only"):
        s.db.execute("delete from clock_checks")
    with pytest.raises(RuntimeError,match="CLOCK_ROLLBACK"):
        insert(s,st,start+10_000,b'{"serverTime":1767225600150}',started=start,
               received=start+200,inserted=start+60_000)


def test_12_config_activation_is_explicit_stable_and_future_slot(tmp_path):
    root=tmp_path/"root"
    at=1767225615000
    activate(root,at_ms=at)
    with pytest.raises(FileExistsError):
        activate(root,at_ms=at+1000)
    streams,h=load(root)
    assert len(streams)==9
    assert len(h)==64
    assert (root/"configs"/f"{h}.json").exists()
    oi=next(x for x in streams if x.stream_id=="um_oi_now")
    assert list(oi.expected_slots(at,at+300000))==[1767225908000]
    assert oi.slot_at_or_before(1767225908000)==1767225908000


def test_13_attempt_numbers_monotonic_across_origins(s):
    st=stream()
    slot=utc_ms()-1000
    insert(s,st,slot,b'{"x":1}',origin="NATIVE_REALTIME",attempt=1)
    assert s.next_attempt(st.stream_id,slot)==2
    insert(s,st,slot,b'{"x":2}',origin="NATIVE_LATE",attempt=2)
    assert s.next_attempt(st.stream_id,slot)==3


def test_14_bad_json_retains_body_as_decode_error(s):
    st=stream()
    def handler(req):
        return httpx.Response(200,content=b'{broken')
    with httpx.Client(transport=httpx.MockTransport(handler)) as hc:
        with CaptureClient(s,SHA,client=hc) as c:
            out=c.capture_slot(st,utc_ms()-1000)
    assert len(out)==1
    assert s.raw(out[0])==b'{broken'
    assert s.db.execute("select capture_status from captures").fetchone()[0]=="DECODE_ERROR"


def test_15_backup_restore_check_seals(s,tmp_path):
    day="2026-01-01"
    start=1767225600000
    insert(s,stream(),start,b'{"x":1}',inserted=start+1000)
    Sealer(s).seal_day(day,now_ms=start+2*86_400_000)
    dest=tmp_path/"backup"
    assert backup(s,dest)["days"]==1
    with Storage(dest) as restored:
        assert Sealer(restored).verify()["captures"]==1


def test_16_grace_offset_is_planned_fire_not_grid(s):
    st=stream("um_premium")
    slot=st.slot_at_or_before(1767225900000+st.offset_ms)
    assert slot==1767225900000+35_000
    assert slot + st.grace_ms == 1767225900000+155_000
    assert st.grace_s > st.retry_budget_s + st.timeout_s


def test_17_schema_fingerprint_includes_heterogeneous_types(s):
    assert fingerprint([1,"x",{"key":True}])==fingerprint([{"key":False},"y",2])
    assert fingerprint([1,"x"])!=fingerprint([1,"x",None])


def test_18_fail_no_implicit_historical_activation(tmp_path):
    from pit_collector.config import load
    with pytest.raises(FileNotFoundError):
        load(tmp_path)


def test_19_oi_history_first_seen_and_versioning(s):
    from pit_collector.views import oi_history_first_seen
    st=stream("um_oi_hist5")
    slot=utc_ms()-1000
    t=1800000000000
    a=json.dumps([{"timestamp":t,"sumOpenInterest":"10"}]).encode()
    b=json.dumps([{"timestamp":t,"sumOpenInterest":"11"}]).encode()
    insert(s,st,slot,a,received=slot+100)
    insert(s,st,slot+300,b,received=slot+400)
    result=oi_history_first_seen(s)
    assert len(result)==1
    assert result[0]["first_seen_received_ms"]==slot+100
    assert result[0]["observed_versions_count"]==2


def test_20_429_retry_after_cooldown(s):
    st=stream()
    calls=[]
    def handler(req):
        calls.append(req)
        return httpx.Response(429,content=b'wait',headers={"retry-after":"120"})
    with httpx.Client(transport=httpx.MockTransport(handler)) as hc:
        with CaptureClient(s,SHA,client=hc) as c:
            assert len(c.capture_slot(st,utc_ms()-500))==1
            assert len(c.capture_slot(st,utc_ms()-500))==0
    assert len(calls)==1


def test_21_seal_tampering_detected(s):
    day="2026-01-01"
    inserted=1767225600000+1000
    insert(s,stream(),inserted,b'{"x":1}',inserted=inserted)
    sealer=Sealer(s)
    sealer.seal_day(day,now_ms=inserted+2*86_400_000)
    path=s.root/"seals"/f"{day}.rows.jsonl"
    path.write_bytes(path.read_bytes() + b'TAMPER\n')
    with pytest.raises(ValueError,match="Seal rows mismatch"):
        sealer.verify()


def test_22_exclusive_worker_lock_prevents_double_run(tmp_path):
    from pit_collector.worker import exclusive_worker
    with exclusive_worker(tmp_path):
        with pytest.raises(RuntimeError,match="already active"):
            with exclusive_worker(tmp_path):
                pass
    with exclusive_worker(tmp_path):
        pass
