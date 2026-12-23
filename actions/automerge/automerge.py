#!/usr/bin/env python3
"""Auto-merge for trivial pull requests (Homeserver ADR-039).

Only pull requests that carry the label ``automerge`` AND meet every rule below
are merged without Tom. Everything else waits for Tom, as before. When in
doubt the script does not merge.

Rules (all must hold):
  * same repository (no forks), not a draft, opened by an allowed author,
    targets the default branch;
  * every changed file is documentation: ``docs/**/*.md`` or a README.md /
    CHANGELOG.md, outside the protected paths below, and only added or
    modified (no deletions or renames); ADR records themselves are not
    allowed, only the ADR index ``docs/decisions/adr/README.md``;
  * at most MAX_FILES files and MAX_LINES changed lines;
  * the branch contains the newest default branch (nothing to catch up);
  * the check "Automerge-Prüfung" passed on the head commit, and every other
    check and status on it is finished and green (success, skipped, neutral);
  * GitHub reports the pull request as mergeable without conflicts.

Hard violations (wrong files, author, fork, size, draft) remove the label and
explain why in a comment. Soft ones (checks running, branch behind, GitHub
still computing) just wait for the next run.

The script runs from the default branch (workflow_run / pull_request_target),
never from the pull request's own code, and never checks that code out.

Modes:
  automerge.py merge   evaluate every labelled open pull request, merge the
                       ones that pass (needs GITHUB_TOKEN, GITHUB_REPOSITORY)
  automerge.py check   content check for the pull request in PR_NUMBER,
                       run in the checked-out pull request (read-only token)
"""

from __future__ import annotations

import fnmatch
import json
import os
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

LABEL = "automerge"
CHECK_NAME = "Automerge-Prüfung"
OWN_CHECKS = {"Automerge", CHECK_NAME}
ALLOWED_AUTHORS = {"tombo92"}
MAX_FILES = 10
MAX_LINES = 400
GREEN = {"success", "skipped", "neutral"}
MERGE_METHOD = "merge"  # same as Tom's manual merges; see ADR-039

# Never auto-merged, even if the file is Markdown: agent instructions, CI,
# deploy, modules, generated exports, private media, toolchain.
PROTECTED = [
    ".github/*", ".claude/*", ".ai-toolchain/*", ".ai-toolchain",
    "CLAUDE.md", "*/CLAUDE.md", "AGENTS.md", "*/AGENTS.md",
    "SECURITY.md", "*/SECURITY.md",
    "modules/*", "energy/*", "energy", "web/*", "deploy/*",
    "private_media/*", "*/private_media/*",
    "agents/*", "skills/*",
]
ADR_RECORD = "docs/decisions/adr/[0-9][0-9][0-9]-*.md"
DOC_FILES = ["docs/*.md"]
DOC_NAMES = {"README.md", "CHANGELOG.md"}


@dataclass
class Verdict:
    hard: list[str] = field(default_factory=list)  # never mergeable as is
    soft: list[str] = field(default_factory=list)  # wait and try again

    @property
    def ok(self) -> bool:
        return not self.hard and not self.soft


def file_problem(path: str, status: str) -> str | None:
    """Why this changed file rules out auto-merge, or None if it is fine."""
    if status not in {"added", "modified"}:
        return f"`{path}`: {status} (nur hinzufügen oder ändern erlaubt)"
    if any(fnmatch.fnmatchcase(path, p) for p in PROTECTED):
        return f"`{path}`: geschützter Pfad"
    if fnmatch.fnmatchcase(path, ADR_RECORD):
        return f"`{path}`: ADR-Record (Entscheidung, nur Tom)"
    is_doc = any(fnmatch.fnmatchcase(path, p) for p in DOC_FILES)
    if is_doc or path.rsplit("/", 1)[-1] in DOC_NAMES:
        return None
    return f"`{path}`: keine Dokumentation"


def judge_pull(pr: dict, files: list[dict], default_branch: str) -> Verdict:
    """Rules that depend only on the pull request and its files."""
    v = Verdict()
    if pr["head"]["repo"] is None or pr["head"]["repo"]["full_name"] != pr["base"]["repo"]["full_name"]:
        v.hard.append("Pull Request aus einem Fork")
    if pr["user"]["login"] not in ALLOWED_AUTHORS:
        v.hard.append(f"Autor `{pr['user']['login']}` ist nicht freigegeben")
    if pr["base"]["ref"] != default_branch:
        v.hard.append(f"Ziel ist `{pr['base']['ref']}`, nicht `{default_branch}`")
    if pr.get("draft"):
        v.hard.append("Entwurf")
    if not files:
        v.hard.append("keine geänderten Dateien")
    if len(files) > MAX_FILES:
        v.hard.append(f"{len(files)} Dateien (höchstens {MAX_FILES})")
    lines = sum(f.get("additions", 0) + f.get("deletions", 0) for f in files)
    if lines > MAX_LINES:
        v.hard.append(f"{lines} geänderte Zeilen (höchstens {MAX_LINES})")
    for f in files:
        problem = file_problem(f["filename"], f["status"])
        if problem:
            v.hard.append(problem)
    return v


