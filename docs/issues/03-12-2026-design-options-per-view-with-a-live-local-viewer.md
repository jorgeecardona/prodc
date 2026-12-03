---
title: Design options per view, with a live local viewer
status: open
area: cli
owner: null
filed: 2026-12-03
scope: L
verify: test
---

## Problem

Jorge, 03-12-2026 (translated from dictation): he uses Claude artifacts to get alternative options
of a website or a visual design, and compares them side by side. He wants this in prodc, and he
wants to watch the options change live while the agent edits the code.

prodc has no place for design options. Today the options live in a chat or an artifact, and the
choice is lost. Related, not the same: `21-10-2026-visual-design-judgement.md` (a judge for a
visual need). That issue asks who judges a design. This one asks where the options live and how
the PM compares them.

## Proposal (not decided)

Store each option as a real HTML file. Do not invent a wireframe language.

```yaml
# product/designs/web-sales-invoices.yaml
view: "web:/sales/invoices"      # a view id from the view inventory (views.py)
chosen: b
options:
  - id: a
    file: web-sales-invoices/a.html
    note: table first, filters on top
    state: rejected
  - id: b
    file: web-sales-invoices/b.html
    note: cards first, filters in a side panel
    state: chosen
    serves: [N-12]               # need ids
```

Rules:

- The agent writes the option files. prodc records them. This keeps the stance of the visual
  design issue: prodc uses designs, it never creates them.
- `chosen` becomes a prodc decision (`add_decision`) with the reason Jorge gives.
- A view with options and no `chosen` shows in `prodc status` as an open design.

## Live viewer

`prodc design serve` runs a local app for the PM.

1. A local server (Litestar) serves a canvas: the views as cards, joined by their `links`, and
   the options of one view side by side in iframes.
2. The server watches `product/designs/`. When a file changes, it pushes the change to the
   browser with server-sent events. The browser reloads only that card.
3. When the PM picks an option or drags a card, the page sends it to the server. The server
   writes the YAML. The agent reads the choice from the files.

The agent needs no special tool: it edits files.

Dependencies go in a new optional extra `design` (like `mcp`). The core keeps `pyyaml` only.
prodc stays a dev dependency.

## Open questions

- A server is a new surface. prodc today is a CLI plus static HTML reports, and the visual design
  issue says "prodc does not call external services". A local server that serves its own files is
  not an external service, but it is a different kind of command. Decide before building, or
  put the viewer in its own library and let prodc only record the YAML.
- Canvas library: React Flow (`@xyflow/react`, MIT) is the candidate. Not yet tried.
- Server-sent events in Litestar: `ServerSentEvent` exists in `litestar.response.sse`. The 2.x
  and main docs describe different constructors. Check the version prodc pins.
- File watching: `watchfiles` (`awatch`) is the candidate. Check its current Python support.
- The need: this has no primary source recorded yet. Add it by editing the YAML (a primary source
  is the PM's own words).

## Acceptance criteria

- A design file with two options loads, and a bad `file` path is a lint error.
- `prodc status` lists a view that has options and no `chosen`.
- `prodc design serve` shows the options of a view, and a change to an option file reaches the
  open page without a reload.
- Picking an option in the page writes `chosen` in the YAML.
