#!/usr/bin/env python3
"""Verify agy/Codex hook registration, jev-delegation logging, jev-observe, eval-wiki-hook, and statusline."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
JEV_DELEGATION = ROOT / "agents/jev-delegation/jev-delegation"
JEV_OBSERVE = ROOT / "agents/jev-delegation/jev-observe"
EVAL_WIKI_HOOK = ROOT / "agents/eval-wiki-hook"
REGISTER_AGY_HOOKS = ROOT / "agents/agy/register-hooks.py"
REGISTER_CODEX_HOOKS = ROOT / "agents/codex/register-hooks.py"
STATUSLINE = ROOT / "agents/claude-code/statusline-command.sh"


class AgentHooksAndScripts(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        base_env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "TYPESAFE_API_KEY")}
        self.env = dict(base_env, HOME=str(self.home), GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1")

    def test_register_agy_hooks_merges_idempotently_and_preserves_other_hooks(self):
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

    def test_register_codex_hooks_merges_updates_and_trusts_both_hooks(self):
        codex_home = self.home / ".codex"
        codex_home.mkdir()
        # Pre-seed an older jev-observe entry (missing timeout) and a custom hook.
        (codex_home / "hooks.json").write_text(json.dumps({
            "hooks": {
                "PreToolUse": [
                    {"matcher": "*", "hooks": [{"type": "command", "command": "custom-hook"}]},
                    {"matcher": "Bash", "hooks": [{"type": "command", "command": '"$HOME/.local/bin/jev-observe" --agent codex'}]},
                ]
            }
        }))
        fake_bin = self.home / "bin"
        fake_bin.mkdir()
        (fake_bin / "codex").symlink_to(ROOT / "scripts/tests/plugin-cli.py")
        env = dict(self.env, PATH=str(fake_bin) + os.pathsep + self.env["PATH"])
        first = subprocess.run([sys.executable, str(REGISTER_CODEX_HOOKS), str(codex_home)],
                               env=env, capture_output=True, text=True, check=True)
        self.assertIn("[OK] registered Codex hooks", first.stdout)
        self.assertIn("[OK] trusted 3 Codex hook(s)", first.stdout)
        data = json.loads((codex_home / "hooks.json").read_text())["hooks"]
        self.assertEqual(data["PreToolUse"][0]["hooks"][0]["command"], "custom-hook")
        self.assertEqual(data["PreToolUse"][1]["hooks"][0]["timeout"], 5)
        self.assertIn("eval-wiki-hook", json.dumps(data["SessionStart"]))
        self.assertIn("eval-wiki-hook", json.dumps(data["UserPromptSubmit"]))
        second = subprocess.run([sys.executable, str(REGISTER_CODEX_HOOKS), str(codex_home)],
                                env=env, capture_output=True, text=True, check=True)
        self.assertIn("[SKIP]", second.stdout)
        self.assertIn("already trusted", second.stdout)

    def test_jev_delegation_records_unavailable_decision_directly(self):
        result = subprocess.run(
            [sys.executable, str(JEV_DELEGATION),
             "--parent-task", "p", "--proposed-task", "c", "--reason", "r", "--context", "ctx"],
            env=self.env, capture_output=True, text=True, check=True,
        )
        verdict = json.loads(result.stdout)
        self.assertEqual(verdict["decision"], "UNAVAILABLE")
        log_path = self.home / ".local/share/jev-delegation/decisions.jsonl"
        lines = [json.loads(line) for line in log_path.read_text().splitlines() if line.strip()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0]["decision"], "UNAVAILABLE")
        self.assertIn("timestamp", lines[0])

    def test_jev_observe_emits_allow_escapes_cwd_and_recognizes_unavailable(self):
        fast = subprocess.run(
            ["bash", str(JEV_OBSERVE), "--agent", "agy"],
            input=json.dumps({"toolCall": {"name": "run_command", "args": {"CommandLine": "ls -la"}}, "cwd": "/tmp/ws"}),
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(fast.stdout), {"decision": "allow"})
        log_path = self.home / ".local/share/jev-delegation/dispatches.jsonl"
        self.assertFalse(log_path.exists())

        decisions = self.home / ".local/share/jev-delegation/decisions.jsonl"
        decisions.parent.mkdir(parents=True, exist_ok=True)
        decisions.write_text('{"decision": "UNAVAILABLE", "reason": "no_api_key"}\n')
        weird_cwd = '/tmp/ws "quoted" \\path'
        payload = {
            "toolCall": {
                "name": "run_command",
                "args": {"CommandLine": 'orca orchestration worker-start --task task_abcdef12 --note "cwd":"/fake"'},
            },
            "cwd": weird_cwd,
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
        self.assertEqual(entry["last"], "UNAVAILABLE")
        self.assertEqual(entry["cwd"], weird_cwd)

    def test_eval_wiki_hook_handles_agy_and_ignores_failing_loader(self):
        outside = subprocess.run(
            [sys.executable, str(EVAL_WIKI_HOOK), "agy-session-start"],
            input=json.dumps({"cwd": str(self.home)}),
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(outside.stdout), {})

        repo = self.home / "monorepo"
        wbl = repo / "eval/wbl-eval"
        loader = wbl / ".claude/hooks/load-eval-wiki.sh"
        loader.parent.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(repo)], env=self.env, check=True)
        loader.write_text('#!/bin/sh\nprintf \'{"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":"Wiki index from %s"}}\' "$(pwd -P)"\n')
        loader.chmod(0o755)

        inside = subprocess.run(
            [sys.executable, str(EVAL_WIKI_HOOK), "agy-session-start"],
            input=json.dumps({"cwd": str(wbl)}),
            cwd=str(self.home),
            env=self.env, capture_output=True, text=True, check=True,
        )
        output = json.loads(inside.stdout)
        message = output["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertEqual(message, "Wiki index from " + os.path.realpath(str(wbl)))

        # A failing loader must not inject error stdout into the agent conversation.
        loader.write_text('#!/bin/sh\necho "fatal error text"\nexit 1\n')
        failed = subprocess.run(
            [sys.executable, str(EVAL_WIKI_HOOK), "agy-session-start"],
            input=json.dumps({"cwd": str(wbl)}),
            cwd=str(self.home),
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(failed.stdout), {})

    def test_statusline_handles_missing_and_present_tokens_without_double_separator(self):
        if not shutil.which("jq"):
            self.skipTest("jq not installed")
        no_usage = subprocess.run(
            ["bash", str(STATUSLINE)],
            input=json.dumps({"workspace": {"current_dir": str(self.home)}, "context_window": {"current_usage": None, "context_window_size": None}, "model": {"display_name": "Opus"}}),
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertNotIn("|  |", no_usage.stdout)
        self.assertIn("Opus", no_usage.stdout)
        with_usage = subprocess.run(
            ["bash", str(STATUSLINE)],
            input=json.dumps({
                "workspace": {"current_dir": str(self.home)},
                "context_window": {
                    "current_usage": {"input_tokens": 12000, "cache_creation_input_tokens": 3000, "cache_read_input_tokens": 5000},
                    "context_window_size": 200000,
                },
                "model": {"display_name": "Opus"},
            }),
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertIn("20k/200k", with_usage.stdout)


class AgySetupMcpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = Path(self.temp.name) / "mcp_config.json"

    def load_module(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("agy_setup_mcp", ROOT / "agents/agy/setup-mcp.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_slack_bearer_and_oauth_preserve_existing_entries_and_restrict_permissions(self):
        import io
        from unittest.mock import patch
        self.config.write_text(json.dumps({
            "mcpServers": {
                "github": {
                    "disabled": False,
                    "serverUrl": "https://api.githubcopilot.com/mcp/",
                    "headers": {"Authorization": "Bearer gh-existing"},
                }
            }
        }))
        mod = self.load_module()
        out = io.StringIO()
        with patch("builtins.input", side_effect=["1"]), \
             patch("getpass.getpass", return_value="xoxp-test-secret-token"), \
             patch("sys.stdout", out):
            mod.setup_slack(self.config, verify=False)
        self.assertNotIn("xoxp-test-secret-token", out.getvalue())
        self.assertEqual(self.config.stat().st_mode & 0o777, 0o600)
        saved = json.loads(self.config.read_text())
        self.assertEqual(saved["mcpServers"]["github"]["headers"]["Authorization"], "Bearer gh-existing")
        self.assertEqual(saved["mcpServers"]["slack"], {
            "disabled": False,
            "serverUrl": mod.SLACK_URL,
            "headers": {"Authorization": "Bearer xoxp-test-secret-token"},
        })

        out2 = io.StringIO()
        with patch("builtins.input", side_effect=["2", "12345.67890"]), \
             patch("getpass.getpass", return_value="super-secret-client"), \
             patch("sys.stdout", out2):
            mod.setup_slack(self.config, verify=False)
        self.assertNotIn("super-secret-client", out2.getvalue())
        saved2 = json.loads(self.config.read_text())
        self.assertEqual(saved2["mcpServers"]["slack"], {
            "disabled": False,
            "serverUrl": mod.SLACK_URL,
            "oauth": {"clientId": "12345.67890", "clientSecret": "super-secret-client"},
        })

    def test_manifest_cli_outputs_antigravity_callback(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "agents/agy/setup-mcp.py"), "--manifest"],
            capture_output=True, text=True, check=True,
        )
        manifest = json.loads(result.stdout)
        self.assertIn("https://antigravity.google/oauth-callback", manifest["oauth_config"]["redirect_urls"])


if __name__ == "__main__":
    unittest.main()
