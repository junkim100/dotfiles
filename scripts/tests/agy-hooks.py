#!/usr/bin/env python3
"""Verify agy hook registration and runtime contracts for jev-observe and eval-wiki-hook."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
JEV_OBSERVE = ROOT / "agents/jev-delegation/jev-observe"
EVAL_WIKI_HOOK = ROOT / "agents/eval-wiki-hook"
REGISTER_AGY_HOOKS = ROOT / "agents/agy/register-hooks.py"


class AgyHooks(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        base_env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE")}
        self.env = dict(base_env, HOME=str(self.home), GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")

    def test_register_hooks_merges_idempotently_and_preserves_other_hooks(self):
        hooks_path = self.home / ".gemini/config/hooks.json"
        hooks_path.parent.mkdir(parents=True)
        hooks_path.write_text(json.dumps({"custom": {"Stop": [{"command": "true"}]}}))
        first = subprocess.run([sys.executable, str(REGISTER_AGY_HOOKS), str(hooks_path)],
                               env=self.env, capture_output=True, text=True, check=True)
        self.assertIn("[OK]", first.stdout)
        data = json.loads(hooks_path.read_text())
        self.assertEqual(data["custom"], {"Stop": [{"command": "true"}]})
        self.assertEqual(data["jev-observe"]["PreToolUse"][0]["matcher"], "run_command")
        self.assertIn("--agent agy", data["jev-observe"]["PreToolUse"][0]["hooks"][0]["command"])
        self.assertIn("agy-session-start", data["eval-wiki"]["SessionStart"][0]["command"])
        second = subprocess.run([sys.executable, str(REGISTER_AGY_HOOKS), str(hooks_path)],
                                env=self.env, capture_output=True, text=True, check=True)
        self.assertIn("[SKIP]", second.stdout)

    def test_jev_observe_emits_allow_for_agy_and_records_payload_cwd(self):
        # Fast path (non-dispatch command): must still emit {"decision":"allow"} and log nothing.
        fast = subprocess.run(
            ["bash", str(JEV_OBSERVE), "--agent", "agy"],
            input=json.dumps({"toolCall": {"name": "run_command", "args": {"CommandLine": "ls -la"}}, "cwd": "/tmp/ws"}),
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(fast.stdout), {"decision": "allow"})
        log_path = self.home / ".local/share/jev-delegation/dispatches.jsonl"
        self.assertFalse(log_path.exists())

        # Slow path (dispatch command): emits {"decision":"allow"} and records agent, task, decision, and payload cwd.
        decisions = self.home / ".local/share/jev-delegation/decisions.jsonl"
        decisions.parent.mkdir(parents=True, exist_ok=True)
        decisions.write_text('{"decision":"DELEGATE"}\n')
        payload = {
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": "orca orchestration worker-start --task task_abcdef12"},
            },
            "cwd": "/tmp/target-workspace",
        }
        slow = subprocess.run(
            ["bash", str(JEV_OBSERVE), "--agent", "agy"],
            input=json.dumps(payload),
            cwd=str(self.home),
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(slow.stdout), {"decision": "allow"})
        entry = json.loads(log_path.read_text().strip())
        self.assertEqual(entry["a"], "agy")
        self.assertEqual(entry["task"], "task_abcdef12")
        self.assertEqual(entry["last"], "DELEGATE")
        self.assertEqual(entry["cwd"], "/tmp/target-workspace")

    def test_eval_wiki_hook_agy_session_start_outside_and_inside_wbl_eval(self):
        # Outside any wbl-eval repo: returns empty JSON object.
        outside = subprocess.run(
            ["bash", str(EVAL_WIKI_HOOK), "agy-session-start"],
            input=json.dumps({"cwd": str(self.home)}),
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(outside.stdout), {})

        # Inside <git-root>/eval/wbl-eval with executable loader: wraps additionalContext as injectSteps.
        repo = self.home / "monorepo"
        wbl = repo / "eval/wbl-eval"
        loader = wbl / ".claude/hooks/load-eval-wiki.sh"
        loader.parent.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(repo)], env=self.env, check=True)
        loader.write_text('#!/bin/sh\nprintf \'{"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":"Wiki index from %s"}}\' "$(pwd -P)"\n')
        loader.chmod(0o755)

        inside = subprocess.run(
            ["bash", str(EVAL_WIKI_HOOK), "agy-session-start"],
            input=json.dumps({"cwd": str(wbl)}),
            cwd=str(self.home),
            env=self.env, capture_output=True, text=True, check=True,
        )
        output = json.loads(inside.stdout)
        message = output["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertEqual(message, "Wiki index from " + os.path.realpath(str(wbl)))


if __name__ == "__main__":
    unittest.main()
