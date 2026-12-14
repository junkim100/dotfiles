---
name: web-artifact
description: Design, build, update, lint, and browser-verify standalone HTML files and interactive web artifacts (reports, handbooks, explorers, diff viewers, dashboards, visual summaries, and HTML bundles) with full-width layout, light-by-default dark mode, aligned tables, tactile filters, progressive disclosure, and rendered Markdown views. Use automatically whenever creating, updating, or reviewing any HTML file or web artifact. Not for plain-text Markdown docs or creative marketing/brand landing pages (use frontend-design for those).
---

# Web Artifact

Build clean, scannable, verification-checked HTML files and web artifacts that prioritize signal density, alignment, and effortless interaction over decorative chrome. Apply the **Universal defaults** to every HTML file or web artifact, and apply each **Conditional pattern** whenever the artifact uses that structure. When a dedicated release-report skill (such as `model-eval-report`) also applies, keep its schema and branding rules while preserving full-width layout, clean prose, and browser verification.

## Workflow

1. **Design to the defaults below**: choose only the structural patterns the content genuinely needs rather than adding empty tabs, fake diff states, or decorative banners.
2. **Run the static linter before opening a browser**: run `python3 <this skill's directory>/scripts/html_lint.py <file.html>` (pass `--strict` for complex interactive artifacts) and fix every reported layout cap, dash, nested button, or alignment issue.
3. **Verify in a real browser**: inspect the rendered page in Light and Dark mode, check console errors and layout geometry, and visually review screenshots before finishing.

## Universal defaults (apply to every HTML file or artifact)

### Layout and viewport

- **Full-width canvas**: Fill the entire viewport width. Never cap the page, main column, prose, tables, or visuals with `max-width` (`px`, `rem`, `ch`, or `%` caps such as `1080px`, `78ch`, `65ch`). Use small fixed side padding instead, and let text and tables wrap only at the screen edge. Fixed-width sidebars, narrow UI widgets (tooltips, inputs, modals), and `@media (max-width: ...)` responsive breakpoints are fine.
- **Zero horizontal overflow**: Size tables, inputs, chips, and code blocks so the document never scrolls horizontally at standard desktop widths (such as `1440x900`).

### Theme, prose, and clarity

- **Light mode by default, Dark mode toggle**: Always open in Light mode on a clean browser session (`localStorage` empty), and include a clear Dark/Light toggle button persisted in `localStorage`. Define semantic CSS custom properties for every surface, border, text tier, input, `<select>`, badge, active toggle, and comparison card so Dark mode has the same contrast and polish as Light mode.
- **Clean prose**: Never use em dashes, en dashes, or spaced hyphens (` - `) in authored UI copy, headings, labels, tooltips, or descriptions. Use colons, commas, periods, parentheses, middle dots, or arrows instead. Check singular vs. plural counts (`1 file` vs. `2 files`).
- **Compact above-the-fold headers**: Keep the page or tab header slim (roughly 120 to 160 px): title, a single orienting sentence, and an optional one-line inline summary or tag legend so primary content and interactive controls start immediately above the fold.
- **Plain-English clarity**: Never surface opaque badges, cryptic shorthand, or raw lists of filenames/scripts without plain-English explanations of what they mean, when they run, and how separate pieces work together.
- **Offline-friendly packaging**: When a bundle has lazy-loaded data files intended to open locally via `file://`, prefer `<script src="...js">` data chunks over `fetch()` against local JSON so double-clicking the HTML file works without CORS errors.

## Conditional patterns (apply when the artifact uses that feature)

### Tabs and background reference material

- **Content-driven top tabs only**: Organize top-level tabs strictly around the core domains the reader came to inspect. Do not add low-value meta tabs (such as raw file trees, doc inventories, or link lists) unless explicitly requested.
- **Collapse background reference material by default**: Put long explanations, full glossaries, workflow/pipeline diagrams, architecture breakdowns, and secondary status tables behind compact header toggle buttons or collapsed-by-default drawers rather than large always-open banners.

### Stacked tables and column alignment

- **Identical column alignment across stacked tables**: When multiple sections render sibling tables vertically (both interactive tables and rendered Markdown tables), use `table-layout: fixed` with identical `<colgroup>` column widths so columns align vertically at the exact same horizontal positions from section to section instead of shifting per table.
- **Single-line badge columns**: Size status, tag, and owner columns wide enough (with `flex-wrap: nowrap` on tag wrappers) that typical tag combinations remain on one horizontal line rather than wrapping onto two lines when horizontal space is available.
- **Unclipped code and ID columns**: Size identifier, symbol, and filename columns so names plus inline status badges fit without truncation or awkward mid-word line breaks.

