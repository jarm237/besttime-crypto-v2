"""Focused PIT-safe daily Pure HAR-RV forward forecast tests (12 Phase 7 invariants)."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sqlite3

import pytest

from pit_collector.config import stamp
from pit_research import (
    BARS_PER_DAY,
    FEATURE_READY,
    ForwardForecastLedger,
    HISTORICAL_WARMUP_PROVENANCE,
    PROVENANCE_HISTORICAL_DEV,
    PureHARRVModel,
    STATUS_TARGET_COVERAGE_GAP,
    build_forecast_panel,
    build_frozen_har_rv_artifact,
    build_synthetic_5m_dataset,
    compute_har_features_for_cutoff,
    evaluate_mature_outcomes,
    find_absent_scheduled_slots,
    load_frozen_har_rv_artifact,
    qlike_loss,
    reconcile_missed_slots,
    run_daily_forecast_slot,
    run_outcome_maturation_job,
    save_schedule_meta,
    sync_historical_warmup_cache,
    validate_and_index_5m_klines,
)
from pit_research.dataset import FIVE_MIN_MS
from pit_research.targets import DAY_MS

BASE_DAY_MS = int(datetime(2026, 11, 1, tzinfo=timezone.utc).timestamp() * 1000)


def _synth_klines(n_days: int, *, start_day_ms: int = BASE_DAY_MS, drop_opens: set[int] | None = None) -> list[list]:
    drop = drop_opens or set()
    rows: list[list] = []
    px = 90_000.0
    for d in range(n_days):
        scale = 0.00075 + 0.00025 * math.sin(d * 0.31) + 0.00015 * ((d % 5) / 4.0)
        for j in range(BARS_PER_DAY):
            ot = start_day_ms + d * DAY_MS + j * FIVE_MIN_MS
            ct = ot + FIVE_MIN_MS - 1
            r = (1.1 * scale) if ((d + j) % 3 != 0) else (-1.2 * scale)
            o_px = px
            c_px = px * math.exp(r)
            px = c_px
            if ot in drop:
                continue
            rows.append([ot, f"{o_px:.4f}", f"{max(o_px,c_px)*1.0002:.4f}", f"{min(o_px,c_px)*0.9998:.4f}", f"{c_px:.4f}", "10.0", ct, "900000.0", 50, "5.0", "450000.0", "0"])
    return rows


def _make_frozen_pair(tmp_path: Path, klines: list[list]) -> tuple[Path, Path, PureHARRVModel, PureHARRVModel]:
    bars_tuples = [(int(r[0]), float(r[4]), int(r[6]) + 75_000) for r in klines]
    ds = build_synthetic_5m_dataset(bars_tuples, stream_id="um_kline_5m", origin="BACKFILLED")
    decs = [BASE_DAY_MS + d * DAY_MS + 5 * 60_000 for d in range(31, 46)]

    paths = {}
    models = {}
    for h in (1, 3):
        panel = build_forecast_panel(
            ds, stream_id="um_kline_5m", decision_times_ms=decs, horizon_days=h,
            source_dataset_id="syn_dev", source_provenance=PROVENANCE_HISTORICAL_DEV,
            native_only=False, enforce_causal_target_start=True,
        )
        ready = [r for r in panel if r.coverage_status == FEATURE_READY and r.target_value is not None]
        m = PureHARRVModel().fit(ready)
        art = build_frozen_har_rv_artifact(
            m,
            train_start_utc=stamp(ready[0].decision_at),
            train_end_utc=stamp(ready[-1].decision_at),
            source_manifest_sha256="a" * 64,
            source_dataset_id="syn_dev",
        )
        p = tmp_path / f"har_{h}d.json"
        p.write_text(json.dumps(art, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        paths[h] = p
        models[h] = m
    return paths[1], paths[3], models[1], models[3]


# 1 & 2. Exact N5/N6 feature parity & frozen artifact SHA-256/fingerprint integrity
def test_01_02_n5_n6_feature_parity_and_frozen_artifact_integrity(tmp_path: Path):
    klines = _synth_klines(50)
    p1, p3, m1, m3 = _make_frozen_pair(tmp_path, klines)

    # Round-trip artifact load verifies SHA-256 & model fingerprint
    lm1, art1 = load_frozen_har_rv_artifact(p1)
    lm3, art3 = load_frozen_har_rv_artifact(p3)
    assert lm1.model_fingerprint() == m1.model_fingerprint() == art1["model_fingerprint"]
    assert lm3.model_fingerprint() == m3.model_fingerprint() == art3["model_fingerprint"]
    assert art1["automatic_refit_enabled"] is False
    assert art1["source_provenance"] == PROVENANCE_HISTORICAL_DEV

    # Tampering with coefficient fails closed
    tampered = json.loads(p1.read_text(encoding="utf-8"))
    tampered["coefficients"]["rv_1d"] += 0.01
    bad_p = tmp_path / "tampered.json"
    bad_p.write_text(json.dumps(tampered), encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        load_frozen_har_rv_artifact(bad_p)

    # Exact feature parity against build_forecast_panel(..., enforce_causal_target_start=True)
    cutoff_ms = BASE_DAY_MS + 40 * DAY_MS  # 40 full days available
    dec_ms = cutoff_ms + 5 * 60_000
    bars_tuples = [(int(r[0]), float(r[4]), int(r[6]) + 75_000) for r in klines]
    ds = build_synthetic_5m_dataset(bars_tuples, stream_id="um_kline_5m", origin="BACKFILLED")
    ref_row = build_forecast_panel(
        ds, stream_id="um_kline_5m", decision_times_ms=[dec_ms], horizon_days=1,
        source_dataset_id="syn_dev", source_provenance=PROVENANCE_HISTORICAL_DEV,
        native_only=False, enforce_causal_target_start=True,
    )[0]

    by_open, _ = validate_and_index_5m_klines(
        klines, start_ms=BASE_DAY_MS, upper_bound_excl_ms=cutoff_ms,
        now_ms=cutoff_ms + 120_000, observed_at_ms=cutoff_ms + 120_000,
    )
    feats, st, _ = compute_har_features_for_cutoff(by_open, cutoff_ms)
    assert st == FEATURE_READY and feats is not None
    assert feats["rv_1d"] == pytest.approx(ref_row.features["rv_1d"], rel=1e-15)
    assert feats["rv_7d"] == pytest.approx(ref_row.features["rv_7d"], rel=1e-15)
    assert feats["rv_30d"] == pytest.approx(ref_row.features["rv_30d"], rel=1e-15)


# 4, 5 & 6. No future candle access, current open candle exclusion, and historical warmup provenance
def test_04_05_06_no_future_or_open_candles_and_warmup_provenance(tmp_path: Path):
    klines = _synth_klines(40)
    cutoff_ms = BASE_DAY_MS + 35 * DAY_MS  # 2026-12-06T00:00:00Z
    # Inject: (a) future bar opening at 00:00:00Z, (b) current in-progress bar with close_time >= now_ms
    future_bar = [cutoff_ms, "99000", "99500", "98500", "99100", "5", cutoff_ms + FIVE_MIN_MS - 1, "5", 1, "1", "1", "0"]
    in_progress_bar = [cutoff_ms - FIVE_MIN_MS, "91000", "91500", "90500", "91200", "5", cutoff_ms - 1, "5", 1, "1", "1", "0"]

    # Case A: future 00:00Z bar rejected post-retrieval even if API leaked it
    bars_clean, qa_clean = validate_and_index_5m_klines(
        klines + [future_bar], start_ms=BASE_DAY_MS, upper_bound_excl_ms=cutoff_ms,
        now_ms=cutoff_ms + 120_000, observed_at_ms=cutoff_ms + 120_000,
    )
    assert cutoff_ms not in bars_clean
    assert qa_clean["rejected_future_or_open_count"] >= 1
    assert all(r.capture_origin == "BACKFILLED" and not r.is_native for r in bars_clean.values())

    # Case B: if now_ms is BEFORE last bar closes -> current open candle is excluded!
    bars_open, qa_open = validate_and_index_5m_klines(
        [in_progress_bar], start_ms=cutoff_ms - FIVE_MIN_MS, upper_bound_excl_ms=cutoff_ms,
        now_ms=cutoff_ms - 5_000, observed_at_ms=cutoff_ms - 5_000,
    )
    assert len(bars_open) == 0
    assert qa_open["rejected_future_or_open_count"] == 1

    # Warmup cache preserves historical-backfill provenance (never NATIVE_PIT)
    by_day_idx = {int(r[0]): r for r in klines}

    def fake_fetcher(*, start_ms: int, upper_bound_excl_ms: int, **_kw):
        return [by_day_idx[t] for t in range(start_ms, upper_bound_excl_ms, FIVE_MIN_MS) if t in by_day_idx]

    _, w_meta = sync_historical_warmup_cache(
        tmp_path / "warmup", cutoff_utc_midnight_ms=cutoff_ms, warmup_days=34,
        now_ms=cutoff_ms + 120_000, fetcher=fake_fetcher, forbidden_roots=(),
    )
    assert w_meta["provenance"] == HISTORICAL_WARMUP_PROVENANCE
    assert "NATIVE_PIT" not in w_meta["provenance"] or "NOT_NATIVE_PIT" in w_meta["provenance"]
    assert w_meta["missing_bar_count"] == 0


# 3, 7, 8, 9, 10, 11 & 12. Full PIT schedule, late/missing fail-closed, immutability, idempotency & outcome parity
def test_03_07_12_schedule_fail_closed_immutability_idempotency_and_outcome_parity(tmp_path: Path):
    klines = _synth_klines(55)
    p1, p3, m1, m3 = _make_frozen_pair(tmp_path, klines)
    by_open_raw = {int(r[0]): r for r in klines}

    def make_fetcher(drop_set: set[int] | None = None):
        drops = drop_set or set()

        def _fetch(*, start_ms: int, upper_bound_excl_ms: int, **_kw):
            return [
                by_open_raw[t]
                for t in range(start_ms, upper_bound_excl_ms, FIVE_MIN_MS)
                if t in by_open_raw and t not in drops
            ]
        return _fetch

    ledger_path = tmp_path / "har_rv_forward.sqlite"
    with ForwardForecastLedger(ledger_path, forbidden_roots=()) as ledger:
        # 7. Valid forecast emitted strictly BEFORE target_start (00:02:15Z < 00:05:00Z)
        slot_day_ok = stamp(BASE_DAY_MS + 40 * DAY_MS)[:10]
        cutoff_ok = BASE_DAY_MS + 40 * DAY_MS
        res_ok = run_daily_forecast_slot(
            ledger=ledger, artifact_1d_path=p1, artifact_3d_path=p3,
            warmup_dir=tmp_path / "w_ok", slot_day_utc=slot_day_ok,
            now_fn=lambda: cutoff_ok + 135_000,  # 00:02:15Z
            fetcher=make_fetcher(), warmup_days=35,
        )
        assert res_ok["action"] == "EMITTED"
        rec_ok = res_ok["record"]
        assert rec_ok["run_status"] == "EMITTED"
        assert rec_ok["actual_emitted_at_utc"] < rec_ok["target_start_utc"]
        assert rec_ok["rv_hat_1d"] > 0.0 and rec_ok["rv_hat_3d"] > 0.0

        # 11. Restart idempotency: second run for same slot returns existing record without mutation
        res_dup = run_daily_forecast_slot(
            ledger=ledger, artifact_1d_path=p1, artifact_3d_path=p3,
            warmup_dir=tmp_path / "w_ok", slot_day_utc=slot_day_ok,
            now_fn=lambda: cutoff_ok + 180_000,
            fetcher=make_fetcher(), warmup_days=35,
        )
        assert res_dup["action"] == "IDEMPOTENT_EXISTING"
        assert res_dup["record"]["forecast_id"] == rec_ok["forecast_id"]

        # 8. Late job (>= 00:05:00Z) fails closed with MISSED (NO retrospective prediction!)
        slot_day_late = stamp(BASE_DAY_MS + 41 * DAY_MS)[:10]
        cutoff_late = BASE_DAY_MS + 41 * DAY_MS
        res_late = run_daily_forecast_slot(
            ledger=ledger, artifact_1d_path=p1, artifact_3d_path=p3,
            warmup_dir=tmp_path / "w_late", slot_day_utc=slot_day_late,
            now_fn=lambda: cutoff_late + 5 * 60_000,  # exact 00:05:00Z deadline
            fetcher=make_fetcher(), warmup_days=35,
        )
        assert res_late["action"] == "RECORDED_MISSED"
        assert res_late["record"]["run_status"] == "MISSED"
        assert res_late["record"]["rv_hat_1d"] is None and res_late["record"]["rv_hat_3d"] is None

        # 9. Missing bar in 30d window fails closed with SKIPPED_DATA_QUALITY (zero fill!)
        slot_day_gap = stamp(BASE_DAY_MS + 42 * DAY_MS)[:10]
        cutoff_gap = BASE_DAY_MS + 42 * DAY_MS
        missing_bar_open = cutoff_gap - 5 * DAY_MS + 100 * FIVE_MIN_MS
        res_gap = run_daily_forecast_slot(
            ledger=ledger, artifact_1d_path=p1, artifact_3d_path=p3,
            warmup_dir=tmp_path / "w_gap", slot_day_utc=slot_day_gap,
            now_fn=lambda: cutoff_gap + 120_000,
            fetcher=make_fetcher({missing_bar_open}), warmup_days=35,
        )
        assert res_gap["action"] == "RECORDED_SKIPPED_DATA_QUALITY"
        assert res_gap["record"]["run_status"] == "SKIPPED_DATA_QUALITY"
        assert res_gap["record"]["rv_hat_1d"] is None and res_gap["record"]["rv_hat_3d"] is None

        # 10. Append-only ledger immutability (UPDATE & DELETE blocked by SQLite triggers)
        with pytest.raises(sqlite3.IntegrityError, match="append-only forecast_ledger"):
            ledger.db.execute("UPDATE forecast_ledger SET rv_hat_1d = 0.5 WHERE forecast_id = ?", (rec_ok["forecast_id"],))
        with pytest.raises(sqlite3.IntegrityError, match="append-only forecast_ledger"):
            ledger.db.execute("DELETE FROM forecast_ledger WHERE forecast_id = ?", (rec_ok["forecast_id"],))

        # 12 & 3. Outcome maturity enforcement + exact 288/864 return target & QLIKE parity vs N5/N6
        # Before 1d target matures -> 0 outcomes appended
        early_out = evaluate_mature_outcomes(
            ledger=ledger, artifact_1d_path=p1, artifact_3d_path=p3,
            now_fn=lambda: cutoff_ok + DAY_MS,  # 5m before 1d target ends!
            fetcher=make_fetcher(),
        )
        assert early_out == []

        # After 3d target matures -> both 1d and 3d outcomes appended and match build_forecast_panel bit-for-bit!
        mature_out = evaluate_mature_outcomes(
            ledger=ledger, artifact_1d_path=p1, artifact_3d_path=p3,
            now_fn=lambda: cutoff_ok + 4 * DAY_MS,
            fetcher=make_fetcher(),
        )
        assert len(mature_out) == 2
        out_by_h = {r["horizon"]: r for r in mature_out}

        # Independent reference target from N5/N6 build_forecast_panel
        bars_tuples = [(int(r[0]), float(r[4]), int(r[6]) + 75_000) for r in klines]
        ds = build_synthetic_5m_dataset(bars_tuples, stream_id="um_kline_5m", origin="BACKFILLED")
        dec_ok = cutoff_ok + 5 * 60_000
        for h_days, h_key, mdl in ((1, "1d", m1), (3, "3d", m3)):
            ref = build_forecast_panel(
                ds, stream_id="um_kline_5m", decision_times_ms=[dec_ok], horizon_days=h_days,
                source_dataset_id="syn_dev", source_provenance=PROVENANCE_HISTORICAL_DEV,
                native_only=False, enforce_causal_target_start=True,
            )[0]
            assert out_by_h[h_key]["coverage_status"] == FEATURE_READY
            assert out_by_h[h_key]["realized_rv"] == pytest.approx(ref.target_value, rel=1e-14)
            expected_ql = qlike_loss(ref.target_value, rec_ok[f"rv_hat_{h_key}"], forecast_floor=mdl.forecast_floor)
            assert out_by_h[h_key]["qlike"] == pytest.approx(expected_ql, rel=1e-14)

        # Idempotent re-evaluation appends 0 duplicates & outcome triggers forbid UPDATE/DELETE
        assert evaluate_mature_outcomes(
            ledger=ledger, artifact_1d_path=p1, artifact_3d_path=p3,
            now_fn=lambda: cutoff_ok + 5 * DAY_MS, fetcher=make_fetcher(),
        ) == []
        with pytest.raises(sqlite3.IntegrityError, match="append-only forecast_outcomes"):
            ledger.db.execute("UPDATE forecast_outcomes SET qlike = 0.0")
        with pytest.raises(sqlite3.IntegrityError, match="append-only forecast_outcomes"):
            ledger.db.execute("DELETE FROM forecast_outcomes")

        # Status report aggregates counts and cumulative metrics accurately
        rep = ledger.status_report(
            artifact_1d=load_frozen_har_rv_artifact(p1)[1],
            artifact_3d=load_frozen_har_rv_artifact(p3)[1],
        )
        assert rep["scheduled_runs_recorded"] == 3
        assert rep["forecasts_emitted"] == 1
        assert rep["missed_runs"] == 1
        assert rep["skipped_data_quality_runs"] == 1
        assert rep["outcomes"]["1d"]["mature_valid_count"] == 1
        assert rep["outcomes"]["3d"]["mature_valid_count"] == 1
        assert rep["sqlite_integrity_check"] == "ok"


def test_12b_outcome_missing_bar_writes_nothing_to_append_only_outcome_table(tmp_path: Path):
    klines = _synth_klines(46)
    p1, p3, _, _ = _make_frozen_pair(tmp_path, klines)
    by_open_raw = {int(r[0]): r for r in klines}

    cutoff = BASE_DAY_MS + 40 * DAY_MS
    slot_day = stamp(cutoff)[:10]
    drop_future_bar = cutoff + 12 * 3_600_000  # missing bar inside 1d target window

    def fetch_missing_future(*, start_ms: int, upper_bound_excl_ms: int, **_kw):
        return [
            by_open_raw[t]
            for t in range(start_ms, upper_bound_excl_ms, FIVE_MIN_MS)
            if t in by_open_raw and t != drop_future_bar
        ]

    with ForwardForecastLedger(tmp_path / "gap_out.sqlite", forbidden_roots=()) as ledger:
        res = run_daily_forecast_slot(
            ledger=ledger, artifact_1d_path=p1, artifact_3d_path=p3,
            warmup_dir=tmp_path / "w", slot_day_utc=slot_day,
            now_fn=lambda: cutoff + 120_000, fetcher=fetch_missing_future, warmup_days=35,
        )
        assert res["action"] == "EMITTED"

        # Incomplete coverage must write ZERO rows to append-only forecast_outcomes
        diag: dict = {}
        outs = evaluate_mature_outcomes(
            ledger=ledger, artifact_1d_path=p1, artifact_3d_path=p3,
            now_fn=lambda: cutoff + 4 * DAY_MS, fetcher=fetch_missing_future,
            diagnostics=diag,
        )
        assert outs == []
        assert len(diag["skipped_incomplete"]) == 2
        assert ledger.db.execute("SELECT COUNT(*) FROM forecast_outcomes").fetchone()[0] == 0

        # Once full coverage becomes available, idempotent maturation succeeds cleanly!
        def fetch_full(*, start_ms: int, upper_bound_excl_ms: int, **_kw):
            return [by_open_raw[t] for t in range(start_ms, upper_bound_excl_ms, FIVE_MIN_MS) if t in by_open_raw]

        outs2 = evaluate_mature_outcomes(
            ledger=ledger, artifact_1d_path=p1, artifact_3d_path=p3,
            now_fn=lambda: cutoff + 4 * DAY_MS + 60_000, fetcher=fetch_full,
        )
        assert len(outs2) == 2
        assert all(o["coverage_status"] == FEATURE_READY and o["realized_rv"] > 0.0 for o in outs2)


def test_13_warmup_refreshes_stale_corrupt_cache_and_fails_closed_on_future_or_stale_bars(tmp_path: Path):
    klines = _synth_klines(42)
    p1, p3, _, _ = _make_frozen_pair(tmp_path, klines)
    by_open_raw = {int(r[0]): r for r in klines}

    cutoff = BASE_DAY_MS + 40 * DAY_MS
    slot_day = stamp(cutoff)[:10]
    w_dir = tmp_path / "warmup_refresh"
    days_dir = w_dir / "daily_um_kline_5m"
    days_dir.mkdir(parents=True, exist_ok=True)

    # Plant a corrupt cached day file that has 288 rows + valid SHA-256, but WRONG day timestamps (stale!)
    stale_day_label = stamp(cutoff - DAY_MS)[:10]
    wrong_day_rows = [by_open_raw[BASE_DAY_MS + j * FIVE_MIN_MS] for j in range(BARS_PER_DAY)]
    from pit_collector.config import canonical
    import hashlib
    (days_dir / f"BTCUSDT-5m-{stale_day_label}.json").write_text(
        json.dumps({
            "day_utc": stale_day_label,
            "payload_sha256": hashlib.sha256(canonical(wrong_day_rows)).hexdigest(),
            "klines": wrong_day_rows,
        }),
        encoding="utf-8",
    )

    fetched_windows: list[tuple[int, int]] = []

    def fetch_good(*, start_ms: int, upper_bound_excl_ms: int, **_kw):
        fetched_windows.append((start_ms, upper_bound_excl_ms))
        return [by_open_raw[t] for t in range(start_ms, upper_bound_excl_ms, FIVE_MIN_MS) if t in by_open_raw]

    bars, meta = sync_historical_warmup_cache(
        w_dir, cutoff_utc_midnight_ms=cutoff, warmup_days=34,
        now_ms=cutoff + 120_000, fetcher=fetch_good, forbidden_roots=(),
    )
    assert meta["invalidated_cached_days"] == 1
    assert meta["is_fresh_through_cutoff"] is True
    assert meta["latest_bar_open_utc"] == stamp(cutoff - FIVE_MIN_MS)
    assert (cutoff - DAY_MS, cutoff) in fetched_windows

    # Fail closed on leaked future bar (>= 00:00Z) in run_daily_forecast_slot
    future_bar = [cutoff, "99000", "99500", "98500", "99100", "5", cutoff + FIVE_MIN_MS - 1, "5", 1, "1", "1", "0"]

    def fetch_with_future(*, start_ms: int, upper_bound_excl_ms: int, **_kw):
        rows = [by_open_raw[t] for t in range(start_ms, upper_bound_excl_ms, FIVE_MIN_MS) if t in by_open_raw]
        if upper_bound_excl_ms == cutoff:
            rows.append(future_bar)
        return rows

    with ForwardForecastLedger(tmp_path / "dq_future.sqlite", forbidden_roots=()) as ledger:
        res_f = run_daily_forecast_slot(
            ledger=ledger, artifact_1d_path=p1, artifact_3d_path=p3,
            warmup_dir=tmp_path / "w_fut", slot_day_utc=slot_day,
            now_fn=lambda: cutoff + 120_000, fetcher=fetch_with_future, warmup_days=34,
        )
        assert res_f["action"] == "RECORDED_SKIPPED_DATA_QUALITY"
        assert res_f["record"]["rv_hat_1d"] is None and res_f["record"]["rv_hat_3d"] is None
        assert json.loads(res_f["record"]["detail_json"])["dq_rejection_reason"] == "rejected_future_or_open_bars_detected"

    # Fail closed on stale feed missing the final 23:55Z..00:00Z candle
    def fetch_stale(*, start_ms: int, upper_bound_excl_ms: int, **_kw):
        return [
            by_open_raw[t]
            for t in range(start_ms, upper_bound_excl_ms, FIVE_MIN_MS)
            if t in by_open_raw and t != (cutoff - FIVE_MIN_MS)
        ]

    with ForwardForecastLedger(tmp_path / "dq_stale.sqlite", forbidden_roots=()) as ledger:
        res_s = run_daily_forecast_slot(
            ledger=ledger, artifact_1d_path=p1, artifact_3d_path=p3,
            warmup_dir=tmp_path / "w_stale", slot_day_utc=slot_day,
            now_fn=lambda: cutoff + 120_000, fetcher=fetch_stale, warmup_days=34,
        )
        assert res_s["action"] == "RECORDED_SKIPPED_DATA_QUALITY"
        assert res_s["record"]["rv_hat_1d"] is None and res_s["record"]["rv_hat_3d"] is None
        assert json.loads(res_s["record"]["detail_json"])["dq_rejection_reason"] == "stale_bars_missing_cutoff_closing_candle"


def test_14_commit_time_deadline_enforced_inside_sqlite_transaction(tmp_path: Path):
    klines = _synth_klines(42)
    p1, p3, _, _ = _make_frozen_pair(tmp_path, klines)
    by_open_raw = {int(r[0]): r for r in klines}

    cutoff = BASE_DAY_MS + 40 * DAY_MS
    slot_day = stamp(cutoff)[:10]

    def fetch_good(*, start_ms: int, upper_bound_excl_ms: int, **_kw):
        return [by_open_raw[t] for t in range(start_ms, upper_bound_excl_ms, FIVE_MIN_MS) if t in by_open_raw]

    # Clock is 00:02:10Z during start/fetch/inference, then ticks to 00:05:00.000Z AT SQLite commit!
    calls = {"n": 0}

    def ticking_clock() -> int:
        calls["n"] += 1
        # First 3 calls: start guard, retry loop start, post-fetch emit_now check -> all before deadline
        if calls["n"] <= 3:
            return cutoff + 130_000  # 00:02:10Z
        # 4th call (INSIDE SQLite BEGIN IMMEDIATE commit): crosses 00:05:00.000Z!
        return cutoff + 5 * 60_000

    with ForwardForecastLedger(tmp_path / "commit_deadline.sqlite", forbidden_roots=()) as ledger:
        res = run_daily_forecast_slot(
            ledger=ledger, artifact_1d_path=p1, artifact_3d_path=p3,
            warmup_dir=tmp_path / "w_tick", slot_day_utc=slot_day,
            now_fn=ticking_clock, fetcher=fetch_good, warmup_days=34,
        )
        assert res["action"] == "RECORDED_MISSED"
        rec = res["record"]
        assert rec["run_status"] == "MISSED"
        assert rec["rv_hat_1d"] is None and rec["rv_hat_3d"] is None
        assert json.loads(rec["detail_json"])["reason"] == "missed_deadline_at_sqlite_commit"
        assert calls["n"] == 4


def test_15_absent_scheduled_run_reported_and_reconciled_as_missed_without_backfill(tmp_path: Path):
    klines = _synth_klines(46)
    p1, p3, _, _ = _make_frozen_pair(tmp_path, klines)
    by_open_raw = {int(r[0]): r for r in klines}

    active_day_ms = BASE_DAY_MS + 40 * DAY_MS
    active_day_str = stamp(active_day_ms)[:10]
    day2_ms = active_day_ms + DAY_MS
    day2_str = stamp(day2_ms)[:10]

    save_schedule_meta(tmp_path, active_from_date_utc=active_day_str, now_ms=active_day_ms - 60_000, forbidden_roots=())

    def fetch_good(*, start_ms: int, upper_bound_excl_ms: int, **_kw):
        return [by_open_raw[t] for t in range(start_ms, upper_bound_excl_ms, FIVE_MIN_MS) if t in by_open_raw]

    with ForwardForecastLedger(tmp_path / "absent.sqlite", forbidden_roots=()) as ledger:
        # Before first slot deadline -> 0 missed
        rep_before = ledger.status_report(active_from_date_utc=active_day_str, now_ms=active_day_ms + 60_000)
        assert rep_before["missed_runs"] == 0
        assert rep_before["absent_unrecorded_missed_runs"] == 0

        # Machine was OFF on day 1 (zero processes executed!). At day 1 00:15Z, status reports MISSED!
        now_day1_after = active_day_ms + 15 * 60_000
        rep_absent = ledger.status_report(active_from_date_utc=active_day_str, now_ms=now_day1_after)
        assert rep_absent["scheduled_runs_recorded"] == 0
        assert rep_absent["recorded_missed_runs"] == 0
        assert rep_absent["absent_unrecorded_missed_runs"] == 1
        assert rep_absent["missed_runs"] == 1
        assert rep_absent["absent_unrecorded_missed_slots"] == [stamp(active_day_ms + 2 * 60_000)]

        # Maturation/reconciliation job records day 1 as immutable MISSED (never backfills rv_hat!)
        job_res = run_outcome_maturation_job(
            ledger=ledger,
            artifact_1d_path=p1,
            artifact_3d_path=p3,
            active_from_date_utc=active_day_str,
            now_fn=lambda: now_day1_after,
            fetcher=fetch_good,
        )
        assert job_res["reconciled_missed_count"] == 1
        assert job_res["sqlite_integrity_check"] == "ok"

        row_d1 = ledger.get_slot(stamp(active_day_ms + 2 * 60_000))
        assert row_d1 is not None
        assert row_d1["run_status"] == "MISSED"
        assert row_d1["rv_hat_1d"] is None and row_d1["rv_hat_3d"] is None

        # Second reconciliation is strictly idempotent
        assert reconcile_missed_slots(
            ledger=ledger,
            active_from_date_utc=active_day_str,
            artifact_1d_path=p1,
            artifact_3d_path=p3,
            now_fn=lambda: now_day1_after + 60_000,
        ) == []

        # Status now shows recorded_missed=1, absent_unrecorded=0, total missed=1
        rep_after = ledger.status_report(active_from_date_utc=active_day_str, now_ms=now_day1_after + 60_000)
        assert rep_after["recorded_missed_runs"] == 1
        assert rep_after["absent_unrecorded_missed_runs"] == 0
        assert rep_after["missed_runs"] == 1

        # Next day (day 2) runs normally before 00:05Z and emits cleanly
        res_d2 = run_daily_forecast_slot(
            ledger=ledger, artifact_1d_path=p1, artifact_3d_path=p3,
            warmup_dir=tmp_path / "w_d2", slot_day_utc=day2_str,
            now_fn=lambda: day2_ms + 130_000, fetcher=fetch_good, warmup_days=34,
        )
        assert res_d2["action"] == "EMITTED"
