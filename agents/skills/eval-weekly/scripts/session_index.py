#!/usr/bin/env python3
"""List the Claude Code and Codex sessions the user typed in during a time window, or print one session, for a weekly report.

Dates come from each user turn, never from file names or modification times, so a session resumed from an older one is listed under the week of the new turns. The files of one session are joined: Codex splits a long session into rollouts that repeat the turns at each seam, and a session can exist under two homes. Sessions are grouped by worktree, and sessions that open with the same prompt (Orca workers, review loop ticks, batch runs) fold into one line at the end. Sessions that ran this skill are named at the very end so they can be left out of the evidence. Not read: subagent transcripts and Codex's imports of Claude sessions, which carry the import time as every timestamp.

Read-only. Standard library only, so it runs on the macOS system Python. Transcript text stays on this machine: never paste this output into the report.

    session_index.py --since 2026-10-23 --until 2026-10-31
    session_index.py --since 2026-10-23 --until 2026-10-31 --show 101d1296

--since is inclusive and --until is exclusive. A bare date means midnight in --utc-offset (default +09:00), and printed times use the same offset. --show takes a session id prefix and prints that session's turns in the window with the final reply to each, cut at --width characters with a marker.
"""

import argparse
import glob
import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone

HOME = os.path.expanduser("~")
ORCA_HOMES = [f"{HOME}/Library/Application Support/orca", f"{HOME}/.config/orca"]
PR_REF = re.compile(r"(?:pull/|PR ?#?|(?<![\w/#])#)(\d{3,5})\b")
WRAPPERS = ("<", "# AGENTS.md instructions", "This session is being continued", "Base directory for this skill:", "[Request interrupted", "Caveat:")
FOLD_AT = 3
FOLD_WIDTH = 30


def parse_time(text, offset):
    moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=offset)


def claude_files():
    roots = [os.environ.get("CLAUDE_CONFIG_DIR", ""), f"{HOME}/.claude"]
    for orca in ORCA_HOMES:
        roots += glob.glob(f"{orca}/claude-accounts/*") + glob.glob(f"{orca}/claude-accounts/*/.claude") + glob.glob(f"{orca}/claude-accounts/*/home/.claude")
    return sorted({path for root in roots if root for path in glob.glob(f"{root}/projects/*/*.jsonl")})


def codex_files():
    roots = [os.environ.get("CODEX_HOME", ""), f"{HOME}/.codex"]
    for orca in ORCA_HOMES:
        roots += glob.glob(f"{orca}/codex-accounts/*/home") + [f"{orca}/codex-runtime-home"]
    found = set()
    for root in filter(None, roots):
        found |= set(glob.glob(f"{root}/sessions/*/*/*/*.jsonl")) | set(glob.glob(f"{root}/archived_sessions/*.jsonl"))
    return sorted(found)


def plain(content):
    if isinstance(content, str):
        return content
    return "\n".join(part.get("text", "") for part in content or [] if isinstance(part, dict) and part.get("type") in ("text", "input_text", "output_text"))


def typed_by_user(text):
    text = text.strip()
    if text.startswith("<pasted_content"):
        return re.sub(r"</?pasted_content[^>]*>", "", text).strip()
    return "" if text.startswith(WRAPPERS) else text


def read_claude(path):
    """Return (session, turns), where a turn is {at, user, reply}."""
    session = {"harness": "claude", "id": os.path.basename(path)[:-6], "cwd": ""}
    turns = []
    for line in open(path, errors="ignore"):
        try:
            record = json.loads(line)
        except ValueError:
            continue
        session["cwd"] = record.get("cwd") or session["cwd"]
        if record.get("isSidechain") or record.get("isMeta"):
            continue
        content = (record.get("message") or {}).get("content")
        if record.get("type") == "user":
            session["weekly"] = session.get("weekly") or "/eval-weekly</command-name>" in str(content)
            text = typed_by_user(plain(content))
            if text and record.get("timestamp"):
                turns.append({"at": record["timestamp"], "user": text, "reply": ""})
        elif record.get("type") == "assistant" and turns:
            ran_skill = any(isinstance(part, dict) and part.get("name") == "Skill" and (part.get("input") or {}).get("skill") == "eval-weekly" for part in content or [])
            session["weekly"] = session.get("weekly") or ran_skill
            turns[-1]["reply"] = plain(content) or turns[-1]["reply"]
    return session, turns


