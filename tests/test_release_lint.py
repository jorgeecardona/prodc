"""``prodc lint`` release hygiene: a release with nothing to do. An unplanned need is fine."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from prodc.cli import main

_TOML = """
[prodc]
needs = ["needs/*.yaml"]
[proofs.acc]
kind = "accept"
"""

_NEEDS = """
releases:
  - id: R1
    text: first
    needs: [N-1]
  - id: R2
    text: second
    needs: [N-2]
  - id: R3
    text: nobody here
  - id: R4
    text: only a draft
    needs: [N-4]
needs:
  - id: N-1
    text: in the current release
  - id: N-2
    text: planned later
  - id: N-3
    text: not planned
  - id: N-4
    text: a draft
    draft: true
"""


def _warnings(
    tmp_path: Path, needs: str, capsys: pytest.CaptureFixture[str]
) -> dict[str, list[str]]:
    (tmp_path / "needs").mkdir()
    (tmp_path / "prodc.toml").write_text(_TOML, encoding="utf-8")
    (tmp_path / "needs" / "a.yaml").write_text(needs, encoding="utf-8")
    main(["lint", "--config", str(tmp_path / "prodc.toml"), "--json", "--all-warnings"])
    out: dict[str, list[str]] = {}
    for w in json.loads(capsys.readouterr().out)["warnings"]:
        out.setdefault(w["id"], []).append(w["warning"])
    return out


def test_only_an_empty_release_warns(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    got = _warnings(tmp_path, _NEEDS, capsys)
    empty = "empty milestone: it lists no committed need"
    assert {i for i, ws in got.items() if empty in ws} == {"R3", "R4"}
    assert not any("unscheduled" in w or "must" in w for ws in got.values() for w in ws)
