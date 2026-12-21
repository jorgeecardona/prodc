"""This repo's board reads the junit report that the ``test`` task writes."""

from __future__ import annotations

import tomllib
from pathlib import Path

import yaml

_ROOT = Path(__file__).parent.parent


def test_board_reads_the_report_the_test_task_writes() -> None:
    config = tomllib.loads((_ROOT / "prodc.toml").read_text(encoding="utf-8"))
    results = config["proofs"]["test"]["results"]
    tasks = yaml.safe_load((_ROOT / "moon.yml").read_text(encoding="utf-8"))["tasks"]
    assert f"--junitxml={results}" in tasks["test"]["command"]
    assert "~:test" in tasks["board"]["deps"]
    assert "~:board" in tasks["ci"]["deps"]
