"""PD-16: an idea with no need yet is recorded as a draft decision with empty ``needs``. It is
kept, and it counts neither as a need nor as a committed decision."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from prodc.cli import main
from prodc.config import Config
from prodc.loader import LoaderError, load
from prodc.model import Decision

_TOML = """
[prodc]
needs = ["needs/*.yaml"]

[lint]
draft_max_age_days = 30
"""

_NEEDS = """needs:
  - id: N-1
    text: a recording is stored on disk
"""

_OLD_IDEA = """
decisions:
  - id: D-9
    text: voice notes on a need
    needs: []
    draft: true
    draft_added: '2020-01-01'
"""


def _project(tmp_path: Path, extra: str = "") -> Path:
    (tmp_path / "needs").mkdir(exist_ok=True)
    (tmp_path / "prodc.toml").write_text(_TOML, encoding="utf-8")
    (tmp_path / "needs" / "a.yaml").write_text(_NEEDS + extra, encoding="utf-8")
    return tmp_path / "prodc.toml"


def _run(cfg: Path, *argv: str) -> int:
    return main([*argv, "--config", str(cfg)])


def _decision(cfg: Path, decision_id: str) -> Decision:
    return next(d for d in load(Config.load(cfg)).decisions if d.id == decision_id)


def _add_idea(cfg: Path, *flags: str) -> int:
    return _run(
        cfg, "add", "decision", "D-1", "--text", "voice notes", "--file", "needs/a.yaml", *flags
    )


def test_loader_accepts_draft_with_no_need(tmp_path: Path) -> None:
    idea = _decision(_project(tmp_path, _OLD_IDEA), "D-9")
    assert idea.needs == ()
    assert idea.is_idea
    assert idea.draft_added == "2020-01-01"


def test_loader_refuses_committed_decision_with_no_need(tmp_path: Path) -> None:
    cfg = _project(tmp_path, _OLD_IDEA.replace("draft: true", "draft: false"))
    with pytest.raises(LoaderError, match="at least one need"):
        load(Config.load(cfg))


def test_add_draft_without_needs(tmp_path: Path) -> None:
    cfg = _project(tmp_path)
    assert _add_idea(cfg, "--draft") == 0
    idea = _decision(cfg, "D-1")
    assert idea.is_idea
    assert idea.draft_added == date.today().isoformat()


def test_add_without_needs_and_without_draft_is_refused(tmp_path: Path) -> None:
    assert _add_idea(_project(tmp_path)) == 2


def test_idea_is_promoted_once_it_serves_a_need(tmp_path: Path) -> None:
    cfg = _project(tmp_path)
    _add_idea(cfg, "--draft")
    assert _run(cfg, "set", "D-1", "draft=false") == 2
    assert _decision(cfg, "D-1").is_idea
    assert _run(cfg, "set", "D-1", "needs+=N-1") == 0
    assert _run(cfg, "set", "D-1", "draft=false") == 0
    decision = _decision(cfg, "D-1")
    assert (decision.needs, decision.draft) == (("N-1",), False)
    # A committed decision cannot lose its last need.
    assert _run(cfg, "set", "D-1", "needs-=N-1") == 2


def test_needs_can_be_removed_from_a_draft(tmp_path: Path) -> None:
    cfg = _project(tmp_path)
    _add_idea(cfg, "--draft", "--needs", "N-1")
    assert _run(cfg, "set", "D-1", "needs-=N-1") == 0
    assert _decision(cfg, "D-1").is_idea


def test_set_draft_still_edits_a_need(tmp_path: Path) -> None:
    cfg = _project(tmp_path)
    assert _run(cfg, "set", "N-1", "draft=true") == 0
    assert load(Config.load(cfg)).needs[0].draft


def test_lint_flags_an_old_idea_as_old_not_orphan(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _run(_project(tmp_path, _OLD_IDEA), "lint")
    captured = capsys.readouterr()
    lines = [x for x in (captured.out + captured.err).splitlines() if "D-9" in x]
    assert any("draft staged" in x for x in lines)
    assert not any("withdrawn/non-product" in x for x in lines)


def test_status_lists_ideas_apart(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cfg = _project(tmp_path, _OLD_IDEA)
    _run(cfg, "status")
    out = capsys.readouterr().out
    assert "ideas (no need yet):" in out
    assert "voice notes on a need" in out
    assert "\ndecisions (" not in out

    _run(cfg, "status", "--json")
    payload = json.loads(capsys.readouterr().out)
    assert [d["id"] for d in payload["ideas"]] == ["D-9"]
    assert payload["decisions"] == []
    assert [n["id"] for n in payload["needs"]] == ["N-1"]


def test_show_idea_serves_nothing(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _run(_project(tmp_path, _OLD_IDEA), "show", "D-9") == 0
    assert "serves: (no need yet)" in capsys.readouterr().out
