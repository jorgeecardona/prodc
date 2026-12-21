---
title: "Research boards: portfolio and status count open questions as gaps (0% coverage)"
status: done
area: status
owner: null
filed: 2026-12-12
fixed_in: 35ea26c
needs:
  - PD-22
scope: M
verify: test
---

## Need

Jorge (12-12-2026), asked whether prodc fits the ml-research-ideas lab: coverage is not progress.

`prodc portfolio` on the 10 research boards prints coverage 47% and `small-models` 0%. That board
is 9 open questions, so 0% means "nobody has answered yet", not "nothing was done". The same
number on a product board means "needs with no test". The reader cannot tell which.

Caveat (Fable review, 12-12-2026): part of the 0% is board lag, not open questions. small-models'
README reports distillation rounds 1 and 2, but `distill-coding` and `baseline` have no proof and
no answer. A better status view cannot fix a board nobody updated; see the usage rule in the
direction-review issue.

## Proposal

For a board whose needs carry `claim` or `answer` (the research profile, 10-10-2026), `status` and
`portfolio` show states a researcher reads as progress:

- answered yes / answered no / inconclusive (settled, `answer` set)
- open (no proof yet, nothing blocking it)
- blocked (a `need:` proof points at an open need, or the `awaits` field names a dependency)

- blocked on a resource (an FPGA board, a GPU run), a new `awaits` kind: onebit O-6 waits on hardware, not on a need

`status` rows print the `answer` (today only `prodc show` does, `cli/render.py:596`), and
`inconclusive` is counted. `coverage` stays for product boards. A board is a research board when any need has `answer` or
`claim`.

## Done when

`prodc portfolio` on a board with 9 open and 3 answered needs prints `3 answered (2 yes, 1 no) ·
9 open · 0 blocked`, not a percentage. A test covers the three states and the product-board path.
