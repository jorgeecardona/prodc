---
title: A need cannot say what blocks an action and which move on a view solves it
status: done
area: model
owner: null
filed: 2026-11-29
fixed_in: 4a1dc3a
scope: S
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

## Review and first experiment (2026-11-29)

Decision: prodc does not change now. A client keeps blocks in its own repo.

- A solved block is already a passing scenario on a need.
- `action` fails the noun test (#92): no need points at an action. An adapter that reads a file the client generates would fit better than a noun.
- A move can be a view, an operation on the same view, or an external site. View links count only the first.
- A hand-written block list shows only the blocks somebody thought of. Refusals typed in code (an enum) make a new block fail the client's typecheck.
- The counts are steps and gaps. They are not cognitive load, which is measured with users.

crm did it without prodc: blocks per action in its action list, a typed refusal reason for invoices, and a test. In invoices, deliver and billing it found 13 blocks, 4 with no move.

Open again when a second project asks for the same.

## Acceptance criteria

- The model can name an action, its blocks and the moves of each block.
- `prodc status` shows a block with no move or no passing proof.

## Decision (2026-12-08)

Built in 0.11.14, without a `blocks` field and without an `action` noun.

- A block is an "If" need with a `path`.
- `prodc paths` counts clicks, page changes and links out over the view links.
- `prodc paths --views FILE` compares a design before it is built.

The acceptance criteria below were not built. A fix on the same page that is not a view, or on
another site, is not counted. Open a new issue if a client cannot write its blocks as needs.
