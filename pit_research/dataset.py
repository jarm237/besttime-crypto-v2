"""Read-only canonical as-observed dataset builder over Native-PIT evidence roots.

Hard invariants:
- Opens manifest.db strictly read-only (?mode=ro) and never modifies raw evidence.
- Never uses exchange_event_time as availability time (availability = observed_at).
- Never promotes BACKFILLED records to native-PIT observations.
- Preserves all historical payload revisions append-only; never overwrites prior versions.
- Determines first_seen_at and revision_number from normalized per-observation payload
  semantics (not merely HTTP response hashes).
- Refuses to write derived outputs inside an evidence root.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
from typing import Any

from pit_collector.compression import decompress
from pit_collector.config import canonical, parse_stamp, stamp

NATIVE_ORIGINS = frozenset({"NATIVE_REALTIME", "NATIVE_LATE"})
FIVE_MIN_MS = 300_000
HISTORICAL_EVENT_STREAMS = frozenset({
    "spot_kline_5m",
    "um_kline_5m",
    "um_oi_hist5",
    "um_funding_settled",
})

# Diagnostic-only delayed-publication thresholds (never alter observed_at).
DELAY_THRESHOLD_MS = {
    "um_oi_hist5": 60_000,
    "spot_kline_5m": 4_200_000,  # > 70m after bar close
    "um_kline_5m": 4_200_000,
    "um_funding_settled": 4_200_000,
    "deribit_dvol_btc": 420_000,
}

_DERIBIT_MONTHS = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}
_DERIBIT_OPT_RE = re.compile(r"^([A-Z]+)-(\d{1,2})([A-Z]{3})(\d{2})-(\d+(?:d\d+)?)-([CP])$")


def parse_deribit_option_name(name: Any) -> dict[str, Any] | None:
    """Parse documented Deribit option name (e.g. BTC-25DEC26-50000-C); return None if malformed."""
    if not isinstance(name, str):
        return None
    m = _DERIBIT_OPT_RE.match(name.strip())
    if not m:
        return None
    currency, day_s, mon_s, yr_s, strike_s, opt_type = m.groups()
    month = _DERIBIT_MONTHS.get(mon_s)
    if month is None:
        return None
    try:
        expiry_dt = datetime(2000 + int(yr_s), month, int(day_s), 8, 0, 0, tzinfo=timezone.utc)
        strike = float(strike_s.replace("d", "."))
    except ValueError:
        return None
    if not math.isfinite(strike) or strike <= 0.0:
        return None
    expiry_ms = int(expiry_dt.timestamp() * 1000)
    return {
        "currency": currency,
        "expiry_ms": expiry_ms,
        "expiry_utc": stamp(expiry_ms),
        "strike": strike,
        "option_type": opt_type,
    }


def _dvol_resolution_seconds(res_value: Any) -> int:
    if isinstance(res_value, int) and res_value > 0:
        return res_value
    if isinstance(res_value, str):
        s = res_value.strip().upper()
        if s == "1D":
            return 86_400
        if s.isdigit() and int(s) > 0:
            return int(s)
    return 60


@dataclass(frozen=True)
class ObservationRecord:
    source: str
    stream_id: str
    instrument: str
    observation_key: str
    exchange_event_time: int | None
    observed_at: int
    capture_id: str
    raw_payload_sha256: str | None
    scheduled_slot_ms: int
    capture_status: str
    capture_origin: str
    first_seen_at: int
    revision_number: int
    schema_fingerprint: str | None
    data_quality_flags: tuple[str, ...]
    semantic_payload_sha256: str | None
    values: dict[str, Any]

    @property
    def is_native(self) -> bool:
        return self.capture_origin in NATIVE_ORIGINS

    @property
    def is_success(self) -> bool:
        return self.capture_status == "SUCCESS"

    @property
    def is_finalized(self) -> bool:
        return "IN_PROGRESS_BAR" not in self.data_quality_flags

    @property
    def is_pre_activation_lookback(self) -> bool:
        return "PRE_ACTIVATION_LOOKBACK" in self.data_quality_flags

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["data_quality_flags"] = list(self.data_quality_flags)
        d["observed_at_utc"] = stamp(self.observed_at)
        d["first_seen_at_utc"] = stamp(self.first_seen_at)
        d["exchange_event_time_utc"] = (
            stamp(self.exchange_event_time) if self.exchange_event_time is not None else None
        )
        return d


@dataclass(frozen=True)
class PITDataset:
    evidence_root: Path
    activation_ms_by_stream: dict[str, int]
    config_sha256: str | None
    records: tuple[ObservationRecord, ...]

    def as_of(
        self,
        decision_ms: int,
        *,
        stream_id: str | None = None,
        native_only: bool = True,
        success_only: bool = True,
        finalized_only: bool = True,
        include_pre_activation: bool = True,
        deduplicate_exact_repeats: bool = True,
        latest_revision_only: bool = False,
    ) -> list[ObservationRecord]:
        """Return strictly PIT-available observations with observed_at <= decision_ms."""
        filtered: list[ObservationRecord] = []
        for rec in self.records:
            if rec.observed_at > decision_ms:
                continue
            if stream_id is not None and rec.stream_id != stream_id:
                continue
            if native_only and not rec.is_native:
                continue
            if success_only and not rec.is_success:
                continue
            if finalized_only and not rec.is_finalized:
                continue
            if not include_pre_activation and rec.is_pre_activation_lookback:
                continue
            if deduplicate_exact_repeats and "DUPLICATE_OBSERVATION" in rec.data_quality_flags:
                continue
            filtered.append(rec)
        if not latest_revision_only:
            return filtered
        latest_by_key: dict[str, ObservationRecord] = {}
        for rec in filtered:
            prev = latest_by_key.get(rec.observation_key)
            if prev is None or (rec.observed_at, rec.capture_id) >= (prev.observed_at, prev.capture_id):
                latest_by_key[rec.observation_key] = rec
        return sorted(latest_by_key.values(), key=lambda r: (r.exchange_event_time or r.observed_at, r.observed_at, r.capture_id))

    def missing_5m_candle_intervals(
        self,
        stream_id: str,
        decision_ms: int,
        *,
        native_only: bool = True,
    ) -> list[dict[str, Any]]:
        """Identify contiguous missing 5m bar open_time intervals between earliest and latest observed bars."""
        recs = self.as_of(
            decision_ms,
            stream_id=stream_id,
            native_only=native_only,
            success_only=True,
            finalized_only=True,
            latest_revision_only=True,
        )
        opens = sorted({int(r.values["open_time_ms"]) for r in recs if "open_time_ms" in r.values})
        if len(opens) < 2:
            return []
        present = set(opens)
        missing_bars = [t for t in range(opens[0], opens[-1] + 1, FIVE_MIN_MS) if t not in present]
        if not missing_bars:
            return []
        intervals: list[dict[str, Any]] = []
        start = prev = missing_bars[0]
        count = 1
        for t in missing_bars[1:]:
            if t == prev + FIVE_MIN_MS:
                prev = t
                count += 1
            else:
                intervals.append({
                    "start_open_ms": start,
                    "end_open_ms": prev,
                    "start_open_utc": stamp(start),
                    "end_open_utc": stamp(prev),
                    "missing_bar_count": count,
                })
                start = prev = t
                count = 1
        intervals.append({
            "start_open_ms": start,
            "end_open_ms": prev,
            "start_open_utc": stamp(start),
            "end_open_utc": stamp(prev),
            "missing_bar_count": count,
        })
        return intervals


def _open_readonly_db(root: Path) -> sqlite3.Connection:
    db_path = (root / "manifest.db").resolve()
    if not db_path.is_file():
        raise FileNotFoundError(f"Missing manifest.db under {root}")
    conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _read_verified_blob(root: Path, rel_path: str, expected_sha256: str) -> bytes:
    blob_path = root / rel_path
    raw = decompress(blob_path.read_bytes())
    actual = hashlib.sha256(raw).hexdigest()
    if actual != expected_sha256:
        raise IOError(f"Blob SHA-256 mismatch for {rel_path}: {actual} != {expected_sha256}")
    return raw


def _semantic_hash(payload: dict[str, Any]) -> str:
    return hashlib.sha256(canonical(payload)).hexdigest()


def _parse_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _extract_observations(
    row: sqlite3.Row,
    parsed: Any,
) -> list[tuple[str, str, int | None, dict[str, Any], list[str]]]:
    """Return list of (instrument, observation_key, exchange_event_time, semantic_values, extra_flags)."""
    sid = row["stream_id"]
    req_start = row["request_started_ms"]
    out: list[tuple[str, str, int | None, dict[str, Any], list[str]]] = []

    if sid in ("spot_kline_5m", "um_kline_5m") and isinstance(parsed, list):
        for k in parsed:
            if not (isinstance(k, list) and len(k) >= 11 and isinstance(k[0], int) and isinstance(k[6], int)):
                continue
            open_ms, close_ms = int(k[0]), int(k[6])
            flags: list[str] = []
            if req_start is None or close_ms >= req_start:
                flags.append("IN_PROGRESS_BAR")
            vals = {
                "open_time_ms": open_ms,
                "close_time_ms": close_ms,
                "open": float(k[1]),
                "high": float(k[2]),
                "low": float(k[3]),
                "close": float(k[4]),
                "volume": float(k[5]),
                "quote_volume": float(k[7]),
                "trade_count": int(k[8]),
                "taker_buy_base_volume": float(k[9]),
                "taker_buy_quote_volume": float(k[10]),
            }
            out.append(("BTCUSDT", f"{sid}:BTCUSDT:{open_ms}", close_ms, vals, flags))
        return out

    if sid == "um_oi_hist5" and isinstance(parsed, list):
        for pt in parsed:
            if not isinstance(pt, dict) or type(pt.get("timestamp")) is not int:
                continue
            sym = str(pt.get("symbol", "BTCUSDT"))
            ts = int(pt["timestamp"])
            vals = {
                "symbol": sym,
                "timestamp_ms": ts,
                "sum_open_interest": _parse_float(pt.get("sumOpenInterest")),
                "sum_open_interest_value": _parse_float(pt.get("sumOpenInterestValue")),
                "cmc_circulating_supply": _parse_float(pt.get("CMCCirculatingSupply")),
            }
            out.append((sym, f"{sid}:{sym}:{ts}", ts, vals, []))
        return out

    if sid == "um_oi_now" and isinstance(parsed, dict):
        sym = str(parsed.get("symbol", "BTCUSDT"))
        ev = parsed.get("time") if type(parsed.get("time")) is int else None
        key_ts = ev if ev is not None else row["scheduled_slot_ms"]
        vals = {
            "symbol": sym,
            "open_interest": _parse_float(parsed.get("openInterest")),
            "time_ms": ev,
        }
        out.append((sym, f"{sid}:{sym}:{key_ts}", ev, vals, []))
        return out

    if sid == "um_premium" and isinstance(parsed, dict):
        sym = str(parsed.get("symbol", "BTCUSDT"))
        ev = parsed.get("time") if type(parsed.get("time")) is int else None
        key_ts = ev if ev is not None else row["scheduled_slot_ms"]
        vals = {
            "symbol": sym,
            "mark_price": _parse_float(parsed.get("markPrice")),
            "index_price": _parse_float(parsed.get("indexPrice")),
            "estimated_settle_price": _parse_float(parsed.get("estimatedSettlePrice")),
            "last_funding_rate": _parse_float(parsed.get("lastFundingRate")),
            "interest_rate": _parse_float(parsed.get("interestRate")),
            "next_funding_time_ms": parsed.get("nextFundingTime"),
            "time_ms": ev,
        }
        out.append((sym, f"{sid}:{sym}:{key_ts}", ev, vals, []))
        return out

    if sid == "um_funding_settled" and isinstance(parsed, list):
        for pt in parsed:
            if not isinstance(pt, dict) or type(pt.get("fundingTime")) is not int:
                continue
            sym = str(pt.get("symbol", "BTCUSDT"))
            ft = int(pt["fundingTime"])
            vals = {
                "symbol": sym,
                "funding_time_ms": ft,
                "funding_rate": _parse_float(pt.get("fundingRate")),
                "mark_price": _parse_float(pt.get("markPrice")),
                "rate_type": pt.get("rateType"),
            }
            out.append((sym, f"{sid}:{sym}:{ft}", ft, vals, []))
        return out

    if sid == "um_funding_config" and isinstance(parsed, list):
        btc_entries = [x for x in parsed if isinstance(x, dict) and x.get("symbol") == "BTCUSDT"]
        if btc_entries:
            pt = btc_entries[0]
            ev = pt.get("updateTime") if type(pt.get("updateTime")) is int else None
            vals = {
                "symbol": "BTCUSDT",
                "adjusted_funding_rate_cap": _parse_float(pt.get("adjustedFundingRateCap")),
                "adjusted_funding_rate_floor": _parse_float(pt.get("adjustedFundingRateFloor")),
                "funding_interval_hours": pt.get("fundingIntervalHours"),
                "disclaimer": pt.get("disclaimer"),
                "update_time_ms": ev,
                "total_symbols_in_response": len(parsed),
            }
            out.append(("BTCUSDT", f"{sid}:BTCUSDT", ev, vals, []))
        else:
            vals = {"symbol": "BTCUSDT", "present": False, "total_symbols_in_response": len(parsed)}
            out.append(("BTCUSDT", f"{sid}:BTCUSDT", None, vals, ["SYMBOL_ABSENT_IN_FUNDING_INFO"]))
        return out

    if sid == "um_exchange_info" and isinstance(parsed, dict):
        ev = parsed.get("serverTime") if type(parsed.get("serverTime")) is int else None
        symbols = parsed.get("symbols") or []
        btc = next((x for x in symbols if isinstance(x, dict) and x.get("symbol") == "BTCUSDT"), None)
        if btc is not None:
            vals = {
                "symbol": "BTCUSDT",
                "status": btc.get("status"),
                "contract_type": btc.get("contractType"),
                "price_precision": btc.get("pricePrecision"),
                "quantity_precision": btc.get("quantityPrecision"),
                "filters": btc.get("filters"),
                "symbols_count": len(symbols),
            }
            out.append(("BTCUSDT", f"{sid}:BTCUSDT", ev, vals, []))
        else:
            vals = {"symbol": "BTCUSDT", "present": False, "symbols_count": len(symbols)}
            out.append(("BTCUSDT", f"{sid}:BTCUSDT", ev, vals, ["SYMBOL_ABSENT_IN_EXCHANGE_INFO"]))
        return out

    if sid == "um_clock" and isinstance(parsed, dict):
        st = parsed.get("serverTime") if type(parsed.get("serverTime")) is int else None
        key_ts = st if st is not None else row["scheduled_slot_ms"]
        vals = {"server_time_ms": st, "rtt_ms": row["rtt_ms"]}
        out.append(("EXCHANGE_CLOCK", f"{sid}:EXCHANGE_CLOCK:{key_ts}", st, vals, []))
        return out

    if sid == "deribit_dvol_btc" and isinstance(parsed, dict):
        res_obj = parsed.get("result")
        if not isinstance(res_obj, dict) or not isinstance(res_obj.get("data"), list):
            return out
        req_params = {}
        if row["request_params_json"]:
            try:
                req_params = json.loads(row["request_params_json"])
            except (json.JSONDecodeError, TypeError):
                req_params = {}
        currency = str(req_params.get("currency", "BTC"))
        resolution_s = _dvol_resolution_seconds(req_params.get("resolution", "60"))
        continuation = res_obj.get("continuation")
        for item in res_obj["data"]:
            if not (isinstance(item, list) and len(item) >= 5 and type(item[0]) is int):
                continue
            open_ms = int(item[0])
            close_ms = open_ms + resolution_s * 1000 - 1
            o, h, l, c = (_parse_float(item[i]) for i in (1, 2, 3, 4))
            if None in (o, h, l, c):
                continue
            flags = []
            if req_start is None or close_ms >= req_start:
                flags.append("IN_PROGRESS_BAR")
            vals = {
                "currency": currency,
                "resolution_s": resolution_s,
                "open_time_ms": open_ms,
                "close_time_ms": close_ms,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "continuation": continuation,
            }
            out.append((currency, f"{sid}:{currency}:{resolution_s}:{open_ms}", close_ms, vals, flags))
        return out

    if sid == "deribit_opt_summary_btc" and isinstance(parsed, dict):
        res_list = parsed.get("result")
        if not isinstance(res_list, list):
            return out
        for idx, item in enumerate(res_list):
            if not isinstance(item, dict):
                continue
            raw_name = item.get("instrument_name")
            inst_name = str(raw_name) if isinstance(raw_name, str) and raw_name.strip() else f"MALFORMED_{idx}"
            parsed_id = parse_deribit_option_name(raw_name)
            flags = []
            if parsed_id is None or parsed_id["currency"] != "BTC":
                flags.append("MALFORMED_INSTRUMENT_ID")
                expiry_ms = expiry_utc = strike = opt_type = None
                currency = parsed_id["currency"] if parsed_id is not None else None
            else:
                currency = parsed_id["currency"]
                expiry_ms = parsed_id["expiry_ms"]
                expiry_utc = parsed_id["expiry_utc"]
                strike = parsed_id["strike"]
                opt_type = parsed_id["option_type"]

            mark_iv = _parse_float(item.get("mark_iv"))
            bid_price = _parse_float(item.get("bid_price"))
            ask_price = _parse_float(item.get("ask_price"))
            mark_price = _parse_float(item.get("mark_price"))
            mid_price = _parse_float(item.get("mid_price"))
            underlying_price = _parse_float(item.get("underlying_price"))
            open_interest = _parse_float(item.get("open_interest"))
            creation_ts = item.get("creation_timestamp") if type(item.get("creation_timestamp")) is int else None

            if mark_iv is None or mark_iv <= 0.0:
                flags.append("MISSING_OR_INVALID_MARK_IV")
            if bid_price is None or ask_price is None or bid_price <= 0.0 or ask_price <= 0.0:
                flags.append("MISSING_BID_ASK")
            elif ask_price < bid_price:
                flags.append("CROSSED_QUOTE")
            if open_interest is None or open_interest <= 0.0:
                flags.append("ZERO_OPEN_INTEREST")

            vals = {
                "instrument_name": inst_name,
                "currency": currency,
                "expiry_ms": expiry_ms,
                "expiry_utc": expiry_utc,
                "strike": strike,
                "option_type": opt_type,
                "mark_iv": mark_iv,
                "bid_price": bid_price,
                "ask_price": ask_price,
                "mark_price": mark_price,
                "mid_price": mid_price,
                "underlying_price": underlying_price,
                "underlying_index": item.get("underlying_index"),
                "open_interest": open_interest,
                "volume": _parse_float(item.get("volume")),
                "volume_usd": _parse_float(item.get("volume_usd")),
                "last": _parse_float(item.get("last")),
                "high": _parse_float(item.get("high")),
                "low": _parse_float(item.get("low")),
                "interest_rate": _parse_float(item.get("interest_rate")),
                "estimated_delivery_price": _parse_float(item.get("estimated_delivery_price")),
                "quote_currency": item.get("quote_currency"),
                "base_currency": item.get("base_currency"),
                "creation_timestamp": creation_ts,
            }
            # Preserve any additional fields returned by Deribit without loss.
            known_keys = {
                "instrument_name", "mark_iv", "bid_price", "ask_price", "mark_price",
                "mid_price", "underlying_price", "underlying_index", "open_interest",
                "volume", "volume_usd", "last", "high", "low", "interest_rate",
                "estimated_delivery_price", "quote_currency", "base_currency",
                "creation_timestamp",
            }
            extra = {k: v for k, v in item.items() if k not in known_keys}
            if extra:
                vals["extra_fields"] = extra
            out.append((inst_name, f"{sid}:{inst_name}:{row['scheduled_slot_ms']}", creation_ts, vals, flags))
        return out

    return out


def build_dataset(
    evidence_root: Path | str,
    *,
    include_backfilled: bool = False,
    include_non_success: bool = True,
    verify_blobs: bool = True,
) -> PITDataset:
    """Build canonical as-observed dataset strictly read-only from manifest.db + raw blobs."""
    root = Path(evidence_root).resolve()
    activation_ms_by_stream: dict[str, int] = {}
    config_sha: str | None = None
    streams_file = root / "streams.json"
    if streams_file.is_file():
        cfg_data = json.loads(streams_file.read_text("utf-8"))
        config_sha = hashlib.sha256(canonical(cfg_data)).hexdigest()
        for item in cfg_data.get("streams", []):
            if item.get("active_from_utc"):
                activation_ms_by_stream[item["stream_id"]] = parse_stamp(item["active_from_utc"])

    conn = _open_readonly_db(root)
    try:
        rows = conn.execute(
            """SELECT capture_id, config_sha256, stream_id, source, request_params_json,
                      scheduled_slot_ms, attempt_no, capture_origin, capture_status,
                      request_started_ms, response_received_ms, rtt_ms, http_status,
                      exchange_event_ms, raw_payload_sha256, raw_blob_path,
                      schema_fingerprint, schema_drift_detected, error_class, inserted_ms
               FROM captures
               ORDER BY COALESCE(response_received_ms, inserted_ms) ASC, capture_id ASC"""
        ).fetchall()
    finally:
        conn.close()

    # Semantic first-seen and revision tracking per observation_key (ordered strictly by observed_at).
    # Maps observation_key -> (first_seen_at, current_revision_no, last_semantic_hash)
    native_state: dict[str, tuple[int, int, str]] = {}
    backfill_state: dict[str, tuple[int, int, str]] = {}
    records: list[ObservationRecord] = []

    for row in rows:
        origin = row["capture_origin"]
        status = row["capture_status"]
        if origin == "BACKFILLED" and not include_backfilled:
            continue

        if status != "SUCCESS":
            if not include_non_success:
                continue
            obs_at = row["response_received_ms"] if row["response_received_ms"] is not None else row["inserted_ms"]
            flags = [f"CAPTURE_{status}"]
            if origin == "BACKFILLED":
                flags.append("BACKFILLED_NOT_NATIVE_PIT")
            elif origin == "NATIVE_LATE":
                flags.append("NATIVE_LATE")
            if status == "MISSING_CAPTURE":
                flags.append("MISSING_CAPTURE")
            inst = "EXCHANGE_CLOCK" if row["stream_id"] == "um_clock" else "BTCUSDT"
            key = f"{row['stream_id']}:slot:{row['scheduled_slot_ms']}:attempt:{row['attempt_no']}:{origin}"
            records.append(
                ObservationRecord(
                    source=row["source"],
                    stream_id=row["stream_id"],
                    instrument=inst,
                    observation_key=key,
                    exchange_event_time=None,
                    observed_at=int(obs_at),
                    capture_id=row["capture_id"],
                    raw_payload_sha256=row["raw_payload_sha256"],
                    scheduled_slot_ms=int(row["scheduled_slot_ms"]),
                    capture_status=status,
                    capture_origin=origin,
                    first_seen_at=int(obs_at),
                    revision_number=0,
                    schema_fingerprint=row["schema_fingerprint"],
                    data_quality_flags=tuple(sorted(set(flags))),
                    semantic_payload_sha256=None,
                    values={
                        "attempt_no": int(row["attempt_no"]),
                        "http_status": row["http_status"],
                        "error_class": row["error_class"],
                        "rtt_ms": row["rtt_ms"],
                    },
                )
            )
            continue

        if row["response_received_ms"] is None or row["raw_blob_path"] is None or row["raw_payload_sha256"] is None:
            continue
        obs_at = int(row["response_received_ms"])
        if verify_blobs:
            raw_bytes = _read_verified_blob(root, row["raw_blob_path"], row["raw_payload_sha256"])
        else:
            raw_bytes = decompress((root / row["raw_blob_path"]).read_bytes())
        parsed = json.loads(raw_bytes)
        extracted = _extract_observations(row, parsed)

        act_ms = activation_ms_by_stream.get(row["stream_id"])
        tracker = native_state if origin in NATIVE_ORIGINS else backfill_state

        for inst, obs_key, event_ms, sem_vals, extra_flags in extracted:
            flags = list(extra_flags)
            if origin == "NATIVE_LATE":
                flags.append("NATIVE_LATE")
            elif origin == "BACKFILLED":
                flags.append("BACKFILLED_NOT_NATIVE_PIT")
            if row["schema_drift_detected"] == 1:
                flags.append("SCHEMA_DRIFT")
            if (
                row["stream_id"] in HISTORICAL_EVENT_STREAMS
                and act_ms is not None
                and event_ms is not None
                and event_ms < act_ms
            ):
                flags.append("PRE_ACTIVATION_LOOKBACK")
            delay_thresh = DELAY_THRESHOLD_MS.get(row["stream_id"])
            if (
                delay_thresh is not None
                and event_ms is not None
                and "IN_PROGRESS_BAR" not in flags
                and "PRE_ACTIVATION_LOOKBACK" not in flags
                and (obs_at - event_ms) > delay_thresh
            ):
                flags.append("DELAYED_PUBLICATION")

            # Exclude pagination cursor `continuation` from candle semantic hash so
            # identical DVOL candles across different query windows are duplicates, not revisions.
            if row["stream_id"] == "deribit_dvol_btc":
                sem_hash = _semantic_hash({k: v for k, v in sem_vals.items() if k != "continuation"})
            else:
                sem_hash = _semantic_hash(sem_vals)
            # Track semantic first-seen and revisions separately for finalized vs in-progress bars
            # so an unclosed candle later finalizing does not pollute finalized first-seen semantics.
            track_key = f"{obs_key}:in_progress" if "IN_PROGRESS_BAR" in flags else obs_key
            prev = tracker.get(track_key)
            if prev is None:
                first_seen = obs_at
                rev_no = 0
                tracker[track_key] = (first_seen, rev_no, sem_hash)
            else:
                first_seen, prev_rev, prev_hash = prev
                if sem_hash == prev_hash:
                    rev_no = prev_rev
                    flags.append("DUPLICATE_OBSERVATION")
                else:
                    rev_no = prev_rev + 1
                    flags.append("PAYLOAD_REVISION")
                    tracker[track_key] = (first_seen, rev_no, sem_hash)

            records.append(
                ObservationRecord(
                    source=row["source"],
                    stream_id=row["stream_id"],
                    instrument=inst,
                    observation_key=obs_key,
                    exchange_event_time=event_ms,
                    observed_at=obs_at,
                    capture_id=row["capture_id"],
                    raw_payload_sha256=row["raw_payload_sha256"],
                    scheduled_slot_ms=int(row["scheduled_slot_ms"]),
                    capture_status=status,
                    capture_origin=origin,
                    first_seen_at=first_seen,
                    revision_number=rev_no,
                    schema_fingerprint=row["schema_fingerprint"],
                    data_quality_flags=tuple(sorted(set(flags))),
                    semantic_payload_sha256=sem_hash,
                    values=sem_vals,
                )
            )

    return PITDataset(
        evidence_root=root,
        activation_ms_by_stream=activation_ms_by_stream,
        config_sha256=config_sha,
        records=tuple(records),
    )


def export_dataset_sample(
    dataset: PITDataset,
    output_dir: Path | str,
    *,
    decision_ms: int | None = None,
    feature_snapshot: dict[str, Any] | None = None,
    deduplicate_exact_repeats: bool = True,
) -> dict[str, Any]:
    """Write derived canonical observations + metadata JSONL strictly outside evidence_root."""
    out = Path(output_dir).resolve()
    ev = dataset.evidence_root.resolve()
    containing_evidence_root = next(
        (
            parent
            for parent in (out, *out.parents)
            if (parent / "manifest.db").is_file()
            and (parent / "streams.json").is_file()
        ),
        None,
    )
    if out == ev or ev in out.parents or containing_evidence_root is not None:
        raise ValueError("Derived outputs must be written outside all raw evidence roots")
    out.mkdir(parents=True, exist_ok=True)

    rows = [
        r for r in dataset.records
        if (decision_ms is None or r.observed_at <= decision_ms)
        and (not deduplicate_exact_repeats or "DUPLICATE_OBSERVATION" not in r.data_quality_flags)
    ]

    obs_path = out / "canonical_observations.jsonl"
    obs_bytes = b"".join(canonical(r.to_dict()) + b"\n" for r in rows)
    obs_path.write_bytes(obs_bytes)
    obs_sha = hashlib.sha256(obs_bytes).hexdigest()

    meta: dict[str, Any] = {
        "schema_version": "pit-research-n2-1.0",
        "evidence_root_name": dataset.evidence_root.name,
        "config_sha256": dataset.config_sha256,
        "decision_ms": decision_ms,
        "decision_utc": stamp(decision_ms) if decision_ms is not None else None,
        "deduplicate_exact_repeats": deduplicate_exact_repeats,
        "exported_observation_count": len(rows),
        "canonical_observations_sha256": obs_sha,
        "canonical_observations_bytes": len(obs_bytes),
    }

    if feature_snapshot is not None:
        feat_path = out / "feature_snapshot.json"
        feat_bytes = (json.dumps(feature_snapshot, indent=2, sort_keys=True) + "\n").encode("utf-8")
        feat_path.write_bytes(feat_bytes)
        meta["feature_snapshot_sha256"] = hashlib.sha256(feat_bytes).hexdigest()

    meta_path = out / "dataset_manifest.json"
    meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return meta
