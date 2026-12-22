"""The command handlers: one ``_cmd_*`` per subcommand, plus their non-render helpers.

Each handler loads the model (via :func:`prodc.cli.common.load_or_report`), does its command's
work against the engine, and prints through the text renderers or the JSON serialisers. The
argparse wiring that dispatches to these lives in :mod:`prodc.cli.app`.
"""

from __future__ import annotations

import argparse
import importlib.resources
import json
import re
import sys
from dataclasses import asdict, replace
from datetime import date
from pathlib import Path
from typing import cast

from ..board import annotate_need_warnings, draft_age_warning, gather
from ..callbacks import advance_ledger, fire, read_ledger, transitions, write_ledger
from ..catalog import CATALOG
from ..catalog import find as find_catalog_entry
from ..config import Config, ConfigError
from ..dedup import (
    VariantGroup,
    duplicate_pairs,
    matches_for,
    tag_warnings,
    variant_suggestions,
)
from ..deprecation import warn_deprecated
from ..glossary import glossary_findings
from ..inbox import inbox, warrant_queue
from ..issues import issue_findings, ready_by_need
from ..loader import LoaderError, load
from ..model import (
    Decision,
    Need,
    NeedResult,
    NeedState,
    PrincipleState,
    Source,
    SourceKind,
    Stage,
    board_needs,
    is_research_board,
)
from ..report import render_markdown
from ..report_export import export_rows, render_confluence, render_csv, render_jira
from ..report_html import render_html
from ..status import (
    ProofSuggestion,
    RelinkSuggestion,
    active_decisions,
    applicable_needs,
    awaits_warnings,
    contradictions,
    current_release,
    decision_readiness,
    decisions_for,
    evidence_age_days,
    flow_step_warnings,
    importance_revisit_due,
    now_ids,
    orphaned_decisions,
    path_report,
    principle_report,
    proof_suggestions,
    recurrence,
    release_gate,
    release_warnings,
    relink_suggestions,
    resolve,
    stale_decisions,
    summarize,
    unjustified_stories,
    view_entry_warnings,
    view_inventory,
    view_link_errors,
    view_report,
    view_unreachable,
)
from ..views import ViewInventoryError
from ..views import load_file as load_views_file
from ..writer import (
    Edit,
    WriteError,
    accept,
    add_decision,
    add_need,
    add_principle,
    add_proof,
    add_role,
    attest,
    capture_source,
    delete_need,
    is_decision_id,
    link_variant_group,
    record_outcome,
    record_verdict,
    reinstate,
    reinstate_decision,
    reinstate_principle,
    relink_proof,
    revise_principle,
    set_decision,
    set_field,
    set_importance,
    withdraw,
    withdraw_decision,
    withdraw_principle,
)
from .common import (
    RepoRow,
    deprecations,
    discover_configs,
    emit_edit,
    exit_code,
    git_rev,
    load_or_report,
    portfolio_totals,
)
from .render import (
    COLUMNS,
    provenance_counts,
    render,
    render_brief,
    render_columns,
    render_contradictions,
    render_decision_show,
    render_decisions,
    render_gate,
    render_goals,
    render_handoffs,
    render_inbox,
    render_look_gaps,
    render_orphans,
    render_out_of_scope,
    render_paths,
    render_plan,
    render_portfolio,
    render_principles,
    render_recurrence,
    render_releases,
    render_roles,
    render_show,
    render_views,
    render_views_mermaid,
    summary_line,
)
from .serialize import (
    brief_json,
    decision_show_json,
    dup_payload,
    gate_json,
    inbox_json,
    plan_json,
    show_json,
    to_json,
    variant_payload,
)


def _lint_errors(results: list[NeedResult], decisions: list[Decision]) -> list[str]:
    """Hard problems a lint gate fails on: a dangling proof."""
    return [
        f"{r.need.id}: BROKEN proof: {'; '.join(r.detail)}"
        for r in sorted(results, key=lambda x: x.need.id)
        if r.state is NeedState.BROKEN
    ]


def _opinion_warnings(
    results: list[NeedResult], decisions: list[Decision]
) -> list[tuple[str, str]]:
    """A warning for each committed need with no external evidence and no decision (#86).

    An active decision records the commitment, so it clears the warning. It does not make the
    need evidenced: ``is_opinion`` stays true, so the need still reads WEAK.
    """
    decided = {nid for d in active_decisions(decisions) for nid in d.needs}
    out: list[tuple[str, str]] = []
    for r in sorted(results, key=lambda x: x.need.id):
        need = r.need
        if not (need.counts_toward_coverage and need.stage is Stage.COMMITTED):
            continue
        if need.is_opinion and need.id not in decided:
            has = "only an assumption" if need.only_assumption else "no source"
            out.append(
                (
                    need.id,
                    f"no external evidence ({has}): add a secondary or primary source that "
                    "records why it is wanted, or record the decision that commits to it (#86)",
                )
            )
    return out


_VOLATILE_COUNT = re.compile(r"\d+")


def baseline_key(wid: str, warning: str) -> str:
    """The stable key of one warning: its id and its message with every number replaced by ``N``.

    Numbers in a message are counts and dates that change from run to run, so a baseline written
    today still matches the same warning tomorrow.
    """
    return f"{wid}\t{_VOLATILE_COUNT.sub('N', warning)}"


def write_baseline(path: Path, warnings: list[tuple[str, str]]) -> None:
    """Save the keys of ``warnings`` to ``path``, one per line, sorted, so the file diffs well."""
    keys = sorted({baseline_key(i, w) for i, w in warnings})
    path.write_text("".join(f"{k}\n" for k in keys), encoding="utf-8")


def read_baseline(path: Path) -> frozenset[str]:
    """The warning keys saved in ``path``. Blank lines are skipped."""
    lines = path.read_text(encoding="utf-8").splitlines()
    return frozenset(ln for ln in lines if ln.strip())


