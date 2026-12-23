"""Release version rules (actions/release-version)."""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "actions" / "release-version" / "release_version.py"
_spec = importlib.util.spec_from_file_location("release_version", SCRIPT)
rv = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rv)


class Decide(unittest.TestCase):
    def test_first_release_uses_version_as_is(self):
        self.assertEqual(rv.decide("1.0.0", None, []), ("1.0.0", False))

    def test_game_change_is_a_patch_release(self):
        self.assertEqual(rv.decide("1.0.0", "v1.0.0", ["godot/scenes/x.gd"]), ("1.0.1", True))

    def test_patch_counts_from_the_tag_not_a_stale_file(self):
        self.assertEqual(rv.decide("1.0.2", "v1.0.4", ["router.py"]), ("1.0.5", True))

    def test_hand_bumped_minor_is_released_as_is(self):
        self.assertEqual(rv.decide("1.1.0", "v1.0.7", ["VERSION"]), ("1.1.0", False))

    def test_hand_bumped_major_is_released_as_is(self):
        self.assertEqual(rv.decide("2.0.0", "v1.4.2", ["VERSION", "web/conquest.pck"]), ("2.0.0", False))

    def test_docs_tests_and_ci_only_make_no_release(self):
        changed = ["docs/levels.md", "README.md", "tests/web/smoke.py",
                   ".github/workflows/godot.yml", ".gitattributes"]
        self.assertEqual(rv.decide("1.0.0", "v1.0.0", changed), (None, False))

    def test_nothing_changed_makes_no_release(self):
        self.assertEqual(rv.decide("1.0.0", "v1.0.0", []), (None, False))

    def test_web_templates_and_static_are_shipped(self):
        for path in ("web/conquest.pck", "templates/conquest.html", "static/conquest.js", "engine/x.py", "VERSION"):
            self.assertTrue(rv.is_shipped(path), path)

    def test_rejects_a_malformed_version(self):
        with self.assertRaises(ValueError):
            rv.decide("1.0", None, [])


class LastTag(unittest.TestCase):
    def test_highest_semver_wins_not_lexical(self):
        tags = ["v1.0.9", "v1.0.10", "v1.0.2"]
        self.assertEqual(max(tags, key=rv.parse), "v1.0.10")


class SyncGodot(unittest.TestCase):
    def test_project_and_presets_follow_version(self):
        project = 'config/name="Bob"\nconfig/version="1.0.0"\n'
        presets = ('application/short_version="1.0.0"\napplication/version="1.0.0"\n'
                   'version/code=1\nversion/name="1.0.0"\n')
        p, e = rv.sync_godot_versions("1.0.1", project, presets)
        self.assertIn('config/version="1.0.1"', p)
        self.assertEqual(e.count('"1.0.1"'), 3)
        self.assertIn("version/code=1", e)



def test_whole_run_in_a_repository(tmp_path):
    """First release, docs only, then a game change: VERSION and Godot follow."""
    def git(*args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                       cwd=tmp_path, check=True, capture_output=True)

    def release():
        out = tmp_path / ".git" / "output"
        out.write_text("")
        subprocess.run([sys.executable, str(SCRIPT)], cwd=tmp_path, check=True, capture_output=True,
                       env={**os.environ, "GITHUB_OUTPUT": str(out)})
        return out.read_text()

    (tmp_path / "godot").mkdir()
    (tmp_path / "VERSION").write_text("0.1.0\n")
    (tmp_path / "godot" / "project.godot").write_text('config/version="0.1.0"\n')
    (tmp_path / "godot" / "export_presets.cfg").write_text('version/name="0.1.0"\n')
    git("init", "-q")
    git("add", "-A")
    git("commit", "-q", "-m", "start")
    assert release() == "release=0.1.0\n"
    git("tag", "v0.1.0")
    (tmp_path / "README.md").write_text("x")
    git("add", "-A")
    git("commit", "-q", "-m", "docs")
    assert release() == "release=\n"
    (tmp_path / "godot" / "a.gd").write_text("extends Node\n")
    git("add", "-A")
    git("commit", "-q", "-m", "game")
    assert release() == "release=0.1.1\n"
    assert (tmp_path / "VERSION").read_text() == "0.1.1\n"
    assert '"0.1.1"' in (tmp_path / "godot" / "project.godot").read_text()
