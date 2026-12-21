---
title: "Release gate: exit 1 while a need of a release is not delivered"
status: open
area: cli
owner: null
filed: 2026-12-21
needs:
  - PD-21
scope: M
verify: test
---

Part of 0.12 (pm, 21-12-2026).

One command takes a release id and exits 1 while a need of that release is not DELIVERED. A strict option also fails declared-only and unattested needs. A regressed need in a finished release is reported.

Done when: tests cover each of the three cases.