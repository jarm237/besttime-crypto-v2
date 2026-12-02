# G0 Freeze and Post-Freeze Execution Attestation

**Purpose:** Record the actual Git identity and UTC time of `T0_CONTRACT_FREEZE`, and link the post-T0 OI/G2 evidence without modifying any frozen scientific rule or artifact.

## 1. Authoritative freeze identity

- Authoritative contract: `G0_CONTRACT_v2.1a_FINAL_20261202.md`
- Contract SHA-256: `bf131c0c07966120ab3fa6b92dbe5647f15797df7b9bbfda2bd4624ca32079bf`
- Freeze commit: `f1ceda87e2adf29893b5845bc3d5d91167a1d942`
- Commit tree: `a95027a641493530c1c6e9f5f5cf02f4ffacdd59`
- `T0_CONTRACT_FREEZE` from the Git committer timestamp: `2026-12-01T19:26:25Z` (`2026-12-02T02:26:25+07:00`, Asia/Ho_Chi_Minh)
- Frozen manifest SHA-256: `edbd89daceb4aba931abe0a0bfa271f73ea461398f39c867d378ada63923d709`

The freeze commit contains the authoritative contract, pre-freeze draft, exposure register, G1 verdict, G1 row-audit JSON and freeze manifest. All six hashes listed by the committed manifest were rechecked against the corresponding files and matched.

### Recording clarification

The committed `G0_FREEZE_MANIFEST_20261202.sha256` contains artifact hashes but does not contain a literal commit-SHA/T0 metadata line, despite the contract header saying T0 is “recorded in” that manifest. The immutable Git commit itself provides the actual T0 timestamp and seals that manifest. This attestation records that identity explicitly after the fact; it does **not** amend the freeze commit, alter the contract, change the claim matrix, or backdate G2.

## 2. Timing of G2 relative to T0

- Original G2 output metadata: `2026-12-01T19:28:57.704697Z`, after T0.
- Original G2 JSON SHA-256: `1d6760c8277aa9c56e8a2a7f17aace7de427e5242c7daf60487635ef2742e813`.
- Reproducibility rerun metadata: `2026-12-02T04:28:40.373823Z`.
- Rerun G2 JSON SHA-256: `7e5bffb92dacfdd77dcf45061bd08dbf471608c0d021557eaa882a0e1d8e24c9`.
- Comparison verdict: every JSON result field matched exactly after excluding only `metadata.generated_utc`.
- G2 execution script SHA-256: `cf1b613386662004c628fc0b31031a26df38f2b4eb2334304eca2396624d7cdc`.
- G1 input snapshot: 3,126 files; aggregate SHA-256 `9d78d1c605d98a96a9f5a0646b2241be4eb345a77c8e5672351db76d528730c1`.

## 3. Scope boundaries preserved

- G2 Batch 1 executed only `R01 + R05 + R04` under the frozen contract.
- All evaluated 2024–2025 WF results remain `QUASI_OOS`; no result is G4 confirmation.
- No G4 outcome, LIVE trading system, broker connection or real order was accessed or created.
- `T1_CANDIDATE_SEAL`, `FORWARD_START` and the prospective 180-day lockbox remain `NOT_STARTED`.
- No failed C1/C2/C6 claim may be replaced, and C3 remains fixed to I2.
