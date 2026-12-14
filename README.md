# Dotfiles

Personal dotfiles and configuration scripts for macOS, Ubuntu, LazyVim, Claude Code, Codex, and Antigravity CLI (`agy`).

## Setup

The repository is private, so Git needs GitHub credentials to clone it. Sign in with `gh auth login` and run `gh auth setup-git` when the GitHub CLI is available; otherwise enter your GitHub username and a personal access token with repository access when Git asks. The linked Git configuration then uses `gh auth git-credential` for github.com, which the hourly background pull and the Homebrew tap rely on, so keep `gh` signed in on every machine.

```bash
git clone --recurse-submodules https://github.com/junkim100/dotfiles.git "$HOME/dotfiles"
DOTFILES_DIR="$HOME/dotfiles"
```

Installers derive the repository root from their own location, so the checkout may live anywhere.

The repository is also a Homebrew tap. `Casks/` carries casks that Homebrew itself does not offer, currently the GlobalProtect VPN client, and `macOS/Brewfile` taps the repository by URL so `brew bundle` installs them like any other cask.

All installers in this repository use Bash 3.2 or later and accept `--dry-run` and `--help`. A dry run previews actions, checks tracked symlink sources, and changes nothing, including when invoking another installer. The separate LazyVim installer is only printed during a platform dry run.

Installers show a progress bar for completed stages, the current stage number, and explicit `RUN`, `PLAN`, `SKIP`, and `WARN` messages. Percentages measure stages, not elapsed time. Command output stays visible, and failures stop the installer with the stage and exit status so you can fix the cause and rerun. Terminal output uses color; redirected output and `NO_COLOR=1` stay plain.

Shared installer behavior lives in `scripts/lib/install.sh`, symlink handling in `scripts/link-file`, and installation regression tests in `scripts/tests/installers.sh`. Platform and application installers own the steps specific to them. Downloads use retries, timeouts, and private temporary directories that are removed on exit; downloaded scripts only run after a successful download.

Reruns reuse existing tools and links. Homebrew installs missing Brewfile entries with `--no-upgrade`, apt only runs when packages are missing, and the shared agent installer reuses matching pinned packages and plugins. Updates are separate maintenance actions, such as `brew upgrade` or reviewing new pins in `agents/plugins/catalog.json`. Package managers may still update dependencies required by a missing package.

**macOS:**
```bash
bash "$DOTFILES_DIR/macOS/install.sh"
eval "$(/opt/homebrew/bin/brew shellenv)"
```

On a fresh Mac, run the macOS installer before `agents/install.sh`. The second command makes the newly installed Homebrew tools available in the current terminal; new terminals load them through the linked `.zprofile`. The Brewfile supplies Node and npm for agent plugins and Neovim tooling; NVM is optional. Existing NVM installations still load through the shell configuration.

Mac App Store apps are declared in [`macOS/Brewfile`](macOS/Brewfile) using `mas "App Name", id: <App Store ID>`. The Brewfile installs `mas`, the Mac App Store command-line tool, and the macOS installer uses Homebrew Bundle to install missing apps with `--no-upgrade`. On a new Mac, sign into the App Store with the Apple account that owns the apps before running the installer.

Safari is included with macOS. The Brewfile manages its Hush, Noir, and Wipr 2 extensions; enable them in **Safari > Settings > Extensions** after installation. Their individual settings are not stored in dotfiles.

**Ubuntu:**
```bash
bash "$DOTFILES_DIR/ubuntu/install.sh"
```

Ubuntu reports missing apt packages when passwordless sudo is unavailable. It exposes Ubuntu's `batcat` as `~/.local/bin/bat` without renaming the package-owned binary. `nvitop` uses uv, pipx, or a dedicated virtual environment under `~/.local/share/dotfiles/nvitop`, never apt or the system Python environment. The Conda installer supports Linux x86_64 and ARM64 and refuses to overwrite an incomplete installation.

Configuration shared by two or more platforms lives under `common/`. This currently includes Vim, tmux, shell aliases and background pull (`common/shell/`), `urlview` (`common/urlview/`), Bat, Ranger, Git defaults, and the Everforest Ghostty theme. Platform Git files include the shared defaults and remain available for platform-specific overrides. Compatibility symlinks at old paths keep existing installations working.

The shared tmux installer links the canonical configuration (`common/tmux/tmux.conf`), removes any retired `tmux-continuum` macOS LaunchAgent (`Tmux.Start.plist`), and reloads a running tmux server when present. Session persistence plugins (`tpm`, `tmux-resurrect`, `tmux-continuum`) are intentionally not installed.

