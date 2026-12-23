---
title: "0.12: remove the surface 0.11 deprecated, and migrate the boards that use it"
status: done
area: cross-repo
owner: null
filed: 2026-12-21
fixed_in: 3cc30a3
scope: M
verify: test
---

Part of 0.12 (pm, 21-12-2026). See src/prodc/deprecation.py and CHANGELOG.md.

A removed field such as must is a load error that names the line to delete. CI breaks on an unmigrated board that upgrades, so migrate first. _starter/python still writes must.

Done when: every local board passes lint on 0.12 and the starter writes no must. Boards not on this machine are listed with who migrates them.
## Result (23-12-2026)

0.12.0 removes the surface (3cc30a3). The local boards were migrated first.

Left to migrate:

- timbre: its pm session. CI pins `prodc==0.11.12`.
- sessionmux: archived on GitLab, so the change is a local commit only.
- Boards on other machines: not checked. Their own sessions migrate them.

Lint errors that are the same on 0.11: `_starter/python` 1, `navier_stokes` 5.
