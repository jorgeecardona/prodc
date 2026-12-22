# Commands

Commands take `--config prodc.toml` (default) and `--json`, except: `report` and `sync` have no `--json`; `agent` takes neither; `portfolio` takes paths instead of `--config`. `prodc -C DIR …` runs as if started in `DIR`. Exit 0 ok · 1 gate failed · 2 config/load error.

## Read

A milestone is a set of needs. `release` is the older name, still works: in the YAML
(`releases:`), in `gate`, and in the `--json` keys.

| Command | Does | Example |
|---|---|---|
| `status` | The board: needs vs proofs, per who, with goals/milestones/roster/handoffs/recurrence/orphans `--json` carries `milestones` and `releases` (the same list), and `milestone` and `release` on each need; `release` is the older name, still works | `prodc status --client acme` |
| `lint` | CI gate. **Fails** on: a BROKEN proof, a BROKEN principle guard or `implemented_in`. **Warns** on: a need with no external evidence and no decision, an empty milestone, dupes, unlinked recurrence, stale evidence, importance off-scale/unrevisited, `who`-name variants, a contradiction left both-live, an orphaned or stale decision, a decision committed before its research settled or decided against it (`awaits`), a BROKEN source locator, a VIOLATED principle, tag hygiene, a need DELIVERED on declared proofs only, a `path` start or outcome that is not a view, an untyped view, flow-step shape (out of order, mixed, never reaches the terminal step). `--strict` makes warnings fail. A message repeated over several ids prints as one summary line; `--all-warnings` lists each id. `--write-baseline FILE` saves the current warnings; `--baseline FILE` then shows only the warnings not in it (numbers in a message are ignored, so a changed count or date still matches). See `[lint]`, `[flows]`, `[principles]` | `prodc lint --baseline lint-baseline.txt` |
| `gate <milestone>` | Milestone gate (`release` is the older name, still works). **Exits 1** while a need the milestone lists is not DELIVERED (triaged and draft needs too; withdrawn ones are left out), or while a need of a milestone marked `shipped:` is not DELIVERED (`regressed`). `--strict` also fails a need of the gated milestone on declared proofs only, or with no passing review. Unknown milestone: exit 2. `--json` names it in `milestone` and `release` | `prodc gate R-1 --strict` |
| `show <id>` | One need as a citable answer (grounds, warrant, sources, proofs), or one decision (what it serves, rejected, rests on, and BLOCKED/READY on the research it `awaits`) | `prodc show N-1` |
| `brief <client>` | Deprecated, removed in 0.12 (use `status --client`). Pre-meeting agenda for one client: its opinions and HOLEs, in plan order | `prodc brief acme` |
| `inbox` | Open decisions only a person can make: needs with no external evidence and no decision, and warrant reviews that returned `concerns` or `fail`. Each item lists its options as ready commands. It only lists; it never records an answer (#113). `--warrants` lists instead the delivered needs that still need a review, with their proofs and the `attest` command: no review, a verdict other than `pass`, or an AI review unless `[lint].ai_attestation = "counts"`. The current milestone comes first, then: did not pass, declared proofs only, not reviewed, AI only (#114) | `prodc inbox --warrants` |
| `plan` | Ranked backlog. With `milestones:` declared, the now-set ranks first: needs of the current milestone not DELIVERED, plus every BROKEN need; text output puts a `---- later` line after it. Order: BROKEN, then the order of the `milestones:` lists, then state, evidence and recurrence; DELIVERED last. `--revisit DAYS` (deprecated) lists only needs whose importance is undated or older than DAYS; `--include-drafts`. `--json` rows carry `goal`, `milestone`, `release`, `now` and `issues` (slugs of ready issues citing the need); the top level carries `current_milestone` and `current_release` (`{id, text}` or `null`) | `prodc plan --json` |
| `review` | Triage the capture funnel (captured and triaged needs): `--promote ID…` moves each one stage (captured to triaged, triaged to committed), `--promote-all` commits all of them (except any in `--drop`), `--drop ID…` (deletes a staged need, never a committed one); `--dry-run` | `prodc review --promote N-9` |
| `diff <snapshot>` | State changes since a saved `status --json` | `prodc diff last.json` |
| `portfolio <path>…` | Many boards, one scoreboard (+ totals footer); a path is a prodc.toml or a dir to discover boards under (prunes VCS/vendor/hidden dirs, `--max-depth` default 4) | `prodc portfolio projects/` |
| `dupes` | Deprecated, removed in 0.12 (`add` and `review` already check). Candidate duplicate need pairs by text similarity; `--threshold` overrides `[lint].duplicate_threshold` | `prodc dupes --threshold 0.7` |
| `views` | Each client's views as a tree (children under their parent), with the needs that point at each view (a `views:` proof or a `path` start or outcome) and their state. Flags `unjustified` (no need points at the view or any child, and `needless_ok` is false), `untyped` (`kind` is null) and `orphan` (no inbound link). The `in/out` column counts links; `--json` lists them with their `why`. `--links` prints each view's outgoing links and reasons. `--graph mermaid` prints one Mermaid flowchart per client (`-o PATH` writes it to a file). The last lines give `unreachable from an entry view` (views no entry view leads to (an entry is a view a need's `path.start` names)). `--client web` shows one client; `--json` for tools that draw the graph. See `[proofs.views]` in config.md | `prodc views --client web` |
| `paths` | Each need's `path` counted over the view links: clicks, page changes, links out of the start page. `--views FILE` compares a design before it is built (see [blocks](#count-clicks-to-get-past-a-block)). `--json` for tools. Exit 2 when no `views` adapter is configured or `FILE` does not load | `prodc paths --views design/web.json` |
| `recurrence` | Baselines shared across clients; `--suggest` (deprecated, removed in 0.12) proposes unlinked cross-client needs that could share one (set `variant_of` or `not_variant_of`); `--suggest --apply --baseline-id ID --file F` creates a shared baseline for the top group and links its members (`--dry-run` to preview); `--threshold` overrides `[lint].duplicate_threshold` | `prodc recurrence --suggest --apply --baseline-id B-1 --file needs/base.yaml` |
| `suggest [id]` | Candidate proof locators for HOLE needs, ranked by text similarity to adapter inventories; `--min-score --top --kind` (with `--kind` naming an `external` or `evalgate` proof, every recorded key is offered, ranked by score and not cut by `--min-score`; an evalgate suggestion is `metric>=current score`, so raise the threshold to the real bar); `--relink` works on BROKEN needs: it proposes a live inventory entry to replace each broken locator; `--apply` writes the best per need as a proof (with `--relink` it replaces the broken one; `--dry-run` to preview) | `prodc suggest H-1 --min-score 0.4 --apply` |
| `report` | Render the board as a shareable document for a PM to read, share, or print. `--format md` (default) is a readable markdown document; `--format html` is a single self-contained, interactive, read-only viewer (filter by state/client, search, expand a need, regroup by client/goal/milestone/state, print to PDF) with no external assets. `--format csv` writes one row per need (id, client, who, state, must, importance, goal, release, warrant, source type, proof detail, text) for a spreadsheet; `--format jira` writes Jira wiki markup and `--format confluence` writes Confluence storage format, both ready to paste. `-o PATH` (or `--out PATH`) writes a file. `--client ID` and `--goal ID` scope the needs. The user signal column adds the source type read from the locator, for example `secondary (ticket)`. Identifiers with `-` or `_` are shown as titles. With `--format md` only: `--title TEXT` replaces the heading, `--hide-empty` drops the explainer and an empty Open questions section, `--only-open` prints just the Open questions brief | `prodc report --format html -o status.html` |
| `sync` | Deprecated, removed in 0.12 (run your own script on `status --json`). Run the configured lifecycle callbacks (`[callbacks]`) for needs whose state changed since the last sync: resolves the board, diffs it against the state ledger, pipes each changed need + board context to the callback command as JSON on stdin, and writes the ledger forward. First run records a baseline and fires nothing; a failed callback is reported, exits non-zero, and leaves its need un-advanced so the next sync retries. `--dry-run` shows what would fire | `prodc sync` |
| `agent` | Print prodc's agent playbook so a coding agent runs prodc as the project's PM; `--write PATH` writes it into the repo (`--force` to overwrite) | `prodc agent >> AGENTS.md` |

### `status --json` summary

`summary` counts leaf needs only (a flow, a need with `children`, is not counted), so
`summary.total` can be lower than the number of needs in the YAML.

| Key | Is |
|---|---|
| `total`, `delivered`, `pending`, `hole`, `broken`, `unresolved` | needs per state |
| `must_hole` | deprecated, removed in 0.12: the same number as `hole` |
| `opinion` | needs with no primary or secondary source and no passing [machine-checked proof](config.md#machine-checked-proofs) |
| `evidence` | `{primary, secondary, assumption, opinion, machine_checked}`: needs by their warrant; `opinion` here is a need with no source and no machine check (#120) |
| `must_evidence` | deprecated, removed in 0.12: the same counts as `evidence` |
| `coverage` | `delivered / total` |
| `orphans` | proof scenarios that no need claims |

### `status` flags

| Flag | Effect |
|---|---|
| `--wide` | never clip need text |
| `--columns id,state,text,…` | flat table of just those columns (`id state grounds text who role warrant declared must opinion goal milestone release client`) |
| `--only-must` | deprecated, removed in 0.12: ignored |
| `--include-drafts` | include draft (staged) needs; by default they are hidden and uncounted (#60) |
| `--stale DAYS` | only needs whose newest `observed_at` is older than DAYS (`[lint].stale_after_days` makes it a lint warning) |
| `--client ID` / `--goal ID` / `--tag TAG` | scope board and coverage to one client / goal / tag |
| `--strict` | also exit 1 on any opinion |
| `--min-coverage 0.8` | exit 1 below that delivered/total |
| `--max-dangling N` | tolerate N BROKEN proofs (default 0) |
| `--max-orphans N` | exit 1 above N proofs claimed by no need |

Needs with `product: false` (deprecated) are listed out of scope and not counted.

### Count clicks to get past a block

A block is a need that starts with "If", with a `path` from where the user is stopped to where
they can fix it:

```yaml
- id: US-260
  text: If sevDesk is not connected, the owner can reach the connect page from the invoice list
  path: {start: "web:/sales/invoices", outcome: "web:/settings/integrations/$kind", max_clicks: 1}
```

To compare a design before building it:

1. Copy the client's views file.
2. Add or remove `links` (and `views`) in the copy.
3. Run:

```bash
prodc paths --views design/web.json
```

```text
need    clicks         max  page changes  links out  path
US-260  3 (over) -> 1  1    3 -> 1        14 -> 15   web:/sales/invoices -> web:/settings/integrations/$kind

In the design, not built: 1
  web: /sales/invoices -> /settings/integrations/$kind
```

`built -> design` shows where the two differ. "In the design, not built" is the list of links
left to build.

| Column | Counts |
|---|---|
| `clicks` | fewest links from start to outcome. `unreachable`: no route. `(over)`: more than `max_clicks` |
| `page changes` | links on that route that go to another `page`. A dialog or tab on the same page is not one |
| `links out` | distinct views linked from the start page. More links can lower clicks and add choices |

Limits:

- These are counts. They are not a measure of cognitive load, which is measured with users.
- prodc counts the shortest route, not the route a user finds.
- Links have no conditions. Only a test proof shows that the link appears when the block happens.
- A fix on the same page that is not a view, or on another site, is not counted.
- A block nobody wrote down as a need is not counted.

## Write

Each rewrites one YAML file, re-loads the whole model as validation, reverts on failure, prints the diff. All take `--dry-run` and `--expect-sha SHA256` (refuse if the file changed since you read it).

| Command | Does | Example |
|---|---|---|
| `set <id> key=value` | set one field; `key+=value` appends to a list, `key-=value` removes from it. On a decision, `needs+=<need-id>` adds a need it serves, `draft=false` promotes it, and `awaits+=<need-id>[@yes]` makes it wait on research (BLOCKED until that need's proofs settle). `importance=<n\|label>` (deprecated, removed in 0.12) is checked against the `[importance]` rubric | `prodc set N-2 proofs+=test:tests/test_x.py::test_y` |
| `capture <id> --kind K` | append a source (`K` = `primary`\|`secondary`\|`assumption`; old `interview`/`artifact`/`proxy`/`internal` still accepted); `--who --date --quote --locator --anchor --note --observed-at` (observed-at defaults to today, for staleness) | `prodc capture N-3 --kind primary --who Ana --date 2026-10-05 --quote "…"` |
| `accept <id> --who W --date D` | Deprecated, removed in 0.12 (use `set <id> proofs+=accept:who@date`). add an `accept:W@D` proof; `--revoke` removes it | `prodc accept N-2 --who jorge --date 2026-10-05` |
| `verdict <id> --judge J --screenshot S --version V --verdict pass\|concerns\|fail --date D` | record what a judge listed in `[visual].judges` said about a screenshot of a `visual: true` need. Only `pass` approves. `--score` keeps the judge's number ([visual](visual.md#judge-how-a-need-looks)) | `prodc verdict N-1 --judge uiclip --screenshot a.png --version 3f2a1c --verdict pass --date 2026-10-05` |
| `attest <id> --by X --date D --verdict V --human\|--ai` | record a review that the proofs establish the need. `--verdict pass\|concerns\|fail` is required (only pass clears it; anything else warns). Say who reviewed with `--human` or `--ai`: one of the two is required. `--comment` keeps the feedback | `prodc attest N-1 --by claude-fable-5-1 --ai --date 2026-10-05 --verdict pass` |
| `outcome <id> --landed\|--not-landed --by X --date D` | Deprecated, removed in 0.12 (edit the `outcome:` field). record whether a delivered need moved its goal; `--evidence` says what was observed. `--not-landed` keeps the need DELIVERED but makes its confidence weak and drops it from its goal (#97) | `prodc outcome N-1 --not-landed --by jorge --date 2026-10-24 --evidence "flat for 4 weeks"` |
| `withdraw <id> --reason R` | record a decision against the need: off the board + out of coverage, the record kept; `--kind wont_do\|out_of_scope\|duplicate`, `--of` (the original, required for duplicate), `--principle` (the vision it rests on); `--date` defaults to today | `prodc withdraw N-7 --reason "dup" --kind duplicate --of N-3` |
| `withdraw decision <id> --reason R` / `reinstate decision <id>` | supersede / restore a decision (noun-first; an id is unique across needs, roles, principles and decisions) | `prodc withdraw decision D-1 --reason "superseded by D-7"` |
| `reinstate <id>` | remove a need's withdrawal, putting it back on the board (errors if not withdrawn) | `prodc reinstate N-7` |
| `add need <id> --text T --who W --file F` | new need with agent provenance; `--kind assumption\|secondary` (never primary: earned by a real user, not an agent); warns on a possible duplicate, `--strict-dupes` refuses, `--no-dupe-check` skips; `--draft` stages it off the board (promote with `review --promote <id>`, or `set <id> draft=false`) | `prodc add need N-9 --text "…" --who bot --file needs/bot.yaml --draft` |
| `add role <id> --text T --file F` | declare a Role in `F`'s `roles:` list (new file created if needed); duplicate id refused | `prodc add role owner --text "owns the roastery" --file needs/roles.yaml` |
| `add principle <id> --text T --file F` | declare a principle (the vision); `--scope` (must be in `[principles].scopes`, default `product`), `--implemented-in LOCATOR` (the one place the values live), `--proof LOCATOR` (repeatable guard tests → ENFORCED/VIOLATED); `--from-need <id>` promotes a need, copying its text + sources | `prodc add principle P-1 --text "local-first" --file needs/principles.yaml` |
| `revise principle <id> [--text] [--date]` | re-state a principle; re-stamps `revised_at`, which flags decisions taken under the old version for re-review | `prodc revise principle P-1 --text "…"` |
| `add decision <id> --text T --needs IDS --file F` | the solution chosen for a need (OST); `--alternative` (repeatable, the rejected options), `--consequences`, `--principles`, `--date` | `prodc add decision D-1 --text "store as FLAC" --needs N-1 --alternative WAV --file needs/decisions.yaml` |

`set` fields: `text description who role claim goal variant_of client product draft` (deprecated: `must importance release`); lists: `proofs children contradicts tags`. On a decision, `set D-1 awaits+=Q-1@yes` adds research it waits on and `awaits-=Q-1@yes` drops it; `set D-1 needs+=N-1` / `needs-=N-1` changes what it serves; `set D-1 draft=false` promotes a draft, and is refused while it serves no need.

An idea with no need yet is a draft decision: `add decision D-1 --draft --text "…" --file F` (no `--needs`). `status` lists it under `ideas` (`--json`: `ideas`), it is not counted or reported, and `[lint].draft_max_age_days` warns when it gets old.

## Issues

The issue register is `docs/issues/*.md`, one file per issue, graded by the folder's
`config.toml`. All take `--json`. prodc reads the files matched by `[prodc].issues`, or the
register it finds from the project root when that key is not set. Set `PRODC_ISSUES_DIR` to
name the folder when it is somewhere else (`CABILDO_ISSUES_DIR` is still read).

| Command | Does |
|---|---|
| `issue board [--status S] [--area A] [--owner O]` | issues ready to pick up and what the rest waits on; a filter gives a flat list |
| `issue next [--limit N] [--owner H]` | the ready issue to work on next. Walks the now-set of `plan` in order and takes the ready issues that cite each need. With `--owner`, issues that owner holds count as ready. `--json`: `milestone`, also as `release` (`{id, text, open_needs}`), `pick`, `candidates`, `needs_without_issue`, `skip`. Exit 0 with a pick or a skip; exit 2 when the board does not load |
| `issue list [--need ID] [--config F]` | each issue, the needs it serves, and each need's state; `--need` keeps one need's issues |
| `issue show <name>` | print one issue (a filename or part of its slug) |
| `issue file --title T --area A --body B [--need ID] [--blocked-by SLUG] [--field K=V]` | file a new issue (`--body -` reads stdin). `--need` (repeatable) names a need it serves; an unknown id is refused (exit 2). With no `--need` it files and warns "issue serves no need". With `field_order` set, it must list `needs` (and `sources`), or the command refuses them |
| `issue update <name> [--title] [--status] [--area] [--owner NAME] [--blocked-by SLUG \| --clear-blocked-by] [--clear-needs] [--field K=V]` | change only what you pass. An in-progress issue needs an owner; `--owner none` clears it. `--field K=` with no value clears that field; `--clear-needs` is the same as `--field needs=` |
| `issue close <name> --fixed-in SHA` | mark done; the file stays, carrying the sha. Prints each linked need's state and warns "closed but unproven" when one is not DELIVERED (exit 0) |
| `issue check` | grade the folder against its `config.toml`; exit 1 on problems |
| `issue reindex` | rewrite the README index table |

`issue next` gives `skip` when it has no pick:

| `skip` | Means |
|---|---|
| `no-board` | no `prodc.toml`, or no need on the board |
| `no-register` | no `docs/issues/` folder |
| `no-releases` | no `milestones:` declared, so there is no current milestone |
| `all-delivered` | every milestone is DELIVERED |
| `no-linked-issue` | no ready issue cites a need in the now-set; see `needs_without_issue` |

## MCP

| Command | Does |
|---|---|
| `mcp serve` | run the MCP server on stdio (needs `prodc[mcp]`) |
| `mcp install [--client claude\|cursor\|vscode\|codex] [--scope project\|user] [--command CMD] [--dry-run]` | add the `prodc` entry to the client's project config |
| `mcp uninstall [--client ...] [--dry-run]` | remove the `prodc` entry |

See [mcp.md](mcp.md).
