---
title: "milestone: accept it as another name for release"
status: done
area: model
owner: null
filed: 2026-12-22
fixed_in: b99b91b
needs:
  - PD-24
scope: S
verify: test
---

Jorge decided 22-12-2026 (relayed by the deskc pm): add the term milestone.

`milestones:` loads as `releases:`. The CLI takes both words where it takes release today (`gate`, `plan`, `issue next`). status --json and plan --json carry both keys for one minor version. `release` keeps working and is not deprecated here. A file with both keys is a load error. The docs use milestone.

Done when: tests cover the YAML key, gate with the new word, and the JSON keys. Tell the deskc lead (velvet-tars-982de) when a JSON key changes.