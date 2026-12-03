#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOTFILES_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
. "$DOTFILES_DIR/scripts/lib/install.sh"
install_init "Shared agents, Codex, Claude Code, agy, and Graphify" 7 "$@"

step "Shared skills"
shopt -s nullglob
for skill in "$SCRIPT_DIR"/skills/*/; do
  link_file "${skill%/}" "$HOME/.agents/skills/$(basename "$skill")"
done
shopt -u nullglob

step "Delegation gate"
JEV_SRC="$SCRIPT_DIR/jev-delegation"
JEV_SHARE="$HOME/.local/share/jev-delegation"
JEV_VENV="$JEV_SHARE/venv"
JEV_STAMP="$JEV_VENV/.requirements.sha256"
link_file "$JEV_SRC/jev-delegation" "$HOME/.local/bin/jev-delegation"
link_file "$JEV_SRC/ORCHESTRATION-GATE.md" "$JEV_SHARE/ORCHESTRATION-GATE.md"
link_file "$JEV_SRC/DISPATCH-SNIPPET.txt" "$JEV_SHARE/DISPATCH-SNIPPET.txt"
link_file "$JEV_SRC/jev-observe" "$HOME/.local/bin/jev-observe"
link_file "$SCRIPT_DIR/eval-wiki-hook" "$HOME/.local/bin/eval-wiki-hook"

# Without this venv the gate still runs, returning decision=UNAVAILABLE so the agent falls back to its own judgement.
if $DRY_RUN; then
  info "Would ensure delegation gate venv at $JEV_VENV matches $JEV_SRC/requirements.txt"
elif command -v python3 >/dev/null 2>&1; then
  req_hash=$(python3 -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' "$JEV_SRC/requirements.txt")
  if [[ -x $JEV_VENV/bin/python && -f $JEV_STAMP && $(cat "$JEV_STAMP") == "$req_hash" ]] \
    && "$JEV_VENV/bin/python" -c 'import typesafe_sdk' >/dev/null 2>&1; then
    skip "Delegation gate venv already ready: $JEV_VENV"
  else
    info "Creating or updating delegation gate venv at $JEV_VENV"
    python3 -m venv --clear "$JEV_VENV"
    "$JEV_VENV/bin/python" -m pip install --quiet --upgrade pip
    "$JEV_VENV/bin/python" -m pip install --quiet -r "$JEV_SRC/requirements.txt"
    printf '%s\n' "$req_hash" > "$JEV_STAMP"
  fi
else
  warn "python3 not found; jev-delegation returns UNAVAILABLE until $JEV_VENV exists."
fi

if ! $DRY_RUN && [[ -z ${TYPESAFE_API_KEY:-} && ! -s $HOME/.config/typesafe/api_key ]]; then
  warn "No TypeSafe API key; jev-delegation returns UNAVAILABLE until ~/.config/typesafe/api_key or TYPESAFE_API_KEY is set."
fi

step "Codex"
run_installer "$SCRIPT_DIR/codex/install.sh"

step "Claude Code"
run_installer "$SCRIPT_DIR/claude-code/install.sh"

step "Antigravity CLI"
run_installer "$SCRIPT_DIR/agy/install.sh"

step "Shared plugins"
run_installer "$SCRIPT_DIR/plugins/install.sh"

step "Graphify"
run_installer "$SCRIPT_DIR/graphify/install.sh"
finish
