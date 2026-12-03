#!/usr/bin/env python3
"""Idempotently register dotfiles hooks in agy's global ~/.gemini/config/hooks.json.

Users and other tools may keep additional named hooks in hooks.json, so merge only our named entries (jev-observe and eval-wiki) atomically and preserve every other entry.
"""

import json
import os
from pathlib import Path
import sys
import tempfile

WANT = {
    "jev-observe": {
        "PreToolUse": [
            {
                "matcher": "run_command",
                "hooks": [
                    {
                        "type": "command",
                        "command": '"$HOME/.local/bin/jev-observe" --agent agy',
                        "timeout": 5,
                    }
                ],
            }
        ]
    },
    "eval-wiki": {
        "SessionStart": [
            {
                "type": "command",
                "command": '"$HOME/.local/bin/eval-wiki-hook" agy-session-start',
                "timeout": 30,
            }
        ]
    },
}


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


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: register-hooks.py <hooks.json>", file=sys.stderr)
        return 2

    path = Path(sys.argv[1])
    data = {}

    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            print(f"  [WARN] {path} is not valid JSON; leaving it alone", file=sys.stderr)
            return 0
        if not isinstance(data, dict):
            print(f"  [WARN] {path} is not a JSON object; leaving it alone", file=sys.stderr)
            return 0

    changed = False
    for name, definition in WANT.items():
        if data.get(name) != definition:
            data[name] = definition
            changed = True

    if not changed:
        print(f"  [SKIP] {path} already registers agy hooks")
        return 0

    write_json_atomic(path, data)
    print(f"  [OK] registered agy hooks in {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
