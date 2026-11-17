#!/usr/bin/env python3
"""List one person's pull request activity in a time window, grouped by role, for a weekly report.

Finds candidates with GitHub search (author, involves, reviewed-by) and a scan of each repository's recent comments, because search can miss a PR the person only commented on. It adds the PRs the slack-pr-review loop recorded when its state file exists, then reads every candidate's reviews, inline comments, conversation comments, and pushes and keeps only the events inside the window. Status is reported as of the window's end, so a PR merged afterwards still shows as open. An authored PR that is still open at the end is always listed, because stacked PRs need a status line even in a quiet week. A review given only in Slack leaves no GitHub event, so the requested group must be checked against Slack.

Read-only. Standard library plus the authenticated `gh` CLI, so it runs on the macOS system Python.

    github_activity.py --since 2026-10-21 --until 2026-10-31
    github_activity.py --since 2026-10-21 --until 2026-10-31 --check-draft draft.md --previous last_entry.md

--since is inclusive and --until is exclusive. A bare date means midnight in --utc-offset (default +09:00). --check-draft replaces the listing with the current status of each PR the draft names, then the PRs with activity that the draft does not mention. --previous takes the previous entry's text and drops PRs it mentions whose last event came before the previous report Friday (8 days before --until), because the window overlaps the previous week on purpose. --all-requested also lists every PR waiting on this person's review, which includes every CODEOWNERS request and is usually noise. A line starting with INCOMPLETE means a source failed and the list is partial.
"""

import argparse
import json
import os
import re
import subprocess
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

STATE_FILE = os.path.expanduser("~/.local/state/slack-pr-review/state.json")
GROUPS = [("authored", "AUTHORED"), ("reviewed", "REVIEWED"), ("commented", "COMMENTED ONLY"), ("requested", "REQUESTED, NO GITHUB ACTIVITY (check Slack for a review or approval)")]
problems = []


def parse_time(text, offset):
    moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=offset)


def gh_lines(path, jq, extra=()):
    done = subprocess.run(["gh", "api", "--paginate", "--method", "GET", path, "--jq", jq, *extra], capture_output=True, text=True)
    if done.returncode:
        problems.append(f"{path}: {done.stderr.strip()[:200]}")
        return []
    return [json.loads(line) for line in done.stdout.splitlines() if line.strip()]


def search(login, since, all_requested):
    found = set()
    day = (since - timedelta(days=1)).date().isoformat()  # one day of margin: search dates are in UTC
    for qualifier in ("author", "involves", "reviewed-by") + (("review-requested",) if all_requested else ()):
        query = f"is:pr {qualifier}:{login} updated:>={day}"
        rows = gh_lines("search/issues", '.items[] | {url: .repository_url, number}', ("-f", f"q={query}", "-f", "per_page=100"))
        found |= {(row["url"].split("/repos/")[1], row["number"]) for row in rows}
    return found


def commented_on(repo, login, since):
    """Return the PR numbers in a repository where the person commented since the given time."""
    stamp = since.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    who = f'select(.user.login == "{login}")'
    urls = gh_lines(f"repos/{repo}/issues/comments?since={stamp}&per_page=100", f".[] | {who} | {{url: .html_url}}")
    urls += gh_lines(f"repos/{repo}/pulls/comments?since={stamp}&per_page=100", f".[] | {who} | {{url: .html_url}}")
    return {(repo, int(match[1])) for match in (re.search(r"/pull/(\d+)", row["url"]) for row in urls) if match}


def bot_records(since, until):
    """Return {(repo, number): note} for PRs the review loop saw in the window. The file is optional."""
    if not os.path.exists(STATE_FILE):
        return {}
    with open(STATE_FILE) as handle:
        state = json.load(handle)
    messages = state.get("messages", {})
    notes = {}
    for key, review in state.get("reviews", {}).items():
        stamps = [review.get(field) for field in ("requested_at", "started_at", "finished_at", "approved_at", "updated_at")]
        moments = [parse_time(stamp, timezone.utc) for stamp in stamps if stamp]
        if any(since <= moment < until for moment in moments):
            repo, number = key.rsplit("#", 1)
            parts = [f"review loop: {review.get('status')}" + (f" ({review['skip_reason']})" if review.get("skip_reason") else "")]
            askers = sorted({messages[ref]["from_name"] for ref in review.get("requests") or [] if messages.get(ref, {}).get("from_name")})
            if askers:
                parts.append("asked by " + ", ".join(askers))
            thread = review.get("thread") or {}
            if thread.get("ts"):
                parts.append(f"bot thread {thread['channel']} {thread['ts']}")
            notes[(repo, int(number))] = "; ".join(parts)
    for message in messages.values():
        moment = datetime.fromtimestamp(float(message.get("ts", 0)), timezone.utc)
        if message.get("verdict") == "not_request" or not since <= moment < until:
            continue
        for pr in message.get("prs") or []:
            match = re.fullmatch(r"(.+)#(\d+)", pr if isinstance(pr, str) else str(pr.get("pr") or pr.get("key") or ""))
            if match:
                notes.setdefault((match[1], int(match[2])), f"review requested in Slack: {message.get('permalink')}")
    return notes


