"""N5 Historical Binance 5m Archive Adapter & DEV Baseline Evaluator.

Minimal, auditable adapter converting official `https://data.binance.vision`
BTCUSDT 5m monthly ZIP archives (USD-M Perpetual and Spot) into `pit_research`
`PITDataset` contracts strictly labeled `HISTORICAL_NON_NATIVE_PIT_DEV`.

Hard invariants:
- Never modifies or writes inside any native-PIT evidence root.
- Rejects 2024-2026 archives by default to prevent touching burned/QUASI_OOS periods.
- Verifies official `.CHECKSUM` SHA-256 digests before reading ZIP payloads.
- Rejects unexpected timestamp units (seconds, microseconds, nanoseconds).
- Never interpolates or fills missing 5m bars; preserves all gap/duplicate evidence.
- Keeps historical assumed availability strictly separate from native `response_received_ms`.
- Evaluates fixed N3 baselines (B0-B5) on DEV folds without tuning, p-values, or OOS claims.
"""
from __future__ import annotations

import calendar
import csv
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path
from typing import Any, Sequence
import zipfile

import httpx

from pit_collector.config import canonical, stamp
from .baselines import (
    DEFAULT_FORECAST_FLOOR,
    EWMAModel,
    ForecastPrediction,
    MODEL_REGISTRY,
    evaluate_forecasts,
)
from .dataset import FIVE_MIN_MS, ObservationRecord, PITDataset
from .features import FEATURE_READY
from .targets import (
    BARS_PER_DAY,
    DAY_MS,
    ForecastRow,
    PROVENANCE_HISTORICAL_DEV,
    build_forecast_panel,
    purged_chronological_split,
)

BINANCE_VISION_BASE_URL = "https://data.binance.vision"
HOUR_MS = 3_600_000
N5_DECISION_OFFSET_MS = FIVE_MIN_MS  # 00:05:00.000Z matching N4ResearchContract
DEV_MAX_ALLOWED_YEAR_MONTH = (2023, 12)  # Hard guard: never download/use 2024-2026 for DEV

# Conservative engineering availability assumption mirroring native hourly collector schedule:
# Spot klines captured at :01:05Z, UM Perp klines captured at :01:15Z.
# Distinct from actual native `response_received_ms`.
HISTORICAL_AVAILABILITY_MODEL = "HOURLY_COLLECTOR_SCHEDULE_MIRROR_CONSERVATIVE"
HISTORICAL_ASSUMED_OFFSET_MS: dict[str, int] = {
    "spot_kline_5m": 65_000,
    "um_kline_5m": 75_000,
}

# Valid epoch millisecond bounds: [2017-01-01T00:00:00Z .. 2035-01-01T00:00:00Z]
MIN_VALID_EPOCH_MS = 1_483_228_800_000
MAX_VALID_EPOCH_MS = 2_051_222_400_000

HISTORICAL_DATA_QUALITY_FLAGS = (
    "BACKFILLED_NOT_NATIVE_PIT",
    "HISTORICAL_ASSUMED_AVAILABILITY_NOT_NATIVE_OBSERVED",
)


