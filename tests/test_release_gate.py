"""``prodc gate <release>``: exit 1 while a release cannot ship (PD-21)."""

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
[proofs.test]
kind = "pytest"
root = "."
results = "junit.xml"
"""

_NEEDS = """
needs:
  - id: OK-1
    text: reviewed and tested
    proofs: ["test:t.py::test_ok"]
    attestation: {who: Ana, date: 2026-01-01, kind: human, verdict: pass}
  - id: DECL-1
    text: declared proof only, reviewed
    proofs: ["acc:signed"]
    attestation: {who: Ana, date: 2026-01-01, kind: human, verdict: pass}
  - id: BARE-1
    text: tested, not reviewed
    proofs: ["test:t.py::test_ok"]
  - id: BOTH-1
    text: declared proof only, not reviewed
    proofs: ["acc:signed"]
  - id: AI-1
    text: reviewed by an AI
    proofs: ["test:t.py::test_ok"]
    attestation: {who: bot, date: 2026-01-01, kind: ai, verdict: pass}
  - id: FAIL-1
    text: its test fails now
    proofs: ["test:t.py::test_bad"]
  - id: TRI-1
    text: listed but only triaged, with no proof
    stage: triaged
  - id: GONE-1
    text: decided against
    withdrawn: {reason: not wanted, date: 2026-01-01}
"""

_JUNIT = """<testsuite>
<testcase classname="t" name="test_ok" file="t.py"/>
<testcase classname="t" name="test_bad" file="t.py"><failure/></testcase>
</testsuite>"""


def _board(tmp_path: Path, releases: str, toml: str = _TOML) -> str:
    (tmp_path / "needs").mkdir()
    (tmp_path / "prodc.toml").write_text(toml, encoding="utf-8")
    (tmp_path / "junit.xml").write_text(_JUNIT, encoding="utf-8")
    (tmp_path / "t.py").write_text("def test_ok(): ...\ndef test_bad(): ...\n", encoding="utf-8")
    (tmp_path / "needs" / "a.yaml").write_text(_NEEDS, encoding="utf-8")
    (tmp_path / "needs" / "plan.yaml").write_text("releases:\n" + releases, encoding="utf-8")
    return str(tmp_path / "prodc.toml")


def _gate(
    capsys: pytest.CaptureFixture[str], config: str, *args: str
) -> tuple[int, list[tuple[str, str]]]:
    code = main(["gate", *args, "--config", config, "--json"])
    report: dict[str, Any] = json.loads(capsys.readouterr().out)
    assert report["passed"] is (code == 0)
    return code, [(b["id"], b["reason"]) for b in report["blockers"]]


def _release(rid: str, needs: str, extra: str = "") -> str:
    return f"  - {{id: {rid}, text: t, needs: [{needs}]{extra}}}\n"


def test_a_delivered_release_passes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    config = _board(tmp_path, _release("R1", "OK-1, DECL-1, BARE-1, GONE-1"))
    assert _gate(capsys, config, "R1") == (0, [])


def test_a_need_that_is_not_delivered_blocks(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _board(tmp_path, _release("R1", "OK-1, TRI-1, FAIL-1") + _release("R2", "BARE-1"))
    assert _gate(capsys, config, "R1") == (
        1,
        [("TRI-1", "not_delivered"), ("FAIL-1", "not_delivered")],
    )
    assert _gate(capsys, config, "R2") == (0, [])  # R1 has not shipped: it blocks only itself


def test_strict_blocks_declared_only_and_unattested(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _board(tmp_path, _release("R1", "OK-1, DECL-1, BARE-1, AI-1"))
    assert _gate(capsys, config, "R1") == (0, [])
    assert _gate(capsys, config, "R1", "--strict") == (
        1,
        [("DECL-1", "declared_only"), ("BARE-1", "unattested"), ("AI-1", "unattested")],
    )


def test_strict_takes_an_ai_review_when_the_config_counts_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    toml = _TOML + '[lint]\nai_attestation = "counts"\n'
    config = _board(tmp_path, _release("R1", "AI-1"), toml)
    assert _gate(capsys, config, "R1", "--strict") == (0, [])


def test_a_regressed_need_of_a_shipped_release_blocks(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    shipped = _release("R1", "FAIL-1", ", shipped: 2026-01-01")
    config = _board(tmp_path, shipped + _release("R2", "OK-1"))
    assert _gate(capsys, config, "R2") == (1, [("FAIL-1", "regressed")])
    assert _gate(capsys, config, "R1") == (1, [("FAIL-1", "regressed")])
    assert main(["gate", "R2", "--config", config]) == 1
    out = capsys.readouterr().out
    assert "regressed" in out and "(shipped in R1)" in out


@pytest.mark.parametrize(
    ("release", "args", "first_line"),
    [
        ("R2", (), "gate R2: blocked: 1 of 4 needs"),
        # BOTH-1 has two strict reasons and is counted once
        ("R2", ("--strict",), "gate R2: blocked: 3 of 4 needs"),
        ("R3", (), "gate R3: blocked: 0 of 1 need, 1 regressed in a shipped milestone"),
    ],
)
def test_the_first_line_counts_the_needs_that_block(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    release: str,
    args: tuple[str, ...],
    first_line: str,
) -> None:
    releases = (
        _release("R2", "OK-1, BOTH-1, FAIL-1, GONE-1, AI-1")
        if release == "R2"
        else _release("R1", "FAIL-1", ", shipped: 2026-01-01") + _release("R3", "OK-1")
    )
    config = _board(tmp_path, releases)
    assert main(["gate", release, *args, "--config", config]) == 1
    assert capsys.readouterr().out.splitlines()[0] == first_line


def test_an_unknown_release_is_a_usage_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["gate", "R9", "--config", _board(tmp_path, _release("R1", "OK-1"))]) == 2
    assert "R1" in capsys.readouterr().err
