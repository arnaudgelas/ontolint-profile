"""CONTRIBUTING.md states what CI runs and how to rebase and push a branch; these keep that true."""

import os
import re
import shlex
import subprocess
import sys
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


def test_no_documented_command_carries_a_comment() -> None:
    # zsh, the macOS default, does not read `#` as a comment at its prompt: pasted, the words become arguments.
    assert [line for block in BASH_BLOCKS for line in block.splitlines() if re.search(r"(^|\s)#", line)] == []


@pytest.mark.skipif(sys.platform == "win32", reason="the guide gives the distribution block for Linux and macOS")
def test_the_documented_distribution_check_stops_at_the_first_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `uv` is replaced by a script that records its calls and fails the metadata check.
    stubs = {
        "uv": 'echo "$*" >> "$CALLS"\ncase "$*" in *"twine check"*) exit 1 ;; esac',
        "mktemp": 'echo "$SCRATCH"',
    }
    for name, body in stubs.items():
        (tmp_path / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        (tmp_path / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("CALLS", str(tmp_path / "calls"))
    monkeypatch.setenv("SCRATCH", str(tmp_path))
    block = next(b for b in BASH_BLOCKS if "twine check" in b)

    # Without `-e`, as at a prompt: the block itself has to stop.
    result = subprocess.run(["bash", "-c", block], cwd=tmp_path, capture_output=True, check=False)  # noqa: S603, S607

    assert result.returncode != 0
    assert (tmp_path / "calls").read_text(encoding="utf-8").splitlines()[-1].startswith("run --locked twine check")


@pytest.mark.parametrize("name", ["CONTRIBUTING.md", "AGENTS.md"])
def test_every_relative_link_in_a_guide_points_to_a_file_and_a_heading(name: str) -> None:
    links = re.findall(r"\]\(([^)#]*)(?:#([^)]*))?\)", (ROOT / name).read_text(encoding="utf-8"))
    links = [(target or name, anchor) for target, anchor in links if "://" not in target]
    assert links
    assert [target for target, _ in links if not (ROOT / target).is_file()] == []
    assert [(target, anchor) for target, anchor in links if anchor and anchor not in _anchors(ROOT / target)] == []


def _anchors(path: Path) -> set[str]:
    headings = re.findall(r"^#+ (.+)$", path.read_text(encoding="utf-8"), flags=re.MULTILINE)
    return {re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-") for heading in headings}


def test_every_name_the_agent_instructions_give_is_in_the_file_they_give() -> None:
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    names = re.findall(r"`(\w+)` in\s+`(src/[\w/]+\.py)`", text)
    assert len(names) == text.count("`src/")  # a name written in another way would not be checked
    assert names
    missing = [
        (name, file) for name, file in names if not re.search(rf"\b{name}\b", (ROOT / file).read_text(encoding="utf-8"))
    ]
    assert missing == []


def test_every_step_for_an_agent_fills_a_section_of_the_template() -> None:
    text = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    template = (ROOT / ".github" / "pull_request_template.md").read_text(encoding="utf-8")
    template = re.sub(r"<!--.*?-->", "", template, flags=re.DOTALL)  # the examples have headings too
    sections = {heading.strip() for heading in re.findall(r"^#+ (.+)$", template, flags=re.MULTILINE)}
    named = re.findall(r"(?<!\*)\*([A-Z][^*\n]+)\*(?!\*)", text)
    assert len(named) >= 15
    assert [name for name in named if name not in sections] == []


def test_claude_code_reads_the_instructions_of_every_agent() -> None:
    # An import and not a symbolic link, which a clone on Windows turns into a text file.
    assert not (ROOT / "CLAUDE.md").is_symlink()
    assert (ROOT / "CLAUDE.md").read_text(encoding="utf-8").splitlines()[0] == "@AGENTS.md"


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout  # noqa: S603, S607


def _commit(repository: Path, message: str) -> None:
    _git(repository, "commit", "-q", "--allow-empty", "-m", message)


def _isolate_git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Nobody's own configuration: push.default and friends would change what the documented commands do.
    config = tmp_path / "gitconfig"
    config.write_text("[user]\nname = t\nemail = t@example.org\n[commit]\ngpgsign = false\n", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


@pytest.mark.parametrize("someone_else_pushed", [False, True], ids=["alone", "shared-branch"])
def test_the_documented_rebase_publishes_without_discarding_commits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, someone_else_pushed: bool
) -> None:
    _isolate_git(tmp_path, monkeypatch)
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


def test_the_documented_stacked_rebase_replays_only_your_commits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _isolate_git(tmp_path, monkeypatch)
    block = next(b for b in BASH_BLOCKS if "--onto" in b)
    _git(tmp_path, "init", "-q", "--bare", "-b", "main", "origin.git")
    _git(tmp_path, "clone", "-q", "origin.git", "mine")
    mine = tmp_path / "mine"
    _commit(mine, "base")
    _git(mine, "push", "-q", "origin", "HEAD:main")
    _git(mine, "switch", "-q", "-c", "other")
    _commit(mine, "their change")
    old_tip = _git(mine, "rev-parse", "HEAD").strip()
    _git(mine, "switch", "-q", "-c", "topic")
    _commit(mine, "my change")
    # The other pull request is squash-merged elsewhere; this clone has not heard of it.
    _git(tmp_path, "clone", "-q", "origin.git", "theirs")
    theirs = tmp_path / "theirs"
    _commit(theirs, "their change, squashed")
    _git(theirs, "push", "-q")

    for line in block.strip().splitlines():
        _git(mine, *shlex.split(line.replace("<old-tip>", old_tip))[1:])

    assert _git(mine, "log", "--format=%s").splitlines() == ["my change", "their change, squashed", "base"]
