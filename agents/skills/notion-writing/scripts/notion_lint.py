#!/usr/bin/env python3
"""Find Notion syntax that would show up as plain text or lose its formatting.

Notion rejects nothing here: unsupported syntax is saved as literal text, sometimes with no warning. A render test on 2026-11-06 showed `{color="..."}`, `<empty-block/>`, and a `<td>` inside a pipe table all come back as visible text with no warning. Run this on the draft before writing and on the fetched section afterward, where Notion's own escaping (`\\<font>`, `\\{color`) marks text that was not applied. It behaves the same under any agent.

Standard library only, so it runs on the macOS system Python.

    notion_lint.py entry.md

Prints one line per problem with its line number and the fix. Exits 1 if it found any.
"""

import re
import sys

TAGS = set(
    "b i s u span mention date link-preview p h1 h2 h3 h4 quote toggle ul ol li columns column tabs tab mail meeting-notes meeting-notes-section-notes "
    "meeting-notes-section-summary meeting-notes-section-transcript todo equation table-of-contents image pdf file audio video bookmark embed "
    "external_object_instance page folder database synced-block synced-block-reference custom-block callout table colgroup col tr th td br code unknown".split()
)
LEGACY = {"empty-block": "<p />", "mention-user": '<mention url="user://..." />', "mention-page": '<mention url="https://..." />', "mention-database": '<mention url="..." type="database" />', "mention-date": '<date start="YYYY-MM-DD" />'}
HUES = "gray brown orange yellow green blue purple pink red".split()
COLORS = set(HUES) | {f"{hue}_bg" for hue in HUES}
ATTRIBUTES = {"span": {"color", "discussion-urls"}, "td": {"color"}, "th": {"color"}, "tr": {"color"}}
OLD_ATTRIBUTE = re.compile(r'\{\s*color\s*=')


def without_code(line):
    return re.sub(r"<code>.*?</code>|`[^`]*`", "", line)


def problems(line):
    text = without_code(line)
    found = []
    if OLD_ATTRIBUTE.search(text):
        found.append('`{color="..."}` is old syntax and shows as text. Use a color attribute on the block tag, or <span color="...">')
    if re.search(r"\\(<[a-zA-Z/]|\{\s*color)", text):
        found.append("escaped by Notion, so it shows as text. Rewrite it in supported syntax")
    if text.lstrip().startswith("|") and re.search(r"<(td|tr|th|table)\b", text):
        found.append('table tags inside a pipe table show as text. Use <table> for any cell color: <td color="...">')
    for tag, attributes in re.findall(r"(?<!\\)<([a-zA-Z][\w-]*)((?:\s[^<>]*)?)/?>", text):
        name = tag.lower()
        if name in LEGACY:
            found.append(f"<{name}> is old syntax. Use {LEGACY[name]}")
        elif name not in TAGS:
            found.append(f"<{name}> is not a Notion tag and may show as text. Write it in supported syntax, or put it in inline code")
        names = re.findall(r"([\w-]+)\s*=", attributes)
        for attribute in names:
            if name in ATTRIBUTES and attribute not in ATTRIBUTES[name]:
                found.append(f'<{name}> takes only {" and ".join(sorted(ATTRIBUTES[name]))}, so `{attribute}` is dropped')
        for color in re.findall(r'\bcolor="([^"]*)"', attributes):
            if color not in COLORS:
                found.append(f'color "{color}" is not valid. Use one of {", ".join(HUES)}, or the same name with _bg')
    return found


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    count = 0
    fenced = False
    with open(sys.argv[1]) as handle:
        for number, line in enumerate(handle, 1):
            if line.lstrip().startswith("```"):
                fenced = not fenced
                continue
            for problem in [] if fenced else problems(line):
                print(f"{number}: {problem}\n    {line.strip()[:120]}")
                count += 1
    print(f"{count} problems")
    return 1 if count else 0


if __name__ == "__main__":
    sys.exit(main())
