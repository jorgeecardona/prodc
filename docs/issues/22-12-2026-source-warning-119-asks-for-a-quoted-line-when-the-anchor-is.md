---
title: "Source warning #119 asks for a quoted line when the anchor is a theorem label"
status: open
area: status
owner: null
filed: 2026-12-22
needs:
  - PD-23
scope: S
verify: test
---

Seen in the first Lean board (2026-12-22): sources anchor a paper theorem by label, such as `thm:main_bessel`. Source warning #119 asks for a quoted line inside the anchor, and a label has none.

Done is observed as: `prodc lint` gives no #119 warning for a source whose anchor is a theorem label.