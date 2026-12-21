---
title: "Visual verdicts: what PD-17 left open (stale screenshots, wireframes, consistency)"
status: open
area: model
owner: null
filed: 2026-12-21
needs:
  - PD-17
scope: "?"
verify: inspect
---

## Need

Left over from `21-10-2026-visual-design-judgement.md`. PD-17 shipped: `visual: true`, `verdicts`,
`[visual].judges`, `prodc verdict`, and the `status` list. PD-17 does not require the items below,
so they are not built. No need asks for them yet.

## Fixed (21-12-2026)

A verdict on a screenshot file stores its sha256. It stops counting when the file changes or is
missing: see [docs/visual.md](../visual.md#when-a-screenshot-changes).

## Open

- Stale URL verdict: a page behind a URL that changed keeps its old `pass`. prodc fetches nothing,
  and `version` is not compared with anything.
- A purely visual need with no test stays a HOLE: a verdict does not replace a proof. Decide if a
  passing verdict alone may deliver it.
- Wireframes: the verdict does not record which wireframe (path and version) the judge compared
  against. A wireframe would hang on the decision that serves the need.
- Wireframes as code (PlantUML Salt, WireDSL, wiremd, or a small prodc YAML): not decided.
- "Consistent" for spacing, visual order and elements: against the product's design tokens or
  components. Colour is covered by the `visual` catalog pack.
- Judge: UIClip (Jorge, 14-11-2026). The consumer repo runs it; no repo does yet, and no
  threshold from its score to `pass`/`fail` is chosen.

The research and links are in the parent issue.
