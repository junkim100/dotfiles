#!/usr/bin/env python3
"""Register the eval wiki hooks in one Codex home and trust exactly those two definitions.

    register-eval-wiki-hook.py <codex-home> [--no-trust]

Codex and Orca own hooks.json, so the file cannot be symlinked from this repository; the two entries are merged in place and every entry we did not write is kept. Codex runs a non-managed hook only after its exact definition is trusted, and records that trust by hash in the home's config.toml. The hash is Codex's own, so it is read from the app-server (`hooks/list`) and written back with `config/batchWrite`, the same route Orca uses for its hooks. Only handlers whose command runs eval-wiki-hook are trusted.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

HOOK = '"$HOME/.local/bin/eval-wiki-hook"'
WANT = {
    "SessionStart": {
        "type": "command",
        "command": f"{HOOK} session-start",
        "timeout": 30,
        "statusMessage": "Loading eval wiki index",
        # The index runs to about 27 KB; the default spill threshold (2,500 tokens) would hand the model a head-and-tail preview.
        "additionalContextLimit": 20000,
    },
    "UserPromptSubmit": {
        "type": "command",
        "command": f"{HOOK} prompt",
        "timeout": 10,
    },
}


def merge(path: Path) -> bool:
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            print(f"  [WARN] {path} is not valid JSON; leaving it alone", file=sys.stderr)
            return False
    hooks = data.setdefault("hooks", {})
    changed = False
    for event, handler in WANT.items():
        groups = hooks.setdefault(event, [])
        mine = [g for g in groups if "eval-wiki-hook" in json.dumps(g)]
        if mine:
            group = mine[0]
            if group.get("hooks") != [handler]:
                group["hooks"] = [handler]
                changed = True
            for extra in mine[1:]:
                groups.remove(extra)
                changed = True
        else:
            groups.append({"hooks": [handler]})
            changed = True
    if changed:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        print(f"  [OK] registered the eval wiki hooks in {path}")
    else:
        print(f"  [SKIP] {path} already registers the eval wiki hooks")
    return True


class AppServer:
    def __init__(self, home: Path):
        env = dict(os.environ, CODEX_HOME=str(home))
        self.proc = subprocess.Popen(["codex", "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, env=env)
        self.next_id = 0
        try:
            self.request("initialize", {"clientInfo": {"name": "dotfiles-eval-wiki-hook", "version": "1"}})
            self.send({"method": "initialized"})
        except BaseException:
            self.close()
            raise

    def send(self, message):
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()

    def request(self, method, params):
        self.next_id += 1
        self.send({"id": self.next_id, "method": method, "params": params})
        while True:
            line = self.proc.stdout.readline()
            if not line:
                raise RuntimeError(f"codex app-server closed during {method}")
            message = json.loads(line)
            if message.get("id") == self.next_id:
                if "error" in message:
                    raise RuntimeError(f"{method}: {message['error']}")
                return message.get("result", {})

    def close(self):
        self.proc.terminate()


def ours(server: AppServer, home: Path):
    listing = server.request("hooks/list", {"cwds": [str(Path.home())]})
    source = str(home / "hooks.json")
    return [h for entry in listing.get("data", []) for h in entry.get("hooks", [])
            if "eval-wiki-hook" in (h.get("command") or "") and h.get("sourcePath") == source]


def trust(home: Path) -> bool:
    # Trust is best effort: a Codex whose app-server is missing, exits, or speaks another protocol must not stop the installer.
    try:
        server = AppServer(home)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"  [WARN] cannot start codex app-server ({error}); trust the hooks with /hooks in Codex", file=sys.stderr)
        return False
    try:
        hooks = ours(server, home)
        if len(hooks) != len(WANT):
            print(f"  [WARN] Codex lists {len(hooks)} eval wiki hooks in {home}, expected {len(WANT)}; trust them with /hooks", file=sys.stderr)
            return False
        pending = {h["key"]: {"trusted_hash": h["currentHash"]} for h in hooks if h.get("trustStatus") != "trusted"}
        if not pending:
            print(f"  [SKIP] the eval wiki hooks are already trusted in {home}")
            return True
        server.request("config/batchWrite", {"edits": [{"keyPath": "hooks.state", "value": pending, "mergeStrategy": "upsert"}],
                                             "reloadUserConfig": True})
        untrusted = [h["key"] for h in ours(server, home) if h.get("trustStatus") != "trusted"]
        if untrusted:
            print(f"  [WARN] still untrusted after the write: {untrusted}", file=sys.stderr)
            return False
        print(f"  [OK] trusted {len(pending)} eval wiki hook(s) in {home}")
        return True
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        print(f"  [WARN] could not trust the eval wiki hooks in {home}: {error}; use /hooks in Codex", file=sys.stderr)
        return False
    finally:
        server.close()


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 1:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    home = Path(args[0])
    if not merge(home / "hooks.json"):
        return 0
    if "--no-trust" not in sys.argv:
        trust(home)
    return 0


if __name__ == "__main__":
    sys.exit(main())
