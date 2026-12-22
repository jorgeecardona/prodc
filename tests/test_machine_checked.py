"""A passing machine-checked proof is a need's evidence (PD-23)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from prodc.cli import main
from prodc.config import Config, ConfigError
from prodc.loader import load

_TOML = """
[prodc]
files = ["needs.yaml"]

[proofs.lean]
kind = "external"
results = "lean-results.json"
machine_checked = true

[proofs.plain]
kind = "external"
results = "lean-results.json"

[proofs.t]
kind = "pytest"
results = "junit.xml"
machine_checked = true
"""


def _board(tmp_path: Path, proof: str, results: dict[str, bool] | None, source: str = "") -> Path:
    (tmp_path / "prodc.toml").write_text(_TOML)
    (tmp_path / "needs.yaml").write_text(
        f"needs:\n  - id: N-1\n    text: Theorem one is proved.\n{source}    proofs: [{proof!r}]\n"
    )
    (tmp_path / "test_a.py").write_text("def test_a() -> None: ...\n")
    if results is not None:
        (tmp_path / "lean-results.json").write_text(json.dumps(results))
    return tmp_path / "prodc.toml"


def test_passing_machine_checked_proof_is_evidence(tmp_path: Path) -> None:
    need = load(Config.load(_board(tmp_path, "lean:m1", {"m1": True}))).needs[0]
    assert not need.is_opinion
    assert need.warrant == "machine-checked"
    assert need.machine_checked == ("lean:m1",)


@pytest.mark.parametrize(
    ("proof", "results"),
    [
        ("lean:m1", {"m1": False}),  # failing
        ("lean:m1", {"other": True}),  # pending: the results file no longer lists it
        ("lean:m1", None),  # no results file
        ("t:test_a.py::test_a", None),  # declared: the test exists, no report
        ("plain:m1", {"m1": True}),  # a pass from an adapter that is not marked
    ],
)
def test_no_other_proof_is_evidence(
    tmp_path: Path, proof: str, results: dict[str, bool] | None
) -> None:
    need = load(Config.load(_board(tmp_path, proof, results))).needs[0]
    assert need.is_opinion
    assert need.warrant == "opinion"


def test_unreadable_results_file_is_not_evidence(tmp_path: Path) -> None:
    config = _board(tmp_path, "lean:m1", None)
    (tmp_path / "lean-results.json").write_text("")
    assert load(Config.load(config)).needs[0].is_opinion


def test_a_persons_words_outrank_the_machine_check(tmp_path: Path) -> None:
    source = "    sources: [{kind: secondary, locator: paper.pdf}]\n"
    need = load(Config.load(_board(tmp_path, "lean:m1", {"m1": True}, source))).needs[0]
    assert need.warrant == "secondary"


def test_lint_status_and_show_name_the_machine_check(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _board(tmp_path, "lean:m1", {"m1": True})
    at = ["-C", str(tmp_path)]
    assert main([*at, "lint"]) == 0
    assert "no external evidence" not in capsys.readouterr().out
    assert main([*at, "status"]) == 0
    out = capsys.readouterr().out
    assert "machine-checked" in out and "opinion" not in out.split("provenance")[0]
    assert main([*at, "show", "N-1"]) == 0
    assert "a machine check, not a person's words" in capsys.readouterr().out


@pytest.mark.parametrize(
    "table",
    [
        'kind = "accept"\nmachine_checked = true',
        'kind = "pytest"\nmachine_checked = true',
        'kind = "external"\nresults = "r.json"\nmachine_checked = "yes"',
    ],
)
def test_the_mark_is_refused_where_it_cannot_mean_a_check(tmp_path: Path, table: str) -> None:
    (tmp_path / "prodc.toml").write_text(f'[prodc]\nfiles = ["n.yaml"]\n[proofs.x]\n{table}\n')
    with pytest.raises(ConfigError, match="machine_checked"):
        Config.load(tmp_path / "prodc.toml")
