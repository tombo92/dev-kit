#!/usr/bin/env python3
"""Decide a game's next release version (run after a merge to the default branch).

VERSION is the single source of truth (router.py serves it, the Homeserver
hub shows it). Rules:

* no release tag yet           -> release VERSION as it is (the first one)
* VERSION above the last tag   -> the pull request bumped it by hand
                                  (minor/major): release it as it is
* game files changed since tag -> patch release: last tag + 0.0.1, written
                                  to VERSION (and Godot's version strings)
* only docs/tests/CI changed   -> no release

Writes the output ``release`` for the workflow, empty when there is none.
Needs the full history with tags (``fetch-depth: 0``).
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path.cwd()  # the calling repository
VERSION_FILE = ROOT / "VERSION"
PROJECT_GODOT = ROOT / "godot" / "project.godot"
EXPORT_PRESETS = ROOT / "godot" / "export_presets.cfg"

# Changes here do not alter the game or the pages the Homeserver serves.
_NOT_SHIPPED_PREFIXES = ("docs/", "tests/", ".github/", ".claude/", ".ai-toolchain")
_NOT_SHIPPED_FILES = {".gitignore", ".gitattributes", ".gitmodules"}

_SEMVER = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def parse(version: str) -> tuple[int, int, int]:
    m = _SEMVER.match(version.strip().removeprefix("v"))
    if not m:
        raise ValueError(f"not a MAJOR.MINOR.PATCH version: {version!r}")
    return int(m[1]), int(m[2]), int(m[3])


def fmt(v: tuple[int, int, int]) -> str:
    return "%d.%d.%d" % v


def is_shipped(path: str) -> bool:
    if path in _NOT_SHIPPED_FILES or path.endswith(".md"):
        return False
    return not path.startswith(_NOT_SHIPPED_PREFIXES)


def decide(current: str, last_tag: str | None, changed: list[str]) -> tuple[str | None, bool]:
    """Return (version to release or None, whether VERSION must be rewritten)."""
    cur = parse(current)
    if last_tag is None:
        return fmt(cur), False
    last = parse(last_tag)
    if cur > last:
        return fmt(cur), False
    if not any(is_shipped(p) for p in changed):
        return None, False
    return fmt((last[0], last[1], last[2] + 1)), True


def sync_godot_versions(version: str, project: str, presets: str) -> tuple[str, str]:
    """Godot's own version strings, set equal to VERSION.

    Nothing reads them at runtime (the web build never asks Godot for its
    version); they are kept equal so nobody is misled by a stale number.
    """
    project = re.sub(r'^config/version=".*"$', f'config/version="{version}"', project, flags=re.M)
    presets = re.sub(
        r'^((?:application/short_version|application/version|version/name)=)".*"$',
        rf'\g<1>"{version}"',
        presets,
        flags=re.M,
    )
    return project, presets


def write_version(version: str) -> None:
    VERSION_FILE.write_text(version + "\n", encoding="utf-8")
    project, presets = sync_godot_versions(
        version,
        PROJECT_GODOT.read_text(encoding="utf-8"),
        EXPORT_PRESETS.read_text(encoding="utf-8"),
    )
    PROJECT_GODOT.write_text(project, encoding="utf-8")
    EXPORT_PRESETS.write_text(presets, encoding="utf-8")


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True
    ).stdout


def last_release_tag() -> str | None:
    tags = [t for t in _git("tag", "--list", "v*").split() if _SEMVER.match(t[1:])]
    return max(tags, key=parse) if tags else None


def main() -> int:
    current = VERSION_FILE.read_text(encoding="utf-8").strip()
    tag = last_release_tag()
    changed = _git("diff", "--name-only", f"{tag}..HEAD").split() if tag else []
    release, bump = decide(current, tag, changed)
    if bump:
        write_version(release)
    print(f"last tag: {tag or 'none'}, release: {release or 'none'}, VERSION rewritten: {bump}")
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write(f"release={release or ''}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
