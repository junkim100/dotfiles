# Source discovery

Use available authenticated connectors and local read-only commands. Resolve identities and schemas instead of hardcoding them, exhaust pagination for the requested scope, and record failures or truncation rather than presenting a partial search as complete.

Convert event timestamps to the reporting timezone. Search APIs with day-only boundaries need a day of margin on either side; filter the results to the exact window afterward. Prefer an event's author and submitted time over its container's modification date.

## GitHub: github_activity.py

The groups in its output:

| Group | Meaning | What to do |
| --- | --- | --- |
| `AUTHORED` | The user's PRs with activity in the window, and every one still open at its end, with base branch, reviewer approvals, and conflicts | Report PRs with pushes or review activity. A quiet open PR needs a line only if it is part of a stack or a carry-over |
| `REVIEWED` | PRs with the user's reviews or inline comments in the window | One line each. `APPROVED` means an approval; `COMMENTED` alone means the review is still in progress unless the PR merged |
| `COMMENTED ONLY` | Conversation comments only | Decide from the comment whether it was a review or a passing remark |
| `REQUESTED, NO GITHUB ACTIVITY` | The review bot or Slack recorded a request, with no GitHub event from the user | Read its bot thread if it has one, then search Slack for the PR number. An approval given only in Slack belongs in the report, and a review underway belongs under `[WIP]` |

On an authored PR, `my reviews COMMENTED` are replies to review threads. Status is as of `--until`, so `open, merged later` means it was still open at the cutoff. Conflicts are as of now. It uses `~/.local/state/slack-pr-review/state.json` when that file exists; without it, the requested group is empty and Slack is the only record of those requests. In `review loop:` notes, `tracking` means the review is posted and fixes are awaited, `awaiting_post` means a draft or follow-up waits for the user's reply, `approved` means the user approved, `closed` means the PR closed or merged while tracked, and `skipped` gives its reason. The note also names who asked and the `bot thread <channel> <ts>`. A line starting with `INCOMPLETE` means a source failed.

For the content of a bullet, read the PR body, then `gh api repos/<repo>/pulls/<n>/comments --paginate` filtered by `created_at` for the actual findings and author replies. Skip bots. Read linked commits, CI results, or run evidence only as needed to support the report, not to start a new review. No commits, pushes, reviews, or comments are authorized by this workflow.

## PR review bot DM

The PR Review Bot's DM with the user (`D0CCLJQ0GAG`) is the best record of the PRs the user was asked to review since the bot started on 2026-10-27. Each PR has one thread. `github_activity.py` reads the bot's local state, so these PRs already appear with a `review loop:` note.

Read the channel itself when the state file is missing or the list looks wrong: `slack_read_channel` with `response_format: detailed` and `oldest` (epoch seconds) about two weeks before the window. Keep the roots whose latest reply falls inside the window, because a review started earlier can still be active. A root reads `#N review started`, `Review request to your team`, or `Review request unclear`, and a `merged` reaction marks a merged PR.

For one PR, `slack_read_thread` with `limit: 3` returns the root and the newest replies, which usually show how it ended. The full thread holds `review ready` with `What it does`, `Verdict`, and the drafted comments, then `Posted to GitHub`, `Fix check ready`, `Tracking ended`, and the user's own replies. Threads run to dozens of long replies, so read one whole only when the report needs it.

The bot drafts and the user decides, so a thread alone is not a review by the user. Count it once the thread shows `Posted to GitHub` or an approval, or the user says they approved. A draft waiting for `post` or a request answered with `skip` is not a review, and drafted comments the user did not post are not findings.

The channel does not cover the user's own PRs, reviews from before the bot existed, or reviews done outside it. GitHub stays the source for those.

## Sessions: session_index.py

It covers Claude Code and Codex homes, including Orca-managed accounts, and dates each session by its user turns. Read the top groups by worktree first: they are what the user actually did. Repeated openings at the end are workers and loop ticks, so read them only when a result you need is not in the parent session.

Use `--show <id prefix>` for sessions that explain a workstream or show work with no PR. It prints each user turn with the final reply, in the report timezone, cut at `--width` characters (default 1500) with a marker, so raise `--width` for a reply you need in full. A reply is a claim, not proof: check commands, outputs, or artifacts before reporting execution, passing tests, or a completed run. Merge a session's results with its workstream rather than reporting sessions.

