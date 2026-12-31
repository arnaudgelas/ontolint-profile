"""Fail unless the installed pyshacl and rdflib are the end of the supported range that was asked for.

    python scripts/check_dependency_range.py lowest
    python scripts/check_dependency_range.py highest

CI installs each end over the locked environment. ``lowest`` is exact. ``highest`` accepts any version in the range that
is not older than the locked one: which one is newest is known only to the package index. It catches an environment that
was left at an older lower bound, not a resolver that missed a release newer than the lock.
"""

from __future__ import annotations

import sys
import tomllib
from importlib.metadata import version
from pathlib import Path
from typing import Any

from packaging.requirements import Requirement
from packaging.version import Version

ROOT = Path(__file__).resolve().parent.parent
LIBRARIES = ("pyshacl", "rdflib")


def problems(end: str, project: dict[str, Any], lock: dict[str, Any], installed: dict[str, str]) -> list[str]:
    """What is wrong with ``installed`` as the ``end`` of the range in ``project``."""
    required = {r.name: r for r in map(Requirement, project["project"]["dependencies"])}
    locked = {p["name"]: p["version"] for p in lock["package"] if "version" in p}
    out: list[str] = []
    for name in LIBRARIES:
        found = Version(installed[name])
        specifier = required[name].specifier
        lowest = [Version(s.version) for s in specifier if s.operator == ">="]
        if found not in specifier:
            out.append(f"{name} {found} is outside {specifier}")
        elif end == "lowest" and [found] != lowest:
            out.append(f"{name} {found} is not the lower bound of {specifier}")
        elif end == "highest" and found < Version(locked[name]):
            out.append(f"{name} {found} is older than the locked {locked[name]}")
    return out


def main() -> int:
    """Command line entry point."""
    if sys.argv[1:] not in (["lowest"], ["highest"]):
        print("usage: check_dependency_range.py lowest|highest", file=sys.stderr)
        return 2
    project, lock = (tomllib.loads((ROOT / name).read_text(encoding="utf-8")) for name in ("pyproject.toml", "uv.lock"))
    installed = {name: version(name) for name in LIBRARIES}
    print(f"{sys.argv[1]}: {', '.join(f'{name} {found}' for name, found in installed.items())}")
    found = problems(sys.argv[1], project, lock, installed)
    for problem in found:
        print(problem, file=sys.stderr)
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
