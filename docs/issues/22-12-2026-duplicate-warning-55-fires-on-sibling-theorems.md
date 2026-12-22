---
title: "Duplicate warning #55 fires on sibling theorems"
status: open
area: status
owner: null
filed: 2026-12-22
needs:
  - PD-23
scope: S
verify: test
---

Seen in the first Lean board (2026-12-22): duplicate warning #55 fires on sibling theorems (T1/T2, M5c/M5d) whose need texts are similar but state different results. `not_duplicate_of` silences one pair by hand (src/prodc/model.py).

Not measured: how many pairs fire on that board.

Done is observed as: needs with different proofs that differ only in the theorem label are not flagged, or one command dismisses the whole group.