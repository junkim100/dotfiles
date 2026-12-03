---
name: notion-writing
description: Write to Notion using Notion-flavored Markdown so formatting renders cleanly and edits land in the right place. Use before any Notion write, page creation, or edit (including when another skill ends with a Notion edit). Not needed when only reading or searching Notion.
---

# Notion Writing

Notion does not reject bad syntax. It saves what it cannot parse as literal text, so a color command can appear on the page as text, often with no warning. The connector's Markdown dialect changed in October 2026, which makes remembered syntax and older examples the usual cause.

## Before writing

1. Read the connector's specification, `notion://docs/notion-flavored-markdown-spec`, with the Notion fetch tool. If it disagrees with this file, the specification wins.
2. Fetch the target page immediately before editing. The user may be editing it at the same time.
3. Save what you will write to a scratch file and run `python3 <this skill's directory>/scripts/notion_lint.py <file>`. Fix everything it reports.

## Syntax that renders

Checked by a render test on 2026-11-06 from both Claude Code and Codex.

| Goal | Write | Not this |
| --- | --- | --- |
| Cell color | `<td color="blue_bg">` inside `<table>` | `<td>` in a pipe table, `style=`, `bgcolor=` |
| Row color | `<tr color="orange_bg">` | Coloring each cell by hand |
| Column color | `<col color="red_bg" />` in `<colgroup>` | |
| Text color | `<span color="green">` | `<font>`, `<span style="...">` |
| Highlighted words | `<span color="yellow_bg">` | `<mark>` |
| Block background | `<p color="gray_bg">` or `<h4 color="blue_bg">`, with the text on its own line | `{color="blue_bg"}` |
| Empty line | `<p />` | `<empty-block/>` |
| Person or page mention | `<mention url="user://..." />` | `<mention-user>`, `<mention-page>` |
| Toggle | `<toggle>` with the title on the first line, then a blank line and children | `<details>` |
| Line break | `<br />` | |
| Literal tag in text | `` `<tag>` `` in inline code, or `\<tag>` | A bare unsupported tag |

Colors are `gray`, `brown`, `orange`, `yellow`, `green`, `blue`, `purple`, `pink`, and `red`, each with an optional `_bg` for background.

Use a pipe table only when nothing in it needs a color. Anything with a cell, row, or column color must be a `<table>`, and the two forms never mix. Cells are inline-only: bold, inline code, links, `<span>`, and `<br />` work there, and blocks do not. To nest a table or toggle under a bullet, indent it two spaces. A `-` or `+` at the start of a cell, or right after inline code, can turn into a bullet, so use `n/a` in empty cells and rephrase the rest.

Never write a `<link-preview>` or a new synced block. Only preserve the ones already on the page.

## Editing a page

- Prefer `update_content` with the smallest `old_str` that is unique. Never use `replace_content` on a page other people write in: it rewrites their content too.
- On `No matches found`, fetch again and rebuild `old_str` from the new text. Do not retry the same string, because the page has probably changed.
- A full mention tag never matches in `old_str`, in any spelling, and neither does an anchor spanning a mention or `<link-preview>`. The tail of the tag does match: use the last eight characters of the ID, then copy the following lines from the fetch, as in `deedf564" /> \n</p>`.
- Anchor on plain text otherwise. `[#1234](url)` links match as written.
- To test an anchor without changing anything, use one that should match in several places. `Multiple matches found ... Found N matches` proves it is matchable and leaves the page alone. Setting `old_str` equal to `new_str` proves nothing, because it always reports success, and a single match is applied, so use only text that repeats.
- One call can carry several `content_updates`, and one that matches nothing is only reported in `warnings`.

## After writing

1. Read `warnings` in the result if there are any. `unsupported_tag` means literal text and `invalid_attribute` means lost formatting. A clean result proves little, because the commonest failures give no warning and Codex's result may have no `warnings` field at all.
2. Fetch the page, save the part you wrote to a scratch file, and run `notion_lint.py` on it. Notion escapes what it did not apply (`\<td`, `\{color`), and the lint reports those.
3. Fix anything it finds before telling the user the write is done.

## Tool names

The Notion tools have different names by harness, while their syntax and behavior are the same:

- **Claude Code**: `notion-fetch`, `notion-update-page`, `notion-search`, `notion-query-data-sources`, and `notion-get-self` (or `mcp__plugin_notion_notion__*` when using the `notion@dotfiles` plugin).
- **Codex**: `mcp__codex_apps__notion_fetch`, `mcp__codex_apps__notion_notion_update_page`, `mcp__codex_apps__notion_search`, `mcp__codex_apps__notion_notion_query_data_sources`, and `mcp__codex_apps__notion_notion_get_self` (or the `notion@dotfiles` MCP server's `notion-*` tools).
- **agy**: call `call_mcp_tool` on server `notion_notion` (installed from `notion@dotfiles`) with tool names `notion-fetch`, `notion-update-page`, `notion-search`, `notion-query-data-sources`, and `notion-get-self`.
