#!/usr/bin/env python3
"""Prune the review folders of merged PRs down to their records.

A review leaves large working files behind: each worker's checkout of the repository, Python environments, uv caches, temporary folders, probes, and logs. They sit in ~/.local/state/slack-pr-review/reviews/ (the Slack loop), ~/.local/state/pr-review/reviews/ (pr-review's ledger), ~/.local/state/pr-review/orchestrate/ (pr-review-orchestrate runs), and the workers' scratch space /tmp/slack-pr-review/. Once a PR is merged nobody reviews it again, so this script removes all of that and keeps only the records (KEEP below): the report and summary, the pr-review ledger record (review.json and outcome.json, which `ledger.py outcomes` and `stats` read), each stage's review.md, done.json, and ledger, and what was posted (post/, and each fix check's fixcheck.md, summary.json, payload.json, and posted.json). A folder with no record left is removed whole, and so is every scratch entry of the PR under /tmp/slack-pr-review/ (named `<N>`, `<N>-...`, or `<owner>-<repo>-<N>-...`).

A folder is pruned only when all of these hold:
- it names its PR: a record file in it (summary.json, review.json, or a stage's ledger/review.json) or its name gives owner/repo#N, and the number appears in its name;
- GitHub says the PR was merged more than --grace-hours ago (default 24);
- the Slack loop holds no review of that PR that is queued, running, waiting for the user's post decision, or tracked (state.py's REVIEW_ACTIVE and REVIEW_TRACKED);
- nothing in the folder, or in its subfolders one level down, changed within --grace-hours, so a review started on an already merged PR is left alone while it runs.
Nothing is removed for a PR GitHub could not be asked about.

Removed entries are first moved into ~/.local/state/slack-pr-review/cleanup-trash/, which is instant, and a detached process then deletes them, so a tick that runs this script does not wait for large trees to go. Every pruned folder is logged with what was removed in ~/.local/state/slack-pr-review/cleanup.log. `--dry-run` prints what would be pruned and why the other candidates are left. Runs on the macOS system Python (3.9).
"""

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from fnmatch import fnmatchcase

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True  # importing state must not leave __pycache__ in this git checkout
import state  # noqa: E402  # pyright: ignore[reportMissingImports]

PR_REVIEW = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "pr-review")
# Each folder directly under these holds one review, or one orchestrated run, of one PR.
ROOTS = (os.path.join(state.HOME, "reviews"), os.path.join(PR_REVIEW, "reviews"), os.path.join(PR_REVIEW, "orchestrate"))
SCRATCH = os.environ.get("SLACK_PR_REVIEW_SCRATCH") or "/tmp/slack-pr-review"
TRASH = os.path.join(state.HOME, "cleanup-trash")
LOG = os.path.join(state.HOME, "cleanup.log")
LOCK = os.path.join(state.HOME, "cleanup.lock")
# The record files a pruned folder keeps, relative to it; `*` matches within one path segment.
KEEP = (
    "report.md", "review.md", "summary.json", "review.json", "outcome.json",
    "post/*",
    "fix-*/fixcheck.md", "fix-*/summary.json", "fix-*/payload.json", "fix-*/posted.json",
    "*/review.md", "*/done.json", "*/ledger/*",
)
KEEP_PARTS = [pattern.split("/") for pattern in KEEP]
PR_REF = re.compile(r"^([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#(\d+)$")
NUMBERED = re.compile(r"^(\d{1,6})(?:-|$)")
SAFE = re.compile(r"^[A-Za-z0-9_.-]+$")


def matches(parts, pattern):
    return len(parts) == len(pattern) and all(fnmatchcase(a, b) for a, b in zip(parts, pattern))


def kept(parts):
    return any(matches(parts, pattern) for pattern in KEEP_PARTS)


def may_hold_records(parts):
    return any(len(pattern) > len(parts) and matches(parts, pattern[:len(parts)]) for pattern in KEEP_PARTS)


