# Shared plugins

`catalog.json` is the source of truth for dotfiles-managed third-party packages, their full upstream commit IDs and archive checksums, and supported clients. Custom authored skills and adapters stay in `agents/skills/`. Source packages, build output, credentials, and native caches stay outside Git.

Run `bash agents/install.sh` for the complete agent setup. After that, `bash agents/plugins/install.sh` reconciles packages and client integrations independently. Both support `--dry-run`. Python 3, Node, and npm are required for plugins; run `macOS/install.sh` first on a new Mac to install the Brewfile, including Node and npm. NVM is optional, and an existing Node installation on PATH is reused. The plugin installer provisions a missing pnpm command under `~/.local/share/agent-plugins/tools` and links it into `~/.local/bin`. Native Claude Code, Codex, and agy CLI installations are handled by the parent agent installer.

After supported replacements are verified, reconciliation removes retired or unsupported native plugins from the dotfiles marketplace and disables stale Codex configuration entries without an installed package. Plugins from other marketplaces and Claude plugin data are preserved. Run the plugin installer after changing the catalog; pulling Git changes alone does not deploy a new package release. The health check reports enabled plugins that the current catalog does not support.

## Ownership and installation

Verified archives are unpacked into `~/.local/share/agent-plugins/releases/<catalog-digest>/plugins/<name>`. A release contains complete upstream packages, including references, scripts, and assets. The installer checks archive SHA-256 values before extraction, rejects unsafe archive entries, and publishes a release only after validation succeeds. A receipt records hashes of authored files; generated build output may be added without changing those files.

`~/.local/share/agent-plugins/marketplace` points to the selected release. Claude and Codex register this local marketplace as `dotfiles`, and agy installs each supported plugin directly from its verified package directory via `agy plugin install`, which stages `plugin.json`, `mcp_config.json`, and `skills/` into `~/.gemini/config/plugins/<name>`. Their native caches are installation outputs. Portable skills are exported only into clients that do not install that plugin natively (`~/.claude/skills`, `~/.agents/skills`, or `~/.gemini/config/skills`), avoiding duplicate skill listings, and exporting automatically retires stale release links from earlier versions. Native plugins may also expose namespaced commands such as `slack:standup`.

Native manifest versions include the catalog digest. This keeps package selection consistent across Claude Code, the normal Codex home, a custom `CODEX_HOME`, Orca's runtime and per-account Codex homes, and agy. Installation reuses matching verified native plugins and self-heals corrupted caches. For agy, the `+dotfiles.<digest>` version suffix also marks dotfiles-owned plugins so reconciliation retires dropped catalog entries without touching plugins installed from other sources. Changing reviewed pins in the catalog selects a new release; an ordinary rerun does not upgrade upstream versions.

Packaging normalizes native manifest names and versions before recording file hashes. This adjustment is explicit and covered by verification. Each release carries two marketplace files listing the same packages: `.claude-plugin/marketplace.json` for Claude Code and `.agents/plugins/marketplace.json`, the Codex-native format that Codex reads first, with only the plugins the catalog supports there. The release digest includes `RELEASE_FORMAT` from `package_store.py`; bump it when packaging writes a different layout, so machines build a new release instead of reusing one that lacks the change.

Whenever a plugin still exports skill symlinks into `~/.agents/skills` alongside a native Codex plugin, reconciliation disables those exported copies in each Codex home with `[[skills.config]]` path rules and replaces rules of earlier releases. Other skill rules are kept, and the health check reports any duplicated plugin skill in Codex or agy.

A plugin's `omit_skills` lists upstream skills to leave out, `mcp_only` strips all bundled `skills/` and `commands/` (used for Notion so only the remote MCP server ships), and `strip_mcp_headers` strips PAT headers from `.mcp.json` so remote MCP servers such as GitHub use OAuth without a PAT environment variable. `codex_disabled_plugins` names plugins from other marketplaces, such as OpenAI's bundled document plugins, that reconciliation turns off in every Codex home, including homes where Codex has not installed them yet. The health check reports any of them that is enabled again.

The migration accepts the previous dotfiles-managed links into Codex's cache and replaces them with neutral links. After each client's replacements are installed and enabled, the installer disables only the old plugin IDs declared in `legacy_id`. Other marketplaces, plugins, real skill directories, and unrelated symlinks remain untouched. Native CLIs may write local marketplace registration into user settings; machine-specific paths must not be committed.

## Support

| Capability | Claude Code | Codex | agy |
| --- | --- | --- | --- |
| Custom dotfiles skills | Shared source symlinks | Shared source symlinks | Shared source symlinks |
| frontend-design | Native plugin | Native plugin | Native plugin |
| Context7 | Native MCP plugin | Native MCP plugin | Native MCP plugin |
| Playwright | Native MCP plugin | Native MCP plugin | Native MCP plugin |
| Slack | Native plugin (messaging and search skills + MCP) | Native plugin (messaging and search skills + MCP) | Exported skills + local MCP (`agents/agy/setup-mcp.py slack`) |
| GitHub | Native OAuth MCP plugin | Native OAuth MCP plugin | Local MCP (`agents/agy/setup-mcp.py github`) or `gh` CLI |
| Notion | Native OAuth MCP plugin (MCP-only) | Native OAuth MCP plugin (MCP-only) | Native OAuth MCP plugin (MCP-only) |

GitHub (`https://api.githubcopilot.com/mcp/`) and Slack (`https://mcp.slack.com/mcp`) reject open OAuth dynamic registration, so `catalog.json` marks them `"agy": false` and `agents/agy/setup-mcp.py` writes and verifies machine-local entries in `~/.gemini/config/mcp_config.json` (never tracked in Git). Slack's portable skills (`slack-messaging` and `slack-search`) are exported into `~/.gemini/config/skills/` automatically without duplicating native installs in Claude Code or Codex.

Graphify is a pinned command-line tool whose skill is generated at install time, not an upstream plugin package, so [`agents/graphify/install.sh`](../graphify/install.sh) owns it instead of this catalog.

Model requests and browser tasks never run during installation. MCP servers, tool names, language servers, and OAuth connections need client support. Application-managed connectors, synced skills, and credentials retain their own lifecycle.

## Verification and updates

Run `python3 agents/plugins/manage.py doctor`, or add `--json` for structured output. This check reads files only: it does not launch agent CLIs, access credentials, make network requests, repair links, or change configuration. It checks release integrity, shared links, expected native versions and enablement, MCP definitions, and available runtime commands. Failures return nonzero; optional dependency warnings are reported separately. It does not establish OAuth authorization, browser availability, or model execution; test those through the active client when needed.

`python3 agents/plugins/manage.py check` validates the catalog and Claude's tracked enabled-plugin settings. `scripts/check` also runs isolated tests for archive integrity, native installation and reruns, cache independence, failure propagation, local-content protection, and the health check's read-only behavior.

`scripts/upstream-report` lists upstream commits that touch each plugin's directory since its pinned revision. To update a package, review its upstream change, update its full commit and archive checksum in the catalog, run the tests, and rerun `agents/install.sh`. The new catalog digest changes all native package versions, making the selected release explicit. Keep the previous release until the new one is verified. Never copy OAuth grants between agents. Start new sessions after installation so discovery reflects the current packages.

Upstream reference: [Codex plugin packaging](https://developers.openai.com/plugins/build/plugins).
