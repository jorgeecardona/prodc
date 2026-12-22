---
title: say milestone first; release is the older name, still works
status: done
area: docs
owner: null
filed: 2026-12-22
fixed_in: 33cc961
needs:
  - PD-24
scope: S
verify: test
---

Jorge ruled (22-12-2026): milestone is the main word. `release` is the older name, still works.

Change: docs, CLI help, text output, MCP tool text and CHANGELOG say milestone first.

Not changed: the JSON keeps both keys, the date field stays `shipped`, `release` gets no
deprecation warning, and nothing is removed. The column names of `report --format csv`, `jira`
and `confluence` stay (`release`): they are data keys that a script can read.

Done when: tests assert the changed help and text output.
