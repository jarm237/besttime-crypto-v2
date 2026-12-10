"""Strict PIT-safe Binance and Deribit feature factory (N1/N2).

Hard invariants:
- Consumes ONLY observations with observed_at <= decision_ms and native capture origins.
- Never uses exchange_event_time as availability time.
- Never fills missing values with 0.0 or arbitrary forward-fill.
- Explicitly distinguishes:
    * READY
    * FEATURE_NOT_READY_INSUFFICIENT_HISTORY
    * FEATURE_NOT_READY_COVERAGE_GAP
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import math
import statistics
from typing import Any

from pit_collector.config import stamp
from .dataset import FIVE_MIN_MS, ObservationRecord, PITDataset

FEATURE_READY = "READY"
FEATURE_NOT_READY_INSUFFICIENT_HISTORY = "FEATURE_NOT_READY_INSUFFICIENT_HISTORY"
FEATURE_NOT_READY_COVERAGE_GAP = "FEATURE_NOT_READY_COVERAGE_GAP"

EIGHT_HOUR_MS = 8 * 3600 * 1000
ONE_MIN_MS = 60_000
DAY_MS = 86_400_000
CRYPTO_ANNUALIZATION_DAYS = 365.0
FUNDING_SPACING_TOL_MS = 60_000  # Binance fundingTime jitters a few ms around 8h boundaries.
BINANCE_BASE_INTEREST_RATE = 0.0001  # 0.01% per 8h standard Binance interest term.

# Prospective deterministic ATM / Skew selection rules (N2.4)
OPT_MAX_REL_SPREAD = 0.35
OPT_MIN_OPEN_INTEREST = 1.0
OPT_MAX_MARK_IV_PCT = 500.0
OPT_MAX_QUOTE_AGE_MS = 600_000
OPT_ATM_PAIR_MAX_LOG_MONEYNESS = 0.07
OPT_ATM_SINGLE_MAX_LOG_MONEYNESS = 0.05
OPT_TENOR_7D_BOUNDS = (4.0, 11.0)
OPT_TENOR_30D_BOUNDS = (20.0, 45.0)
OPT_SKEW_LOG_MONEYNESS_RANGE = (0.03, 0.15)
OPT_SKEW_MAX_ASYMMETRY = 0.05


@dataclass(frozen=True)
class FeatureValue:
    name: str
    group: str
    value: float | None
    status: str
    lookback_required: str
    valid_count: int
    expected_count: int
    missing_count: int
    latest_observed_at: int | None
    detail: str = ""
    lineage: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["lineage"] = list(self.lineage)
        d["latest_observed_at_utc"] = (
            stamp(self.latest_observed_at) if self.latest_observed_at is not None else None
        )
        return d


@dataclass(frozen=True)
class FeatureSnapshot:
    decision_ms: int
    evidence_root: str
    config_sha256: str | None
    features: dict[str, FeatureValue]

    def summary_counts(self) -> dict[str, int]:
        counts = {
            FEATURE_READY: 0,
            FEATURE_NOT_READY_INSUFFICIENT_HISTORY: 0,
            FEATURE_NOT_READY_COVERAGE_GAP: 0,
        }
        for fv in self.features.values():
            counts[fv.status] = counts.get(fv.status, 0) + 1
        return counts

    def to_dict(self) -> dict[str, Any]:
        return {
            "decision_ms": self.decision_ms,
            "decision_utc": stamp(self.decision_ms),
            "evidence_root": self.evidence_root,
            "config_sha256": self.config_sha256,
            "summary_counts": self.summary_counts(),
            "features": {k: v.to_dict() for k, v in sorted(self.features.items())},
        }


def _not_ready(
    name: str,
    group: str,
    status: str,
    lookback: str,
    valid: int,
    expected: int,
    latest_obs: int | None,
    detail: str,
    lineage: tuple[str, ...] = (),
) -> FeatureValue:
    return FeatureValue(
        name=name,
        group=group,
        value=None,
        status=status,
        lookback_required=lookback,
        valid_count=valid,
        expected_count=expected,
        missing_count=max(0, expected - valid),
        latest_observed_at=latest_obs,
        detail=detail,
        lineage=lineage,
    )


def _ready(
    name: str,
    group: str,
    value: float,
    lookback: str,
    valid: int,
    expected: int,
    latest_obs: int,
    detail: str = "",
    lineage: tuple[str, ...] = (),
) -> FeatureValue:
    return FeatureValue(
        name=name,
        group=group,
        value=float(value),
        status=FEATURE_READY,
        lookback_required=lookback,
        valid_count=valid,
        expected_count=expected,
        missing_count=0,
        latest_observed_at=latest_obs,
        detail=detail,
        lineage=lineage,
    )


def _extract_contiguous_5m_returns(
    bars_by_open: dict[int, ObservationRecord],
    n_returns: int,
) -> tuple[list[float] | None, str, int, int, int | None, str]:
    """Return (returns, status, valid_bars, expected_bars, latest_obs, detail).

    Requires n_returns + 1 contiguous 5m bars ending at the latest observed bar.
    """
    expected_bars = n_returns + 1
    if not bars_by_open:
        return None, FEATURE_NOT_READY_INSUFFICIENT_HISTORY, 0, expected_bars, None, "no observed finalized 5m bars"

    opens = sorted(bars_by_open.keys())
    earliest = opens[0]
    anchor = opens[-1]
    latest_obs = bars_by_open[anchor].observed_at
    window_start = anchor - n_returns * FIVE_MIN_MS

    if earliest > window_start:
        have_span_bars = ((anchor - earliest) // FIVE_MIN_MS) + 1
        present_in_span = sum(1 for t in range(earliest, anchor + 1, FIVE_MIN_MS) if t in bars_by_open)
        return (
            None,
            FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
            present_in_span,
            expected_bars,
            latest_obs,
            f"history starts at {stamp(earliest)}, need {stamp(window_start)} ({have_span_bars}/{expected_bars} bars)",
        )

    grid = [window_start + i * FIVE_MIN_MS for i in range(expected_bars)]
    present = [t for t in grid if t in bars_by_open]
    if len(present) < expected_bars:
        missing = [t for t in grid if t not in bars_by_open]
        return (
            None,
            FEATURE_NOT_READY_COVERAGE_GAP,
            len(present),
            expected_bars,
            latest_obs,
            f"{len(missing)} missing 5m bars in [{stamp(missing[0])}..{stamp(missing[-1])}]",
        )

    closes: list[float] = []
    max_obs = 0
    for t in grid:
        rec = bars_by_open[t]
        c = rec.values.get("close")
        if c is None or c <= 0:
            return None, FEATURE_NOT_READY_COVERAGE_GAP, len(closes), expected_bars, latest_obs, f"non-positive close at {stamp(t)}"
        closes.append(float(c))
        if rec.observed_at > max_obs:
            max_obs = rec.observed_at

    returns = [math.log(closes[i] / closes[i - 1]) for i in range(1, len(closes))]
    return returns, FEATURE_READY, expected_bars, expected_bars, max_obs, ""


def _compute_price_group(
    dataset: PITDataset,
    stream_id: str,
    prefix: str,
    decision_ms: int,
) -> tuple[dict[str, FeatureValue], dict[int, ObservationRecord]]:
    recs = dataset.as_of(
        decision_ms,
        stream_id=stream_id,
        native_only=True,
        success_only=True,
        finalized_only=True,
        include_pre_activation=True,
        latest_revision_only=True,
    )
    bars_by_open: dict[int, ObservationRecord] = {}
    for r in recs:
        ot = r.values.get("open_time_ms")
        if type(ot) is int:
            bars_by_open[ot] = r

    latest_success_slot = max((r.scheduled_slot_ms for r in recs), default=None)
    unresolved_capture_slots = sorted({
        r.scheduled_slot_ms
        for r in dataset.records
        if r.stream_id == stream_id
        and r.observed_at <= decision_ms
        and r.capture_status != "SUCCESS"
        and (latest_success_slot is None or r.scheduled_slot_ms > latest_success_slot)
    })

    feats: dict[str, FeatureValue] = {}
    group = "price_only"

    # Latest and lagged 5m returns (lag 0, 1, 2, 3)
    for lag in (0, 1, 2, 3):
        fname = f"{prefix}_ret_5m_latest" if lag == 0 else f"{prefix}_ret_5m_lag{lag}"
        n_req = lag + 1
        rets, st, valid, exp, lobs, detail = _extract_contiguous_5m_returns(bars_by_open, n_req)
        lb = f"{exp} contiguous 5m bars"
        if st != FEATURE_READY or rets is None or lobs is None:
            feats[fname] = _not_ready(fname, group, st, lb, valid, exp, lobs, detail)
        else:
            feats[fname] = _ready(fname, group, rets[-(lag + 1)], lb, valid, exp, lobs)

    # Multi-horizon RV / RS+ / RS- / BV / JV / RQ / cumulative returns & leverage
    horizons = [
        ("1h", 12, "12 x 5m returns (1h)"),
        ("4h", 48, "48 x 5m returns (4h)"),
        ("1d", 288, "288 x 5m returns (24h)"),
        ("7d", 2016, "2016 x 5m returns (7d)"),
    ]
    for hlabel, n_rets, lb in horizons:
        rets, st, valid, exp, lobs, detail = _extract_contiguous_5m_returns(bars_by_open, n_rets)
        rv_name = f"{prefix}_rv_{hlabel}"
        if st != FEATURE_READY or rets is None or lobs is None:
            feats[rv_name] = _not_ready(rv_name, group, st, lb, valid, exp, lobs, detail)
            if hlabel in ("1h", "1d"):
                for suffix in ("rs_pos", "rs_neg", "bv", "jv", "rq", "ret"):
                    fn = f"{prefix}_{suffix}_{hlabel}"
                    feats[fn] = _not_ready(fn, group, st, lb, valid, exp, lobs, detail)
                if hlabel == "1d":
                    for fn in (f"{prefix}_ret_1d_neg_part", f"{prefix}_leverage_indicator_1d"):
                        feats[fn] = _not_ready(fn, group, st, lb, valid, exp, lobs, detail)
            continue

        rv = sum(r * r for r in rets)
        feats[rv_name] = _ready(rv_name, group, rv, lb, valid, exp, lobs)

        if hlabel in ("1h", "1d"):
            rs_pos = sum(r * r for r in rets if r > 0.0)
            rs_neg = sum(r * r for r in rets if r < 0.0)
            n = len(rets)
            bv = (math.pi / 2.0) * (n / (n - 1)) * sum(abs(rets[i]) * abs(rets[i - 1]) for i in range(1, n))
            jv = max(rv - bv, 0.0)
            rq = (n / 3.0) * sum((r ** 4) for r in rets)
            cum_ret = sum(rets)
            feats[f"{prefix}_rs_pos_{hlabel}"] = _ready(f"{prefix}_rs_pos_{hlabel}", group, rs_pos, lb, valid, exp, lobs)
            feats[f"{prefix}_rs_neg_{hlabel}"] = _ready(f"{prefix}_rs_neg_{hlabel}", group, rs_neg, lb, valid, exp, lobs)
            feats[f"{prefix}_bv_{hlabel}"] = _ready(f"{prefix}_bv_{hlabel}", group, bv, lb, valid, exp, lobs)
            feats[f"{prefix}_jv_{hlabel}"] = _ready(f"{prefix}_jv_{hlabel}", group, jv, lb, valid, exp, lobs)
            feats[f"{prefix}_rq_{hlabel}"] = _ready(f"{prefix}_rq_{hlabel}", group, rq, lb, valid, exp, lobs)
            feats[f"{prefix}_ret_{hlabel}"] = _ready(f"{prefix}_ret_{hlabel}", group, cum_ret, lb, valid, exp, lobs)
            if hlabel == "1d":
                feats[f"{prefix}_ret_1d_neg_part"] = _ready(
                    f"{prefix}_ret_1d_neg_part", group, min(cum_ret, 0.0), lb, valid, exp, lobs
                )
                feats[f"{prefix}_leverage_indicator_1d"] = _ready(
                    f"{prefix}_leverage_indicator_1d", group, 1.0 if cum_ret < 0.0 else 0.0, lb, valid, exp, lobs
                )

    # A failed/missing capture newer than the latest successful response makes the
    # current price snapshot stale. Preserve INSUFFICIENT_HISTORY where history is
    # independently too short, but never report an otherwise-ready feature as current.
    if unresolved_capture_slots:
        detail = (
            "unresolved capture gap after latest success at scheduled slot(s): "
            + ", ".join(stamp(x) for x in unresolved_capture_slots)
        )
        for name, value in list(feats.items()):
            if value.status != FEATURE_NOT_READY_INSUFFICIENT_HISTORY:
                feats[name] = _not_ready(
                    name,
                    value.group,
                    FEATURE_NOT_READY_COVERAGE_GAP,
                    value.lookback_required,
                    min(value.valid_count, max(0, value.expected_count - 1)),
                    value.expected_count,
                    value.latest_observed_at,
                    detail,
                )

    return feats, bars_by_open


def _extract_contiguous_grid_series(
    by_slot: dict[int, tuple[float, int]],
    cadence_ms: int,
    steps: int,
) -> tuple[list[tuple[float, int]] | None, str, int, int, int | None, str]:
    """Check contiguous regular-cadence series of length (steps + 1) ending at latest grid key."""
    expected = steps + 1
    if not by_slot:
        return None, FEATURE_NOT_READY_INSUFFICIENT_HISTORY, 0, expected, None, "no native observations"
    keys = sorted(by_slot.keys())
    earliest = keys[0]
    anchor = keys[-1]
    latest_obs = by_slot[anchor][1]
    start = anchor - steps * cadence_ms
    if earliest > start:
        present = sum(1 for k in range(earliest, anchor + 1, cadence_ms) if k in by_slot)
        return (
            None,
            FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
            present,
            expected,
            latest_obs,
            f"series starts at {stamp(earliest)}, need {stamp(start)}",
        )
    grid = [start + i * cadence_ms for i in range(expected)]
    missing = [k for k in grid if k not in by_slot]
    if missing:
        return (
            None,
            FEATURE_NOT_READY_COVERAGE_GAP,
            expected - len(missing),
            expected,
            latest_obs,
            f"{len(missing)} missing {cadence_ms // 1000}s slots in [{stamp(missing[0])}..{stamp(missing[-1])}]",
        )
    sequence = [by_slot[k] for k in grid]
    return sequence, FEATURE_READY, expected, expected, max(obs for _, obs in sequence), ""


def _compute_derivatives_group(
    dataset: PITDataset,
    decision_ms: int,
    spot_bars: dict[int, ObservationRecord],
    perp_bars: dict[int, ObservationRecord],
) -> dict[str, FeatureValue]:
    feats: dict[str, FeatureValue] = {}
    group = "derivatives"

    # 1. Settled funding (strictly post-activation native observations by default).
    funding_recs = dataset.as_of(
        decision_ms,
        stream_id="um_funding_settled",
        native_only=True,
        success_only=True,
        include_pre_activation=False,
        latest_revision_only=True,
    )
    funding_recs = sorted(
        [r for r in funding_recs if r.values.get("funding_rate") is not None and type(r.values.get("funding_time_ms")) is int],
        key=lambda r: int(r.values["funding_time_ms"]),
    )

    def _check_funding_tail(n_req: int) -> tuple[list[ObservationRecord] | None, str, int, int | None, str]:
        if len(funding_recs) < n_req:
            lobs = funding_recs[-1].observed_at if funding_recs else None
            return (
                None,
                FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
                len(funding_recs),
                lobs,
                f"have {len(funding_recs)} post-activation settlements, need {n_req}",
            )
        tail = funding_recs[-n_req:]
        lobs = max(r.observed_at for r in tail)
        for i in range(1, len(tail)):
            dt = int(tail[i].values["funding_time_ms"]) - int(tail[i - 1].values["funding_time_ms"])
            if abs(dt - EIGHT_HOUR_MS) > FUNDING_SPACING_TOL_MS:
                return (
                    None,
                    FEATURE_NOT_READY_COVERAGE_GAP,
                    len(tail) - 1,
                    lobs,
                    f"non-contiguous settlement gap ({dt / 3600_000:.2f}h) between {stamp(int(tail[i-1].values['funding_time_ms']))} and {stamp(int(tail[i].values['funding_time_ms']))}",
                )
        return tail, FEATURE_READY, len(tail), lobs, ""

    tail1, st1, v1, lo1, d1 = _check_funding_tail(1)
    if st1 == FEATURE_READY and tail1 is not None and lo1 is not None:
        fr0 = float(tail1[-1].values["funding_rate"])
        feats["funding_settled_latest"] = _ready("funding_settled_latest", group, fr0, "1 post-activation 8h settlement", 1, 1, lo1)
        feats["funding_settled_abs_dev_neutral"] = _ready(
            "funding_settled_abs_dev_neutral", group, abs(fr0 - BINANCE_BASE_INTEREST_RATE),
            "1 post-activation 8h settlement", 1, 1, lo1,
        )
    else:
        feats["funding_settled_latest"] = _not_ready("funding_settled_latest", group, st1, "1 post-activation 8h settlement", v1, 1, lo1, d1)
        feats["funding_settled_abs_dev_neutral"] = _not_ready("funding_settled_abs_dev_neutral", group, st1, "1 post-activation 8h settlement", v1, 1, lo1, d1)

    tail2, st2, v2, lo2, d2 = _check_funding_tail(2)
    if st2 == FEATURE_READY and tail2 is not None and lo2 is not None:
        fr_prev = float(tail2[-2].values["funding_rate"])
        fr_curr = float(tail2[-1].values["funding_rate"])
        feats["funding_settled_lag1"] = _ready("funding_settled_lag1", group, fr_prev, "2 contiguous 8h settlements", 2, 2, lo2)
        feats["funding_settled_change_1"] = _ready("funding_settled_change_1", group, fr_curr - fr_prev, "2 contiguous 8h settlements", 2, 2, lo2)
    else:
        feats["funding_settled_lag1"] = _not_ready("funding_settled_lag1", group, st2, "2 contiguous 8h settlements", v2, 2, lo2, d2)
        feats["funding_settled_change_1"] = _not_ready("funding_settled_change_1", group, st2, "2 contiguous 8h settlements", v2, 2, lo2, d2)

    tail3, st3, v3, lo3, d3 = _check_funding_tail(3)
    if st3 == FEATURE_READY and tail3 is not None and lo3 is not None:
        rates3 = [float(r.values["funding_rate"]) for r in tail3]
        avg_1d = sum(rates3) / 3.0
        feats["funding_settled_lag2"] = _ready("funding_settled_lag2", group, rates3[0], "3 contiguous 8h settlements (1d)", 3, 3, lo3)
        feats["funding_settled_avg_1d"] = _ready("funding_settled_avg_1d", group, avg_1d, "3 contiguous 8h settlements (1d)", 3, 3, lo3)
        feats["funding_settled_abs_dev_zero_1d"] = _ready("funding_settled_abs_dev_zero_1d", group, abs(avg_1d), "3 contiguous 8h settlements (1d)", 3, 3, lo3)
    else:
        for fn in ("funding_settled_lag2", "funding_settled_avg_1d", "funding_settled_abs_dev_zero_1d"):
            feats[fn] = _not_ready(fn, group, st3, "3 contiguous 8h settlements (1d)", v3, 3, lo3, d3)

    tail21, st21, v21, lo21, d21 = _check_funding_tail(21)
    if st21 == FEATURE_READY and tail21 is not None and lo21 is not None:
        avg_7d = sum(float(r.values["funding_rate"]) for r in tail21) / 21.0
        feats["funding_settled_avg_7d"] = _ready("funding_settled_avg_7d", group, avg_7d, "21 contiguous 8h settlements (7d)", 21, 21, lo21)
    else:
        feats["funding_settled_avg_7d"] = _not_ready("funding_settled_avg_7d", group, st21, "21 contiguous 8h settlements (7d)", v21, 21, lo21, d21)

    # 2. Premium snapshot & Perp-Spot basis (`um_premium` + common 5m kline close)
    prem_recs = dataset.as_of(
        decision_ms,
        stream_id="um_premium",
        native_only=True,
        success_only=True,
        latest_revision_only=True,
    )
    prem_by_slot: dict[int, ObservationRecord] = {}
    for r in prem_recs:
        prev = prem_by_slot.get(r.scheduled_slot_ms)
        if prev is None or r.observed_at >= prev.observed_at:
            prem_by_slot[r.scheduled_slot_ms] = r

    if prem_by_slot:
        last_slot = max(prem_by_slot.keys())
        last_p = prem_by_slot[last_slot]
        mp = last_p.values.get("mark_price")
        ip = last_p.values.get("index_price")
        lfr = last_p.values.get("last_funding_rate")
        if mp and ip and mp > 0 and ip > 0:
            basis_bps = 10_000.0 * math.log(float(mp) / float(ip))
            feats["perp_mark_index_basis_bps"] = _ready(
                "perp_mark_index_basis_bps", group, basis_bps, "1 um_premium snapshot", 1, 1, last_p.observed_at
            )
        else:
            feats["perp_mark_index_basis_bps"] = _not_ready(
                "perp_mark_index_basis_bps", group, FEATURE_NOT_READY_COVERAGE_GAP,
                "1 um_premium snapshot", 0, 1, last_p.observed_at, "missing mark_price or index_price"
            )
        if lfr is not None:
            feats["perp_funding_predicted_latest"] = _ready(
                "perp_funding_predicted_latest", group, float(lfr), "1 um_premium snapshot", 1, 1, last_p.observed_at
            )
        else:
            feats["perp_funding_predicted_latest"] = _not_ready(
                "perp_funding_predicted_latest", group, FEATURE_NOT_READY_COVERAGE_GAP,
                "1 um_premium snapshot", 0, 1, last_p.observed_at, "missing last_funding_rate"
            )

        prev_slot = last_slot - FIVE_MIN_MS
        if len(prem_by_slot) < 2 and min(prem_by_slot.keys()) > prev_slot:
            feats["perp_funding_predicted_change_5m"] = _not_ready(
                "perp_funding_predicted_change_5m", group, FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
                "2 consecutive 5m um_premium snapshots", len(prem_by_slot), 2, last_p.observed_at,
                "fewer than 2 snapshots observed",
            )
        elif prev_slot not in prem_by_slot or prem_by_slot[prev_slot].values.get("last_funding_rate") is None or lfr is None:
            feats["perp_funding_predicted_change_5m"] = _not_ready(
                "perp_funding_predicted_change_5m", group, FEATURE_NOT_READY_COVERAGE_GAP,
                "2 consecutive 5m um_premium snapshots", 1, 2, last_p.observed_at,
                f"missing prior 5m snapshot at {stamp(prev_slot)}",
            )
        else:
            prev_lfr = float(prem_by_slot[prev_slot].values["last_funding_rate"])
            feats["perp_funding_predicted_change_5m"] = _ready(
                "perp_funding_predicted_change_5m", group, float(lfr) - prev_lfr,
                "2 consecutive 5m um_premium snapshots", 2, 2, last_p.observed_at,
            )
    else:
        for fn, lb in (
            ("perp_mark_index_basis_bps", "1 um_premium snapshot"),
            ("perp_funding_predicted_latest", "1 um_premium snapshot"),
            ("perp_funding_predicted_change_5m", "2 consecutive 5m um_premium snapshots"),
        ):
            feats[fn] = _not_ready(fn, group, FEATURE_NOT_READY_INSUFFICIENT_HISTORY, lb, 0, 1 if "1 " in lb else 2, None, "no um_premium snapshots")

    # Perp-Spot 5m close basis at latest observed bar (must be aligned on same bar without stale forward-fill)
    if not spot_bars or not perp_bars:
        feats["perp_spot_kline_basis_bps"] = _not_ready(
            "perp_spot_kline_basis_bps", group, FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
            "aligned latest finalized 5m Spot and Perp bar", 0, 2, None, "missing spot or perp finalized bars",
        )
    else:
        latest_spot_t = max(spot_bars.keys())
        latest_perp_t = max(perp_bars.keys())
        target_t = max(latest_spot_t, latest_perp_t)
        if target_t not in spot_bars or target_t not in perp_bars:
            lobs = max(spot_bars[latest_spot_t].observed_at, perp_bars[latest_perp_t].observed_at)
            feats["perp_spot_kline_basis_bps"] = _not_ready(
                "perp_spot_kline_basis_bps", group, FEATURE_NOT_READY_COVERAGE_GAP,
                "aligned latest finalized 5m Spot and Perp bar", 1, 2, lobs,
                f"unaligned latest bars: spot={stamp(latest_spot_t)}, perp={stamp(latest_perp_t)}",
            )
        else:
            sc = float(spot_bars[target_t].values["close"])
            pc = float(perp_bars[target_t].values["close"])
            lobs = max(spot_bars[target_t].observed_at, perp_bars[target_t].observed_at)
            feats["perp_spot_kline_basis_bps"] = _ready(
                "perp_spot_kline_basis_bps", group, 10_000.0 * math.log(pc / sc),
                "aligned latest finalized 5m Spot and Perp bar", 2, 2, lobs,
            )

    # 3. Open Interest — Current snapshot (`um_oi_now`)
    oi_now_recs = dataset.as_of(
        decision_ms, stream_id="um_oi_now", native_only=True, success_only=True, latest_revision_only=True
    )
    oi_now_by_slot: dict[int, tuple[float, int]] = {}
    for r in oi_now_recs:
        val = r.values.get("open_interest")
        if val is not None and float(val) > 0:
            prev = oi_now_by_slot.get(r.scheduled_slot_ms)
            if prev is None or r.observed_at >= prev[1]:
                oi_now_by_slot[r.scheduled_slot_ms] = (float(val), r.observed_at)

    if oi_now_by_slot:
        last_s = max(oi_now_by_slot.keys())
        val, lobs = oi_now_by_slot[last_s]
        feats["oi_now_level_btc"] = _ready("oi_now_level_btc", group, val, "1 um_oi_now snapshot", 1, 1, lobs)
    else:
        feats["oi_now_level_btc"] = _not_ready("oi_now_level_btc", group, FEATURE_NOT_READY_INSUFFICIENT_HISTORY, "1 um_oi_now snapshot", 0, 1, None, "no um_oi_now snapshots")

    for label, steps, lb in (
        ("5m", 1, "2 consecutive 5m um_oi_now snapshots"),
        ("1h", 12, "13 consecutive 5m um_oi_now snapshots (1h)"),
        ("1d", 288, "289 consecutive 5m um_oi_now snapshots (24h)"),
    ):
        fn = f"oi_now_log_change_{label}"
        seq, st, valid, exp, lobs, detail = _extract_contiguous_grid_series(oi_now_by_slot, FIVE_MIN_MS, steps)
        if st != FEATURE_READY or seq is None or lobs is None:
            feats[fn] = _not_ready(fn, group, st, lb, valid, exp, lobs, detail)
        else:
            feats[fn] = _ready(fn, group, math.log(seq[-1][0] / seq[0][0]), lb, valid, exp, lobs)

    # 4. Open Interest — 5m Statistics (`um_oi_hist5`) + First-Seen Publication Diagnostics
    oi_hist_all = dataset.as_of(
        decision_ms,
        stream_id="um_oi_hist5",
        native_only=True,
        success_only=True,
        include_pre_activation=True,
        deduplicate_exact_repeats=True,
        latest_revision_only=False,
    )
    oi_hist_latest = dataset.as_of(
        decision_ms,
        stream_id="um_oi_hist5",
        native_only=True,
        success_only=True,
        include_pre_activation=True,
        latest_revision_only=True,
    )
    oi_hist_btc: dict[int, tuple[float, int]] = {}
    oi_hist_usd: dict[int, tuple[float, int]] = {}
    oi_hist_rec_by_ts: dict[int, ObservationRecord] = {}
    for r in oi_hist_latest:
        ts = r.values.get("timestamp_ms")
        btc = r.values.get("sum_open_interest")
        usd = r.values.get("sum_open_interest_value")
        if type(ts) is int and btc is not None and float(btc) > 0:
            oi_hist_btc[ts] = (float(btc), r.observed_at)
            oi_hist_rec_by_ts[ts] = r
            if usd is not None and float(usd) > 0:
                oi_hist_usd[ts] = (float(usd), r.observed_at)

    if oi_hist_btc:
        last_ts = max(oi_hist_btc.keys())
        feats["oi_hist5_level_btc"] = _ready(
            "oi_hist5_level_btc", group, oi_hist_btc[last_ts][0], "1 um_oi_hist5 point", 1, 1, oi_hist_btc[last_ts][1]
        )
        if last_ts in oi_hist_usd:
            feats["oi_hist5_level_usd"] = _ready(
                "oi_hist5_level_usd", group, oi_hist_usd[last_ts][0], "1 um_oi_hist5 point", 1, 1, oi_hist_usd[last_ts][1]
            )
        else:
            feats["oi_hist5_level_usd"] = _not_ready(
                "oi_hist5_level_usd", group, FEATURE_NOT_READY_COVERAGE_GAP, "1 um_oi_hist5 point", 0, 1, oi_hist_btc[last_ts][1], "missing sum_open_interest_value"
            )
    else:
        feats["oi_hist5_level_btc"] = _not_ready("oi_hist5_level_btc", group, FEATURE_NOT_READY_INSUFFICIENT_HISTORY, "1 um_oi_hist5 point", 0, 1, None, "no um_oi_hist5 observations")
        feats["oi_hist5_level_usd"] = _not_ready("oi_hist5_level_usd", group, FEATURE_NOT_READY_INSUFFICIENT_HISTORY, "1 um_oi_hist5 point", 0, 1, None, "no um_oi_hist5 observations")

    for label, steps, lb in (
        ("5m", 1, "2 consecutive 5m um_oi_hist5 points"),
        ("1h", 12, "13 consecutive 5m um_oi_hist5 points (1h)"),
        ("1d", 288, "289 consecutive 5m um_oi_hist5 points (24h)"),
    ):
        fn = f"oi_hist5_log_change_{label}"
        seq, st, valid, exp, lobs, detail = _extract_contiguous_grid_series(oi_hist_btc, FIVE_MIN_MS, steps)
        if st != FEATURE_READY or seq is None or lobs is None:
            feats[fn] = _not_ready(fn, group, st, lb, valid, exp, lobs, detail)
        else:
            feats[fn] = _ready(fn, group, math.log(seq[-1][0] / seq[0][0]), lb, valid, exp, lobs)

    # First-seen publication lag & revision count (strictly post-activation points so lookback doesn't skew lag).
    post_act_oi = sorted(
        [r for r in oi_hist_rec_by_ts.values() if not r.is_pre_activation_lookback and r.exchange_event_time is not None],
        key=lambda r: int(r.exchange_event_time),
    )
    if post_act_oi:
        last_pt = post_act_oi[-1]
        lag_s = (last_pt.first_seen_at - int(last_pt.exchange_event_time)) / 1000.0
        feats["oi_hist5_first_seen_lag_s"] = _ready(
            "oi_hist5_first_seen_lag_s", group, lag_s, "1 post-activation um_oi_hist5 point", 1, 1, last_pt.observed_at
        )
    else:
        feats["oi_hist5_first_seen_lag_s"] = _not_ready(
            "oi_hist5_first_seen_lag_s", group, FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
            "1 post-activation um_oi_hist5 point", 0, 1, None, "no post-activation um_oi_hist5 points",
        )

    post_by_ts = {int(r.exchange_event_time): ((r.first_seen_at - int(r.exchange_event_time)) / 1000.0, r.observed_at) for r in post_act_oi}
    for label, steps, lb in (
        ("1h", 11, "12 contiguous post-activation 5m OI points (1h)"),
        ("1d", 287, "288 contiguous post-activation 5m OI points (24h)"),
    ):
        fn = f"oi_hist5_median_lag_{label}_s"
        seq, st, valid, exp, lobs, detail = _extract_contiguous_grid_series(post_by_ts, FIVE_MIN_MS, steps)
        if st != FEATURE_READY or seq is None or lobs is None:
            feats[fn] = _not_ready(fn, group, st, lb, valid, exp, lobs, detail)
        else:
            feats[fn] = _ready(fn, group, statistics.median(x[0] for x in seq), lb, valid, exp, lobs)

    # Observed revisions over last 24h of post-activation OI points
    seq_rev, st_rev, v_rev, e_rev, lo_rev, d_rev = _extract_contiguous_grid_series(post_by_ts, FIVE_MIN_MS, 287)
    if st_rev == FEATURE_READY and lo_rev is not None:
        anchor_ts = max(post_by_ts.keys())
        win_start = anchor_ts - 287 * FIVE_MIN_MS
        rev_count = sum(
            1
            for r in oi_hist_all
            if "PAYLOAD_REVISION" in r.data_quality_flags
            and r.exchange_event_time is not None
            and win_start <= r.exchange_event_time <= anchor_ts
        )
        feats["oi_hist5_revision_count_1d"] = _ready(
            "oi_hist5_revision_count_1d", group, float(rev_count),
            "288 contiguous post-activation 5m OI points (24h)", 288, 288, lo_rev,
        )
    else:
        feats["oi_hist5_revision_count_1d"] = _not_ready(
            "oi_hist5_revision_count_1d", group, st_rev,
            "288 contiguous post-activation 5m OI points (24h)", v_rev, e_rev, lo_rev, d_rev,
        )

    return feats


def _is_qualifying_option_quote(rec: ObservationRecord, snap_obs_ms: int) -> bool:
    """Prospective liquidity, validity, and freshness filter for Deribit BTC option summaries."""
    if "MALFORMED_INSTRUMENT_ID" in rec.data_quality_flags:
        return False
    v = rec.values
    if v.get("currency") != "BTC" or v.get("option_type") not in ("C", "P"):
        return False
    expiry_ms = v.get("expiry_ms")
    strike = v.get("strike")
    mark_iv = v.get("mark_iv")
    und = v.get("underlying_price")
    bid = v.get("bid_price")
    ask = v.get("ask_price")
    oi = v.get("open_interest")
    if (
        type(expiry_ms) is not int
        or expiry_ms <= snap_obs_ms
        or strike is None or strike <= 0.0
        or mark_iv is None or not (0.0 < mark_iv <= OPT_MAX_MARK_IV_PCT)
        or und is None or und <= 0.0
        or bid is None or ask is None or bid <= 0.0 or ask < bid
        or oi is None or oi < OPT_MIN_OPEN_INTEREST
    ):
        return False
    mid = 0.5 * (bid + ask)
    if mid <= 0.0 or (ask - bid) / mid > OPT_MAX_REL_SPREAD:
        return False
    cts = v.get("creation_timestamp")
    if type(cts) is not int or not (0 <= snap_obs_ms - cts <= OPT_MAX_QUOTE_AGE_MS):
        return False
    return True


def _select_atm_for_tenor(
    qualifying_by_expiry: dict[int, list[ObservationRecord]],
    snap_obs_ms: int,
    target_days: float,
    bounds: tuple[float, float],
) -> tuple[float | None, tuple[str, ...], int | None, str]:
    """Deterministically select single closest expiry & ATM strike without cross-expiry mixing."""
    lo, hi = bounds
    candidates = []
    for exp_ms, recs in qualifying_by_expiry.items():
        tte_days = (exp_ms - snap_obs_ms) / DAY_MS
        if lo <= tte_days <= hi:
            candidates.append((abs(tte_days - target_days), exp_ms, tte_days, recs))
    if not candidates:
        return None, (), None, f"no qualifying BTC option expiry in [{lo:.0f}d, {hi:.0f}d]"

    candidates.sort(key=lambda x: (x[0], x[1]))
    _, exp_ms, tte_days, exp_recs = candidates[0]

    by_strike: dict[float, dict[str, ObservationRecord]] = {}
    for r in exp_recs:
        by_strike.setdefault(float(r.values["strike"]), {})[str(r.values["option_type"])] = r

    pair_choices = []
    single_choices = []
    for strike, sides in by_strike.items():
        if "C" in sides and "P" in sides:
            c_rec, p_rec = sides["C"], sides["P"]
            und = 0.5 * (float(c_rec.values["underlying_price"]) + float(p_rec.values["underlying_price"]))
            lm = abs(math.log(strike / und))
            if lm <= OPT_ATM_PAIR_MAX_LOG_MONEYNESS:
                iv = 0.5 * (float(c_rec.values["mark_iv"]) + float(p_rec.values["mark_iv"]))
                pair_choices.append((lm, strike, iv, (c_rec.instrument, p_rec.instrument), und))
        else:
            rec = next(iter(sides.values()))
            und = float(rec.values["underlying_price"])
            lm = abs(math.log(strike / und))
            if lm <= OPT_ATM_SINGLE_MAX_LOG_MONEYNESS:
                single_choices.append((lm, strike, float(rec.values["mark_iv"]), (rec.instrument,), und))

    if pair_choices:
        pair_choices.sort(key=lambda x: (x[0], x[1]))
        lm, strike, iv, lineage, und = pair_choices[0]
        detail = f"expiry={stamp(exp_ms)} tte={tte_days:.2f}d strike={strike:g} und={und:.2f} |ln(K/F)|={lm:.4f} (C+P avg)"
        return iv, lineage, exp_ms, detail

    if single_choices:
        single_choices.sort(key=lambda x: (x[0], x[1]))
        lm, strike, iv, lineage, und = single_choices[0]
        detail = f"expiry={stamp(exp_ms)} tte={tte_days:.2f}d strike={strike:g} und={und:.2f} |ln(K/F)|={lm:.4f} (single-side)"
        return iv, lineage, exp_ms, detail

    return None, (), exp_ms, f"expiry {stamp(exp_ms)} (tte={tte_days:.2f}d) has no liquid ATM strike within moneyness bounds"


def _compute_deribit_group(
    dataset: PITDataset,
    decision_ms: int,
    perp_rv_1d: FeatureValue,
) -> dict[str, FeatureValue]:
    feats: dict[str, FeatureValue] = {}

    # 1. DVOL (`deribit_dvol_btc`, finalized candles strictly observed by decision_ms)
    dvol_recs = dataset.as_of(
        decision_ms,
        stream_id="deribit_dvol_btc",
        native_only=True,
        success_only=True,
        finalized_only=True,
        include_pre_activation=True,
        latest_revision_only=True,
    )
    dvol_by_open: dict[int, tuple[float, int]] = {}
    dvol_res_ms = ONE_MIN_MS
    for r in dvol_recs:
        ot = r.values.get("open_time_ms")
        c = r.values.get("close")
        rs = r.values.get("resolution_s")
        if type(ot) is int and c is not None and float(c) > 0:
            dvol_by_open[ot] = (float(c), r.observed_at)
            if type(rs) is int and rs > 0:
                dvol_res_ms = rs * 1000

    dvol_level_fv: FeatureValue
    if dvol_by_open:
        anchor_ot = max(dvol_by_open.keys())
        val, lobs = dvol_by_open[anchor_ot]
        dvol_level_fv = _ready(
            "dvol_level", "dvol", val, "1 finalized deribit_dvol_btc candle (annualized %)",
            1, 1, lobs, detail=f"candle_open={stamp(anchor_ot)} resolution={dvol_res_ms // 1000}s annualized_pct",
            lineage=(f"deribit_dvol_btc:BTC:{dvol_res_ms // 1000}:{anchor_ot}",),
        )
    else:
        dvol_level_fv = _not_ready(
            "dvol_level", "dvol", FEATURE_NOT_READY_INSUFFICIENT_HISTORY,
            "1 finalized deribit_dvol_btc candle (annualized %)", 0, 1, None, "no finalized deribit_dvol_btc candles",
        )
    feats["dvol_level"] = dvol_level_fv

    for label, horizon_ms, lb in (
        ("1h", 3_600_000, "contiguous 1h finalized DVOL candles"),
        ("1d", DAY_MS, "contiguous 24h finalized DVOL candles"),
    ):
        fn = f"dvol_change_{label}"
        steps = max(1, horizon_ms // dvol_res_ms)
        seq, st, valid, exp, lobs, detail = _extract_contiguous_grid_series(dvol_by_open, dvol_res_ms, steps)
        if st != FEATURE_READY or seq is None or lobs is None:
            feats[fn] = _not_ready(fn, "dvol", st, lb, valid, exp, lobs, detail)
        else:
            feats[fn] = _ready(fn, "dvol", seq[-1][0] - seq[0][0], lb, valid, exp, lobs)

    # 2. Deribit BTC Options IV (`deribit_opt_summary_btc`, strictly latest single snapshot)
    opt_recs = dataset.as_of(
        decision_ms,
        stream_id="deribit_opt_summary_btc",
        native_only=True,
        success_only=True,
        finalized_only=True,
        include_pre_activation=True,
        latest_revision_only=False,
    )
    if not opt_recs:
        for fn, lb in (
            ("atm_iv_7d", "single BTC option summary snapshot with liquid 4d-11d ATM expiry"),
            ("atm_iv_30d", "single BTC option summary snapshot with liquid 20d-45d ATM expiry"),
            ("iv_term_spread_30d_7d", "both atm_iv_30d and atm_iv_7d READY in same snapshot"),
            ("iv_skew_proxy", "comparable liquid OTM Put and Call in same selected expiry"),
        ):
            feats[fn] = _not_ready(
                fn, "options_iv", FEATURE_NOT_READY_INSUFFICIENT_HISTORY, lb, 0, 1, None,
                "no deribit_opt_summary_btc observations",
            )
    else:
        latest_obs, latest_cid = max((r.observed_at, r.capture_id) for r in opt_recs)
        snap_recs = [r for r in opt_recs if r.capture_id == latest_cid]
        qualifying_by_expiry: dict[int, list[ObservationRecord]] = {}
        for r in snap_recs:
            if _is_qualifying_option_quote(r, latest_obs):
                qualifying_by_expiry.setdefault(int(r.values["expiry_ms"]), []).append(r)

        iv7, lin7, exp7, det7 = _select_atm_for_tenor(qualifying_by_expiry, latest_obs, 7.0, OPT_TENOR_7D_BOUNDS)
        if iv7 is not None:
            feats["atm_iv_7d"] = _ready(
                "atm_iv_7d", "options_iv", iv7, "single BTC option summary snapshot with liquid 4d-11d ATM expiry",
                len(lin7), len(lin7), latest_obs, detail=det7, lineage=lin7,
            )
        else:
            feats["atm_iv_7d"] = _not_ready(
                "atm_iv_7d", "options_iv", FEATURE_NOT_READY_COVERAGE_GAP,
                "single BTC option summary snapshot with liquid 4d-11d ATM expiry", 0, 1, latest_obs, det7,
            )

        iv30, lin30, exp30, det30 = _select_atm_for_tenor(qualifying_by_expiry, latest_obs, 30.0, OPT_TENOR_30D_BOUNDS)
        if iv30 is not None:
            feats["atm_iv_30d"] = _ready(
                "atm_iv_30d", "options_iv", iv30, "single BTC option summary snapshot with liquid 20d-45d ATM expiry",
                len(lin30), len(lin30), latest_obs, detail=det30, lineage=lin30,
            )
        else:
            feats["atm_iv_30d"] = _not_ready(
                "atm_iv_30d", "options_iv", FEATURE_NOT_READY_COVERAGE_GAP,
                "single BTC option summary snapshot with liquid 20d-45d ATM expiry", 0, 1, latest_obs, det30,
            )

        if iv7 is not None and iv30 is not None:
            feats["iv_term_spread_30d_7d"] = _ready(
                "iv_term_spread_30d_7d", "options_iv", iv30 - iv7,
                "both atm_iv_30d and atm_iv_7d READY in same snapshot",
                2, 2, latest_obs, detail=f"atm_iv_30d - atm_iv_7d (annualized IV pts)",
                lineage=lin30 + lin7,
            )
        else:
            feats["iv_term_spread_30d_7d"] = _not_ready(
                "iv_term_spread_30d_7d", "options_iv", FEATURE_NOT_READY_COVERAGE_GAP,
                "both atm_iv_30d and atm_iv_7d READY in same snapshot",
                int(iv7 is not None) + int(iv30 is not None), 2, latest_obs,
                "requires both atm_iv_7d and atm_iv_30d READY",
            )

        # IV Skew proxy on a single selected expiry (prefer 7d expiry, else 30d; never mix expiries)
        skew_exp = exp7 if (exp7 is not None and exp7 in qualifying_by_expiry) else (
            exp30 if (exp30 is not None and exp30 in qualifying_by_expiry) else None
        )
        if skew_exp is None:
            feats["iv_skew_proxy"] = _not_ready(
                "iv_skew_proxy", "options_iv", FEATURE_NOT_READY_COVERAGE_GAP,
                "comparable liquid OTM Put and Call in same selected expiry", 0, 2, latest_obs,
                "no qualifying target expiry available for skew",
            )
        else:
            m_lo, m_hi = OPT_SKEW_LOG_MONEYNESS_RANGE
            otm_puts = []
            otm_calls = []
            for r in qualifying_by_expiry[skew_exp]:
                k = float(r.values["strike"])
                u = float(r.values["underlying_price"])
                lm = math.log(k / u)
                if r.values["option_type"] == "P" and -m_hi <= lm <= -m_lo:
                    otm_puts.append((abs(lm), lm, r))
                elif r.values["option_type"] == "C" and m_lo <= lm <= m_hi:
                    otm_calls.append((abs(lm), lm, r))
            best_pair = None
            for ap, lmp, rp in otm_puts:
                for ac, lmc, rc in otm_calls:
                    asym = abs(ap - ac)
                    if asym <= OPT_SKEW_MAX_ASYMMETRY:
                        target_dist = abs(0.5 * (ap + ac) - 0.08)
                        cand = (asym, target_dist, rp.instrument, rc.instrument, lmp, lmc, rp, rc)
                        if best_pair is None or cand[:4] < best_pair[:4]:
                            best_pair = cand
            if best_pair is not None:
                asym, _, pname, cname, lmp, lmc, rp, rc = best_pair
                skew_val = float(rp.values["mark_iv"]) - float(rc.values["mark_iv"])
                feats["iv_skew_proxy"] = _ready(
                    "iv_skew_proxy", "options_iv", skew_val,
                    "comparable liquid OTM Put and Call in same selected expiry",
                    2, 2, latest_obs,
                    detail=f"expiry={stamp(skew_exp)} put_lm={lmp:.4f} call_lm={lmc:.4f} asym={asym:.4f} (put_iv - call_iv pts)",
                    lineage=(pname, cname),
                )
            else:
                feats["iv_skew_proxy"] = _not_ready(
                    "iv_skew_proxy", "options_iv", FEATURE_NOT_READY_COVERAGE_GAP,
                    "comparable liquid OTM Put and Call in same selected expiry",
                    int(bool(otm_puts)) + int(bool(otm_calls)), 2, latest_obs,
                    f"no comparable liquid OTM Put/Call pair in expiry {stamp(skew_exp)}",
                )

    # 3. Descriptive Variance Spread Proxy: annualized DVOL_dec^2 - 365 * lagged perp_rv_1d
    vs_lb = "READY dvol_level (annualized %) and READY lagged perp_rv_1d (288 x 5m returns, x365)"
    if dvol_level_fv.status == FEATURE_READY and perp_rv_1d.status == FEATURE_READY:
        iv_dec = float(dvol_level_fv.value) / 100.0
        iv_var_ann = iv_dec * iv_dec
        rv_1d_ann = float(perp_rv_1d.value) * CRYPTO_ANNUALIZATION_DAYS
        spread = iv_var_ann - rv_1d_ann
        lobs = max(int(dvol_level_fv.latest_observed_at), int(perp_rv_1d.latest_observed_at))
        feats["iv2_minus_lagged_rv_1d"] = _ready(
            "iv2_minus_lagged_rv_1d", "variance_spread", spread, vs_lb, 2, 2, lobs,
            detail=(
                f"descriptive variance-spread proxy only (NOT validated VRP): "
                f"annualized DVOL_dec^2={iv_var_ann:.6f} - 365*perp_rv_1d={rv_1d_ann:.6f}"
            ),
            lineage=dvol_level_fv.lineage + ("perp_rv_1d",),
        )
    else:
        statuses = {dvol_level_fv.status, perp_rv_1d.status}
        st = (
            FEATURE_NOT_READY_COVERAGE_GAP
            if FEATURE_NOT_READY_COVERAGE_GAP in statuses
            else FEATURE_NOT_READY_INSUFFICIENT_HISTORY
        )
        reasons = []
        if dvol_level_fv.status != FEATURE_READY:
            reasons.append(f"dvol_level={dvol_level_fv.status}")
        if perp_rv_1d.status != FEATURE_READY:
            reasons.append(f"perp_rv_1d={perp_rv_1d.status}")
        obs_candidates = [x for x in (dvol_level_fv.latest_observed_at, perp_rv_1d.latest_observed_at) if x is not None]
        feats["iv2_minus_lagged_rv_1d"] = _not_ready(
            "iv2_minus_lagged_rv_1d", "variance_spread", st, vs_lb,
            int(dvol_level_fv.status == FEATURE_READY) + int(perp_rv_1d.status == FEATURE_READY),
            2, max(obs_candidates) if obs_candidates else None,
            "; ".join(reasons),
        )

    return feats


def compute_features_as_of(dataset: PITDataset, decision_ms: int) -> FeatureSnapshot:
    """Compute all N1+N2 price-only, derivatives, DVOL, options IV, and variance-spread features strictly as-of decision_ms."""
    spot_feats, spot_bars = _compute_price_group(dataset, "spot_kline_5m", "spot", decision_ms)
    perp_feats, perp_bars = _compute_price_group(dataset, "um_kline_5m", "perp", decision_ms)
    deriv_feats = _compute_derivatives_group(dataset, decision_ms, spot_bars, perp_bars)
    deribit_feats = _compute_deribit_group(dataset, decision_ms, perp_feats["perp_rv_1d"])

    merged: dict[str, FeatureValue] = {}
    merged.update(spot_feats)
    merged.update(perp_feats)
    merged.update(deriv_feats)
    merged.update(deribit_feats)

    return FeatureSnapshot(
        decision_ms=decision_ms,
        evidence_root=dataset.evidence_root.name,
        config_sha256=dataset.config_sha256,
        features=merged,
    )
