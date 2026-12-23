"""Rules of the auto-merge workflow (ADR-039): only trivial docs pull requests."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "actions" / "automerge" / "automerge.py"
_spec = importlib.util.spec_from_file_location("automerge", SCRIPT)
automerge = importlib.util.module_from_spec(_spec)
sys.modules["automerge"] = automerge  # dataclasses look the module up
_spec.loader.exec_module(automerge)

REPO = {"full_name": "tombo92/Homeserver"}


def pr(**over):
    base = {
        "user": {"login": "tombo92"},
        "draft": False,
        "head": {"repo": REPO, "sha": "abc"},
        "base": {"repo": REPO, "ref": "main"},
        "mergeable": True,
        "mergeable_state": "clean",
    }
    base.update(over)
    return base


def files(*names, status="modified", lines=3):
    return [{"filename": n, "status": status, "additions": lines, "deletions": 0} for n in names]


def run(name, conclusion="success", status="completed", id_=1):
    return {"name": name, "status": status, "conclusion": conclusion, "id": id_}


GATE = run("Automerge-Prüfung", id_=10)


@pytest.mark.parametrize("path", [
    "docs/operations/runbook-backup.md",
    "docs/decisions/adr/README.md",
    "README.md",
    "Superlike/static/README.md",
    "CHANGELOG.md",
])
def test_docs_are_allowed(path):
    assert automerge.judge_pull(pr(), files(path), "main").hard == []


@pytest.mark.parametrize("path", [
    "docs/decisions/adr/039-automerge.md",      # a decision: Tom merges
    "CLAUDE.md",                                # agent rules
    "modules/superlike/CLAUDE.md",
    ".github/workflows/ci.yml",
    ".github/copilot-instructions.md",
    ".claude/agents/x.md",
    ".ai-toolchain",                            # submodule pointer
    "modules/physics",                          # Bob pin: needs a release
    "energy",
    "deploy/webhook_updater.py",
    "server/main.py",                           # code, even "just a typo"
    "projects.yaml",
    "docker/nginx.conf",
    "docs/architecture/diagram.png",
    "docs/update_context.py",
    "web/index.html",
])
def test_everything_else_is_refused(path):
    assert automerge.judge_pull(pr(), files(path), "main").hard


def test_deletions_and_renames_are_refused():
    assert automerge.judge_pull(pr(), files("README.md", status="removed"), "main").hard
    assert automerge.judge_pull(pr(), files("docs/a.md", status="renamed"), "main").hard


def test_size_limits():
    many = files(*(f"docs/f{i}.md" for i in range(automerge.MAX_FILES + 1)))
    assert automerge.judge_pull(pr(), many, "main").hard
    big = files("docs/a.md", lines=automerge.MAX_LINES + 1)
    assert automerge.judge_pull(pr(), big, "main").hard


@pytest.mark.parametrize("over", [
    {"user": {"login": "dependabot[bot]"}},
    {"user": {"login": "github-actions[bot]"}},
    {"draft": True},
    {"head": {"repo": {"full_name": "someone/Homeserver"}, "sha": "abc"}},
    {"head": {"repo": None, "sha": "abc"}},
    {"base": {"repo": REPO, "ref": "develop"}},
])
def test_author_fork_draft_and_base(over):
    assert automerge.judge_pull(pr(**over), files("README.md"), "main").hard


def test_green_and_fresh_is_mergeable():
    v = automerge.judge_state(pr(), 0, [GATE, run("Unit tests", id_=5)], {"total_count": 0})
    assert v.ok


def test_no_gate_check_means_no_merge():
    assert automerge.judge_state(pr(), 0, [run("Unit tests")], {"total_count": 0}).soft


def test_latest_gate_run_counts():
    old_skip = run("Automerge-Prüfung", conclusion="skipped", id_=3)
    assert automerge.judge_state(pr(), 0, [old_skip, GATE], {}).ok
    newer_fail = run("Automerge-Prüfung", conclusion="failure", id_=11)
    assert automerge.judge_state(pr(), 0, [GATE, newer_fail], {}).soft


@pytest.mark.parametrize("checks,status", [
    ([GATE, run("E2E", status="in_progress", conclusion=None)], {}),
    ([GATE, run("Lint", conclusion="failure")], {}),
    ([GATE, run("Lint", conclusion="cancelled")], {}),
    ([GATE], {"total_count": 1, "state": "pending"}),
])
def test_running_or_red_checks_wait(checks, status):
    assert automerge.judge_state(pr(), 0, checks, status).soft


def test_behind_main_or_conflicts_wait():
    assert automerge.judge_state(pr(), 2, [GATE], {}).soft
    assert automerge.judge_state(pr(mergeable_state="dirty", mergeable=False), 0, [GATE], {}).soft
    assert automerge.judge_state(pr(mergeable=None, mergeable_state="unknown"), 0, [GATE], {}).soft


def test_merger_ignores_its_own_job():
    own = run("Automerge", status="in_progress", conclusion=None, id_=99)
    assert automerge.judge_state(pr(), 0, [GATE, own], {}).ok


class FakeGitHub:
    """Answers the few API calls run_merge makes, records the writes."""

    def __init__(self, repo, token, *, changed, runs):
        self.changed, self.runs, self.writes = changed, runs, []

    def call(self, method, path, body=None):
        if method != "GET":
            self.writes.append((method, path, body))
            return None
        if path.startswith("https://"):
            return {"default_branch": "main"}
        if path.startswith("pulls/7"):
            return pr(number=7)
        if path.startswith("compare/"):
            return {"behind_by": 0}
        if path.endswith("/status"):
            return {"total_count": 0}
        raise AssertionError(path)

    def pages(self, path, key=None, limit=5):
        if path.startswith("pulls?"):
            return [{"number": 7, "labels": [{"name": "automerge"}]}]
        if path.startswith("pulls/7/files"):
            return self.changed
        if "check-runs" in path:
            return self.runs
        raise AssertionError(path)


def _run_merge(monkeypatch, **kw):
    fake = {}

    def factory(repo, token):
        fake["gh"] = FakeGitHub(repo, token, **kw)
        return fake["gh"]

    monkeypatch.setenv("GITHUB_REPOSITORY", "tombo92/Homeserver")
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    monkeypatch.delenv("AUTOMERGE_DRY_RUN", raising=False)
    monkeypatch.setattr(automerge, "GitHub", factory)
    assert automerge.run_merge() == 0
    return fake["gh"].writes


def test_run_merges_exactly_the_judged_commit(monkeypatch):
    writes = _run_merge(monkeypatch, changed=files("README.md"), runs=[GATE])
    assert writes[0] == ("PUT", "pulls/7/merge", {"merge_method": "merge", "sha": "abc"})


def test_run_removes_label_on_hard_violation(monkeypatch):
    writes = _run_merge(monkeypatch, changed=files("server/main.py"), runs=[GATE])
    assert ("DELETE", "issues/7/labels/automerge", None) in writes
    assert not any(w[1].endswith("/merge") for w in writes)


def test_run_waits_while_checks_run(monkeypatch):
    busy = run("CI", status="in_progress", conclusion=None, id_=2)
    assert _run_merge(monkeypatch, changed=files("README.md"), runs=[GATE, busy]) == []


def test_merge_workflow_does_not_trigger_on_itself():
    # GitHub rejects a workflow whose workflow_run trigger names the workflow
    # itself: it then fails on every event without starting a job.
    import yaml

    workflows = SCRIPT.parent.parent / "workflows"
    merge = yaml.safe_load((workflows / "automerge.yml").read_text(encoding="utf-8"))
    check = yaml.safe_load((workflows / "automerge-check.yml").read_text(encoding="utf-8"))
    on = merge[True]  # PyYAML reads the key `on` as True
    assert merge["name"] not in on["workflow_run"]["workflows"]
    assert check["name"] in on["workflow_run"]["workflows"]
    assert "pull_request" not in on  # the merge job never runs PR code
    assert check["jobs"]["check"]["name"] == automerge.CHECK_NAME
