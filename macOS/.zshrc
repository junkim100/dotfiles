##### Basics #####
export LANG="en_US.UTF-8"
typeset -U path PATH

# Start solar-system Orca terminals in wbl-eval, including linked worktrees.
if [[ -o interactive && "${TERM_PROGRAM:-}" == "Orca" && -e "$PWD/.git" && -d "$PWD/eval/wbl-eval" ]]; then
  _orca_project_git_dir="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)"
  if [[ "$_orca_project_git_dir" == "$HOME/solar-system/.git" ]]; then
    builtin cd -- "$PWD/eval/wbl-eval"
  fi
  unset _orca_project_git_dir
fi

# History
HISTFILE="$HOME/.zsh_history"
HISTSIZE=10000
SAVEHIST=10000
setopt HIST_IGNORE_DUPS HIST_IGNORE_SPACE HIST_REDUCE_BLANKS SHARE_HISTORY

##### PATH & Editor #####
export BUN_INSTALL="${BUN_INSTALL:-$HOME/.bun}"
[[ -d "$BUN_INSTALL/bin" ]] && path=("$BUN_INSTALL/bin" $path)
path=("$HOME/.local/bin" $path)
[[ -f "$HOME/.local/bin/env" ]] && . "$HOME/.local/bin/env" >/dev/null 2>&1

# Without this, `git commit` with no -m, `git rebase -i`, and anything else that opens
# $EDITOR gets plain vim rather than the neovim setup this repo installs into ~/.local/bin.
if command -v nvim > /dev/null 2>&1; then
  export EDITOR="nvim"
  export VISUAL="nvim"
fi

##### Completion (cached daily) #####
autoload -Uz compinit
_zcompdump="${ZDOTDIR:-$HOME}/.zcompdump"
if [[ -n ${_zcompdump}(#qN.mh+24) || ! -f "$_zcompdump" ]]; then
  compinit -d "$_zcompdump"
else
  compinit -C -d "$_zcompdump"
fi
unset _zcompdump

##### Keybindings #####
bindkey -e

# Command Backspace
bindkey '^U' backward-kill-line

# Option + Left/Right (Ghostty option-as-alt and legacy iTerm2 sequences)
bindkey '^[[1;3D' backward-word
bindkey '^[[1;3C' forward-word
bindkey '\e\e[D' backward-word
bindkey '\e\e[C' forward-word

# Command + Left/Right (Home/End style, normal and application cursor modes)
bindkey '^[[H' beginning-of-line
bindkey '^[[F' end-of-line
bindkey '^[OH' beginning-of-line
bindkey '^[OF' end-of-line

##### Aliases #####
alias ll='ls -lA'

##### NVM (lazy-loaded; Homebrew provides default node) #####
export NVM_DIR="$HOME/.nvm"
if [[ -s "$NVM_DIR/nvm.sh" ]]; then
  nvm() {
    unset -f nvm
    . "$NVM_DIR/nvm.sh" >/dev/null 2>&1
    [[ -s "$NVM_DIR/bash_completion" ]] && . "$NVM_DIR/bash_completion" >/dev/null 2>&1
    nvm "$@"
  }
fi

##### Shared shell configuration #####
# Locate the checkout, then load shared aliases and automatic updates.
for _d in "${DOTFILES_DIR:-}" "$HOME/.config/dotfiles/repo" "$HOME/dotfiles"; do
  if [ -n "$_d" ] && [ -r "$_d/common/shell/autopull.sh" ]; then
    export DOTFILES_DIR="$_d"
    [ -r "$_d/common/shell/aliases.sh" ] && . "$_d/common/shell/aliases.sh"
    . "$_d/common/shell/autopull.sh"
    break
  fi
done
unset _d

##### Oh My Posh #####
# The config is read from the checkout rather than over the network so local edits take effect immediately and offline shells do not stall.
if command -v oh-my-posh > /dev/null 2>&1 && [[ -r "${DOTFILES_DIR:-}/macOS/.ohmyposh-nord-theme.json" ]]; then
  eval "$(oh-my-posh init zsh --config "$DOTFILES_DIR/macOS/.ohmyposh-nord-theme.json")"
fi

# Bun completions
[[ -s "$BUN_INSTALL/_bun" ]] && source "$BUN_INSTALL/_bun"

##### Homebrew Zsh plugins #####
# Guarded so a machine before brew bundle does not error on every shell.
BREW_PREFIX="${HOMEBREW_PREFIX:-}"
if [[ -z "$BREW_PREFIX" ]] && command -v brew > /dev/null 2>&1; then
  BREW_PREFIX="$(brew --prefix)"
fi
if [[ -n "$BREW_PREFIX" ]]; then
  [[ -r "$BREW_PREFIX/share/zsh-autosuggestions/zsh-autosuggestions.zsh" ]] \
    && source "$BREW_PREFIX/share/zsh-autosuggestions/zsh-autosuggestions.zsh"
  # zsh-syntax-highlighting must stay last so it wraps all ZLE widgets.
  [[ -r "$BREW_PREFIX/share/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh" ]] \
    && source "$BREW_PREFIX/share/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh"
fi
unset BREW_PREFIX
