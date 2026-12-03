#!/usr/bin/env python3
"""Reject em and en dashes, following the prose rules in agents/AGENTS.md.

    prose.py                    check every tracked text file
    prose.py --message <file>   check a commit message (used by scripts/git-hooks/commit-msg)

Rewrite a dash with a period, colon, comma, or parentheses instead. Third-party content stays out of the tracked tree or is listed in EXEMPT with the reason.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DASHES = {"\u2014": "em dash", "\u2013": "en dash"}
# Paths where a dash is data rather than prose.
EXEMPT = {
    "agents/skills/slack-pr-review/scripts/dashboard.py": "uses the en dash as the skipped-state glyph in the dashboard",
}


SCISSORS = "# ------------------------ >8 ------------------------"


def problems(text, label, skip_comments=False):
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        if skip_comments and line == SCISSORS:
            break
        if skip_comments and line.startswith("#"):
            continue
        for dash, name in DASHES.items():
            if dash in line:
                found.append(label + ":" + str(number) + ": " + name + ": " + line.strip()[:120])
    return found


def tracked_files():
    output = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z"], check=True, capture_output=True).stdout
    for name in output.decode().split("\0"):
        if not name or name.startswith("lazyvim") or name in EXEMPT:
            continue
        path = ROOT / name
        if path.is_file() and not path.is_symlink():
            yield name, path


def main():
    if sys.argv[1:2] == ["--message"]:
        # Git strips comment lines from the message after this hook runs.
        found = problems(Path(sys.argv[2]).read_text(encoding="utf-8"), "commit message", skip_comments=True)
    else:
        found = []
        for name, path in tracked_files():
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
            found += problems(text, name)
    for line in found:
        print(line, file=sys.stderr)
    if found:
        print("Rewrite these without em or en dashes: use a period, colon, comma, or parentheses.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
