#!/usr/bin/env bash
set -euo pipefail

# Keep application home overrides inside the isolated fixtures.
unset CODEX_HOME XDG_STATE_HOME

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOTFILES_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
TEMP_DIR=$(mktemp -d)
trap 'rm -rf "$TEMP_DIR"' EXIT
fail() { echo "installer check failed: $*" >&2; exit 1; }

# Exercise Codex installation with isolated tools and a fake download, never the
# network or a real package installation, even on a machine without Codex.
agent_bin="$TEMP_DIR/agent-bin"
agent_home="$TEMP_DIR/agent-home"
mkdir -p "$agent_bin" "$agent_home"
for tool in bash sh dirname basename mkdir readlink ln rm mktemp cat chmod env; do
  ln -s "$(command -v "$tool")" "$agent_bin/$tool"
done

# A failed command inside a function must stop immediately, preserve its exit
# status, identify the stage, and clean its private download directory.
status=0
bash -c '
  set -Eeuo pipefail
  DOTFILES_DIR=$1
  . "$DOTFILES_DIR/scripts/lib/install.sh"
  install_init "Failure probe" 2
  step "Download probe"
  make_temp_dir
  printf "%s" "$INSTALL_TEMP_DIR" > "$2"
  run sh -c "exit 7"
  step "Must not run"
  finish
' _ "$DOTFILES_DIR" "$TEMP_DIR/cleanup-path" > "$TEMP_DIR/failure.log" 2>&1 || status=$?
[[ $status -eq 7 ]] || fail "shared runner swallowed a failing command"
grep -q '\[FAIL\].*Download probe.*exit 7' "$TEMP_DIR/failure.log" || fail "failure lacks stage and exit status"
! grep -q 'Must not run\|100%' "$TEMP_DIR/failure.log" || fail "failed installer reported success"
[[ ! -e $(cat "$TEMP_DIR/cleanup-path") ]] || fail "failed installer leaked its temporary directory"

# These commands must never execute in a preview, including nested installers.
preview_bin="$TEMP_DIR/preview-bin"
mkdir -p "$preview_bin"
for tool in curl wget brew apt-get sudo git claude codex agy gh conda nvitop uv graphify pipx tmux tic; do
  cat > "$preview_bin/$tool" <<'FORBIDDEN'
#!/bin/sh
printf 'unexpected command\n' >> "$HOME/unexpected-command"
exit 97
FORBIDDEN
  chmod +x "$preview_bin/$tool"
done
installers=(macOS/install.sh ubuntu/install.sh agents/install.sh agents/codex/install.sh agents/claude-code/install.sh agents/agy/install.sh agents/plugins/install.sh agents/graphify/install.sh common/tmux/install.sh ubuntu/install_packages.sh ubuntu/setup_conda.sh)
for installer in "${installers[@]}"; do
  preview_home=$(mktemp -d "$TEMP_DIR/preview-XXXXXX")
  HOME="$preview_home" PATH="$preview_bin:$PATH" NO_COLOR=1 bash "$DOTFILES_DIR/$installer" --dry-run > "$TEMP_DIR/preview.log" 2>&1 \
    || { cat "$TEMP_DIR/preview.log"; fail "$installer failed a guarded dry run"; }
  [[ -z $(find "$preview_home" -mindepth 1) ]] || fail "$installer executed a command or wrote files in a preview"
  grep -q '100%.*preview complete' "$TEMP_DIR/preview.log" || fail "$installer did not finish its preview"
  if grep -q $'\033' "$TEMP_DIR/preview.log"; then fail "$installer emitted ANSI colors into plain logs"; fi
  HOME="$preview_home" bash "$DOTFILES_DIR/$installer" --help >/dev/null || fail "$installer --help failed"
  if HOME="$preview_home" bash "$DOTFILES_DIR/$installer" --dry-run --unknown >/dev/null 2>&1; then
    fail "$installer ignored an unknown argument"
  fi
  [[ -z $(find "$preview_home" -mindepth 1) ]] || fail "$installer changed files while parsing arguments"
