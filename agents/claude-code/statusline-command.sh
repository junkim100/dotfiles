#!/usr/bin/env bash

# Read JSON input from Claude Code status line
input=$(cat)

# Colors (Powerlevel10k Snazzy theme)
blue=$(printf '\033[38;2;87;199;255m')     # #57C7FF
magenta=$(printf '\033[38;2;255;106;193m') # #FF6AC1
green=$(printf '\033[38;2;90;247;142m')    # #5AF78E
yellow=$(printf '\033[38;2;243;249;157m')  # #F3F99D
grey=$(printf '\033[38;5;242m')
reset=$(printf '\033[0m')
sep="${grey} | ${reset}"

# Parse all needed fields in one jq pass (one value per line so empty fields never collapse under whitespace IFS).
dir=""
current=""
size=""
model=""
{
  IFS= read -r dir
  IFS= read -r current
  IFS= read -r size
  IFS= read -r model
} < <(
  printf '%s' "$input" | jq -r '
    (.workspace.current_dir // ""),
    (if (.context_window.current_usage | type) == "object" then
      ((.context_window.current_usage.input_tokens // 0)
        + (.context_window.current_usage.cache_creation_input_tokens // 0)
        + (.context_window.current_usage.cache_read_input_tokens // 0))
     else "" end),
    (.context_window.context_window_size // ""),
    (.model.display_name // "")
  ' 2>/dev/null
) || true

[[ -z ${dir:-} ]] && dir="$PWD"

# 1. Project name (blue)
project=$(basename "$dir")
parts=("${blue}${project}${reset}")

# 2. Git branch (yellow if exists, grey "None" if not)
if git -C "$dir" rev-parse --git-dir >/dev/null 2>&1; then
  branch=$(git -C "$dir" branch --show-current 2>/dev/null)
  if [[ -z $branch ]]; then
    branch="@$(git -C "$dir" rev-parse --short HEAD 2>/dev/null)"
  fi
  parts+=("${yellow}${branch}${reset}")
else
  parts+=("${grey}None${reset}")
fi

# 3. Context usage (tokens only, omitted when unavailable)
if [[ ${current:-} =~ ^[0-9]+$ && ${size:-} =~ ^[0-9]+$ && $size -gt 0 ]]; then
  if (( current >= 1000 )); then
    current_fmt="$((current / 1000))k"
  else
    current_fmt="$current"
  fi
  if (( size >= 1000 )); then
    size_fmt="$((size / 1000))k"
  else
    size_fmt="$size"
  fi
  parts+=("${green}${current_fmt}/${size_fmt}${reset}")
fi

# 4. Model name (magenta)
if [[ -n ${model:-} ]]; then
  parts+=("${magenta}${model}${reset}")
fi

output="${parts[0]}"
for (( i = 1; i < ${#parts[@]}; i++ )); do
  output+="${sep}${parts[i]}"
done
printf '%s' "$output"
