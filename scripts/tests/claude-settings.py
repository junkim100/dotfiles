#!/usr/bin/env python3
"""Check how agents/claude-code/merge-settings.py applies the tracked Claude Code settings to the live file.

Each test runs a copy of the script inside a temporary repository and home, so a faulty merge can never write to this checkout.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "agents/claude-code/merge-settings.py"
JEV = {"matcher": "Bash", "hooks": [{"type": "command", "command": "jev-observe"}]}
ORCA = {"matcher": "*", "hooks": [{"type": "command", "command": "orca-hook"}]}


class MergeSettings(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        self.repository = self.home / "dotfiles"
        self.script = self.repository / "agents/claude-code/merge-settings.py"
        self.script.parent.mkdir(parents=True)
        shutil.copy(SCRIPT, self.script)
        self.tracked = self.script.parent / "settings.json"
        self.live = self.home / ".claude/settings.json"
        self.live.parent.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def run_merge(self, tracked=None):
        if tracked is not None:
            self.tracked.write_text(json.dumps(tracked))
        env = dict(os.environ, HOME=str(self.home), XDG_STATE_HOME=str(self.home / "state"))
        return subprocess.run([sys.executable, str(self.script), str(self.tracked), str(self.live)],
                              env=env, capture_output=True, text=True)

    def merged(self, tracked=None):
        result = self.run_merge(tracked)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(self.live.read_text())

    def test_tracked_values_win_and_machine_entries_stay(self):
        self.live.write_text(json.dumps({
            "model": "fable",
            "hooks": {"PreToolUse": [ORCA], "Stop": [ORCA]},
            "extraKnownMarketplaces": {"dotfiles": {"source": {"path": "/home/someone/marketplace"}}},
            "enabledPlugins": {"local@elsewhere": True},
        }))
        tracked = {"model": "opus", "hooks": {"PreToolUse": [JEV]}, "enabledPlugins": {"slack@dotfiles": True}}
        settings = self.merged(tracked)
        self.assertEqual(settings["model"], "opus")
        self.assertEqual(settings["hooks"], {"PreToolUse": [ORCA, JEV], "Stop": [ORCA]})
        self.assertEqual(settings["extraKnownMarketplaces"]["dotfiles"]["source"]["path"], "/home/someone/marketplace")
        self.assertEqual(settings["enabledPlugins"], {"local@elsewhere": True, "slack@dotfiles": True})
        # A rerun adds nothing twice and leaves the file alone.
        before = self.live.read_text()
        result = self.run_merge()
        self.assertIn("[SKIP]", result.stdout)
        self.assertEqual(self.live.read_text(), before)

    def test_entries_dropped_from_the_tracked_file_leave_unless_changed_locally(self):
        self.merged({"voice": {"enabled": True}, "theme": "dark", "tui": "fullscreen",
                     "hooks": {"PreToolUse": [JEV]}, "permissions": {"defaultMode": "auto"}})
        live = json.loads(self.live.read_text())
        live["theme"] = "light"
        live["hooks"]["PreToolUse"].insert(0, ORCA)
        self.live.write_text(json.dumps(live))
        settings = self.merged({"permissions": {"defaultMode": "auto"}})
        self.assertEqual(settings, {"theme": "light", "hooks": {"PreToolUse": [ORCA]}, "permissions": {"defaultMode": "auto"}})

    def test_a_link_into_the_repository_becomes_a_real_file_without_touching_the_repository(self):
        # Earlier installs linked the live file to the tracked one, so Claude Code's own writes landed there.
        self.tracked.write_text(json.dumps({"model": "opus", "extraKnownMarketplaces": {"dotfiles": {}}}))
        before = self.tracked.read_bytes()
        self.live.symlink_to(self.tracked)
        settings = self.merged()
        self.assertFalse(self.live.is_symlink())
        self.assertEqual(self.tracked.read_bytes(), before)
        self.assertEqual(settings, {"model": "opus", "extraKnownMarketplaces": {"dotfiles": {}}})
        # A link left dangling by a moved settings file starts from the tracked settings alone.
        self.live.unlink()
        self.live.symlink_to(self.repository / "claude-code/settings.json")
        self.assertEqual(self.merged({"model": "opus"}), {"model": "opus"})
        self.assertFalse(self.live.is_symlink())

    def test_refuses_a_foreign_link_or_unreadable_settings(self):
        self.tracked.write_text(json.dumps({"model": "opus"}))
        foreign = self.home / "elsewhere.json"
        foreign.write_text("{}")
        self.live.symlink_to(foreign)
        result = self.run_merge()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("outside this repository", result.stderr)
        self.assertTrue(self.live.is_symlink())
        self.assertEqual(foreign.read_text(), "{}")
        self.live.unlink()
        self.live.write_text("{not json")
        result = self.run_merge()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("not valid JSON", result.stderr)
        self.assertEqual(self.live.read_text(), "{not json")


if __name__ == "__main__":
    unittest.main()