done

# Never overwrite a partial Conda install.
conflict_home="$TEMP_DIR/conflicts"
mkdir -p "$conflict_home/miniconda3"
if HOME="$conflict_home" DOTFILES_CONDA_PREFIX="$conflict_home/miniconda3" bash "$DOTFILES_DIR/ubuntu/setup_conda.sh" --dry-run > "$TEMP_DIR/conflict.log" 2>&1; then
  fail "Conda would overwrite a partial installation"
fi
cat > "$agent_bin/curl" <<'CURL'
#!/usr/bin/env bash
set -euo pipefail
printf 'download\n' >> "$HOME/downloads"
cat > "${!#}" <<'INSTALLER'
#!/bin/sh
set -eu
printf 'installed\n' >> "$HOME/installer-ran"
[ "$CODEX_NON_INTERACTIVE" = 1 ]
[ "$CODEX_INSTALL_DIR" = "$HOME/.local/bin" ]
case ":$PATH:" in
  *":$CODEX_INSTALL_DIR:"*) ;;
  *) exit 1 ;;
esac
[ "${MOCK_INSTALL_EXIT:-0}" = 0 ] || exit "$MOCK_INSTALL_EXIT"
mkdir -p "$CODEX_INSTALL_DIR"
printf '#!/bin/sh\nprintf "codex-cli test\\n"\n' > "$CODEX_INSTALL_DIR/codex"
chmod +x "$CODEX_INSTALL_DIR/codex"
INSTALLER
exit "${MOCK_CURL_EXIT:-0}"
CURL
chmod +x "$agent_bin/curl"

HOME="$agent_home" PATH="$agent_bin" bash "$DOTFILES_DIR/agents/codex/install.sh" --dry-run > "$TEMP_DIR/agent.log" 2>&1 \
  || { cat "$TEMP_DIR/agent.log"; fail "agent dry-run failed without Codex"; }
[[ -z $(find "$agent_home" -mindepth 1) ]] || fail "agent dry-run downloaded or changed files"
grep -q 'install Codex CLI' "$TEMP_DIR/agent.log" || fail "agent dry-run did not preview Codex installation"
if HOME="$agent_home" PATH="$agent_bin" bash "$DOTFILES_DIR/agents/codex/install.sh" --dry-run --unknown > "$TEMP_DIR/agent.log" 2>&1; then
  fail "agent installer accepted an unknown extra argument"
fi

for attempt in 1 2; do
  HOME="$agent_home" PATH="$agent_bin" bash "$DOTFILES_DIR/agents/codex/install.sh" > "$TEMP_DIR/agent.log" 2>&1 \
    || { cat "$TEMP_DIR/agent.log"; fail "agent installation attempt $attempt failed"; }
done
[[ -x $agent_home/.local/bin/codex ]] || fail "Codex was not installed"
[[ $(cat "$agent_home/downloads") == download ]] || fail "agent installer downloaded again on rerun"
[[ $(cat "$agent_home/installer-ran") == installed ]] || fail "agent installer reinstalled Codex on rerun"

existing_home="$TEMP_DIR/agent-existing"
mkdir -p "$existing_home"
HOME="$existing_home" PATH="$agent_home/.local/bin:$agent_bin" bash "$DOTFILES_DIR/agents/codex/install.sh" > "$TEMP_DIR/agent.log" 2>&1 \
  || { cat "$TEMP_DIR/agent.log"; fail "agent installation failed with Codex on PATH"; }
[[ ! -e $existing_home/downloads && ! -e $existing_home/.local/bin/codex ]] || fail "agent installer replaced an existing Codex"

