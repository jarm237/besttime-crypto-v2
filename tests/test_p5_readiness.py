"""P5-A offline readiness diagnostics (no network, evidence or HAR-RV writes)."""
from dataclasses import replace
from datetime import datetime, timezone

import pytest

from pit_research.p2_contracts import MarketRiskBriefRequest
from pit_research.p2_engine import build_shared_market_snapshot
from pit_research.p5_readiness import inspect_history_coverage
from pit_research.risk_contract import InstrumentIdentity, format_utc_ms
from pit_research.risk_geometry import BarSeries, OhlcBar

BTC = InstrumentIdentity("binance_um", "usd_m_perpetual", "BTCUSDT")
AT = datetime(2026, 12, 21, 11, 22, 0, tzinfo=timezone.utc)
STEP = 300_000


def snapshot_at(
    offsets: tuple[int, ...], *,
    data_provenance: str = "NATIVE_PIT_OBSERVED",
    as_of: datetime = AT,
):
    """One P2 construction of an immutable exact-symbol snapshot."""
    request = MarketRiskBriefRequest(
        instrument=BTC, horizon="24H",
        as_of_utc=format_utc_ms(int(as_of.timestamp() * 1000)),
        max_data_age_seconds=900, historical_replay_mode=False,
    )
    start = int(datetime(2026, 12, 21, 10, 30, tzinfo=timezone.utc).timestamp() * 1000)
    bars = tuple(
        OhlcBar(
            open_time_ms=start + n * STEP,
            close_time_ms=start + (n + 1) * STEP - 1,
            open=45100.0, high=45200.0, low=45000.0, close=45101.1,
        )
        for n in offsets
    )
    if not bars:
        return build_shared_market_snapshot(request)
    series = BarSeries(
        instrument=BTC, bar_interval_ms=STEP, bars=bars,
        source_identity="fixture/native+historical" if "ARCHIVE" in data_provenance else "fixture/native",
        data_provenance=data_provenance,
        observed_at_utc=format_utc_ms(bars[-1].close_time_ms + 1),
        bar_available_at_ms=tuple(b.close_time_ms + 1 for b in bars),
    )
    return build_shared_market_snapshot(request, bar_series=series)


def test_p5_a1_empty_is_not_fabricated():
    result = inspect_history_coverage(snapshot_at(()))
    assert result["closed_bars_loaded"] == 0
    assert result["freshness_status"] == "MISSING"
    assert result["native_price_source_claim"] == "NOT_AVAILABLE"
    assert result["coverage_ratio_within_observed_span"] == 0
    assert result["historical_stats_authority"] == "P2_BLOCK_STATUSES_ONLY"


def test_p5_a1_contiguous_bars():
    result = inspect_history_coverage(snapshot_at((5, 6, 7, 8, 9)))
    assert result["closed_bars_loaded"] == 5
    assert result["expected_bars_within_observed_span"] == 5
    assert result["trailing_contiguous_bars"] == 5
    assert result["missing_bars_within_observed_span"] == 0
    assert result["coverage_ratio_within_observed_span"] == 1.0
    assert result["gap_ranges_sample"] == []
    assert result["freshness_status"] == "FRESH"


def test_p5_a1_internal_missing_bars_and_bounded_ranges():
    result = inspect_history_coverage(snapshot_at((0, 1, 4, 5, 9)), max_gap_ranges=1)
    assert result["missing_bars_within_observed_span"] == 5  # 2 + 3 gaps
    assert result["gap_range_count"] == 2
    assert len(result["gap_ranges_sample"]) == 1
    assert result["gap_ranges_truncated"] is True
    assert result["trailing_contiguous_bars"] == 1
    assert result["coverage_ratio_within_observed_span"] == round(5 / 10, 6)


def test_p5_a1_stale_never_claims_fresh_native_price():
    old = snapshot_at((0, 1, 2), as_of=datetime(2026, 12, 21, 14, 0, 1, tzinfo=timezone.utc))
    assert old.reference_price is None
    result = inspect_history_coverage(old)
    assert result["freshness_status"] == "STALE"
    assert result["native_price_source_claim"] == "NOT_AVAILABLE"
    assert result["trailing_contiguous_bars"] == 3


def test_p5_a2_mixed_data_requires_per_bar_lineage():
    result = inspect_history_coverage(snapshot_at(
        (0, 1, 2), data_provenance="NATIVE_PIT_WITH_HISTORICAL_NON_NATIVE_PIT_ARCHIVE",
    ))
    assert result["per_bar_archive_vs_native_origin"] == "UNKNOWN_UNVERIFIED_MIXED_PER_BAR"
    assert result["per_bar_source_receipts_available"] is False
    assert result["native_price_source_claim"] == "MIXED_SOURCE_NOT_INDEPENDENTLY_ATTESTED"
    assert result["pit_first_seen_claim_for_archive"] == "NOT_ESTABLISHED"
    assert result["forecast_status"] == "NOT_AUTHORIZED"
    assert result["live_trading"] == "DISABLED"


@pytest.mark.parametrize("limit", [-1, 101, 1.5, True])
def test_p5_a1_reject_invalid_output_bounds(limit):
    with pytest.raises(ValueError):
        inspect_history_coverage(snapshot_at((0, 1)), max_gap_ranges=limit)


def test_p5_a1_offgrid_and_bad_causal_availability_fail_closed():
    snap = snapshot_at((0, 1))
    assert len(snap.bars) == 2
    corrupt = replace(snap, bar_availability_utc=(
        snap.bar_availability_utc[0], "2026-12-22T00:00:00Z",
    ))
    with pytest.raises(ValueError, match="after as_of"):
        inspect_history_coverage(corrupt)
    bad_bar = replace(snap.bars[1], open_time_ms=snap.bars[1].open_time_ms + 1)
    malformed = replace(snap, bars=(snap.bars[0], bad_bar))
    with pytest.raises(ValueError, match="off-grid"):
        inspect_history_coverage(malformed)


