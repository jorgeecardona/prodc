---
title: "evalgate proofs record where the number came from, and warn when the file is missing"
status: open
area: adapters
owner: null
filed: 2026-12-12
scope: M
verify: test
---

## Need

Jorge (12-12-2026), after a Fable review of the research boards. An `eval:metric<=threshold` proof
holds a threshold typed by hand. Nothing records the run, the file or the date of the number.
Result: onebit O-8, O-9, O-10 and O-12 stay DELIVERED while 7 cited result files do not exist
(`exp29_s0.md` is really `exp29_s0_seq512_g4.md`), and `projects/onebit/eval_results.json` dates
from 10-15.

## Proposal

Each evalgate entry carries provenance: `{metric, value, run, file, date}`.

- `prodc lint` warns when `file` does not exist, and when `date` is older than the file's mtime.
- `status` shows the value and the date next to the proof.
- `run` is free text (a tyko run id, a Modal or Vast.ai job, a commit). No network call, so
  `status` stays offline. A tyko-specific adapter can come later: only 2 of the 10 ideas import
  tyko today.
- Negative results: the gate direction must follow the claim, not the colour. onebit O-8 passes
  `gain<=0.5` with `answer: no`; the threshold was chosen to turn green. Document how to write a
  settled-NO gate.

## Done when

A test covers a present file, a missing file, a stale date and a settled-NO gate. onebit's 7 broken
locators are fixed as the first consumer.