def historical_assumed_available_at_ms(close_time_ms: int, stream_id: str) -> int:
    """Compute conservative historical availability assumption (NOT native observation time).

    Mirrors native hourly kline collection at :01:05Z (Spot) / :01:15Z (UM Perp):
    a 5m bar closing at `23:59:59.999Z` becomes available at `00:01:05Z` / `00:01:15Z`;
    a 5m bar closing at `00:04:59.999Z` becomes available at `01:01:05Z` / `01:01:15Z`.
    """
    if stream_id not in HISTORICAL_ASSUMED_OFFSET_MS:
        raise ValueError(f"Unsupported historical kline stream_id: {stream_id}")
    next_hour_ms = ((close_time_ms // HOUR_MS) + 1) * HOUR_MS
    return next_hour_ms + HISTORICAL_ASSUMED_OFFSET_MS[stream_id]


def iter_year_months(start_ym: tuple[int, int], end_ym: tuple[int, int]) -> list[tuple[int, int]]:
    """Return inclusive chronological list of (year, month) tuples."""
    if start_ym > end_ym:
        raise ValueError(f"start_ym {start_ym} > end_ym {end_ym}")
    y, m = start_ym
    out: list[tuple[int, int]] = []
    while (y, m) <= end_ym:
        out.append((y, m))
        m += 1
        if m > 12:
            m = 1
            y += 1
    return out


def month_bounds_utc_ms(year: int, month: int) -> tuple[int, int, int]:
    """Return (month_start_ms, next_month_start_ms, expected_5m_bar_count)."""
    days = calendar.monthrange(year, month)[1]
    start = int(datetime(year, month, 1, tzinfo=timezone.utc).timestamp() * 1000)
    end = start + days * DAY_MS
    return start, end, days * BARS_PER_DAY


def build_binance_monthly_urls(
    stream_id: str,
    year: int,
    month: int,
    *,
    symbol: str = "BTCUSDT",
    base_url: str = BINANCE_VISION_BASE_URL,
) -> tuple[str, str, str]:
    """Return (zip_url, checksum_url, filename) for official Binance Vision monthly 5m archive."""
    if stream_id == "um_kline_5m":
        market_prefix = "data/futures/um/monthly/klines"
    elif stream_id == "spot_kline_5m":
        market_prefix = "data/spot/monthly/klines"
    else:
        raise ValueError(f"Unsupported stream_id: {stream_id}")
    fname = f"{symbol}-5m-{year:04d}-{month:02d}.zip"
    zip_url = f"{base_url.rstrip('/')}/{market_prefix}/{symbol}/5m/{fname}"
    return zip_url, f"{zip_url}.CHECKSUM", fname


def _guard_outside_evidence_roots(target_dir: Path, forbidden_evidence_roots: Sequence[Path | str]) -> None:
    resolved = target_dir.resolve()
    for root in forbidden_evidence_roots:
        ev = Path(root).resolve()
        if resolved == ev or ev in resolved.parents:
            raise ValueError(f"Historical DEV path {resolved} cannot reside inside native-PIT evidence root {ev}")


def parse_official_checksum(checksum_text: str) -> tuple[str, str | None]:
    """Parse Binance `.CHECKSUM` text `<64-hex-sha256>  <filename>`."""
    for raw_line in checksum_text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split()
        digest = parts[0].lower()
        if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError(f"Malformed SHA-256 digest in checksum file: {line!r}")
        filename = parts[1] if len(parts) > 1 else None
        return digest, filename
    raise ValueError("Empty checksum file")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_archive_checksum(zip_path: Path, checksum_path: Path) -> dict[str, Any]:
    """Verify ZIP archive SHA-256 against official `.CHECKSUM`; fails closed on mismatch."""
    if not zip_path.exists():
        raise FileNotFoundError(f"Missing ZIP archive: {zip_path}")
    if not checksum_path.exists():
        raise FileNotFoundError(f"Missing official checksum file: {checksum_path}")
    expected_sha, listed_name = parse_official_checksum(checksum_path.read_text(encoding="utf-8"))
    if listed_name is not None and Path(listed_name).name != zip_path.name:
        raise ValueError(f"Checksum filename mismatch: listed {listed_name!r}, actual {zip_path.name!r}")
    actual_sha = sha256_file(zip_path)
    if actual_sha != expected_sha:
        raise ValueError(
            f"Official SHA-256 checksum mismatch for {zip_path.name}: expected {expected_sha}, got {actual_sha}"
        )
    return {
        "filename": zip_path.name,
        "byte_size": zip_path.stat().st_size,
        "official_checksum_sha256": expected_sha,
        "computed_zip_sha256": actual_sha,
        "checksum_verified": True,
    }


def validate_epoch_ms(raw_value: str, field_name: str = "open_time") -> int:
    """Strictly validate 13-digit epoch millisecond timestamp; reject s/us/ns units."""
    s = raw_value.strip()
    if not s or (s[0] == "-" or not s.isdigit()):
        raise ValueError(f"Non-integer timestamp for {field_name}: {raw_value!r}")
    val = int(s)
    if len(s) <= 10 or val < 10_000_000_000:
        raise ValueError(f"Unexpected timestamp unit (looks like seconds, expected ms) for {field_name}: {raw_value!r}")
    if len(s) >= 16 or val >= 10_000_000_000_000:
        raise ValueError(
            f"Unexpected timestamp unit (looks like microseconds/nanoseconds, expected ms) for {field_name}: {raw_value!r}"
        )
    if val < MIN_VALID_EPOCH_MS or val > MAX_VALID_EPOCH_MS:
        raise ValueError(f"Epoch ms out of valid range [2017..2035] for {field_name}: {val}")
    return val


@dataclass(frozen=True)
class ArchiveProvenanceRecord:
    stream_id: str
    source: str
    symbol: str
    year: int
    month: int
    filename: str
    zip_url: str
    checksum_url: str
    local_zip_path: str
    local_checksum_path: str
    downloaded_at_utc: str
    byte_size: int
    official_checksum_sha256: str
    computed_zip_sha256: str
    checksum_verified: bool
    reused_cached_verified: bool
    source_provenance: str = PROVENANCE_HISTORICAL_DEV

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def download_monthly_archives(
    stream_id: str,
    year_months: Sequence[tuple[int, int]],
    archive_dir: Path | str,
    *,
    symbol: str = "BTCUSDT",
    max_allowed_year_month: tuple[int, int] | None = DEV_MAX_ALLOWED_YEAR_MONTH,
    forbidden_evidence_roots: Sequence[Path | str] = (),
    timeout_s: float = 60.0,
    client: httpx.Client | None = None,
) -> list[ArchiveProvenanceRecord]:
    """Download and SHA-256 verify official Binance Vision monthly 5m ZIP archives."""
    if stream_id not in ("um_kline_5m", "spot_kline_5m"):
        raise ValueError(f"Unsupported stream_id: {stream_id}")
    source = "binance_um" if stream_id == "um_kline_5m" else "binance_spot"
    out_dir = Path(archive_dir)
    _guard_outside_evidence_roots(out_dir, forbidden_evidence_roots)
    out_dir.mkdir(parents=True, exist_ok=True)

    for ym in year_months:
        if max_allowed_year_month is not None and ym > max_allowed_year_month:
            raise ValueError(
                f"Requested month {ym[0]:04d}-{ym[1]:02d} exceeds DEV guard {max_allowed_year_month[0]:04d}-{max_allowed_year_month[1]:02d}; "
                "2024-2026 data is prohibited in N5 DEV evaluation"
            )

    own_client = client is None
    http = client if client is not None else httpx.Client(timeout=timeout_s, follow_redirects=True)
    results: list[ArchiveProvenanceRecord] = []
    try:
        for year, month in sorted(year_months):
            zip_url, csum_url, fname = build_binance_monthly_urls(stream_id, year, month, symbol=symbol)
            zip_path = out_dir / fname
            csum_path = out_dir / f"{fname}.CHECKSUM"
            meta_path = out_dir / f"{fname}.download_meta.json"

            reused = False
            downloaded_at_utc = ""
            if zip_path.exists() and csum_path.exists():
                check = verify_archive_checksum(zip_path, csum_path)
                reused = True
                if meta_path.exists():
                    try:
                        downloaded_at_utc = json.loads(meta_path.read_text(encoding="utf-8")).get("downloaded_at_utc", "")
                    except Exception:
                        downloaded_at_utc = ""
                if not downloaded_at_utc:
                    mtime_ms = int(zip_path.stat().st_mtime * 1000)
                    downloaded_at_utc = stamp(mtime_ms)
            else:
                r_csum = http.get(csum_url)
                r_csum.raise_for_status()
                csum_bytes = r_csum.content

                r_zip = http.get(zip_url)
                r_zip.raise_for_status()
                zip_bytes = r_zip.content

                tmp_csum = out_dir / f".{fname}.CHECKSUM.tmp"
                tmp_zip = out_dir / f".{fname}.tmp"
                tmp_csum.write_bytes(csum_bytes)
                tmp_zip.write_bytes(zip_bytes)
                # Verify BEFORE promoting to final paths
                try:
                    expected_sha, listed_name = parse_official_checksum(csum_bytes.decode("utf-8"))
                    if listed_name is not None and Path(listed_name).name != fname:
                        raise ValueError(f"Checksum filename mismatch: {listed_name!r} != {fname!r}")
                    actual_sha = hashlib.sha256(zip_bytes).hexdigest()
                    if actual_sha != expected_sha:
                        raise ValueError(f"SHA-256 mismatch downloading {fname}: {expected_sha} != {actual_sha}")
                except Exception:
                    tmp_csum.unlink(missing_ok=True)
                    tmp_zip.unlink(missing_ok=True)
                    raise
                tmp_csum.replace(csum_path)
                tmp_zip.replace(zip_path)
                downloaded_at_utc = stamp(int(datetime.now(timezone.utc).timestamp() * 1000))
                check = verify_archive_checksum(zip_path, csum_path)
                meta_path.write_text(
                    json.dumps(
                        {
                            "zip_url": zip_url,
                            "checksum_url": csum_url,
                            "downloaded_at_utc": downloaded_at_utc,
                            "official_checksum_sha256": check["official_checksum_sha256"],
                            "computed_zip_sha256": check["computed_zip_sha256"],
                        },
                        indent=2,
                        sort_keys=True,
                    )
                    + "\n",
                    encoding="utf-8",
                )

            results.append(
                ArchiveProvenanceRecord(
                    stream_id=stream_id,
                    source=source,
                    symbol=symbol,
                    year=year,
                    month=month,
                    filename=fname,
                    zip_url=zip_url,
                    checksum_url=csum_url,
                    local_zip_path=str(zip_path.resolve()),
                    local_checksum_path=str(csum_path.resolve()),
                    downloaded_at_utc=downloaded_at_utc,
                    byte_size=check["byte_size"],
                    official_checksum_sha256=check["official_checksum_sha256"],
                    computed_zip_sha256=check["computed_zip_sha256"],
                    checksum_verified=True,
                    reused_cached_verified=reused,
                )
            )
    finally:
        if own_client:
            http.close()
    return results


def _find_missing_intervals(present_opens: set[int], start_ms: int, end_ms_excl: int) -> tuple[int, list[dict[str, Any]]]:
    """Identify missing 5m open_time intervals inside [start_ms, end_ms_excl)."""
    missing_opens = [t for t in range(start_ms, end_ms_excl, FIVE_MIN_MS) if t not in present_opens]
    if not missing_opens:
        return 0, []
    intervals: list[dict[str, Any]] = []
    run_start = missing_opens[0]
    run_prev = missing_opens[0]
    for t in missing_opens[1:]:
        if t - run_prev == FIVE_MIN_MS:
            run_prev = t
        else:
            cnt = ((run_prev - run_start) // FIVE_MIN_MS) + 1
            intervals.append({
                "start_open_ms": run_start,
                "end_open_ms": run_prev,
                "start_utc": stamp(run_start),
                "end_utc": stamp(run_prev),
                "missing_bars": cnt,
            })
            run_start = t
            run_prev = t
    cnt = ((run_prev - run_start) // FIVE_MIN_MS) + 1
    intervals.append({
        "start_open_ms": run_start,
        "end_open_ms": run_prev,
        "start_utc": stamp(run_start),
        "end_utc": stamp(run_prev),
        "missing_bars": cnt,
    })
    return len(missing_opens), intervals


def load_binance_5m_archive(
    zip_path: Path,
    checksum_path: Path,
    *,
    stream_id: str,
    year: int,
    month: int,
    symbol: str = "BTCUSDT",
) -> tuple[list[ObservationRecord], dict[str, Any]]:
    """Verify checksum, parse CSV inside monthly ZIP, audit QA, and emit ObservationRecords."""
    if stream_id not in ("um_kline_5m", "spot_kline_5m"):
        raise ValueError(f"Unsupported stream_id: {stream_id}")
    source = "binance_um" if stream_id == "um_kline_5m" else "binance_spot"
    csum_info = verify_archive_checksum(zip_path, checksum_path)
    zip_sha = csum_info["computed_zip_sha256"]

    month_start_ms, next_month_start_ms, expected_rows = month_bounds_utc_ms(year, month)

    raw_row_count = 0
    header_skipped = False
    duplicate_exact_count = 0
    duplicate_conflict_count = 0
    nonmonotonic_count = 0
    misaligned_5m_count = 0
    unexpected_close_time_count = 0
    out_of_month_count = 0
    invalid_price_count = 0

    by_open: dict[int, tuple[int, float, float, float, float, float]] = {}
    prev_open_seen: int | None = None

    with zipfile.ZipFile(zip_path, "r") as zf:
        csv_names = [n for n in zf.namelist() if n.lower().endswith(".csv")]
        if len(csv_names) != 1:
            raise ValueError(f"Expected exactly 1 CSV in {zip_path.name}, found {csv_names}")
        with zf.open(csv_names[0], "r") as raw_fh:
            text_fh = io.TextIOWrapper(raw_fh, encoding="utf-8", newline="")
            reader = csv.reader(text_fh)
            for row_idx, cols in enumerate(reader):
                if not cols:
                    continue
                if row_idx == 0 and cols[0].strip().lower() == "open_time":
                    header_skipped = True
                    continue
                if len(cols) < 7:
                    raise ValueError(f"Malformed kline row {row_idx} in {zip_path.name}: {len(cols)} columns")
                raw_row_count += 1
                open_ms = validate_epoch_ms(cols[0], "open_time")
                close_ms = validate_epoch_ms(cols[6], "close_time")

                if prev_open_seen is not None and open_ms <= prev_open_seen:
                    nonmonotonic_count += 1
                prev_open_seen = open_ms

                if open_ms % FIVE_MIN_MS != 0:
                    misaligned_5m_count += 1
                    continue
                if close_ms != open_ms + FIVE_MIN_MS - 1:
                    unexpected_close_time_count += 1
                    continue
                if open_ms < month_start_ms or open_ms >= next_month_start_ms:
                    out_of_month_count += 1

                try:
                    o_px = float(cols[1])
                    h_px = float(cols[2])
                    l_px = float(cols[3])
                    c_px = float(cols[4])
                    vol = float(cols[5])
                except ValueError:
                    invalid_price_count += 1
                    continue

                if not (
                    math.isfinite(o_px) and math.isfinite(h_px) and math.isfinite(l_px)
                    and math.isfinite(c_px) and math.isfinite(vol)
                    and o_px > 0.0 and h_px > 0.0 and l_px > 0.0 and c_px > 0.0 and vol >= 0.0
                ):
                    invalid_price_count += 1
                    continue

                payload = (close_ms, o_px, h_px, l_px, c_px, vol)
                if open_ms in by_open:
                    if by_open[open_ms] == payload:
                        duplicate_exact_count += 1
                    else:
                        duplicate_conflict_count += 1
                    continue
                by_open[open_ms] = payload

    if duplicate_conflict_count > 0:
        raise ValueError(
            f"Archive {zip_path.name} contains {duplicate_conflict_count} conflicting duplicate timestamps"
        )

    present_in_month = {t for t in by_open if month_start_ms <= t < next_month_start_ms}
    missing_bar_count, missing_intervals = _find_missing_intervals(
        present_in_month, month_start_ms, next_month_start_ms
    )

    records: list[ObservationRecord] = []
    for open_ms in sorted(by_open.keys()):
        close_ms, o_px, h_px, l_px, c_px, vol = by_open[open_ms]
        assumed_avail_ms = historical_assumed_available_at_ms(close_ms, stream_id)
        records.append(
            ObservationRecord(
                source=source,
                stream_id=stream_id,
                instrument=symbol,
                observation_key=f"{stream_id}:{symbol}:{open_ms}",
                exchange_event_time=close_ms,
                observed_at=assumed_avail_ms,
                capture_id=f"hist-{stream_id}-{year:04d}{month:02d}-{open_ms}",
                raw_payload_sha256=zip_sha,
                scheduled_slot_ms=open_ms + FIVE_MIN_MS,
                capture_status="SUCCESS",
                capture_origin="BACKFILLED",
                first_seen_at=assumed_avail_ms,
                revision_number=0,
                schema_fingerprint=None,
                data_quality_flags=HISTORICAL_DATA_QUALITY_FLAGS,
                semantic_payload_sha256=None,
                values={
                    "open_time_ms": open_ms,
                    "close_time_ms": close_ms,
                    "open": o_px,
                    "high": h_px,
                    "low": l_px,
                    "close": c_px,
                    "volume": vol,
                    "historical_assumed_available_at_ms": assumed_avail_ms,
                    "historical_availability_model": HISTORICAL_AVAILABILITY_MODEL,
                    "source_provenance": PROVENANCE_HISTORICAL_DEV,
                },
            )
        )

    qa = {
        "stream_id": stream_id,
        "source": source,
        "symbol": symbol,
        "year_month": f"{year:04d}-{month:02d}",
        "filename": zip_path.name,
        "zip_sha256": zip_sha,
        "checksum_verified": True,
        "header_skipped": header_skipped,
        "expected_bar_count": expected_rows,
        "raw_csv_row_count": raw_row_count,
        "unique_valid_bar_count": len(by_open),
        "in_month_valid_bar_count": len(present_in_month),
        "duplicate_exact_count": duplicate_exact_count,
        "duplicate_conflict_count": duplicate_conflict_count,
        "nonmonotonic_count": nonmonotonic_count,
        "misaligned_5m_count": misaligned_5m_count,
        "unexpected_close_time_count": unexpected_close_time_count,
        "out_of_month_count": out_of_month_count,
        "invalid_price_count": invalid_price_count,
        "missing_bar_count": missing_bar_count,
        "missing_intervals": missing_intervals,
        "source_provenance": PROVENANCE_HISTORICAL_DEV,
        "historical_availability_model": HISTORICAL_AVAILABILITY_MODEL,
    }
    return records, qa


def load_historical_5m_dataset(
    archive_records: Sequence[ArchiveProvenanceRecord],
    *,
    dataset_name: str,
    stream_id: str,
) -> tuple[PITDataset, dict[str, Any]]:
    """Load multiple verified monthly archives into a single strictly-provenanced PITDataset."""
    all_recs: list[ObservationRecord] = []
    monthly_qa: list[dict[str, Any]] = []
    seen_opens: dict[int, float] = {}
    cross_archive_duplicates = 0

    for arc in sorted(archive_records, key=lambda a: (a.year, a.month)):
        if arc.stream_id != stream_id:
            raise ValueError(f"Mixed stream_id in dataset loader: expected {stream_id}, got {arc.stream_id}")
        recs, qa = load_binance_5m_archive(
            Path(arc.local_zip_path),
            Path(arc.local_checksum_path),
            stream_id=arc.stream_id,
            year=arc.year,
            month=arc.month,
            symbol=arc.symbol,
        )
        monthly_qa.append(qa)
        for r in recs:
            ot = int(r.values["open_time_ms"])
            c = float(r.values["close"])
            if ot in seen_opens:
                if seen_opens[ot] != c:
                    raise ValueError(f"Conflicting cross-archive duplicate at {stamp(ot)}")
                cross_archive_duplicates += 1
                continue
            seen_opens[ot] = c
            all_recs.append(r)

    all_recs.sort(key=lambda r: (r.observed_at, int(r.values["open_time_ms"])))
    act = int(all_recs[0].values["open_time_ms"]) if all_recs else 0
    ds = PITDataset(
        evidence_root=Path(dataset_name),
        activation_ms_by_stream={stream_id: act},
        config_sha256=None,
        records=tuple(all_recs),
    )

    summary = {
        "dataset_name": dataset_name,
        "stream_id": stream_id,
        "source_provenance": PROVENANCE_HISTORICAL_DEV,
        "historical_availability_model": HISTORICAL_AVAILABILITY_MODEL,
        "archive_count": len(monthly_qa),
        "total_expected_bars": sum(q["expected_bar_count"] for q in monthly_qa),
        "total_valid_bars": len(all_recs),
        "total_missing_bars": sum(q["missing_bar_count"] for q in monthly_qa),
        "total_duplicate_exact": sum(q["duplicate_exact_count"] for q in monthly_qa) + cross_archive_duplicates,
        "total_nonmonotonic": sum(q["nonmonotonic_count"] for q in monthly_qa),
        "total_misaligned_5m": sum(q["misaligned_5m_count"] for q in monthly_qa),
        "total_unexpected_close_time": sum(q["unexpected_close_time_count"] for q in monthly_qa),
        "total_invalid_price": sum(q["invalid_price_count"] for q in monthly_qa),
        "months_with_missing_bars": [q["year_month"] for q in monthly_qa if q["missing_bar_count"] > 0],
        "first_bar_open_utc": stamp(int(all_recs[0].values["open_time_ms"])) if all_recs else None,
        "last_bar_open_utc": stamp(int(all_recs[-1].values["open_time_ms"])) if all_recs else None,
        "monthly_qa": monthly_qa,
    }
    return ds, summary


def build_daily_decision_grid(
    start_date_utc: str,
    end_date_utc: str,
    *,
    decision_offset_ms: int = N5_DECISION_OFFSET_MS,
) -> list[int]:
    """Generate inclusive daily UTC decision timestamps (`YYYY-MM-DDT00:05:00.000Z`)."""
    d0 = datetime.strptime(start_date_utc, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    d1 = datetime.strptime(end_date_utc, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    if d0 > d1:
        raise ValueError(f"start_date_utc {start_date_utc} > end_date_utc {end_date_utc}")
    cur = int(d0.timestamp() * 1000)
    end = int(d1.timestamp() * 1000)
    out: list[int] = []
    while cur <= end:
        out.append(cur + decision_offset_ms)
        cur += DAY_MS
    return out


def _predict_b1_causally_for_eval(
    model: EWMAModel,
    all_rows_ordered: Sequence[ForecastRow],
    eval_rows: Sequence[ForecastRow],
) -> list[ForecastPrediction]:
    """Advance causal B1 EWMA feature recursion across purge/embargo gap without peeking at targets.

    - Only reads strictly causal `rv_1d` features at chronological decision times > train anchor
      and <= eval[-1].decision_at; never touches any target value.
    - Preserves fail-closed reset on any genuine missing-data gap in market history.
    """
    if not eval_rows:
        return []
    eval_dec_set = {r.decision_at for r in eval_rows}
    last_eval_dec = max(eval_dec_set)
    train_anchor = model.ewma_last_day_anchor
    stream_rows = [
        r for r in all_rows_ordered
        if r.decision_at <= last_eval_dec
        and (train_anchor is None or (r.decision_at // DAY_MS) * DAY_MS > train_anchor)
    ]
    all_preds = model.predict_series(stream_rows)
    by_dec = {p.decision_at: p for p in all_preds}
    return [by_dec[r.decision_at] for r in eval_rows]


def evaluate_baselines_expanding_dev(
    rows: Sequence[ForecastRow],
    *,
    fold_specs: Sequence[dict[str, Any]],
    embargo_days: int | None = None,
    model_ids: Sequence[str] = ("B0", "B1", "B2", "B3", "B4", "B5"),
    allow_legacy_calendar_overlap: bool = False,
) -> dict[str, Any]:
    """Evaluate fixed N3 price-only baselines (B0-B5) on chronological expanding DEV folds.

    - Strictly descriptive historical DEV evaluation (confirmatory_tests_executed=False).
    - Fails closed if any ForecastRow has `target_start < decision_at` unless
      `allow_legacy_calendar_overlap=True` is explicitly supplied.
    - No parameter sweeps, no hyperparameter tuning, no OOS promotion.
    - Reports both per-model metrics and explicitly matched common-sample metrics across all 6 models.
    """
    if not rows:
        raise ValueError("Cannot evaluate baselines on empty ForecastRow sequence")
    ordered_rows = sorted(rows, key=lambda r: r.decision_at)
    horizons = {r.horizon_days for r in ordered_rows}
    if len(horizons) != 1:
        raise ValueError("rows must have one homogeneous horizon_days")
    horizon = next(iter(horizons))
    for r in ordered_rows:
        if not allow_legacy_calendar_overlap and r.target_start < r.decision_at:
            raise ValueError(
                f"Causal boundary violated in DEV evaluation: target_start ({stamp(r.target_start)}) "
                f"< decision_at ({stamp(r.decision_at)}). Build panel with enforce_causal_target_start=True."
            )
        expected_end = r.target_start + r.horizon_days * DAY_MS - 1
        if r.target_end != expected_end:
            raise ValueError(
                f"Invalid forecast window for h={r.horizon_days}d: "
                f"expected target_end={stamp(expected_end)}, got {stamp(r.target_end)}"
            )
    emb = horizon if embargo_days is None else embargo_days

    fold_reports: list[dict[str, Any]] = []
    pooled_eval_rows: list[ForecastRow] = []
    pooled_preds_by_model: dict[str, list[ForecastPrediction]] = {mid: [] for mid in model_ids}
    pooled_floors_by_model: dict[str, list[float]] = {mid: [] for mid in model_ids}

    for f_idx, spec in enumerate(fold_specs):
        fold_id = str(spec.get("fold_id", f"fold_{f_idx + 1}"))
        train_cutoff_ms = int(spec["train_cutoff_ms"])
        eval_end_ms = int(spec["eval_end_ms"]) if spec.get("eval_end_ms") is not None else None

        train_rows, purged_rows, ev_all = purged_chronological_split(
            ordered_rows, train_cutoff_ms=train_cutoff_ms, embargo_days=emb
        )
        eval_rows = [r for r in ev_all if (eval_end_ms is None or r.decision_at <= eval_end_ms)]

        # Strict maturity invariant check
        for tr in train_rows:
            if tr.target_end > train_cutoff_ms or tr.target_observed_at is None or tr.target_observed_at > train_cutoff_ms:
                raise AssertionError("Training label maturity violated in expanding DEV fold")

        fold_models: dict[str, Any] = {}
        fold_preds: dict[str, list[ForecastPrediction]] = {}
        fold_floors: dict[str, float] = {}

        for mid in model_ids:
            cls = MODEL_REGISTRY[mid]
            model = cls()
            fit_error: str | None = None
            try:
                model.fit(train_rows)
                if isinstance(model, EWMAModel):
                    preds = _predict_b1_causally_for_eval(model, ordered_rows, eval_rows)
                else:
                    preds = model.predict(eval_rows)
                ev_summary = evaluate_forecasts(eval_rows, preds, forecast_floor=model.forecast_floor)
                clamped_cnt = sum(1 for p in preds if p.status == FEATURE_READY and p.clamped)
                insanity_cnt = sum(
                    1 for p in preds if p.status == FEATURE_READY and "insanity_filter" in p.detail
                )
                non_finite_cnt = sum(
                    1 for p in preds
                    if p.raw_prediction is not None and not math.isfinite(p.raw_prediction)
                )
                non_pos_raw_cnt = sum(
                    1 for p in preds
                    if p.raw_prediction is not None and math.isfinite(p.raw_prediction) and p.raw_prediction <= 0.0
                )
                fold_preds[mid] = preds
                fold_floors[mid] = model.forecast_floor
                fold_models[mid] = {
                    "model_id": mid,
                    "model_name": model.model_name,
                    "fit_status": "OK",
                    "fit_error": None,
                    "n_train_rows_used": model.n_train_rows,
                    "forecast_floor": model.forecast_floor,
                    "coefficients": dict(model.coefficients),
                    "model_fingerprint": model.model_fingerprint(),
                    "full_sample_metrics": ev_summary.to_dict(),
                    "floor_or_clamp_activations": clamped_cnt,
                    "insanity_filter_activations": insanity_cnt,
                    "non_finite_raw_count": non_finite_cnt,
                    "non_positive_raw_count": non_pos_raw_cnt,
                }
            except Exception as exc:
                fit_error = str(exc)
                fold_preds[mid] = []
                fold_floors[mid] = DEFAULT_FORECAST_FLOOR
                fold_models[mid] = {
                    "model_id": mid,
                    "model_name": cls.model_name,
                    "fit_status": "ERROR",
                    "fit_error": fit_error,
                }

        # Matched eligible sample across all models in this fold
        matched_indices: list[int] = []
        if all(len(fold_preds[mid]) == len(eval_rows) for mid in model_ids):
            for i, row in enumerate(eval_rows):
                if row.target_value is None or not math.isfinite(row.target_value) or row.target_value <= 0.0:
                    continue
                if all(
                    fold_preds[mid][i].status == FEATURE_READY
                    and fold_preds[mid][i].prediction is not None
                    and math.isfinite(fold_preds[mid][i].prediction)
                    for mid in model_ids
                ):
                    matched_indices.append(i)

        matched_rows = [eval_rows[i] for i in matched_indices]
        matched_metrics: dict[str, Any] = {}
        for mid in model_ids:
            if fold_preds[mid]:
                m_preds = [fold_preds[mid][i] for i in matched_indices]
                m_eval = evaluate_forecasts(matched_rows, m_preds, forecast_floor=fold_floors[mid])
                m_clamped = sum(1 for p in m_preds if p.clamped)
                m_insanity = sum(1 for p in m_preds if "insanity_filter" in p.detail)
                matched_metrics[mid] = {
                    **m_eval.to_dict(),
                    "floor_or_clamp_activations": m_clamped,
                    "insanity_filter_activations": m_insanity,
                }

        if eval_rows and all(len(fold_preds[mid]) == len(eval_rows) for mid in model_ids):
            pooled_eval_rows.extend(eval_rows)
            for mid in model_ids:
                pooled_preds_by_model[mid].extend(fold_preds[mid])
                pooled_floors_by_model[mid].append(fold_floors[mid])

        fold_reports.append({
            "fold_id": fold_id,
            "train_cutoff_ms": train_cutoff_ms,
            "train_cutoff_utc": stamp(train_cutoff_ms),
            "embargo_days": emb,
            "train_start_utc": stamp(train_rows[0].decision_at) if train_rows else None,
            "train_end_utc": stamp(train_rows[-1].decision_at) if train_rows else None,
            "eval_start_utc": stamp(eval_rows[0].decision_at) if eval_rows else None,
            "eval_end_utc": stamp(eval_rows[-1].decision_at) if eval_rows else None,
            "n_mature_train_rows": len(train_rows),
            "n_purged_rows": len(purged_rows),
            "n_eval_rows_requested": len(eval_rows),
            "n_matched_common_eval_rows": len(matched_rows),
            "n_matched_exclusions": len(eval_rows) - len(matched_rows),
            "models": fold_models,
            "matched_common_sample_metrics": matched_metrics,
        })

    # Pooled matched common sample across all folds
    pooled_matched_indices: list[int] = []
    if pooled_eval_rows and all(len(pooled_preds_by_model[mid]) == len(pooled_eval_rows) for mid in model_ids):
        for i, row in enumerate(pooled_eval_rows):
            if row.target_value is None or not math.isfinite(row.target_value) or row.target_value <= 0.0:
                continue
            if all(
                pooled_preds_by_model[mid][i].status == FEATURE_READY
                and pooled_preds_by_model[mid][i].prediction is not None
                and math.isfinite(pooled_preds_by_model[mid][i].prediction)
                for mid in model_ids
            ):
                pooled_matched_indices.append(i)

    pooled_matched_rows = [pooled_eval_rows[i] for i in pooled_matched_indices]
    pooled_matched_summary: dict[str, Any] = {}
    pooled_full_summary: dict[str, Any] = {}
    for mid in model_ids:
        if pooled_preds_by_model[mid]:
            floor_used = min(pooled_floors_by_model[mid]) if pooled_floors_by_model[mid] else DEFAULT_FORECAST_FLOOR
            full_ev = evaluate_forecasts(pooled_eval_rows, pooled_preds_by_model[mid], forecast_floor=floor_used)
            pooled_full_summary[mid] = {
                **full_ev.to_dict(),
                "floor_or_clamp_activations": sum(
                    1 for p in pooled_preds_by_model[mid] if p.status == FEATURE_READY and p.clamped
                ),
                "insanity_filter_activations": sum(
                    1 for p in pooled_preds_by_model[mid] if p.status == FEATURE_READY and "insanity_filter" in p.detail
                ),
                "non_positive_raw_count": sum(
                    1 for p in pooled_preds_by_model[mid]
                    if p.raw_prediction is not None and math.isfinite(p.raw_prediction) and p.raw_prediction <= 0.0
                ),
            }
            m_preds = [pooled_preds_by_model[mid][i] for i in pooled_matched_indices]
            m_ev = evaluate_forecasts(pooled_matched_rows, m_preds, forecast_floor=floor_used)
            pooled_matched_summary[mid] = {
                **m_ev.to_dict(),
                "floor_or_clamp_activations": sum(1 for p in m_preds if p.clamped),
                "insanity_filter_activations": sum(1 for p in m_preds if "insanity_filter" in p.detail),
                "non_positive_raw_count": sum(
                    1 for p in m_preds
                    if p.raw_prediction is not None and math.isfinite(p.raw_prediction) and p.raw_prediction <= 0.0
                ),
            }

    return {
        "evaluation_class": "HISTORICAL_DEV_EXPLORATORY_ONLY",
        "source_provenance": ordered_rows[0].source_provenance,
        "stream_id": ordered_rows[0].stream_id,
        "source_dataset_id": ordered_rows[0].source_dataset_id,
        "horizon_days": horizon,
        "embargo_days": emb,
        "target_mode": ordered_rows[0].feature_lineage.get("target_mode"),
        "confirmatory_tests_executed": False,
        "independent_oos": False,
        "auto_promoted_model": None,
        "fold_count": len(fold_reports),
        "pooled_eval_requested": len(pooled_eval_rows),
        "pooled_matched_common_count": len(pooled_matched_rows),
        "pooled_matched_exclusions": len(pooled_eval_rows) - len(pooled_matched_rows),
        "pooled_full_sample_metrics": pooled_full_summary,
        "pooled_matched_common_sample_metrics": pooled_matched_summary,
        "folds": fold_reports,
    }


def write_dev_json_artifact(
    payload: dict[str, Any],
    output_path: Path | str,
    *,
    forbidden_evidence_roots: Sequence[Path | str] = (),
) -> dict[str, Any]:
    """Write deterministic JSON artifact strictly outside raw native-PIT evidence roots."""
    out = Path(output_path).resolve()
    _guard_outside_evidence_roots(out.parent, forbidden_evidence_roots)
    out.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    out.write_bytes(raw)
    return {
        "path": str(out),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "byte_size": len(raw),
    }
