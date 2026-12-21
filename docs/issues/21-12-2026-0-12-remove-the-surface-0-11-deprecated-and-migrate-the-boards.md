---
title: "0.12: remove the surface 0.11 deprecated, and migrate the boards that use it"
status: open
area: cross-repo
owner: null
filed: 2026-12-21
scope: M
verify: test
---

Part of 0.12 (pm, 21-12-2026). See src/prodc/deprecation.py and CHANGELOG.md.

A removed field such as must is a load error that names the line to delete. CI breaks on an unmigrated board that upgrades, so migrate first. _starter/python still writes must.

Done when: every local board passes lint on 0.12 and the starter writes no must. Boards not on this machine are listed with who migrates them.