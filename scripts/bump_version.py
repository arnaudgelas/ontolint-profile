"""Bump the ontolint-profile version and assemble the changelog entry; edit files only.

    uv run python scripts/bump_version.py {major|minor|patch|X.Y.Z} [--dry-run] [--no-changelog]

The version is written in one place, ``src/ontolint_profile/_version.py``; ``pyproject.toml`` reads it
dynamically and ``uv.lock`` does not record it, so those are never touched. The script adds a section to
``CHANGELOG.md`` (above the newest release) built from the files in ``.changelog.d/``, adds its link
definition and deletes those files. The result satisfies ``scripts/release_check.py``, which the release
workflow runs.

It never commits, tags or pushes: review the diff, then commit and tag yourself. Pushing the tag starts the
release (see ``docs/releasing.md``). Only final ``X.Y.Z`` versions are produced; for a pre-release, edit
``_version.py`` and the changelog by hand (``1.0.0rc1``).
"""

# ruff: noqa: S603, S607 -- every subprocess call has a fixed argv: git is the tool being driven.

from __future__ import annotations

import argparse
import io
import re
import subprocess
import sys
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, cast

import changelog_fragments

VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")
VERSION_LINE = re.compile(r'^__version__ = "([^"]+)"$', re.MULTILINE)
VERSION_FILE = Path("src/ontolint_profile/_version.py")
RELEASE_HEADING = re.compile(r"^## \[\d+\.\d+\.\d+\]", re.MULTILINE)
LINK_DEFINITION = re.compile(r"^\[\d+\.\d+\.\d+\]: ", re.MULTILINE)
# A pre-release section is written by hand and leaves the files in place for the final release.
PRERELEASE_SECTION = re.compile(
    r"^## \[\d+\.\d+\.\d+(?:a|b|rc)\d+\].*?(?=^## |^\[\d+\.\d+\.\d+[^\]\n]*\]:\s|\Z)", re.M | re.S
)
CHANGELOG_HEADER = "# Changelog\n\nAll notable changes to ontolint-profile, assembled from `.changelog.d/`.\n"

Version = tuple[int, int, int]


class BumpError(Exception):
    """The bump cannot be performed; the message tells the user what to change."""


def parse_version(text: str) -> Version:
    """Return ``(major, minor, patch)`` for a plain ``X.Y.Z``; pre-release and local parts are refused."""
    match = VERSION.fullmatch(text)
    if match is None:
        raise BumpError(f"{text!r} is not a version of the form X.Y.Z")
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def format_version(version: Version) -> str:
    return ".".join(str(part) for part in version)


def next_version(current: Version, request: str) -> Version:
    """Resolve ``major``/``minor``/``patch`` or an explicit ``X.Y.Z``; it must be greater than ``current``."""
    major, minor, patch = current
    steps: dict[str, Version] = {
        "major": (major + 1, 0, 0),
        "minor": (major, minor + 1, 0),
        "patch": (major, minor, patch + 1),
    }
    new = steps[request] if request in steps else parse_version(request)
    if new <= current:
        raise BumpError(f"the new version {format_version(new)} must be greater than {format_version(current)}")
    return new


def _pyproject(root: Path) -> dict[str, object]:
    try:
        return tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise BumpError(f"cannot read pyproject.toml: {error}") from error


def _table(value: object) -> dict[str, Any]:
    """``value`` if it is a TOML table, else an empty one."""
    return cast("dict[str, Any]", value) if isinstance(value, dict) else {}


def read_version(root: Path) -> Version:
    """The version in ``_version.py``; ``pyproject.toml`` must take it from there, not repeat it."""
    project = _pyproject(root).get("project")
    if isinstance(project, dict) and "version" in project:
        raise BumpError("pyproject.toml sets a static version; it must be dynamic and read from _version.py")
    found = VERSION_LINE.findall((root / VERSION_FILE).read_text(encoding="utf-8"))
    if len(found) != 1:
        raise BumpError(f"expected exactly one __version__ line in {VERSION_FILE}, found {len(found)}")
    return parse_version(found[0])


def repository_url(root: Path) -> str:
    """The project homepage from ``[project.urls]``, used to build the changelog link definitions."""
    project = _pyproject(root).get("project")
    homepage = _table(_table(project).get("urls")).get("Homepage")
    if not isinstance(homepage, str) or not homepage.startswith("https://"):
        raise BumpError("pyproject.toml needs an https [project.urls] Homepage to build the changelog links")
    return homepage.rstrip("/")


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        raise BumpError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def render_section(version: Version, when: date, fragments: Sequence[changelog_fragments.Fragment]) -> str:
    """One ``## [X.Y.Z] - date`` section, grouped by category."""
    lines = [f"## [{format_version(version)}] - {when.isoformat()}", ""]
    lines += changelog_fragments.render(fragments) or ["No notable changes.", ""]
    return "\n".join(lines).rstrip("\n") + "\n"


def _insert_section(existing: str, section: str) -> str:
    """Put ``section`` above the newest release, or after everything but the link definitions."""
    heading = RELEASE_HEADING.search(existing)
    if heading is not None:
        return f"{existing[: heading.start()]}{section}\n{existing[heading.start() :]}"
    links = LINK_DEFINITION.search(existing)
    cut = links.start() if links is not None else len(existing)
    return f"{existing[:cut].rstrip()}\n\n{section}\n{existing[cut:]}"