for failure in download install; do
  failed_home="$TEMP_DIR/agent-failed-$failure"
  mkdir -p "$failed_home"
  curl_exit=0
  install_exit=0
  if [[ $failure == download ]]; then curl_exit=22; else install_exit=42; fi
  if HOME="$failed_home" PATH="$agent_bin" MOCK_CURL_EXIT="$curl_exit" MOCK_INSTALL_EXIT="$install_exit" \
    bash "$DOTFILES_DIR/agents/codex/install.sh" > "$TEMP_DIR/agent.log" 2>&1; then
    fail "agent installer ignored a Codex $failure failure"
  fi
  [[ ! -e $failed_home/.local/bin/codex ]] || fail "Codex was installed after a $failure failure"
  if [[ $failure == download ]]; then
    [[ ! -e $failed_home/installer-ran ]] || fail "agent installer executed an incomplete download"
  fi
done

# Exercise agy installation against a fake release server. The manifest names an archive and its SHA-512 the way Google's server does, and nothing reaches the network.
agy_bin="$TEMP_DIR/agy-bin"
agy_fixture="$TEMP_DIR/agy-fixture"
mkdir -p "$agy_bin" "$agy_fixture"
for tool in bash sh dirname basename mkdir readlink ln rm mktemp cat chmod cp mv python3 tar gzip uname; do
  ln -s "$(command -v "$tool")" "$agy_bin/$tool"
done
printf '#!/bin/sh\nprintf "agy fixture\\n"\n' > "$agy_fixture/antigravity"
chmod +x "$agy_fixture/antigravity"
export AGY_TEST_ARCHIVE="$TEMP_DIR/agy.tar.gz"
tar -czf "$AGY_TEST_ARCHIVE" -C "$agy_fixture" antigravity
agy_sha512=$(python3 -c 'import hashlib, sys; print(hashlib.sha512(open(sys.argv[1], "rb").read()).hexdigest())' "$AGY_TEST_ARCHIVE")
cat > "$agy_bin/curl" <<'CURL'
#!/usr/bin/env bash
set -euo pipefail
url=${@: -3:1}
printf '%s\n' "$url" >> "$HOME/agy-downloads"
case $url in
  */manifests/*.json) printf '{"version": "1.0.0", "url": "https://example.invalid/cli.tar.gz", "sha512": "%s"}\n' "$AGY_TEST_SHA512" > "${!#}" ;;
  https://example.invalid/cli.tar.gz) cp "$AGY_TEST_ARCHIVE" "${!#}" ;;
  *) exit 22 ;;
esac
CURL
chmod +x "$agy_bin/curl"

agy_home="$TEMP_DIR/agy-home"
mkdir -p "$agy_home/.gemini/antigravity-cli" "$agy_home/.gemini/config"
printf '{"model": "Gemini 4", "trustedWorkspaces": ["/tmp/ws"]}\n' > "$agy_home/.gemini/antigravity-cli/settings.json"
printf '{"user-hook": {"Stop": [{"command": "true"}]}}\n' > "$agy_home/.gemini/config/hooks.json"
for attempt in 1 2; do
  HOME="$agy_home" PATH="$agy_bin" AGY_TEST_SHA512="$agy_sha512" bash "$DOTFILES_DIR/agents/agy/install.sh" > "$TEMP_DIR/agy.log" 2>&1 \
    || { cat "$TEMP_DIR/agy.log"; fail "agy installation attempt $attempt failed"; }
done
[[ $("$agy_home/.local/bin/agy") == 'agy fixture' ]] || fail "agy was not installed from the verified archive"
[[ $(wc -l < "$agy_home/agy-downloads") -eq 2 ]] || fail "agy installer downloaded again on rerun"
grep -Eq '/manifests/(darwin|linux)_(amd64|arm64)\.json$' "$agy_home/agy-downloads" || fail "agy installer asked for a manifest the release server does not publish"
[[ $(readlink "$agy_home/.gemini/AGENTS.md") == "$DOTFILES_DIR/agents/AGENTS.md" ]] || fail "agy does not load the shared instructions"
[[ -f $agy_home/.gemini/antigravity-cli/settings.json && ! -L $agy_home/.gemini/antigravity-cli/settings.json ]] || fail "agy settings are not a real file"
python3 - "$agy_home/.gemini/antigravity-cli/settings.json" "$agy_home/.gemini/config/hooks.json" <<'PY' || fail "agy settings or hooks were not merged cleanly"
import json, sys
settings = json.loads(open(sys.argv[1]).read())
assert settings["model"] == "Gemini 4"
assert settings["trustedWorkspaces"] == ["/tmp/ws"]
assert settings["altScreenMode"] == "always"
assert settings["colorScheme"] == "terminal"
assert settings["notifications"] is True
assert settings["verbosity"] == "low"
hooks = json.loads(open(sys.argv[2]).read())
assert "user-hook" in hooks
assert hooks["jev-observe"]["PreToolUse"][0]["matcher"] == "run_command"
assert "--agent agy" in hooks["jev-observe"]["PreToolUse"][0]["hooks"][0]["command"]
assert "agy-session-start" in hooks["eval-wiki"]["SessionStart"][0]["command"]
PY
[[ $(readlink "$agy_home/.local/bin/jev-observe") == "$DOTFILES_DIR/agents/jev-delegation/jev-observe" ]] || fail "agy installer did not link jev-observe"
[[ $(readlink "$agy_home/.local/bin/eval-wiki-hook") == "$DOTFILES_DIR/agents/eval-wiki-hook" ]] || fail "agy installer did not link eval-wiki-hook"
for skill in "$DOTFILES_DIR"/agents/skills/*/; do
  [[ $(readlink "$agy_home/.gemini/config/skills/$(basename "$skill")") == "${skill%/}" ]] || fail "agy installer did not link $skill"
