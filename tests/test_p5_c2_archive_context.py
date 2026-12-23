"""P5-C2 opt-in archive cache correctness and Native-PIT/P4 non-substitution.

All tests are synthetic/offline, not new source receipts or field evidence.
"""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import http.client
import json
from pathlib import Path
import threading

import pytest

from pit_research import p4_local_api as api
from pit_research import p5_c2_archive_context as c2
from pit_research.p2_engine import build_shared_market_snapshot


def fake_stats(horizon: str) -> dict:
    return {
        "archive_input_bar_count": 14_400,
        "metric_window_bar_count": 8_641,
        "metric_window_missing_bars": 0,
        "trailing_contiguous_bars": 14_400,
        "warmup_bar_count": 5_712,
        "pre_window_loaded_bar_count": 5_759,
        "ewma_input_sensitivity": {
            "full_unused_initial_5m_return_count": 47,
            "full_input_unrounded_ann_vol_pct": 79.22023876310014,
            "short_input_unrounded_ann_vol_pct": 90.6915747922682,
            "unrounded_difference_percentage_points": -11.471336029168057,
            "shared_trailing_4h_block_mismatch_count": 0,
        },
        "rv": {"status": "VALID"},
        "ewma": {"status": "BASELINE_ONLY"},
        "historical_excursion": {
            "status": "VALID" if horizon == "24H" else "INSUFFICIENT_DATA",
            "effective_non_overlapping_count": 49 if horizon == "24H" else 16,
            "observation_count": 294 if horizon == "24H" else 282,
        },
        "source_boundary_missing_bars": 0,
        "archive_first_open_ms": c2.PINNED_START_MS,
        "archive_last_closed_close_ms": c2.PINNED_CUTOFF_MS - 1,
    }


def stub_generation(root: Path, source: Path, checksum: Path) -> c2.VerifiedGeneration:
    def fingerprint(path: Path) -> c2.FileFingerprint:
        stat = path.stat()
        return c2.FileFingerprint(
            path=path.resolve(strict=True), size_bytes=stat.st_size,
            mtime_ns=stat.st_mtime_ns, sha256=sha256(path.read_bytes()).hexdigest(),
            kind="checksum" if path.suffix == ".CHECKSUM" else "zip",
        )
    return c2.VerifiedGeneration(
        generation_id="test-generation",
        root=root.resolve(strict=True),
        sources=(fingerprint(source), fingerprint(checksum)),
        stats_24h_json=json.dumps(fake_stats("24H")),
        stats_72h_json=json.dumps(fake_stats("72H")),
        source_count=21,
    )


def test_c2_startup_only_generation_and_stat_invalidation(tmp_path, monkeypatch):
    root = tmp_path / "archive"
    pit = tmp_path / "native-pit"
    root.mkdir()
    pit.mkdir()
    zip_path = root / "x.zip"
    checksum_path = root / "x.zip.CHECKSUM"
    zip_path.write_bytes(b"synthetic source, not an official ZIP")
    checksum_path.write_bytes(b"synthetic checksum, not an official receipt")
    generation = stub_generation(root, zip_path, checksum_path)
    calls = []
    def load(p: Path):
        calls.append(p)
        return generation
    monkeypatch.setattr(c2, "_load_generation", load)
    cache = c2.PinnedHistoricalCache(root, pit)
    assert len(calls) == 1
    as_of = c2.PINNED_CUTOFF_MS + 60 * 60_000
    instrument = ("binance_um", "usd_m_perpetual", "BTCUSDT")
    first = cache.context(request_as_of_ms=as_of, native_last_closed_utc=None,
                          horizon="24H", instrument=instrument)
    assert first["status"] == "AVAILABLE"
    assert first["metrics"]["ewma"]["status"] == "BASELINE_ONLY"
    before_cutoff = cache.context(
        request_as_of_ms=c2.PINNED_CUTOFF_MS - 60_000,
        native_last_closed_utc=None, horizon="24H", instrument=instrument,
    )
    assert before_cutoff["status"] == "UNAVAILABLE"
    assert before_cutoff["reason_code"] == "ARCHIVE_CUTOFF_AFTER_REQUEST"
    assert before_cutoff["metrics"] is None
    assert before_cutoff["source_scope_counts"] == {
        "IN_B2_TESTED_DATES": 0, "OUTSIDE_B2_TESTED_DATES": 0
    }
    assert first["source_count"] == 21
    assert first["lag_minutes_vs_request"] == 60
    assert first["lag_minutes_vs_native"] is None
    assert first["source_scope_counts"] == {
        "IN_B2_TESTED_DATES": 3_744, "OUTSIDE_B2_TESTED_DATES": 10_656
    }
    assert first["b2_per_bar_direct_match_count"] is None
    assert first["source_presence_counts"] == {}
    assert first["source_presence_unassessed_count"] == 14_400
    assert first["verification_status_counts"] == {"UNVERIFIED": 14_400}
    assert first["archive_integrity_counts"] == {"CHECKSUM_VERIFIED": 14_400}
    assert len(calls) == 1  # no new ZIP open/re-hash/reload on requests

    earlier_native_close = datetime.fromtimestamp(
        (c2.PINNED_CUTOFF_MS - 30 * 60_000 - 1) / 1000, tz=timezone.utc
    ).isoformat().replace("+00:00", "Z")
    second = cache.context(
        request_as_of_ms=as_of, native_last_closed_utc=earlier_native_close,
        horizon="72H", instrument=instrument,
    )
    assert second["status"] == "PARTIAL"
    assert second["reason_code"] == "INSUFFICIENT_MATURED_WINDOWS"
    assert second["lag_minutes_vs_native"] == -30
    assert second["metrics"]["historical_excursion"]["effective_non_overlapping_count"] == 16
    assert len(calls) == 1

    checksum_path.write_bytes(b"changed checksum file, invalidate")
    invalid = cache.context(
        request_as_of_ms=as_of, native_last_closed_utc=None,
        horizon="24H", instrument=instrument,
    )
    assert invalid["status"] == "INVALID_ARCHIVE"
    assert invalid["reason_code"] == "ARCHIVE_CHANGED"
    assert invalid["metrics"] is None
    assert invalid["archive_as_of_ms"] is None
    assert invalid["source_presence_counts"] == {}
    assert invalid["verification_status_counts"] == {}
    assert invalid["archive_integrity_counts"] == {}
    assert invalid["source_presence_unassessed_count"] == 0
    assert invalid["source_scope_counts"] == {
        "IN_B2_TESTED_DATES": 0, "OUTSIDE_B2_TESTED_DATES": 0
    }
    assert invalid["archive_integrity"] == "NOT_VERIFIED"
    # Invalidation is sticky even if file is later restored to its original metadata.
    assert len(calls) == 1