def inspect(repo, number, login, since, until):
    pull = gh_lines(f"repos/{repo}/pulls/{number}", "{title, author: .user.login, draft, created_at, merged_at, closed_at, base: .base.ref, mergeable_state, requested: [.requested_reviewers[].login]}")
    if not pull or parse_time(pull[0]["created_at"], timezone.utc) >= until:
        return None
    pull = pull[0]
    base = f"repos/{repo}"
    inside = lambda stamp: stamp is not None and since <= parse_time(stamp, timezone.utc) < until
    reviews = gh_lines(f"{base}/pulls/{number}/reviews?per_page=100", ".[] | {who: .user.login, state, at: .submitted_at}")
    inline = gh_lines(f"{base}/pulls/{number}/comments?per_page=100", ".[] | {who: .user.login, at: .created_at}")
    talk = gh_lines(f"{base}/issues/{number}/comments?per_page=100", ".[] | {who: .user.login, at: .created_at}")
    mine = lambda rows: [row for row in rows if row["who"] == login and inside(row["at"])]
    others = lambda rows: [row for row in rows if row["who"] != login and not row["who"].endswith("[bot]") and inside(row["at"])]
    row = {"repo": repo, "number": number, "title": pull["title"], "author": pull["author"], "open": False}
    if pull["merged_at"] and parse_time(pull["merged_at"], timezone.utc) < until:
        row["status"] = f"merged {pull['merged_at'][:10]}"
    elif pull["closed_at"] and parse_time(pull["closed_at"], timezone.utc) < until:
        row["status"] = f"closed {pull['closed_at'][:10]}"
    else:
        row["open"] = True
        row["status"] = "open" + (f", merged later {pull['merged_at'][:10]}" if pull["merged_at"] else "") + (", draft" if pull["draft"] else "")
    row["my_reviews"] = sorted(mine(reviews), key=lambda item: item["at"])
    stamps = [item["at"] for item in mine(reviews) + mine(inline) + mine(talk)]
    row["my_inline"] = len(mine(inline))
    row["my_comments"] = len(mine(talk))
    row["others_reviews"] = len(others(reviews)) + len(others(inline))
    row["requested_now"] = login in pull["requested"]
    row["base"] = pull["base"]
    row["conflict"] = row["open"] and pull["mergeable_state"] == "dirty"
    verdicts = {}
    for item in sorted(reviews, key=lambda item: item["at"] or ""):
        if item["who"] != login and item["at"] and parse_time(item["at"], timezone.utc) < until and item["state"] in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            verdicts[item["who"]] = item["state"]
    row["approved_by"] = sorted(who for who, state in verdicts.items() if state == "APPROVED")
    row["changes_by"] = sorted(who for who, state in verdicts.items() if state == "CHANGES_REQUESTED")
    row["pushes"] = 0
    if pull["author"] == login:  # commit dates change on every rebase, so force pushes in the timeline are the reliable record
        events = gh_lines(f"{base}/issues/{number}/timeline?per_page=100", '.[] | select(.event == "head_ref_force_pushed" or .event == "committed") | {at: (.created_at // .committer.date)}')
        row["pushes"] = sum(1 for event in events if inside(event["at"]))
        stamps += [event["at"] for event in events if inside(event["at"])]
    if inside(pull["merged_at"]):
        stamps.append(pull["merged_at"])
    row["last_event"] = max(stamps) if stamps else None
    return row


