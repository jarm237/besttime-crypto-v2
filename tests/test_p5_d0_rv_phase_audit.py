"""Synthetic-only contract checks; never substitutes for 21 actual source ZIPs."""
from __future__ import annotations

from collections import Counter
from math import sin
from pathlib import Path
from types import SimpleNamespace

import pytest

from pit_research import p5_d0_rv_phase_audit as d0


def test_every_phase_49_strict_289_close_windows():
    for p in range(288):
        starts = d0.starts_for_phase(p)
        assert len(starts) == 49
        assert all(s >= 1 and s+288-1 < 14400 for s in starts)
        assert all(b-a == 288 for a, b in zip(starts, starts[1:]))
        used = set(i for s in starts for i in range(s, s+288))
        assert len(used) == 49*288
        assert len(set(range(1, 14400)) - used) == 287
    assert d0.starts_for_phase(0)[0] == 288
    assert d0.starts_for_phase(1)[0] == 1
    assert d0.starts_for_phase(287)[0] == 287


@pytest.mark.parametrize("missing,expected", sorted(d0.GAP_EXPECTED.items()))
def test_missing_single_bar_fails_49_gate(missing, expected):
    assert d0.missing_bar_counts(missing) == expected
    assert any(n < 49 for n in expected)


def test_boundary_and_47_core_phase_seam():
    p0 = d0.starts_for_phase(0)
    p1 = d0.starts_for_phase(1)
    p287 = d0.starts_for_phase(287)
    assert p0[0] == 288
    assert p1[1] == 289  # p0 j0 abuts p1 j1
    assert p0[1] == 576
    assert p287[1] == 575  # p0 j1 abuts p287 j1
    assert len(p0[0:47]) == len(p0[1:48]) == len(p1[1:48]) == 47


def test_numeric_invalids():
    for v in [float("nan"), float("inf"), -1.0]:
        with pytest.raises(ValueError, match="NONFINITE_OR_NEGATIVE_RV"):
            d0._finite_rv(v)


def test_archived_synthetic_288_phase_numeric_parity(tmp_path: Path, monkeypatch):
    """Smoke-test the full local-only driver with synthetic periods and no actual ZIPs."""
    bars = []
    for i in range(d0.N):
        price = 60000.0 + 1500.0 * sin(i / 50.0) + (i % 100) * 0.02
        bars.append(SimpleNamespace(
            venue="binance_um",
            instrument_type="usd_m_perpetual",
            symbol="BTCUSDT",
            interval="5m",
            open_time_ms=d0.START + i*d0.BAR_MS,
            close_time_ms=d0.START + (i+1)*d0.BAR_MS - 1,
            open=price,
            high=price * 1.001,
            low=price * 0.999,
            close=price,
            volume=0.0 if i == 100 else 1.0,
        ))
    groups = [SimpleNamespace(
        bars=tuple(bars[i:j]),
        duplicate_exact_count=0,
        missing_bar_count=0,
    ) for i, j in ([(0, 30*288)]
                   + [(30*288 + k*288, 30*288+(k+1)*288) for k in range(20)])]
    monkeypatch.setattr(d0, "load_historical_archive_periods", lambda *a, **kw: tuple(groups))
    monkeypatch.setattr(d0, "_rehash_source_receipts",
                        lambda *a, **kw: [{"period": str(i)} for i in range(21)])
    result = d0.audit_archive(tmp_path)
    assert result["archive_precheck"] == "PASS"
    assert result["overall_d0_compatibility"] == "BLOCKED_NATIVE_PIT_FIELD_PARITY"
    assert result["archive_scope"]["zero_volume_bar_count"] == 1
    assert result["phase_reference"]["all_288_exact_49"]
    assert result["numeric_parity"]["windows_compared"] == 14112
    assert result["numeric_parity"]["risk_geometry_kernel_mismatches"] == 0
    assert result["numeric_parity"]["q_direct_vs_p2_mismatches"] == 0
    assert result["numeric_parity"]["direct_bisect_oracle_mismatches"] == 0
    assert result["numeric_parity"]["p2_utc_phase0_parity"]
    assert result["numeric_parity"]["rank_probe_count"] == 14112 * 3
