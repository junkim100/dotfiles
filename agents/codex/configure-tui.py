#!/usr/bin/env python3
"""Idempotently configure the shared Codex TUI status line in one Codex home.

    configure-tui.py <codex-home>

Writes [tui].status_line through `codex app-server` so machine-local config.toml keys (selected model, trusted projects, plugins, hooks) stay intact.
"""

import argparse
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from rpc import CodexAppServer

STATUS_LINE = [
    "model-with-reasoning",
    "current-dir",
    "git-branch",
    "context-used",
    "five-hour-limit",
    "weekly-limit",
]


def configure(home: Path) -> bool:
    try:
        with CodexAppServer(home, client_name="dotfiles-codex-tui") as server:
            config = server.request("config/read", {"includeLayers": False}).get("config") or {}
            tui = config.get("tui") if isinstance(config.get("tui"), dict) else {}
            if tui.get("status_line") == STATUS_LINE:
                print(f"  [SKIP] Codex status_line is already configured in {home}")
                return True
            server.request(
                "config/value/write",
                {"keyPath": "tui.status_line", "value": STATUS_LINE, "mergeStrategy": "replace"},
            )
            print(f"  [OK] configured Codex status_line in {home}")
            return True
    except (OSError, RuntimeError, ValueError, KeyError, TimeoutError) as error:
        print(f"  [WARN] could not configure Codex status_line in {home}: {error}; use /statusline in Codex", file=sys.stderr)
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Configure Codex TUI status_line in one Codex home.")
    parser.add_argument("codex_home", type=Path)
    args = parser.parse_args()
    configure(args.codex_home)
    return 0


if __name__ == "__main__":
    sys.exit(main())