def _insert_link(text: str, definition: str) -> str:
    """Add the link definition above the others (newest first), or at the end when there are none."""
    links = LINK_DEFINITION.search(text)
    if links is not None:
        return f"{text[: links.start()]}{definition}\n{text[links.start() :]}"
    return f"{text.rstrip()}\n\n{definition}\n"


def build_changelog(
    root: Path, new: Version, today: date, fragments: Sequence[changelog_fragments.Fragment]
) -> tuple[str, str]:
    """The new ``CHANGELOG.md`` text and the section that was added to it."""
    path = root / "CHANGELOG.md"
    version = format_version(new)
    section = render_section(new, today, fragments)
    definition = f"[{version}]: {repository_url(root)}/releases/tag/v{version}"
    existing = path.read_text(encoding="utf-8") if path.exists() else CHANGELOG_HEADER
    if re.search(rf"^## \[{re.escape(version)}\]", existing, re.MULTILINE):
        raise BumpError(f"CHANGELOG.md already has a section for {version}")
    if changelog_fragments.unreleased_entries(existing):
        raise BumpError("CHANGELOG.md has entries under [Unreleased]; move them to files in .changelog.d/")
    # A stacked branch that is squash-merged after a release brings back files that release had consumed.
    # Verbatim only, so an entry that was reworded in CHANGELOG.md is not recognised.
    finals = f"\n{PRERELEASE_SECTION.sub('', existing)}\n"
    released = [f.path.name for f in fragments if f"\n{f.text}\n" in finals]
    if released:
        names = ", ".join(released)
        raise BumpError(f"already in CHANGELOG.md, delete these files (or reword, if the change is new): {names}")
    return _insert_link(_insert_section(existing, section), definition), section


@dataclass(frozen=True)
class Plan:
    old: Version
    new: Version
    files: dict[Path, str]  # path -> new content
    section: str  # the changelog section being added; empty with --no-changelog
    consumed: tuple[Path, ...] = ()  # fragments that the section replaces


def plan_bump(root: Path, request: str, today: date, *, changelog: bool = True) -> Plan:
    """Compute every edit without touching the disk."""
    old = read_version(root)
    new = next_version(old, request)
    version_file = root / VERSION_FILE
    text = version_file.read_text(encoding="utf-8")
    files = {version_file: VERSION_LINE.sub(f'__version__ = "{format_version(new)}"', text, count=1)}
    if not changelog:
        return Plan(old, new, files, "")
    try:
        fragments = changelog_fragments.load(root)
    except ValueError as error:
        raise BumpError(str(error)) from error
    files[root / "CHANGELOG.md"], section = build_changelog(root, new, today, fragments)
    return Plan(old, new, files, section, tuple(f.path for f in fragments))


def require_clean_tree(root: Path) -> None:
    dirty = _git(root, "status", "--porcelain", "--untracked-files=no").strip()
    if dirty:
        raise BumpError("the working tree has uncommitted changes to tracked files; commit or stash them first")


def require_tracked(root: Path, fragments: Sequence[Path]) -> None:
    """An untracked or ignored fragment would be released and then deleted, with no copy in git."""
    tracked = set(_git(root, "ls-files", "-z", "--", changelog_fragments.DIRECTORY).split("\0"))
    untracked = [name for p in fragments if (name := p.relative_to(root).as_posix()) not in tracked]
    if untracked:
        raise BumpError(f"untracked changelog entries, commit or remove them first: {', '.join(untracked)}")


def apply(
    root: Path, request: str, *, today: date | None = None, dry_run: bool = False, changelog: bool = True
) -> Plan:
    """Validate, then write the edits (unless ``dry_run``); nothing is deleted that git does not hold."""
    require_clean_tree(root)
    plan = plan_bump(root, request, today or date.today(), changelog=changelog)
    if not dry_run:
        require_tracked(root, plan.consumed)  # not for a preview, which deletes nothing
        for path, content in plan.files.items():
            path.write_text(content, encoding="utf-8")
        for path in plan.consumed:
            path.unlink()
    return plan


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("version", help="major, minor, patch or an explicit X.Y.Z greater than the current one")
    parser.add_argument("--dry-run", action="store_true", help="show what would change and write nothing")
    parser.add_argument("--no-changelog", action="store_true", help="leave CHANGELOG.md alone")
    args = parser.parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):
        # An entry may hold characters a Windows pipe cannot encode. typeshed leaves the buffer type of stdout open.
        sys.stdout.reconfigure(errors="replace")  # pyright: ignore[reportUnknownMemberType]
    root = Path(__file__).resolve().parent.parent
    try:
        plan = apply(root, args.version, dry_run=args.dry_run, changelog=not args.no_changelog)
    except BumpError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    new = format_version(plan.new)
    print(f"{format_version(plan.old)} -> {new}; {'would change' if args.dry_run else 'changed'}:")
    for path in plan.files:
        print(f"  {path.relative_to(root)}")
    for path in plan.consumed:
        print(f"  {path.relative_to(root)} ({'would be ' if args.dry_run else ''}deleted)")
    if args.dry_run and plan.section:
        print(f"\nChangelog section that would be added:\n\n{plan.section}")
    if not args.dry_run:
        print("Refresh the installed metadata so the tests see it: uv sync --reinstall-package ontolint-profile")
        print(f"Review with git diff, then: git commit -am 'chore: release {new}'")
        print(f'Then tag: git tag -a v{new} -m "ontolint-profile {new}"')
        print("Pushing the tag starts the release (see docs/releasing.md); nothing was committed, tagged or pushed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
