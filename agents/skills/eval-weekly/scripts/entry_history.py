#!/usr/bin/env python3
"""Keep the last version of the weekly entry that the skill wrote, and show what the user changed by hand afterward.

The user's silent edits to a published entry are the best signal of their style, so each run saves its own last write and the next run compares that with the page. Both files should be the section as Notion's fetch returns it, so the comparison shows real edits rather than Markdown spelling differences.

Standard library only. Saved entries live in ~/.local/state/eval-weekly/published, outside the public repository.

    entry_history.py save --friday 2026-11-06 --file section.md
    entry_history.py diff --friday 2026-11-06 --file section_now.md

--friday is the report Friday of the entry. save overwrites, so run it after every edit you make: the baseline must stay your own last write. diff prints REMOVED, ADDED, and CHANGED lines, with word changes marked [-old-] and {+new+}. It exits 2 when no baseline was saved for that Friday.
"""

import argparse
import difflib
import os
import re
import shutil
import sys

STATE = os.path.expanduser(os.environ.get("EVAL_WEEKLY_STATE") or "~/.local/state/eval-weekly/published")


def baseline(friday):
    return os.path.join(STATE, f"{friday}.md")


def lines_of(path):
    with open(path) as handle:
        lines = [re.sub(r"\s+", " ", line).strip() for line in handle]
    return [line for line in lines if line and line != "<p />"]


def without_urls(line):
    return re.sub(r"https?://[^)\s]+", "", line)


def word_diff(old, new):
    old_words, new_words = old.split(" "), new.split(" ")
    parts = []
    for tag, a, b, c, d in difflib.SequenceMatcher(None, old_words, new_words, autojunk=False).get_opcodes():
        if tag == "equal":
            parts.append(" ".join(old_words[a:b]))
            continue
        if b > a:
            parts.append("[-" + " ".join(old_words[a:b]) + "-]")
        if d > c:
            parts.append("{+" + " ".join(new_words[c:d]) + "+}")
    return " ".join(parts)


def changes(old, new):
    """Return (kind, text) pairs. Within a replaced block, a line is paired with the most similar line on the other side."""
    found = []
    for tag, a, b, c, d in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        removed, added = old[a:b], new[c:d]
        for line in list(removed):
            bare = {without_urls(other): other for other in added}
            match = difflib.get_close_matches(without_urls(line), list(bare), n=1, cutoff=0.5)
            if match:
                found.append(("CHANGED", word_diff(line, bare[match[0]])))
                removed.remove(line)
                added.remove(bare[match[0]])
        found += [("REMOVED", line) for line in removed] + [("ADDED", line) for line in added]
    return found


def main():
    parser = argparse.ArgumentParser(description="Save the entry the skill wrote, or show what changed since.")
    parser.add_argument("command", choices=("save", "diff"))
    parser.add_argument("--friday", required=True, help="the entry's report Friday, YYYY-MM-DD")
    parser.add_argument("--file", required=True, help="the section's text as fetched from Notion")
    args = parser.parse_args()

    if args.command == "save":
        os.makedirs(STATE, exist_ok=True)
        shutil.copyfile(args.file, baseline(args.friday))
        print(f"saved {baseline(args.friday)}")
        return 0
    if not os.path.exists(baseline(args.friday)):
        print(f"no saved entry for {args.friday}")
        return 2
    found = changes(lines_of(baseline(args.friday)), lines_of(args.file))
    for kind, text in found:
        print(f"{kind}: {text}")
    print(f"{len(found)} changes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
