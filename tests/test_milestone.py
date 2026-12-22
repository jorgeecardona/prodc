"""``milestone`` is the main word, ``release`` the older name that still works (PD-24)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from prodc.cli import main

_TOML = """
[prodc]
needs = ["needs/*.yaml"]
[proofs.acc]
kind = "accept"
"""

_NEEDS = """
needs:
  - id: A-1
    text: delivered
    proofs: ["acc:signed"]
  - id: B-1
    text: not delivered
"""

_PLAN = "milestones:\n- {id: M-1, text: t, needs: [A-1]}\n- {id: M-2, text: u, needs: [B-1]}\n"


def _board(tmp_path: Path, plan: str) -> str:
    (tmp_path / "needs").mkdir()
    (tmp_path / "prodc.toml").write_text(_TOML, encoding="utf-8")
    (tmp_path / "needs" / "a.yaml").write_text(_NEEDS, encoding="utf-8")
    (tmp_path / "needs" / "plan.yaml").write_text(plan, encoding="utf-8")
    return str(tmp_path / "prodc.toml")


def _run(capsys: pytest.CaptureFixture[str], config: str, *args: str) -> tuple[int, Any]:
    code = main([*args, "--config", config, "--json"])
    return code, json.loads(capsys.readouterr().out)


def test_the_gate_reads_a_milestone(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = _board(tmp_path, _PLAN)
    code, report = _run(capsys, config, "gate", "M-1")
    assert (code, report["milestone"], report["passed"]) == (0, "M-1", True)
    code, report = _run(capsys, config, "gate", "M-2")
    assert (code, [b["milestone"] for b in report["blockers"]]) == (1, ["M-2"])


def test_status_and_plan_json_carry_both_keys(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _board(tmp_path, _PLAN)
    _, status = _run(capsys, config, "status")
    assert status["milestones"] == status["releases"]
    assert [m["id"] for m in status["milestones"]] == ["M-1", "M-2"]
    assert {n["id"]: (n["milestone"], n["release"]) for n in status["needs"]} == {
        "A-1": ("M-1", "M-1"),
        "B-1": ("M-2", "M-2"),
    }
    _, plan = _run(capsys, config, "plan")
    assert plan["current_milestone"] == plan["current_release"] == {"id": "M-2", "text": "u"}
    assert {r["id"]: (r["milestone"], r["release"]) for r in plan["plan"]} == {
        "A-1": ("M-1", "M-1"),
        "B-1": ("M-2", "M-2"),
    }


def test_a_file_with_both_keys_is_a_load_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _board(tmp_path, _PLAN + "releases:\n- {id: R-1, text: v}\n")
    assert main(["status", "--config", config]) == 2
    assert "both 'milestones:' and 'releases:'" in capsys.readouterr().err


def test_the_release_key_still_loads(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = _board(tmp_path, _PLAN.replace("milestones:", "releases:"))
    code, report = _run(capsys, config, "gate", "M-1")
    assert (code, report["release"]) == (0, "M-1")


def test_columns_take_both_words(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = _board(tmp_path, _PLAN)
    main(["status", "--columns", "id,release,milestone", "--config", config])
    out = capsys.readouterr().out
    assert any(line.split() == ["A-1", "M-1", "M-1"] for line in out.splitlines())


@pytest.mark.parametrize(
    ("command", "says"),
    [
        (["gate"], "milestone id from milestones: (releases: is the older name, still works)"),
        (["--help"], "milestone (older name: release)"),
        (["issue", "--help"], "current milestone (older name: release)"),
    ],
)
def test_help_says_milestone_first(
    command: list[str],
    says: str,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("COLUMNS", "200")  # argparse wraps to the terminal width
    with pytest.raises(SystemExit):
        main(command if "--help" in command else [*command, "--help"])
    assert says in " ".join(capsys.readouterr().out.split())


def test_show_prints_milestone(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = _board(tmp_path, _PLAN.replace("milestones:", "releases:"))
    main(["show", "A-1", "--config", config])
    out = capsys.readouterr().out
    assert "  milestone: M-1" in out
    assert "release:" not in out
