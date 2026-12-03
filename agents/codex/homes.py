#!/usr/bin/env python3
"""Canonical Codex home discovery, deduplicated by resolved path."""

import os
from pathlib import Path


def codex_homes():
    home = Path.home()
    candidates = [home / ".codex"]
    if os.environ.get("CODEX_HOME"):
        candidates.append(Path(os.environ["CODEX_HOME"]).expanduser())
    for orca_root in (
        home / "Library/Application Support/orca",
        home / ".config/orca",
    ):
        runtime = orca_root / "codex-runtime-home/home"
        if runtime.is_dir():
            candidates.append(runtime)
        accounts_dir = orca_root / "codex-accounts"
        if accounts_dir.is_dir():
            for account_home in sorted(accounts_dir.glob("*/home")):
                if account_home.is_dir():
                    candidates.append(account_home)

    seen = set()
    result = []
    for path in candidates:
        key = os.path.realpath(str(path))
        if key not in seen:
            seen.add(key)
            result.append(path)
    return result


if __name__ == "__main__":
    for directory in codex_homes():
        print(directory)