done

tampered_home="$TEMP_DIR/agy-tampered"
mkdir -p "$tampered_home"
if HOME="$tampered_home" PATH="$agy_bin" AGY_TEST_SHA512="$(printf '0%.0s' {1..128})" bash "$DOTFILES_DIR/agents/agy/install.sh" > "$TEMP_DIR/agy.log" 2>&1; then
  fail "agy installer accepted an archive that does not match its checksum"
fi
grep -q 'does not match its published SHA-512' "$TEMP_DIR/agy.log" || { cat "$TEMP_DIR/agy.log"; fail "agy checksum failure lacks its reason"; }
[[ ! -e $tampered_home/.local/bin/agy && ! -e $tampered_home/.local/bin/.agy.partial ]] || fail "agy was installed from an unverified archive"

agy_existing="$TEMP_DIR/agy-existing"
mkdir -p "$agy_existing"
HOME="$agy_existing" PATH="$agy_home/.local/bin:$agy_bin" bash "$DOTFILES_DIR/agents/agy/install.sh" > "$TEMP_DIR/agy.log" 2>&1 \
  || { cat "$TEMP_DIR/agy.log"; fail "agy integration failed with agy on PATH"; }
[[ ! -e $agy_existing/agy-downloads && ! -e $agy_existing/.local/bin/agy ]] || fail "agy installer replaced an existing agy"

# Hand-written global rules stop the installer before it downloads or links anything.
agy_unmanaged="$TEMP_DIR/agy-unmanaged"
mkdir -p "$agy_unmanaged/.gemini"
printf 'personal rules\n' > "$agy_unmanaged/.gemini/AGENTS.md"
if HOME="$agy_unmanaged" PATH="$agy_bin" AGY_TEST_SHA512="$agy_sha512" bash "$DOTFILES_DIR/agents/agy/install.sh" > "$TEMP_DIR/agy.log" 2>&1; then
  fail "agy installer replaced unmanaged global rules"
