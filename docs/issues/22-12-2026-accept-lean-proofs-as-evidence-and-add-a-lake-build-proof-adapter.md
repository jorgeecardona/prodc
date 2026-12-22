---
title: Document the external lake-build recipe for Lean proofs
status: done
area: adapters
owner: null
filed: 2026-12-22
fixed_in: 7e58dfd
needs:
  - PD-23
scope: M
verify: test
---

Request: let prodc track a Lean 4 formalisation of a mathematics paper, with needs, issues and proofs.

Context. A Lean formalisation has about 139 milestones, one per paper theorem or lemma. Each milestone is a Lean theorem. Today the status table is a hand-edited Markdown file and goes out of date after every batch of work.

Requested behaviour.

1. Evidence. A Lean proof that compiles with no `sorry` and only the standard axioms (propext, Classical.choice, Quot.sound) is accepted as evidence for a need. It does not need a person's words as a primary source. The need "paper theorem X is proved" is then not an opinion.
2. Proof adapter for Lean. A proof is a command run in the Lean project directory, for example `lake build <Module>` plus a check of `#print axioms <theorem>` that fails when `sorry` or a new axiom appears. The proof passes when the command succeeds.
3. Needs map to paper theorems. Issues map to milestones (file name, exact target statement, dependencies through `blocked_by`), so `issue next` returns the next milestone whose dependencies are done.

Done is observed as: `prodc lint` accepts a need whose only evidence is a Lean proof, and a proof of kind lean runs the build and the axiom check and reports pass or fail.

Not measured: whether the existing adapters can already run an arbitrary shell command as a proof. Check this before writing a new adapter.

## Findings from the first use (2026-12-22, projects/bessel/product)

Narrowed after the prodc PM's answers: no new adapter. The `external` adapter is enough.

- Recipe in use: `scripts/lean-check.py` runs `lake build Bessel.<Module>` and `#print axioms <theorem>` in
  the Lean project, and writes `lean-results.json` as `{key: bool}`; `prodc.toml` has
  `[proofs.external] kind = "external"` and `results = "lean-results.json"`; each need has the proof
  `external:<milestone-id>`. True means: build succeeds and the axioms are only propext, Classical.choice,
  Quot.sound. This needs documenting in docs/config.md as a worked example.
- Scale: 139 milestone needs and 20 paper-statement needs on one board; a paper statement lists its lemmas
  as `need:<id>` proofs, so it is delivered only when they are. `prodc lint` 0 errors; `issue next` picks
  from the first undelivered release; `blocked_by` carries work order only.
- Not expressible: (a) a partial milestone (the proved part compiles, the rest is missing). `external` is
  a bool, so it is PENDING with no detail; a `partial` state with a note would fit. (b) Source warning
  #119 asks for a quoted line inside a source anchor; a theorem label such as `thm:main_bessel` has no
  quote. (c) Duplicate warning #55 fires on sibling theorems (T1/T2, M5c/M5d) whose texts are similar.
- Open decision, not taken here: whether a Lean proof may be the sole evidence of a need (no source at all).
  That is a rule change in prodc, and Jorge has not decided it. Each need carries one secondary source
  (the paper line range, or the plan section) instead, as lint requires.
- Earlier draft in this file (a `lean` proof kind that runs lake itself) is withdrawn. docs/config.md also lists a `command` proof kind (a hook script printing JSON); a hook script for lake worked standalone but was not run through prodc, because the PM says prodc runs no command. The recipe uses `external`. Please reconcile the docs with the PM's statement.