def judge_state(pr: dict, behind_by: int, check_runs: list[dict], status: dict) -> Verdict:
    """Rules that can change by waiting: CI, freshness, mergeability."""
    v = Verdict()
    if behind_by:
        v.soft.append(f"{behind_by} Commit(s) hinter dem Hauptzweig")
    if pr.get("mergeable") is not True or pr.get("mergeable_state") not in {"clean", "has_hooks"}:
        v.soft.append(f"nicht konfliktfrei mergebar ({pr.get('mergeable_state')})")

    latest: dict[str, dict] = {}
    for run in check_runs:
        name = run["name"]
        if name == "Automerge":
            continue
        if name not in latest or run["id"] > latest[name]["id"]:
            latest[name] = run
    gate = latest.get(CHECK_NAME)
    if not gate or gate["status"] != "completed" or gate["conclusion"] != "success":
        v.soft.append(f"Check „{CHECK_NAME}“ nicht grün")
    for name, run in sorted(latest.items()):
        if run["status"] != "completed":
            v.soft.append(f"Check „{name}“ läuft noch")
        elif run["conclusion"] not in GREEN:
            v.soft.append(f"Check „{name}“: {run['conclusion']}")
    if status.get("total_count", 0) and status.get("state") != "success":
        v.soft.append(f"Commit-Status: {status.get('state')}")
    return v


# --------------------------------------------------------------------------
# GitHub API
# --------------------------------------------------------------------------

class GitHub:
    def __init__(self, repo: str, token: str):
        self.repo = repo
        self.token = token

    def call(self, method: str, path: str, body: dict | None = None):
        url = path if path.startswith("https://") else f"https://api.github.com/repos/{self.repo}/{path}"
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(  # noqa: S310 - path is https:// or the fixed API host
            url, data=data, method=method, headers={
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "automerge-script",
        })
        with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 - see request above
            raw = resp.read()
        return json.loads(raw) if raw else None

    def pages(self, path: str, key: str | None = None, limit: int = 5) -> list:
        out: list = []
        sep = "&" if "?" in path else "?"
        for page in range(1, limit + 1):
            chunk = self.call("GET", f"{path}{sep}per_page=100&page={page}")
            items = chunk[key] if key else chunk
            out.extend(items)
            if len(items) < 100:
                break
        return out


def comment(gh: GitHub, number: int, text: str) -> None:
    gh.call("POST", f"issues/{number}/comments", {"body": text + "\n\n_Automerge-Workflow (ADR-039)_"})


def evaluate(gh: GitHub, number: int, default_branch: str) -> tuple[dict, Verdict]:
    pr = gh.call("GET", f"pulls/{number}")
    files = gh.pages(f"pulls/{number}/files", limit=3)
    verdict = judge_pull(pr, files, default_branch)
    if verdict.hard:
        return pr, verdict
    sha = pr["head"]["sha"]
    compare = gh.call("GET", f"compare/{default_branch}...{sha}")
    runs = gh.pages(f"commits/{sha}/check-runs", key="check_runs", limit=3)
    status = gh.call("GET", f"commits/{sha}/status")
    state = judge_state(pr, compare.get("behind_by", 0), runs, status)
    verdict.soft.extend(state.soft)
    return pr, verdict


def run_merge() -> int:
    repo = os.environ["GITHUB_REPOSITORY"]
    gh = GitHub(repo, os.environ["GITHUB_TOKEN"])
    default_branch = gh.call("GET", f"https://api.github.com/repos/{repo}")["default_branch"]
    dry = os.environ.get("AUTOMERGE_DRY_RUN") == "1"
    pulls = [p for p in gh.pages("pulls?state=open")
             if any(label["name"] == LABEL for label in p["labels"])]
    if not pulls:
        print("Keine offenen Pull Requests mit Label automerge.")
    for p in pulls:
        number = p["number"]
        pr, verdict = evaluate(gh, number, default_branch)
        if verdict.hard:
            print(f"#{number}: kein Auto-Merge: {verdict.hard}")
            if not dry:
                gh.call("DELETE", f"issues/{number}/labels/{LABEL}")
                comment(gh, number, "Label `automerge` entfernt, die Kriterien sind nicht erfüllt:\n"
                        + "\n".join(f"- {r}" for r in verdict.hard)
                        + "\n\nDieser Pull Request wartet auf Toms Merge.")
            continue
        if verdict.soft:
            print(f"#{number}: wartet: {verdict.soft}")
            continue
        print(f"#{number}: alle Kriterien erfüllt, merge {pr['head']['sha'][:7]}")
        if dry:
            continue
        try:
            gh.call("PUT", f"pulls/{number}/merge", {
                "merge_method": MERGE_METHOD,
                "sha": pr["head"]["sha"],  # only exactly the commit that was judged
            })
        except urllib.error.HTTPError as err:
            print(f"#{number}: Merge abgelehnt ({err.code}), nächster Lauf versucht es erneut")
            continue
        comment(gh, number, "Automatisch gemergt: nur Dokumentation, alle Checks grün, "
                "auf aktuellem Hauptzweig.")
    return 0


def run_check() -> int:
    """Content check inside the pull request's checkout (read-only)."""
    repo = os.environ["GITHUB_REPOSITORY"]
    gh = GitHub(repo, os.environ["GITHUB_TOKEN"])
    number = int(os.environ["PR_NUMBER"])
    files = gh.pages(f"pulls/{number}/files", limit=3)
    bad = []
    for f in files:
        if f["status"] == "removed" or not f["filename"].endswith(".md"):
            continue
        try:
            text = Path(f["filename"]).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as err:
            bad.append(f"{f['filename']}: {err}")
            continue
        for i, line in enumerate(text.splitlines(), 1):
            # "=======" alone is also a Markdown heading underline: not checked.
            if line.startswith(("<<<<<<< ", ">>>>>>> ")):
                bad.append(f"{f['filename']}:{i}: Konfliktmarker")
    for line in bad:
        print(f"::error::{line}")
    print(f"{len(files)} Dateien geprüft, {len(bad)} Probleme.")
    return 1 if bad else 0


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "merge":
        sys.exit(run_merge())
    if mode == "check":
        sys.exit(run_check())
    sys.exit("usage: automerge.py merge|check")
