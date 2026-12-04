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

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
JEV_DELEGATION = ROOT / "agents/jev-delegation/jev-delegation"
JEV_OBSERVE = ROOT / "agents/jev-delegation/jev-observe"
EVAL_WIKI_HOOK = ROOT / "agents/eval-wiki-hook"
REGISTER_AGY_HOOKS = ROOT / "agents/agy/register-hooks.py"
REGISTER_CODEX_HOOKS = ROOT / "agents/codex/register-hooks.py"
CONFIGURE_CODEX_TUI = ROOT / "agents/codex/configure-tui.py"
STATUSLINE = ROOT / "agents/statusline-command.sh"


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

    def test_statusline_renders_claude_and_agy_model_effort_worktree_and_usage(self):
        if not shutil.which("jq"):
            self.skipTest("jq not installed")
        no_usage = subprocess.run(
            ["bash", str(STATUSLINE)],
            input=json.dumps({"workspace": {"current_dir": str(self.home)}, "context_window": {"current_usage": None, "context_window_size": None}, "model": {"display_name": "Opus"}}),
            env=self.env, capture_output=True, text=True, check=True,
        )
        self.assertNotIn("|  |", no_usage.stdout)
        self.assertIn("Opus", no_usage.stdout)

        claude_payload = {
            "workspace": {"current_dir": str(self.home)},
            "worktree": {"name": "wt-auth", "branch": "feat/auth"},
            "effort": {"level": "high"},
            "context_window": {
                "current_usage": {"input_tokens": 12000, "cache_creation_input_tokens": 3000, "cache_read_input_tokens": 5000},
                "context_window_size": 200000,
                "used_percentage": 10.0,
            },
            "rate_limits": {
                "five_hour": {"used_percentage": 45.2},
                "seven_day": {"used_percentage": 15.0},
            },
            "model": {"display_name": "Opus"},
        }
        claude_out = subprocess.run(
            ["bash", str(STATUSLINE)],
            input=json.dumps(claude_payload),
            env=self.env, capture_output=True, text=True, check=True,
        ).stdout
        for expected in ("Opus (high)", "wt-auth", "feat/auth", "20k/200k (10%)", "5h:55% 7d:85%"):
            self.assertIn(expected, claude_out)

        agy_payload = {
            "workspace": {"current_dir": str(self.home)},
            "model": {"id": "Gemini 4 Argon (Medium)", "display_name": "Gemini 4 Argon (Medium)", "effort": "medium"},
            "context_window": {
                "current_usage": None,
                "context_window_size": 1048576,
                "used_percentage": 14.24,
            },
            "quota": {
                "gemini-weekly": {"remaining_fraction": 0.89},
                "gemini-five-hour": {"remaining_fraction": 0.99},
                "claude-weekly": {"remaining_fraction": 0.42},
            },
        }
        agy_out = subprocess.run(
            ["bash", str(STATUSLINE)],
            input=json.dumps(agy_payload),
            env=self.env, capture_output=True, text=True, check=True,
        ).stdout
        self.assertIn("Gemini 4 Argon (Medium)", agy_out)
        self.assertNotIn("(Medium) (medium)", agy_out)
        self.assertIn("ctx 14%", agy_out)
        self.assertIn("5h:99% 7d:89%", agy_out)
        self.assertNotIn("42%", agy_out)

    def test_codex_configure_tui_writes_status_line_idempotently(self):
        fake_bin = self.home / "codex-bin"
        fake_bin.mkdir()
        (fake_bin / "codex").symlink_to(ROOT / "scripts/tests/plugin-cli.py")
        codex_home = self.home / ".codex"
        codex_home.mkdir()
        env = dict(self.env, PATH=str(fake_bin) + os.pathsep + self.env["PATH"])
        first = subprocess.run(
            [sys.executable, str(CONFIGURE_CODEX_TUI), str(codex_home)],
            env=env, capture_output=True, text=True, check=True,
        )
        self.assertIn("[OK] configured Codex status_line", first.stdout)
        config_text = (codex_home / "config.toml").read_text(encoding="utf-8")
        for item in ("model-with-reasoning", "current-dir", "git-branch", "context-used", "five-hour-limit", "weekly-limit"):
            self.assertIn(item, config_text)
        before = (self.home / "plugin-calls").read_text(encoding="utf-8")
        second = subprocess.run(
            [sys.executable, str(CONFIGURE_CODEX_TUI), str(codex_home)],
            env=env, capture_output=True, text=True, check=True,
        )
        self.assertIn("[SKIP] Codex status_line is already configured", second.stdout)
        self.assertEqual(before, (self.home / "plugin-calls").read_text(encoding="utf-8"))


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

    def test_verify_bearer_handles_ok_string_error_dict_error_and_timeout(self):
        import io
        import urllib.error
        from unittest.mock import MagicMock, patch
        mod = self.load_module()

        ok_resp = MagicMock()
        ok_resp.__enter__.return_value = ok_resp
        ok_resp.status = 200
        ok_resp.read.return_value = b'event: message\ndata: {"result":{"serverInfo":{"name":"slack-mcp","version":"1.0"}}}\n'
        with patch("urllib.request.urlopen", return_value=ok_resp):
            ok, detail = mod.verify_bearer(mod.SLACK_URL, "xoxp-ok")
        self.assertTrue(ok)
        self.assertIn("slack-mcp 1.0", detail)

        str_err = urllib.error.HTTPError(mod.SLACK_URL, 401, "Unauthorized", {}, io.BytesIO(b'{"error":"invalid_token"}'))
        with patch("urllib.request.urlopen", side_effect=str_err):
            ok, detail = mod.verify_bearer(mod.SLACK_URL, "xoxp-bad")
        self.assertFalse(ok)
        self.assertIn("invalid_token", detail)

        dict_err = urllib.error.HTTPError(mod.SLACK_URL, 400, "Bad Request", {}, io.BytesIO(b'{"error":{"message":"App is not enabled"}}'))
        with patch("urllib.request.urlopen", side_effect=dict_err):
            ok, detail = mod.verify_bearer(mod.SLACK_URL, "xoxp-disabled")
        self.assertFalse(ok)
        self.assertIn("App is not enabled", detail)

        with patch("urllib.request.urlopen", side_effect=TimeoutError("timed out")):
            ok, detail = mod.verify_bearer(mod.SLACK_URL, "xoxp-slow")
        self.assertFalse(ok)
        self.assertIn("timed out", detail)

    def test_save_config_rejects_symlink_and_directory(self):
        mod = self.load_module()
        target_dir = Path(self.temp.name) / "dir_config"
        target_dir.mkdir()
        with self.assertRaisesRegex(ValueError, "directory"):
            mod.save_config(target_dir, {"mcpServers": {}})
        link = Path(self.temp.name) / "link_config.json"
        link.symlink_to(self.config)
        with self.assertRaisesRegex(ValueError, "symlink"):
            mod.save_config(link, {"mcpServers": {}})

    def test_setup_github_uses_gh_token_and_preserves_slack(self):
        import io
        from unittest.mock import patch
        self.config.write_text(json.dumps({"mcpServers": {"slack": {"serverUrl": "https://mcp.slack.com/mcp"}}}), encoding="utf-8")
        mod = self.load_module()
        out = io.StringIO()
        with patch("subprocess.check_output", return_value="gho_secret_token\n"), \
             patch("sys.stdout", out):
            mod.setup_github(self.config, verify=False)
        self.assertNotIn("gho_secret_token", out.getvalue())
        saved = json.loads(self.config.read_text(encoding="utf-8"))
        self.assertIn("slack", saved["mcpServers"])
        self.assertEqual(saved["mcpServers"]["github"]["headers"]["Authorization"], "Bearer gho_secret_token")

    def test_eval_wiki_hook_codex_prompt_and_session_start(self):
        repo = Path(self.temp.name) / "solar-eval"
        wbl = repo / "eval/wbl-eval"
        loader = wbl / ".claude/hooks/load-eval-wiki.sh"
        loader.parent.mkdir(parents=True)
        loader.write_text('#!/bin/sh\nprintf \'{"hookSpecificOutput":{"additionalContext":"wiki loaded"}}\'\n', encoding="utf-8")
        loader.chmod(0o755)
        env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR", "GIT_INDEX_FILE")}
        env["HOME"] = self.temp.name
        env["GIT_CONFIG_GLOBAL"] = "/dev/null"
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        subprocess.run(["git", "-C", str(repo), "init", "-q"], env=env, check=True)
        # Missing wiki index triggers NOT_CLONED_NOTICE on Codex prompt mode.
        missing_res = subprocess.run(
            [str(EVAL_WIKI_HOOK), "prompt"],
            cwd=str(wbl), input="", env=env, capture_output=True, text=True, check=True,
        )
        self.assertIn("NOT CLONED", missing_res.stdout)
        # session-start forwards loader JSON.
        start_res = subprocess.run(
            [str(EVAL_WIKI_HOOK), "session-start"],
            cwd=str(wbl), input="", env=env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(json.loads(start_res.stdout)["hookSpecificOutput"]["additionalContext"], "wiki loaded")
        # Present wiki index suppresses prompt notice.
        index = wbl / "eval-wiki/wiki/index.md"
        index.parent.mkdir(parents=True)
        index.write_text("# Index\n", encoding="utf-8")
        present_res = subprocess.run(
            [str(EVAL_WIKI_HOOK), "prompt"],
            cwd=str(wbl), input="", env=env, capture_output=True, text=True, check=True,
        )
        self.assertEqual(present_res.stdout.strip(), "")


if __name__ == "__main__":
    unittest.main()
