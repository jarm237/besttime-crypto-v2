"""P5-C1-B retrospective archive-only descriptive metrics (offline, read-only).

Only accept history assembled from the P5-B checksum-first period loader.
Do not feed reconstructed history into Native-PIT, HAR-RV, P4 or trading.
This adapter deliberately does not infer native overlap or first-seen evidence.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .archive_verified import (
    BAR_MS, VerifiedMonthlyKlines, audit_verified_period_sequence,
    load_verified_daily_klines, load_verified_monthly_klines,
)
from .risk_contract import Horizon, InstrumentIdentity
from .risk_geometry import (
    EWMA_LAMBDA_4H, OhlcBar, compute_ewma_reference,
    compute_excursion_distribution, compute_realized_volatility,
)

EXACT_INSTRUMENT = InstrumentIdentity("binance_um", "usd_m_perpetual", "BTCUSDT")
EWMA_30D_BARS = 8_641
BAR_DAY = 288
MIN_EXCURSION_NONOVERLAP = 20


def _as_ohlc_bars(periods: tuple[VerifiedMonthlyKlines, ...]) -> tuple[OhlcBar, ...]:
    return tuple(
        OhlcBar(
            open_time_ms=b.open_time_ms, close_time_ms=b.close_time_ms,
            open=b.open, high=b.high, low=b.low, close=b.close,
        )
        for period in periods for b in period.bars
    )


def _trailing_contiguous_count(bars: tuple[OhlcBar, ...]) -> int:
    if not bars:
        return 0
    n = 1
    for i in range(len(bars) - 1, 0, -1):
        if bars[i].open_time_ms - bars[i - 1].open_time_ms != BAR_MS:
            break
        n += 1
    return n


def calculate_archive_only_statistics(
    periods: tuple[VerifiedMonthlyKlines, ...], *,
    archive_cutoff_ms: int, horizon: Horizon,
) -> dict[str, Any]:
    """Compute distinct archive-only P2 descriptors with hard 30D EWMA gate.

    This function expects B1-produced periods. The offline source loader below
    verifies ZIP bytes against named .CHECKSUM before making these period values.
    Neither this function nor the resulting status authenticates online PIT.
    """
    if type(archive_cutoff_ms) is not int or archive_cutoff_ms % BAR_MS:
        raise ValueError("Archive cutoff must align with an exclusive UTC 5m boundary")
    if not isinstance(horizon, Horizon) or horizon not in {Horizon.H24, Horizon.H72}:
        raise ValueError("Only BTCUSDT USD-M 24H/72H retrospective context is authorized")
    audit = audit_verified_period_sequence(periods, as_of_ms=archive_cutoff_ms)
    if (audit.venue, audit.instrument_type, audit.symbol, audit.interval) != (
        "binance_um", "usd_m_perpetual", "BTCUSDT", "5m"
    ):
        raise ValueError("Historical source must be exact USD-M BTCUSDT trade 5m")
    bars = _as_ohlc_bars(periods)
    if not bars:
        raise ValueError("No historical archive bars")

    latest_end_exclusive = bars[-1].close_time_ms + 1
    # Unlike archive publication time, this is the timestamp of the last
    # *historical closed candle*. Label it, never call it current price.
    trailing = _trailing_contiguous_count(bars)
    in_expected_tail = latest_end_exclusive == archive_cutoff_ms
    ewma_eligible = in_expected_tail and trailing >= EWMA_30D_BARS
    observed_30d = min(
        EWMA_30D_BARS,
        sum(
            1 for b in bars
            if archive_cutoff_ms - EWMA_30D_BARS * BAR_MS <= b.open_time_ms < archive_cutoff_ms
        ),
    )

    rv = compute_realized_volatility(
        bars, BAR_MS, horizon, coverage_label="archive_checksum_verified_retrospective_only",
    )
    excursion = compute_excursion_distribution(
        bars, BAR_MS, horizon, archive_cutoff_ms,
        publication_lag_ms=0,
        data_provenance="ARCHIVE_CHECKSUM_VERIFIED_RETROSPECTIVE_NOT_ONLINE_PIT",
        min_observations=MIN_EXCURSION_NONOVERLAP,
    )
    if ewma_eligible:
        ewma = compute_ewma_reference(EXACT_INSTRUMENT, horizon, bars, BAR_MS)
        short_30d_ewma = compute_ewma_reference(
            EXACT_INSTRUMENT, horizon, bars[-EWMA_30D_BARS:], BAR_MS,
        )
        if (ewma.get("status") != "BASELINE_ONLY"
            or short_30d_ewma.get("status") != "BASELINE_ONLY"):
            raise ValueError("P2 EWMA status changed; historical adapter must be reviewed")
    else:
        short_30d_ewma = None
        ewma = {
            "status": "INSUFFICIENT_DATA",
            "reason_code": (
                "ARCHIVE_TAIL_BEHIND_REQUESTED_CUTOFF"
                if not in_expected_tail else "INSUFFICIENT_CONTIGUOUS_BARS"
            ),
            "required_contiguous_bars": EWMA_30D_BARS,
            "observed_window_bars": observed_30d,
            "trailing_contiguous_bars": trailing if in_expected_tail else 0,
        }

    # Historical provenance is archive-only as a *data-input* property.
    # A B2 overlap receipt is NOT loaded here: do not assign per-bar Native-PIT
    # presence, exact overlap status or first-seen timestamps from calendar dates.
    # P2 starts at the earliest complete 4H RV block in the provided
    # trailing segment. The extra *loaded* bars before 30D are not all used
    # when that extra history is not a whole multiple of 48 5m steps.
    pre_window_loaded = max(0, len(bars) - EWMA_30D_BARS)
    if ewma_eligible:
        n_4h_blocks = (trailing - 1) // 48
        ewma_used_bars = n_4h_blocks * 48 + 1
        seed_open = bars[-ewma_used_bars].open_time_ms
        effective_warmup_bars = max(0, ewma_used_bars - EWMA_30D_BARS)
    else:
        n_4h_blocks, seed_open, ewma_used_bars, effective_warmup_bars = 0, None, 0, 0

    seed_sensitivity = None
    if ewma_eligible and short_30d_ewma is not None:
        full_pct = ewma["ewma_annualized_vol_pct_reference"]["value"]
        short_pct = short_30d_ewma["ewma_annualized_vol_pct_reference"]["value"]
        if not isinstance(full_pct, (int, float)) or not isinstance(short_pct, (int, float)):
            raise ValueError("P2 EWMA annualized-vol reference is not numeric")
        extra_blocks = n_4h_blocks - 180
        seed_sensitivity = {
            "comparison": "P2_IDENTICAL_FORMULA_50D_VS_EXACT_30D_INPUT",
            "full_input_bars": len(bars),
            "short_input_bars": EWMA_30D_BARS,
            "extra_complete_4h_blocks": extra_blocks,
            "lambda_4h": EWMA_LAMBDA_4H,
            "lambda_extra_block_retention": EWMA_LAMBDA_4H ** extra_blocks,
            "full_input_ann_vol_pct": full_pct,
            "short_input_ann_vol_pct": short_pct,
            "difference_percentage_points": full_pct - short_pct,
            "relative_difference_pct": (
                None if short_pct == 0 else (full_pct - short_pct) * 100.0 / abs(short_pct)
            ),
            "full_input_seed_anchor_open_ms": seed_open,
            "short_input_seed_anchor_open_ms": bars[-EWMA_30D_BARS].open_time_ms,
            "status": "DESCRIPTIVE_SEED_SENSITIVITY_NOT_CALIBRATED",
        }

    period_diagnostics = tuple({
        "period": (f"{p.year:04d}-{p.month:02d}" if p.day is None
                   else f"{p.year:04d}-{p.month:02d}-{p.day:02d}"),
        "period_type": "monthly" if p.day is None else "daily",
        "zip_sha256": p.zip_sha256,
        "timestamp_unit": p.timestamp_unit,
        "header_present": p.header_present,
        "bar_count": len(p.bars),
        "expected_bar_count": p.expected_bar_count,
        "missing_bar_count": p.missing_bar_count,
        "duplicate_exact_count": p.duplicate_exact_count,
        "zero_volume_bar_count": sum(b.volume == 0 for b in p.bars),
        "zero_trade_bar_count": sum(b.trade_count == 0 for b in p.bars),
        "first_open_ms": p.bars[0].open_time_ms if p.bars else None,
        "last_open_ms": p.bars[-1].open_time_ms if p.bars else None,
        "last_close_ms": p.bars[-1].close_time_ms if p.bars else None,
    } for p in periods)

    return {
        "schema_version": "besttime-p5-c1b-archive-statistics-v1",
        "assessment_kind": "RETROSPECTIVE_DESCRIPTIVE_NOT_PIT",
        "mode": "ARCHIVE_HISTORICAL_CONTEXT_ONLY",
        "instrument": {
            "venue": "binance_um",
            "instrument_type": "usd_m_perpetual",
            "symbol": "BTCUSDT",
            "interval": "5m",
            "feed": "TRADE_PRICE_KLINES",
        },
        "horizon": horizon.value,
        "requested_archive_cutoff_ms": archive_cutoff_ms,
        "archive_as_of_ms": latest_end_exclusive,
        "archive_first_open_ms": bars[0].open_time_ms,
        "archive_last_closed_open_ms": bars[-1].open_time_ms,
        "archive_last_closed_close_ms": bars[-1].close_time_ms,
        "archive_input_bar_count": len(bars),
        "metric_window_bar_count": observed_30d,
        "metric_window_required_bars": EWMA_30D_BARS,
        "metric_window_start_ms": archive_cutoff_ms - EWMA_30D_BARS * BAR_MS,
        "metric_window_end_ms": archive_cutoff_ms - 1,
        "metric_window_missing_bars": EWMA_30D_BARS - observed_30d,
        "trailing_contiguous_bars": trailing,
        "pre_window_loaded_bar_count": pre_window_loaded,
        "warmup_bar_count": effective_warmup_bars,
        "ewma_effective_used_bar_count": ewma_used_bars,
        "ewma_seed_policy": "P2_EARLIEST_COMPLETE_4H_RV_BLOCK_IN_CONTIGUOUS_TAIL",
        "ewma_actual_contiguous_4h_blocks": n_4h_blocks,
        "ewma_seed_anchor_open_ms": seed_open,
        "ewma_input_sensitivity": seed_sensitivity,
        "source_periods": audit.source_periods,
        "source_zip_sha256": audit.zip_sha256,
        "source_period_diagnostics": period_diagnostics,
        "source_archive_gap_count": audit.missing_bars_within_observed_span,
        "source_boundary_missing_bars": audit.missing_bars_across_file_boundaries,
        "source_input_provenance": "ARCHIVE_CHECKSUM_VERIFIED_RECONSTRUCTED",
        "provenance_rollup": "ARCHIVE_CHECKSUM_ONLY_DIRECT_NATIVE_OVERLAP_UNASSESSED",
        "archive_input_provenance_counts": {"CHECKSUM_VERIFIED_RECONSTRUCTED": len(bars)},
        "source_presence_audit_status": "NOT_EVALUATED_NO_NATIVE_RECEIPT_INPUT",
        "direct_overlap_match_count": None,
        "native_bar_count": None,
        "native_first_seen_claim_for_archive": "NOT_ESTABLISHED",
        "rv": rv,
        "ewma": ewma,
        "historical_excursion": excursion,
        "no_native_pit_mutation": True,
        "p2_p4_integration": "NOT_AUTHORIZED",
        "har_rv_outcomes_access": "NONE",
        "live_trading": "DISABLED",
    }


def load_historical_archive_periods(
    root: Path, *, monthly_year: int, monthly_month: int,
    daily_start: tuple[int, int, int], daily_end: tuple[int, int, int],
    archive_cutoff_ms: int,
) -> tuple[VerifiedMonthlyKlines, ...]:
    """Explicit local monthly→daily source plan, no network or writer.

    All ZIPs are read with the strict B1 checksum-first parser. Reject any
    missing period/file, never interpolate, silently skip or backfill gaps.
    """
    if type(archive_cutoff_ms) is not int or archive_cutoff_ms % BAR_MS:
        raise ValueError("Archive cutoff must be a 5m UTC boundary")
    root = Path(root).expanduser().resolve(strict=True)

    def _contained_source(path: Path) -> Path:
        resolved = path.resolve()
        if not resolved.is_relative_to(root):
            raise ValueError("Archive source ZIP/.CHECKSUM path escapes verified archive root")
        return path

    first = datetime(*daily_start, tzinfo=timezone.utc)
    last = datetime(*daily_end, tzinfo=timezone.utc)
    month_start = datetime(monthly_year, monthly_month, 1, tzinfo=timezone.utc)
    next_month = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
    if first != next_month or last < first or (last - first).days >= 62:
        raise ValueError("Daily range must begin on day 1 immediately after completed monthly archive")
    if last.timestamp() * 1000 >= archive_cutoff_ms:
        raise ValueError("Requested daily range must begin before archive cutoff")

    name = f"BTCUSDT-5m-{monthly_year:04d}-{monthly_month:02d}.zip"
    monthly_file = _contained_source(root / "monthly" / name)
    monthly_checksum = _contained_source(monthly_file.with_name(name + ".CHECKSUM"))
    periods = [
        load_verified_monthly_klines(
            monthly_file, monthly_checksum,
            venue="binance_um", symbol="BTCUSDT", year=monthly_year, month=monthly_month,
        )
    ]
    t = first
    while t <= last:
        label = t.strftime("%Y-%m-%d")
        filename = f"BTCUSDT-5m-{label}.zip"
        file = _contained_source(root / "daily" / filename)
        checksum_file = _contained_source(file.with_name(filename + ".CHECKSUM"))
        periods.append(
            load_verified_daily_klines(
                file, checksum_file,
                venue="binance_um", symbol="BTCUSDT",
                year=t.year, month=t.month, day=t.day,
                as_of_ms=archive_cutoff_ms,
            )
        )
        t += timedelta(days=1)
    # Global ordering, cross-file gaps and closed/as-of are re-audited.
    audit_verified_period_sequence(tuple(periods), as_of_ms=archive_cutoff_ms)
    return tuple(periods)
