"""CONTRIBUTING.md states what CI runs and how to push a rebased branch; these keep both true."""

import re
import shlex
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
GUIDE = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
# The indented fences inside a list are included, without their indentation.
BASH_BLOCKS = [
    "\n" + "".join(line.removeprefix(indent) for line in body.splitlines(keepends=True))
    for indent, body in re.findall(r"^( *)```bash\n(.*?)^\1```", GUIDE, flags=re.MULTILINE | re.DOTALL)
]


def _ci_steps() -> list[str]:
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    return [step["run"].strip() for job in workflow["jobs"].values() for step in job["steps"] if "run" in step]


def test_the_guide_holds_every_command_ci_runs() -> None:
    # A step is compared whole, so a changed flag, a new line or a reordered one fails as well as a new step.
    steps = _ci_steps()
    assert len(set(steps)) >= 10  # a changed workflow layout must not leave nothing to compare
    assert [step for step in steps if not any(f"\n{step}\n" in block for block in BASH_BLOCKS)] == []


def test_every_relative_link_in_the_guide_points_to_a_file() -> None:
    targets = [t for t in re.findall(r"\]\(([^)#]+)", GUIDE) if "://" not in t]
    assert targets
    assert [target for target in targets if not (ROOT / target).is_file()] == []


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout  # noqa: S603, S607


def _commit(repository: Path, message: str) -> None:
    _git(repository, "commit", "-q", "--allow-empty", "-m", message)


@pytest.mark.parametrize("someone_else_pushed", [False, True], ids=["alone", "shared-branch"])
def test_the_documented_rebase_publishes_without_discarding_commits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, someone_else_pushed: bool
) -> None:
    # Nobody's own configuration: push.default and friends would change what the documented commands do.
    config = tmp_path / "gitconfig"
    config.write_text("[user]\nname = t\nemail = t@example.org\n[commit]\ngpgsign = false\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    block = next(b for b in BASH_BLOCKS if "git push" in b)
    commands = [shlex.split(line, comments=True) for line in block.strip().splitlines()]
    assert [command[:2] for command in commands] == [["git", "fetch"], ["git", "rebase"], ["git", "push"]]

    _git(tmp_path, "init", "-q", "--bare", "-b", "main", "origin.git")
    _git(tmp_path, "clone", "-q", "origin.git", "mine")
    mine = tmp_path / "mine"
    _commit(mine, "base")
    _git(mine, "push", "-q", "origin", "HEAD:main")
    _git(mine, "switch", "-q", "-c", "topic")
    _commit(mine, "my change")
    _git(mine, "push", "-q", "-u", "origin", "topic")
    _git(tmp_path, "clone", "-q", "--branch", "topic", "origin.git", "theirs")
    theirs = tmp_path / "theirs"
    if someone_else_pushed:
        _commit(theirs, "their change")
        _git(theirs, "push", "-q")
    _git(theirs, "switch", "-q", "main")
    _commit(theirs, "main moves")
    _git(theirs, "push", "-q")

    for command in commands[:-1]:
        _git(mine, *command[1:])
    if someone_else_pushed:
        with pytest.raises(subprocess.CalledProcessError):
            _git(mine, *commands[-1][1:])
    else:
        _git(mine, *commands[-1][1:])
    published = _git(tmp_path / "origin.git", "log", "--format=%s", "topic").splitlines()
    assert published[0] == ("their change" if someone_else_pushed else "my change")
    assert ("main moves" in published) is not someone_else_pushed
