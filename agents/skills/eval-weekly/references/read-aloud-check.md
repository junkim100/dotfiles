# Read-aloud check

The writer has read every source, so a term that feels obvious to the writer can still stop the user in the meeting. An independent reader who sees only the entry finds those lines before the user does. It also sees last week's entry, as the team has, so it can catch explanations that were already given. The check runs on every entry, including a draft-only one, after the coverage check and before anything is published.

## Starting the reader

Every worker in this skill is an Orca worker started through the `orchestration` skill, never a harness subagent tool. The user asked for this explicitly.

1. Load the guide once with `orca skills get orchestration`, as that skill says.
2. Fill in the brief below and save it to a scratch file.
3. Run the delegation gate as `AGENTS.md` requires. The reader edits nothing and writes only its own findings file, so say that in `--context`.
4. Start one worker from a different harness than the writer, so the last reader is not the model that wrote the text: `--agent codex` when Claude Code or agy wrote the entry, `--agent claude` when Codex did. Leave model and effort to the harness default:

```bash
orca orchestration worker-start --spec-file <brief file> --task-title "Read-aloud check" --worktree current --agent codex
```

5. Wait for the worker the way the `orchestration` guide says, which currently means ending your turn until Orca wakes you.

If Orca is unavailable, the gate returns `FLAT`, or the worker fails twice, go through the entry line by line yourself with the same list and say in the final message that the check was not independent. Do not fall back to a subagent tool.

## Using the findings

The findings show where a reader got lost, not what the facts are. Fix each real one from your own evidence, and use the suggested wording only where it matches that evidence, because the reader has none. Keep text the user dictated unless it is unclear, and then raise it instead of rewording it. Do not run a second round. The final message gives the number of findings fixed and names any left as they were.

## Worker brief

Fill in `{ENTRY}`, `{PREVIOUS}` (last week's entry), `{STYLE}` (the absolute path of `references/style.md`), and `{OUT}`.

> You are checking a weekly progress entry before its author reads it aloud at a team meeting. Read only these three files: the entry `{ENTRY}`, last week's entry `{PREVIOUS}`, and the style file `{STYLE}`. Do not open the repository, GitHub, Slack, Notion, or any session, because the point is to see only what a teammate sees. You are a teammate who works on the same benchmarks and infrastructure, who read last week's entry, and who has not read these PRs.
>
> Go through the entry line by line and report:
>
> - a term, abbreviation, or label a teammate could not explain
> - a bare reference such as `이 검사` or `그 문제` with nothing named earlier in the same bullet
> - an event compressed so far that you cannot tell who did what
> - a chain of causes that should be split into bullets
> - a number without its unit, denominator, or settings
> - two lines that contradict each other
> - background this team already knows
> - an explanation last week's entry already gave. Naming the PR or project and saying what is new this week is fine
> - any break of a rule in the style file
>
> The entry is short on purpose. PR review lines and status lines are one line by design, and work already explained last week gets only its name and what is new. Report a line only if a teammate would be stuck or misled by what it says, never because more detail could be added. Skip matters of taste. Do not judge whether a claim is true: you cannot, and another step covers that. Report at most 10 rows.
>
> Write `{OUT}` as a Markdown table with the columns `line` (the start of the line, quoted), `problem`, `question a teammate would ask`, and `suggested wording`. Write the wording in Korean with English technical terms kept in English, and leave it blank when a fix needs facts you do not have. Order the rows by how likely the question is. If nothing is wrong, write one line saying so. Edit no other file. If you cannot write `{OUT}`, put the table in your `worker_done` message. A clean run and a run with findings both count as completed.