When the index does not surface something, search it with `orca search "<identifier>" --since <iso> --sort newest --json`, using `--scope conversation` to skip tool output. It searches this machine only, and this session may be the top hit. Cross-check dates between GitHub and the sessions: a PR with no matching session, or the reverse, usually means something was missed. A missing or unreadable history is a coverage gap, not proof of no work. Orca terminals are worth reading only for work that never reached a transcript: use the `orca-cli` skill's guide, and never send input to them.

## Slack

Read the installed Slack search skill, then use the connected search and thread tools. Results are large and may be saved to a file; read that file with a filter rather than searching again. If a cursor fails with `invalid_cursor`, narrow the date range and search again.

1. Search the user's own messages in the window with `from:<@ID> after:<date>` and `channel_types: public_channel,private_channel`. An unrestricted search also returns DM small talk, login codes, and pasted credentials. Open DMs only with a specific identifier in hand. Read the full thread for every hit that matters, because a thread started earlier may hold this week's decisive reply. The user's ID is in the Slack tool descriptions under Claude Code; in Codex or agy, get it from `slack_read_user_profile` with no arguments.
2. Search each PR number from the requested group, and any PR with no recorded GitHub review from the user. Approvals such as `LGTM` often live only in a thread.
3. Search the workstream names and identifiers from the sessions. Requests from other teams that the user ran on their behalf count as work.

Capture the user's role, the decision, any blocker, and any follow-up that changes the interpretation. Search hits, bot summaries, and unfurls alone do not establish completion. An image or file pointer is not the numeric result itself; follow it. Do not post messages or change reactions. Use stable permalinks for citations.

## Google Calendar

Call `list_events` once on the primary calendar with `startTime`, `endTime` (local time, no offset), and `orderBy: startTime`. In Codex the tool is `mcp__codex_apps__google_calendar_search_events`, with `time_min` and `time_max` (RFC3339), `calendar_id: primary`, and `timezone_str: Asia/Seoul`, and you follow `next_page_token`. In agy, skip calendar if no Google Calendar MCP is connected and record the gap. The result is long, so do not repeat it.

Use it to confirm, not to list. A `Recording` or `Chat` attachment shows a meeting took place; the event alone shows only that it was scheduled, and `responseStatus: declined` means the user did not attend. An event's title does not say who presented or what was decided, so follow up in Slack or Notion before reporting anything from it. Skip routine series: daily and weekly meetings, all-hands, meals, focus time, and 1:1s. Study sessions and research meetings are the useful ones. An interview on the calendar marks something to leave out. Attached notes may sit in a Workspace account the Drive connector cannot reach; on `Requested entity was not found`, move on.

## Notion and the evaluation wiki

Use `notion-search` with an empty `query`, `filters.created_by_user_ids: ["me"]`, and `filters.created_date_range` for documents the user wrote during the window. Keyword queries miss pages here. The user asks for meeting-preparation pages to be reported, so check for them specifically. Edits to other people's pages do not show up in search on this plan, so they surface only through sessions and Slack. Edits by others and synced blocks can look like the user's work, so inspect content before attributing it.

Read the wiki as an index to evidence, not a replacement for live Notion and Slack. Grep these large files rather than reading them: `weekly-meeting-logs.md` locates report history, `raw-source-status.md` describes coverage limits, and `raw-manifest.md` maps `raw/...` citations to original URLs. Verify claims used in the entry.

Agent memory under `~/.claude/projects/<encoded-solar-system-path>/memory/` (for example `-Users-<user>-solar-system`) records the state of ongoing work and local context kept outside this repository. Claude Code loads its index automatically, and Codex and agy do not, so read `MEMORY.md` there yourself and open the entries that matter, starting with `reference_eval_weekly_notion.md`. Treat it as a lead and confirm status from GitHub or the artifact it names.

## Coverage check

Before writing, confirm that each source was read, with pagination finished or a specific limitation recorded, and that contradictions were explained from primary evidence. If a connector is unavailable, finish the useful work and scope the report accurately. Never claim comprehensive coverage or a successful write that was not verified.
