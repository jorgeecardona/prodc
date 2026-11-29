"""Check that a source still points at a local file and at the lines its anchor names (#57, #119).

A source locator names a whole artifact. An ``anchor`` narrows it to one place: a line range for a
local file (``L120-L134``), a page, a timestamp, a URL fragment. Only local files and line ranges on
them are checked here. URLs, free text and every other anchor are passed through unverified.
"""

from __future__ import annotations

import re
from pathlib import Path

from .model import Source

_LINES_RE = re.compile(r"^L(\d+)(?:-L?(\d+))?$")
_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_LINE_SUFFIX_RE = re.compile(r":\d+(?:-\d+)?$")


def line_span(anchor: str) -> tuple[int, int] | None:
    """The 1-based inclusive ``(first, last)`` lines of an anchor like ``L120-L134``, else None."""
    m = _LINES_RE.match(anchor.strip())
    if m is None:
        return None
    first = int(m.group(1))
    last = int(m.group(2)) if m.group(2) else first
    return (first, last) if 1 <= first <= last else None


def _squash(text: str) -> str:
    return " ".join(text.split()).casefold()


def local_path(locator: str) -> str | None:
    """The repo-relative path a locator names, or None when it is not a local file.

    ``#fragment``, ``::name`` and a trailing ``:40-43`` are dropped. A URL or other scheme, text
    with spaces, and a path starting with ``/`` or ``~`` give None.
    """
    path = _LINE_SUFFIX_RE.sub("", locator.split("#", 1)[0].split("::", 1)[0])
    if not path or path.startswith(("/", "~")) or _SCHEME_RE.match(path):
        return None
    return None if any(c.isspace() for c in path) else path


def anchor_drift(root: Path, source: Source) -> str | None:
    """Why the source's line anchor no longer fits its file, or None when it is fine.

    Checks only a line-range ``anchor`` on a local file. With a ``quote`` the quote must be inside
    the lines (whitespace and case are ignored); without one only the end line is checked.
    """
    if not (source.anchor and source.locator):
        return None
    span = line_span(source.anchor)
    path = local_path(source.locator)
    if span is None or path is None:
        return None
    try:
        lines = (root / path).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return f"anchored file '{path}' cannot be read" if source.quote else None
    first, last = span
    if last > len(lines):
        return f"{path} has {len(lines)} line(s), the anchor ends at line {last}"
    if source.quote and _squash(source.quote) not in _squash("\n".join(lines[first - 1 : last])):
        return f"the quote no longer appears in {path}#{source.anchor}"
    return None


def source_warning(root: Path, source: Source) -> str | None:
    """The lint warning for a source's locator and anchor, or None.

    A locator is reported missing only when it holds a ``/`` or has a line anchor, so a one-word
    reference is never taken for a file.
    """
    if not source.locator:
        return None
    path = local_path(source.locator)
    if path is None:
        return None
    span = line_span(source.anchor) if source.anchor else None
    if ("/" in path or span) and not (root / path).exists():
        return f"source file '{path}' not found (use a URL for a file outside this repo) (#119)"
    drift = anchor_drift(root, source)
    if drift is not None:
        return f"source anchor drifted: {drift} (#57)"
    if span and not source.quote:
        return f"source anchor {source.anchor} is not checked: add a line inside it as quote (#119)"
    return None
