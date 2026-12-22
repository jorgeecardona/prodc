"""JSON serialisers for the ``--json`` output of each read command.

Each builds the machine-readable payload for one command. The per-need record itself comes from
:func:`prodc.board.need_payload` (the one shared serialiser), so ``status --json`` and the HTML
viewer never drift; these functions wrap that with the board/plan/brief/argument framing.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import asdict

from ..board import need_payload, warrant
from ..dedup import DupPair, VariantGroup
from ..inbox import InboxItem
from ..model import Decision, Goal, Issue, NeedResult, NeedState, Release, Role
from ..status import (
    DecisionReadiness,
    GateReport,
    Handoff,
    PrincipleReport,
    Recurrence,
    Summary,
    group_state,
    rank,
)
from .common import brief_open


def issue_payload(i: Issue) -> dict[str, object]:
    """One issue as a plain dict (#36)."""
    return {
        "id": i.id,
        "title": i.title,
        "status": i.status.value,
        "closed": i.is_closed,
        "needs": list(i.needs),
        "sources": list(i.sources),
        "area": i.area,
        "fixed_in": i.fixed_in,
        "path": str(i.path),
    }


def _decision_payload(d: Decision) -> dict[str, object]:
    """One decision as a JSON record: the OST chosen-solution node and its edges."""
    return {
        "id": d.id,
        "text": d.text,
        "needs": list(d.needs),
        "alternatives": list(d.alternatives),
        "consequences": d.consequences,
        "principles": list(d.principles),
        "decided_at": d.decided_at,
        "draft": d.draft,
        "draft_added": d.draft_added,
        "awaits": list(d.awaits),
        "withdrawn": (
            {
                "reason": d.withdrawn.reason,
                "date": d.withdrawn.date,
                "kind": d.withdrawn.kind.value,
                "principle": d.withdrawn.principle,
            }
            if d.withdrawn
            else None
        ),
    }


def _summary_payload(summary: Summary, orphan_map: dict[str, list[str]]) -> dict[str, object]:
    return {
        "total": summary.total,
        "delivered": summary.delivered,
        "pending": summary.pending,
        "hole": summary.hole,
        "must_hole": summary.must_hole,
        "broken": summary.broken,
        "unresolved": summary.unresolved,
        "opinion": summary.opinion,
        "evidence": asdict(summary.evidence),
        "must_evidence": asdict(summary.must_evidence),
        "coverage": round(summary.coverage, 4),
        "orphans": sum(len(v) for v in orphan_map.values()),
    }


def to_json(
    results: list[NeedResult],
    summary: Summary,
    orphan_map: dict[str, list[str]],
    recs: list[Recurrence],
    goal_cov: list[tuple[Goal, Summary]],
    ungoaled: list[NeedResult],
    rel_cov: list[tuple[Release, Summary]],
    role_cov: list[tuple[Role, Summary]],
    unroled: list[NeedResult],
    hos: list[Handoff],
    principles: list[PrincipleReport] | None = None,
    decisions: list[Decision] | None = None,
    research: bool = False,
) -> str:
    milestones: list[dict[str, object]] = [
        {
            "id": rel.id,
            "text": rel.text,
            "coverage": round(rsum.coverage, 4),
            "delivered": rsum.delivered,
            "total": rsum.total,
        }
        for rel, rsum in rel_cov
    ]
    payload = {
        "summary": {
            **_summary_payload(summary, orphan_map),
            "questions": asdict(summary.questions) if research else None,
        },
        "orphans": orphan_map,
        "roles": [
            {
                "id": role.id,
                "text": role.text,
                "coverage": round(rsum.coverage, 4),
                "delivered": rsum.delivered,
                "total": rsum.total,
                "orphan": rsum.total == 0,
            }
            for role, rsum in role_cov
        ],
        "unroled": [r.need.id for r in unroled],
        "handoffs": [
            {
                "flow": h.flow.id,
                "from_role": h.from_role,
                "to_role": h.to_role,
                "from_need": h.from_need.id,
                "to_need": h.to_need.id,
            }
            for h in hos
        ],
        "releases": milestones,
        "milestones": milestones,
        "recurrence": [
            {
                "baseline": rec.baseline.id,
                "text": rec.baseline.text,
                "count": rec.count,
                "clients": list(rec.clients),
            }
            for rec in recs
        ],
        "goals": [
            {
                "id": goal.id,
                "text": goal.text,
                "metric": goal.metric,
                "description": goal.description,
                "target": goal.target,
                "state": group_state(gsum).value,
                "coverage": round(gsum.coverage, 4),
                "delivered": gsum.delivered,
                "total": gsum.total,
            }
            for goal, gsum in goal_cov
        ],
        "ungoaled": [r.need.id for r in ungoaled],
        "principles": [
            {
                "id": rep.principle.id,
                "text": rep.principle.text,
                "revised_at": rep.principle.revised_at,
                "declined": [n.id for n in rep.declined],
                "stale": [n.id for n in rep.stale],
            }
            for rep in (principles or [])
        ],
        "decisions": [_decision_payload(d) for d in (decisions or []) if not d.is_idea],
        "ideas": [_decision_payload(d) for d in (decisions or []) if d.is_idea],
        "needs": [need_payload(r) for r in results],
    }
    return json.dumps(payload, indent=2)


def decision_show_json(
    d: Decision, warnings: list[str], readiness: DecisionReadiness | None = None
) -> str:
    """``prodc show D-1 --json`` (#95): the decision record, its readiness (#93), its warnings."""
    payload = _decision_payload(d)
    payload["readiness"] = (
        {
            "blocked": readiness.blocked,
            "waits": [
                {"ref": w.ref, "state": w.state.value, "detail": w.detail} for w in readiness.waits
            ],
        }
        if readiness is not None
        else None
    )
    payload["warnings"] = warnings
    return json.dumps(payload, indent=2)


def show_json(
    r: NeedResult, decisions: list[Decision] | None = None, issues: list[Issue] | None = None
) -> str:
    need = r.need
    payload = need_payload(r)  # the shared core, never drifts from the board
    payload.update(
        {
            "decisions": [_decision_payload(d) for d in (decisions or [])],
            "issues": [issue_payload(i) for i in (issues or [])],
            "sources": [
                {
                    "kind": s.kind.value,
                    "who": s.who,
                    "role": s.role,
                    "date": s.date,
                    "quote": s.quote,
                    "locator": s.locator,
                    "note": s.note,
                }
                for s in need.sources
            ],
            "proofs": list(need.proofs),
            "machine_checked": list(need.machine_checked),
            "children": [{"id": c.id, "step": c.step} for c in need.children],
            "seam": list(need.seam),
        }
    )
    return json.dumps(payload, indent=2)


def brief_json(
    client: str,
    results: list[NeedResult],
    stale: list[tuple[NeedResult, int]] | None = None,
) -> str:
    open_ = brief_open(results)
    return json.dumps(
        {
            "client": client,
            "open": [
                {
                    "id": r.need.id,
                    "text": r.need.text,
                    "must": r.need.must,
                    "opinion": r.need.is_opinion,
                    "hole": r.state is NeedState.HOLE,
                    "warrant": warrant(r.need),
                }
                for r in open_
            ],
            "confirm_still_wanted": [
                {"id": r.need.id, "text": r.need.text, "evidence_age": age}
                for r, age in sorted(stale or [], key=lambda t: (-t[1], t[0].need.id))
            ],
        },
        indent=2,
    )


def gate_json(report: GateReport) -> str:
    """The release gate as JSON: ``passed`` plus one row per blocking need and reason."""
    return json.dumps(
        {
            "release": report.release.id,
            "milestone": report.release.id,
            "passed": report.passed,
            "checked": report.checked,
            "blockers": [
                {
                    "id": b.need.id,
                    "text": b.need.text,
                    "release": b.release,
                    "milestone": b.release,
                    "state": b.state.value,
                    "reason": b.reason.value,
                }
                for b in report.blockers
            ],
        },
        indent=2,
    )


def plan_json(
    results: list[NeedResult],
    recurrence_counts: dict[str, int],
    *,
    revisit: bool = False,
    now: frozenset[str] = frozenset(),
    current: Release | None = None,
    issues: Mapping[str, tuple[str, ...]] | None = None,
) -> str:
    """The plan as JSON: the ranked rows, plus the current release (``null`` when none)."""
    ranked = rank(results, recurrence_counts, now)
    cited = issues or {}
    now_milestone = {"id": current.id, "text": current.text} if current is not None else None
    return json.dumps(
        {
            "revisit": revisit,
            "current_release": now_milestone,
            "current_milestone": now_milestone,
            "plan": [
                {
                    "rank": i,
                    "id": r.need.id,
                    "text": r.need.text,
                    "must": r.need.must,
                    "state": r.state.value,
                    "warrant": warrant(r.need),
                    "recurrence": recurrence_counts.get(r.need.id, 0),
                    "importance": r.need.importance,
                    "importance_is_guess": (r.need.importance is not None and r.need.is_opinion),
                    "goal": r.need.goal,
                    "release": r.need.release,
                    "milestone": r.need.release,
                    "now": r.need.id in now,
                    "issues": list(cited.get(r.need.id, ())),
                }
                for i, r in enumerate(ranked, 1)
            ],
        },
        indent=2,
    )


def variant_payload(g: VariantGroup) -> dict[str, object]:
    return {
        "score": round(g.score, 4),
        "members": [{"id": m.id, "client": m.client, "text": m.text} for m in g.members],
    }


def dup_payload(p: DupPair) -> dict[str, object]:
    return {
        "a": p.a.id,
        "b": p.b.id,
        "score": round(p.score, 4),
        "same_scope": p.same_scope,
        "a_text": p.a.text,
        "b_text": p.b.text,
    }


def inbox_json(items: list[InboxItem]) -> str:
    """The decision inbox as JSON: one object per open item, with its options (#113)."""
    return json.dumps(
        {
            "items": [
                {
                    "need": i.need_id,
                    "text": i.text,
                    "kind": i.kind.value,
                    "reason": i.reason,
                    "options": [{"label": o.label, "command": o.command} for o in i.options],
                    "proofs": list(i.proofs),
                }
                for i in items
            ],
            "total": len(items),
        },
        indent=2,
    )
