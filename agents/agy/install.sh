#!/usr/bin/env bash
set -Eeuo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOTFILES_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
. "$DOTFILES_DIR/scripts/lib/install.sh"
install_init "Antigravity CLI (agy) and integration" 5 "$@"

# Google's install script downloads from this release server, then runs `agy install`, which edits shell profiles that this repository links. Install the same checksum-verified build without that step; the platform shell configs already add ~/.local/bin to PATH.
AGY_RELEASE_URL="https://antigravity-cli-auto-updater-974169037036.us-central1.run.app"
AGY_BIN_DIR="$HOME/.local/bin"
AGY_RULES="$HOME/.gemini/AGENTS.md"
AGY_SKILLS="$HOME/.gemini/config/skills"
AGY_SETTINGS="$HOME/.gemini/antigravity-cli/settings.json"
AGY_HOOKS="$HOME/.gemini/config/hooks.json"

agy_platform() {
  local os arch
  case "$(uname -s)" in
    Darwin) os=darwin ;;
    Linux) os=linux ;;
    *) die "No agy build for $(uname -s); only macOS and Linux are supported." ;;
  esac
  case "$(uname -m)" in
    x86_64|amd64) arch=amd64 ;;
    arm64|aarch64) arch=arm64 ;;
    *) die "No agy build for $(uname -m)." ;;
  esac
  printf '%s_%s' "$os" "$arch"
}

manifest_field() {
  python3 -c 'import json, sys; print(json.load(open(sys.argv[1])).get(sys.argv[2], ""))' "$1" "$2"
}

install_agy() {
  local platform manifest archive url sha512 actual staged
  require_commands python3 tar
  platform=$(agy_platform)
  make_temp_dir
  manifest="$INSTALL_TEMP_DIR/manifest.json"
  archive="$INSTALL_TEMP_DIR/agy.tar.gz"
  download "$AGY_RELEASE_URL/manifests/$platform.json" "$manifest"
  url=$(manifest_field "$manifest" url)
  sha512=$(manifest_field "$manifest" sha512)
  [[ $url == https://* && $sha512 =~ ^[0-9a-f]{128}$ ]] || die "The agy release manifest for $platform has no HTTPS archive and SHA-512."
  info "Latest agy release: $(manifest_field "$manifest" version)"
  download "$url" "$archive"
  actual=$(python3 -c 'import hashlib, sys; print(hashlib.sha512(open(sys.argv[1], "rb").read()).hexdigest())' "$archive")
  [[ $actual == "$sha512" ]] || die "The agy archive does not match its published SHA-512; refusing to install it."
  run tar -xzf "$archive" -C "$INSTALL_TEMP_DIR" antigravity
  # Stage beside the target and rename, so an interrupted copy never leaves a partial agy that later runs would reuse.
  staged="$AGY_BIN_DIR/.agy.partial"
  run mkdir -p "$AGY_BIN_DIR"
  run cp "$INSTALL_TEMP_DIR/antigravity" "$staged"
  run chmod 755 "$staged"
  run mv -f "$staged" "$AGY_BIN_DIR/agy"
  "$AGY_BIN_DIR/agy" --version
}

# agy loads ~/.gemini/AGENTS.md as global rules. Replace only a link there, never rules written by hand, and check before installing anything.
if [[ -e $AGY_RULES && ! -L $AGY_RULES ]]; then
  die "$AGY_RULES holds rules this repository does not manage. Move them into agents/AGENTS.md or ~/.gemini/config/rules, remove the file, and rerun."
fi

step "Antigravity CLI"
agy_bin=$(command -v agy || true)
if [[ -z $agy_bin && -f $AGY_BIN_DIR/agy && -x $AGY_BIN_DIR/agy ]]; then
  agy_bin="$AGY_BIN_DIR/agy"
fi

if [[ -n $agy_bin ]]; then
  skip "agy already installed: $agy_bin (it updates itself in the background)"
elif $DRY_RUN; then
  info "Would download agy from Google's release server, verify its SHA-512, and install it into $AGY_BIN_DIR without editing shell files."
else
  [[ ! -e $AGY_BIN_DIR/agy && ! -L $AGY_BIN_DIR/agy ]] || die "$AGY_BIN_DIR/agy exists but is not an executable file; move it aside first."
  info "Installing agy into $AGY_BIN_DIR"
  install_agy
fi

if [[ -z $agy_bin || $agy_bin == "$AGY_BIN_DIR/agy" ]]; then
  case ":$PATH:" in
    *":$AGY_BIN_DIR:"*) ;;
    *) info 'Add ~/.local/bin to your shell PATH: export PATH="$HOME/.local/bin:$PATH"' ;;
  esac
fi

step "Agent instructions"
link_file "$DOTFILES_DIR/agents/AGENTS.md" "$AGY_RULES"

step "Configuration"
# agy writes machine-specific state (selected model, trusted workspaces, GCP config) to its live settings file, so merge tracked settings into a real file instead of linking it.
if $DRY_RUN; then
  info "Would merge $SCRIPT_DIR/settings.json into $AGY_SETTINGS."
else
  require_commands python3
  python3 "$DOTFILES_DIR/agents/merge-settings.py" --state agy-settings.json "$SCRIPT_DIR/settings.json" "$AGY_SETTINGS"
fi
link_file "$DOTFILES_DIR/agents/statusline-command.sh" "$HOME/.gemini/antigravity-cli/statusline-command.sh"

step "Shared skills"
shopt -s nullglob
for skill in "$DOTFILES_DIR"/agents/skills/*/; do
  link_file "${skill%/}" "$AGY_SKILLS/$(basename "$skill")"
done
shopt -u nullglob

step "Hooks"
link_file "$DOTFILES_DIR/agents/jev-delegation/jev-observe" "$HOME/.local/bin/jev-observe"
link_file "$DOTFILES_DIR/agents/eval-wiki-hook" "$HOME/.local/bin/eval-wiki-hook"
if $DRY_RUN; then
  info "Would register jev-observe and eval-wiki hooks in $AGY_HOOKS."
else
  python3 "$SCRIPT_DIR/register-hooks.py" "$AGY_HOOKS"
fi

info "Run agy once and sign in with Google. Run agents/install.sh for the shared plugin catalog, or agents/plugins/install.sh when all CLIs are installed."
finish