fi
grep -q 'does not manage' "$TEMP_DIR/agy.log" || { cat "$TEMP_DIR/agy.log"; fail "unmanaged agy rules failed for an unrelated reason"; }
[[ $(cat "$agy_unmanaged/.gemini/AGENTS.md") == 'personal rules' ]] || fail "unmanaged agy rules changed"
[[ ! -e $agy_unmanaged/agy-downloads && ! -e $agy_unmanaged/.gemini/config ]] || fail "agy installer acted before rejecting unmanaged rules"

# Package reruns must avoid apt entirely when satisfied, and fail immediately
# when apt fails. No host package manager is reachable from this PATH.
package_bin="$TEMP_DIR/package-bin"
package_home="$TEMP_DIR/package-home"
mkdir -p "$package_bin" "$package_home"
cat > "$package_bin/uname" <<'UNAME'
#!/bin/sh
case "$1" in -s) echo Linux ;; -m) echo x86_64 ;; esac
UNAME
cat > "$package_bin/dpkg-query" <<'DPKG'
#!/bin/sh
if [ "${TEST_MISSING_PACKAGE:-0}" = 1 ]; then exit 1; fi
printf 'install ok installed'
DPKG
cat > "$package_bin/id" <<'ID'
#!/bin/sh
echo "${TEST_USER_ID:-0}"
ID
cat > "$package_bin/apt-get" <<'APT'
#!/bin/sh
printf '%s\n' "$*" >> "$HOME/apt-calls"
exit "${TEST_APT_EXIT:-0}"
APT
for tool in bat nvitop; do
  printf '#!/bin/sh\nexit 0\n' > "$package_bin/$tool"
