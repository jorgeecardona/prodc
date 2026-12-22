"""A release lists its needs, and ``plan`` follows that order. A need carries no priority."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from prodc.cli import main

_TOML = '[prodc]\nneeds = ["needs/*.yaml"]\n[proofs.acc]\nkind = "accept"\n'

_NEEDS = """
needs:
  - id: A-1
    text: not planned, with evidence
    sources: [{kind: primary, who: Ana, quote: q, date: 2026-01-01}]
  - id: B-1
    text: second release
  - id: C-1
    text: current release, listed second
    sources: [{kind: primary, who: Ana, quote: q, date: 2026-01-01}]
  - id: D-1
    text: current release, listed first
  - id: E-1
    text: current release, shipped
    proofs: ["acc:signed"]
  - id: F-1
    text: current release, by the old field
    release: R1
"""

_PLAN = """
releases:
  - id: R1
    text: first
    needs: [E-1, D-1, C-1]
  - id: R2
    text: second
    needs: [B-1]
"""


def _board(tmp_path: Path, plan: str = _PLAN) -> str:
    (tmp_path / "needs").mkdir()
    (tmp_path / "prodc.toml").write_text(_TOML, encoding="utf-8")
    (tmp_path / "needs" / "a.yaml").write_text(_NEEDS, encoding="utf-8")
    (tmp_path / "needs" / "plan.yaml").write_text(plan, encoding="utf-8")
    return str(tmp_path / "prodc.toml")


def test_plan_follows_the_order_in_each_release(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["plan", "--config", _board(tmp_path), "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)["plan"]
    # list order beats evidence; the old release: field goes after the listed ones
    assert [r["id"] for r in rows] == ["D-1", "C-1", "F-1", "B-1", "A-1", "E-1"]
    assert [r["release"] for r in rows] == ["R1", "R1", "R1", "R2", None, "R1"]


@pytest.mark.parametrize(
    ("plan", "message"),
    [
        ("releases: [{id: R1, text: t, needs: [Z-9]}]", "'Z-9' is not a known need id"),
        (
            "releases: [{id: R1, text: t, needs: [A-1]}, {id: R2, text: u, needs: [A-1]}]",
            "'A-1' is listed twice",
        ),
        (
            "releases: [{id: R1, text: t}, {id: R2, text: u, needs: [F-1]}]",
            "its release: is 'R1', but milestone 'R2' lists it",
        ),
    ],
    ids=["unknown", "twice", "conflict"],
)
def test_a_wrong_release_list_is_a_load_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], plan: str, message: str
) -> None:
    assert main(["plan", "--config", _board(tmp_path, plan)]) == 2
    assert message in capsys.readouterr().err


def test_must_and_release_on_a_need_are_deprecated(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _board(tmp_path)
    (tmp_path / "needs" / "b.yaml").write_text(
        "needs:\n  - {id: M-1, text: t, must: true}\n", encoding="utf-8"
    )
    assert main(["lint", "--config", cfg]) == 0
    got = capsys.readouterr()
    out = got.out + got.err
    assert "removed in 0.12: need field must" in out
    assert "removed in 0.12: need field release" in out


def test_the_html_report_script_no_longer_names_must(tmp_path: Path) -> None:
    cfg = _board(tmp_path)
    out = tmp_path / "r.html"
    assert main(["report", "--config", cfg, "--format", "html", "-o", str(out)]) == 0
    script = out.read_text(encoding="utf-8").split("<script>")[1].split("</script>")[0]
    assert "must" not in script
