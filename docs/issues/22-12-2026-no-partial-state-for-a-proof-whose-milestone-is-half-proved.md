---
title: No partial state for a proof whose milestone is half proved
status: open
area: adapters
owner: null
filed: 2026-12-22
needs:
  - PD-23
scope: M
verify: test
---

Seen in the first Lean board (2026-12-22, 139 milestone needs): a milestone where the proved part compiles and the rest is missing reads PENDING with no detail, because `external` results are `{key: bool}` (`OutcomeAdapter`, src/prodc/adapters.py).

Request: a `partial` state with a note would fit. Done is observed as: `prodc show` on such a need prints what part is proved. A partial proof does not count as evidence (PD-23).