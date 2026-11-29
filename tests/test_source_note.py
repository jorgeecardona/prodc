"""A source ``note`` holds reasoning: printed and written, never counted as evidence (#117)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from prodc.cli import main
from prodc.model import Source, SourceKind


def _board(tmp_path: Path) -> str:
    (tmp_path / "needs").mkdir()
    (tmp_path / "prodc.toml").write_text('[prodc]\nneeds = ["needs/*.yaml"]\n', encoding="utf-8")
    (tmp_path / "needs" / "a.yaml").write_text(
        "needs:\n  - id: N-1\n    text: see past-due orders\n", encoding="utf-8"
    )
    return str(tmp_path / "prodc.toml")


def test_capture_writes_the_note_and_show_prints_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _board(tmp_path)
    code = main(
        [
            "capture", "N-1", "--config", cfg, "--kind", "assumption",
            "--note", "support asks this weekly", "--date", "2026-10-01",
        ]
    )  # fmt: skip
    assert code == 0
    capsys.readouterr()
    assert main(["show", "N-1", "--config", cfg]) == 0
    shown = capsys.readouterr()
    assert "note: support asks this weekly" in shown.out
    assert "unknown key" not in shown.out + shown.err
    assert main(["show", "N-1", "--config", cfg, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["sources"][0]["note"] == "support asks this weekly"


def test_a_note_is_not_evidence() -> None:
    primary = Source(kind=SourceKind.PRIMARY, who="Jo", date="2026-10-01", note="said it twice")
    assert "primary source without a verbatim quote or a locator" in primary.warnings()
    secondary = Source(kind=SourceKind.SECONDARY, date="2026-10-01", note="see the wiki")
    assert "secondary source without a locator" in secondary.warnings()
