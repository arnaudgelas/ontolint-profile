"""Security and structure of the CI and release workflows (parsed, not grepped)."""

import json
import re
from pathlib import Path
from typing import Any, cast

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
SHA = re.compile(r"^[0-9a-f]{40}$")


def _load(name: str) -> dict[Any, Any]:  # keys are Any: YAML 1.1 reads a bare `on` as True
    loaded = yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return cast("dict[Any, Any]", loaded)


def _triggers(workflow: dict[Any, Any]) -> dict[str, Any]:
    # YAML 1.1 parses the bare key `on` as boolean True.
    value = workflow.get("on", workflow.get(True))
    assert isinstance(value, dict)
    return cast("dict[str, Any]", value)


def _steps(job: dict[str, Any]) -> list[dict[str, Any]]:
    return list(job.get("steps", []))


def _all_workflows() -> list[str]:
    return sorted(p.name for p in WORKFLOWS.glob("*.yml"))


CI = _load("ci.yml")
RELEASE = _load("release.yml")


def test_expected_workflows_exist() -> None:
    assert {"ci.yml", "release.yml"} <= set(_all_workflows())


@pytest.mark.parametrize("name", _all_workflows())
def test_every_action_is_pinned_to_a_commit_sha(name: str) -> None:
    workflow = _load(name)
    for job_name, job in workflow["jobs"].items():
        for step in _steps(job):
            uses = step.get("uses")
            if uses is None or uses.startswith("./"):
                continue
            _, _, ref = uses.partition("@")
            assert SHA.match(ref), f"{name}:{job_name} uses {uses} without a full commit SHA"


@pytest.mark.parametrize("name", _all_workflows())
def test_default_token_permissions_are_none_or_read_only(name: str) -> None:
    permissions = _load(name).get("permissions")
    assert permissions in ({}, {"contents": "read"}), f"{name} needs restrictive top-level permissions"


@pytest.mark.parametrize("name", _all_workflows())
def test_no_dangerous_triggers(name: str) -> None:
    triggers = _triggers(_load(name))
    assert "pull_request_target" not in triggers
    assert "workflow_run" not in triggers


@pytest.mark.parametrize("name", _all_workflows())
def test_checkouts_do_not_persist_credentials(name: str) -> None:
    for job in _load(name)["jobs"].values():
        for step in _steps(job):
            if str(step.get("uses", "")).startswith("actions/checkout@"):
                assert step.get("with", {}).get("persist-credentials") is False


@pytest.mark.parametrize("name", _all_workflows())
def test_untrusted_github_context_is_not_interpolated_into_shell(name: str) -> None:
    risky = re.compile(r"\$\{\{\s*(github\.(ref_name|head_ref|event\.[\w.]*)|inputs\.[\w-]+)\s*\}\}")
    for job_name, job in _load(name)["jobs"].items():
        for step in _steps(job):
            assert not risky.search(str(step.get("run", ""))), f"{name}:{job_name} interpolates context into run:"


@pytest.mark.parametrize("name", _all_workflows())
def test_no_long_lived_secrets_are_used_to_publish(name: str) -> None:
    text = (WORKFLOWS / name).read_text(encoding="utf-8")
    assert "PYPI_API_TOKEN" not in text
    assert "password:" not in text
    assert "secrets.PYPI" not in text
    assert "TWINE_PASSWORD" not in text


def test_ci_runs_on_push_pull_request_and_can_be_reused() -> None:
    triggers = _triggers(CI)
    assert {"push", "pull_request", "workflow_call"} <= set(triggers)


def test_ci_runs_the_full_check_chain() -> None:
    text = (WORKFLOWS / "ci.yml").read_text(encoding="utf-8")
    for command in (
        "ruff format --check",
        "ruff check",
        "pyright",
        "mypy",
        "mypy --platform win32",
        "pytest -n auto -W error",
        "twine check --strict",
    ):
        assert command in text, f"CI is missing: {command}"
    assert "--locked" in text  # the lockfile must be honoured, never silently updated


def test_release_triggers_on_version_tags_and_manual_dispatch_only() -> None:
    triggers = _triggers(RELEASE)
    assert set(triggers) == {"push", "workflow_dispatch"}
    assert triggers["push"] == {"tags": ["v*"]} or "tags" in triggers["push"]
    assert "branches" not in triggers["push"]


def test_release_is_gated_on_verification_and_the_ci_checks() -> None:
    jobs = RELEASE["jobs"]
    assert "verify" in jobs
    assert str(jobs["checks"].get("uses", "")).endswith("ci.yml")
    assert {"verify", "checks"} <= set(jobs["build"]["needs"])


def test_verification_checks_the_tag_and_that_the_commit_is_on_main() -> None:
    steps = " ".join(str(s.get("run", "")) for s in _steps(RELEASE["jobs"]["verify"]))
    assert "release_check.py verify" in steps
    assert "merge-base --is-ancestor" in steps
    assert "origin/main" in steps