done
chmod +x "$package_bin"/*
HOME="$package_home" PATH="$package_bin:$agent_bin" bash "$DOTFILES_DIR/ubuntu/install_packages.sh" > "$TEMP_DIR/packages.log" 2>&1 \
  || { cat "$TEMP_DIR/packages.log"; fail "already-installed package check failed"; }
[[ ! -e $package_home/apt-calls ]] || fail "package rerun invoked apt unnecessarily"
status=0
HOME="$package_home" PATH="$package_bin:$agent_bin" TEST_MISSING_PACKAGE=1 TEST_APT_EXIT=42 \
  bash "$DOTFILES_DIR/ubuntu/install_packages.sh" > "$TEMP_DIR/packages.log" 2>&1 || status=$?
[[ $status -eq 42 ]] || fail "package installer swallowed apt failure"
[[ $(cat "$package_home/apt-calls") == update ]] || fail "package installer continued after failed apt update"
grep -q '\[FAIL\].*System packages' "$TEMP_DIR/packages.log" || fail "package failure lacks context"

unprivileged_home="$TEMP_DIR/unprivileged-home"
mkdir -p "$unprivileged_home"
HOME="$unprivileged_home" PATH="$package_bin:$agent_bin" TEST_MISSING_PACKAGE=1 TEST_USER_ID=1000 \
  bash "$DOTFILES_DIR/ubuntu/install_packages.sh" > "$TEMP_DIR/packages.log" 2>&1 \
  || { cat "$TEMP_DIR/packages.log"; fail "missing sudo prevented optional package handling"; }
[[ ! -e $unprivileged_home/apt-calls ]] || fail "unprivileged installer attempted apt without sudo"
grep -q '\[WARN\].*No passwordless sudo' "$TEMP_DIR/packages.log" || fail "unprivileged installer silently skipped missing packages"

# Verify ~/.local/bin/nvitop is detected even when ~/.local/bin is not yet on PATH.
nvitop_home="$TEMP_DIR/nvitop-home"
mkdir -p "$nvitop_home/.local/bin"
printf '#!/bin/sh\nexit 0\n' > "$nvitop_home/.local/bin/nvitop"
chmod +x "$nvitop_home/.local/bin/nvitop"
nvitop_bin="$TEMP_DIR/nvitop-bin"
mkdir -p "$nvitop_bin"
for tool in uname dpkg-query id apt-get bat; do
  ln -s "$package_bin/$tool" "$nvitop_bin/$tool"
done
HOME="$nvitop_home" PATH="$nvitop_bin:$agent_bin" bash "$DOTFILES_DIR/ubuntu/install_packages.sh" > "$TEMP_DIR/nvitop.log" 2>&1 \
  || { cat "$TEMP_DIR/nvitop.log"; fail "existing ~/.local/bin/nvitop was not detected off PATH"; }
grep -q '\[SKIP\] nvitop already installed' "$TEMP_DIR/nvitop.log" || fail "nvitop off PATH did not skip cleanly"

# Verify common/urlview/open-url dispatches the exact URL without extra quoting.
url_bin="$TEMP_DIR/url-bin"
url_home="$TEMP_DIR/url-home"
mkdir -p "$url_bin" "$url_home"
cat > "$url_bin/uname" <<'UNAME'
#!/bin/sh
echo Darwin
UNAME
cat > "$url_bin/open" <<'OPEN'
#!/bin/sh
printf '%s' "$1" > "$HOME/opened-url"
OPEN
chmod +x "$url_bin/uname" "$url_bin/open"
HOME="$url_home" PATH="$url_bin:$agent_bin" "$DOTFILES_DIR/common/urlview/open-url" 'https://example.com/a?x=1&y=2' \
  || fail "open-url failed on Darwin dispatch"
[[ $(cat "$url_home/opened-url") == 'https://example.com/a?x=1&y=2' ]] || fail "open-url corrupted URL"

conda_home="$TEMP_DIR/conda-home"
mkdir -p "$conda_home/miniconda3/bin"
cat > "$conda_home/miniconda3/bin/conda" <<'CONDA'
#!/bin/sh
[ "$*" = 'config --set auto_activate_base false' ] || exit 91
CONDA
chmod +x "$conda_home/miniconda3/bin/conda"
HOME="$conda_home" PATH="$package_bin:$agent_bin" bash "$DOTFILES_DIR/ubuntu/setup_conda.sh" > "$TEMP_DIR/conda.log" 2>&1 \
  || { cat "$TEMP_DIR/conda.log"; fail "existing managed Conda was not reused"; }
[[ ! -e $conda_home/downloads ]] || fail "existing Conda was downloaded again"

# Keep CLI-version and instruction migration checks independent of plugin setup.
# The shared plugin tests below use isolated native CLI fixtures.
if command -v jq >/dev/null 2>&1; then
  claude_bin="$TEMP_DIR/claude-bin"
  claude_home="$TEMP_DIR/claude-home"
  mkdir -p "$claude_bin" "$claude_home"
  ln -s "$(command -v jq)" "$claude_bin/jq"
  ln -s "$(command -v python3)" "$claude_bin/python3"
  cat > "$claude_bin/claude" <<'CLAUDE'
#!/bin/sh
case "$*" in
  --version) printf '%s (Claude Code)\n' "${TEST_CLAUDE_VERSION:-2.1.294}" ;;
  *)
    printf '%s\n' "$*" >> "$HOME/claude-mutations"
    exit "${TEST_PLUGIN_EXIT:-91}"
    ;;
esac
CLAUDE
  chmod +x "$claude_bin/claude"
  for attempt in 1 2; do
    HOME="$claude_home" PATH="$claude_bin:$agent_bin" bash "$DOTFILES_DIR/agents/claude-code/install.sh" > "$TEMP_DIR/claude.log" 2>&1 \
      || { cat "$TEMP_DIR/claude.log"; fail "Claude integration rerun failed"; }
  done
  [[ ! -e $claude_home/claude-mutations && ! -e $claude_home/downloads ]] || fail "Claude installer reinstalled existing tools or plugins"
  [[ ! -e $claude_home/.claude/skills/pr && ! -L $claude_home/.claude/skills/pr ]] || fail "Claude installer still links the retired pr alias"
  [[ -f $claude_home/.claude/settings.json && ! -L $claude_home/.claude/settings.json ]] || fail "Claude settings are not a real file"
  [[ $(jq -r '.statusLine.command' "$claude_home/.claude/settings.json") == "$(jq -r '.statusLine.command' "$DOTFILES_DIR/agents/claude-code/settings.json")" ]] || fail "Claude settings were not merged"

  # Exercise the combined installer against dangling links left by a git pull.
  combined_home="$TEMP_DIR/combined-home"
  custom_codex_home="$combined_home/custom-codex"
  orca_home="$combined_home/Library/Application Support/orca/codex-runtime-home/home"
  mkdir -p "$combined_home/.claude/skills/local-skill" "$combined_home/.agents/skills/local-skill" "$orca_home"
  printf 'Claude local skill\n' > "$combined_home/.claude/skills/local-skill/SKILL.md"
  printf 'shared local skill\n' > "$combined_home/.agents/skills/local-skill/SKILL.md"
  ln -s "$DOTFILES_DIR/claude-code/CLAUDE.md" "$combined_home/.claude/CLAUDE.md"
  ln -s "$DOTFILES_DIR/claude-code/settings.json" "$combined_home/.claude/settings.json"
  ln -s "$DOTFILES_DIR/agents/skills/pr-review" "$combined_home/.claude/skills/pr"
  HOME="$combined_home" CODEX_HOME="$custom_codex_home" PATH="$claude_bin:$agent_bin" \
    bash "$DOTFILES_DIR/agents/install.sh" --dry-run > "$TEMP_DIR/combined.log" 2>&1 \
    || { cat "$TEMP_DIR/combined.log"; fail "combined migration preview failed"; }
  [[ -L $combined_home/.claude/CLAUDE.md && ! -e $combined_home/.claude/rules ]] || fail "migration preview changed instructions"
  # The combined entrypoint must reconcile real catalog data with isolated CLIs.
  combined_bin="$TEMP_DIR/combined-bin"
  mkdir -p "$combined_bin" "$combined_home/.local/share/jev-delegation/venv/bin"
  for tool in claude codex agy node npm pnpm; do
    ln -s "$DOTFILES_DIR/scripts/tests/plugin-cli.py" "$combined_bin/$tool"
  done
  ln -s "$(command -v python3)" "$combined_bin/python3"
  cat > "$combined_home/.local/share/jev-delegation/venv/bin/python" <<'PY'
#!/bin/sh
exit 0
PY
  chmod +x "$combined_home/.local/share/jev-delegation/venv/bin/python"
  python3 -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "$DOTFILES_DIR/agents/jev-delegation/requirements.txt" > "$combined_home/.local/share/jev-delegation/venv/.requirements.sha256"
  orca_account="$combined_home/Library/Application Support/orca/codex-accounts/acct-test/home"
  mkdir -p "$orca_account"
  HOME="$combined_home" python3 "$DOTFILES_DIR/scripts/tests/plugin-cli.py" seed
  for attempt in 1 2; do
    HOME="$combined_home" CODEX_HOME="$custom_codex_home" PATH="$combined_bin:$claude_bin:$agent_bin" \
      bash "$DOTFILES_DIR/agents/install.sh" > "$TEMP_DIR/combined.log" 2>&1 \
      || { cat "$TEMP_DIR/combined.log"; fail "combined installation attempt $attempt failed"; }
  done
  [[ ! -e $combined_home/downloads ]] || fail "combined installer replaced the existing Codex"
  [[ ! -e $combined_home/.claude/CLAUDE.md && ! -L $combined_home/.claude/CLAUDE.md ]] || fail "old Claude instructions remain"
  for installed in "$combined_home/.codex/AGENTS.md" "$custom_codex_home/AGENTS.md" "$orca_home/AGENTS.md" "$orca_account/AGENTS.md" "$combined_home/.claude/rules/agents.md" "$combined_home/.gemini/AGENTS.md"; do
    [[ $(readlink "$installed") == "$DOTFILES_DIR/agents/AGENTS.md" ]] || fail "global instructions do not share one source: $installed"
  done
  [[ -f $combined_home/.claude/settings.json && ! -L $combined_home/.claude/settings.json ]] || fail "Claude settings link was not replaced with a real file"
  [[ $(readlink "$combined_home/.claude/statusline-command.sh") == "$DOTFILES_DIR/agents/statusline-command.sh" ]] || fail "Claude status line link was not migrated"
  [[ $(readlink "$combined_home/.gemini/antigravity-cli/statusline-command.sh") == "$DOTFILES_DIR/agents/statusline-command.sh" ]] || fail "agy status line link was not created"
  grep -q 'model-with-reasoning' "$combined_home/.codex/config.toml" || fail "Codex TUI status_line was not configured"
  [[ $(jq -r '.pluginConfigs["cc-plugin-agents-md@builtin"].options.instructionFiles' "$combined_home/.claude/settings.json") == claude-md-and-agents-md ]] || fail "Claude settings do not enable AGENTS.md alongside project instructions"
  [[ $(cat "$combined_home/.agents/skills/local-skill/SKILL.md") == 'shared local skill' ]] || fail "combined installer changed a shared local skill"
  [[ $(cat "$combined_home/.claude/skills/local-skill/SKILL.md") == 'Claude local skill' ]] || fail "combined installer changed a Claude local skill"
  for skill in "$DOTFILES_DIR"/agents/skills/*/; do
    for destination in .agents .claude .gemini/config; do
      [[ $(readlink "$combined_home/$destination/skills/$(basename "$skill")") == "${skill%/}" ]] || fail "combined installer did not link $skill into $destination"
    done
  done
  [[ ! -e $combined_home/.claude/skills/pr && ! -L $combined_home/.claude/skills/pr ]] || fail "combined installer kept the retired pr alias"

  unmanaged_home="$TEMP_DIR/unmanaged-instructions"
  mkdir -p "$unmanaged_home/.claude"
  printf 'personal instructions\n' > "$unmanaged_home/.claude/CLAUDE.md"
  if HOME="$unmanaged_home" PATH="$claude_bin:$agent_bin" bash "$DOTFILES_DIR/agents/claude-code/install.sh" > "$TEMP_DIR/claude.log" 2>&1; then
    fail "Claude installer discarded unmanaged instructions"
  fi
  grep -q 'not the old dotfiles link' "$TEMP_DIR/claude.log" || fail "unmanaged instructions failed for an unrelated reason"
  [[ $(cat "$unmanaged_home/.claude/CLAUDE.md") == 'personal instructions' && ! -e $unmanaged_home/.claude/rules ]] || fail "unmanaged instructions changed"

  old_claude_home="$TEMP_DIR/old-claude"
  mkdir -p "$old_claude_home/.claude"
  ln -s "$DOTFILES_DIR/claude-code/CLAUDE.md" "$old_claude_home/.claude/CLAUDE.md"
  if HOME="$old_claude_home" PATH="$claude_bin:$agent_bin" TEST_CLAUDE_VERSION=2.1.284 \
    bash "$DOTFILES_DIR/agents/claude-code/install.sh" > "$TEMP_DIR/claude.log" 2>&1; then
    fail "Claude installer accepted a CLI without the configured native AGENTS plugin"
  fi
  grep -q 'too old' "$TEMP_DIR/claude.log" || fail "old Claude version failed for an unrelated reason"
  [[ -L $old_claude_home/.claude/CLAUDE.md && ! -e $old_claude_home/.claude/rules ]] || fail "old Claude version lost its instructions"

else
  echo 'installer checks: jq unavailable; skipping Claude integration checks'
fi

echo 'installer checks passed'
