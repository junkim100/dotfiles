#!/usr/bin/env python3
"""Check the custom skills under agents/skills against the Agent Skills format.

Every SKILL.md needs front matter whose name matches its directory (lowercase letters, digits, and single hyphens, at most 64 characters) and a description of 1 to 1,024 characters. Other fields must come from the Agent Skills specification or the documented Claude Code extensions, which catches typos and fields no agent reads. Codex metadata in agents/openai.yaml may only use the fields Codex reads.

Standard library only, so it runs on the macOS system Python without PyYAML. The front matter parser understands the subset the skills use: plain, quoted, and folded or literal block scalars.
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SPEC_FIELDS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}
# https://code.claude.com/docs/en/skills. Claude Code reads these; Codex ignores them, and claude.ai uploads reject them.
CLAUDE_FIELDS = {"argument-hint", "when_to_use", "arguments", "disable-model-invocation", "user-invocable",
                 "disallowed-tools", "model", "effort", "context", "agent", "background", "hooks", "once", "paths", "shell"}
# https://learn.chatgpt.com/docs/build-skills
OPENAI_FIELDS = {
    "interface": {"display_name": 64, "short_description": 1024, "icon_small": None, "icon_large": None,
                  "brand_color": None, "default_prompt": 1024},
    "policy": {"allow_implicit_invocation": None, "products": None},
    "dependencies": {"tools": None},
}
NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
PRELOAD_BODY_LIMIT_BYTES = 24000
# slack-pr-review is pending progressive-disclosure splitting after local uncommitted edits are reconciled.
SIZE_EXEMPT = {"slack-pr-review"}


def front_matter(text):
    if not text.startswith("---\n"):
        raise ValueError("SKILL.md must start with --- front matter")
    end = text.find("\n---\n", 3)
    if end < 0:
        raise ValueError("front matter is not closed with ---")
    fields, key = {}, None
    for line in text[4:end].split("\n"):
        match = re.match(r"([A-Za-z0-9_-]+):(.*)$", line)
        if match:
            key = match.group(1)
            if key in fields:
                raise ValueError("duplicate field " + key)
            fields[key] = [match.group(2).strip()]
        elif key and (line.startswith(" ") or not line.strip()):
            fields[key].append(line)
        else:
            raise ValueError("cannot parse front matter line: " + line)
    return fields


def scalar(parts):
    head, rest = parts[0], [line.strip() for line in parts[1:] if line.strip()]
    if head[:1] in (">", "|"):
        return (" " if head[0] == ">" else "\n").join(rest)
    value = " ".join([head] + rest)
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    return value


def openai_problems(path):
    found, section = [], None
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        top = re.match(r"([A-Za-z_]+):\s*(.*)$", line)
        if top:
            section = top.group(1)
            if section not in OPENAI_FIELDS:
                found.append("unknown top-level field " + section)
            continue
        nested = re.match(r"  ([A-Za-z_]+):\s*(.*)$", line)
        if nested and section in OPENAI_FIELDS:
            field, value = nested.group(1), nested.group(2).strip().strip('"')
            if field not in OPENAI_FIELDS[section]:
                found.append("unknown field " + section + "." + field)
            elif OPENAI_FIELDS[section][field] and len(value) > OPENAI_FIELDS[section][field]:
                found.append(section + "." + field + " is longer than " + str(OPENAI_FIELDS[section][field]) + " characters")
        elif re.match(r"    ", line) and section in OPENAI_FIELDS:
            continue
        else:
            found.append("unexpected line: " + line.strip())
    return found


def skill_problems(directory):
    found = []
    try:
        text = (directory / "SKILL.md").read_text(encoding="utf-8")
        fields = front_matter(text)
    except (OSError, ValueError) as error:
        return [str(error)]
    name = scalar(fields.get("name", [""]))
    description = scalar(fields.get("description", [""]))
    if name != directory.name:
        found.append("name " + repr(name) + " does not match the directory")
    if not NAME.fullmatch(name) or len(name) > 64:
        found.append("name must be 1 to 64 lowercase letters, digits, and single hyphens")
    if not 1 <= len(description) <= 1024:
        found.append("description has " + str(len(description)) + " characters; the limit is 1,024")
    for field in sorted(set(fields) - SPEC_FIELDS - CLAUDE_FIELDS):
        found.append("unknown front matter field " + field)
    body = text[text.find("\n---\n", 3) + 5:]
    body_bytes = len(body.encode("utf-8"))
    if directory.name not in SIZE_EXEMPT and body_bytes > PRELOAD_BODY_LIMIT_BYTES:
        found.append("SKILL.md body is " + str(body_bytes) + " bytes; keep it at or below " + str(PRELOAD_BODY_LIMIT_BYTES) + " bytes by moving detail into references/")
    openai_yaml = directory / "agents/openai.yaml"
    if not openai_yaml.is_file():
        found.append("missing agents/openai.yaml")
    else:
        found += ["agents/openai.yaml: " + problem for problem in openai_problems(openai_yaml)]
    return found


def main():
    roots = [Path(arg) for arg in sys.argv[1:]] or sorted(p for p in (ROOT / "agents/skills").iterdir() if p.is_dir())
    failed = False
    for directory in roots:
        for problem in skill_problems(directory):
            print(str(directory.relative_to(ROOT) if directory.is_relative_to(ROOT) else directory) + ": " + problem, file=sys.stderr)
            failed = True
    if not failed:
        print("skill metadata check passed: " + str(len(roots)) + " skills")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
