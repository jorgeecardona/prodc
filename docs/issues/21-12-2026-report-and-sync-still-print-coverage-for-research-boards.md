---
title: "report and sync still print a coverage percentage for a research board"
status: open
area: status
owner: null
filed: 2026-12-21
needs:
  - PD-22
scope: S
verify: test
---

## Need

`status` and `portfolio` count questions on a research board (PD-22). `prodc report` (markdown
and HTML) and the `sync` callback payload still print `coverage`.

## Done when

On a research board, `report` prints the answered, open and blocked counts and no percentage.
