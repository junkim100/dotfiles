#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOTFILES_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
. "$DOTFILES_DIR/scripts/lib/install.sh"
install_init "tmux configuration" 3 "$@"

step "Configuration"
link_file "$SCRIPT_DIR/tmux.conf" "$HOME/.tmux.conf"

step "Clean retired auto-boot agent"
launch_agent="$HOME/Library/LaunchAgents/Tmux.Start.plist"
if [[ -f $launch_agent ]] && grep -q 'tmux-continuum' "$launch_agent" 2>/dev/null; then
  if $DRY_RUN; then
    info "Would unload and remove retired tmux-continuum LaunchAgent: $launch_agent"
  else
    if command -v launchctl >/dev/null 2>&1; then
      launchctl bootout "gui/$(id -u)" "$launch_agent" >/dev/null 2>&1 || true
    fi
    run rm -f "$launch_agent"
  fi
else
  skip "No retired tmux-continuum LaunchAgent present"
fi

step "Reload running tmux"
if $DRY_RUN; then
  info "Would reload ~/.tmux.conf if a tmux server is running."
elif command -v tmux >/dev/null 2>&1 && tmux list-sessions >/dev/null 2>&1; then
  run tmux source-file "$HOME/.tmux.conf"
else
  skip "No running tmux server; configuration loads at next start."
fi
finish
