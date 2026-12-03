# Shared by ubuntu/.bashrc and macOS/.zshrc. Compatible with Bash and Zsh.
# Sourced through the short bootstrap block in each rc file.

if [ -z "${DOTFILES_DIR:-}" ]; then
  if [ -e "$HOME/.config/dotfiles/repo/.git" ]; then
    export DOTFILES_DIR="$HOME/.config/dotfiles/repo"
  else
    export DOTFILES_DIR="$HOME/dotfiles"
  fi
fi

# Pulls the installed dotfiles checkout in the background when a shell starts, so a machine picks up changes made from any of the others. Deliberately timid, because this runs on every new terminal and tmux pane:
#
#   - throttled to once an hour (DOTFILES_PULL_INTERVAL, in seconds, to change it) with an atomic lock directory so twenty panes opening at once never collide on .git/index.lock
#   - skipped if HEAD is not on main, a rebase/merge is in progress, or the repo has uncommitted work, so a pull can never fight with active edits
#   - --ff-only, so it can fast-forward but never merge or rebase behind your back
#   - GIT_TERMINAL_PROMPT=0 plus HTTP/SSH timeouts so a slow network or expired credential fails cleanly instead of hanging a shell, logging the last error to ~/.cache/dotfiles-pull.log
#
# It updates the files on disk, not the shell you are sitting in: the rc file has already been read by the time the pull lands, so changes take effect next shell.
_dotfiles_autopull() {
  local repo="$DOTFILES_DIR"
  local cache_dir="$HOME/.cache"
  local stamp="$cache_dir/dotfiles-pull"
  local lock="$cache_dir/dotfiles-pull.lock"
  local log="$cache_dir/dotfiles-pull.log"
  local interval="${DOTFILES_PULL_INTERVAL:-3600}"
  [ -e "$repo/.git" ] || return 0
  case "$interval" in
    ''|*[!0-9]*) interval=3600 ;;
  esac

  local now last lock_mtime tmp git_dir branch
  now=$(date +%s)
  last=0
  if [ -f "$stamp" ]; then
    last=$(cat "$stamp" 2>/dev/null || echo 0)
    case "$last" in
      ''|*[!0-9]*) last=0 ;;
    esac
  fi
  [ $((now - last)) -lt "$interval" ] && return 0

  mkdir -p "$cache_dir"
  if ! mkdir "$lock" 2>/dev/null; then
    # Reclaim locks older than 10 minutes left behind by a killed shell.
    lock_mtime=$(stat -f %m "$lock" 2>/dev/null || stat -c %Y "$lock" 2>/dev/null || echo "$now")
    case "$lock_mtime" in
      ''|*[!0-9]*) lock_mtime="$now" ;;
    esac
    [ $((now - lock_mtime)) -gt 600 ] || return 0
    rmdir "$lock" 2>/dev/null || return 0
    mkdir "$lock" 2>/dev/null || return 0
  fi
  trap 'rmdir "$lock" 2>/dev/null || true' EXIT

  branch=$(git -C "$repo" symbolic-ref --short -q HEAD 2>/dev/null) || return 0
  [ "$branch" = "main" ] || return 0
  git_dir=$(git -C "$repo" rev-parse --git-dir 2>/dev/null) || return 0
  case "$git_dir" in
    /*) ;;
    *) git_dir="$repo/$git_dir" ;;
  esac
  if [ -d "$git_dir/rebase-merge" ] || [ -d "$git_dir/rebase-apply" ] \
    || [ -f "$git_dir/MERGE_HEAD" ] || [ -f "$git_dir/CHERRY_PICK_HEAD" ] \
    || [ -f "$git_dir/BISECT_LOG" ]; then
    return 0
  fi

  git -C "$repo" diff --quiet --ignore-submodules 2>/dev/null || return 0
  git -C "$repo" diff --cached --quiet --ignore-submodules 2>/dev/null || return 0

  # Write the throttle timestamp atomically (safe under zsh NOCLOBBER) once we commit to pulling.
  tmp=$(mktemp "$cache_dir/.dotfiles-pull.XXXXXX" 2>/dev/null) || return 0
  printf '%s' "$now" > "$tmp" && mv -f "$tmp" "$stamp" 2>/dev/null || rm -f "$tmp"

  if ! GIT_TERMINAL_PROMPT=0 \
    GIT_SSH_COMMAND="${GIT_SSH_COMMAND:-ssh -o BatchMode=yes -o ConnectTimeout=10}" \
    git -C "$repo" -c http.lowSpeedLimit=1000 -c http.lowSpeedTime=15 \
      pull --ff-only --quiet > "$log.tmp" 2>&1; then
    mv -f "$log.tmp" "$log" 2>/dev/null || rm -f "$log.tmp"
  else
    rm -f "$log.tmp" "$log" 2>/dev/null || true
  fi
}
( _dotfiles_autopull & ) 2>/dev/null
unset -f _dotfiles_autopull 2>/dev/null || true
