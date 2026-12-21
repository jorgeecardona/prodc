"""PD-17: a visual need is not DELIVERED without a judge's verdict that the look passes."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from prodc.cli import main
from prodc.config import Config
from prodc.loader import LoaderError, load

_TOML = """\
[prodc]
files = ["needs.yaml"]

[proofs.files]
kind = "files"
{visual}"""

_NEEDS = """\
needs:
  - id: A-1
    text: When a user opens the page, the user can see which element is a button
    visual: true
    proofs: ["files:needs.yaml"]
"""


def _project(tmp_path: Path, *, judges: str = '["uiclip"]', needs: str = _NEEDS) -> Path:
    visual = f"\n[visual]\njudges = {judges}\n" if judges else ""
    (tmp_path / "prodc.toml").write_text(_TOML.format(visual=visual), encoding="utf-8")
    (tmp_path / "needs.yaml").write_text(needs, encoding="utf-8")
    for name in ("home.png", "settings.png"):
        (tmp_path / name).write_bytes(name.encode())
    return tmp_path / "prodc.toml"


def _verdict(
    cfg: Path, verdict: str = "pass", *, judge: str = "uiclip", screenshot: str = "home.png"
) -> int:
    args = ["verdict", "A-1", "--config", str(cfg), "--judge", judge, "--screenshot", screenshot]
    args += ["--version", "abc123", "--verdict", verdict, "--score", "0.7", "--date", "2026-12-21"]
    return main(args)


def _need(cfg: Path, capsys: pytest.CaptureFixture[str]) -> dict[str, object]:
    capsys.readouterr()
    main(["status", "--config", str(cfg), "--json"])
    return json.loads(capsys.readouterr().out)["needs"][0]


def test_visual_need_without_a_verdict_is_not_delivered(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _project(tmp_path)
    assert _need(cfg, capsys)["state"] == "pending"
    main(["status", "--config", str(cfg)])
    out = capsys.readouterr().out
    assert "visual needs without an approving verdict: 1" in out
    assert "A-1" in out


def test_passing_verdict_delivers_and_records_what_was_judged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _project(tmp_path)
    assert _verdict(cfg) == 0
    need = _need(cfg, capsys)
    assert need["state"] == "delivered"
    [verdict] = load(Config.load(cfg)).needs[0].verdicts
    assert (verdict.judge, verdict.screenshot, verdict.version, verdict.score) == (
        "uiclip",
        "home.png",
        "abc123",
        0.7,
    )
    main(["status", "--config", str(cfg)])
    assert "without an approving verdict" not in capsys.readouterr().out


@pytest.mark.parametrize("verdict", ["fail", "concerns"])
def test_a_verdict_that_is_not_pass_does_not_deliver(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], verdict: str
) -> None:
    cfg = _project(tmp_path)
    assert _verdict(cfg, "pass", screenshot="home.png") == 0
    assert _verdict(cfg, verdict, screenshot="settings.png") == 0
    assert _need(cfg, capsys)["state"] == "pending"


def test_judging_the_same_screenshot_again_replaces_the_verdict(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _project(tmp_path)
    assert _verdict(cfg, "fail") == 0
    assert _verdict(cfg, "pass") == 0
    assert len(load(Config.load(cfg)).needs[0].verdicts) == 1
    assert _need(cfg, capsys)["state"] == "delivered"


def test_the_command_refuses_a_judge_that_is_not_listed(tmp_path: Path) -> None:
    cfg = _project(tmp_path)
    before = (tmp_path / "needs.yaml").read_text()
    assert _verdict(cfg, judge="claude") == 2
    assert (tmp_path / "needs.yaml").read_text() == before


def test_a_hand_written_verdict_by_an_unlisted_judge_does_not_count(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    written = _NEEDS + (
        "    verdicts:\n"
        "      - {judge: claude, screenshot: home.png, version: abc, verdict: pass,"
        " date: '2026-12-21'}\n"
    )
    cfg = _project(tmp_path, needs=written)
    assert _need(cfg, capsys)["state"] == "pending"


def test_no_listed_judge_means_no_visual_need_is_delivered(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _project(tmp_path, judges="")
    assert _need(cfg, capsys)["state"] == "pending"


def test_a_verdict_does_not_replace_the_proof(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _project(tmp_path, needs=_NEEDS.replace('    proofs: ["files:needs.yaml"]\n', ""))
    assert _verdict(cfg) == 0
    assert _need(cfg, capsys)["state"] == "hole"


def test_set_marks_a_need_visual(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cfg = _project(tmp_path, needs=_NEEDS.replace("    visual: true\n", ""))
    assert _need(cfg, capsys)["state"] == "delivered"
    assert main(["set", "A-1", "visual=true", "--config", str(cfg)]) == 0
    assert _need(cfg, capsys)["state"] == "pending"


def test_verdicts_on_a_need_that_is_not_visual_are_a_load_error(tmp_path: Path) -> None:
    written = _NEEDS.replace("    visual: true\n", "") + (
        "    verdicts:\n"
        "      - {judge: uiclip, screenshot: a.png, version: a, verdict: pass, date: x}\n"
    )
    with pytest.raises(LoaderError, match="visual: true"):
        load(Config.load(_project(tmp_path, needs=written)))


def test_a_changed_screenshot_does_not_keep_its_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _project(tmp_path)
    assert _verdict(cfg) == 0
    (tmp_path / "home.png").write_bytes(b"new look")
    assert _need(cfg, capsys)["state"] == "pending"
    main(["show", "A-1", "--config", str(cfg)])
    assert "screenshot changed since it was judged" in capsys.readouterr().out
    assert _verdict(cfg) == 0
    assert _need(cfg, capsys)["state"] == "delivered"


def test_a_removed_screenshot_does_not_keep_its_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _project(tmp_path)
    assert _verdict(cfg) == 0
    (tmp_path / "home.png").unlink()
    assert _need(cfg, capsys)["state"] == "pending"


def test_a_file_verdict_without_a_digest_does_not_count(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    written = _NEEDS + (
        "    verdicts:\n"
        "      - {judge: uiclip, screenshot: home.png, version: abc, verdict: pass, date: x}\n"
    )
    assert _need(_project(tmp_path, needs=written), capsys)["state"] == "pending"


def test_a_url_verdict_is_not_checked(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cfg = _project(tmp_path)
    assert _verdict(cfg, screenshot="http://localhost:6006/?path=/story/home") == 0
    assert _need(cfg, capsys)["state"] == "delivered"


def test_the_command_refuses_a_screenshot_that_is_not_a_file(tmp_path: Path) -> None:
    cfg = _project(tmp_path)
    before = (tmp_path / "needs.yaml").read_text()
    assert _verdict(cfg, screenshot="typo.png") == 2
    assert (tmp_path / "needs.yaml").read_text() == before
