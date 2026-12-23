"""Load ``prodc.toml``: where the needs live and how each proof adapter resolves."""

from __future__ import annotations

import difflib
import re
import tomllib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import cast

from .adapters import (
    PYTEST_PATHS,
    VITEST_PATHS,
    AcceptAdapter,
    Adapter,
    CitationAdapter,
    CommandProof,
    CommandSource,
    EvalGateAdapter,
    External,
    FilesAdapter,
    FrontmatterAdapter,
    GherkinAdapter,
    OutcomeAdapter,
    PlaywrightAdapter,
    PytestAdapter,
    SourceAdapter,
    StorybookAdapter,
    ViewsAdapter,
    VitestAdapter,
)
from .catalog import PACKS as CATALOG_PACKS


class ConfigError(Exception):
    pass


def _as_dict(value: object, where: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ConfigError(f"{where}: expected a table")
    return cast("dict[str, object]", value)


def _as_str_list(value: object, where: str) -> list[str]:
    if not isinstance(value, list):
        raise ConfigError(f"{where}: expected a list of strings")
    items = cast("list[object]", value)
    if not all(isinstance(x, str) for x in items):
        raise ConfigError(f"{where}: expected a list of strings")
    return [x for x in items if isinstance(x, str)]


def _hook_command(tbl: dict[str, object], where: str) -> tuple[list[str], float]:
    """Parse a command hook's ``command = [...]`` and optional ``timeout`` (#70)."""
    command = _as_str_list(tbl.get("command", []), f"{where}.command")
    if not command:
        raise ConfigError(f"{where}: command must be a non-empty list of strings")
    timeout = tbl.get("timeout", 10.0)
    if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
        raise ConfigError(f"{where}.timeout must be a positive number of seconds")
    return command, float(timeout)


@dataclass(frozen=True)
class _Spec:
    """One ``[proofs.<name>]`` or ``[sources.<name>]`` table, ready for a builder."""

    name: str
    tbl: dict[str, object]
    root: Path  # the repo the adapter reads (the sibling repo for a proof with ``repo``)
    results: str | None  # the table's ``results`` file, when it is a string


def _sub_root(spec: _Spec) -> Path:
    """The directory a proof table's paths resolve against: its ``root``, else the repo (#124).

    Every path-reading adapter uses this, so ``root`` means the same in every ``[proofs.X]``.
    """
    sub = spec.tbl.get("root", ".")
    return spec.root / (sub if isinstance(sub, str) else ".")


def _need_results(spec: _Spec, kind: str) -> str:
    if not spec.results:
        raise ConfigError(f"[proofs.{spec.name}]: {kind} needs results = <json file>")
    return spec.results


def _str_field(spec: _Spec, key: str, default: str) -> str:
    val = spec.tbl.get(key, default)
    return val if isinstance(val, str) else default


def _gherkin(c: _Spec) -> Adapter:
    where = f"[proofs.{c.name}]"
    return GherkinAdapter(
        root=_sub_root(c),
        paths=_as_str_list(c.tbl.get("paths", []), f"{where}.paths"),
        delivered_tags=_as_str_list(c.tbl.get("delivered", []), f"{where}.delivered"),
        pending_tags=_as_str_list(c.tbl.get("pending", []), f"{where}.pending"),
        results=c.results,
    )


def _pytest(c: _Spec) -> Adapter:
    paths = _as_str_list(c.tbl.get("paths", list(PYTEST_PATHS)), f"[proofs.{c.name}].paths")
    return PytestAdapter(root=_sub_root(c), results=c.results, paths=paths)


def _vitest(c: _Spec) -> Adapter:
    paths = _as_str_list(c.tbl.get("paths", list(VITEST_PATHS)), f"[proofs.{c.name}].paths")
    return VitestAdapter(root=_sub_root(c), results=c.results, paths=paths)


def _playwright(c: _Spec) -> Adapter:
    where = f"[proofs.{c.name}]"
    paths = _as_str_list(
        c.tbl.get("paths", ["**/*.visual.tsx", "**/*.spec.ts", "**/*.spec.tsx"]), f"{where}.paths"
    )
    return PlaywrightAdapter(root=_sub_root(c), results=c.results, paths=paths)


def _command_proof(c: _Spec) -> Adapter:
    command, timeout = _hook_command(c.tbl, f"[proofs.{c.name}]")
    return CommandProof(root=c.root, command=command, timeout=timeout)


# kind -> builder. The key order is the order the unknown-kind error lists, so the message
# cannot drift from the supported set (#83). `External` wrapping is applied once, by the loader.
_PROOF_BUILDERS: dict[str, Callable[[_Spec], Adapter]] = {
    "gherkin": _gherkin,
    "pytest": _pytest,
    "vitest": _vitest,
    "playwright": _playwright,
    "files": lambda c: FilesAdapter(root=_sub_root(c)),
    "accept": lambda c: AcceptAdapter(),
    "citation": lambda c: CitationAdapter(),
    "external": lambda c: OutcomeAdapter(root=_sub_root(c), results=_need_results(c, "external")),
    "evalgate": lambda c: EvalGateAdapter(root=_sub_root(c), results=_need_results(c, "evalgate")),
    "command": _command_proof,
    "storybook": lambda c: StorybookAdapter(
        root=_sub_root(c),
        index=_str_field(c, "index", "storybook-static/index.json"),
        url=_str_field(c, "url", "") or None,
    ),
    "views": lambda c: ViewsAdapter(
        root=_sub_root(c), files=_as_str_list(c.tbl.get("files", []), f"[proofs.{c.name}].files")
    ),
}


def _command_source(c: _Spec) -> SourceAdapter:
    command, timeout = _hook_command(c.tbl, f"[sources.{c.name}]")
    return CommandSource(root=c.root, command=command, timeout=timeout)


_SOURCE_BUILDERS: dict[str, Callable[[_Spec], SourceAdapter]] = {
    "frontmatter": lambda c: FrontmatterAdapter(
        root=c.root, paths=_as_str_list(c.tbl.get("paths", []), f"[sources.{c.name}].paths")
    ),
    "command": _command_source,
}


_PROOF_KEYS = frozenset(
    [
        "kind",
        "root",
        "repo",
        "results",
        "paths",
        "delivered",
        "pending",
        "catalog",
        "schema",
        "files",
        "command",
        "timeout",
        "index",
        "url",
        "machine_checked",
    ]
)
_SOURCE_KEYS = frozenset(["kind", "paths", "command", "timeout"])
_TABLE_KEYS: dict[str, frozenset[str]] = {
    "prodc": frozenset({"files", "needs", "issues", "name"}),
    "lint": frozenset(
        {
            "duplicate_threshold",
            "stale_after_days",
            "draft_max_age_days",
            "unjustified_views",
            "unjustified_stories",
            "link_without_why",
            "ai_attestation",
            "missing_catalog_principles",
        }
    ),
    "add": frozenset({"default_draft"}),
    "principles": frozenset({"scopes", "packs"}),
    "visual": frozenset({"judges"}),
}
_TOP_KEYS = frozenset(_TABLE_KEYS) | {"proofs", "sources"}


def _unknown_in(tbl: dict[str, object], known: frozenset[str], where: str) -> list[str]:
    """A notice for each key of ``tbl`` not in ``known``, with a hint when one is close."""
    out: list[str] = []
    for key in tbl:
        if key not in known:
            close = difflib.get_close_matches(key, sorted(known), n=1, cutoff=0.8)
            hint = f" (did you mean '{close[0]}'?)" if close else ""
            out.append(f"prodc.toml: {where}: unknown key '{key}' is ignored{hint}")
    return out


def _unknown_packs(packs: tuple[str, ...]) -> tuple[str, ...]:
    """The notices for ``[principles].packs`` names no catalog pack has, so a typo is not silent."""
    known = ", ".join(sorted(CATALOG_PACKS))
    return tuple(
        f"[principles].packs: unknown pack {name!r}; known packs: {known}"
        for name in packs
        if name not in CATALOG_PACKS
    )


#: The kinds that read a results file, so their pass can be a machine check (PD-23).
_RESULTS_KINDS = ("gherkin", "pytest", "vitest", "playwright", "external", "evalgate")


def _is_machine_checked(name: str, tbl: dict[str, object]) -> bool:
    """The ``machine_checked`` mark of one proof table; refused where no results file is read."""
    mark = tbl.get("machine_checked", False)
    where = f"[proofs.{name}].machine_checked"
    if not isinstance(mark, bool):
        raise ConfigError(f"{where} must be true or false")
    if mark and (tbl.get("kind") not in _RESULTS_KINDS or not isinstance(tbl.get("results"), str)):
        raise ConfigError(
            f"{where} needs a results file and a kind that reads one ({'|'.join(_RESULTS_KINDS)})"
        )
    return mark


_REMOVED_PROOF_KINDS: dict[str, str] = {
    "coverage": "use a test that checks the catalog (pytest, vitest)",
    "field": "use a test that checks the schema (pytest, vitest)",
    "prototype": "use accept:<who>@<date> after a person tried it",
}


def _line_of(lines: list[str], table: str, key: str | None = None) -> int:
    """The 1-based line of ``[table]``, or of ``key`` inside it; 1 when neither is spelled so."""
    header = re.compile(rf"^\s*\[\[?\s*{re.escape(table)}(\.[^\]]*)?\s*\]")
    inside = False
    for number, line in enumerate(lines, 1):
        if header.match(line):
            if key is None:
                return number
            inside = True
        elif line.lstrip().startswith("["):
            inside = False
        elif inside and key is not None and re.match(rf"^\s*{re.escape(key)}\s*=", line):
            return number
    return 1


def _refuse_removed(path: Path, raw: dict[str, object]) -> None:
    """Refuse a ``prodc.toml`` that sets something 0.12 removed, naming every line to delete.

    Raises:
        ConfigError: one line per removed key, table or kind, with file and line.
    """
    lines = path.read_text(encoding="utf-8").splitlines()
    found: list[tuple[int, str, str]] = []
    if "profile" in _as_dict(raw.get("prodc", {}), "[prodc]"):
        found.append(
            (
                _line_of(lines, "prodc", "profile"),
                "[prodc].profile",
                "delete this line (a research board needs no profile)",
            )
        )
    for table, removed in (("proofs", _REMOVED_PROOF_KINDS), ("sources", {"gitlab": ""})):
        for name, body in _as_dict(raw.get(table, {}), f"[{table}]").items():
            kind = cast("dict[str, object]", body).get("kind") if isinstance(body, dict) else None
            if isinstance(kind, str) and kind in removed:
                instead = removed[kind] or "cite the ticket URL as a secondary source locator"
                found.append(
                    (
                        _line_of(lines, f"{table}.{name}"),
                        f'[{table}.{name}] kind = "{kind}"',
                        f"delete this table ({instead})",
                    )
                )
    for table, todo in (
        ("importance", "delete this table (put the order of work in milestones: needs:)"),
        ("flows", "delete this table (flows are removed)"),
        ("callbacks", "delete this table (run your own script on `prodc status --json`)"),
    ):
        if table in raw:
            found.append((_line_of(lines, table), f"[{table}]", todo))
    if "importance_revisit_days" in _as_dict(raw.get("lint", {}), "[lint]"):
        found.append(
            (
                _line_of(lines, "lint", "importance_revisit_days"),
                "[lint].importance_revisit_days",
                "delete this line",
            )
        )
    if found:
        raise ConfigError(
            "\n".join(
                f"{path}:{line}: {thing} was removed in 0.12; {todo}"
                for line, thing, todo in sorted(found)
            )
        )


def _unknown_toml_keys(raw: dict[str, object]) -> tuple[str, ...]:
    """The notices for keys prodc does not read, so a dead setting is not silently ignored.

    Notices, not a :class:`ConfigError`: a load failure would block the writes that fix a board
    (#96). Only called on a config that already parsed, so every table has the right type.
    """
    out = _unknown_in(raw, _TOP_KEYS, "top level")
    for name, known in _TABLE_KEYS.items():
        out += _unknown_in(_as_dict(raw.get(name, {}), f"[{name}]"), known, f"[{name}]")
    for table, known in (("proofs", _PROOF_KEYS), ("sources", _SOURCE_KEYS)):
        for name, body in _as_dict(raw.get(table, {}), f"[{table}]").items():
            where = f"[{table}.{name}]"
            out += _unknown_in(_as_dict(body, where), known, where)
    return tuple(out)


@dataclass
class Config:
    root: Path
    # [prodc].files (+ the older alias [prodc].needs): the prodc files. Every matched file may
    # carry any noun list (needs:, goals:, roles:, principles:, decisions:, …). (#95)
    file_globs: list[str]
    issue_globs: list[str] = field(default_factory=list[str])  # [prodc].issues: issue files (#36)
    adapters: dict[str, Adapter] = field(default_factory=dict[str, Adapter])
    machine_checked: frozenset[str] = frozenset()  # proof adapters marked machine_checked (PD-23)
    source_adapters: dict[str, SourceAdapter] = field(default_factory=dict[str, SourceAdapter])
    duplicate_threshold: float = 0.8  # [lint].duplicate_threshold: dupe score to flag (#55)
    stale_after_days: int | None = None  # [lint].stale_after_days: flag older evidence (#58)
    draft_max_age_days: int | None = None  # [lint].draft_max_age_days: flag stale drafts (#60)
    unjustified_views: str | None = None  # [lint].unjustified_views: "warn" | "error" (#108)
    unjustified_stories: str | None = None  # [lint].unjustified_stories: "warn" | "error"
    link_without_why: str | None = None  # [lint].link_without_why: "warn" | "error" (#104)
    ai_attestation: str = "warns"  # [lint].ai_attestation: "counts" | "warns" (#87)
    default_draft: bool = False  # [add].default_draft: ``add`` stages as draft by default (#60)
    principle_scopes: tuple[str, ...] = ("product",)  # [principles].scopes: allowed scopes (#88)
    principle_packs: tuple[str, ...] = ()  # [principles].packs: catalog packs to lint against
    missing_catalog_principles: str = "warn"  # [lint].missing_catalog_principles: warn|error|off
    visual_judges: tuple[str, ...] = ()  # [visual].judges: whose look verdicts count (PD-17)
    notices: tuple[str, ...] = ()  # unknown prodc.toml keys: printed on reads, fail lint
    name: str = ""  # [prodc].name: the board's name; "" means the directory's name (#125)

    @property
    def board_name(self) -> str:
        """The name status, portfolio and reports show: ``[prodc].name``, else the directory (#125)."""
        return self.name or self.root.name

    def prodc_files(self) -> list[Path]:
        """Every file matched by the configured globs, each once, in glob-then-name order.

        A path matched by two globs (say ``files`` and ``needs`` overlap) is read once, so
        its ids are not reported as duplicates of themselves.
        """
        seen: set[Path] = set()
        out: list[Path] = []
        for pattern in self.file_globs:
            for path in sorted(self.root.glob(pattern)):
                if path not in seen:
                    seen.add(path)
                    out.append(path)
        return out

    @classmethod
    def load(cls, path: Path) -> Config:
        root = path.resolve().parent  # resolve so root.name is the dir, not "" for a bare file
        raw = _as_dict(tomllib.loads(path.read_text(encoding="utf-8")), "prodc.toml")

        _refuse_removed(path, raw)
        prodc_tbl = _as_dict(raw.get("prodc", {}), "[prodc]")
        # `files` is the neutral name (#95); `needs` stays as an alias and the two are merged, so
        # an existing config keeps working and a repo can split decisions/roles into their own
        # folder without listing them under a key that says "needs".
        files = _as_str_list(prodc_tbl.get("files", []), "[prodc].files")
        needs = _as_str_list(prodc_tbl.get("needs", []), "[prodc].needs")
        file_globs = files + [g for g in needs if g not in files]
        if not file_globs:
            raise ConfigError("[prodc].files must list at least one glob")
        issue_globs = _as_str_list(prodc_tbl.get("issues", []), "[prodc].issues")
        board_name = prodc_tbl.get("name", "")
        if not isinstance(board_name, str):
            raise ConfigError("[prodc].name must be a string")

        adapters: dict[str, Adapter] = {}
        proofs = _as_dict(raw.get("proofs", {}), "[proofs]")
        machine_checked: set[str] = set()
        for name, body in proofs.items():
            tbl = _as_dict(body, f"[proofs.{name}]")
            kind = tbl.get("kind")
            builder = _PROOF_BUILDERS.get(kind) if isinstance(kind, str) else None
            if builder is None:
                raise ConfigError(
                    f"[proofs.{name}]: unknown kind {kind!r} ({'|'.join(_PROOF_BUILDERS)})"
                )
            # `repo` points the adapter at a sibling repo checked out beside this one;
            # its paths then resolve under that repo and reads are wrapped by External.
            repo_field = tbl.get("repo")
            proof_root = root / repo_field if isinstance(repo_field, str) else root
            results = tbl.get("results")
            if _is_machine_checked(name, tbl):
                machine_checked.add(name)
            inner = builder(
                _Spec(name, tbl, proof_root, results if isinstance(results, str) else None)
            )
            adapters[name] = (
                External(inner, root / repo_field) if isinstance(repo_field, str) else inner
            )

        source_adapters: dict[str, SourceAdapter] = {}
        sources = _as_dict(raw.get("sources", {}), "[sources]")
        for name, body in sources.items():
            tbl = _as_dict(body, f"[sources.{name}]")
            kind = tbl.get("kind")
            source_builder = _SOURCE_BUILDERS.get(kind) if isinstance(kind, str) else None
            if source_builder is None:
                raise ConfigError(
                    f"[sources.{name}]: unknown kind {kind!r} ({'|'.join(_SOURCE_BUILDERS)})"
                )
            source_adapters[name] = source_builder(_Spec(name, tbl, root, None))

        lint_tbl = _as_dict(raw.get("lint", {}), "[lint]")
        dup = lint_tbl.get("duplicate_threshold", 0.8)
        if not isinstance(dup, (int, float)) or isinstance(dup, bool) or not 0 < dup <= 1:
            raise ConfigError("[lint].duplicate_threshold must be a number in (0, 1]")
        stale = lint_tbl.get("stale_after_days")
        if stale is not None and (
            not isinstance(stale, int) or isinstance(stale, bool) or stale < 1
        ):
            raise ConfigError("[lint].stale_after_days must be a positive integer")
        draft_max_age = lint_tbl.get("draft_max_age_days")
        if draft_max_age is not None and (
            not isinstance(draft_max_age, int)
            or isinstance(draft_max_age, bool)
            or draft_max_age < 1
        ):
            raise ConfigError("[lint].draft_max_age_days must be a positive integer")

        lint_levels: dict[str, str | None] = {}
        for key in ("unjustified_views", "unjustified_stories", "link_without_why"):
            level = lint_tbl.get(key)
            if level is not None and level not in ("warn", "error"):
                raise ConfigError(f'[lint].{key} must be "warn" or "error"')
            lint_levels[key] = level

        ai_attestation = lint_tbl.get("ai_attestation", "warns")
        if ai_attestation not in ("counts", "warns"):
            raise ConfigError('[lint].ai_attestation must be "counts" or "warns"')

        add_tbl = _as_dict(raw.get("add", {}), "[add]")
        default_draft = add_tbl.get("default_draft", False)
        if not isinstance(default_draft, bool):
            raise ConfigError("[add].default_draft must be true or false")

        principles_tbl = _as_dict(raw.get("principles", {}), "[principles]")
        if "scopes" in principles_tbl:
            scopes = _as_str_list(principles_tbl["scopes"], "[principles].scopes")
            if not scopes:
                raise ConfigError("[principles].scopes must list at least one scope")
            principle_scopes = tuple(scopes)
        else:
            principle_scopes = ("product",)
        if "packs" in principles_tbl:
            packs_raw = _as_str_list(principles_tbl["packs"], "[principles].packs")
            principle_packs = tuple(packs_raw)
        else:
            principle_packs = ()

        missing_catalog_level = lint_tbl.get("missing_catalog_principles", "warn")
        if missing_catalog_level not in ("warn", "error", "off"):
            raise ConfigError('[lint].missing_catalog_principles must be "warn", "error", or "off"')

        visual_tbl = _as_dict(raw.get("visual", {}), "[visual]")
        judges = _as_str_list(visual_tbl.get("judges", []), "[visual].judges")

        return cls(
            root=root,
            file_globs=file_globs,
            issue_globs=issue_globs,
            adapters=adapters,
            machine_checked=frozenset(machine_checked),
            source_adapters=source_adapters,
            duplicate_threshold=float(dup),
            stale_after_days=stale,
            draft_max_age_days=draft_max_age,
            unjustified_views=lint_levels["unjustified_views"],
            unjustified_stories=lint_levels["unjustified_stories"],
            link_without_why=lint_levels["link_without_why"],
            ai_attestation=ai_attestation,
            default_draft=default_draft,
            principle_scopes=principle_scopes,
            principle_packs=principle_packs,
            missing_catalog_principles=missing_catalog_level,
            visual_judges=tuple(judges),
            notices=_unknown_toml_keys(raw) + _unknown_packs(principle_packs),
            name=board_name.strip(),
        )
