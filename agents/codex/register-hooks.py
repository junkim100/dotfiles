#!/usr/bin/env python3
"""Idempotently register dotfiles hooks in one Codex home and trust exactly those definitions.

    register-hooks.py <codex-home> [--no-trust]

Codex and Orca own hooks.json, so the file cannot be symlinked from this repository; our entries (jev-observe and eval-wiki-hook) are merged atomically while every entry we did not write is preserved. Codex runs a non-managed hook only after its exact definition is trusted in config.toml via codex app-server; only handlers belonging to jev-observe or eval-wiki-hook are trusted here.
"""

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from rpc import CodexAppServer

JEV_COMMAND = '"$HOME/.local/bin/jev-observe" --agent codex'
EVAL_WIKI_HOOK = '"$HOME/.local/bin/eval-wiki-hook"'

WANT = [
    (
        "PreToolUse",
        "jev-observe",
        {
            "matcher": "Bash",
            "hooks": [
                {
                    "type": "command",
                    "command": JEV_COMMAND,
                    "timeout": 5,
                }
            ],
        },
    ),
    (
        "SessionStart",
        "eval-wiki-hook",
        {
            "hooks": [
                {
                    "type": "command",
                    "command": f"{EVAL_WIKI_HOOK} session-start",
                    "timeout": 30,
                    "statusMessage": "Loading eval wiki index",
                    # The index runs to about 27 KB; the default spill threshold (2,500 tokens) would hand the model a head-and-tail preview.
                    "additionalContextLimit": 20000,
                }
            ]
        },
    ),
    (
        "UserPromptSubmit",
        "eval-wiki-hook",
        {
            "hooks": [
                {
                    "type": "command",
                    "command": f"{EVAL_WIKI_HOOK} prompt",
                    "timeout": 10,
                }
            ]
        },
    ),
]


def write_json_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    descriptor, temporary = tempfile.mkstemp(prefix="." + path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(data, indent=2) + "\n")
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


def merge(path: Path) -> bool:
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            print(f"  [WARN] {path} is not valid JSON; leaving it alone", file=sys.stderr)
            return False
        if not isinstance(data, dict):
            print(f"  [WARN] {path} is not a JSON object; leaving it alone", file=sys.stderr)
            return False
    hooks = data.get("hooks")
    if hooks is None:
        hooks = {}
        data["hooks"] = hooks
    elif not isinstance(hooks, dict):
        print(f"  [WARN] {path} has a non-object hooks entry; leaving it alone", file=sys.stderr)
        return False

    changed = False
    for event, marker, entry in WANT:
        groups = hooks.get(event)
        if groups is None:
            groups = []
            hooks[event] = groups
        elif not isinstance(groups, list):
            print(f"  [WARN] {path} has a non-list {event} entry; leaving it alone", file=sys.stderr)
            return False
        mine = [group for group in groups if marker in json.dumps(group)]
        if mine:
            first = mine[0]
            if first != entry:
                groups[groups.index(first)] = entry
                changed = True
            for extra in mine[1:]:
                groups.remove(extra)
                changed = True
        else:
            groups.append(entry)
            changed = True

    if changed:
        write_json_atomic(path, data)
        print(f"  [OK] registered Codex hooks in {path}")
    else:
        print(f"  [SKIP] {path} already registers Codex hooks")
    return True


def ours(server: CodexAppServer, home: Path):
    listing = server.request("hooks/list", {"cwds": [str(Path.home())]})
    source = os.path.realpath(str(home / "hooks.json"))
    markers = ("jev-observe", "eval-wiki-hook")
    found = []
    for entry in listing.get("data", []):
        for hook in entry.get("hooks", []):
            cmd = hook.get("command") or ""
            hook_source = hook.get("sourcePath") or ""
            if any(m in cmd for m in markers) and hook_source and os.path.realpath(hook_source) == source:
                found.append(hook)
    return found


def trust(home: Path) -> bool:
    # Trust is best effort: a Codex whose app-server is missing, exits, or speaks another protocol must not stop the installer.
    try:
        with CodexAppServer(home, client_name="dotfiles-codex-hooks") as server:
            hooks = ours(server, home)
            if len(hooks) != len(WANT):
                print(f"  [WARN] Codex lists {len(hooks)} managed hooks in {home}, expected {len(WANT)}; trust them with /hooks", file=sys.stderr)
                return False
            pending = {h["key"]: {"trusted_hash": h["currentHash"]} for h in hooks if h.get("trustStatus") != "trusted"}
            if not pending:
                print(f"  [SKIP] Codex hooks are already trusted in {home}")
                return True
            server.request(
                "config/batchWrite",
                {"edits": [{"keyPath": "hooks.state", "value": pending, "mergeStrategy": "upsert"}], "reloadUserConfig": True},
            )
            untrusted = [h["key"] for h in ours(server, home) if h.get("trustStatus") != "trusted"]
            if untrusted:
                print(f"  [WARN] still untrusted after the write: {untrusted}", file=sys.stderr)
                return False
            print(f"  [OK] trusted {len(pending)} Codex hook(s) in {home}")
            return True
    except (OSError, RuntimeError, ValueError, KeyError, TimeoutError) as error:
        print(f"  [WARN] could not trust Codex hooks in {home}: {error}; use /hooks in Codex", file=sys.stderr)
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Register and trust dotfiles Codex hooks in one Codex home.")
    parser.add_argument("codex_home", type=Path)
    parser.add_argument("--no-trust", action="store_true", help="Skip trusting hooks through codex app-server")
    args = parser.parse_args()
    if not merge(args.codex_home / "hooks.json"):
        return 0
    if not args.no_trust:
        trust(args.codex_home)
    return 0


if __name__ == "__main__":
    sys.exit(main())