def plan(folder):
    """(paths to remove, number of record files kept) for one review folder; a subfolder with no record in it is removed whole."""
    def visit(path, parts):
        removals, records = [], 0
        for entry in sorted(os.scandir(path), key=lambda e: e.name):
            rel = parts + [entry.name]
            if entry.is_dir(follow_symlinks=False) and may_hold_records(rel):
                below, count = visit(entry.path, rel)
                if count:
                    removals += below
                    records += count
                else:
                    removals.append(entry.path)
            elif entry.is_file(follow_symlinks=False) and kept(rel):
                records += 1
            else:
                removals.append(entry.path)
        return removals, records
    removals, records = visit(folder, [])
    return ([folder] if removals and not records else removals), records


def last_change(path):
    """Newest mtime of the path, its entries, and their entries; symlinks are not followed."""
    newest = os.lstat(path).st_mtime
    if not os.path.isdir(path) or os.path.islink(path):
        return newest
    for entry in os.scandir(path):
        newest = max(newest, entry.stat(follow_symlinks=False).st_mtime)
        if entry.is_dir(follow_symlinks=False):
            try:
                for sub in os.scandir(entry.path):
                    newest = max(newest, sub.stat(follow_symlinks=False).st_mtime)
            except OSError:
                pass
    return newest


def changed_since(path, since):
    """True when the path changed after `since` (epoch seconds), or cannot be read, so it is left alone."""
    try:
        return last_change(path) > since
    except OSError:
        return True


