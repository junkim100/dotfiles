# Dotfiles Agent Rules

## Scope

This repository manages reproducible personal configuration for macOS and Ubuntu. Prefer explicit symlinks and idempotent installers over generated configuration or hidden migration logic.

The supported agent CLIs are Claude Code, Codex, and Antigravity CLI (`agy`). Do not add installers, adapters, skill paths, or instructions for other agent CLIs.

`AGENTS.md` is the canonical source of repository instructions and is read directly by current Claude Code, Codex, and agy. Do not create `CLAUDE.md` files or compatibility links. Personal instructions belong in `agents/AGENTS.md`; Claude Code loads that source through `~/.claude/rules/agents.md`, Codex through `AGENTS.md` in each Codex home (including Orca homes), and agy through `~/.gemini/AGENTS.md`.

## Ownership

- `macOS/` owns macOS-specific configuration and installation.
- `ubuntu/` owns Ubuntu-specific configuration and installation.
- `common/` owns canonical configuration used by two or more platforms. Platform paths may remain as compatibility symlinks when deployed home-directory links still target them.
- `agents/` owns shared personal instructions, custom agent skills, the third-party plugin catalog, shared settings/statusline/hook helpers (`merge-settings.py`, `statusline-command.sh`, `eval-wiki-hook`), and agent installation. `agents/install.sh` installs the shared pieces, runs the Codex, Claude Code, and agy installers, reconciles `agents/plugins/catalog.json` for Claude, Codex, and agy, then installs Graphify.
- `agents/claude-code/` owns Claude Code settings and its installer. `agents/codex/` owns Codex CLI installation, TUI status line (`configure-tui.py`), and its integration. `agents/agy/` owns agy settings, hooks registration, local MCP setup (`setup-mcp.py`), and its installer. Keep application-specific settings and installation here; keep shared instructions, skills, and helpers at the top of `agents/`.
- `agents/graphify/` owns the pinned Graphify CLI version and the generated skill it links into every skill discovery path.
- `scripts/lib/install.sh` owns shared Bash installer argument handling, progress, diagnostics, downloads, and cleanup. `scripts/link-file` owns managed symlinks, `scripts/tests/` owns isolated installer regression tests and repository lints, and `scripts/git-hooks/` owns the Git hooks that the platform installers enable through `core.hooksPath`.
- `Casks/` makes the repository a Homebrew tap. It holds casks that Homebrew itself does not offer, and `macOS/Brewfile` taps the repository by URL so `brew bundle` can install them.
- `lazyvim/` is a Git submodule backed by `junkim100/lazyvim`.

## Safety

- Never commit credentials, tokens, cookies, machine-generated state, caches, application lock files, or private environment files.
- The repository is private because skills and casks describe internal work systems. Keep it private, and keep `gh` signed in on each machine so the background pull and the Homebrew tap can authenticate.
- Preserve unrelated tracked modifications and untracked files. Never stage them as part of another task.
- Do not use broad staging commands such as `git add -A` from the repository root when unrelated work exists. Stage explicit paths.
- Do not commit or push unless the user explicitly requests it.
- Never replace a real configuration directory with a file symlink; fail instead.
- All installers must derive the repository root from their own path and use `scripts/link-file` for managed symlinks.
- Parent-repository installers must source `scripts/lib/install.sh`, call `install_init` before taking action, and support `--dry-run` and `--help`. Use `run_installer` to propagate previews to nested installers; preview external installers with `run` when they do not support dry runs.
- Required commands must fail visibly with their exit status. Do not suppress installation failures with `|| true`; optional skips must explain what is missing. Reuse existing tools by default and keep upgrades explicit.
- Edit the tracked source rather than the live file under `~/.config` when a managed symlink exists.
- Do not run the full macOS or Ubuntu installer merely for validation because those scripts install packages and alter live configuration. Validate them with `--dry-run`, which prints every action and changes nothing.

## Changes

