"""The decision inbox: open questions on a board that only a person can answer (#113).

The inbox only lists. It never records an answer, so an agent that runs it cannot decide for
the human. Each item names the command for every option, ready to run.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum, StrEnum

from .model import AttestationKind, Decision, Need, Release, Verdict, board_needs
from .status import NeedResult, NeedState, active_decisions


class InboxKind(StrEnum):
    """Why a person has to look at a need."""

    OPINION = "opinion"  # a need with no external evidence and no decision
    WARRANT_REVIEW = "warrant_review"  # a warrant review returned concerns or fail
    UNREVIEWED = "unreviewed"  # a delivered need whose proofs still need a review (#114)


@dataclass(frozen=True)
class InboxOption:
    """One way to answer an inbox item, with the command that records it."""

    label: str
    command: str


@dataclass(frozen=True)
class InboxItem:
    """One open decision for a person: the need, why it is open, and the options."""

    need_id: str
    text: str
    kind: InboxKind
    reason: str
    options: tuple[InboxOption, ...]
    proofs: tuple[str, ...] = ()  # filled for a warrant to review, so it shows beside the need


def _opinion(need: Need) -> InboxItem:
    has = "only an assumption" if need.only_assumption else "no source"
    return InboxItem(
        need_id=need.id,
        text=need.text,
        kind=InboxKind.OPINION,
        reason=f"need with {has}",
        options=(
            InboxOption(
                "record the decision that commits to it",
                f"prodc add decision D-? --needs {need.id} --text '...'",
            ),
            InboxOption(
                "add a real source", f"prodc capture {need.id} --kind secondary --locator ..."
            ),
            InboxOption("withdraw the need", f"prodc withdraw {need.id} --reason '...'"),
        ),
    )


def _warrant_review(need: Need) -> InboxItem:
    att = need.attestation
    assert att is not None and att.verdict is not None
    note = f": {att.comment}" if att.comment else ""
    return InboxItem(
        need_id=need.id,
        text=need.text,
        kind=InboxKind.WARRANT_REVIEW,
        reason=f"{att.kind.value} review by {att.who} returned {att.verdict.value}{note}",
        options=(
            InboxOption(
                "accept the proofs",
                f"prodc attest {need.id} --verdict pass --by <you> --date <today> <--human|--ai>",
            ),
            InboxOption("fix the proofs", f"edit the proofs of {need.id}, then attest again"),
            InboxOption("withdraw the need", f"prodc withdraw {need.id} --reason '...'"),
        ),
    )


def inbox(needs: list[Need], decisions: list[Decision]) -> list[InboxItem]:
    """Every open human decision on the active board, opinions first, by need id.

    An opinion that an active decision covers is not open. Drafts and flows are skipped.
    """
    decided = {nid for d in active_decisions(decisions) for nid in d.needs}
    active = sorted(board_needs(needs, include_drafts=False), key=lambda n: n.id)
    items = [_opinion(n) for n in active if n.is_opinion and not n.children and n.id not in decided]
    items += [
        _warrant_review(n)
        for n in active
        if n.attestation is not None
        and n.attestation.verdict is not None
        and n.attestation.verdict is not Verdict.PASS
    ]
    return items


class ReviewUrgency(IntEnum):
    """Why a delivered need waits for a review, most urgent first."""

    DID_NOT_PASS = 0  # a review exists and its verdict is not pass
    DECLARED_ONLY = 1  # no result file backs any proof, so only a reviewer can vouch for it
    UNREVIEWED = 2  # nobody reviewed it
    AI_ONLY = 3  # an AI passed it, on a board that asks for a person


def _urgency(r: NeedResult, ai_counts: bool) -> ReviewUrgency | None:
    """How urgent the review of a delivered need is, or None when its review is enough."""
    att = r.need.attestation
    if att is not None:
        if att.verdict is not Verdict.PASS:
            return ReviewUrgency.DID_NOT_PASS
        if att.kind is AttestationKind.HUMAN or ai_counts:
            return None
    if r.declared_only:
        return ReviewUrgency.DECLARED_ONLY
    return ReviewUrgency.UNREVIEWED if att is None else ReviewUrgency.AI_ONLY


def _unreviewed(r: NeedResult) -> InboxItem:
    att = r.need.attestation
    reason = "delivered, not reviewed"
    if att is not None:
        said = att.verdict.value if att.verdict else "no verdict"
        note = f": {att.comment}" if att.comment else ""
        kind = "AI" if att.kind is AttestationKind.AI else "human"
        reason = f"delivered, {kind} review by {att.who} ({said}){note}"
    if r.declared_only:
        reason += "; declared proofs only"
    return InboxItem(
        need_id=r.need.id,
        text=r.need.text,
        kind=InboxKind.UNREVIEWED,
        reason=reason,
        options=(
            InboxOption(
                "after you read the proofs",
                f"prodc attest {r.need.id} --verdict pass --by <you> --date <today> <--human|--ai>",
            ),
        ),
        proofs=r.need.proofs,
    )


def warrant_queue(
    results: list[NeedResult], *, ai_counts: bool = False, current: Release | None = None
) -> list[InboxItem]:
    """Delivered needs whose proofs still need a review (#114). Flows are skipped.

    A passing review by a person is enough. A passing AI review is enough only when ``ai_counts``
    (``[lint].ai_attestation = "counts"``). The order is: needs of the ``current`` release,
    then :class:`ReviewUrgency`, then id.
    """
    queue: list[tuple[bool, ReviewUrgency, str, NeedResult]] = []
    for r in results:
        if r.state is not NeedState.DELIVERED or not r.need.proofs or r.need.children:
            continue
        urgency = _urgency(r, ai_counts)
        if urgency is not None:
            later = current is None or r.need.release != current.id
            queue.append((later, urgency, r.need.id, r))
    return [_unreviewed(r) for *_, r in sorted(queue, key=lambda q: q[:3])]
