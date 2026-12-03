# Native-PIT Collector v1.0.1 — Repository Audit

Date: 2026-12-03 (Asia/Saigon)

## Verdict

The packaged implementation substantially conforms to Spec v1.0.1 and its five
implementation conventions. Every entry in the packaged SHA-256 build manifest
matched, and the original offline suite passed **22/22** in an isolated environment
with the declared dependencies installed.

The audit found four implementation gaps outside the original test coverage. They
were corrected during repository integration. A fifth restart-resilience gap was also
corrected, and all five findings are protected by six regression tests. The integrated
offline suite passes **28/28**.

## Findings and disposition

| Severity | Finding | Disposition |
|---|---|---|
| High | An activated `streams.json` could be edited and silently accepted under a new config hash, bypassing the controlled-migration rule. | Fixed: activation now anchors the canonical config snapshot; later unrecognized config hashes fail closed. |
| Medium | The scheduler could repeat terminal HTTP errors such as 400 on subsequent two-second loops, despite the retry contract being limited to timeout/network/429/selected 5xx failures. | Fixed: terminal native attempts close the slot for scheduler retry purposes. |
| Medium | `backup` did not acquire `worker.lock`, allowing the DB snapshot and reconciler cursor/files to be copied from different logical moments. | Fixed: the CLI backup path now uses the worker lock; recursive backup targets inside copied evidence trees are rejected. |
| Medium | Health output omitted required operational measures: receipt age, missing blob references, median/p95 RTT, and coverage/malformed percentages. | Fixed: metrics were added without changing evidence rows. |
| Medium | Host-wide 418/429 `Retry-After` cooldown existed only in process memory and was lost on restart. | Fixed: active cooldown deadlines are reconstructed from append-only capture evidence. |

## Evidence checked

- Raw client-decoded body fidelity and SHA-256 verification.
- Heterogeneous nested-array schema fingerprinting.
- Append-only SQLite triggers, per-attempt retry rows, and monotonic attempt numbering.
- Durable blob-before-DB ordering and orphan handling.
- Gap reconciliation, late capture preservation, clock midpoint calculation.
- Daily inserted-UTC seal chain, tamper detection, backup and restore verification.
- Explicit activation, planned-fire offsets, public GET allowlist and network opt-in.
- Windows advisory single-worker locking.

## Remaining gates

No real Binance request was made during this audit. `BINANCE_SMOKE` and `SOAK_24H`
remain `NOT_STARTED`; therefore the production collector remains not deployed and no
runtime reliability, rate-limit, storage-growth, or latency claim is established.
Trading, research promotion, G4, and order execution remain disabled/out of scope.
