"""PD-22: a research board is read as answered, open and blocked, not as coverage."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from prodc.cli.app import main
from prodc.config import Config
from prodc.loader import LoaderError, load

_NEED = """  - id: {id}
    text: Does method {id} work?
"""


def _board(root: Path, name: str, needs: str) -> str:
    repo = root / name
    (repo / "product").mkdir(parents=True)
    (repo / "prodc.toml").write_text(
        f'[prodc]\nname = "{name}"\nfiles = ["product/needs.yaml"]\n'
        '[proofs.citation]\nkind = "citation"\n',
        encoding="utf-8",
    )
    (repo / "product" / "needs.yaml").write_text(f"needs:\n{needs}", encoding="utf-8")
    return str(repo / "prodc.toml")


def _answered(need_id: str, answer: str) -> str:
    proof = f"    proofs: ['citation:paper@a@2026']\n    answer: {answer}\n"
    return _NEED.format(id=need_id) + proof


def _run(capsys: pytest.CaptureFixture[str], *argv: str) -> str:
    main(list(argv))
    return capsys.readouterr().out


def _lab(root: Path, extra: str = "") -> str:
    answered = _answered("A-1", "yes") + _answered("A-2", "yes") + _answered("A-3", "no")
    opened = "".join(_NEED.format(id=f"Q-{i}") for i in range(9))
    return _board(root, "lab", answered + opened + extra)


def test_portfolio_prints_answered_and_open_not_a_percentage(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = _run(capsys, "portfolio", _lab(tmp_path))
    assert "3 answered (2 yes, 1 no) · 9 open · 0 blocked" in out
    assert "%" not in out


def test_status_shows_answered_open_and_blocked_rows(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    waiting = (
        _NEED.format(id="B-1")
        + "    awaits: ['resource:FPGA board']\n"
        + _NEED.format(id="B-2")
        + "    awaits: [Q-0]\n"
        + _NEED.format(id="B-3")
        + "    proofs: ['need:Q-1']\n"
        + _NEED.format(id="B-4")
        + "    awaits: ['A-3@yes']\n"
        + _NEED.format(id="O-1")
        + "    awaits: [A-1]\n"
    )
    config = _lab(tmp_path, waiting)
    out = _run(capsys, "status", "--config", config, "--wide")
    assert "3 answered (2 yes, 1 no) · 10 open · 4 blocked" in out
    assert "waits on resource:FPGA board" in out
    rows = {
        line.split()[0]: line.split()[1] for line in out.splitlines() if line.startswith("    ")
    }
    assert (rows["A-1"], rows["A-3"], rows["B-1"], rows["O-1"]) == (
        "yes*",
        "no*",
        "blocked",
        "open",
    )
    assert "gaps:" not in out  # the product line with the percentage
    summary = json.loads(_run(capsys, "status", "--config", config, "--json"))["summary"]
    assert summary["questions"]["blocked"] == 4


def test_inconclusive_and_unanswered_are_counted_apart(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    needs = (
        _answered("A-1", "inconclusive")
        + _NEED.format(id="A-2")
        + "    proofs: ['citation:paper@a@2026']\n"
        # an answer on an unsettled question does not read as answered
        + _NEED.format(id="Q-1")
        + "    answer: yes\n"
    )
    out = _run(capsys, "portfolio", _board(tmp_path, "lab", needs))
    assert "1 answered (1 inconclusive) · 1 open · 0 blocked · 1 settled with no answer" in out


def test_product_board_keeps_coverage_and_research_stays_out_of_the_total(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    product = _board(
        tmp_path,
        "shop",
        _NEED.format(id="N-1") + "    proofs: ['citation:paper@a@2026']\n" + _NEED.format(id="N-2"),
    )
    status = _run(capsys, "status", "--config", product)
    assert "coverage 1/2 (50%)" in status
    assert "answered" not in status
    out = _run(capsys, "portfolio", product, _lab(tmp_path))
    assert "1/2 delivered" in out
    assert "TOTAL research" in out


def test_set_adds_and_removes_what_a_need_awaits(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _board(tmp_path, "lab", _NEED.format(id="Q-1"))
    assert main(["set", "Q-1", "awaits+=resource:GPU run", "--config", config]) == 0
    assert load(Config.load(Path(config))).needs[0].awaits == ("resource:GPU run",)
    assert main(["set", "Q-1", "awaits-=resource:GPU run", "--config", config]) == 0
    assert load(Config.load(Path(config))).needs[0].awaits == ()
    capsys.readouterr()


@pytest.mark.parametrize("ref", ["Q-9", "Q-1", "resource:", "Q-2@maybe"])
def test_an_awaits_entry_that_names_nothing_is_refused(tmp_path: Path, ref: str) -> None:
    needs = _NEED.format(id="Q-1") + f"    awaits: ['{ref}']\n" + _NEED.format(id="Q-2")
    config = _board(tmp_path, "lab", needs)
    with pytest.raises(LoaderError):
        load(Config.load(Path(config)))