def test_only_publishing_jobs_can_mint_oidc_tokens() -> None:
    for name, job in RELEASE["jobs"].items():
        permissions = job.get("permissions", {})
        if "id-token" in permissions:
            assert name in {"publish-pypi", "publish-testpypi"}
            assert permissions["id-token"] == "write"
            assert permissions.get("contents", "none") in {"none", "read"}


def test_pypi_publishing_uses_trusted_publishing_with_a_protected_environment() -> None:
    job = RELEASE["jobs"]["publish-pypi"]
    assert job["environment"]["name"] == "pypi"
    assert job["permissions"]["id-token"] == "write"
    assert "build" in job["needs"]
    publish = [s for s in _steps(job) if str(s.get("uses", "")).startswith("pypa/gh-action-pypi-publish@")]
    assert len(publish) == 1
    assert "password" not in publish[0].get("with", {})


def test_testpypi_is_manual_only_and_uses_its_own_environment() -> None:
    job = RELEASE["jobs"]["publish-testpypi"]
    assert job["environment"]["name"] == "testpypi"
    assert "workflow_dispatch" in str(job.get("if", ""))
    publish = next(s for s in _steps(job) if str(s.get("uses", "")).startswith("pypa/gh-action-pypi-publish@"))
    assert publish["with"]["repository-url"] == "https://test.pypi.org/legacy/"


def _runs(condition: str, event: str, ref: str) -> bool:
    """Evaluate the small subset of the expression language the release conditions use: ``&&`` of comparisons."""
    ref_type = "tag" if ref.startswith("refs/tags/") else "branch"
    context = {"github.event_name": event, "github.ref_type": ref_type, "github.ref": ref}
    for clause in (c.strip() for c in condition.split("&&")):
        if match := re.fullmatch(r"([\w.]+) == '([^']*)'", clause):
            holds = context[match.group(1)] == match.group(2)
        elif match := re.fullmatch(r"startsWith\(([\w.]+), '([^']*)'\)", clause):
            holds = context[match.group(1)].startswith(match.group(2))
        else:
            raise AssertionError(f"condition clause {clause!r} is outside the subset this test understands")
        if not holds:
            return False
    return True


TRIGGERS = [
    ("push", "refs/tags/v1.2.3"),
    ("push", "refs/tags/vx"),
    ("workflow_dispatch", "refs/heads/main"),
    ("workflow_dispatch", "refs/heads/feature"),
    ("workflow_dispatch", "refs/tags/v1.2.3"),  # the Actions UI lets you run a workflow on a tag
]


@pytest.mark.parametrize(("event", "ref"), TRIGGERS)
def test_pypi_and_the_github_release_run_for_a_pushed_version_tag_and_nothing_else(event: str, ref: str) -> None:
    expected = event == "push" and ref.startswith("refs/tags/v")
    for name in ("publish-pypi", "github-release"):
        assert _runs(str(RELEASE["jobs"][name]["if"]), event, ref) is expected, f"{name} on {event} {ref}"


@pytest.mark.parametrize(("event", "ref"), TRIGGERS)
def test_testpypi_runs_for_a_manual_run_and_never_for_a_tag_push(event: str, ref: str) -> None:
    assert _runs(str(RELEASE["jobs"]["publish-testpypi"]["if"]), event, ref) is (event == "workflow_dispatch")


def test_a_run_never_reaches_both_indexes() -> None:
    for event, ref in TRIGGERS:
        both = [_runs(str(RELEASE["jobs"][name]["if"]), event, ref) for name in ("publish-pypi", "publish-testpypi")]
        assert sum(both) <= 1, f"{event} {ref} would publish to both indexes"


def test_only_the_pypi_job_uses_the_pypi_environment() -> None:
    environments = {
        name: job["environment"]["name"] if isinstance(job["environment"], dict) else job["environment"]
        for name, job in RELEASE["jobs"].items()
        if "environment" in job
    }
    assert environments == {"publish-testpypi": "testpypi", "publish-pypi": "pypi"}


def test_every_job_that_can_publish_depends_on_the_build_and_so_on_verification_and_the_checks() -> None:
    jobs = RELEASE["jobs"]

    def ancestors(name: str) -> set[str]:
        needs = jobs[name].get("needs", [])
        direct = {needs} if isinstance(needs, str) else set(needs)
        return direct.union(*(ancestors(n) for n in direct)) if direct else set()

    for name in ("publish-pypi", "publish-testpypi", "github-release"):
        assert {"build", "verify", "checks"} <= ancestors(name), name


def test_release_builds_do_not_restore_a_dependency_cache() -> None:
    for name, job in RELEASE["jobs"].items():
        for step in _steps(job):
            if str(step.get("uses", "")).startswith("astral-sh/setup-uv@"):
                assert step["with"]["enable-cache"] is False, f"{name}: a cache could carry code into the artifacts"


