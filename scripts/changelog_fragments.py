"""Pending changelog entries: one file per entry in ``.changelog.d/``, so parallel pull requests do not collide.

A file is named ``<name>.<category>.md`` and holds one or more markdown list items. ``bump_version.py``
assembles them into ``CHANGELOG.md`` at release time and deletes them. ``.changelog.d/README.md`` is the guide
for contributors. Standard library only: ``release_check.py`` imports this before anything is installed.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

DIRECTORY = ".changelog.d"
# In the order the sections appear in a release.
CATEGORIES = {
    "added": "Added",
    "changed": "Changed",
    "deprecated": "Deprecated",
    "removed": "Removed",
    "fixed": "Fixed",
    "security": "Security",
    "documentation": "Documentation",
}
NAME = re.compile(rf"[a-z0-9][a-z0-9-]*\.(?P<category>{'|'.join(CATEGORIES)})\.md")
# The whole content of the [Unreleased] section of CHANGELOG.md.
POINTER = "Pending entries are in [`.changelog.d/`](.changelog.d/). Do not add them here."
_UNRELEASED = re.compile(r"^## \[Unreleased\][^\n]*\n(?P<body>.*?)(?=^## \[|^\[[^\]\n]+\]:\s|\Z)", re.M | re.S)


@dataclass(frozen=True)
class Fragment:
    path: Path
    category: str
    text: str


def _order(path: Path) -> tuple[int, str]:
    """Leading issue numbers sort as numbers (9 before 10); the name breaks ties on every platform."""
    number = re.match(r"\d+", path.name)
    return (int(number[0]) if number else 0, path.name)


def _read(path: Path) -> str:
    # utf-8-sig: some Windows editors write a byte order mark.
    return path.read_text(encoding="utf-8-sig").strip("\n").rstrip()


def _problem(path: Path) -> str | None:
    """Why ``path`` is not a usable fragment, or ``None``."""
    if not path.is_file() or NAME.fullmatch(path.name) is None:
        return f"not named <name>.<category>.md (lower case; category one of {', '.join(CATEGORIES)})"
    try:
        text = _read(path)
    except UnicodeDecodeError:
        return "is not UTF-8"
    if not text.startswith("- ") or not text[2:].strip():
        return "must start with a list item ('- ') that says something"
    # A heading or a link definition at the margin would cut or corrupt the assembled release section.
    if any(line.strip() and not line.startswith(("- ", " ", "\t")) for line in text.split("\n")):
        return "every line must be a list item or be indented under one"
    return None


def load(root: Path) -> list[Fragment]:
    """Every pending fragment, in release order. Anything unexpected is an error, never skipped."""
    directory = root / DIRECTORY
    if not directory.is_dir():
        return []
    fragments: list[Fragment] = []
    problems: list[str] = []
    for path in sorted(directory.iterdir(), key=_order):
        # Editor and operating system droppings are hidden files; a hidden .md file is a mistake.
        if path.name == "README.md" or (path.name.startswith(".") and path.suffix != ".md"):
            continue
        problem = _problem(path)
        if problem is not None:
            problems.append(f"{DIRECTORY}/{path.name}: {problem}")
            continue
        category = path.name.split(".")[-2]
        fragments.append(Fragment(path, category, _read(path)))
    if problems:
        raise ValueError("; ".join(problems))
    return fragments


def render(fragments: Sequence[Fragment]) -> list[str]:
    """The ``###`` sections of a release, as lines; categories without an entry are left out."""
    lines: list[str] = []
    for category, title in CATEGORIES.items():
        entries = [f.text for f in fragments if f.category == category]
        if entries:
            lines += [f"### {title}", "", *entries, ""]
    return lines


def unreleased_entries(changelog: str) -> str:
    """What was written by hand under [Unreleased], where it would never be released."""
    match = _UNRELEASED.search(changelog)
    return match["body"].replace(POINTER, "").strip() if match else ""