def read_json(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def recorded_pr(folder):
    """owner/repo#N that a record file in the folder names, or None."""
    summary = read_json(os.path.join(folder, "summary.json"))
    if isinstance(summary, dict) and PR_REF.match(str(summary.get("pr") or "")):
        return summary["pr"]
    ledgers = [os.path.join(folder, "review.json")]
    try:
        ledgers += sorted(os.path.join(e.path, "ledger", "review.json") for e in os.scandir(folder) if e.is_dir(follow_symlinks=False))
    except OSError:
        pass
    for path in ledgers:
        record = read_json(path)
        if isinstance(record, dict) and record.get("repo") and record.get("pr"):
            pr = "{}#{}".format(record["repo"], record["pr"])
            if PR_REF.match(pr):
                return pr
    return None


def named_pr(name, repos):
    """owner/repo#N from a name that starts with <owner>-<repo>-<N>-, or None."""
    for repo in repos:
        prefix = repo.replace("/", "-") + "-"
        if name.startswith(prefix):
            m = re.match(r"(\d+)-", name[len(prefix):])
            if m:
                return "{}#{}".format(repo, m.group(1))
    return None


def folders(repos):
    """[(path, owner/repo#N or None)] for every review folder under ROOTS; adds the repositories the records name to `repos`, so a folder without a record is matched by name against them too."""
    entries = []
    for root in ROOTS:
        if os.path.isdir(root):
            entries += [e for e in sorted(os.scandir(root), key=lambda e: e.name) if not e.name.startswith(".") and e.is_dir(follow_symlinks=False)]
    recorded = [recorded_pr(e.path) for e in entries]
    repos.update(pr.split("#")[0] for pr in recorded if pr)
    found = []
    for entry, pr in zip(entries, recorded):
        pr = pr or named_pr(entry.name, sorted(repos))
        if pr and "-{}-".format(pr.split("#")[1]) not in entry.name + "-":
            pr = None  # the record and the folder name disagree; leave it alone
        found.append((entry.path, pr))
    return found


def scratch_entries(repos, loop_repos):
    """[(path, owner/repo#N)] for the scratch entries under SCRATCH that belong to a PR; a bare number counts only when the loop watches one repository."""
    found = []
    if not os.path.isdir(SCRATCH):
        return found
    for entry in sorted(os.scandir(SCRATCH), key=lambda e: e.name):
        pr = named_pr(entry.name, repos)
        m = NUMBERED.match(entry.name)
        if pr is None and m and len(loop_repos) == 1:
            pr = "{}#{}".format(loop_repos[0], m.group(1))
        if pr:
            found.append((entry.path, pr))
    return found


def github_states(prs):
    """{owner/repo#N: {"state", "mergedAt"} or None (no such PR)}, one GraphQL call per 50 PRs of a repository; PRs GitHub did not answer for are left out."""
    by_repo = {}
    for pr in prs:
        repo, number = pr.split("#")
        by_repo.setdefault(repo, set()).add(int(number))
    answers = {}
    for repo, numbers in sorted(by_repo.items()):
        owner, name = repo.split("/", 1)
        if not (SAFE.match(owner) and SAFE.match(name)):
            continue
        numbers = sorted(numbers)
        for i in range(0, len(numbers), 50):
            chunk = numbers[i:i + 50]
            fields = " ".join("p{0}: pullRequest(number: {0}) {{ state mergedAt }}".format(n) for n in chunk)
            query = 'query {{ repository(owner: "{}", name: "{}") {{ {} }} }}'.format(owner, name, fields)
            try:
                # gh exits 1 when one number is not a PR but still prints the data for the others.
                out = subprocess.run(["gh", "api", "graphql", "-f", "query=" + query], capture_output=True, text=True, timeout=60)
                data = json.loads(out.stdout or "null")
            except (OSError, ValueError, subprocess.TimeoutExpired):
                continue
            found = ((data or {}).get("data") or {}).get("repository")
            if not isinstance(found, dict):
                continue
            for n in chunk:
                key = "p{}".format(n)
                if key in found:
                    answers["{}#{}".format(repo, n)] = found[key]
    return answers


def delete(path):
    """Delete a file or tree, making read-only folders writable if a first pass leaves something."""
    if os.path.isdir(path) and not os.path.islink(path):
        subprocess.run(["rm", "-rf", path], capture_output=True)
        if os.path.lexists(path):
            subprocess.run(["chmod", "-R", "u+rwx", path], capture_output=True)
            subprocess.run(["rm", "-rf", path], capture_output=True)
    elif os.path.lexists(path):
        os.unlink(path)


def empty_trash():
    """Delete everything earlier runs moved into TRASH; a second emptier exits at once."""
    os.makedirs(state.HOME, exist_ok=True)
    with open(LOCK + ".trash", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return 0
        if os.path.isdir(TRASH):
            for name in sorted(os.listdir(TRASH)):
                delete(os.path.join(TRASH, name))
    return 0


def start_emptier():
    """Empty the trash in a detached process that outlives this one; returns its pid."""
    child = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--empty-trash"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    return child.pid


def short(path):
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path.startswith(home + os.sep) else path


def parse_time(value):
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def prune(args):
    data = state.load()
    loop_repos = sorted(data.get("repos") or {})
    held = {pr for pr, record in data["reviews"].items() if record.get("status") in state.REVIEW_ACTIVE + state.REVIEW_TRACKED}
    held_numbers = {pr.split("#")[1] for pr in held}
    repos = set(loop_repos)
    candidates = []  # (pr, path, removals, records, scratch)
    unknown = []
    for path, pr in folders(repos):
        try:
            removals, records = plan(path)
        except OSError as exc:
            print("leave {}: cannot read it ({})".format(short(path), exc))
            continue
        if not removals:
            continue
        if pr is None:
            unknown.append(path)
            continue
        candidates.append((pr, path, removals, records, False))
    for path, pr in scratch_entries(sorted(repos), loop_repos):
        candidates.append((pr, path, [path], 0, True))
    if args.dry_run:
        for path in unknown:
            print("leave {}: no record or name says which PR it reviewed".format(short(path)))
    if not candidates:
        print("cleanup: nothing to prune")
        return 0
    answers = github_states({c[0] for c in candidates})
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=args.grace_hours)
    ready, reasons = [], {}
    for pr, path, removals, records, scratch in candidates:
        info = answers.get(pr, "unasked")
        if info == "unasked":
            reason = "GitHub did not answer"
        elif not info or info.get("state") != "MERGED":
            reason = "not merged" if info else "no such PR on GitHub"
        elif parse_time(info["mergedAt"]) > cutoff:
            reason = "merged less than {:g} hours ago".format(args.grace_hours)
        elif pr in held or (scratch and pr.split("#")[1] in held_numbers):
            reason = "the Slack loop still has a review of it open"
        elif changed_since(path, time.time() - args.grace_hours * 3600):
            reason = "changed within {:g} hours, or unreadable".format(args.grace_hours)
        else:
            ready.append((pr, path, removals, records, scratch, info["mergedAt"][:10]))
            continue
        reasons.setdefault((pr, reason), []).append(path)
    if args.dry_run:
        for (pr, reason), paths in sorted(reasons.items()):
            print("leave #{} ({} folders or entries): {}".format(pr.split("#")[1], len(paths), reason))
        for pr, path, removals, records, scratch, merged in ready:
            if scratch:
                print("would remove #{} scratch {} (merged {})".format(pr.split("#")[1], short(path), merged))
            else:
                names = ", ".join(os.path.relpath(p, path) if p != path else "the whole folder" for p in removals)
                print("would prune #{} {} (merged {}): remove {}; keep {} record files".format(pr.split("#")[1], short(path), merged, names, records))
        print("cleanup: dry run, {} folders or scratch entries would be pruned".format(len(ready)))
        return 0
    unanswered = {pr for pr, reason in reasons if reason == "GitHub did not answer"}
    if unanswered:
        print("cleanup: GitHub did not answer for {} PRs; their folders are left for the next run".format(len(unanswered)))
    if not ready:
        print("cleanup: nothing to prune")
        return 0
    os.makedirs(state.HOME, exist_ok=True)
    with open(LOCK, "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            print("cleanup: another cleanup is running; skipped")
            return 0
        batch = os.path.join(TRASH, now.strftime("%Y%m%dT%H%M%SZ") + "-{}".format(os.getpid()))
        os.makedirs(batch, exist_ok=True)
        moved = 0
        scratch_counts = {}
        prs = set()
        with open(LOG, "a") as log:
            for pr, path, removals, records, scratch, merged in ready:
                for removal in removals:
                    if not os.path.lexists(removal):
                        continue
                    try:
                        os.rename(removal, os.path.join(batch, "{}-{}".format(moved, os.path.basename(removal))))
                        moved += 1
                    except OSError:
                        delete(removal)
                number = pr.split("#")[1]
                prs.add(pr)
                if scratch:
                    scratch_counts.setdefault((number, merged), []).append(os.path.basename(path))
                    log.write("{} removed #{} scratch {}\n".format(state.now_iso(), number, path))
                    continue
                names = [os.path.relpath(p, path) if p != path else "the whole folder" for p in removals]
                log.write("{} pruned #{} {} (merged {}): removed {}; kept {} record files\n".format(state.now_iso(), number, path, merged, ", ".join(names), records))
                print("#{} (merged {}): pruned {}, removed {} entries, kept {} record files".format(number, merged, short(path), len(removals), records))
        for (number, merged), names in sorted(scratch_counts.items()):
            print("#{} (merged {}): removed {} scratch entries under {}".format(number, merged, len(names), SCRATCH))
    print("cleanup: pruned {} folders or scratch entries of {} merged PRs; they are deleted in the background (log {})".format(len(ready), len(prs), short(LOG)))
    return 0


def main():
    parser = argparse.ArgumentParser(description="Prune the review folders and scratch entries of merged PRs down to their records.")
    parser.add_argument("--dry-run", action="store_true", help="print what would be pruned and why the rest is left, without changing anything")
    parser.add_argument("--grace-hours", type=float, default=24, help="prune only PRs merged, and folders untouched, for at least this long (default 24)")
    parser.add_argument("--empty-trash", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.empty_trash:
        return empty_trash()
    code = prune(args)
    # Also picks up what an emptier that was stopped early left behind.
    if not args.dry_run and os.path.isdir(TRASH) and os.listdir(TRASH):
        start_emptier()
    return code


if __name__ == "__main__":
    sys.exit(main())