def group_repeats(warnings: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Replace each warning message that repeats over several ids with one summary line.

    The summary sits where the first one was and gives the count, so one new warning stands out
    in a long list (#87). ``--strict`` and ``--all-warnings`` skip this and list each id.
    """
    counts: dict[str, int] = {}
    for _, w in warnings:
        counts[w] = counts.get(w, 0) + 1
    out: list[tuple[str, str]] = []
    placed: set[str] = set()
    for item in warnings:
        n = counts[item[1]]
        if n < 2:
            out.append(item)
        elif item[1] not in placed:
            placed.add(item[1])
            out.append((f"{n} ids", f"{item[1]} (pass --all-warnings to list them)"))
    return out


def cmd_lint(args: argparse.Namespace) -> int:
    """Gate the board: fail on hard problems (BROKEN); list hygiene warnings.

    The red-gate counterpart to `status`. Drift is a CI failure, not something you notice
    by eye. `--strict` also fails on any hygiene warning.
    """
    loaded = load_or_report(args, print_deprecations=False)
    if loaded is None:
        return 2
    cfg, model = loaded
    needs = list(model.needs)
    results = resolve(needs, cfg.adapters, cfg.source_adapters)
    annotate_need_warnings(results, needs, cfg)
    by_id = {r.need.id: r for r in results}
    # The principle ripple: a need withdrawn citing a principle that was revised *after* the decision
    # comes back up. The frame it was judged against has changed. A warning, never a hard
    # error; prodc flags, the PM re-decides. The same loop grades each principle's guards (#89): a
    # BROKEN guard/implemented_in is a hard error (a dangling locator), a VIOLATED guard warns (the
    # code contradicts a stated principle (surfaced, but the PM owns the reconcile).
    principle_errors: list[str] = []
    principle_warnings: list[tuple[str, str]] = []
    for rep in principle_report(needs, list(model.principles), cfg.adapters):
        if rep.principle.withdrawn is not None:
            continue  # withdrawn principle: guard state is not evaluated
        for n in rep.stale:
            if n.id in by_id and n.withdrawn is not None:
                by_id[n.id].warnings.append(
                    f"withdrawn per principle {rep.principle.id} on {n.withdrawn.date}, but "
                    f"{rep.principle.id} was revised {rep.principle.revised_at}: re-review the decision"
                )
        if rep.state is PrincipleState.BROKEN:
            principle_errors.append(
                f"{rep.principle.id}: BROKEN principle guard: a proof or implemented_in locator "
                "resolves to nothing"
            )
        elif rep.state is PrincipleState.VIOLATED:
            principle_warnings.append(
                (
                    rep.principle.id,
                    "VIOLATED: a guard failed: the code contradicts this principle; reconcile the "
                    "code or revise the principle",
                )
            )
    # Unresolved contradiction: two needs oppose each other yet BOTH are still live. The product
    # vision has not decided between them. A warning on both sides (withdraw one out_of_scope citing
    # the principle that decides, or reconcile them).
    for c in contradictions(needs):
        if not c.unresolved:
            continue
        for near, far in ((c.a, c.b), (c.b, c.a)):
            if near.id in by_id:
                by_id[near.id].warnings.append(
                    f"unresolved contradiction with {far.id}: both live, the vision has not "
                    "decided yet (withdraw one out_of_scope citing the principle, or reconcile)"
                )
    errors = _lint_errors(results, list(model.decisions)) + principle_errors
    errors += [*cfg.notices, *model.notices]  # what the load ignored or read as an old name (#96)
    warnings = [
        (r.need.id, w) for r in sorted(results, key=lambda x: x.need.id) for w in r.warnings
    ] + principle_warnings
    # Decision drift (keyed by the decision id, not a need): a decision left serving only
    # withdrawn/non-product needs is engineering with no live product reason; a decision decided
    # under a principle that was revised later comes back up (the same ripple a withdrawal gets).
    decisions = list(model.decisions)
    warnings += _opinion_warnings(results, decisions)
    for d in orphaned_decisions(decisions, needs):
        warnings.append(
            (
                d.id,
                "decision serves only withdrawn/non-product needs: re-tie it to a live need or withdraw it",
            )
        )
    for d in decisions:
        if d.draft and d.withdrawn is None:
            aged = draft_age_warning(d.draft_added, cfg.draft_max_age_days)
            if aged is not None:
                warnings.append((d.id, aged))
    for d, pid in stale_decisions(decisions, list(model.principles)):
        warnings.append(
            (
                d.id,
                f"decided {d.decided_at} under principle {pid}, revised later. Re-review this solution",
            )
        )
    # Research a decision waits on (#93): committed too early, decided against its own result,
    # waiting on abandoned research, or on a product need.
    warnings += awaits_warnings(
        decisions, needs, decision_readiness(decisions, needs, cfg.adapters)
    )
    # Tag hygiene (#80): the flat tag space is undeclared, so flag singletons, near-duplicate
    # spellings, and a tag standing in for a declared goal/role/release/client (structure hiding).
    structural_ids = (
        {g.id for g in model.goals}
        | {p.id for p in model.roles}
        | {r.id for r in model.releases}
        | {n.client for n in needs if n.client is not None}
    )
    warnings += tag_warnings(needs, structural_ids, cfg.duplicate_threshold)
    # Releases: an empty release.
    warnings += release_warnings(results, list(model.releases))
    # View inventory hygiene (#102, #106, #104, #108): an untyped view, an orphan view, a link
    # without its reason, and (opt in) a view no need points at. A dangling link is an error.
    errors += view_link_errors(cfg.adapters)
    warnings += [("views", w) for w in view_entry_warnings(results, cfg.adapters)]
    need_ids = {n.id for n in needs}
    for row in view_report(results, cfg.adapters):
        if row.untyped:
            warnings.append((row.view.key, "view has no kind: set it in the inventory file (#102)"))
        if row.orphan:
            warnings.append(
                (
                    row.view.key,
                    "orphan view: no link leads here; link it, or have a need's path start here (#106)",
                )
            )
        if not row.justified and cfg.unjustified_views is not None:
            msg = "unjustified view: no need points at it; add a need or set needless_ok (#108)"
            if cfg.unjustified_views == "error":
                errors.append(f"{row.view.key}: {msg}")
            else:
                warnings.append((row.view.key, msg))
        for lk in row.outbound:
            if lk.why is None and cfg.link_without_why is not None:
                msg = f"link to {lk.target} has no why (#104)"
                if cfg.link_without_why == "error":
                    errors.append(f"{row.view.key}: {msg}")
                else:
                    warnings.append((row.view.key, msg))
            if lk.need is not None and lk.need not in need_ids:
                warnings.append(
                    (row.view.key, f"link to {lk.target} cites unknown need {lk.need} (#104)")
                )
    if cfg.unjustified_stories is not None:
        msg = "unjustified component: no need points at any of its stories"
        for key in unjustified_stories(needs, cfg.adapters):
            if cfg.unjustified_stories == "error":
                errors.append(f"{key}: {msg}")
            else:
                warnings.append((key, msg))
    # Issues (#36): the engineering work joined to needs through `needs:` and `sources:`.
    issue_errors, issue_warnings = issue_findings(model.issues, results, cfg.source_adapters)
    errors += issue_errors
    warnings += issue_warnings
    if model.issues_skipped:
        warnings.append(
            (
                "issues",
                f"{len(model.issues_skipped)} issue file(s) have no front matter or break the issue "
                "format and were skipped: run prodc issue check (#36)",
            )
        )
        warnings += [("issues", why) for why in model.issues_skipped]
    # Glossary (#72): every listed term is defined for the need's client, and a term does not mean
    # two things between its global and a client definition.
    term_errors, term_warnings = glossary_findings(model.glossary, needs)
    errors += term_errors
    warnings += term_warnings
    # Flow step hygiene (#90): once [flows].steps declares a vocabulary, grade each journey's
    # shape: never-terminal, out-of-order, mixed bare/stepped. Silent when no vocab is declared.
    warnings += flow_step_warnings(needs, cfg.flow_steps)
    # Catalog coverage: when [principles].packs declares a pack, every checkable entry in that pack
    # should either be present (active or withdrawn) or explicitly declined. Missing entries surface
    # as warn by default; set [lint].missing_catalog_principles = "error" for a CI gate.
    if cfg.principle_packs and cfg.missing_catalog_principles != "off":
        present_ids = {p.id for p in model.principles}
        for entry in CATALOG:
            if entry.pack not in cfg.principle_packs:
                continue
            if not (entry.checkable or entry.sign_off):
                continue
            if entry.id not in present_ids:
                msg = (
                    f"catalog principle {entry.id!r} ({entry.title}) is not in the board; "
                    "add it with 'prodc add principle --from-catalog' or "
                    "'--decline <reason>' to record why it was skipped"
                )
                if cfg.missing_catalog_principles == "error":
                    errors.append(f"{entry.id}: {msg}")
                else:
                    warnings.append((entry.id, msg))
    # Unfilled slots: a principle text that still contains a {slot} pattern was written from a
    # template and not filled in. Always a warning (a principle with a slot is under-specified).
    _SLOT_RE = re.compile(r"\{[^}]+\}")
    for p in model.principles:
        if p.withdrawn is not None:
            continue
        slots = _SLOT_RE.findall(p.text)
        if slots:
            warnings.append((p.id, f"principle text has unfilled slot(s): {', '.join(slots)}"))
    warnings += [("deprecated", line) for line in deprecations(cfg, model)]
    if args.write_baseline:
        write_baseline(Path(args.write_baseline), warnings)
        print(f"lint: wrote {len(warnings)} warning(s) to {args.write_baseline}", file=sys.stderr)
    if args.baseline:
        try:
            known = read_baseline(Path(args.baseline))
        except OSError as exc:
            print(f"prodc: cannot read baseline {args.baseline}: {exc}", file=sys.stderr)
            return 2
        warnings = [(i, w) for i, w in warnings if baseline_key(i, w) not in known]
    if not (args.all_warnings or args.strict):
        warnings = group_repeats(warnings)
    if args.json:
        print(
            json.dumps(
                {"errors": errors, "warnings": [{"id": i, "warning": w} for i, w in warnings]},
                indent=2,
            )
        )
    else:
        for e in errors:
            print(f"  ERROR  {e}")
        for nid, w in warnings:
            print(f"  warn   {nid}: {w}")
        print(f"lint: {len(errors)} error(s), {len(warnings)} warning(s)")
    if errors or (args.strict and warnings):
        return 1
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    if args.only_must:
        warn_deprecated("--only-must", "every need is needed: drop the flag")
    loaded = load_or_report(args)
    if loaded is None:
        return 2
    cfg, model = loaded
    needs = list(model.needs)
    # Draft needs (#60) are staged: kept off the counted board (and coverage, recurrence,
    # orphans) until promoted with `set <id> draft=false`, unless --include-drafts is passed.
    draft_count = sum(1 for n in needs if n.draft and not n.is_withdrawn)
    triaged = [n for n in needs if n.stage is Stage.TRIAGED and not n.is_withdrawn]
    withdrawn_count = sum(1 for n in needs if n.is_withdrawn)
    # Break withdrawals down by kind (#74 follow-up), so "declined but valid" (out_of_scope) is
    # legible on the board apart from plain won't-do; wont_do is the implicit default, not listed.
    withdrawn_kinds: dict[str, int] = {}
    for n in needs:
        if n.withdrawn and n.withdrawn.kind.value != "wont_do":
            withdrawn_kinds[n.withdrawn.kind.value] = (
                withdrawn_kinds.get(n.withdrawn.kind.value, 0) + 1
            )
    needs = board_needs(needs, include_drafts=args.include_drafts)
    # Scoped coverage (#49): restrict the board + coverage to a subset, so the number people
    # act on (this client, this goal) isn't diluted by the whole mixed board.
    if args.client:
        needs = applicable_needs(needs, args.client)
    if args.goal:
        needs = [n for n in needs if n.goal == args.goal]
    if args.tag:
        needs = [n for n in needs if args.tag in n.tags]
    if args.stale is not None:
        today = date.today()
        needs = [
            n
            for n in needs
            if (age := evidence_age_days(n, today)) is not None and age > args.stale
        ]
    board = gather(cfg, model, needs=needs, annotate_warnings=True)
    results = board.results
    summary = board.summary
    orphan_map = board.orphans
    recs = board.recurrence
    goal_cov, ungoaled = board.goal_cov, board.ungoaled
    rel_cov = board.rel_cov
    role_cov, unroled = board.role_cov, board.unroled
    hos = board.handoffs

    if args.columns:
        bad = [c for c in args.columns if c not in COLUMNS]
        if bad:
            print(
                f"prodc: unknown column(s) {', '.join(bad)} (available: {', '.join(COLUMNS)})",
                file=sys.stderr,
            )
            return 2

    if args.json:
        print(
            to_json(
                results,
                summary,
                orphan_map,
                recs,
                goal_cov,
                ungoaled,
                rel_cov,
                role_cov,
                unroled,
                hos,
                principles=board.principles,
                decisions=list(model.decisions),
                research=board.research,
            )
        )
    else:
        commit = git_rev(cfg.root)
        print(f"prodc status: {cfg.board_name}{f' @ {commit}' if commit else ''}")
        print(summary_line(summary, board.research))
        if draft_count and not args.include_drafts:
            print(f"drafts: {draft_count} staged (hidden; --include-drafts to show) (#60)")
        if triaged and not args.include_drafts:
            print(f"triaged: {len(triaged)} reviewed, not committed (not counted) (#77)")
            for n in sorted(triaged, key=lambda x: x.id):
                print(f"  {n.id:<12} {n.text[:70]}")
        if withdrawn_count:
            extra = ", ".join(f"{c} {k}" for k, c in sorted(withdrawn_kinds.items()))
            suffix = f" ({extra})" if extra else ""
            print(f"withdrawn: {withdrawn_count} (decided against){suffix} (#74)")
        visible = [r for r in results if r.need.product]
        if args.columns:
            print(render_columns(visible, args.columns))
            return exit_code(args, summary, sum(len(v) for v in orphan_map.values()))
        print(render(visible, wide=args.wide, research=board.research))
        looks = render_look_gaps(results)
        if looks:
            print(looks)
        out_of_scope = [r for r in results if not r.need.product]
        if out_of_scope:
            print(render_out_of_scope(out_of_scope))
        if model.goals:
            print(render_goals(goal_cov, ungoaled, board.research))
        if model.releases:
            print(render_releases(rel_cov, board.research))
        if model.roles:
            print(render_roles(role_cov, unroled, board.research))
        if hos:
            print(render_handoffs(hos))
        if recs:
            print(render_recurrence(recs))
        if model.principles:
            print(render_principles(board.principles))
        if model.decisions:
            ready = decision_readiness(list(model.decisions), list(model.needs), cfg.adapters)
            print(render_decisions(list(model.decisions), needs=list(model.needs), readiness=ready))
        unresolved = [c for c in contradictions(list(model.needs)) if c.unresolved]
        if unresolved:
            print(render_contradictions(unresolved))
        if orphan_map:
            print(render_orphans(orphan_map))

    return exit_code(args, summary, sum(len(v) for v in orphan_map.values()))


def cmd_show(args: argparse.Namespace) -> int:
    loaded = load_or_report(args)
    if loaded is None:
        return 2
    cfg, model = loaded
    needs = list(model.needs)
    by_id = {r.need.id: r for r in resolve(needs, cfg.adapters, cfg.source_adapters)}
    r = by_id.get(args.need_id)
    if r is None:
        decision = next((d for d in model.decisions if d.id == args.need_id), None)
        if decision is None:
            print(f"prodc: no need or decision '{args.need_id}'", file=sys.stderr)
            return 2
        # A decision is citable too (#95): the same warnings lint raises for it, shown inline.
        warnings: list[str] = []
        if decision in orphaned_decisions(list(model.decisions), needs):
            warnings.append("serves only withdrawn/non-product needs: re-tie it or withdraw it")
        warnings += [
            f"decided {decision.decided_at} under principle {pid}, revised later. Re-review"
            for d, pid in stale_decisions(list(model.decisions), list(model.principles))
            if d is decision
        ]
        ready = decision_readiness([decision], needs, cfg.adapters).get(decision.id)
        warnings += [
            w for _, w in awaits_warnings([decision], needs, {decision.id: ready} if ready else {})
        ]
        print(
            decision_show_json(decision, warnings, ready)
            if args.json
            else render_decision_show(decision, needs, warnings, ready)
        )
        return 0
    decisions = decisions_for(args.need_id, list(model.decisions))  # the 'how' behind this need
    work = [i for i in model.issues if args.need_id in i.needs]  # the issues that serve it
    print(
        show_json(r, decisions=decisions, issues=work)
        if args.json
        else render_show(
            r, cfg.importance_label(r.need.importance), decisions=decisions, issues=work
        )
    )
    return 0


def cmd_brief(args: argparse.Namespace) -> int:
    """Pre-meeting agenda for one client: its applicable needs that lack evidence or proof."""
    warn_deprecated("prodc brief", "use prodc status --client <id>")
    loaded = load_or_report(args)
    if loaded is None:
        return 2
    cfg, model = loaded
    needs = list(model.needs)
    if not any(n.client == args.client for n in needs):
        # shared baselines apply to everyone, so an unknown client would otherwise
        # silently return a baselines-only brief: guard the likely typo instead.
        print(f"prodc: no needs for client '{args.client}'", file=sys.stderr)
        return 2
    scoped = applicable_needs(needs, args.client)
    results = resolve(scoped, cfg.adapters, cfg.source_adapters)
    # "Confirm still wanted" (#58): needs whose evidence is older than the stale threshold, to
    # re-check with the client in the meeting. Only when [lint].stale_after_days is configured.
    stale: list[tuple[NeedResult, int]] = []
    if cfg.stale_after_days is not None:
        today = date.today()
        for r in results:
            age = evidence_age_days(r.need, today)
            if age is not None and age > cfg.stale_after_days:
                stale.append((r, age))
    print(
        brief_json(args.client, results, stale)
        if args.json
        else render_brief(args.client, results, stale)
    )
    return 0


def cmd_inbox(args: argparse.Namespace) -> int:
    """List the open decisions only a person can make, with the options ready (#113)."""
    loaded = load_or_report(args)
    if loaded is None:
        return 2
    cfg, model = loaded
    if args.warrants:
        needs = board_needs(list(model.needs), include_drafts=False)
        results = resolve(needs, cfg.adapters, cfg.source_adapters)
        current = current_release(results, list(model.releases))
        items = warrant_queue(results, ai_counts=cfg.ai_attestation == "counts", current=current)
    else:
        items = inbox(list(model.needs), list(model.decisions))
    print(inbox_json(items) if args.json else render_inbox(items))
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    """Emit a ranked backlog from recorded inputs: the release order, then state and evidence."""
    loaded = load_or_report(args)
    if loaded is None:
        return 2
    cfg, model = loaded
    needs = board_needs(list(model.needs), include_drafts=args.include_drafts)  # drafts off (#60)
    results = resolve(needs, cfg.adapters, cfg.source_adapters)
    recurrence_counts = {rec.baseline.id: rec.count for rec in recurrence(needs)}
    releases = list(model.releases)
    current = current_release(results, releases)  # from the whole board, before --revisit
    now = now_ids(results, releases)
    revisit = args.revisit is not None
    if revisit:
        warn_deprecated("prodc plan --revisit", "put the order of work in milestones: needs:")
        today = date.today()
        results = [r for r in results if importance_revisit_due(r.need, today, args.revisit)]
    if args.json:
        cited = {n: tuple(i.slug for i in found) for n, found in ready_by_need(cfg.root).items()}
        print(
            plan_json(
                results, recurrence_counts, revisit=revisit, now=now, current=current, issues=cited
            )
        )
    else:
        print(render_plan(results, recurrence_counts, revisit=revisit, now=now, current=current))
    return 0


def cmd_gate(args: argparse.Namespace) -> int:
    """Exit 1 while the release cannot ship, 2 for an unknown release id (PD-21)."""
    loaded = load_or_report(args)
    if loaded is None:
        return 2
    cfg, model = loaded
    releases = list(model.releases)
    release = next((r for r in releases if r.id == args.release), None)
    if release is None:
        known = ", ".join(r.id for r in releases) or "none declared"
        print(f"prodc: no milestone '{args.release}' (milestones: {known})", file=sys.stderr)
        return 2
    # every need, drafts and triaged too: a listed need that is off the board still blocks
    results = resolve(list(model.needs), cfg.adapters, cfg.source_adapters)
    report = release_gate(
        release,
        releases,
        results,
        strict=args.strict,
        ai_counts=cfg.ai_attestation == "counts",
    )
    print(gate_json(report) if args.json else render_gate(report))
    return 0 if report.passed else 1


def cmd_set(args: argparse.Namespace) -> int:
    """Set or append one field on an existing need, validated against the loader."""
    cfg_path = Path(args.config)
    if not cfg_path.exists():
        print(f"prodc: no config at {cfg_path}", file=sys.stderr)
        return 2
    try:
        cfg = Config.load(cfg_path)
        # `set importance=…` goes through its own path so the value is checked against the
        # rubric and `importance_set_at` is stamped in the same edit (#59).
        key, sep, raw = args.assignment.partition("=")
        name = key.strip().rstrip("+-")
        if name == "needs" or (name in ("awaits", "draft") and is_decision_id(cfg, args.need_id)):
            # Decision keys: what it serves, its research (#93), and draft=false to promote.
            edit = set_decision(
                cfg,
                args.need_id,
                args.assignment,
                expect_sha=args.expect_sha,
                dry_run=args.dry_run,
            )
        elif sep and "+" not in key and key.strip() == "importance":
            level = cfg.resolve_importance(raw)
            edit = set_importance(
                cfg,
                args.need_id,
                level,
                date.today().isoformat(),
                expect_sha=args.expect_sha,
                dry_run=args.dry_run,
            )
        else:
            edit = set_field(
                cfg,
                args.need_id,
                args.assignment,
                expect_sha=args.expect_sha,
                dry_run=args.dry_run,
            )
    except (ConfigError, WriteError) as exc:
        print(f"prodc: {exc}", file=sys.stderr)
        return 2
    return emit_edit(edit, args.dry_run, args.json)


def cmd_add(args: argparse.Namespace) -> int:
    """Create a new need (with an assumption/secondary provenance source) or declare a role (#52)."""
    cfg_path = Path(args.config)
    if not cfg_path.exists():
        print(f"prodc: no config at {cfg_path}", file=sys.stderr)
        return 2
    if args.need_id is None and getattr(args, "from_catalog", None) is None:
        print(
            "prodc: add requires an id (or --from-catalog for a catalog principle)", file=sys.stderr
        )
        return 2
    if args.noun == "role":
        if args.text is None:
            print("prodc: add role requires --text", file=sys.stderr)
            return 2
        if args.need_id is None:
            print("prodc: add role requires an id", file=sys.stderr)
            return 2
        try:
            cfg = Config.load(cfg_path)
            edit = add_role(
                cfg,
                args.need_id,
                args.text,
                file=args.file,
                expect_sha=args.expect_sha,
                dry_run=args.dry_run,
            )
        except (ConfigError, LoaderError, WriteError) as exc:
            print(f"prodc: {exc}", file=sys.stderr)
            return 2
        return emit_edit(edit, args.dry_run, args.json)
    if args.noun == "principle":
        from_catalog = getattr(args, "from_catalog", None)
        decline = getattr(args, "decline", None)
        if from_catalog is not None:
            entry = find_catalog_entry(from_catalog)
            if entry is None:
                print(f"prodc: catalog entry {from_catalog!r} not found", file=sys.stderr)
                return 2
            try:
                cfg = Config.load(cfg_path)
                if entry.scope not in cfg.principle_scopes:
                    print(
                        f"prodc: {entry.id} has scope {entry.scope!r}; add it to "
                        f"[principles].scopes in prodc.toml first",
                        file=sys.stderr,
                    )
                    return 2
                catalog_source = Source(kind=SourceKind.SECONDARY, locator=entry.url)
                edit = add_principle(
                    cfg,
                    entry.id,
                    entry.text_template,
                    file=args.file,
                    revised_at=date.today().isoformat(),
                    scope=entry.scope,
                    sources=(catalog_source,),
                    expect_sha=args.expect_sha,
                    dry_run=args.dry_run,
                )
                result = emit_edit(edit, args.dry_run, args.json)
                if entry.recipe is not None and not args.dry_run:
                    print(f"\nRecipe ({entry.recipe.kind}): {entry.recipe.summary}")
                    print(entry.recipe.snippet)
                if entry.sign_off and decline is None and not args.dry_run:
                    print(
                        f"\nSign-off: no test can check {entry.id}. Fill the slots, then add "
                        f"the proof 'accept:<who>@<date>' when the person signs it off. Add their "
                        f"own words as a primary source by editing the YAML; never via prodc add."
                    )
                if decline is not None and not args.dry_run:
                    withdraw_principle(
                        cfg,
                        entry.id,
                        reason=decline,
                        date=date.today().isoformat(),
                        kind="out_of_scope",
                        dry_run=False,
                    )
            except (ConfigError, LoaderError, WriteError) as exc:
                print(f"prodc: {exc}", file=sys.stderr)
                return 2
            return result
        try:
            cfg = Config.load(cfg_path)
            text, sources = args.text, ()
            if args.from_need:
                # Promote a need into a principle (the discovery lifecycle): the signals that
                # surfaced it travel with it as provenance, so the history stays honest. The origin
                # need stays on the board unchanged. A need and the principle it inspired coexist.
                origin = next((n for n in load(cfg).needs if n.id == args.from_need), None)
                if origin is None:
                    print(f"prodc: no need '{args.from_need}' to promote", file=sys.stderr)
                    return 2
                text = args.text or origin.text
                sources = origin.sources
            if text is None:
                print(
                    "prodc: add principle requires --text (or --from-need to take it from a need)",
                    file=sys.stderr,
                )
                return 2
            if args.need_id is None:
                print("prodc: add principle requires an id", file=sys.stderr)
                return 2
            edit = add_principle(
                cfg,
                args.need_id,
                text,
                file=args.file,
                revised_at=date.today().isoformat(),
                scope=args.scope,
                implemented_in=args.implemented_in,
                proofs=tuple(args.principle_proofs or ()),
                sources=sources,
                expect_sha=args.expect_sha,
                dry_run=args.dry_run,
            )
        except (ConfigError, LoaderError, WriteError) as exc:
            print(f"prodc: {exc}", file=sys.stderr)
            return 2
        return emit_edit(edit, args.dry_run, args.json)
    if args.noun == "decision":
        if args.text is None:
            print("prodc: add decision requires --text (the chosen solution)", file=sys.stderr)
            return 2
        needs = tuple(n.strip() for n in (args.needs or "").split(",") if n.strip())
        if not needs and not args.draft:
            print(
                "prodc: add decision requires --needs (the need(s) the solution serves), "
                "or --draft for an idea with no need yet",
                file=sys.stderr,
            )
            return 2
        principles = tuple(p.strip() for p in (args.principles or "").split(",") if p.strip())
        if args.need_id is None:
            print("prodc: add decision requires an id", file=sys.stderr)
            return 2
        try:
            cfg = Config.load(cfg_path)
            edit = add_decision(
                cfg,
                args.need_id,
                args.text,
                file=args.file,
                needs=needs,
                decided_at=args.date or date.today().isoformat(),
                alternatives=tuple(args.alternatives or ()),
                consequences=args.consequences,
                principles=principles,
                draft=args.draft,
                expect_sha=args.expect_sha,
                dry_run=args.dry_run,
            )
        except (ConfigError, LoaderError, WriteError) as exc:
            print(f"prodc: {exc}", file=sys.stderr)
            return 2
        return emit_edit(edit, args.dry_run, args.json)
    if args.who is None:
        print("prodc: add need requires --who (the author recorded on the source)", file=sys.stderr)
        return 2
    if args.text is None:
        print("prodc: add need requires --text", file=sys.stderr)
        return 2
    try:
        cfg = Config.load(cfg_path)
        if not args.no_dupe_check:
            hits = matches_for(
                args.text, list(load(cfg).needs), cfg.duplicate_threshold, exclude_id=args.need_id
            )
            for need, score in hits:
                print(
                    f"prodc: possible duplicate of {need.id} ({score:.2f}): {need.text}",
                    file=sys.stderr,
                )
            if hits and args.strict_dupes:
                print(
                    "prodc: refusing to add (--strict-dupes and a possible duplicate exists)",
                    file=sys.stderr,
                )
                return 2
        if args.need_id is None:
            print("prodc: add need requires an id", file=sys.stderr)
            return 2
        edit = add_need(
            cfg,
            args.need_id,
            args.text,
            who=args.who,
            kind=args.kind,
            file=args.file,
            draft=args.draft or cfg.default_draft,
            expect_sha=args.expect_sha,
            dry_run=args.dry_run,
        )
    except (ConfigError, LoaderError, WriteError) as exc:
        print(f"prodc: {exc}", file=sys.stderr)
        return 2
    return emit_edit(edit, args.dry_run, args.json)


def cmd_attest(args: argparse.Namespace) -> int:
    """Record a human or AI review that a need's proofs establish its claim."""
    cfg_path = Path(args.config)
    if not cfg_path.exists():
        print(f"prodc: no config at {cfg_path}", file=sys.stderr)
        return 2
    try:
        cfg = Config.load(cfg_path)
        edit = attest(
            cfg,
            args.need_id,
            who=args.by,
            date=args.date,
            kind=args.kind,
            verdict=args.verdict,
            comment=args.comment,
            expect_sha=args.expect_sha,
            dry_run=args.dry_run,
        )
    except (ConfigError, WriteError) as exc:
        print(f"prodc: {exc}", file=sys.stderr)
        return 2
    return emit_edit(edit, args.dry_run, args.json)


def cmd_verdict(args: argparse.Namespace) -> int:
    """Record what a judge said about a screenshot of a visual need (PD-17)."""
    cfg_path = Path(args.config)
    if not cfg_path.exists():
        print(f"prodc: no config at {cfg_path}", file=sys.stderr)
        return 2
    try:
        cfg = Config.load(cfg_path)
        edit = record_verdict(
            cfg,
            args.need_id,
            judge=args.judge,
            screenshot=args.screenshot,
            version=args.version,
            verdict=args.verdict,
            score=args.score,
            date=args.date,
            expect_sha=args.expect_sha,
            dry_run=args.dry_run,
        )
    except (ConfigError, WriteError) as exc:
        print(f"prodc: {exc}", file=sys.stderr)
        return 2
    return emit_edit(edit, args.dry_run, args.json)


def cmd_outcome(args: argparse.Namespace) -> int:
    """Record whether a delivered need moved its goal (#97)."""
    warn_deprecated("prodc outcome", "edit the need's outcome: field by hand")
    cfg_path = Path(args.config)
    if not cfg_path.exists():
        print(f"prodc: no config at {cfg_path}", file=sys.stderr)
        return 2
    try:
        cfg = Config.load(cfg_path)
        edit = record_outcome(
            cfg,
            args.need_id,
            landed=args.landed,
            who=args.by,
            date=args.date,
            evidence=args.evidence,
            expect_sha=args.expect_sha,
            dry_run=args.dry_run,
        )
    except (ConfigError, WriteError) as exc:
        print(f"prodc: {exc}", file=sys.stderr)
        return 2
    return emit_edit(edit, args.dry_run, args.json)


def cmd_accept(args: argparse.Namespace) -> int:
    """Record (or --revoke) a human acceptance pass on a need."""
    warn_deprecated("prodc accept", "use prodc set <id> proofs+=accept:<who>@<date>")
    cfg_path = Path(args.config)
    if not cfg_path.exists():
        print(f"prodc: no config at {cfg_path}", file=sys.stderr)
        return 2
    try:
        cfg = Config.load(cfg_path)
        edit = accept(
            cfg,
            args.need_id,
            who=args.who,
            date=args.date,
            revoke=args.revoke,
            expect_sha=args.expect_sha,
            dry_run=args.dry_run,
        )
    except (ConfigError, WriteError) as exc:
        print(f"prodc: {exc}", file=sys.stderr)
        return 2
    return emit_edit(edit, args.dry_run, args.json)


def cmd_withdraw(args: argparse.Namespace) -> int:
    """Record a decision against a need: withdrawn / won't-do (#74)."""
    cfg_path = Path(args.config)
    if not cfg_path.exists():
        print(f"prodc: no config at {cfg_path}", file=sys.stderr)
        return 2
    try:
        cfg = Config.load(cfg_path)
        if args.target == "decision":
            # noun-first: ids are unique per noun, so a need and a decision may share one. The
            # noun disambiguates (matches `add decision` / `revise principle`).
            if not args.decision_id:
                print("prodc: withdraw decision needs a decision id", file=sys.stderr)
                return 2
            edit = withdraw_decision(
                cfg,
                args.decision_id,
                reason=args.reason,
                date=args.date or date.today().isoformat(),
                expect_sha=args.expect_sha,
                dry_run=args.dry_run,
            )
        elif args.target == "principle":
            if not args.decision_id:
                print("prodc: withdraw principle needs a principle id", file=sys.stderr)
                return 2
            edit = withdraw_principle(
                cfg,
                args.decision_id,
                reason=args.reason,
                date=args.date or date.today().isoformat(),
                kind=args.kind,
                expect_sha=args.expect_sha,
                dry_run=args.dry_run,
            )
        else:
            edit = withdraw(
                cfg,
                args.target,
                reason=args.reason,
                date=args.date or date.today().isoformat(),
                kind=args.kind,
                principle=args.principle,
                of=args.of,
                expect_sha=args.expect_sha,
                dry_run=args.dry_run,
            )
    except (ConfigError, WriteError) as exc:
        print(f"prodc: {exc}", file=sys.stderr)
        return 2
    return emit_edit(edit, args.dry_run, args.json)


def cmd_reinstate(args: argparse.Namespace) -> int:
    """Remove a need's withdrawal, putting it back on the active board (#74)."""
    cfg_path = Path(args.config)
    if not cfg_path.exists():
        print(f"prodc: no config at {cfg_path}", file=sys.stderr)
        return 2
    try:
        cfg = Config.load(cfg_path)
        if args.target == "decision":
            if not args.decision_id:
                print("prodc: reinstate decision needs a decision id", file=sys.stderr)
                return 2
            edit = reinstate_decision(
                cfg,
                args.decision_id,
                expect_sha=args.expect_sha,
                dry_run=args.dry_run,
            )
        elif args.target == "principle":
            if not args.decision_id:
                print("prodc: reinstate principle needs a principle id", file=sys.stderr)
                return 2
            edit = reinstate_principle(
                cfg,
                args.decision_id,
                expect_sha=args.expect_sha,
                dry_run=args.dry_run,
            )
        else:
            edit = reinstate(
                cfg,
                args.target,
                expect_sha=args.expect_sha,
                dry_run=args.dry_run,
            )
    except (ConfigError, WriteError) as exc:
        print(f"prodc: {exc}", file=sys.stderr)
        return 2
    return emit_edit(edit, args.dry_run, args.json)


def cmd_revise(args: argparse.Namespace) -> int:
    """Revise a product principle in place: optional new text, always a fresh revised_at (the ripple).

    Re-stamping ``revised_at`` is the point: every need withdrawn citing this principle with an
    earlier date comes back up for re-review (surfaced by `lint`). Comment-safe: only the principle's
    own block is spliced, the rest of the file is untouched.
    """
    cfg_path = Path(args.config)
    if not cfg_path.exists():
        print(f"prodc: no config at {cfg_path}", file=sys.stderr)
        return 2
    try:
        cfg = Config.load(cfg_path)
        edit = revise_principle(
            cfg,
            args.principle_id,
            text=args.text,
            revised_at=args.date or date.today().isoformat(),
            expect_sha=args.expect_sha,
            dry_run=args.dry_run,
        )
    except (ConfigError, LoaderError, WriteError) as exc:
        print(f"prodc: {exc}", file=sys.stderr)
        return 2
    return emit_edit(edit, args.dry_run, args.json)


def cmd_review(args: argparse.Namespace) -> int:
    """Triage draft needs: list them with a duplicate score, or --promote / --drop a batch (#60).

    The companion to `add --draft`: drafts pile up staged off the board, and this is the surface
    that clears them. With no action flag it lists each draft with its provenance and the nearest
    existing need (a dedup score, reusing #55), so a reviewer can see what is a duplicate before
    promoting. `--promote` flips `draft=false` (sugar over `set`); `--drop` deletes the draft
    outright (the #60 delete-need path). Both act only on drafts. A real need is withdrawn, not
    dropped, so its record survives.
    """
    loaded = load_or_report(args)
    if loaded is None:
        return 2
    cfg, model = loaded
    needs = list(model.needs)
    drafts = [n for n in needs if n.stage is not Stage.COMMITTED and not n.is_withdrawn]
    draft_ids = {n.id for n in drafts}

    drop = list(args.drop or [])
    if args.promote_all:
        promote = [n.id for n in drafts if n.id not in drop]
    else:
        promote = list(args.promote or [])

    unknown = [i for i in (*promote, *drop) if i not in draft_ids]
    if unknown:
        print(
            f"prodc: not a staged draft: {', '.join(unknown)} "
            "(review acts only on captured or triaged needs: withdraw a real need instead)",
            file=sys.stderr,
        )
        return 2
    both = sorted(set(promote) & set(drop))
    if both:
        print(f"prodc: {', '.join(both)} named in both --promote and --drop", file=sys.stderr)
        return 2

    if not promote and not drop:
        return _review_list(cfg, drafts, needs, args.json)
    return _review_apply(cfg, promote, drop, args, {n.id: n.stage for n in drafts})


def _promote(cfg: Config, nid: str, now: Stage, target: Stage, dry_run: bool) -> Edit:
    """Move one need from ``now`` to ``target`` with validated edits (#77).

    A captured need clears ``draft`` first, so the file is valid after each edit. Committed is the
    default stage, so the ``stage`` key is written only for ``triaged``.
    """
    steps = ["draft=false"] if now is Stage.CAPTURED else []
    if target is Stage.TRIAGED:
        steps.append("stage=triaged")
    elif now is Stage.TRIAGED:
        steps.append("stage=committed")
    edits = [set_field(cfg, nid, s, expect_sha=None, dry_run=dry_run) for s in steps]
    return edits[-1]


def _review_list(cfg: Config, drafts: list[Need], needs: list[Need], as_json: bool) -> int:
    """List the staged drafts with provenance and the nearest existing need (read-only)."""
    rows: list[dict[str, object]] = []
    for d in sorted(drafts, key=lambda n: n.id):
        others = [n for n in needs if n.id != d.id]
        hits = matches_for(d.text, others, cfg.duplicate_threshold, exclude_id=d.id)
        dup = {"id": hits[0][0].id, "score": round(hits[0][1], 4)} if hits else None
        rows.append(
            {
                "id": d.id,
                "text": d.text,
                "who": d.who,
                "client": d.client,
                "stage": d.stage.value,
                "sources": [s.kind.value for s in d.sources],
                "staged": d.draft_added,
                "duplicate": dup,
            }
        )
    if as_json:
        print(json.dumps({"drafts": rows}, indent=2))
        return 0
    for r in rows:
        who = f" ({r['who']})" if r["who"] else ""
        client = f" [{r['client']}]" if r["client"] else ""
        staged = f" (staged {r['staged']})" if r["staged"] else ""
        stage = f" [{r['stage']}]" if r["stage"] != "captured" else ""
        print(f"{r['id']}{who}{client}{staged}{stage}: {r['text']}")
        kinds = cast("list[str]", r["sources"])
        if kinds:
            print(f"        sources: {', '.join(kinds)}")
        dup = cast("dict[str, object] | None", r["duplicate"])
        if dup is not None:
            print(f"        possible duplicate of {dup['id']} ({dup['score']:.2f}) (#55)")
    print(f"review: {len(rows)} draft(s) staged")
    return 0


def _review_apply(
    cfg: Config,
    promote: list[str],
    drop: list[str],
    args: argparse.Namespace,
    stages: dict[str, Stage],
) -> int:
    """Promote and/or drop (delete) the named needs, each a validated edit (#60, #77).

    ``--promote`` moves a need one stage (captured to triaged, triaged to committed).
    ``--promote-all`` moves every one to committed.

    Sequential and independent, like `suggest --apply`: each need is one reload-gated, single-file
    write applied in id order, and a rejection aborts with a non-zero exit (earlier writes stand).
    """
    applied: list[tuple[str, str, Edit]] = []  # (action, need_id, edit)
    try:
        for nid in sorted(promote):
            target = Stage.COMMITTED if args.promote_all else stages[nid].next
            edit = _promote(cfg, nid, stages[nid], target, args.dry_run)
            applied.append(("promote", nid, edit))
        for nid in sorted(drop):
            edit = delete_need(cfg, nid, dry_run=args.dry_run)
            applied.append(("drop", nid, edit))
    except WriteError as exc:
        print(f"prodc: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(
            json.dumps(
                [
                    {
                        "action": action,
                        "need": nid,
                        "file": edit.path.name,
                        "dry_run": args.dry_run,
                        "diff": edit.diff,
                    }
                    for action, nid, edit in applied
                ],
                indent=2,
            )
        )
        return 0
    for action, nid, edit in applied:
        verb = "would promote" if action == "promote" else "would drop"
        if not args.dry_run:
            verb = "promoted" if action == "promote" else "dropped"
        print(f"{verb} {nid} in {edit.path.name}")
        print(edit.diff, end="")
    n_prom = sum(1 for row in applied if row[0] == "promote")
    n_drop = len(applied) - n_prom
    print(f"review: {n_prom} promoted, {n_drop} dropped" + (" (dry-run)" if args.dry_run else ""))
    return 0


def cmd_capture(args: argparse.Namespace) -> int:
    """Append a Source to an existing need (capture evidence)."""
    cfg_path = Path(args.config)
    if not cfg_path.exists():
        print(f"prodc: no config at {cfg_path}", file=sys.stderr)
        return 2
    try:
        cfg = Config.load(cfg_path)
        edit = capture_source(
            cfg,
            args.need_id,
            kind=args.kind,
            who=args.who,
            role=args.role,
            date=args.date,
            quote=args.quote,
            locator=args.locator,
            anchor=args.anchor,
            note=args.note,
            observed_at=args.observed_at or date.today().isoformat(),
            expect_sha=args.expect_sha,
            dry_run=args.dry_run,
        )
    except (ConfigError, WriteError) as exc:
        print(f"prodc: {exc}", file=sys.stderr)
        return 2
    return emit_edit(edit, args.dry_run, args.json)


def _repo_row(config_path: str) -> RepoRow:
    p = Path(config_path)
    name = p.parent.name or str(p)
    try:
        cfg = Config.load(p)
        # Drafts (#60) and withdrawn needs (#74) are off the counted board, same as `status`/`plan`,
        # so a repo's portfolio line never inflates with staged ideas.
        every = list(load(cfg).needs)
        needs = board_needs(every, include_drafts=False)
    except (ConfigError, LoaderError, OSError) as exc:
        return RepoRow(name, 0, 0, 0, 0, 0.0, {}, error=str(exc))
    results = resolve(needs, cfg.adapters, cfg.source_adapters)
    s = summarize(results)
    return RepoRow(
        repo=cfg.board_name,
        delivered=s.delivered,
        total=s.total,
        hole=s.hole,
        broken=s.broken,
        coverage=round(s.coverage, 4),
        provenance=provenance_counts(results),
        questions=s.questions if is_research_board(every) else None,
    )


def cmd_portfolio(args: argparse.Namespace) -> int:
    """Roll up many boards into one scoreboard: coverage, HOLEs, provenance per board.

    Each argument is a ``prodc.toml`` path or a directory to discover boards under (every
    ``prodc.toml`` beneath it, pruning VCS/vendor/build and hidden dirs, capped at ``--max-depth``).
    Boards stay separate rows; a totals footer aggregates the clean ones. Never a merged board.
    """
    paths: list[str] = []
    for arg in args.configs:
        p = Path(arg)
        if p.is_dir():
            paths.extend(str(c) for c in discover_configs(p, max_depth=args.max_depth))
        else:
            paths.append(arg)
    seen: set[str] = set()
    unique: list[str] = []
    for path in paths:
        key = str(Path(path).resolve())
        if key not in seen:
            seen.add(key)
            unique.append(path)
    rows = [_repo_row(path) for path in unique]
    totals = portfolio_totals(rows)
    if args.json:
        # must_hole is deprecated, removed in 0.12: it repeats hole for scripts that read it.
        payload = {
            "boards": [{**asdict(r), "must_hole": r.hole} for r in rows],
            "totals": {**asdict(totals), "must_hole": totals.hole},
        }
        print(json.dumps(payload, indent=2))
    else:
        print(render_portfolio(rows, totals))
    return 2 if any(r.error is not None for r in rows) else 0


def cmd_diff(args: argparse.Namespace) -> int:
    """Diff the current board against a prior `status --json` snapshot."""
    loaded = load_or_report(args)
    if loaded is None:
        return 2
    cfg, model = loaded
    needs = list(model.needs)
    current = {r.need.id: r.state.value for r in resolve(needs, cfg.adapters, cfg.source_adapters)}

    snap = Path(args.snapshot)
    try:
        payload: object = json.loads(snap.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"prodc: cannot read snapshot {snap}: {exc}", file=sys.stderr)
        return 2
    raw_needs = (
        cast("dict[str, object]", payload).get("needs") if isinstance(payload, dict) else None
    )
    old: dict[str, str] = {}
    for n in cast("list[object]", raw_needs) if isinstance(raw_needs, list) else []:
        if isinstance(n, dict):
            entry = cast("dict[str, object]", n)
            nid, st = entry.get("id"), entry.get("state")
            if isinstance(nid, str) and isinstance(st, str):
                old[nid] = st

    new = {i: current[i] for i in sorted(current.keys() - old.keys())}
    removed = sorted(old.keys() - current.keys())
    changed = {
        i: [old[i], current[i]] for i in sorted(old.keys() & current.keys()) if old[i] != current[i]
    }
    if args.json:
        print(json.dumps({"new": new, "removed": removed, "changed": changed}, indent=2))
        return 0
    if not (new or removed or changed):
        print("no changes since snapshot")
        return 0
    out: list[str] = []
    for i, st in new.items():
        out.append(f"  new      {i:<10} ({st})")
    for i in removed:
        out.append(f"  removed  {i}")
    for i, (was, now) in changed.items():
        out.append(f"  changed  {i:<10} {was} → {now}")
    print("\n".join(out))
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    """Render the board as a readable markdown document. A file a PM can read, share, or print."""
    if args.only_must:
        warn_deprecated("--only-must", "every need is needed: drop the flag")
    loaded = load_or_report(args)
    if loaded is None:
        return 2
    cfg, model = loaded
    if args.client or args.goal:
        # replace keeps every other noun (principles, decisions, …); a hand-rolled Model(...)
        # silently dropped them, which breaks the moment the report renders them (#0.4).
        scoped = list(model.needs)
        if args.client:
            scoped = applicable_needs(scoped, args.client)
        if args.goal:
            scoped = [n for n in scoped if n.goal == args.goal]
        model = replace(model, needs=tuple(scoped))
    if args.format != "md" and (args.title or args.hide_empty or args.only_open):
        print(
            "prodc: --title, --hide-empty and --only-open work with --format md only",
            file=sys.stderr,
        )
        return 2
    if args.format == "html":
        text = render_html(cfg, model, client=args.client, rev=git_rev(cfg.root))
    elif args.format in ("csv", "jira", "confluence"):
        warn_deprecated(f"prodc report --format {args.format}", "use --format md or html")
        rows = export_rows(gather(cfg, model).results)
        heading = f"{cfg.board_name}{': ' + args.client if args.client else ''}: product status"
        if args.format == "csv":
            text = render_csv(rows)
        elif args.format == "jira":
            text = render_jira(rows, heading)
        else:
            text = render_confluence(rows, heading)
    else:
        text = render_markdown(
            cfg,
            model,
            client=args.client,
            rev=git_rev(cfg.root),
            title=args.title,
            hide_empty=args.hide_empty,
            only_open=args.only_open,
        )
    if args.output:
        dest = Path(args.output)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
        print(f"wrote report to {dest}")
    else:
        print(text, end="" if text.endswith("\n") else "\n")
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    """Fire lifecycle callbacks for needs whose state changed since the last sync (#71).

    Resolves the board, diffs it against the state ledger, runs the configured callbacks for each
    transition (the need + board context piped as JSON on stdin), and writes the ledger forward.
    The first run records a baseline and fires nothing; a failed callback is reported and its need
    is left un-advanced so the next sync retries it. `--dry-run` shows what would fire.
    """
    warn_deprecated("prodc sync", "run your own script on `prodc status --json`")
    loaded = load_or_report(args)
    if loaded is None:
        return 2
    cfg, model = loaded
    needs = list(model.needs)
    results = resolve(needs, cfg.adapters, cfg.source_adapters)
    current = {r.need.id: r.state.value for r in results}
    summary = summarize(results)
    board: dict[str, object] = {
        "coverage_pct": round(summary.coverage * 100),
        "delivered": summary.delivered,
        "total": summary.total,
    }
    ledger_path = cfg.root / cfg.callback_state_file
    ledger = read_ledger(ledger_path)

    if ledger is None:  # first run: establish the baseline, never fire (all would look new)
        if not args.dry_run:
            write_ledger(ledger_path, current)
        n = len(current)
        print(
            f"sync: baseline recorded ({n} need{'s' if n != 1 else ''}). No callbacks fired on first run"
        )
        return 0

    trans = transitions(ledger, current)
    if not trans:
        if current != ledger and not args.dry_run:
            write_ledger(ledger_path, current)  # pick up added/removed needs silently
        print("sync: no state changes")
        return 0

    if args.dry_run:
        for t in trans:
            n = sum(
                1 for c in cfg.callbacks if c.event == "state_change" and c.matches(t.frm, t.to)
            )
            print(f"  {t.need_id}: {t.frm} → {t.to} ({n} callback(s) would fire)")
        print(f"sync --dry-run: {len(trans)} transition(s); ledger not written")
        return 0

    context = {r.need.id: r.need for r in results}
    fired = fire(list(trans), list(cfg.callbacks), context=context, board=board, cwd=cfg.root)
    write_ledger(ledger_path, advance_ledger(current, ledger, fired))

    for t in trans:
        print(f"  {t.need_id}: {t.frm} → {t.to}")
    for f in fired:
        print(f"    → {' '.join(f.command)}: {'ok' if f.ok else 'FAILED'} ({f.detail})")
    failures = [f for f in fired if not f.ok]
    print(f"sync: {len(trans)} transition(s), {len(fired)} callback run(s), {len(failures)} failed")
    return 1 if failures else 0


def cmd_agent(args: argparse.Namespace) -> int:
    """Print prodc's agent playbook, or write it into the project.

    The playbook ships with prodc, so `prodc agent >> AGENTS.md` (or `--write`) drops the
    current, versioned guidance into a user's repo where their coding agent reads it. The agent
    then runs prodc as the project's PM. It improves when prodc improves; nobody hand-copies it.
    """
    text = importlib.resources.files("prodc").joinpath("agent.md").read_text(encoding="utf-8")
    if args.write:
        dest = Path(args.write)
        if dest.exists() and not args.force:
            print(f"prodc: {dest} already exists (use --force to overwrite)", file=sys.stderr)
            return 2
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
        print(f"wrote prodc agent playbook to {dest}")
        return 0
    print(text, end="")
    return 0


def cmd_paths(args: argparse.Namespace) -> int:
    """Count every need's path over the view links, and compare a design's views file."""
    loaded = load_or_report(args)
    if loaded is None:
        return 2
    cfg, model = loaded
    built = view_inventory(cfg.adapters)
    if not built.views:
        print("prodc: no views to count over: configure a 'views' adapter", file=sys.stderr)
        return 2
    design = None
    if args.views:
        try:
            design = load_views_file(Path(args.views))
        except ViewInventoryError as e:
            print(f"prodc: {e}", file=sys.stderr)
            return 2
        unknown = [c for c in design.clients() if c not in built.clients()]
        if unknown or not design.views:
            print(
                f"prodc: {args.views} must hold views of a configured client "
                f"({', '.join(built.clients())})",
                file=sys.stderr,
            )
            return 2
    report = path_report(board_needs(list(model.needs), include_drafts=False), built, design)
    print(json.dumps(asdict(report), indent=2) if args.json else render_paths(report))
    return 0


def cmd_views(args: argparse.Namespace) -> int:
    """List every view per client with the needs that point at it and their state (#102)."""
    loaded = load_or_report(args)
    if loaded is None:
        return 2
    cfg, model = loaded
    results = resolve(list(model.needs), cfg.adapters, cfg.source_adapters)
    rows = view_report(results, cfg.adapters, args.client)
    if args.graph:
        text = render_views_mermaid(rows)
        if args.output:
            Path(args.output).write_text(text + "\n", encoding="utf-8")
            print(f"wrote view graph to {args.output}")
        else:
            print(text)
        return 0
    if args.json:
        print(
            json.dumps(
                [
                    {
                        "client": r.view.client,
                        "id": r.view.id,
                        "kind": r.view.kind,
                        "parent": r.view.parent,
                        "section": r.view.section,
                        "depth": r.depth,
                        "needs": list(r.needs),
                        "state": r.state.value if r.state is not None else None,
                        "justified": r.justified,
                        "untyped": r.untyped,
                        "orphan": r.orphan,
                        "inbound": [
                            {"from": lk.source, "why": lk.why, "need": lk.need} for lk in r.inbound
                        ],
                        "outbound": [
                            {"to": lk.target, "why": lk.why, "need": lk.need} for lk in r.outbound
                        ],
                    }
                    for r in rows
                ],
                indent=2,
            )
        )
    else:
        unreachable = {
            c: n
            for c, n in view_unreachable(results, cfg.adapters).items()
            if args.client in (None, c)
        }
        print(render_views(rows, unreachable, show_links=args.links))
    return 0


def cmd_suggest(args: argparse.Namespace) -> int:
    """Propose candidate proof locators for HOLE needs (or relink BROKEN ones) from the inventories (#54)."""
    loaded = load_or_report(args)
    if loaded is None:
        return 2
    cfg, model = loaded
    needs = list(model.needs)
    results = resolve(needs, cfg.adapters, cfg.source_adapters)
    if args.need_id:
        results = [r for r in results if r.need.id == args.need_id]
        if not results:
            print(f"prodc: no need '{args.need_id}'", file=sys.stderr)
            return 2
    if args.relink:
        return _cmd_relink(cfg, results, args)
    suggestions = proof_suggestions(
        results, cfg.adapters, min_score=args.min_score, top=args.top, kind=args.kind
    )
    if args.apply:
        return _apply_suggestions(cfg, suggestions, args)
    if args.json:
        print(
            json.dumps(
                [
                    {
                        "need": s.need.id,
                        "adapter": s.adapter,
                        "locator": s.locator,
                        "score": round(s.score, 4),
                    }
                    for s in suggestions
                ],
                indent=2,
            )
        )
    else:
        last = None
        for s in suggestions:
            if s.need.id != last:
                print(f"{s.need.id}: {s.need.text}")
                last = s.need.id
            print(f"    {s.score:.2f}  {s.locator}")
        print(f"suggest: {len(suggestions)} candidate(s) at min-score {args.min_score:.2f}")
    return 0


def _apply_suggestions(
    cfg: Config, suggestions: list[ProofSuggestion], args: argparse.Namespace
) -> int:
    """Write the single best suggestion per need as a proof, printing each need's diff (#54).

    ``suggestions`` is already ranked best-first within each need, so the first seen per need id
    is its top candidate. Each need is one single-file, reload-validated edit (:func:`add_proof`),
    applied in id order; a write that the loader rejects aborts with a non-zero exit.
    """
    best: dict[str, ProofSuggestion] = {}
    for s in suggestions:
        best.setdefault(s.need.id, s)
    applied: list[tuple[ProofSuggestion, Edit]] = []
    for nid in sorted(best):
        s = best[nid]
        try:
            edit = add_proof(cfg, nid, s.locator, dry_run=args.dry_run)
        except WriteError as exc:
            print(f"prodc: {exc}", file=sys.stderr)
            return 2
        applied.append((s, edit))
    if args.json:
        print(
            json.dumps(
                [
                    {
                        "need": s.need.id,
                        "locator": s.locator,
                        "score": round(s.score, 4),
                        "file": edit.path.name,
                        "dry_run": args.dry_run,
                        "diff": edit.diff,
                    }
                    for s, edit in applied
                ],
                indent=2,
            )
        )
    else:
        verb = "would write" if args.dry_run else "wrote"
        for s, edit in applied:
            print(f"{verb} {s.locator} → {s.need.id} ({s.score:.2f}) in {edit.path.name}")
            print(edit.diff, end="")
        print(f"suggest --apply: {verb} {len(applied)} proof(s) at min-score {args.min_score:.2f}")
    return 0


def _cmd_relink(cfg: Config, results: list[NeedResult], args: argparse.Namespace) -> int:
    """Propose (or --apply) a live inventory entry to replace each BROKEN proof locator (#54)."""
    suggestions = relink_suggestions(
        results, cfg.adapters, min_score=args.min_score, top=args.top, kind=args.kind
    )
    if args.apply:
        return _apply_relinks(cfg, suggestions, args)
    if args.json:
        print(
            json.dumps(
                [
                    {
                        "need": s.need.id,
                        "adapter": s.adapter,
                        "broken": s.broken,
                        "locator": s.locator,
                        "score": round(s.score, 4),
                    }
                    for s in suggestions
                ],
                indent=2,
            )
        )
    else:
        last = None
        for s in suggestions:
            if s.need.id != last:
                print(f"{s.need.id}: {s.need.text}")
                last = s.need.id
            print(f"    {s.score:.2f}  {s.broken} → {s.locator}")
        print(
            f"suggest --relink: {len(suggestions)} candidate(s) at min-score {args.min_score:.2f}"
        )
    return 0


def _apply_relinks(
    cfg: Config, suggestions: list[RelinkSuggestion], args: argparse.Namespace
) -> int:
    """Apply the best relink per broken locator, printing each need's diff (#54 relink).

    Keyed by ``(need, broken locator)`` so a need with two broken proofs relinks both to their own
    best candidate. Each is one reload-gated single-file edit (:func:`relink_proof`), applied in a
    stable order; a rejected write aborts with a non-zero exit (earlier writes stand).
    """
    best: dict[tuple[str, str], RelinkSuggestion] = {}
    for s in suggestions:
        best.setdefault((s.need.id, s.broken), s)
    applied: list[tuple[RelinkSuggestion, Edit]] = []
    for key in sorted(best):
        s = best[key]
        try:
            edit = relink_proof(cfg, s.need.id, s.broken, s.locator, dry_run=args.dry_run)
        except WriteError as exc:
            print(f"prodc: {exc}", file=sys.stderr)
            return 2
        applied.append((s, edit))
    if args.json:
        print(
            json.dumps(
                [
                    {
                        "need": s.need.id,
                        "broken": s.broken,
                        "locator": s.locator,
                        "score": round(s.score, 4),
                        "file": edit.path.name,
                        "dry_run": args.dry_run,
                        "diff": edit.diff,
                    }
                    for s, edit in applied
                ],
                indent=2,
            )
        )
    else:
        verb = "would relink" if args.dry_run else "relinked"
        for s, edit in applied:
            print(
                f"{verb} {s.broken} → {s.locator} on {s.need.id} ({s.score:.2f}) in {edit.path.name}"
            )
            print(edit.diff, end="")
        print(f"suggest --relink --apply: {verb} {len(applied)} locator(s)")
    return 0


def cmd_recurrence(args: argparse.Namespace) -> int:
    """Show baselines shared across clients; `--suggest` proposes unlinked variant groups (#56)."""
    if args.suggest:
        warn_deprecated(
            "prodc recurrence --suggest/--apply", "link a variant by hand with variant_of: <id>"
        )
    loaded = load_or_report(args)
    if loaded is None:
        return 2
    cfg, model = loaded
    needs = list(model.needs)
    if args.suggest:
        threshold = args.threshold if args.threshold is not None else cfg.duplicate_threshold
        groups = variant_suggestions(needs, threshold)
        if args.apply:
            return _apply_recurrence(cfg, groups, args)
        if args.json:
            print(json.dumps([variant_payload(g) for g in groups], indent=2))
        else:
            for g in groups:
                clients = ", ".join(sorted({m.client for m in g.members if m.client}))
                print(f"  {g.score:.2f}  {len(g.members)} needs across {clients}")
                for m in g.members:
                    print(f"        {m.id} ({m.client}): {m.text}")
            print(f"suggest: {len(groups)} unlinked variant group(s) at threshold {threshold:.2f}")
        return 0
    recs = recurrence(needs)
    if args.json:
        print(
            json.dumps(
                [
                    {
                        "baseline": r.baseline.id,
                        "text": r.baseline.text,
                        "count": r.count,
                        "clients": list(r.clients),
                    }
                    for r in recs
                ],
                indent=2,
            )
        )
    else:
        for r in recs:
            print(f"  {r.count}x  {r.baseline.id}: {r.baseline.text}  [{', '.join(r.clients)}]")
        print(f"recurrence: {len(recs)} shared baseline(s)")
    return 0


def _baseline_text(g: VariantGroup) -> str:
    """The text for a created baseline: the highest-importance member, ties broken by id."""
    chosen = sorted(g.members, key=lambda m: (-(m.importance or 0), m.id))[0]
    return chosen.text


def _apply_recurrence(cfg: Config, groups: list[VariantGroup], args: argparse.Namespace) -> int:
    """Link the top recurrence group to a newly created shared baseline (#56), transactionally.

    A suggested group is always cross-client (the matcher excludes client-less needs), so there
    is never a baseline to reuse. `--apply` creates one, which needs `--baseline-id` and `--file`.
    It links the single highest-scoring group per run (one id names one baseline); any remaining
    groups are reported as still unlinked, to rerun. `--dry-run` previews the diffs without writing.
    """
    if not groups:
        print("recurrence --apply: no unlinked groups to link")
        return 0
    if not args.baseline_id or not args.file:
        print(
            "prodc: recurrence --apply needs --baseline-id and --file (the baseline to create)",
            file=sys.stderr,
        )
        return 2
    group = groups[0]  # highest score first (variant_suggestions sorts by -score)
    try:
        edits = link_variant_group(
            cfg,
            member_ids=[m.id for m in group.members],
            baseline_id=args.baseline_id,
            create_baseline=True,
            baseline_text=_baseline_text(group),
            baseline_file=args.file,
            dry_run=args.dry_run,
        )
    except WriteError as exc:
        print(f"prodc: {exc}", file=sys.stderr)
        return 2
    verb = "would link" if args.dry_run else "linked"
    if args.json:
        print(
            json.dumps(
                {
                    "baseline": args.baseline_id,
                    "members": [m.id for m in group.members],
                    "dry_run": args.dry_run,
                    "remaining_groups": len(groups) - 1,
                    "edits": [{"file": e.path.name, "diff": e.diff} for e in edits],
                },
                indent=2,
            )
        )
    else:
        members = ", ".join(m.id for m in group.members)
        print(f"{verb} {members} → baseline {args.baseline_id} (in {args.file})")
        for e in edits:
            print(e.diff, end="")
        if len(groups) > 1:
            print(f"recurrence --apply: {len(groups) - 1} more group(s) unlinked. Rerun to link")
    return 0


def cmd_dupes(args: argparse.Namespace) -> int:
    """List candidate duplicate need pairs, ranked by text similarity (#55)."""
    warn_deprecated("prodc dupes", "prodc add and prodc review already check for duplicates")
    loaded = load_or_report(args)
    if loaded is None:
        return 2
    cfg, model = loaded
    threshold = args.threshold if args.threshold is not None else cfg.duplicate_threshold
    pairs = duplicate_pairs(list(model.needs), threshold)
    if args.json:
        print(
            json.dumps(
                [dup_payload(p) for p in pairs],
                indent=2,
            )
        )
    else:
        for p in pairs:
            scope = " [same client+goal]" if p.same_scope else ""
            print(f"  {p.score:.2f}  {p.a.id} ~ {p.b.id}{scope}")
            print(f"        {p.a.id}: {p.a.text}")
            print(f"        {p.b.id}: {p.b.text}")
        print(f"dupes: {len(pairs)} candidate pair(s) at threshold {threshold:.2f}")
    return 0
