---
title: A need cannot say what blocks an action and which move on a view solves it
status: open
area: model
owner: null
filed: 2026-11-29
scope: L
verify: test
source: Jorge, 2026-11-29, from the crm project
---

## Problem

Jorge, 2026-11-29, about the crm invoices page: "every page has some possible actions or blocks and the blocks can be solved in some ways and helping clients to unblock actions would be a way to measure the cognitive load". Then: "prodc should allow us to do this no?"

prodc 0.11.1 counts clicks between views (`path` with `max_clicks`). It cannot say that on a view, under a condition, a certain move must be offered. A link counts for the whole view.

## Proposal (not decided)

```yaml
blocks:
  - when: sevDesk is not connected
    on: "web:/sales/invoices"
    moves: ["web:/settings/integrations/$kind"]
    proof: <scenario that clicks the move>
```

An action (name, operations, views) owns its blocks. A block with no move, or no passing proof, shows as a gap. First client data: crm `product/actions/web.yaml`. Look at prior art first (OOUX CTA matrix, task models with preconditions).

## Acceptance criteria

- The model can name an action, its blocks and the moves of each block.
- `prodc status` shows a block with no move or no passing proof.
- The click count from the view to the solved block is computed from the view links.
