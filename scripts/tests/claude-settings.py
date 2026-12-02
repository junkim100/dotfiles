#!/usr/bin/env python3
"""Check how agents/merge-settings.py applies tracked settings to live Claude Code and agy files.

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
SCRIPT = ROOT / "agents/merge-settings.py"
JEV = {"matcher": "Bash", "hooks": [{"type": "command", "command": "jev-observe"}]}
ORCA = {"matcher": "*", "hooks": [{"type": "command", "command": "orca-hook"}]}


class MergeSettings(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.home = Path(self.temp.name)
        self.repository = self.home / "dotfiles"
        self.script = self.repository / "agents/merge-settings.py"
        self.script.parent.mkdir(parents=True)
        shutil.copy(SCRIPT, self.script)
        self.tracked = self.repository / "agents/claude-code/settings.json"
        self.tracked.parent.mkdir(parents=True)
        self.live = self.home / ".claude/settings.json"
        self.live.parent.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def run_merge(self, tracked=None, state=None, live=None, tracked_path=None):
        tpath = tracked_path or self.tracked
        lpath = live or self.live
        if tracked is not None:
            tpath.parent.mkdir(parents=True, exist_ok=True)
            tpath.write_text(json.dumps(tracked))
        env = dict(os.environ, HOME=str(self.home), XDG_STATE_HOME=str(self.home / "state"))
        cmd = [sys.executable, str(self.script)]
        if state is not None:
            cmd += ["--state", state]
        cmd += [str(tpath), str(lpath)]
        return subprocess.run(cmd, env=env, capture_output=True, text=True)

    def merged(self, tracked=None, state=None, live=None, tracked_path=None):
        lpath = live or self.live
        result = self.run_merge(tracked, state=state, live=lpath, tracked_path=tracked_path)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(lpath.read_text())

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

    def test_separate_state_files_keep_agy_and_claude_merges_isolated(self):
        agy_tracked = self.repository / "agents/agy/settings.json"
        agy_live = self.home / ".gemini/antigravity-cli/settings.json"
        agy_live.parent.mkdir(parents=True)
        agy_live.write_text(json.dumps({"model": "Gemini 4", "trustedWorkspaces": ["/tmp/work"]}))
        self.merged({"model": "opus"}, state="claude-settings.json")
        agy_settings = self.merged(
            {"altScreenMode": "always", "colorScheme": "terminal", "notifications": True},
            state="agy-settings.json", live=agy_live, tracked_path=agy_tracked,
        )
        self.assertEqual(agy_settings, {
            "model": "Gemini 4",
            "trustedWorkspaces": ["/tmp/work"],
            "altScreenMode": "always",
            "colorScheme": "terminal",
            "notifications": True,
        })
        # Dropping a key from agy settings retires only agy state, never Claude state.
        agy_settings = self.merged(
            {"altScreenMode": "always"},
            state="agy-settings.json", live=agy_live, tracked_path=agy_tracked,
        )
        self.assertEqual(agy_settings, {
            "model": "Gemini 4",
            "trustedWorkspaces": ["/tmp/work"],
            "altScreenMode": "always",
        })
        self.assertEqual(json.loads(self.live.read_text()), {"model": "opus"})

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
