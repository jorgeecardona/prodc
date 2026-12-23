"""What 0.12 removed does not load: the error names the file, the line and what to do."""

from __future__ import annotations

from pathlib import Path

import pytest

from prodc.cli import main
from prodc.config import Config, ConfigError
from prodc.loader import LoaderError, load

_NEED = "  - id: N-1\n    text: When I log in, I can see my orders.\n"


def _board(tmp_path: Path, needs: str = _NEED, *, toml: str = "", top: str = "") -> Path:
    (tmp_path / "n.yaml").write_text(f"{top}needs:\n{needs}", encoding="utf-8")
    config = tmp_path / "prodc.toml"
    config.write_text(f'[prodc]\nfiles = ["n.yaml"]\n{toml}', encoding="utf-8")
    return config


@pytest.mark.parametrize(
    "key",
    [
        "must",
        "release",
        "tags",
        "importance",
        "importance_set_at",
        "contradicts",
        "terms",
        "expects",
        "children",
        "seam",
    ],
)
def test_a_removed_need_field_is_a_load_error_naming_the_line(tmp_path: Path, key: str) -> None:
    config = _board(tmp_path, f"{_NEED}    {key}: x\n")
    with pytest.raises(LoaderError) as exc:
        load(Config.load(config))
    assert f"n.yaml:4: need N-1: '{key}:' was removed in 0.12; delete this line (" in str(exc.value)


def test_every_removed_line_is_named_at_once(tmp_path: Path) -> None:
    second = "  - {id: N-2, text: t, must: true}\n"
    config = _board(tmp_path, f"{_NEED}    must: true\n{second}", top="glossary: []\n")
    with pytest.raises(LoaderError) as exc:
        load(Config.load(config))
    lines = str(exc.value).splitlines()
    assert [line.split("n.yaml:")[1].split(":")[0] for line in lines] == ["1", "5", "6"]
    assert "'glossary:' was removed in 0.12; delete this block" in lines[0]


def test_a_command_on_an_old_board_exits_2_and_says_the_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    config = _board(tmp_path, f"{_NEED}    must: true\n")
    assert main(["lint", "--config", str(config)]) == 2
    assert "n.yaml:4: need N-1: 'must:' was removed" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("toml", "line", "thing"),
    [
        ('profile = "research"\n', 3, "[prodc].profile"),
        ('[proofs.p]\nkind = "coverage"\n', 3, '[proofs.p] kind = "coverage"'),
        ('[proofs.p]\nkind = "field"\n', 3, '[proofs.p] kind = "field"'),
        ('[proofs.p]\nkind = "prototype"\n', 3, '[proofs.p] kind = "prototype"'),
        ('[sources.gl]\nkind = "gitlab"\n', 3, '[sources.gl] kind = "gitlab"'),
        ('[importance]\nlevels = [[1, "a", "b"]]\n', 3, "[importance]"),
        ('[flows]\nsteps = ["a"]\n', 3, "[flows]"),
        ('[[callbacks.hooks]]\non = "state_change"\n', 3, "[callbacks]"),
        ("[lint]\nimportance_revisit_days = 3\n", 4, "[lint].importance_revisit_days"),
    ],
)
def test_a_removed_setting_is_a_config_error_naming_the_line(
    tmp_path: Path, toml: str, line: int, thing: str
) -> None:
    with pytest.raises(ConfigError) as exc:
        Config.load(_board(tmp_path, toml=toml))
    assert f"prodc.toml:{line}: {thing} was removed in 0.12; delete this" in str(exc.value)


@pytest.mark.parametrize("assignment", ["must=true", "release=R1", "tags+=a", "importance=2"])
def test_set_cannot_write_a_removed_field(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], assignment: str
) -> None:
    config = _board(tmp_path)
    before = (tmp_path / "n.yaml").read_text(encoding="utf-8")
    assert main(["set", "N-1", assignment, "--config", str(config)]) == 2
    assert "was removed in 0.12" in capsys.readouterr().err
    assert (tmp_path / "n.yaml").read_text(encoding="utf-8") == before


@pytest.mark.parametrize("command", ["brief", "outcome", "accept", "dupes", "sync"])
def test_a_removed_command_does_not_parse(command: str) -> None:
    with pytest.raises(SystemExit) as exc:
        main([command])
    assert exc.value.code == 2
