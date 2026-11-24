# F4 measurement — 2026-11-24

## Sampling

- Eligibility: token outside ARB/STRK/WLD; Binance USDⓈ-M perpetual launched in 2024; public project material describes a material cliff or locked allocation.
- Frame: `EIGEN, ENA, W, ZK`, sorted lexicographically.
- Seed: `20261124`.
- Method: Python `random.seed(20261124); random.sample(sorted(frame), 2)`.
- Selected tokens: `ENA`, `W`.
- Selection timestamp: `2026-11-24T13:51:40.3332398Z`.

The sampling frame is a bounded screening frame, not a complete universe of Binance perpetuals or all token unlocks.

## ENA

- Official original schedule: Ethena Labs, 2024-03-27. Core contributors (30%) and investors (25%) were described as having a one-year 25% cliff followed by three years of monthly linear vesting.
- Revision evidence: the official Ethena governance Q3 2026 recap states that on 2026-08-27 the Foundation announced a buyout of locked seed-investor tokens and accelerated remaining investor releases. This is an official retrospective recap, not an immutable capture of the original announcement.
- Archive check: no 2024 Wayback capture was returned for the current Paragraph URL. The first observed capture was 2025-12-18, after the first cliff.
- Instrument: Binance announcement states an ENAUSDT perpetual launch at 2024-04-02 12:30 UTC. Binance API returned the first 1h bucket open at 12:00 UTC; that bucket timestamp is not the exact first-trade timestamp.
- Result: `PARTIAL_PIT`.

## W

- Official original schedule: Wormhole, 2024-02-07. It describes 82% initially locked and a release schedule over four years.
- Archive check: earliest observed Wayback capture is 2024-05-25 02:59:05 UTC, digest `HI3E5XEMYVACECMCNO4RWKFHVJMWR4N2`.
- Official revision: Wormhole, 2025-09-17. Annual cliffs were replaced by bi-weekly unlocks beginning 2025-10-03 for specified categories, with the schedule extended to October 2028. Foundation Treasury and Core Contributor treatment differs from the shifted categories.
- No 2025 Wayback capture was returned for the revision page during this measurement.
- Instrument: Binance announcement states a WUSDT perpetual launch at 2024-04-03 15:30 UTC. Binance API returned the first 1h bucket open at 15:00 UTC; that bucket timestamp is not the exact first-trade timestamp.
- Result: `PARTIAL_PIT`.

## Cost interpretation

The CSV records active wall-clock time for this agent-assisted run on the target machine. It is not a human-engineer labor benchmark and must not be multiplied across 50–100 tokens. Direct data cost was USD 0.
