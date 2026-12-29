"""Fail a pull request that changes what users get without adding a changelog entry.

    python scripts/check_changelog_entry.py BASE HEAD

Compares ``HEAD`` with its merge base with ``BASE``. An entry is asked for when the change touches the package
(``src/``) or what installing it requires (``pyproject.toml``), so tests, CI, documentation and development
dependencies never ask. The version number alone does not ask either, so a release passes. Only a new file in
``.changelog.d/`` answers: editing a pending entry may be about somebody else's change, and one that a release
already holds is not new. The ``no-changelog`` label skips the whole job (``.github/workflows/changelog.yml``).
Standard library only.
"""

# ruff: noqa: S603, S607 -- the argv is fixed apart from revisions and paths git reported, and git is being driven.

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterable, Sequence

import changelog_fragments

OPT_OUT_LABEL = "no-changelog"
SOURCE = "src/"
VERSION_FILE = "src/ontolint_profile/_version.py"
PROJECT_FILE = "pyproject.toml"
CHANGELOG = "CHANGELOG.md"
# The keys of [project] that change what an installation gets or can run.
INSTALLATION = ("dependencies", "optional-dependencies", "requires-python", "scripts", "gui-scripts", "entry-points")
_VERSION_LINE = re.compile(r"^__version__ = .*$", re.M)

# path -> its content before and after the change; empty where the file does not exist
Versions = Callable[[str], tuple[str, str]]


def _is_entry(path: str) -> bool:
    directory, _, name = path.partition("/")
    return directory == changelog_fragments.DIRECTORY and changelog_fragments.NAME.fullmatch(name) is not None


def _installation(pyproject: str) -> list[object]:
    data = tomllib.loads(pyproject)
    project = data.get("project", {})
    # the last two decide how an sdist is built and what goes into the wheel
    build = [data.get("build-system"), data.get("tool", {}).get("setuptools")]
    return [project.get(key) for key in INSTALLATION] + build


def _users_can_notice(path: str, versions: Versions) -> bool:
    if path == PROJECT_FILE:
        before, after = versions(path)
        return _installation(before) != _installation(after)
    if path == VERSION_FILE:  # the schema version lives here too
        before, after = versions(path)
        return _VERSION_LINE.sub("", before) != _VERSION_LINE.sub("", after)
    return path.startswith(SOURCE)


def uncovered(changes: Iterable[tuple[str, str]], versions: Versions) -> list[str]:
    """The changed files that need an entry, given ``(status, path)`` pairs; empty when nothing is missing."""
    changes = list(changes)
    if any(status == "A" and _is_entry(path) for status, path in changes):
        return []
    return [path for _, path in changes if _users_can_notice(path, versions)]


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, encoding="utf-8", check=True).stdout


def _released(entry: str, changelog: str) -> bool:
    """Whether a release already holds ``entry`` verbatim, the rule by which ``bump_version.py`` refuses it."""
    text = entry.removeprefix("\ufeff").strip("\n").rstrip()
    return f"\n{text}\n" in f"\n{changelog}\n"


def missing_entry(base: str, head: str) -> list[str]:
    """``uncovered`` for what ``head`` changed since it left ``base``; a rename is a delete and an add."""
    start = _git("merge-base", base, head).strip()
    fields = _git("diff", "--name-status", "--no-renames", "-z", start, head, "--").split("\0")[:-1]
    changes = list(zip(fields[::2], fields[1::2], strict=True))
    status = {path: letter for letter, path in changes}
    # With rename detection, a renamed pending entry is not a new one.
    directory = changelog_fragments.DIRECTORY
    new = _git("diff", "--name-only", "--find-renames", "--diff-filter=A", "-z", start, head, "--", directory)
    added = set(new.split("\0"))
    # A branch stacked on one that was squashed and then released adds the consumed file again.
    if _git("ls-tree", "--name-only", start, "--", CHANGELOG):
        changelog = _git("show", f"{start}:{CHANGELOG}")
        added = {
            path for path in added if not (_is_entry(path) and _released(_git("show", f"{head}:{path}"), changelog))
        }
    changes = [
        ("R" if letter == "A" and _is_entry(path) and path not in added else letter, path) for letter, path in changes
    ]

    def versions(path: str) -> tuple[str, str]:
        before = "" if status[path] == "A" else _git("show", f"{start}:{path}")
        after = "" if status[path] == "D" else _git("show", f"{head}:{path}")
        return before, after

    return uncovered(changes, versions)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("base")
    parser.add_argument("head")
    args = parser.parse_args(argv)
    try:
        missing = missing_entry(args.base, args.head)
    except subprocess.CalledProcessError as error:
        print(f"error: git failed: {error.stderr.strip()}", file=sys.stderr)
        return 2
    except tomllib.TOMLDecodeError as error:
        print(f"error: cannot read {PROJECT_FILE}: {error}", file=sys.stderr)
        return 2
    if not missing:
        return 0
    print(
        f"error: {', '.join(missing)} changed without a new changelog entry.\n"
        f"Add a file to {changelog_fragments.DIRECTORY}/ (see its README). If users cannot notice the change, "
        f"or an entry already pending covers it, add the '{OPT_OUT_LABEL}' label to the pull request instead.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
