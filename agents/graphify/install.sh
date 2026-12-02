#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOTFILES_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
. "$DOTFILES_DIR/scripts/lib/install.sh"
install_init "Graphify CLI and shared skill" 2 "$@"

# One pin covers the CLI and the skill it generates. Raise it here to upgrade.
GRAPHIFY_VERSION="0.9.111"
GRAPHIFY_PACKAGE="graphifyy[leiden,mcp]==$GRAPHIFY_VERSION"
GRAPHIFY_STORE="$HOME/.local/share/agent-plugins/graphify/$GRAPHIFY_VERSION"
GRAPHIFY_SKILL="$GRAPHIFY_STORE/.agents/skills/graphify"

graphify_version() {
  local output
  output=$("$1" --version 2>/dev/null) || return 1
  printf '%s' "${output##* }"
}

step "Graphify CLI"
graphify_bin=$(command -v graphify || true)
if [[ -z $graphify_bin && -f $HOME/.local/bin/graphify && -x $HOME/.local/bin/graphify ]]; then
  graphify_bin="$HOME/.local/bin/graphify"
fi
graphify_ready=false
if $DRY_RUN; then
  # A preview never runs graphify or uv, so it cannot compare versions.
  info "Would ensure Graphify $GRAPHIFY_VERSION, installing $GRAPHIFY_PACKAGE with uv when the version differs."
elif [[ -n $graphify_bin && $(graphify_version "$graphify_bin" || true) == "$GRAPHIFY_VERSION" ]]; then
  skip "Graphify $GRAPHIFY_VERSION already installed: $graphify_bin"
  graphify_ready=true
elif command -v uv >/dev/null 2>&1; then
  # --force replaces another version; the pin, not the newest release, decides.
  run uv tool install --force "$GRAPHIFY_PACKAGE"
  graphify_bin="$(uv tool dir --bin)/graphify"
  [[ $(graphify_version "$graphify_bin" || true) == "$GRAPHIFY_VERSION" ]] \
    || die "uv did not provide Graphify $GRAPHIFY_VERSION at $graphify_bin."
  graphify_ready=true
else
  warn "uv not found, so Graphify $GRAPHIFY_VERSION was not installed. Install uv and rerun agents/graphify/install.sh."
fi

step "Shared skill"
# Graphify generates its skill instead of shipping one. Generate the cross-agent variant once in the neutral store, then link it like every other shared skill. Its own per-client installer would also write ~/.claude/CLAUDE.md, which the Claude Code installer rejects.
skill_ready=false
if [[ -f $GRAPHIFY_SKILL/SKILL.md && -f $GRAPHIFY_SKILL/.graphify_version \
  && $(cat "$GRAPHIFY_SKILL/.graphify_version") == "$GRAPHIFY_VERSION" ]]; then
  skip "Graphify skill $GRAPHIFY_VERSION already generated: $GRAPHIFY_SKILL"
  skill_ready=true
elif $DRY_RUN; then
  info "Would generate the Graphify skill in $GRAPHIFY_STORE and link it into ~/.agents/skills, ~/.claude/skills, and ~/.gemini/config/skills."
elif $graphify_ready; then
  run mkdir -p "$GRAPHIFY_STORE"
  info "Generating the Graphify skill in $GRAPHIFY_STORE"
  (cd "$GRAPHIFY_STORE" && run "$graphify_bin" install --project --platform agents)
  [[ -f $GRAPHIFY_SKILL/SKILL.md ]] || die "Graphify did not generate its skill at $GRAPHIFY_SKILL."
  skill_ready=true
else
  warn "Graphify skill not generated because Graphify $GRAPHIFY_VERSION is unavailable."
fi
if $skill_ready; then
  # Check every destination before linking any, so a local skill directory leaves all three discovery paths untouched.
  destinations=("$HOME/.agents/skills/graphify" "$HOME/.claude/skills/graphify" "$HOME/.gemini/config/skills/graphify")
  for destination in "${destinations[@]}"; do
    [[ ! -d $destination || -L $destination ]] || die "Refusing to replace local content: $destination"
  done
  for destination in "${destinations[@]}"; do
    link_file "$GRAPHIFY_SKILL" "$destination"
  done
fi
info "Per-project Graphify hooks and instruction-file sections are not installed. Run graphify in a project yourself when you want them."
finish