def test_artifacts_are_built_once_and_published_unchanged() -> None:
    jobs = RELEASE["jobs"]
    builds = [n for n, j in jobs.items() if any("uv build" in str(s.get("run", "")) for s in _steps(j))]
    assert builds == ["build"]
    for name in ("publish-pypi", "publish-testpypi", "github-release"):
        uses = [str(s.get("uses", "")) for s in _steps(jobs[name])]
        assert any(u.startswith("actions/download-artifact@") for u in uses), name


def test_build_job_validates_and_smoke_tests_the_artifacts() -> None:
    text = " ".join(str(s.get("run", "")) for s in _steps(RELEASE["jobs"]["build"]))
    assert "twine check --strict" in text
    assert "--version" in text


def test_build_job_runs_the_tests_from_the_sdist() -> None:
    # MANIFEST.in decides what the sdist holds; only running the tests there shows that it is enough.
    step = next(s for s in _steps(CI["jobs"]["build"]) if "sdist" in str(s.get("name", "")))
    assert "tar -xzf dist/*.tar.gz" in step["run"]
    assert "-m pytest" in step["run"]


def test_github_release_is_created_after_pypi_with_notes_from_the_changelog() -> None:
    job = RELEASE["jobs"]["github-release"]
    assert "publish-pypi" in job["needs"]
    assert job["permissions"]["contents"] == "write"
    text = " ".join(str(s.get("run", "")) for s in _steps(job))
    assert "release_check.py notes" in text
    assert "gh release create" in text
    assert "--verify-tag" in text


def test_concurrent_releases_of_the_same_ref_are_not_cancelled() -> None:
    concurrency = RELEASE["concurrency"]
    assert concurrency["cancel-in-progress"] is False


def test_a_rehearsal_cannot_displace_a_queued_release() -> None:
    # A queued run is replaced by a newer run of the same group, so the group must tell refs apart.
    assert "github.ref" in RELEASE["concurrency"]["group"]


def test_dependabot_keeps_the_pinned_actions_current() -> None:
    config = yaml.safe_load((ROOT / ".github" / "dependabot.yml").read_text(encoding="utf-8"))
    ecosystems = {u["package-ecosystem"] for u in config["updates"]}
    assert {"github-actions", "uv"} <= ecosystems


def test_release_documentation_covers_the_manual_setup() -> None:
    text = (ROOT / "docs" / "releasing.md").read_text(encoding="utf-8").lower()
    for required in ("trusted publisher", "pending publisher", "environment", "testpypi", "release.yml", "yank"):
        assert required in text, f"docs/releasing.md should mention {required!r}"


DOC = (ROOT / "docs" / "releasing.md").read_text(encoding="utf-8")


def _json_bodies() -> list[Any]:
    """Every JSON request body in the admin procedure: a heredoc that follows ``--input -``."""
    bodies = re.findall(r"--input - <<'?EOF'?\n(.*?)\nEOF", DOC, flags=re.DOTALL)
    return [json.loads(b.replace("$ME", "1")) for b in bodies]


def test_every_json_body_in_the_admin_procedure_parses() -> None:
    assert len(_json_bodies()) == 4  # pypi environment, two tag rulesets, main ruleset


def test_the_documented_required_checks_are_the_job_names_ci_reports() -> None:
    reported: set[str] = set()
    for job in CI["jobs"].values():
        name = str(job["name"])
        if "${{ matrix.os }}" in name:
            reported |= {name.replace("${{ matrix.os }}", os) for os in job["strategy"]["matrix"]["os"]}
        else:
            reported.add(name)
    main = next(b for b in _json_bodies() if b.get("name") == "main")
    rule = next(r for r in main["rules"] if r["type"] == "required_status_checks")
    required = {c["context"] for c in rule["parameters"]["required_status_checks"]}
    assert required == reported
    # a count in the prose goes stale when a check is added
    assert not re.search(r"\b(one|two|three|four|five|six|seven|eight|nine|\d+) (required )?checks\b", DOC)


def test_the_documented_environments_are_the_ones_the_workflow_uses() -> None:
    used = {j["environment"]["name"] for j in RELEASE["jobs"].values() if "environment" in j}
    for name in used:
        assert f"environments/{name}" in DOC
        assert f"`{name}`" in DOC


def test_the_tag_rules_leave_no_bypass_on_the_rules_that_protect_published_tags() -> None:
    protect = next(b for b in _json_bodies() if b.get("name") == "release-tags")
    assert protect["bypass_actors"] == []
    assert {r["type"] for r in protect["rules"]} == {"deletion", "update"}
    assert protect["conditions"]["ref_name"]["include"] == ["refs/tags/v*"]


def test_the_reviewer_cannot_be_locked_out_by_self_review_prevention() -> None:
    env = next(b for b in _json_bodies() if "reviewers" in b)
    assert env["prevent_self_review"] is False  # the owner is the only maintainer
    assert env["deployment_branch_policy"] == {"protected_branches": False, "custom_branch_policies": True}