def read_codex(path):
    session = {"harness": "codex", "id": re.sub(r"^.*?(\w{8}-\w{4}-\w{4}-\w{4}-\w{12})\.jsonl$", r"\1", path), "cwd": ""}
    turns = []
    for line in open(path, errors="ignore"):
        if "external-import-turn" in line:  # a Claude session Codex imported, already listed from its own file
            return session, []
        try:
            record = json.loads(line)
        except ValueError:
            continue
        payload = record.get("payload") or {}
        if record.get("type") == "session_meta":
            session["id"] = payload.get("id") or session["id"]
            session["cwd"] = payload.get("cwd") or ""
        elif record.get("type") == "response_item" and payload.get("type") == "message":
            text = plain(payload.get("content"))
            if payload.get("role") == "user":
                text = typed_by_user(text)
                session["weekly"] = session.get("weekly") or bool(re.search(r"[/$]eval-weekly\b", text))
                if text and record.get("timestamp"):
                    turns.append({"at": record["timestamp"], "user": text, "reply": ""})
            elif payload.get("role") == "assistant" and turns:
                turns[-1]["reply"] = text or turns[-1]["reply"]
    return session, turns


def load(since, until):
    sessions = {}
    for reader, paths in ((read_claude, claude_files()), (read_codex, codex_files())):
        for path in paths:
            if os.path.getmtime(path) < since.timestamp():  # an older file holds no turn in the window
                continue
            session, turns = reader(path)
            known = sessions.setdefault(session["id"], dict(session, keyed={}))
            known["weekly"] = known.get("weekly") or session.get("weekly")
            for turn in turns:
                if since <= parse_time(turn["at"], timezone.utc) < until:
                    kept = known["keyed"].setdefault((turn["at"][:16], turn["user"]), turn)  # the same turn from another file of this session
                    kept["reply"] = kept["reply"] or turn["reply"]
    for session in sessions.values():
        session["turns"] = sorted(session.pop("keyed").values(), key=lambda turn: turn["at"])
    return {key: session for key, session in sessions.items() if session["turns"]}


def worktree(cwd):
    match = re.search(r"/workspaces/[^/]+/([^/]+)", cwd)
    return match[1] if match else cwd.replace(HOME, "~") or "(unknown)"


def one_line(text, width):
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= width else text[: width - 3] + "..."


def clip(text, width):
    return text if len(text) <= width else f"{text[:width]} [cut, {len(text) - width} more characters]"


def local(stamp, zone, layout="%m-%d"):
    return parse_time(stamp, timezone.utc).astimezone(zone).strftime(layout)


def show(session, width, zone):
    print(f"{session['harness']} {session['id']} {session['cwd']}")
    for turn in session["turns"]:
        print(f"\n[{local(turn['at'], zone, '%m-%d %H:%M')}] USER: {clip(turn['user'], width)}")
        print(f"REPLY: {clip(turn['reply'], width)}")


def refs_in(sessions):
    text = " ".join(turn["user"] + " " + turn["reply"] for session in sessions for turn in session["turns"])
    refs = sorted({int(number) for number in PR_REF.findall(text)})
    return f"  PRs {' '.join(map(str, refs[:15]))}" if refs else ""


def index(sessions, zone):
    by_opening = defaultdict(list)
    weekly = [session for session in sessions.values() if session.get("weekly")]
    for session in sessions.values():
        if session.get("weekly"):
            continue
        by_opening[one_line(session["turns"][0]["user"], FOLD_WIDTH)].append(session)
    worktrees = defaultdict(list)
    for members in by_opening.values():
        if len(members) < FOLD_AT:
            for session in members:
                worktrees[worktree(session["cwd"])].append(session)
    for name in sorted(worktrees):
        print(f"== {name}")
        for session in sorted(worktrees[name], key=lambda item: item["turns"][0]["at"]):
            turns = session["turns"]
            print(f"  {local(turns[0]['at'], zone)}..{local(turns[-1]['at'], zone)} {session['harness']} {session['id'][:8]} {len(turns)} turns: {one_line(turns[0]['user'], 110)}{refs_in([session])}")
    print("== Repeated openings (workers, loop ticks, batch runs)")
    for opening, members in sorted(by_opening.items(), key=lambda item: -len(item[1])):
        if len(members) >= FOLD_AT:
            print(f"  {len(members)} sessions opening with: {opening}{refs_in(members)}")
    if weekly:
        print("== Sessions that ran this skill (not evidence)")
        print("  " + " ".join(session["id"][:8] for session in weekly))


def main():
    parser = argparse.ArgumentParser(description="List or print the agent sessions with user turns in a time window.")
    parser.add_argument("--since", required=True, help="inclusive start, a date or an ISO timestamp")
    parser.add_argument("--until", required=True, help="exclusive end, a date or an ISO timestamp")
    parser.add_argument("--utc-offset", type=int, default=9, help="hours from UTC for bare dates (default 9)")
    parser.add_argument("--show", help="session id prefix to print")
    parser.add_argument("--width", type=int, default=1500, help="characters per turn with --show (default 1500)")
    args = parser.parse_args()

    offset = timezone(timedelta(hours=args.utc_offset))
    sessions = load(parse_time(args.since, offset), parse_time(args.until, offset))
    if not args.show:
        index(sessions, offset)
        return 0
    matches = [session for session in sessions.values() if session["id"].startswith(args.show)]
    for session in matches:
        show(session, args.width, offset)
    return 0 if matches else 1


if __name__ == "__main__":
    sys.exit(main())
