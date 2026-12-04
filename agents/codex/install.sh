#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOTFILES_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
. "$DOTFILES_DIR/scripts/lib/install.sh"
install_init "Codex CLI and integration" 4 "$@"

CODEX_INSTALLER_URL="https://chatgpt.com/codex/install.sh"
CODEX_BIN_DIR="$HOME/.local/bin"

install_codex() {
  make_temp_dir
  download "$CODEX_INSTALLER_URL" "$INSTALL_TEMP_DIR/codex.sh"
  # The platform shell configs already add ~/.local/bin. Providing it here also prevents the upstream installer from appending to our managed shell files.
  # The upstream installer keeps the package under CODEX_HOME, which an Orca terminal points at one account's home. Pin it to ~/.codex so the shared ~/.local/bin/codex never depends on an account home.
  CODEX_HOME="$HOME/.codex" PATH="$CODEX_BIN_DIR:$PATH" CODEX_INSTALL_DIR="$CODEX_BIN_DIR" CODEX_NON_INTERACTIVE=1 sh "$INSTALL_TEMP_DIR/codex.sh"
  "$CODEX_BIN_DIR/codex" --version
}

codex_homes=()
if command -v python3 >/dev/null 2>&1; then
  while IFS= read -r codex_home; do
    [[ -n $codex_home ]] && codex_homes+=("$codex_home")
  done < <(python3 "$SCRIPT_DIR/homes.py")
else
  codex_homes=("$HOME/.codex")
  if [[ -n ${CODEX_HOME:-} && $CODEX_HOME != "$HOME/.codex" ]]; then
    codex_homes+=("$CODEX_HOME")
  fi
fi

step "Codex CLI"
codex_path=$(command -v codex || true)
if [[ -z $codex_path && -f $CODEX_BIN_DIR/codex && -x $CODEX_BIN_DIR/codex ]]; then
  codex_path="$CODEX_BIN_DIR/codex"
fi

if [[ -n $codex_path ]]; then
  skip "Codex already installed: $codex_path"
elif $DRY_RUN; then
  info "Would download $CODEX_INSTALLER_URL and install Codex CLI into $CODEX_BIN_DIR (non-interactive)."
else
  [[ ! -d $CODEX_BIN_DIR/codex ]] || die "$CODEX_BIN_DIR/codex is a directory; move it aside first."
  info "Installing Codex CLI into $CODEX_BIN_DIR"
  install_codex
fi

if [[ -z $codex_path || $codex_path == "$CODEX_BIN_DIR/codex" ]]; then
  case ":$PATH:" in
    *":$CODEX_BIN_DIR:"*) ;;
    *) info 'Add ~/.local/bin to your shell PATH: export PATH="$HOME/.local/bin:$PATH"' ;;
  esac
fi

step "Agent instructions"
for codex_home in "${codex_homes[@]}"; do
  link_file "$DOTFILES_DIR/agents/AGENTS.md" "$codex_home/AGENTS.md"
done

step "Shared skills"
shopt -s nullglob
for skill in "$DOTFILES_DIR"/agents/skills/*/; do
  link_file "${skill%/}" "$HOME/.agents/skills/$(basename "$skill")"
done
shopt -u nullglob

step "Hooks and TUI"
link_file "$DOTFILES_DIR/agents/jev-delegation/jev-observe" "$HOME/.local/bin/jev-observe"
link_file "$DOTFILES_DIR/agents/eval-wiki-hook" "$HOME/.local/bin/eval-wiki-hook"
if $DRY_RUN; then
  info "Would register and trust jev-observe and eval-wiki hooks and configure TUI status_line in ${#codex_homes[@]} Codex home(s)"
elif command -v python3 >/dev/null 2>&1; then
  for codex_home in "${codex_homes[@]}"; do
    python3 "$SCRIPT_DIR/register-hooks.py" "$codex_home"
    python3 "$SCRIPT_DIR/configure-tui.py" "$codex_home"
  done
else
  warn "python3 not found; Codex hooks and TUI status_line were not configured."
fi

info "Run agents/install.sh for the shared plugin catalog, or agents/plugins/install.sh when all CLIs are installed."
finish
