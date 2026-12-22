"""Load need files (YAML) into :class:`~prodc.model.Need` objects.

A file-level ``who``/``client`` default every need in it; a need may override either.
IDs are globally unique (children reference ids across files), so a duplicate is a
:class:`LoaderError`. A flow (need with ``children``) must not also carry ``proofs``.
"""

from __future__ import annotations

import datetime
import difflib
import hashlib
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import cast

import yaml

from .catalog import find as find_catalog_entry
from .catalog import reserved_pack
from .config import Config
from .deprecation import deprecation
from .issues import read_issues
from .model import (
    RESOURCE_PREFIX,
    Answer,
    Attestation,
    AttestationKind,
    Child,
    Decision,
    Goal,
    LookVerdict,
    Model,
    Need,
    NeedPath,
    Outcome,
    Principle,
    ProofKind,
    ProofState,
    Release,
    Role,
    Source,
    SourceKind,
    Stage,
    Term,
    Verdict,
    Withdrawal,
    WithdrawalKind,
)


class LoaderError(Exception):
    pass


def _as_mapping(value: object, where: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise LoaderError(f"{where}: expected a mapping")
    return cast("dict[str, object]", value)


def _as_list(value: object, where: str) -> list[object]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise LoaderError(f"{where}: expected a list")
    return cast("list[object]", value)


def _as_str(value: object, where: str) -> str:
    if not isinstance(value, str):
        raise LoaderError(f"{where}: expected a string")
    return value


def _opt_str(value: object, where: str) -> str | None:
    if value is None:
        return None
    # A bare ``date: 2026-09-20`` parses as a date, not a string. Accept it.
    if isinstance(value, datetime.date):
        return value.isoformat()
    return _as_str(value, where)


def _opt_importance(value: object, where: str) -> int | None:
    if value is None:
        return None
    # bool is a subclass of int. Reject it so ``importance: true`` is not read as 1.
    if isinstance(value, bool) or not isinstance(value, int):
        raise LoaderError(f"{where}: expected a positive integer ordinal")
    if value < 1:
        raise LoaderError(f"{where}: expected a positive integer ordinal, got {value}")
    return value


def _as_bool(value: object, where: str) -> bool:
    if not isinstance(value, bool):
        raise LoaderError(f"{where}: expected a boolean")
    return value


def _outcome(raw: object, where: str) -> Outcome | None:
    if raw is None:
        return None
    tbl = _as_mapping(raw, where)
    if "landed" not in tbl:
        raise LoaderError(f"{where}: an outcome needs 'landed: true' or 'landed: false'")
    date = _opt_str(tbl.get("date"), f"{where}.date")
    who = _opt_str(tbl.get("who"), f"{where}.who")
    if not date or not who:
        raise LoaderError(f"{where}: an outcome needs both 'who' and 'date'")
    return Outcome(
        landed=_as_bool(tbl["landed"], f"{where}.landed"),
        date=date,
        who=who,
        evidence=_opt_str(tbl.get("evidence"), f"{where}.evidence"),
    )


def _need_path(raw: object, where: str) -> NeedPath | None:
    if raw is None:
        return None
    tbl = _as_mapping(raw, where)
    max_clicks = tbl.get("max_clicks")
    if max_clicks is not None and (
        isinstance(max_clicks, bool) or not isinstance(max_clicks, int) or max_clicks < 0
    ):
        raise LoaderError(f"{where}.max_clicks: expected a whole number >= 0, got {max_clicks!r}")
    return NeedPath(
        start=_as_str(tbl.get("start"), f"{where}.start"),
        outcome=_as_str(tbl.get("outcome"), f"{where}.outcome"),
        max_clicks=max_clicks,
        proof=_opt_str(tbl.get("proof"), f"{where}.proof"),
    )


def _attestation(raw: object, where: str) -> Attestation | None:
    if raw is None:
        return None
    tbl = _as_mapping(raw, where)
    who = _opt_str(tbl.get("who"), f"{where}.who")
    date = _opt_str(tbl.get("date"), f"{where}.date")
    if not who or not date:
        raise LoaderError(f"{where}: an attestation needs both 'who' and 'date'")
    kinds = "|".join(k.value for k in AttestationKind)
    kind_name = _opt_str(tbl.get("kind"), f"{where}.kind")
    if not kind_name:
        raise LoaderError(f"{where}: an attestation needs 'kind', who reviewed it ({kinds})")
    try:
        kind = AttestationKind(kind_name)
    except ValueError:
        raise LoaderError(f"{where}.kind: unknown kind {kind_name!r} ({kinds})") from None
    verdict_name = _opt_str(tbl.get("verdict"), f"{where}.verdict")
    verdict: Verdict | None = None
    if verdict_name is not None:
        try:
            verdict = Verdict(verdict_name)
        except ValueError:
            verdicts = "|".join(v.value for v in Verdict)
            raise LoaderError(
                f"{where}.verdict: unknown verdict {verdict_name!r} ({verdicts})"
            ) from None
    return Attestation(
        who=who,
        date=date,
        kind=kind,
        verdict=verdict,
        comment=_opt_str(tbl.get("comment"), f"{where}.comment"),
    )


def _verdict(raw: object, where: str) -> LookVerdict:
    tbl = _as_mapping(raw, where)
    text: dict[str, str] = {}
    for key in ("judge", "screenshot", "version", "verdict", "date"):
        value = _opt_str(tbl.get(key), f"{where}.{key}")
        if not value:
            raise LoaderError(f"{where}: a verdict needs '{key}'")
        text[key] = value
    try:
        verdict = Verdict(text["verdict"])
    except ValueError:
        verdicts = "|".join(v.value for v in Verdict)
        raise LoaderError(
            f"{where}.verdict: unknown verdict {text['verdict']!r} ({verdicts})"
        ) from None
    score = tbl.get("score")
    if score is not None and (isinstance(score, bool) or not isinstance(score, (int, float))):
        raise LoaderError(f"{where}.score: expected a number, got {score!r}")
    return LookVerdict(
        judge=text["judge"],
        screenshot=text["screenshot"],
        version=text["version"],
        verdict=verdict,
        date=text["date"],
        score=None if score is None else float(score),
        sha256=_opt_str(tbl.get("sha256"), f"{where}.sha256"),
    )


def is_url(screenshot: str) -> bool:
    """True when a screenshot is a URL, which prodc records and never fetches."""
    return "://" in screenshot


def screenshot_digest(root: Path, screenshot: str) -> str | None:
    """The sha256 of a screenshot file under ``root``, or None when there is no such file."""
    path = root / screenshot
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _stale(verdict: LookVerdict, root: Path) -> str | None:
    """Why a verdict on a file no longer holds, or None (it holds, or it is on a URL)."""
    if is_url(verdict.screenshot):
        return None
    now = screenshot_digest(root, verdict.screenshot)
    if now is None:
        return "screenshot file is missing"
    if verdict.sha256 is None:
        return "no sha256 recorded, judge it again"
    if now != verdict.sha256:
        return "screenshot changed since it was judged"
    return None


def _check_verdicts(needs: list[Need], config: Config) -> list[Need]:
    """Set which verdicts count and which are stale (PD-17)."""
    return [
        replace(
            n,
            verdicts=tuple(
                replace(v, counts=v.judge in config.visual_judges, stale=_stale(v, config.root))
                for v in n.verdicts
            ),
        )
        if n.verdicts
        else n
        for n in needs
    ]


def _check_machine_proofs(needs: list[Need], config: Config) -> list[Need]:
    """Record on each need its proofs that pass as a machine check (PD-23).

    A declared pass (no results file, or an unreadable one) never counts.
    """

    def passes(locator: str) -> bool:
        name, _, payload = locator.partition(":")
        if name not in config.machine_checked:
            return False
        result = config.adapters[name].resolve(payload)
        return result.state is ProofState.DELIVERED and not result.declared

    return [replace(n, machine_checked=tuple(p for p in n.proofs if passes(p))) for n in needs]


def _stage(raw: object, draft: bool, where: str) -> Stage:
    """The capture stage of a need: ``stage:``, else ``captured`` for a draft, else ``committed``.

    ``draft: true`` is the captured stage, so ``stage: triaged`` or ``committed`` next to it is a
    contradiction and is rejected (#77).
    """
    if raw is None:
        return Stage.CAPTURED if draft else Stage.COMMITTED
    name = _as_str(raw, where)
    try:
        stage = Stage(name)
    except ValueError:
        stages = "|".join(s.value for s in Stage)
        raise LoaderError(f"{where}: unknown stage {name!r} ({stages})") from None
    if draft and stage is not Stage.CAPTURED:
        raise LoaderError(f"{where}: draft: true means captured, not {stage.value}")
    return stage


def _expects(raw: object, where: str) -> ProofKind | None:
    """Parse ``expects: test|eval|observed|accept|prototype`` into a :class:`ProofKind` (#78)."""
    if raw is None:
        return None
    name = _as_str(raw, where)
    try:
        return ProofKind(name)
    except ValueError:
        kinds = "|".join(k.value for k in ProofKind)
        raise LoaderError(f"{where}: unknown proof kind {name!r} ({kinds})") from None


def _answer(raw: object, where: str) -> Answer | None:
    """Parse ``answer: yes|no|inconclusive`` into an :class:`Answer`, validated like other enums.

    The direction a settled research question resolved; absent on a product need. Same
    ``Enum(name) except ValueError`` pattern as ``SourceKind`` so an unknown value is
    a :class:`LoaderError` the author owns, not silent junk.

    YAML 1.1 reads a bare ``yes``/``no`` as a boolean, so ``answer: no`` arrives as ``False``.
    coerced back to the string here, the same way ``_opt_str`` accepts a bare ``date:`` that
    parsed as a date. ``inconclusive`` is a plain string and needs no coercion.
    """
    if raw is None:
        return None
    if isinstance(raw, bool):
        raw = "yes" if raw else "no"
    name = _as_str(raw, where)
    try:
        return Answer(name)
    except ValueError:
        answers = "|".join(a.value for a in Answer)
        raise LoaderError(f"{where}: unknown answer {name!r} ({answers})") from None


def _withdrawal(raw: object, where: str) -> Withdrawal | None:
    """Parse ``withdrawn: {reason, date, kind?, principle?}`` into a :class:`Withdrawal` (#74).

    ``reason`` and ``date`` are required when the key is present. A decision against a need must
    say why and when, the same way an attestation needs who and when. ``kind`` is optional and
    defaults to ``wont_do``; it is validated with the same ``Enum(name) except ValueError`` pattern
    as ``SourceKind``, so an unknown kind is a :class:`LoaderError` the author owns. ``principle`` is
    an optional Principle id, checked against the declared principles once every file is loaded.
    """
    if raw is None:
        return None
    tbl = _as_mapping(raw, where)
    reason = _opt_str(tbl.get("reason"), f"{where}.reason")
    date = _opt_str(tbl.get("date"), f"{where}.date")
    if not reason or not date:
        raise LoaderError(f"{where}: a withdrawal needs both 'reason' and 'date'")
    kind_name = _opt_str(tbl.get("kind"), f"{where}.kind") or WithdrawalKind.WONT_DO.value
    try:
        kind = WithdrawalKind(kind_name)
    except ValueError:
        kinds = "|".join(k.value for k in WithdrawalKind)
        raise LoaderError(
            f"{where}.kind: unknown withdrawal kind {kind_name!r} ({kinds})"
        ) from None
    principle = _opt_str(tbl.get("principle"), f"{where}.principle")
    of = _opt_str(tbl.get("of"), f"{where}.of")
    return Withdrawal(reason=reason, date=date, kind=kind, principle=principle, of=of)


# Old source-kind names (pre-0.3.58) mapped to the primary/secondary/assumption ladder, so
# existing need files keep loading, with a notice that fails lint. `interview` was live user contact (primary); `artifact` was a
# cited document (secondary); `proxy`/`internal` were both unevidenced guesses (assumption).
_SOURCE_KIND_ALIASES = {
    "interview": SourceKind.PRIMARY,
    "artifact": SourceKind.SECONDARY,
    "proxy": SourceKind.ASSUMPTION,
    "internal": SourceKind.ASSUMPTION,
}


def _source(raw: object, where: str) -> Source:
    tbl = _as_mapping(raw, where)
    kind_name = _opt_str(tbl.get("kind"), f"{where}.kind") or SourceKind.ASSUMPTION.value
    kind = _SOURCE_KIND_ALIASES.get(kind_name)
    if kind is None:
        try:
            kind = SourceKind(kind_name)
        except ValueError:
            kinds = "|".join(k.value for k in SourceKind)
            raise LoaderError(f"{where}.kind: unknown kind {kind_name!r} ({kinds})") from None
    return Source(
        kind=kind,
        who=_opt_str(tbl.get("who"), f"{where}.who"),
        role=_opt_str(tbl.get("role"), f"{where}.role"),
        date=_opt_str(tbl.get("date"), f"{where}.date"),
        quote=_opt_str(tbl.get("quote"), f"{where}.quote"),
        locator=_opt_str(tbl.get("locator"), f"{where}.locator"),
        observed_at=_opt_str(tbl.get("observed_at"), f"{where}.observed_at"),
        anchor=_opt_str(tbl.get("anchor"), f"{where}.anchor"),
        note=_opt_str(tbl.get("note"), f"{where}.note"),
    )


def _child(raw: object, where: str) -> Child:
    """Parse one flow edge: a bare id string, or a ``{id, step}`` mapping (#90).

    A bare ``US-050`` stays valid (``Child("US-050")`` with no step), so existing flows load
    unchanged; a mapping adds the optional ``step`` the edge plays in the journey.
    """
    if isinstance(raw, str):
        return Child(id=raw)
    tbl = _as_mapping(raw, where)
    return Child(
        id=_as_str(tbl.get("id"), f"{where}.id"),
        step=_opt_str(tbl.get("step"), f"{where}.step"),
    )


def _need(
    raw: object,
    where: str,
    file_who: str | None,
    file_client: str | None,
    file_role: str | None = None,
) -> Need:
    tbl = _as_mapping(raw, where)
    nid = _as_str(tbl.get("id"), f"{where}.id")
    text = _as_str(tbl.get("text"), f"{where}.text")
    description = _opt_str(tbl.get("description"), f"{where}.description")
    must = _as_bool(tbl["must"], f"{where}.must") if "must" in tbl else False
    who = _opt_str(tbl.get("who"), f"{where}.who") or file_who
    role = _opt_str(tbl.get("role"), f"{where}.role") or file_role
    client = _opt_str(tbl.get("client"), f"{where}.client") or file_client
    variant_of = _opt_str(tbl.get("variant_of"), f"{where}.variant_of")
    importance = _opt_importance(tbl.get("importance"), f"{where}.importance")
    importance_set_at = _opt_str(tbl.get("importance_set_at"), f"{where}.importance_set_at")
    claim = _opt_str(tbl.get("claim"), f"{where}.claim")
    attestation = _attestation(tbl.get("attestation"), f"{where}.attestation")
    goal = _opt_str(tbl.get("goal"), f"{where}.goal")
    release = _opt_str(tbl.get("release"), f"{where}.release")
    expects = _expects(tbl.get("expects"), f"{where}.expects")
    product = _as_bool(tbl["product"], f"{where}.product") if "product" in tbl else True
    draft = _as_bool(tbl["draft"], f"{where}.draft") if "draft" in tbl else False
    stage = _stage(tbl.get("stage"), draft, f"{where}.stage")
    draft_added = _opt_str(tbl.get("draft_added"), f"{where}.draft_added")
    withdrawn = _withdrawal(tbl.get("withdrawn"), f"{where}.withdrawn")
    answer = _answer(tbl.get("answer"), f"{where}.answer")
    path = _need_path(tbl.get("path"), f"{where}.path")
    outcome = _outcome(tbl.get("outcome"), f"{where}.outcome")
    if outcome is not None and answer is not None:
        raise LoaderError(
            f"{where} ({nid}): 'outcome' is for a delivered product need; a research question "
            "settles with 'answer', it has no delivery outcome"
        )

    sources = tuple(
        _source(s, f"{where}.sources[{i}]")
        for i, s in enumerate(_as_list(tbl.get("sources"), f"{where}.sources"))
    )
    proofs = tuple(
        _as_str(p, f"{where}.proofs[{i}]")
        for i, p in enumerate(_as_list(tbl.get("proofs"), f"{where}.proofs"))
    )
    children = tuple(
        _child(c, f"{where}.children[{i}]")
        for i, c in enumerate(_as_list(tbl.get("children"), f"{where}.children"))
    )
    seam = tuple(
        _as_str(s, f"{where}.seam[{i}]")
        for i, s in enumerate(_as_list(tbl.get("seam"), f"{where}.seam"))
    )
    not_duplicate_of = tuple(
        _as_str(d, f"{where}.not_duplicate_of[{i}]")
        for i, d in enumerate(_as_list(tbl.get("not_duplicate_of"), f"{where}.not_duplicate_of"))
    )
    not_variant_of = tuple(
        _as_str(d, f"{where}.not_variant_of[{i}]")
        for i, d in enumerate(_as_list(tbl.get("not_variant_of"), f"{where}.not_variant_of"))
    )
    contradicts = tuple(
        _as_str(c, f"{where}.contradicts[{i}]")
        for i, c in enumerate(_as_list(tbl.get("contradicts"), f"{where}.contradicts"))
    )
    tags = tuple(
        _as_str(t, f"{where}.tags[{i}]")
        for i, t in enumerate(_as_list(tbl.get("tags"), f"{where}.tags"))
    )
    terms = tuple(
        _as_str(t, f"{where}.terms[{i}]")
        for i, t in enumerate(_as_list(tbl.get("terms"), f"{where}.terms"))
    )
    visual = _as_bool(tbl["visual"], f"{where}.visual") if "visual" in tbl else False
    verdicts = tuple(
        _verdict(v, f"{where}.verdicts[{i}]")
        for i, v in enumerate(_as_list(tbl.get("verdicts"), f"{where}.verdicts"))
    )
    if verdicts and not visual:
        raise LoaderError(f"{where} ({nid}): 'verdicts' is for a need with visual: true")
    if children and proofs:
        raise LoaderError(
            f"{where} ({nid}): a flow (need with children) proves its steps via the "
            "children's proofs and its between-steps behaviour via 'seam', not 'proofs'"
        )
    if seam and not children:
        raise LoaderError(f"{where} ({nid}): 'seam' is for a flow; a leaf need uses 'proofs'")

    return Need(
        id=nid,
        text=text,
        description=description,
        who=who,
        role=role,
        must=must,
        sources=sources,
        proofs=proofs,
        children=children,
        seam=seam,
        client=client,
        variant_of=variant_of,
        importance=importance,
        claim=claim,
        attestation=attestation,
        goal=goal,
        release=release,
        expects=expects,
        product=product,
        not_duplicate_of=not_duplicate_of,
        not_variant_of=not_variant_of,
        contradicts=contradicts,
        tags=tags,
        terms=terms,
        visual=visual,
        verdicts=verdicts,
        path=path,
        outcome=outcome,
        importance_set_at=importance_set_at,
        stage=stage,
        draft_added=draft_added,
        withdrawn=withdrawn,
        answer=answer,
        awaits=tuple(
            _as_str(a, f"{where}.awaits[{i}]")
            for i, a in enumerate(_as_list(tbl.get("awaits"), f"{where}.awaits"))
        ),
    )


def _goal(raw: object, where: str) -> Goal:
    tbl = _as_mapping(raw, where)
    return Goal(
        id=_as_str(tbl.get("id"), f"{where}.id"),
        text=_as_str(tbl.get("text"), f"{where}.text"),
        metric=_opt_str(tbl.get("metric"), f"{where}.metric"),
        description=_opt_str(tbl.get("description"), f"{where}.description"),
        target=_opt_str(tbl.get("target"), f"{where}.target"),
    )


def _release(raw: object, where: str) -> Release:
    tbl = _as_mapping(raw, where)
    return Release(
        shipped=_opt_str(tbl.get("shipped"), f"{where}.shipped"),
        id=_as_str(tbl.get("id"), f"{where}.id"),
        text=_as_str(tbl.get("text"), f"{where}.text"),
        needs=tuple(
            _as_str(n, f"{where}.needs[{i}]")
            for i, n in enumerate(_as_list(tbl.get("needs"), f"{where}.needs"))
        ),
    )


def _term(raw: object, where: str) -> Term:
    """Parse one ``glossary:`` entry: a term, what it means, and its optional scope (#72)."""
    tbl = _as_mapping(raw, where)
    scope = _opt_str(tbl.get("scope"), f"{where}.scope")
    if scope is not None and scope != "global":
        kind, _, ident = scope.partition(":")
        if kind != "client" or not ident:
            raise LoaderError(f"{where}.scope: must be 'global' or 'client:<id>', not {scope!r}")
    return Term(
        term=_as_str(tbl.get("term"), f"{where}.term"),
        text=_as_str(tbl.get("text"), f"{where}.text"),
        scope=None if scope in (None, "global") else scope,
    )


def _role(raw: object, where: str) -> Role:
    tbl = _as_mapping(raw, where)
    return Role(
        id=_as_str(tbl.get("id"), f"{where}.id"),
        text=_as_str(tbl.get("text"), f"{where}.text"),
    )


def _principle(raw: object, where: str) -> Principle:
    """Parse one ``principles:`` entry: a product commitment with its provenance and guards."""
    tbl = _as_mapping(raw, where)
    pid = _as_str(tbl.get("id"), f"{where}.id")
    pack = reserved_pack(pid)
    if pack is not None and find_catalog_entry(pid) is None:
        raise LoaderError(
            f"principle {pid!r}: the '{pack}-' prefix is reserved for catalog entries; "
            "use 'prodc add principle --from-catalog' or choose a different id prefix"
        )
    proofs = tuple(
        _as_str(p, f"{where}.proofs[{i}]")
        for i, p in enumerate(_as_list(tbl.get("proofs"), f"{where}.proofs"))
    )
    for p in proofs:
        if p.split(":", 1)[0] == "need":
            raise LoaderError(
                f"principle {pid!r}: proof {p!r} is a need reference; a principle guards the "
                "code, it does not wait on a need to settle (that inverts the OST)"
            )
    return Principle(
        id=pid,
        text=_as_str(tbl.get("text"), f"{where}.text"),
        scope=_opt_str(tbl.get("scope"), f"{where}.scope") or "product",
        revised_at=_opt_str(tbl.get("revised_at"), f"{where}.revised_at"),
        sources=tuple(
            _source(s, f"{where}.sources[{i}]")
            for i, s in enumerate(_as_list(tbl.get("sources"), f"{where}.sources"))
        ),
        implemented_in=_opt_str(tbl.get("implemented_in"), f"{where}.implemented_in"),
        proofs=proofs,
        withdrawn=_withdrawal(tbl.get("withdrawn"), f"{where}.withdrawn"),
    )


def _decision(raw: object, where: str) -> Decision:
    """Parse one ``decisions:`` entry: the solution chosen for a need, and what was rejected.

    ``needs`` must be non-empty unless ``draft`` is true: a committed decision with no need it
    serves is engineering with no product reason, refused here rather than nagged at by a soft
    lint. A draft with no need is an idea. ``withdrawn`` reuses the Need withdrawal (a superseded
    decision keeps its record).
    """
    tbl = _as_mapping(raw, where)
    needs = tuple(
        _as_str(n, f"{where}.needs[{i}]")
        for i, n in enumerate(_as_list(tbl.get("needs"), f"{where}.needs"))
    )
    draft = _as_bool(tbl["draft"], f"{where}.draft") if "draft" in tbl else False
    if not needs and not draft:
        raise LoaderError(
            f"{where}: a decision must serve at least one need (needs: [...]) unless draft: true"
        )
    return Decision(
        id=_as_str(tbl.get("id"), f"{where}.id"),
        text=_as_str(tbl.get("text"), f"{where}.text"),
        needs=needs,
        alternatives=tuple(
            _as_str(a, f"{where}.alternatives[{i}]")
            for i, a in enumerate(_as_list(tbl.get("alternatives"), f"{where}.alternatives"))
        ),
        consequences=_opt_str(tbl.get("consequences"), f"{where}.consequences"),
        principles=tuple(
            _as_str(p, f"{where}.principles[{i}]")
            for i, p in enumerate(_as_list(tbl.get("principles"), f"{where}.principles"))
        ),
        decided_at=_opt_str(tbl.get("decided_at"), f"{where}.decided_at"),
        draft=draft,
        draft_added=_opt_str(tbl.get("draft_added"), f"{where}.draft_added"),
        withdrawn=_withdrawal(tbl.get("withdrawn"), f"{where}.withdrawn"),
        awaits=tuple(
            _as_str(a, f"{where}.awaits[{i}]")
            for i, a in enumerate(_as_list(tbl.get("awaits"), f"{where}.awaits"))
        ),
    )


@dataclass
class _Loaded:
    """One file's nouns, accumulated across the glob into the final :class:`Model`."""

    needs: list[Need] = field(default_factory=list[Need])
    goals: list[Goal] = field(default_factory=list[Goal])
    releases: list[Release] = field(default_factory=list[Release])
    roles: list[Role] = field(default_factory=list[Role])
    principles: list[Principle] = field(default_factory=list[Principle])
    decisions: list[Decision] = field(default_factory=list[Decision])
    glossary: list[Term] = field(default_factory=list[Term])
    notices: list[str] = field(default_factory=list[str])
    deprecations: list[str] = field(default_factory=list[str])


@dataclass(frozen=True)
class _Shape:
    """The keys one YAML mapping may carry, and the shape of the mappings nested under them."""

    keys: frozenset[str]
    nested: Mapping[str, _Shape] = field(default_factory=dict[str, "_Shape"])


def _shape(keys: str, **nested: _Shape) -> _Shape:
    return _Shape(frozenset(keys.split()) | frozenset(nested), nested)


_SOURCE_SHAPE = _shape("kind who role date quote locator observed_at anchor note")
_WITHDRAWAL_SHAPE = _shape("reason date kind principle of")
_FILE_SHAPE = _shape(
    "who client role",
    needs=_shape(
        "id text description must who role client variant_of importance importance_set_at claim "
        "goal release expects product draft stage draft_added answer awaits proofs seam "
        "not_duplicate_of not_variant_of contradicts tags terms visual",
        verdicts=_shape("judge screenshot version verdict date score sha256"),
        sources=_SOURCE_SHAPE,
        children=_shape("id step"),
        attestation=_shape("who date kind verdict comment"),
        withdrawn=_WITHDRAWAL_SHAPE,
        path=_shape("start outcome max_clicks proof"),
        outcome=_shape("landed date who evidence"),
    ),
    goals=_shape("id text metric description target"),
    releases=_shape("id text needs shipped"),
    milestones=_shape("id text needs shipped"),
    roles=_shape("id text"),
    principles=_shape(
        "id text scope revised_at implemented_in proofs",
        sources=_SOURCE_SHAPE,
        withdrawn=_WITHDRAWAL_SHAPE,
    ),
    decisions=_shape(
        "id text needs alternatives consequences principles decided_at draft draft_added awaits",
        withdrawn=_WITHDRAWAL_SHAPE,
    ),
    glossary=_shape("term text scope"),
)


def _unknown_keys(raw: object, shape: _Shape, where: str) -> list[str]:
    """A notice for each key ``shape`` does not list, so a typo or a removed key is not lost.

    A notice, not a :class:`LoaderError`: a load failure would also block every write, so the board
    could not be fixed through the CLI (#96). ``lint`` exits 1 on it. The value stays in the file.
    """
    if isinstance(raw, list):
        items = cast("list[object]", raw)
        return [n for i, x in enumerate(items) for n in _unknown_keys(x, shape, f"{where}[{i}]")]
    if not isinstance(raw, dict):
        return []  # a bare child id, or a wrong type the noun parsers already refused
    tbl = cast("dict[object, object]", raw)
    out: list[str] = []
    for key, value in tbl.items():
        if key not in shape.keys:
            close = difflib.get_close_matches(str(key), sorted(shape.keys), n=1, cutoff=0.8)
            hint = f" (did you mean '{close[0]}'?)" if close else ""
            out.append(f"{where}: unknown key '{key}' is ignored{hint}")
        elif isinstance(key, str) and key in shape.nested:
            out += _unknown_keys(value, shape.nested[key], f"{where}.{key}")
    return out


# Need fields 0.12 removes, with what to do instead. Each loads as before; a board that uses one
# gets one line per field per run, not one per need.
_DEPRECATED_NEED_FIELDS: dict[str, str] = {
    "must": "every need is needed: put the order of work in milestones: needs:",
    "release": "list the need under milestones: needs:, in the order to do it",
    "tags": "use goal: or role:, or list the need under a milestone",
    "importance": "put the order of work in milestones: needs:",
    "importance_set_at": "put the order of work in milestones: needs:",
    "contradicts": "withdraw one need out_of_scope citing the principle that decides",
    "terms": "define the word in the need text",
    "expects": "leave the need a HOLE until a proof exists",
    "children": "flows are removed: list the needs under a milestone or goal instead",
    "seam": "flows are removed: give the end-to-end test its own need",
}


def _deprecated_fields(tbl: Mapping[str, object], where: str) -> list[str]:
    """One deprecation line per deprecated need field or top-level key the file uses."""
    used: list[str] = []
    for i, raw in enumerate(_as_list(tbl.get("needs"), f"{where}.needs")):
        item = _as_mapping(raw, f"{where}.needs[{i}]")
        used += [k for k in _DEPRECATED_NEED_FIELDS if k in item]
    out = [deprecation(f"need field {k}", _DEPRECATED_NEED_FIELDS[k]) for k in dict.fromkeys(used)]
    if "glossary" in tbl:
        out.append(deprecation("glossary:", "define the word in the need text"))
    return out


def _deprecated_values(tbl: Mapping[str, object], where: str) -> list[str]:
    """A notice for each old source kind and each ``product: false``, in file order.

    Both still load, so the board keeps working and ``lint`` names what to change.
    """
    out: list[str] = []
    for noun in ("needs", "principles"):
        for i, raw in enumerate(_as_list(tbl.get(noun), f"{where}.{noun}")):
            item = _as_mapping(raw, f"{where}.{noun}[{i}]")
            if item.get("product") is False:
                out.append(
                    f"{where}.{noun}[{i}]: 'product: false' is deprecated: "
                    "file engineering work as an issue ([prodc].issues)"
                )
            sources = _as_list(item.get("sources"), f"{where}.{noun}[{i}].sources")
            for j, source in enumerate(sources):
                kind = _as_mapping(source, f"{where}.{noun}[{i}].sources[{j}]").get("kind")
                if isinstance(kind, str) and kind in _SOURCE_KIND_ALIASES:
                    out.append(
                        f"{where}.{noun}[{i}].sources[{j}]: kind '{kind}' is now "
                        f"'{_SOURCE_KIND_ALIASES[kind].value}'"
                    )
    return out


def yaml_error_message(where: str, text: str, exc: yaml.YAMLError) -> str:
    """Turn a raw PyYAML parse error into a prodc message naming the file, line and nearest need (#84).

    PyYAML points at ``"<unicode string>", line N`` with no file or need id; on a 200-line board that
    leaves the author hunting by hand. We name the file and line, scan back to the nearest ``id:`` so
    the offending need is identified, and (for the common ``": "``-in-prose case) spells out the fix.
    """
    mark = getattr(exc, "problem_mark", None)
    problem = getattr(exc, "problem", None) or "invalid YAML"
    if mark is None:
        return f"{where}: invalid YAML: {exc}"
    lines = text.splitlines()
    loc = f"{where}: line {mark.line + 1}"
    nid: str | None = None
    for j in range(min(mark.line, len(lines) - 1), -1, -1):
        m = re.match(r"^\s*-?\s*id:\s*(\S+)", lines[j])
        if m:
            nid = m.group(1).strip("\"'")
            break
    if nid is not None:
        loc += f" (need {nid!r})"
    msg = f"{loc}: {problem}"
    if "mapping values are not allowed here" in problem:
        msg += (
            " (a ': ' in an unquoted claim/text reads as a nested mapping; "
            "quote the value in single quotes or rephrase)"
        )
    return msg


_SHARED_ID_KINDS = ("need", "role", "principle", "decision")


def _load_file(path: Path, seen: dict[str, dict[str, Path]]) -> _Loaded:
    """Parse one prodc file for every noun list it carries (``needs:``/``goals:``/``principles:``/…)."""
    where = path.name
    text = path.read_text(encoding="utf-8")
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise LoaderError(yaml_error_message(where, text, exc)) from exc
    out = _Loaded()
    if doc is None:
        return out
    tbl = _as_mapping(doc, where)
    file_who = _opt_str(tbl.get("who"), f"{where}.who")
    file_client = _opt_str(tbl.get("client"), f"{where}.client")
    # A file may name one role for all its needs, like `who`/`client` (#96); validated at load.
    file_role = _opt_str(tbl.get("role"), f"{where}.role")

    def _unique(kind: str, nid: str) -> None:
        prior = seen[kind].get(nid)
        if prior is not None:
            noun = "milestone" if kind == "release" else kind
            raise LoaderError(f"duplicate {noun} id {nid!r} in {where} and {prior.name}")
        # A need, role, principle and decision share one id space: a child may name any of them.
        if kind in _SHARED_ID_KINDS:
            for other in _SHARED_ID_KINDS:
                clash = seen[other].get(nid) if other != kind else None
                if clash is not None:
                    raise LoaderError(
                        f"{kind} id {nid!r} in {where} is already a {other} id in {clash.name}"
                    )
        seen[kind][nid] = path

    for i, raw in enumerate(_as_list(tbl.get("needs"), f"{where}.needs")):
        need = _need(raw, f"{where}.needs[{i}]", file_who, file_client, file_role)
        _unique("need", need.id)
        out.needs.append(need)
    for i, raw in enumerate(_as_list(tbl.get("goals"), f"{where}.goals")):
        goal = _goal(raw, f"{where}.goals[{i}]")
        _unique("goal", goal.id)
        out.goals.append(goal)
    # ``milestones:`` is another name for ``releases:``; one file uses one of them (PD-24)
    if "milestones" in tbl and "releases" in tbl:
        raise LoaderError(f"{where}: has both 'milestones:' and 'releases:'; keep one of them")
    key = "milestones" if "milestones" in tbl else "releases"
    for i, raw in enumerate(_as_list(tbl.get(key), f"{where}.{key}")):
        release = _release(raw, f"{where}.{key}[{i}]")
        _unique("release", release.id)
        out.releases.append(release)
    for i, raw in enumerate(_as_list(tbl.get("roles"), f"{where}.roles")):
        role = _role(raw, f"{where}.roles[{i}]")
        _unique("role", role.id)
        out.roles.append(role)
    for i, raw in enumerate(_as_list(tbl.get("principles"), f"{where}.principles")):
        principle = _principle(raw, f"{where}.principles[{i}]")
        _unique("principle", principle.id)
        out.principles.append(principle)
    for i, raw in enumerate(_as_list(tbl.get("decisions"), f"{where}.decisions")):
        decision = _decision(raw, f"{where}.decisions[{i}]")
        _unique("decision", decision.id)
        out.decisions.append(decision)
    for i, raw in enumerate(_as_list(tbl.get("glossary"), f"{where}.glossary")):
        out.glossary.append(_term(raw, f"{where}.glossary[{i}]"))
    out.notices.extend(_unknown_keys(tbl, _FILE_SHAPE, where))
    out.notices.extend(_deprecated_values(tbl, where))
    out.deprecations.extend(_deprecated_fields(tbl, where))
    return out


def _check_glossary(glossary: list[Term]) -> None:
    """A term has one entry per scope: a second one for the same scope is a typo you own (#72)."""
    seen: set[tuple[str, str | None]] = set()
    for t in glossary:
        key = (t.term, t.scope)
        if key in seen:
            where = t.scope or "global"
            raise LoaderError(f"duplicate glossary entry for term {t.term!r} in scope {where}")
        seen.add(key)


def load(config: Config) -> Model:
    """Read every prodc file once into a :class:`~prodc.model.Model`, then validate cross-refs.

    One loader for every noun: ids are unique within their kind, and each string reference
    (``variant_of``, ``children``, ``goal``, ``release``, ``role``, a withdrawal's ``principle``) is
    checked here as a hard error. A dangling reference to something declared in these files is a
    typo you own, not a runtime unknown. ``role`` is checked unconditionally like
    ``goal``/``release``: it is a new field, so (unlike free-text ``who``) there is no migration
    reason to make it lax.
    """
    acc = _Loaded()
    seen: dict[str, dict[str, Path]] = {
        "need": {},
        "goal": {},
        "release": {},
        "role": {},
        "principle": {},
        "decision": {},
    }
    for path in config.prodc_files():
        f = _load_file(path, seen)
        acc.needs.extend(f.needs)
        acc.goals.extend(f.goals)
        acc.releases.extend(f.releases)
        acc.roles.extend(f.roles)
        acc.principles.extend(f.principles)
        acc.decisions.extend(f.decisions)
        acc.glossary.extend(f.glossary)
        acc.notices.extend(f.notices)
        acc.deprecations.extend(f.deprecations)
    acc.needs = _check_machine_proofs(_check_verdicts(acc.needs, config), config)
    _check_variants(acc.needs)
    _check_children(acc.needs)
    _check_awaits(acc.needs)
    _check_contradicts(acc.needs)
    _check_ref(acc.needs, "goal", lambda n: n.goal, {g.id for g in acc.goals})
    _check_ref(acc.needs, "release", lambda n: n.release, {r.id for r in acc.releases})
    _check_ref(acc.needs, "role", lambda n: n.role, {p.id for p in acc.roles})
    _check_ref(
        acc.needs,
        "principle",
        lambda n: n.withdrawn.principle if n.withdrawn else None,
        {a.id for a in acc.principles},
    )
    _check_withdrawal_of(acc.needs)
    acc.releases, acc.needs = _plan(acc.releases, acc.needs)
    _check_source_roles(acc.needs, acc.principles, {p.id for p in acc.roles})
    _check_decisions(acc.decisions, {n.id for n in acc.needs}, {p.id for p in acc.principles})
    _check_principle_scopes(acc.principles, config.principle_scopes)
    _check_flow_steps(acc.needs, config.flow_steps)
    acc.needs = _symmetrize_contradicts(acc.needs)
    _check_glossary(acc.glossary)
    folder = read_issues(config.root, config.issue_globs)
    return Model(
        needs=tuple(acc.needs),
        goals=tuple(acc.goals),
        releases=tuple(acc.releases),
        roles=tuple(acc.roles),
        principles=tuple(acc.principles),
        decisions=tuple(acc.decisions),
        glossary=tuple(acc.glossary),
        notices=tuple(acc.notices),
        deprecations=tuple(dict.fromkeys(acc.deprecations)),
        issues=folder.issues,
        issues_skipped=folder.skipped,
    )


def _plan(releases: list[Release], needs: list[Need]) -> tuple[list[Release], list[Need]]:
    """Each release with its full ordered need list, and each need with its place in the plan.

    A release lists its needs. A need with the deprecated ``release:`` field and no place in a
    list goes after the listed ones, in file order.

    Raises:
        LoaderError: for an unknown need id, a need listed twice, or a need whose ``release:``
            names another release than the one that lists it.
    """
    by_id = {n.id: n for n in needs}
    listed: dict[str, str] = {}
    for rel in releases:
        for nid in rel.needs:
            if nid not in by_id:
                raise LoaderError(f"milestone {rel.id!r}: needs {nid!r} is not a known need id")
            if nid in listed:
                raise LoaderError(
                    f"need {nid!r} is listed twice under milestones: ({listed[nid]} and {rel.id})"
                )
            own = by_id[nid].release
            if own is not None and own != rel.id:
                raise LoaderError(
                    f"need {nid!r}: its release: is {own!r}, but milestone {rel.id!r} lists it"
                )
            listed[nid] = rel.id
    full = [
        replace(
            rel,
            needs=rel.needs
            + tuple(n.id for n in needs if n.release == rel.id and n.id not in listed),
        )
        for rel in releases
    ]
    order = [(rel.id, nid) for rel in full for nid in rel.needs]
    place = {nid: (rel_id, i) for i, (rel_id, nid) in enumerate(order)}
    planned = [
        replace(n, release=place[n.id][0], plan_position=place[n.id][1]) if n.id in place else n
        for n in needs
    ]
    return full, planned


def load_needs(config: Config) -> list[Need]:
    """Convenience: just the needs from :func:`load`."""
    return list(load(config).needs)


def _check_ref(
    needs: list[Need], role: str, pick: Callable[[Need], str | None], known: set[str]
) -> None:
    """Every ``need.<role>`` that is set must name a declared id of that kind."""
    for need in needs:
        ref = pick(need)
        if ref is not None and ref not in known:
            raise LoaderError(f"need {need.id!r}: {role} {ref!r} is not a known {role} id")


def _check_source_roles(needs: list[Need], principles: list[Principle], known: set[str]) -> None:
    """Every ``source.role`` that is set must name a declared role id (like ``need.role``, #52).

    Validated unconditionally, on a need's sources and a principle's alike: ``role`` is a new, opt-in
    field, so there is no migration reason to be lax. A dangling role on a source is a typo the
    author owns, surfaced at load, not a silent unknown that only shows as missing provenance later.
    """
    owners = [("need", n.id, n.sources) for n in needs] + [
        ("principle", a.id, a.sources) for a in principles
    ]
    for noun, oid, sources in owners:
        for i, s in enumerate(sources):
            if s.role is not None and s.role not in known:
                raise LoaderError(
                    f"{noun} {oid!r}: source[{i}] role {s.role!r} is not a known role id"
                )


def _check_children(needs: list[Need]) -> None:
    """Every id in a need's ``children`` must name a known need."""
    known = {n.id for n in needs}
    for need in needs:
        for c in need.children:
            if c.id not in known:
                raise LoaderError(f"need {need.id!r}: child {c.id!r} is not a known need id")


def _check_principle_scopes(principles: list[Principle], allowed: tuple[str, ...]) -> None:
    """Every principle's ``scope`` must be one declared in ``[principles].scopes`` (#88)."""
    allowed_set = set(allowed)
    for p in principles:
        if p.scope not in allowed_set:
            raise LoaderError(
                f"principle {p.id!r}: scope {p.scope!r} is not declared in "
                f"[principles].scopes ({', '.join(allowed)})"
            )


def _check_flow_steps(needs: list[Need], allowed: tuple[str, ...]) -> None:
    """Every flow edge's ``step`` must be one declared in ``[flows].steps`` (#90).

    Membership is integrity, not judgment. A mis-spelled step (``conlcude``) is a typo, the
    same severity as an undeclared principle scope, so it is a hard load error. Because the
    writer re-loads and reverts on ``LoaderError``, this also refuses to *write* a bad step.
    Skipped entirely when no vocabulary is declared: a bare step stays free text, as it was
    before this. Order and completeness are the lint's job, not the loader's.
    """
    if not allowed:
        return
    allowed_set = set(allowed)
    for need in needs:
        for c in need.children:
            if c.step is not None and c.step not in allowed_set:
                raise LoaderError(
                    f"need {need.id!r}: child {c.id!r} step {c.step!r} is not declared in "
                    f"[flows].steps ({', '.join(allowed)})"
                )


def _check_withdrawal_of(needs: list[Need]) -> None:
    """A withdrawal's ``of`` must name a known need (never itself); required when kind is duplicate.

    ``of`` is the need this one duplicates. A ``duplicate`` withdrawal that names no target is a
    reason string, not data the board can roll up, so it is refused at load (0.4).
    """
    known = {n.id for n in needs}
    for need in needs:
        w = need.withdrawn
        if w is None:
            continue
        if w.kind is WithdrawalKind.DUPLICATE and w.of is None:
            raise LoaderError(
                f"need {need.id!r}: a duplicate withdrawal must name 'of' (the original)"
            )
        if w.of is not None:
            if w.of == need.id:
                raise LoaderError(f"need {need.id!r}: withdrawn 'of' cannot be itself")
            if w.of not in known:
                raise LoaderError(
                    f"need {need.id!r}: withdrawn 'of' {w.of!r} is not a known need id"
                )


def _check_decisions(
    decisions: list[Decision], known_needs: set[str], known_principles: set[str]
) -> None:
    """Every ``needs`` / ``principles`` id on a decision must name a known need / principle.

    ``needs`` is non-empty on every non-draft (:func:`_decision`); here each id is checked to
    exist, the same hard-error treatment the other cross-references get. A superseded decision's
    ``withdrawn.principle`` is checked too, so a stale citation cannot hide on a retired record.
    """
    for d in decisions:
        for nid in d.needs:
            if nid not in known_needs:
                raise LoaderError(f"decision {d.id!r}: needs {nid!r} is not a known need id")
        for pid in d.principles:
            if pid not in known_principles:
                raise LoaderError(
                    f"decision {d.id!r}: principle {pid!r} is not a known principle id"
                )
        if d.withdrawn and d.withdrawn.principle and d.withdrawn.principle not in known_principles:
            raise LoaderError(
                f"decision {d.id!r}: withdrawn principle {d.withdrawn.principle!r} "
                "is not a known principle id"
            )
        for ref in d.awaits:
            nid, sep, direction = ref.partition("@")
            if nid not in known_needs:
                raise LoaderError(f"decision {d.id!r}: awaits {nid!r} is not a known need id")
            if sep and direction not in {a.value for a in Answer}:
                answers = "|".join(a.value for a in Answer)
                raise LoaderError(
                    f"decision {d.id!r}: awaits {ref!r} has unknown answer {direction!r} ({answers})"
                )
            if nid in d.needs:
                raise LoaderError(
                    f"decision {d.id!r}: {nid!r} is in both needs (serves) and awaits (waits on)"
                )


def _check_awaits(needs: list[Need]) -> None:
    """Every ``awaits`` entry of a need names another known need, or a named resource (PD-22)."""
    known = {n.id for n in needs}
    answers = "|".join(a.value for a in Answer)
    for need in needs:
        for ref in need.awaits:
            if ref.startswith(RESOURCE_PREFIX):
                if not ref.removeprefix(RESOURCE_PREFIX).strip():
                    raise LoaderError(f"need {need.id!r}: awaits {ref!r} names no resource")
                continue
            nid, sep, direction = ref.partition("@")
            if nid == need.id:
                raise LoaderError(f"need {need.id!r}: awaits itself")
            if nid not in known:
                raise LoaderError(
                    f"need {need.id!r}: awaits {nid!r} is not a known need id "
                    f"(a resource is written {RESOURCE_PREFIX}<name>)"
                )
            if sep and direction not in {a.value for a in Answer}:
                raise LoaderError(
                    f"need {need.id!r}: awaits {ref!r} has unknown answer {direction!r} ({answers})"
                )


def _check_contradicts(needs: list[Need]) -> None:
    """Every id in a need's ``contradicts`` must name a known need, and never the need itself."""
    known = {n.id for n in needs}
    for need in needs:
        for cid in need.contradicts:
            if cid == need.id:
                raise LoaderError(f"need {need.id!r}: contradicts itself")
            if cid not in known:
                raise LoaderError(f"need {need.id!r}: contradicts {cid!r} is not a known need id")


def _symmetrize_contradicts(needs: list[Need]) -> list[Need]:
    """Close the ``contradicts`` relation symmetrically: if A declares B, B contradicts A too.

    The file stays single-declaration: declare the edge once, so the comment-safe writer never has
    to touch two needs. The loaded model carries the full symmetric neighbour set on both
    needs, so every reader (show, lint, the JSON payload) sees the one relation. Run after
    :func:`_check_contradicts`, so every target id is known.
    """
    edges: dict[str, set[str]] = {n.id: set(n.contradicts) for n in needs}
    for n in needs:
        for t in n.contradicts:
            edges[t].add(n.id)
    return [
        replace(n, contradicts=tuple(sorted(edges[n.id])))
        if edges[n.id] != set(n.contradicts)
        else n
        for n in needs
    ]


def _check_variants(needs: list[Need]) -> None:
    """Every ``variant_of`` must point at a known baseline need (one that is not itself a variant)."""
    by_id = {n.id: n for n in needs}
    for need in needs:
        if need.variant_of is None:
            continue
        base = by_id.get(need.variant_of)
        if base is None:
            raise LoaderError(
                f"need {need.id!r}: variant_of {need.variant_of!r} is not a known need id"
            )
        if base.is_variant:
            raise LoaderError(
                f"need {need.id!r}: variant_of {need.variant_of!r} is itself a variant "
                "(variants cannot chain)"
            )
