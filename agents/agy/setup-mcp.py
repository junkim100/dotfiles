#!/usr/bin/env python3
"""Configure machine-local Slack and GitHub MCP entries for Antigravity CLI (agy)."""

import argparse
import getpass
import http.client
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request

sys.dont_write_bytecode = True

DEFAULT_CONFIG = Path.home() / ".gemini/config/mcp_config.json"
SLACK_URL = "https://mcp.slack.com/mcp"
GITHUB_URL = "https://api.githubcopilot.com/mcp/"

SLACK_MANIFEST = {
    "display_information": {"name": "Antigravity Slack MCP"},
    "oauth_config": {
        "redirect_urls": ["https://antigravity.google/oauth-callback"],
        "scopes": {
            "user": [
                "canvases:read",
                "canvases:write",
                "channels:history",
                "channels:read",
                "channels:write",
                "chat:write",
                "emoji:read",
                "files:read",
                "files:write",
                "groups:history",
                "groups:read",
                "groups:write",
                "im:history",
                "im:read",
                "im:write",
                "mpim:history",
                "mpim:read",
                "mpim:write",
                "reactions:read",
                "reactions:write",
                "search:read.files",
                "search:read.im",
                "search:read.mpim",
                "search:read.private",
                "search:read.public",
                "search:read.users",
                "users:read",
                "users:read.email",
            ]
        },
    },
    "settings": {
        "org_deploy_enabled": False,
        "socket_mode_enabled": False,
        "token_rotation_enabled": False,
    },
}


def load_config(path):
    if not path.exists():
        return {"mcpServers": {}}
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return {"mcpServers": {}}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Expected a JSON object in " + str(path))
    servers = data.get("mcpServers")
    if servers is None:
        data["mcpServers"] = {}
    elif not isinstance(servers, dict):
        raise ValueError("Expected mcpServers to be a JSON object in " + str(path))
    return data


def save_config(path, data):
    if path.is_symlink():
        raise ValueError("Refusing to overwrite symlink: " + str(path))
    if path.is_dir():
        raise ValueError("Refusing to overwrite directory: " + str(path))
    path.parent.mkdir(parents=True, exist_ok=True)
    rendered = json.dumps(data, indent=2, sort_keys=True) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".mcp_config-", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        os.chmod(tmp_path, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(rendered)
        os.replace(tmp_path, path)
        os.chmod(path, 0o600)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def ssl_context():
    # Match scripts/upstream-report: keep chain and hostname verification while allowing corporate TLS proxies on Python 3.13+.
    context = ssl.create_default_context()
    context.verify_flags &= ~getattr(ssl, "VERIFY_X509_STRICT", 0)
    return context


def verify_bearer(url, token):
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "agy-setup-mcp", "version": "1.0"},
        },
    }
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=15, context=ssl_context()) as response:
            body = response.read().decode("utf-8", errors="replace")
            return True, "HTTP " + str(response.status) + " (" + extract_server_label(body) + ")"
    except urllib.error.HTTPError as error:
        raw = error.read().decode("utf-8", errors="replace").strip()
        snippet = error.reason
        if raw:
            try:
                parsed = json.loads(raw)
                err_val = parsed.get("error") if isinstance(parsed, dict) else None
                if isinstance(err_val, dict) and err_val.get("message"):
                    snippet = str(err_val["message"])
                elif isinstance(err_val, str) and err_val:
                    snippet = err_val
                else:
                    snippet = raw[:500]
            except json.JSONDecodeError:
                snippet = raw.splitlines()[0][:500]
        return False, "HTTP " + str(error.code) + ": " + snippet
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as error:
        reason = getattr(error, "reason", None) or str(error)
        return False, "Connection failed: " + str(reason)


def extract_server_label(body):
    for line in body.splitlines():
        text = line[5:].strip() if line.startswith("data:") else line.strip()
        if not text.startswith("{"):
            continue
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            continue
        if not isinstance(parsed, dict):
            continue
        result = parsed.get("result")
        info = result.get("serverInfo") if isinstance(result, dict) else None
        if isinstance(info, dict) and info.get("name"):
            version = info.get("version")
            return str(info["name"]) + (" " + str(version) if version else "")
    return "MCP initialize succeeded"


def build_bearer_entry(url, token):
    return {
        "disabled": False,
        "serverUrl": url,
        "headers": {"Authorization": "Bearer " + token},
    }


def build_oauth_entry(url, client_id, client_secret):
    return {
        "disabled": False,
        "serverUrl": url,
        "oauth": {"clientId": client_id, "clientSecret": client_secret},
    }


def prompt_confirm(message, default=False):
    suffix = " [Y/n]: " if default else " [y/N]: "
    answer = input(message + suffix).strip().lower()
    if not answer:
        return default
    return answer in ("y", "yes")


