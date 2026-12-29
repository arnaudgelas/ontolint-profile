"""Release gate: the tag, the package version and the changelog must agree, with no entry left pending.

Used by the release workflow and runnable locally::

    python scripts/release_check.py verify v0.1.0      # exit 1 with an explanation on mismatch
    python scripts/release_check.py notes v0.1.0       # the changelog section, for the release page
    python scripts/release_check.py prerelease v0.1.0  # "true" or "false"
    python scripts/release_check.py version            # the package version

Standard library only, so it can run before any dependency is installed.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections.abc import Sequence
from pathlib import Path

import changelog_fragments

_TAG = re.compile(r"v(\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?)")
_PRERELEASE = re.compile(r"\d+\.\d+\.\d+(?:a|b|rc)\d+")
_VERSION_ASSIGNMENT = re.compile(r'^__version__\s*=\s*"([^"]+)"\s*$', re.MULTILINE)
_LINK_DEFINITION = re.compile(r"^\[[^\]]+\]:\s")
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_SECTION_HEADER = re.compile(r"^## \[")


def version_from_tag(tag: str) -> str:
    """Return the PEP 440 version for a release tag such as ``v1.2.3`` or ``v1.2.3rc1``."""
    match = _TAG.fullmatch(tag)
    if match is None:
        raise ValueError(f"tag {tag!r} is not a release tag (expected vMAJOR.MINOR.PATCH, optionally aN, bN or rcN)")
    return match.group(1)


def is_prerelease(version: str) -> bool:
    return _PRERELEASE.fullmatch(version) is not None


def package_version(root: Path) -> str:
    text = (root / "src" / "ontolint_profile" / "_version.py").read_text(encoding="utf-8")
    match = _VERSION_ASSIGNMENT.search(text)
    if match is None:
        raise ValueError("could not find __version__ in src/ontolint_profile/_version.py")
    return match.group(1)


def _section(changelog: str, version: str) -> tuple[str, str] | None:
    """Return (header line, body) of the changelog section for ``version``."""
    header = re.compile(rf"^## \[{re.escape(version)}\](?!\S)")
    lines = changelog.splitlines()
    for index, line in enumerate(lines):
        if header.match(line):
            body: list[str] = []
            for following in lines[index + 1 :]:
                if _SECTION_HEADER.match(following):
                    break
                if not _LINK_DEFINITION.match(following):
                    body.append(following)
            return line, "\n".join(body).strip()
    return None


def release_notes(changelog: str, version: str) -> str:
    """The body of the changelog section for ``version``, without link definitions."""
    section = _section(changelog, version)
    if section is None:
        raise ValueError(f"CHANGELOG.md has no section for version {version}")
    return section[1]


def verify(tag: str, version: str, changelog: str, pending: Sequence[str] = ()) -> list[str]:
    """Return every reason this tag must not be released; an empty list means it may."""
    try:
        tag_version = version_from_tag(tag)
    except ValueError as error:
        return [str(error)]
    errors: list[str] = []
    if tag_version != version:
        errors.append(f"tag {tag} (version {tag_version}) does not match the package version {version}")
    # A pre-release leaves the entries for the final version. A final release must include every one:
    # a file still here describes a change that is in the tag but not in its notes.
    if not is_prerelease(tag_version):
        if pending:
            errors.append(f"changelog entries are not in the release section yet: {', '.join(pending)}")
        if changelog_fragments.unreleased_entries(changelog):
            errors.append("CHANGELOG.md has entries under [Unreleased]")
    section = _section(changelog, tag_version)
    if section is None:
        errors.append(f"CHANGELOG.md has no section for version {tag_version}")
        return errors
    header, body = section
    if not _DATE.search(header.partition("]")[2]):
        errors.append(f"CHANGELOG.md section for {tag_version} has no release date (expected '## [x] - YYYY-MM-DD')")
    if not body:
        errors.append(f"CHANGELOG.md section for {tag_version} is empty")
    return errors


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="release_check")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("verify", "notes", "prerelease"):
        commands.add_parser(name).add_argument("tag")
    commands.add_parser("version")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = Path(__file__).resolve().parent.parent
    try:
        if args.command == "version":
            print(package_version(root))
        elif args.command == "prerelease":
            print("true" if is_prerelease(version_from_tag(args.tag)) else "false")
        elif args.command == "notes":
            print(release_notes((root / "CHANGELOG.md").read_text(encoding="utf-8"), version_from_tag(args.tag)))
        else:
            pending = [f.path.name for f in changelog_fragments.load(root)]
            changelog = (root / "CHANGELOG.md").read_text(encoding="utf-8")
            errors = verify(args.tag, package_version(root), changelog, pending)
            if errors:
                for error in errors:
                    print(f"error: {error}", file=sys.stderr)
                return 1
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
