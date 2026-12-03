#!/usr/bin/env python3
"""Merge tracked JSON settings into a live agent settings file.

Agent CLIs, Orca, and plugin installers write machine-specific entries to their live settings files, such as the model picked interactively, trusted workspaces, Orca hooks, and local marketplace paths. A symlink into the repository would turn every such write into a modified tracked file, which stops the background pull on that machine. The live file is therefore a real file, and this script applies the tracked settings to it.

Tracked values win on every run. Keys and list entries the tracked file never set are machine-local and stay. A key or list entry that an earlier run applied and the tracked file no longer lists is removed, unless the live value was changed since. The last applied settings are recorded under the XDG state directory for that comparison.
"""

import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

MISSING = object()
REPOSITORY = Path(__file__).resolve().parents[1]


def merge(live, new, old):
    """Return the live value with the tracked value applied; old is what the last run applied."""
    if isinstance(new, dict) and isinstance(live, dict):
        old = old if isinstance(old, dict) else {}
        merged = dict(live)
        for key in old.keys() - new.keys():
            if key in merged:
                value = retire(merged[key], old[key])
                if value is MISSING:
                    del merged[key]
                else:
                    merged[key] = value
        for key, value in new.items():
            merged[key] = merge(merged.get(key, MISSING), value, old.get(key, MISSING))
        return merged
    if isinstance(new, list) and isinstance(live, list):
        old = old if isinstance(old, list) else []
        kept = [item for item in live if item in new or item not in old]
        return kept + [item for item in new if item not in kept]
    return new


def retire(live, old):
    """Remove from a live value what the last run applied, returning MISSING when nothing else is left."""
    if isinstance(live, dict) and isinstance(old, dict):
        result = dict(live)
        for key in old.keys() & result.keys():
            value = retire(result[key], old[key])
            if value is MISSING:
                del result[key]
            else:
                result[key] = value
        return result or MISSING
    if isinstance(live, list) and isinstance(old, list):
        return [item for item in live if item not in old] or MISSING
    return MISSING if live == old else live


def inside_repository(link):
    # realpath also resolves the existing directories of a dangling link, such as one left by a moved settings file.
    target = Path(os.path.realpath(os.path.join(os.path.dirname(link), os.readlink(link))))
    return target == REPOSITORY or REPOSITORY in target.parents


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        sys.exit("[ERROR] " + str(path) + " is not valid JSON (" + str(error) + "); fix or move it, then rerun.")


def write_json(path, data, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix="." + path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        os.unlink(temporary)
        raise


def main():
    parser = argparse.ArgumentParser(description="Merge tracked JSON settings into a live settings file.")
    parser.add_argument("--state", default="claude-settings.json",
                        help="State filename under $XDG_STATE_HOME/dotfiles/ (default: claude-settings.json)")
    parser.add_argument("tracked", type=Path, help="Tracked settings.json file")
    parser.add_argument("live", type=Path, help="Live settings.json file")
    args = parser.parse_args()

    if Path(args.state).name != args.state or args.state in (".", ".."):
        sys.exit("[ERROR] State name must be a plain filename: " + args.state)

    tracked, live_path = args.tracked, args.live
    new = read_json(tracked)
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "dotfiles" / args.state
    old = read_json(state) if state.is_file() else {}

    if live_path.is_dir() and not live_path.is_symlink():
        sys.exit("[ERROR] " + str(live_path) + " is a directory; move it aside, then rerun.")
    mode = 0o600
    if live_path.is_symlink():
        # Earlier installs linked the live file into this repository; keep what it holds and replace the link with a real file.
        if not inside_repository(live_path):
            sys.exit("[ERROR] " + str(live_path) + " is a symlink to " + os.readlink(live_path) + ", outside this repository. Replace it with a regular file, then rerun.")
        live = read_json(live_path) if live_path.exists() else {}
    elif live_path.exists():
        live = read_json(live_path)
        mode = live_path.stat().st_mode & 0o777
    else:
        live = {}
    if not isinstance(live, dict) or not isinstance(new, dict):
        sys.exit("[ERROR] Settings must be JSON objects.")

    merged = merge(live, new, old)
    if live_path.is_symlink() or merged != live or not live_path.exists():
        write_json(live_path, merged, mode)
        print("  [OK] merged " + str(tracked) + " into " + str(live_path))
    else:
        print("  [SKIP] " + str(live_path) + " already has the tracked settings")
    if old != new or not state.is_file():
        write_json(state, new, 0o600)


if __name__ == "__main__":
    main()
