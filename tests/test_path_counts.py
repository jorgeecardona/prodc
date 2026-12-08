"""A path's counts over the view links, and a design compared before it is built."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from prodc import views as v
from prodc.cli import main

_BUILT: dict[str, object] = {
    "schema": 1,
    "client": "web",
    "views": [
        {"id": "/invoices", "kind": "page"},
        {"id": "/invoices#send", "kind": "dialog", "parent": "/invoices"},
        {"id": "/orders", "kind": "page"},
        {"id": "/settings", "kind": "page"},
        {"id": "/settings/sevdesk", "kind": "page"},
    ],
    "links": [
        {"from": "/invoices", "to": "/invoices#send"},
        {"from": "/invoices", "to": "/orders"},
        {"from": "/invoices#send", "to": "/orders"},
    ],
}


def _links(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    return [{"from": a, "to": b} for a, b in pairs]


_DESIGN: dict[str, object] = {
    **_BUILT,
    "links": _links(
        ("/invoices", "/invoices#send"),
        ("/invoices#send", "/settings/sevdesk"),
    ),
}

_NEEDS = """\
who: owner
needs:
  - id: N-1
    text: If sevDesk is not connected, the owner can reach the connect page
    path: {start: "web:/invoices", outcome: "web:/settings/sevdesk", max_clicks: 1}
  - id: N-2
    text: see the orders of an invoice
    path: {start: "web:/invoices", outcome: some-test-id}
"""


def _repo(tmp_path: Path, built: dict[str, object] = _BUILT, needs: str = _NEEDS) -> Path:
    (tmp_path / "web.json").write_text(json.dumps(built), encoding="utf-8")
    (tmp_path / "design.json").write_text(json.dumps(_DESIGN), encoding="utf-8")
    (tmp_path / "needs.yaml").write_text(needs, encoding="utf-8")
    cfg = tmp_path / "prodc.toml"
    cfg.write_text(
        '[prodc]\nfiles = ["needs.yaml"]\n\n[proofs.views]\nkind = "views"\nfiles = ["web.json"]\n',
        encoding="utf-8",
    )
    return cfg


def _inv(tmp_path: Path, doc: dict[str, object]) -> v.ViewInventory:
    f = tmp_path / "inv.json"
    f.write_text(json.dumps(doc), encoding="utf-8")
    return v.load_file(f)


def test_a_dialog_is_a_click_and_not_a_page_change(tmp_path: Path) -> None:
    inv = _inv(tmp_path, _BUILT)
    assert v.count(inv, "web", {"/invoices"}, {"/invoices#send"}) == v.PathCount(0, 0, 2)
    assert v.count(inv, "web", {"/orders"}, {"/orders"}) == v.PathCount(0, 0, 0)
    assert v.count(inv, "web", {"/invoices"}, {"/orders"}) == v.PathCount(1, 1, 2)


def test_links_out_counts_each_target_once_over_the_start_page(tmp_path: Path) -> None:
    # /invoices and its dialog both link to /orders: one choice, plus the dialog itself.
    assert v.count(_inv(tmp_path, _BUILT), "web", {"/invoices"}, {"/orders"}).links_out == 2


def test_the_fewest_page_changes_break_a_tie_in_clicks(tmp_path: Path) -> None:
    doc: dict[str, object] = {
        "schema": 1,
        "client": "web",
        "views": [
            {"id": "/a", "kind": "page"},
            {"id": "/a#tab", "kind": "tab", "parent": "/a"},
            {"id": "/b", "kind": "page"},
            {"id": "/goal", "kind": "dialog", "parent": "/a"},
        ],
        "links": _links(("/a", "/b"), ("/b", "/goal"), ("/a#tab", "/a"), ("/a", "/a#tab")),
    }
    count = v.count(_inv(tmp_path, doc), "web", {"/a"}, {"/goal"})
    assert (count.clicks, count.page_changes) == (0, 0)


def test_unreachable_has_no_clicks_and_still_counts_links_out(tmp_path: Path) -> None:
    count = v.count(_inv(tmp_path, _BUILT), "web", {"/invoices"}, {"/settings/sevdesk"})
    assert count == v.PathCount(None, None, 2)


def test_show_prints_the_count(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cfg = _repo(tmp_path)
    assert main(["show", "N-1", "--config", str(cfg)]) == 0
    assert "counted: unreachable, 2 link(s) out" in capsys.readouterr().out
    assert main(["show", "N-1", "--config", str(cfg), "--json"]) == 0
    count = json.loads(capsys.readouterr().out)["path"]["count"]
    assert count == {"clicks": None, "page_changes": None, "links_out": 2}


def test_paths_lists_the_built_counts(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["paths", "--config", str(_repo(tmp_path))]) == 0
    out = capsys.readouterr().out
    assert "unreachable" in out and "not counted" in out
    assert "->  " not in out and "In the design" not in out


def test_paths_compares_a_design(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    cfg = _repo(tmp_path)
    args = ["paths", "--config", str(cfg), "--views", str(tmp_path / "design.json")]
    assert main(args) == 0
    out = capsys.readouterr().out
    row = next(line for line in out.splitlines() if line.startswith("N-1"))
    assert "unreachable -> 1" in row and "- -> 1" in row
    assert "In the design, not built: 1\n  web: /invoices#send -> /settings/sevdesk" in out
    assert "Built, not in the design: 2" in out


def test_paths_names_a_design_link_to_a_missing_view(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _repo(tmp_path)
    design = tmp_path / "design.json"
    design.write_text(json.dumps({**_DESIGN, "links": _links(("/invoices", "/new"))}), "utf-8")
    assert main(["paths", "--config", str(cfg), "--views", str(design), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert [lk["target"] for lk in report["dangling"]] == ["/new"]
    assert report["rows"][0]["design"]["clicks"] is None


def test_paths_refuses_a_design_of_an_unknown_client(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    cfg = _repo(tmp_path)
    design = tmp_path / "design.json"
    design.write_text(json.dumps({**_DESIGN, "client": "mobile"}), "utf-8")
    assert main(["paths", "--config", str(cfg), "--views", str(design)]) == 2
    assert "configured client (web)" in capsys.readouterr().err