- Keep platform-specific paths self-contained under their platform directory.
- When multiple platforms intentionally use identical configuration, keep one canonical file under `common/` and point installers and compatibility symlinks to it.
- Keep every custom authored skill under `agents/skills/` and link it into `~/.agents/skills` for Codex. Claude Code must use symlinks in `~/.claude/skills`, and agy symlinks in `~/.gemini/config/skills`, that resolve to those same canonical skill directories. Create these links directly from the canonical directories. Do not add application-specific skill copies or intermediate compatibility directories.
- Manage third-party plugins through `agents/plugins/catalog.json`, never a single-client installation list. Declare support for Claude, Codex, and agy and document unsupported runtime features. Pin complete upstream packages by commit and archive checksum in the neutral store under `~/.local/share/agent-plugins`. Export portable skills from that store only into clients that do not install the plugin natively (never duplicate natively installed plugin skills into another client's skill directory). Install agy plugins from the same verified neutral packages with `agy plugin install`. Keep packages, build output, native caches, credentials, and machine-specific marketplace paths out of Git.
- Codex installs catalog plugins natively, so keep any exported copies of their skills disabled in every Codex home through `[[skills.config]]` path rules; never let Codex list a skill twice. Bump `RELEASE_FORMAT` in `agents/plugins/package_store.py` whenever packaging changes the release layout. Turn off an unwanted upstream skill with the plugin's `omit_skills` (or `mcp_only` to strip bundled skills and commands), which leaves it out of the release for all clients, and an unwanted Codex plugin from another marketplace with `codex_disabled_plugins`. Use `strip_mcp_headers` when an upstream `.mcp.json` hardcodes PAT headers for an endpoint that supports OAuth.
- Claude Code and agy settings are merged, not linked: `agents/merge-settings.py` applies `agents/claude-code/settings.json` to a real `~/.claude/settings.json` and `agents/agy/settings.json` to a real `~/.gemini/antigravity-cli/settings.json`. Track only settings shared by every machine there. Never commit entries that Claude Code, agy, Orca, or the plugin installer write for one machine, such as selected models, trusted workspaces, Orca's hooks, or the local marketplace path.
- agy updates itself in the background, so `agents/agy/install.sh` installs it only when missing. Install Google's checksum-verified release directly rather than through its install script, which runs `agy install` to edit shell profiles that this repository links.
- Graphify is not a catalog plugin: its repository ships no skill file, and its command-line tool generates one. Pin it only through `GRAPHIFY_VERSION` in `agents/graphify/install.sh`, and never run its per-client installer for Claude Code, which writes `~/.claude/CLAUDE.md`.
- Custom skills synced from claude.ai must also have canonical sources under `agents/skills/`, including their references and scripts. Import authored files without sync manifests or cache state. Turn synced skills off by their `anthropic-skills:<name>` keys in Claude Code's `skillOverrides`: the duplicates of canonical skills, and the claude.ai skills that go unused in Claude Code. Never delete synced files or the application-managed cache.
- Update every installer callsite and README path when moving configuration.
- Remove obsolete files, paths, symlinks, and documentation after a clean migration.
- Treat `lazyvim/` as a separate repository. Commit and push changes in `junkim100/lazyvim` first, then update and commit the submodule pointer in this repository.
- Never make LazyVim edits only in the parent repository because the parent records only the submodule commit.
- Keep prose to one logical line per paragraph, list item, or heading.
- Do not use em dashes or en dashes in prose.

## Verification

- Run `scripts/check` after repository configuration or installer changes. GitHub Actions runs it on every push and pull request, and the tracked pre-push hook in `scripts/git-hooks` runs it before each push. It also lints skill front matter and rejects em and en dashes; list a path in `EXEMPT` in `scripts/tests/prose.py` only when the dash is data, not prose.
- Use `scripts/upstream-report` to see newer upstream plugin commits, Graphify releases, and agent CLI versions. Upgrading stays a deliberate, reviewed change.
- Run `bash -n` on every changed shell script. Fragments meant to be sourced carry no shebang, so add them to the explicit syntax checks in `scripts/check`.
- Run `git diff --cached --check` before committing.
- Use `realpath` to verify changed live symlink targets.
- Use `cmp` when platform copies are expected to be identical.
- Validate Bat changes with `bat --config-file <path> --diagnostic`.
- Verify shared platform aliases resolve to their canonical files under `common/`.
- Check LazyVim integration with `git submodule status --recursive`.
- For LazyVim changes, run its dedicated installer and confirm Neovim starts with the expected configuration.
- Verify that no tracked installer or README still references a removed path. `scripts/check` enforces this for every path an installer links from.
- An installer wired into `check_dry_run` must use the shared argument parser and reject unknown options, otherwise the check could run it for real. Add each parent-repository installer to both the dry-run checks and the guarded preview tests.