def test_p5_a1_operator_cli_is_read_only_and_no_historical_replay(tmp_path, monkeypatch, capsys):
    import json

    from pit_research import p5_readiness_cli as cli

    db = tmp_path / "manifest.db"
    db.write_bytes(b"untouched-fixture")
    recorded = {}

    def fake_loader(req, *, evidence_root):
        recorded["historical_replay_mode"] = req.historical_replay_mode
        recorded["lookback_days"] = req.lookback_days
        recorded["instrument"] = req.instrument.canonical_key
        recorded["evidence_root"] = evidence_root
        return snapshot_at(
            (5, 6, 7, 8, 9),
            as_of=datetime.fromisoformat(req.as_of_utc.replace("Z", "+00:00")),
        )

    monkeypatch.setattr(cli, "load_shared_market_snapshot", fake_loader)
    assert cli.main(["--pit-root", str(tmp_path), "--horizon", "24H"]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["schema_version"] == "besttime-p5-history-coverage-diagnostic-v1"
    assert output["closed_bars_loaded"] == 5
    assert output["live_trading"] == "DISABLED"
    # The P2 statuses are authoritative, derived from the same immutable snapshot.
    assert output["p2_actual_block_statuses"]["realized_volatility"] == "INSUFFICIENT_DATA"
    assert output["rv_contiguity_diagnostic"]["required_bars"] == 289
    assert recorded == {
        "historical_replay_mode": False,
        "lookback_days": 35,
        "instrument": "binance_um/usd_m_perpetual/BTCUSDT",
        "evidence_root": tmp_path.resolve(),
    }
    assert db.read_bytes() == b"untouched-fixture"


def test_p5_a1_operator_cli_requires_manifest(tmp_path):
    from pit_research import p5_readiness_cli as cli

    with pytest.raises(SystemExit):
        cli.main(["--pit-root", str(tmp_path)])


def test_p5_a1_recent_gap_prevents_rv_even_when_total_bars_exceed_289():
    # 295 genuine closed bars, but a three-bar gap near the tail.
    snap = snapshot_at(
        tuple(range(292)) + tuple(range(295, 298)),
        as_of=datetime(2026, 12, 22, 11, 22, tzinfo=timezone.utc),
    )
    result = inspect_history_coverage(snap, horizon="24H")
    rv = result["rv_contiguity_diagnostic"]
    assert result["closed_bars_loaded"] == 295
    assert result["trailing_contiguous_bars"] == 3
    assert result["last_contiguous_run"]["bar_count"] == 3
    assert rv["required_bars"] == 289
    assert rv["structural_precondition_met"] is False
    assert rv["missing_trailing_bars_to_threshold"] == 286
    assert "RECENT_INTERNAL_GAP_BREAKS_TRAILING_WINDOW" in rv["insufficient_reasons"]
    assert "TOTAL_BARS_BELOW_HORIZON_MINIMUM" not in rv["insufficient_reasons"]


def test_p5_a1_contiguous_history_reports_rv_24h_precondition_without_claiming_p2_valid():
    snap = snapshot_at(
        tuple(range(10, 299)),
        as_of=datetime(2026, 12, 22, 11, 25, tzinfo=timezone.utc),
    )
    report = inspect_history_coverage(snap)
    assert report["last_contiguous_run"]["bar_count"] == 289
    assert report["rv_contiguity_diagnostic"]["required_bars"] == 289
    assert report["rv_contiguity_diagnostic"]["structural_precondition_met"] is True
    assert report["historical_stats_authority"] == "P2_BLOCK_STATUSES_ONLY"


def test_p5_a1_ewma_warmup_8641_bars_and_instrument_authorization():
    report = inspect_history_coverage(snapshot_at((5, 6, 7, 8, 9)))
    ewma = report["ewma_warmup_diagnostic"]
    assert ewma["authorized_instrument_and_horizon"] is True
    assert ewma["required_bars"] == 8641
    assert ewma["total_bars_below_threshold"] == 8636
    assert ewma["trailing_bars_below_threshold"] == 8636
    assert ewma["structural_precondition_met"] is False
    not_authorized = inspect_history_coverage(snapshot_at((5, 6)), horizon="4H")
    assert not_authorized["rv_contiguity_diagnostic"]["required_bars"] == 49
    assert not_authorized["ewma_warmup_diagnostic"]["required_bars"] is None


def test_p5_a2_unknown_archive_origin_never_attests_native_bars():
    report = inspect_history_coverage(snapshot_at(
        (5, 6, 7), data_provenance="HISTORICAL_NON_NATIVE_PIT_ARCHIVE",
    ))
    assert report["native_price_source_claim"] == "NOT_AVAILABLE"
    assert report["per_bar_archive_vs_native_origin"] == "UNKNOWN_UNVERIFIED"
    assert report["pit_first_seen_claim_for_archive"] == "NOT_ESTABLISHED"


def test_p5_a1_reject_unknown_horizon():
    with pytest.raises(ValueError, match="horizon"):
        inspect_history_coverage(snapshot_at((5, 6)), horizon="1D")


def test_p5_a1_rejects_preclose_availability_even_if_snapshot_was_constructed():
    original = snapshot_at((5, 6))
    invalid = replace(original, bar_availability_utc=(
        "2026-12-21T10:59:59.998Z", original.bar_availability_utc[1],
    ))
    with pytest.raises(ValueError, match="before its close time"):
        inspect_history_coverage(invalid)