def role(row, login, all_requested):
    if row["author"] == login:
        return "authored" if row["open"] or row["pushes"] or row["my_comments"] or row["my_inline"] or row["others_reviews"] or row["my_reviews"] else None
    if row["my_reviews"] or row["my_inline"]:
        return "reviewed"
    if row["my_comments"]:
        return "commented"
    return "requested" if row.get("note") or (all_requested and row["requested_now"]) else None


def describe(row):
    parts = [row["status"], f"by {row['author']}"]
    if row["base"] not in ("main", "master"):
        parts.append(f"base {row['base']}")
    if row["approved_by"]:
        parts.append("approved by " + ", ".join(row["approved_by"]))
    if row["changes_by"]:
        parts.append("changes requested by " + ", ".join(row["changes_by"]))
    if row["conflict"]:
        parts.append("conflicts with its base now")
    if row["my_reviews"]:
        counts = Counter(item["state"] for item in row["my_reviews"])
        parts.append("my reviews " + ", ".join(f"{state} x{count}" for state, count in counts.items()) + f" (last {row['my_reviews'][-1]['at'][5:10]})")
    for count, label in ((row["my_inline"], "my inline"), (row["my_comments"], "my comments"), (row["pushes"], "pushes"), (row["others_reviews"], "from others")):
        if count:
            parts.append(f"{count} {label}")
    if row.get("note"):
        parts.append(row["note"])
    return f"{row['repo']}#{row['number']}  {row['title']}\n    " + "; ".join(parts)


def numbers_in(path):
    with open(path) as handle:
        return {int(number) for number in re.findall(r"(?:#|pull/)(\d+)", handle.read())}


def check_draft(rows, draft, previous, until):
    mentioned = numbers_in(draft)
    covered = numbers_in(previous) if previous else set()
    cutoff = (until - timedelta(days=8)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print("== STATUS OF THE PRS IN THE DRAFT")
    print("\n".join(describe(row) for row in rows if row["number"] in mentioned))
    active = lambda row: row["role"] != "authored" or row["pushes"] or row["my_comments"] or row["my_inline"] or row["my_reviews"]
    stale = lambda row: row["number"] in covered and (row["last_event"] or "") < cutoff
    missing = [row for row in rows if row["number"] not in mentioned and active(row) and not stale(row)]
    print(f"== NOT IN THE DRAFT ({len(missing)})")
    print("\n".join(f"{row['repo']}#{row['number']} [{row['role']}] {row['title']}" for row in missing))


def main():
    parser = argparse.ArgumentParser(description="List one person's PR activity in a time window.")
    parser.add_argument("--since", required=True, help="inclusive start, a date or an ISO timestamp")
    parser.add_argument("--until", required=True, help="exclusive end, a date or an ISO timestamp")
    parser.add_argument("--login", help="GitHub login (default: the authenticated user)")
    parser.add_argument("--utc-offset", type=int, default=9, help="hours from UTC for bare dates (default 9)")
    parser.add_argument("--check-draft", help="file to check: lists PRs with activity that it does not mention")
    parser.add_argument("--previous", help="the previous entry's text: skips PRs it covers that had no event since")
    parser.add_argument("--all-requested", action="store_true", help="also list every PR with a pending review request")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()

    offset = timezone(timedelta(hours=args.utc_offset))
    since, until = parse_time(args.since, offset), parse_time(args.until, offset)
    login = args.login or subprocess.run(["gh", "api", "user", "--jq", ".login"], capture_output=True, text=True, check=True).stdout.strip()

    notes = bot_records(since, until)
    candidates = search(login, since, args.all_requested) | set(notes)
    with ThreadPoolExecutor(max_workers=8) as pool:
        for found in pool.map(lambda repo: commented_on(repo, login, since), sorted({key[0] for key in candidates})):
            candidates |= found
        rows = list(pool.map(lambda key: inspect(key[0], key[1], login, since, until), sorted(candidates)))
    rows = [row for row in rows if row]
    for row in rows:
        if (row["repo"], row["number"]) in notes:
            row["note"] = notes[(row["repo"], row["number"])]
        row["role"] = role(row, login, args.all_requested)
    rows = [row for row in rows if row["role"]]

    if args.check_draft:
        check_draft(rows, args.check_draft, args.previous, until)
    elif args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    else:
        for name, heading in GROUPS:
            group = [row for row in rows if row["role"] == name]
            if group:
                print(f"== {heading} ({len(group)})")
                print("\n".join(describe(row) for row in group))
    for problem in problems:
        print(f"INCOMPLETE: {problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