### Filters, search, entity pills, and cross-tab jumps

- **Prominent, tactile state toggles**: Present primary state or diff filters (such as `All`, `New`, `Updated`, `Unchanged`, `Removed`) as high-contrast toggle chips with count pills and clear active states.
- **Single-line toolbars with zero duplicated controls**: Keep toolbars on one horizontal line and avoid repeating the same filter buttons in both the toolbar and a filter bar immediately below it.
- **Entity-level filtering and dual views**: When items map to underlying components, categories, or entities, display those entities as clickable pills directly on headers and rows (clicking a pill filters immediately), provide a grouped `<select>` dropdown filter, and offer a view switch (such as grouping by container vs. grouping by entity) when it aids exploration. Never nest `<button>` inside `<button>` (or `<a>` inside `<button>`); use a `div[role="button"]` container for rows/headers that contain clickable pills.
- **Deep search**: Match search queries across titles, filenames, tags, summaries, and nested detail descriptions inside collapsed drawers. Size search inputs wide enough that placeholder text does not clip.
- **Cross-tab jump links**: Make cross-references clickable so selecting a badge or link switches tabs, clears conflicting filters, expands the exact target row or drawer, scrolls it into view, and briefly flashes/highlights it.

### Expansion drawers and Before vs. After diffs

- **Substantive expansion drawers**: Expanding a row or file should reveal concrete substance (what each sub-item actually does, checks, or verifies, plus readable descriptions and relevant markers/metadata), not merely a bare filename or identifier list.
- **Side-by-side Before vs. After diffs**: When comparing against a baseline, show a side-by-side Before vs. After card inside each expanded `Updated` or `Condensed` item (showing verbatim baseline excerpts when content was condensed, and concrete Before vs. After behavior when logic changed). Present `Removed` or `Replaced` items in their own filterable section with jump buttons to their replacements.
- **Fast rendering for large drawers**: Lazily render nested tables only when a row is expanded. For drawers with many sub-items (such as 50 or more rows), paginate initially (for example, first 50 rows plus a `Show all N` button) and provide an inline per-drawer filter input.

### Rendered Markdown views

- **Render Markdown by default**: Whenever an artifact displays full documents or Old vs. New document comparisons, render formatted Markdown (headings, aligned tables, nested lists, inline/fenced code, blockquotes, handling double-backtick code spans cleanly) by default, paired with a `Rendered Markdown` / `Raw text` toggle for inspecting raw source.

## Browser verification before finishing

Before delivering a newly generated or meaningfully updated HTML file or artifact:

1. Run `python3 <this skill's directory>/scripts/html_lint.py <file.html>` and resolve reported errors (plus any relevant warnings).
2. Open the page in a real browser at `1440x900` (if the browser tool blocks `file://`, serve the output directory briefly with `python3 -m http.server 0 --bind 127.0.0.1`, then stop the server and remove temporary screenshots when done):
   - Confirm `0` console errors and `0` console warnings.
   - Confirm full-width layout (`workspaceWidth === viewportWidth`, `document.documentElement.scrollWidth <= window.innerWidth`) and zero layout `max-width` caps.
   - Confirm default Light mode on clean `localStorage` and a working Dark mode toggle with readable contrast.
   - For multi-section tables, measure `getBoundingClientRect().left` across sibling tables to confirm `0px` column drift, zero clipped ID cells, and zero unintended multi-line wrapping in tag columns.
   - Check compact header heights (primary content/controls visible above the fold) and exercise interactive controls (tabs, filters, dropdowns, deep search, expanded drawers, Before/After diffs, cross-tab jumps).
   - Visually inspect screenshots in both Light and Dark mode and fix any layout, wrapping, or contrast defect before finishing.

### Browser tools by harness

- **Inside Orca (any harness):** prefer `orca browser` (see the `orca-cli` skill) unless the user or project names another browser tool.
- **Playwright MCP (`playwright@dotfiles`):** `browser_navigate`, `browser_resize`, `browser_console_messages`, `browser_evaluate`, `browser_click`, `browser_take_screenshot`, and `browser_close` (in Claude Code and Codex directly; in `agy` via `call_mcp_tool` on server `playwright_playwright`).
