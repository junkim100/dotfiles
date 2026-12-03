#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOTFILES_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
. "$DOTFILES_DIR/scripts/lib/install.sh"
install_init "Shared plugins and portable plugin skills" 6 "$@"
if ! $DRY_RUN; then require_commands python3; fi

step "Runtime dependencies"
run python3 "$SCRIPT_DIR/manage.py" dependencies

step "Pinned shared packages and links"
run python3 "$SCRIPT_DIR/manage.py" prepare
run python3 "$SCRIPT_DIR/manage.py" export

step "Claude plugins"
run python3 "$SCRIPT_DIR/manage.py" claude

step "Codex plugins"
codex_homes=()
if command -v python3 >/dev/null 2>&1; then
  while IFS= read -r codex_home; do
    [[ -n $codex_home ]] && codex_homes+=("$codex_home")
  done < <(python3 "$DOTFILES_DIR/agents/codex/homes.py")
else
  codex_homes=("$HOME/.codex")
  if [[ -n ${CODEX_HOME:-} && $CODEX_HOME != "$HOME/.codex" ]]; then
    codex_homes+=("$CODEX_HOME")
  fi
fi
for codex_home in "${codex_homes[@]}"; do
  run python3 "$SCRIPT_DIR/manage.py" codex --codex-home "$codex_home"
done

step "Antigravity plugins"
run python3 "$SCRIPT_DIR/manage.py" agy

step "Runtime health"
run python3 "$SCRIPT_DIR/manage.py" doctor
finish
