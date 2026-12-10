"""Deterministic DST, calendar parsing, and causality tests for M1 FOMC & M2 Equity-BTC screens."""
from __future__ import annotations

from datetime import date, datetime, timezone
from pit_research.m1_m2_macro_crossmarket_screen import (
    fomc_release_utc_ms,
    parse_official_fomc_scheduled_dates,
)


def test_fomc_dst_exact_utc_conversion():
    # January (EST = UTC-5): 14:00 ET == 19:00 UTC
    t_jan = fomc_release_utc_ms(date(2024, 1, 31))
    assert datetime.fromtimestamp(t_jan / 1000, tz=timezone.utc) == datetime(2024, 1, 31, 19, 0, tzinfo=timezone.utc)
    # July (EDT = UTC-4): 14:00 ET == 18:00 UTC
    t_jul = fomc_release_utc_ms(date(2024, 7, 31))
    assert datetime.fromtimestamp(t_jul / 1000, tz=timezone.utc) == datetime(2024, 7, 31, 18, 0, tzinfo=timezone.utc)


def test_fomc_parser_handles_split_month_and_skips_unscheduled():
    html = (
        '<div class="panel panel-default"><h4>2024 FOMC Meetings</h4>'
        '<div class="fomc-meeting__month"><strong>Jan</strong></div><div class="fomc-meeting__date">30-31</div>'
        '<div class="fomc-meeting__month"><strong>Apr/May</strong></div><div class="fomc-meeting__date">30-1</div>'
        '<div class="fomc-meeting__month"><strong>Jun</strong></div><div class="fomc-meeting__date">15 (unscheduled)</div>'
        '</div>'
    )
    ds = parse_official_fomc_scheduled_dates(html, None)
    assert ds == [date(2024, 1, 31), date(2024, 5, 1)]
