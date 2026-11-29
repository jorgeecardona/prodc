"""``prodc inbox`` lists the open decisions only a person can make, with options (#113)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from prodc.cli import main

_NEEDS = """needs:
  - id: I-1
    text: an unsourced need
  - id: I-2
    text: a decided need
  - id: I-3
    text: a need whose review returned concerns
    sources:
      - {kind: secondary, date: 2026-01-01, locator: doc}
    attestation: {who: model-x, date: 2026-01-02, kind: ai, verdict: concerns, comment: weak test}
  - id: I-4
    text: a need whose review passed
    sources:
      - {kind: secondary, date: 2026-01-01, locator: doc}
    attestation: {who: ana, date: 2026-01-02, kind: human, verdict: pass}
decisions:
  - id: D-1
    text: d
    needs: [I-2]
"""


def _board(tmp_path: Path) -> Path:
    (tmp_path / "needs.yaml").write_text(_NEEDS, encoding="utf-8")
    cfg = tmp_path / "prodc.toml"
    cfg.write_text('[prodc]\nneeds = ["needs.yaml"]\n', encoding="utf-8")
    return cfg


def test_inbox_lists_opinions_and_warrant_concerns(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _board(tmp_path)
    assert main(["inbox", "--config", str(cfg), "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert [(i["need"], i["kind"]) for i in data["items"]] == [
        ("I-1", "opinion"),
        ("I-3", "warrant_review"),
    ]
    commands = [o["command"] for o in data["items"][0]["options"]]
    assert "prodc withdraw I-1 --reason '...'" in commands
    assert "weak test" in data["items"][1]["reason"]


def test_inbox_only_lists_and_never_writes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _board(tmp_path)
    before = (tmp_path / "needs.yaml").read_text(encoding="utf-8")
    assert main(["inbox", "--config", str(cfg)]) == 0
    out = capsys.readouterr().out
    assert "2 decision(s) wait on you" in out
    assert (tmp_path / "needs.yaml").read_text(encoding="utf-8") == before


def test_empty_inbox_says_so(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "needs.yaml").write_text(
        "needs:\n  - id: A-1\n    text: t\n    sources: [{kind: secondary, date: 2026-01-01}]\n",
        encoding="utf-8",
    )
    cfg = tmp_path / "prodc.toml"
    cfg.write_text('[prodc]\nneeds = ["needs.yaml"]\n', encoding="utf-8")
    assert main(["inbox", "--config", str(cfg)]) == 0
    assert "nothing waits on you" in capsys.readouterr().out


_DELIVERED = """releases:
  - {id: R1, text: now, needs: [W-5, W-6]}
needs:
  - {id: W-1, text: unreviewed, proofs: ["test:test_a.py::test_a"]}
  - id: W-2
    text: reviewed by an AI
    proofs: ["test:test_a.py::test_a"]
    attestation: {who: model-x, date: 2026-01-02, kind: ai, verdict: pass, comment: fits}
  - id: W-3
    text: reviewed by a person
    proofs: ["test:test_a.py::test_a"]
    attestation: {who: ana, date: 2026-01-02, kind: human, verdict: pass}
  - id: W-4
    text: an AI had concerns
    proofs: ["test:test_a.py::test_a"]
    attestation: {who: model-x, date: 2026-01-02, kind: ai, verdict: concerns}
  - {id: W-5, text: no proof yet}
  - {id: W-6, text: unreviewed in the current release, proofs: ["test:test_a.py::test_a"]}
  - {id: W-7, text: declared only, proofs: ["acc:signed"]}
"""


def _delivered(tmp_path: Path, lint: str = "") -> str:
    (tmp_path / "needs.yaml").write_text(_DELIVERED, encoding="utf-8")
    (tmp_path / "test_a.py").write_text("def test_a() -> None:\n    pass\n", encoding="utf-8")
    junit = '<testsuite><testcase name="test_a" classname="test_a"/></testsuite>\n'
    (tmp_path / "junit.xml").write_text(junit, encoding="utf-8")
    cfg = tmp_path / "prodc.toml"
    cfg.write_text(
        '[prodc]\nneeds = ["needs.yaml"]\n[proofs.test]\nkind = "pytest"\nroot = "."\n'
        'results = "junit.xml"\n'
        '[proofs.acc]\nkind = "accept"\n' + lint,
        encoding="utf-8",
    )
    return str(cfg)


def _queue(cfg: str, capsys: pytest.CaptureFixture[str]) -> list[str]:
    assert main(["inbox", "--warrants", "--config", cfg, "--json"]) == 0
    return [i["need"] for i in json.loads(capsys.readouterr().out)["items"]]


def test_warrants_lists_every_delivered_need_that_still_needs_a_review(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _delivered(tmp_path)
    # the current release first, then: did not pass, declared only, unreviewed, AI only
    assert _queue(cfg, capsys) == ["W-6", "W-4", "W-7", "W-1", "W-2"]
    assert main(["inbox", "--warrants", "--config", cfg]) == 0
    assert "proof: test:test_a.py::test_a" in capsys.readouterr().out
    assert (tmp_path / "needs.yaml").read_text(encoding="utf-8") == _DELIVERED


def test_warrants_accepts_an_ai_pass_when_the_board_counts_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _delivered(tmp_path, '[lint]\nai_attestation = "counts"\n')
    assert _queue(cfg, capsys) == ["W-6", "W-4", "W-7", "W-1"]