def setup_slack(config_path, verify=True):
    print("Slack MCP setup for agy (" + SLACK_URL + ")")
    print("Choose authentication method:")
    print("  [1] User OAuth Token (xoxp-...)  (recommended, works immediately)")
    print("  [2] Slack App OAuth credentials (Client ID + Client Secret)")
    choice = input("Choice [1]: ").strip() or "1"
    if choice not in ("1", "2"):
        raise ValueError("Invalid choice: " + choice)

    if choice == "1":
        while True:
            token = getpass.getpass("Paste Slack User OAuth Token (xoxp-...): ").strip()
            if not token:
                raise ValueError("No token entered.")
            if token.startswith("xapp-") or token.startswith("xoxb-"):
                kind = "App-Level (xapp-...)" if token.startswith("xapp-") else "Bot (xoxb-...)"
                print("Warning: that looks like a " + kind + " token.")
                print("Slack's hosted MCP (" + SLACK_URL + ") requires a User OAuth Token (xoxp-...) from OAuth & Permissions, or Client ID + Client Secret (option 2).")
                if prompt_confirm("Try pasting a different token?", default=True):
                    continue
                if not prompt_confirm("Save this token anyway?", default=False):
                    raise ValueError("Aborted.")
            break
        if verify:
            print("Testing token against " + SLACK_URL + "...")
            ok, detail = verify_bearer(SLACK_URL, token)
            if ok:
                print("[OK] Verified: " + detail)
            else:
                print("[WARN] Verification failed: " + detail)
                if not prompt_confirm("Save this Slack entry anyway?", default=False):
                    raise ValueError("Aborted without modifying " + str(config_path))
        entry = build_bearer_entry(SLACK_URL, token)
        next_step = "Start a new agy session (or reload in /mcp) to use Slack."
    else:
        client_id = input("Paste Slack App Client ID: ").strip()
        if not client_id:
            raise ValueError("Client ID is required.")
        client_secret = getpass.getpass("Paste Slack App Client Secret: ").strip()
        if not client_secret:
            raise ValueError("Client Secret is required.")
        entry = build_oauth_entry(SLACK_URL, client_id, client_secret)
        next_step = (
            "Make sure your Slack App Redirect URL includes https://antigravity.google/oauth-callback, "
            "then start a new agy session and sign in via /mcp."
        )

    config = load_config(config_path)
    config["mcpServers"]["slack"] = entry
    save_config(config_path, config)
    print("[OK] Saved slack MCP config to " + str(config_path))
    print(next_step)


def setup_github(config_path, verify=True, prompt_pat=False):
    print("GitHub MCP setup for agy (" + GITHUB_URL + ")")
    token = ""
    if not prompt_pat:
        try:
            token = subprocess.check_output(["gh", "auth", "token"], text=True, stderr=subprocess.DEVNULL).strip()
        except (OSError, subprocess.CalledProcessError):
            token = ""
    if token:
        print("Using token from `gh auth token`.")
    else:
        token = getpass.getpass("Paste GitHub Personal Access Token: ").strip()
        if not token:
            raise ValueError("No GitHub token entered.")

    if verify:
        print("Testing token against " + GITHUB_URL + "...")
        ok, detail = verify_bearer(GITHUB_URL, token)
        if ok:
            print("[OK] Verified: " + detail)
        else:
            print("[WARN] Verification failed: " + detail)
            if not prompt_confirm("Save this GitHub entry anyway?", default=False):
                raise ValueError("Aborted without modifying " + str(config_path))

    config = load_config(config_path)
    config["mcpServers"]["github"] = build_bearer_entry(GITHUB_URL, token)
    save_config(config_path, config)
    print("[OK] Saved github MCP config to " + str(config_path))
    print("Start a new agy session (or reload in /mcp) to use GitHub.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", nargs="?", default="slack", choices=("slack", "github", "all"),
                        help="Which MCP server to configure (default: slack)")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG,
                        help="Path to agy mcp_config.json (default: ~/.gemini/config/mcp_config.json)")
    parser.add_argument("--manifest", action="store_true",
                        help="Print the ready-to-paste Slack App Manifest JSON and exit")
    parser.add_argument("--pat", action="store_true",
                        help="Prompt for a GitHub PAT instead of reading `gh auth token`")
    parser.add_argument("--no-verify", action="store_true",
                        help="Skip the live MCP initialize check before saving")
    args = parser.parse_args()

    if args.manifest:
        print(json.dumps(SLACK_MANIFEST, indent=2))
        return

    verify = not args.no_verify
    if args.target in ("slack", "all"):
        setup_slack(args.config, verify=verify)
    if args.target in ("github", "all"):
        setup_github(args.config, verify=verify, prompt_pat=args.pat)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\nCancelled.", file=sys.stderr)
        sys.exit(130)
    except (ValueError, OSError, json.JSONDecodeError) as error:
        print("Setup failed: " + str(error), file=sys.stderr)
        sys.exit(1)
