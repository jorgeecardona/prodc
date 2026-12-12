---
title: "Input for the 0.11 direction review: what the 10 research boards use and what hurts"
status: open
area: cross-repo
owner: null
filed: 2026-12-12
scope: S
verify: inspect
---

## Context

The direction review (12-11-2026) counted 8 ml boards. There are 10 today (STATUS.md lists 9: lingua is untracked) (`prodc portfolio
projects/` in ml-research-ideas: 61 of 129 needs delivered, 68 HOLE, 0 BROKEN).

## What the research boards need from the review

- Fields `must` and `release` are deprecated and removed in 0.12. onebit, multiscale-attention, decision-engine and timbre still use them. Decide
  the migration path for research boards (they have no "must": every question is wanted).
- Research status reporting: see `research-board-status-answered-open-blocked`.
- Provenance on evalgate proofs: see `evalgate-provenance`. Only 2 of the 10 ideas import tyko, so a live tyko adapter is the wrong first step.
- `must: true` on a committed but unproven claim fails lint as an opinion. The workaround is
  `prodc capture` with a secondary source (#86). `prodc add` rewrites the whole YAML (#85).
- DELIVERED on an unattested proof link (#13) warns on 11 onebit needs, 11 multiscale-attention and 28 decision-engine. A research board
  attests its own results, so the warning is noise there unless attest is cheap.

## Done when

The verdict in the direction-review issue has a line for the research profile: keep, change or cut.
