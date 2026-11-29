"""An active decision clears the lint warning on a need with no evidence, only if active (#86)."""

from __future__ import annotations

from pathlib import Path

import pytest

from prodc.cli import main

_NEED = "needs:\n  - id: L-1\n    text: t\n"


def _lint(tmp_path: Path, decisions: str) -> int:
    (tmp_path / "needs.yaml").write_text(_NEED + decisions, encoding="utf-8")
    cfg = tmp_path / "prodc.toml"
    cfg.write_text('[prodc]\nneeds = ["needs.yaml"]\n', encoding="utf-8")
    return main(["lint", "--config", str(cfg)])


_DECISION = "decisions:\n  - id: D-1\n    text: d\n    needs: [L-1]\n"


def test_an_active_decision_clears_the_warning(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert _lint(tmp_path, _DECISION) == 0
    assert "no external evidence" not in capsys.readouterr().out


@pytest.mark.parametrize(
    "extra",
    ["", "    draft: true\n", "    withdrawn: {reason: r, date: 2026-01-01}\n"],
    ids=["none", "draft", "withdrawn"],
)
def test_other_decisions_do_not_ground_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], extra: str
) -> None:
    decisions = _DECISION + extra if extra else ""
    assert _lint(tmp_path, decisions) == 0  # a warning, not an error
    assert "record the decision" in capsys.readouterr().out
