"""P5-A operator-only, read-only Native-PIT coverage diagnostic CLI.

Not an HTTP endpoint, a historical replay, or a substitute for P2 block status.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from .p2_contracts import MarketRiskBriefRequest
from .p2_engine import load_shared_market_snapshot
from .risk_contract import InstrumentIdentity, format_utc_ms
from .p5_readiness import inspect_history_coverage


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="P5-A offline Native-PIT historical coverage diagnostic (read-only)"
    )
    parser.add_argument("--pit-root", type=Path, required=True, help="Native-PIT manifest root")
    parser.add_argument("--horizon", choices=("4H", "24H", "72H"), default="24H")
    parser.add_argument("--lookback-days", type=int, default=35)
    args = parser.parse_args(argv)
    if not 1 <= args.lookback_days <= 365:
        parser.error("--lookback-days must be 1..365")
    root = args.pit_root.expanduser().resolve()
    if not (root / "manifest.db").is_file():
        parser.error("--pit-root must contain an existing manifest.db")

    now = datetime.now(timezone.utc)
    request = MarketRiskBriefRequest(
        instrument=InstrumentIdentity("binance_um", "usd_m_perpetual", "BTCUSDT"),
        as_of_utc=format_utc_ms(int(now.timestamp() * 1000)),
        horizon=args.horizon,
        max_data_age_seconds=900,
        lookback_days=args.lookback_days,
        historical_replay_mode=False,
    )
    snapshot = load_shared_market_snapshot(request, evidence_root=root)
    report = inspect_history_coverage(snapshot, horizon=args.horizon)
    print(json.dumps(report, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