def test_c2_archive_missing_and_protected_root_do_not_touch_native(tmp_path):
    pit = tmp_path / "pit"
    pit.mkdir()
    cache = c2.PinnedHistoricalCache(tmp_path / "does-not-exist", pit)
    result = cache.context(
        request_as_of_ms=c2.PINNED_CUTOFF_MS + 1,
        native_last_closed_utc=None, horizon="24H",
        instrument=("binance_um", "usd_m_perpetual", "BTCUSDT"),
    )
    assert result["status"] == "UNAVAILABLE"
    assert result["metrics"] is None

    protected = c2.PinnedHistoricalCache(pit, pit)
    result = protected.context(
        request_as_of_ms=c2.PINNED_CUTOFF_MS + 1,
        native_last_closed_utc=None, horizon="24H",
        instrument=("binance_um", "usd_m_perpetual", "BTCUSDT"),
    )
    assert result["status"] == "INVALID_ARCHIVE"
    assert result["reason_code"] == "ARCHIVE_ROOT_PROTECTED"


def test_c2_baseline_p4_json_identical_when_disabled_and_additive_when_enabled(
    tmp_path, monkeypatch,
):
    def snapshot(req, *, evidence_root):
        assert evidence_root == tmp_path
        assert req.historical_replay_mode is False
        return build_shared_market_snapshot(req)
    monkeypatch.setattr(api, "load_shared_market_snapshot", snapshot)
    params = {
        "venue": "binance_um", "instrument_type": "usd_m_perpetual",
        "symbol": "BTCUSDT", "horizon": "24H",
    }
    at = "2026-12-23T18:02:00Z"
    baseline_raw = api._report(tmp_path, at, params, position=False)
    baseline = json.loads(baseline_raw)
    assert "historical_context" not in baseline
    cache = c2.PinnedHistoricalCache(tmp_path / "not-here", tmp_path)
    additive = json.loads(api._report(
        tmp_path, at, params, position=False, historical_cache=cache,
    ))
    context = additive.pop("historical_context")
    assert additive == baseline
    assert context["status"] == "UNAVAILABLE"
    assert context["metrics"] is None
    assert context["native_snapshot_as_of_ms"] == int(
        datetime(2026, 12, 23, 18, 2, tzinfo=timezone.utc).timestamp() * 1000
    )
    assert baseline["market_brief"]["snapshot_summary"]["reference_price"] is None
    assert baseline["market_brief"]["snapshot_summary"]["freshness_status"] == "MISSING"


