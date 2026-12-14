# Personal Agent Instructions

## Automatic Skills

Load these skills without waiting for an explicit invocation, scoped to the current task:

- `test-audit`: whenever writing, modifying, or reviewing tests (including regression tests during bug fixes). Audit a broader suite only when requested.
- `doubt-driven-development`: whenever planning, implementing, debugging, or reviewing work whose correctness depends on an unverified assumption that could invalidate results, lose data, waste an expensive run, or require substantial rework. Skip for mechanical edits and straightforward changes; reuse relevant verification already done.
- `notion-writing`: before any Notion write (including when another skill or task ends with a Notion edit). Reading or searching Notion does not need it.
- `web-artifact`: whenever creating, updating, or reviewing any HTML file or web artifact (reports, handbooks, explorers, diff viewers, dashboards, visual summaries, or HTML bundles). Skip only for plain-text Markdown docs or creative marketing/brand landing pages (which use `frontend-design`).

## Writing Style

- **No hard-wrapped prose**: keep one logical line per paragraph, list item, or heading in markdown files, docs, and commit message bodies. Never wrap prose at a column width; let code, docstrings, and comments follow the language formatter. Reflow touched paragraphs in existing hard-wrapped files and verify content is unchanged on bulk reflows.
- **No em dashes or en dashes**: never use em dashes or en dashes in prose (chat replies, markdown, docstrings, comments, commit messages, PR descriptions). Rewrite with a period, colon, comma, or parentheses instead, and never swap in a spaced hyphen (` - `) as a stand-in. Compound-word hyphens, hyphen/to ranges, and verbatim quotes are fine.
- **Full-width HTML artifacts**: pages, reports and dashboards fill the viewport width. Never cap the page, main column, prose, tables or visuals with `max-width` (px, rem, `ch` or `%` caps such as `1080px`, `78ch`, `65ch`). Use small fixed side padding instead, and let text and tables wrap only at the screen edge. Fixed-width sidebars are fine.

## Session Privacy

- **Never publish agent session or transcript links**: never include a Claude, Codex, ChatGPT, or agy conversation URL, share link, cloud session URL, or raw session ID intended to reach a conversation in any outward-facing text (PRs, issues, commits, comments, docs, Slack, email). Attribution trailers without links are fine; if the user explicitly asks for a session link in a specific place, share it only there.

## Orca Delegation Gate

Applies only inside an Orca Run as a dispatched worker (preamble names a coordinator handle and dispatch capability) or as root coordinator (no coordinator handle). Every other session ignores this section. Native read-only subagents for local workspace reads do not need this gate; skip it for work finished in a handful of tool calls.

- Before creating or requesting any additional Orca worker (`orca orchestration worker-start` or escalation), read `~/.local/share/jev-delegation/ORCHESTRATION-GATE.md` and run `jev-delegation` with all four flags (`--parent-task`, `--proposed-task`, `--reason`, `--context`). Branch on `decision` only (`DELEGATE`, `FLAT`, `UNAVAILABLE`), never `topology`.
- Once you have dispatched any Orca worker, tending the mailbox (`orca orchestration check --terminal <you> --wait` and `--all`, never `inbox`) is your only job until every worker settles.
