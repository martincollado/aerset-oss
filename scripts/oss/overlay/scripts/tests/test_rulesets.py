# SPDX-License-Identifier: AGPL-3.0-or-later
"""The rulesets that scripts/apply_rulesets.sh applies must match the CI and the release workflow."""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RULESETS = ROOT / ".github" / "rulesets"
GITHUB_ACTIONS_APP = 15368


def rules(name):
    data = json.loads((RULESETS / f"{name}.json").read_text())
    return data, {r["type"]: r.get("parameters", {}) for r in data["rules"]}


def ci_job_names():
    """The `name:` of every job of ci.yaml: the check-run contexts GitHub reports."""
    text = (ROOT / ".github" / "workflows" / "ci.yaml").read_text()
    jobs = text.split("\njobs:\n", 1)[1]
    names = set(re.findall(r"^    name: (.+)$", jobs, re.MULTILINE))
    # A matrix job (`Image ${{ matrix.service }} ...`) reports one check per entry under a computed
    # name, and only for the paths it watches: it is not a fixed required context.
    return {n for n in names if "${{" not in n}


def test_main_requires_every_ci_job_and_nothing_else():
    _, r = rules("main")
    checks = r["required_status_checks"]["required_status_checks"]
    assert {c["context"] for c in checks} == ci_job_names()
    assert {c["integration_id"] for c in checks} == {GITHUB_ACTIONS_APP}


def test_main_is_pr_only_squash_no_force_push_no_deletion_no_bypass():
    data, r = rules("main")
    assert data["target"] == "branch" and data["enforcement"] == "active"
    assert data["conditions"]["ref_name"]["include"] == ["~DEFAULT_BRANCH"]
    assert data["bypass_actors"] == []
    assert {"deletion", "non_fast_forward", "pull_request"} <= set(r)
    assert r["pull_request"]["allowed_merge_methods"] == ["squash"]
    assert r["pull_request"]["required_approving_review_count"] == 0


def test_release_tags_can_be_created_but_never_moved_or_deleted():
    data, r = rules("tags")
    assert data["target"] == "tag" and data["bypass_actors"] == []
    assert set(r) == {"update", "deletion", "non_fast_forward"}
    assert "creation" not in r  # the release workflow and maintainers create tags
    assert set(data["conditions"]["ref_name"]["include"]) == {"refs/tags/*-v*", "refs/tags/v*"}


def workflow_tag_patterns():
    text = (ROOT / ".github" / "workflows" / "release.yaml").read_text()
    m = re.search(r"tags: \[(.+)\]", text)
    assert m, "release.yaml has no push.tags list"
    return {p.strip().strip('"') for p in m[1].split(",")}


def test_the_tag_ruleset_covers_every_service_tag_the_release_workflow_pushes():
    assert all(p.endswith("-v*") for p in workflow_tag_patterns())


def test_the_release_workflow_listens_to_every_service_of_release_toml():
    import tomllib

    services = tomllib.loads((ROOT / "release.toml").read_text())["services"]
    assert workflow_tag_patterns() == {f"{s}-v*" for s in services}