**LazyVim:**
```bash
git -C "$DOTFILES_DIR" submodule update --init --recursive lazyvim
bash "$DOTFILES_DIR/lazyvim/install.sh"
```

The configuration lives in [`junkim100/lazyvim`](https://github.com/junkim100/lazyvim) and is pinned here as a Git submodule. Its installer links the checkout to `~/.config/nvim`, installs the pinned Neovim release, and restores exact plugin commits from `lazy-lock.json`.

**Agents (Codex CLI, Claude Code, agy, and shared skills):**
```bash
bash "$DOTFILES_DIR/agents/install.sh"
```

The agent installer sets up shared skills and the delegation gate, runs `agents/codex/install.sh`, `agents/claude-code/install.sh`, and `agents/agy/install.sh`, then installs the shared plugin catalog with `agents/plugins/install.sh` and Graphify with `agents/graphify/install.sh`. It installs [Codex CLI](https://learn.chatgpt.com/docs/codex/cli) when missing, using OpenAI's native installer non-interactively with `curl` or `wget` on macOS and Linux. The macOS Brewfile leaves Codex installation to this installer. New Codex installations go into `~/.local/bin`; existing installations on `PATH` or at `~/.local/bin/codex`, including Homebrew installations, are reused without upgrading them. The platform shell configurations already add `~/.local/bin` to `PATH`; the installer prints a reminder when needed. Use `--dry-run` to preview installation and skill links without downloading or changing anything.

Custom authored skills live under `agents/skills/`, including `audio-explain`, `conference-paper-review`, `doubt-driven-development`, `eval-weekly`, `interview`, `notion-writing`, `paper-study-notes`, `pr-review`, `pr-review-orchestrate`, `slack-pr-review`, `quiz`, `test-audit`, and `web-artifact`. `scripts/pr-review-dashboard` opens the terminal dashboard for the `slack-pr-review` loop (run it from the dotfiles folder, or with `--once` for a plain-text snapshot). The agent installer links each skill into `~/.agents/skills`, which Codex discovers directly, leaving room for machine-local skills in the same directory. The Claude Code installer links the same skill directories directly into `~/.claude/skills`, and the agy installer into `~/.gemini/config/skills`.

Third-party plugins are declared once in [`agents/plugins/catalog.json`](agents/plugins/catalog.json). The shared installer verifies pinned upstream archives, stores complete packages under `~/.local/share/agent-plugins`, configures the same local marketplace for Claude and Codex, and installs agy-compatible packages via `agy plugin install`. Portable skills are exported only into clients that do not install a plugin natively (for example, `slack-messaging` and `slack-search` into `~/.gemini/config/skills/` for agy), avoiding duplicate skill listings. Run `python3 agents/plugins/manage.py doctor` for a read-only runtime health check. frontend-design, Context7, Playwright, Slack, GitHub (OAuth), and Notion (OAuth, MCP-only) are covered; on agy, GitHub and Slack use machine-local entries in `~/.gemini/config/mcp_config.json` configured with `agents/agy/setup-mcp.py`. The catalog also leaves Slack's app-building skills out of the release, strips Notion's bundled template skills, and turns off OpenAI's document plugins in Codex. See the [support matrix and update workflow](agents/plugins/README.md) for per-agent runtime requirements and authentication limits. This shared inventory covers dotfiles-managed capabilities; application-managed connectors and synced caches keep their own lifecycle.

[Graphify](https://github.com/Graphify-Labs/graphify) builds a queryable code graph with tree-sitter and no model. `agents/graphify/install.sh` pins one version of its CLI with `uv tool install`, replacing any other installed version, and skips with a warning when `uv` is missing. It generates Graphify's cross-agent skill once under `~/.local/share/agent-plugins/graphify/<version>` and links that copy into `~/.agents/skills`, `~/.claude/skills`, and `~/.gemini/config/skills`. Graphify's own per-client installer is not used because it also writes `~/.claude/CLAUDE.md`, and per-project hooks and instruction-file sections are left for you to add in a project when you want them. Raise `GRAPHIFY_VERSION` in the installer to upgrade.

`doubt-driven-development` checks consequential assumptions with focused reproductions, fixtures, or source traces before relying on them. The shared global instructions require automatic use when a wrong assumption could invalidate results, lose data, waste an expensive run, or cause substantial rework. It reuses existing verification and does not initiate reviewer orchestration. The skill is a lightweight adaptation of [Addy Osmani's workflow](https://github.com/addyosmani/agent-skills/blob/main/skills/doubt-driven-development/SKILL.md).

`notion-writing` keeps Notion formatting from showing up as plain text. `agents/AGENTS.md` tells every agent to use it before any Notion write, and its lint script behaves the same under Claude Code, Codex, and agy.

`test-audit` is a portable adaptation of OpenClaw's test-quality skill. It applies lightweight checks when writing, modifying, or reviewing tests, and reserves broader audits for requests that include that scope. Its description supports automatic selection, reinforced by a rule in `agents/AGENTS.md`. Future agents can use the same skill through a supported discovery path; agents with different locations need an installer link, and those with separate global instructions need an equivalent rule for explicit automatic-use guidance.

`web-artifact` sets the default design, layout, prose, and browser-verification contract for any HTML file or web artifact (full-width viewport with zero `max-width` caps, Light-by-default Dark mode, aligned stacked tables, tactile filters, progressive disclosure, and rendered Markdown views), paired with a stdlib linter (`scripts/html_lint.py`). `agents/AGENTS.md` loads it automatically across Claude Code, Codex, and agy whenever creating, updating, or reviewing HTML artifacts.

`agents/AGENTS.md` is the single source of personal instructions for Claude Code, Codex, and agy, including skill rules, writing preferences, and the delegation gate. The Codex installer links it into `~/.codex/AGENTS.md`, a custom `CODEX_HOME` when set, and Orca's managed Codex home when present. The Claude Code installer links it into `~/.claude/rules/agents.md`, which loads across projects without a `CLAUDE.md`. The agy installer links it into `~/.gemini/AGENTS.md`, agy's global rules file. The repository root `AGENTS.md` separately describes how to maintain dotfiles.

Claude Code 2.1.285 or later is required. Project instructions are configured to include `AGENTS.md` even in repositories that also contain Claude-specific instruction files. The installer reports an older CLI and asks you to run `claude update`; it does not upgrade an existing installation implicitly. No `CLAUDE.md` files or compatibility skill directories are maintained here. The installer removes only the former dotfiles-managed `~/.claude/CLAUDE.md` link after linking the shared rules; it refuses to discard independently authored instructions. See [Claude Code instruction discovery](https://code.claude.com/docs/en/memory#agentsmd) and [global rules](https://code.claude.com/docs/en/memory#user-level-rules).

`agents/jev-delegation/` holds the delegation gate that Orca agents consult before creating or requesting another worker. The installer links the script to `~/.local/bin/jev-delegation` and its protocol and dispatch snippet to `~/.local/share/jev-delegation/`, then creates a hash-stamped virtual environment there from `requirements.txt`. The gate needs a [TypeSafe](https://typesafe.ai) API key in `~/.config/typesafe/api_key` or `TYPESAFE_API_KEY`; the installer warns when neither is present. Without the environment or the key the command still runs and returns `UNAVAILABLE`, handing the decision back to the agent's judgement rather than blocking orchestration during an outage; `jev-delegation` appends every verdict directly to `~/.local/share/jev-delegation/decisions.jsonl`. A companion observer, `jev-observe`, is registered as a `PreToolUse` hook in Claude Code's `settings.json`, merged and trusted in every Codex home's `hooks.json`, and merged into agy's `~/.gemini/config/hooks.json`; it records every `worker-start` and the latest verdict to `~/.local/share/jev-delegation/dispatches.jsonl`. It only observes, never blocks, and always exits zero, because a stalled hook costs a run while a lost audit line costs nothing.

**Antigravity CLI (agy):**
```bash
bash "$DOTFILES_DIR/agents/agy/install.sh"
```

`agents/agy/` installs [Antigravity CLI](https://antigravity.google/docs/cli/reference) when `agy` is missing. It reads Google's release manifest for the platform, verifies the archive's SHA-512, and installs the binary into `~/.local/bin/agy`. Google's own install script is not used because it runs `agy install`, which edits shell profiles that this repository links. An existing `agy` is reused because it updates itself in the background. The installer links `agents/AGENTS.md` into `~/.gemini/AGENTS.md` and the custom skills into `~/.gemini/config/skills`, which the CLI and the Antigravity app share. It refuses to replace a hand-written `~/.gemini/AGENTS.md`; move those rules into `agents/AGENTS.md` or `~/.gemini/config/rules` first. It merges `agents/agy/settings.json` into `~/.gemini/antigravity-cli/settings.json` with `agents/merge-settings.py`, links `agents/eval-wiki-hook` to `~/.local/bin/eval-wiki-hook` (also registered for Codex `SessionStart` and `UserPromptSubmit` hooks so sessions in `eval/wbl-eval` receive the eval wiki context), and merges the `jev-observe` and `eval-wiki` hooks into `~/.gemini/config/hooks.json`. Run `agents/install.sh` or `agents/plugins/install.sh` for the shared plugin catalog, run `agy` once to sign in with Google, and run `agents/agy/setup-mcp.py` (`slack`, `github`, or `all`, plus `--manifest` for the Slack App manifest) to configure and verify machine-local Slack and GitHub entries in `~/.gemini/config/mcp_config.json`. The shared shell aliases add `agyyolo`, which starts agy with `--dangerously-skip-permissions` to approve every tool request without asking, as `codexyolo` and `claudeyolo` do for Codex and Claude Code.

**Claude Code:**
```bash
bash "$DOTFILES_DIR/agents/claude-code/install.sh"
```

`agents/claude-code/` owns Claude Code settings, the status line, and installation. Its installer links the shared rules and canonical skills, preserving machine-local skills. It merges the shared settings in `settings.json` into `~/.claude/settings.json` with `agents/merge-settings.py` instead of linking the file, because Claude Code, Orca, and the plugin installer write machine-specific entries there, such as the model chosen with `/model`, Orca's hooks, and the local plugin marketplace path. Through a link, each of those writes would modify the checkout and stop the background pull. Tracked values win on every run, entries the repository never set stay, and an entry removed from the tracked file is removed from the live one unless it was changed there. Edit the tracked file and rerun the installer to change a shared setting. The standalone Codex installer is `agents/codex/install.sh`; use `agents/install.sh` for the complete shared setup.

```text
agents/
├── AGENTS.md
├── eval-wiki-hook
├── install.sh
├── merge-settings.py
├── statusline-command.sh
├── skills/
├── graphify/
│   └── install.sh
├── plugins/
│   ├── README.md
│   ├── catalog.json
│   ├── install.sh
│   ├── manage.py
│   ├── package_store.py
│   └── health.py
├── jev-delegation/
├── agy/
│   ├── install.sh
│   ├── register-hooks.py
│   ├── settings.json
│   └── setup-mcp.py
├── claude-code/
│   ├── install.sh
│   └── settings.json
└── codex/
    ├── configure-tui.py
    ├── homes.py
    ├── install.sh
    ├── register-hooks.py
    └── rpc.py
```

Custom skills imported from claude.ai follow the same ownership rule. The paper skills include their reference files and PDF scanner under `agents/skills/`. Claude Code's `skillOverrides` disables their duplicate `anthropic-skills:<name>` commands, while the local commands use the canonical symlinks. It also turns off the other synced claude.ai skills, which go unused in Claude Code, so they stay out of every prompt. The synced files and cache remain managed by Claude Code. See [synced skill names](https://code.claude.com/docs/en/skills#when-a-synced-skill-name-matches-another-command) and [skill visibility overrides](https://code.claude.com/docs/en/skills#override-skill-visibility-from-settings).

## Verification

Run the location-independent repository check before pushing configuration changes:

```bash
"$DOTFILES_DIR/scripts/check"
```

It verifies the shared-configuration symlinks, shell/Python/Ruby syntax, Git config includes, Bat config, and tmux settings, and runs every parent-repository installer with `--dry-run` against a temporary home. Because `scripts/link-file` rejects a missing source even in a dry run, this also checks tracked link sources. Isolated test suites (`installers.sh`, `graphify.sh`, `plugins.py`, `claude-settings.py`, `agy-hooks.py`, and `manage.py check`) test installation and rerun behavior, failed downloads and package commands, settings merging, hooks, MCP setup, plugin packaging, and previews that must not invoke package managers or agent CLIs. These tests do not install real packages or contact the network.

It also checks every custom skill's front matter and `openai.yaml` against the Agent Skills format (`scripts/tests/skills.py`), rejects em and en dashes in tracked text (`scripts/tests/prose.py`), and, where Claude Code is installed, validates the deployed plugin marketplace with `claude plugin validate`.

The platform installers set `core.hooksPath` to `scripts/git-hooks`. Its pre-push hook runs `scripts/check`, because every machine fast-forwards to `main` within an hour, and its commit-msg hook applies the dash rule to commit messages. Skip the check once with `git push --no-verify`.

GitHub Actions runs the same check on every push and pull request, and weekly on macOS, defined in `.github/workflows/check.yml`. Dependabot proposes updates to the workflow actions and the `lazyvim` submodule.

`scripts/upstream-report` lists upstream releases newer than the pinned plugin sources and Graphify, and newer than the Claude Code, Codex, and agy CLIs on this machine. It upgrades nothing. `.github/workflows/upstream.yml` runs it weekly, keeps one open issue up to date when something is newer, and closes it when everything is current.