def test_c2_wrong_instrument_or_horizon_never_substitutes_archive(tmp_path, monkeypatch):
    root = tmp_path / "archive"
    pit = tmp_path / "pit"
    root.mkdir()
    pit.mkdir()
    a = root / "x.zip"
    b = root / "x.zip.CHECKSUM"
    a.write_bytes(b"foo")
    b.write_bytes(b"bar")
    monkeypatch.setattr(c2, "_load_generation", lambda r: stub_generation(r, a, b))
    cache = c2.PinnedHistoricalCache(root, pit)
    for horizon, instrument in (
        ("4H", ("binance_um", "usd_m_perpetual", "BTCUSDT")),
        ("24H", ("binance_spot", "spot", "BTCUSDT")),
        ("72H", ("binance_um", "usd_m_perpetual", "ETHUSDT")),
    ):
        output = cache.context(
            request_as_of_ms=c2.PINNED_CUTOFF_MS + 60_000,
            native_last_closed_utc=None, horizon=horizon, instrument=instrument,
        )
        assert output["status"] == "UNAVAILABLE"
        assert output["reason_code"] == "UNSUPPORTED_HISTORICAL_INSTRUMENT_OR_HORIZON"
        assert output["metrics"] is None


def test_c2_symlink_protected_source_detection(tmp_path):
    root = tmp_path / "archive"
    root.mkdir()
    outer = tmp_path / "out"
    outer.write_bytes(b"outside")
    (root / "monthly").mkdir()
    linked = root / "monthly" / "BTCUSDT-5m-2026-11.zip"
    try:
        linked.symlink_to(outer)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink fixture not permitted by OS")
    with pytest.raises(ValueError, match="ARCHIVE_PATH_ESCAPE"):
        c2._bounded_sources(root)



def test_c2_p4_http_get_post_add_sibling_without_changing_native_baseline(
    tmp_path, monkeypatch,
):
    """Real loopback GET+POST paths, but deterministic synthetic archive/P2 fixture."""
    pit = tmp_path / "pit"
    root = tmp_path / "archive"
    pit.mkdir()
    root.mkdir()
    source = root / "fixture.zip"
    checksum = root / "fixture.zip.CHECKSUM"
    source.write_bytes(b"dummy ZIP, not actual Binance source")
    checksum.write_bytes(b"dummy checksum, not actual Binance receipt")

    monkeypatch.setattr(c2, "_load_generation", lambda r: stub_generation(r, source, checksum))
    def native_snapshot(req, *, evidence_root):
        assert evidence_root == pit
        assert req.historical_replay_mode is False
        return build_shared_market_snapshot(req)
    monkeypatch.setattr(api, "load_shared_market_snapshot", native_snapshot)
    fixed = datetime(2026, 12, 23, 18, 2, tzinfo=timezone.utc)
    server = api.LocalROHTTPServer(
        pit, port=0, clock_fn=lambda: fixed,
        historical_archive_root=root,
    )
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    port = server.server_address[1]
    headers = {"Host": f"127.0.0.1:{port}", "Origin": "http://127.0.0.1:5173"}
    try:
        def request(method: str, path: str, data=None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
            payload = json.dumps(data).encode() if data is not None else None
            hh = {**headers, **({"Content-Type": "application/json"} if payload is not None else {})}
            conn.request(method, path, body=payload, headers=hh)
            response = conn.getresponse()
            content = response.read()
            code = response.status
            conn.close()
            return code, json.loads(content)
        query = ("?venue=binance_um&instrument_type=usd_m_perpetual"
                 "&symbol=BTCUSDT&horizon=24H&max_age_seconds=900")
        code, get_result = request("GET", "/api/v1/market-risk" + query)
        assert code == 200
        assert get_result["market_brief"]["snapshot_summary"]["reference_price"] is None
        assert get_result["market_brief"]["snapshot_summary"]["freshness_status"] == "MISSING"
        assert get_result["historical_context"]["status"] == "AVAILABLE"
        assert get_result["historical_context"]["lag_minutes_vs_request"] == 3962
        assert get_result["historical_context"]["metrics"]["ewma"]["status"] == "BASELINE_ONLY"
        assert get_result["historical_context"]["metrics"]["ewma_input_sensitivity"][
            "unrounded_difference_percentage_points"
        ] == pytest.approx(-11.471336029168057)

        payload = {
            "venue": "binance_um", "instrument_type": "usd_m_perpetual",
            "symbol": "BTCUSDT", "horizon": "24H",
            "decision_origin": "HYPOTHETICAL_USER_PLAN",
            "position": {"side": "LONG", "entry_price": 60000, "quantity_base": 0.1},
        }
        code, post_result = request("POST", "/api/v1/position-review", payload)
        assert code == 200
        assert post_result["position_review"] is not None
        assert post_result["market_brief"] == get_result["market_brief"]
        assert post_result["historical_context"] == get_result["historical_context"]

        source.write_bytes(b"source changed after cache startup")
        code, invalidated = request("GET", "/api/v1/market-risk" + query)
        assert code == 200
        assert invalidated["historical_context"]["status"] == "INVALID_ARCHIVE"
        assert invalidated["historical_context"]["metrics"] is None
        assert invalidated["market_brief"] == get_result["market_brief"]
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
