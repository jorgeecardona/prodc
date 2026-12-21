---
title: Results-backed proofs on prodc's own delivered needs
status: done
area: ci
owner: null
filed: 2026-12-21
fixed_in: 12df905
needs:
  - PD-1
  - PD-2
  - PD-3
  - PD-5
  - PD-6
  - PD-7
  - PD-19
  - PD-20
scope: S
verify: inspect
---

Part of 0.12 (pm, 21-12-2026). prodc.toml sets no results file for test proofs, so every delivered need is declared-only.

Done when: status shows no 'declared proofs only' warning on these needs, from a JUnit file written in CI.