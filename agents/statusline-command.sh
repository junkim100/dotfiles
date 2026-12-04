#!/usr/bin/env bash
# Shared status line for Claude Code and Antigravity CLI (agy).
# Reads session state JSON on stdin and prints:
#   Model (effort) | worktree/folder | git-branch | context-usage | quota-remaining

input=$(cat)

# Colors (Powerlevel10k Snazzy theme)
blue=$(printf '\033[38;2;87;199;255m')     # #57C7FF
magenta=$(printf '\033[38;2;255;106;193m') # #FF6AC1
green=$(printf '\033[38;2;90;247;142m')    # #5AF78E
yellow=$(printf '\033[38;2;243;249;157m')  # #F3F99D
cyan=$(printf '\033[38;2;154;237;254m')    # #9AEDFE
grey=$(printf '\033[38;5;242m')
reset=$(printf '\033[0m')
sep="${grey} | ${reset}"

if ! command -v jq >/dev/null 2>&1; then
  printf '%s%s%s' "$blue" "$(basename "$PWD")" "$reset"
  exit 0
fi

# Parse all needed fields in one jq pass (one value per line so empty fields never collapse under whitespace IFS).
model=""
effort=""
wt_name=""
wt_branch=""
dir=""
current=""
size=""
used_pct=""
quota_str=""
{
  IFS= read -r model
  IFS= read -r effort
  IFS= read -r wt_name
  IFS= read -r wt_branch
  IFS= read -r dir
  IFS= read -r current
  IFS= read -r size
  IFS= read -r used_pct
  IFS= read -r quota_str
} < <(
  printf '%s' "$input" | jq -r '
    def clamp_pct: if . < 0 then 0 elif . > 100 then 100 else . end;
    def claude_quota:
      [
        (if (.rate_limits.five_hour.used_percentage | type) == "number"
         then "5h:\((100 - .rate_limits.five_hour.used_percentage) | round | clamp_pct)%" else empty end),
        (if (.rate_limits.seven_day.used_percentage | type) == "number"
         then "7d:\((100 - .rate_limits.seven_day.used_percentage) | round | clamp_pct)%" else empty end)
      ] | join(" ");
    def agy_quota:
      ((.model.id // .model.display_name // "") | ascii_downcase) as $m |
      ((.quota // {}) | to_entries | map(select((.value | type) == "object" and ((.value.disabled // false) | not) and (.value.remaining_fraction | type) == "number"))) as $all |
      (if ($m | test("claude|gpt|openai|anthropic")) then
         ($all | map(select(.key | ascii_downcase | test("claude|gpt|openai|anthropic"))))
       elif ($m | test("gemini")) then
         ($all | map(select(.key | ascii_downcase | test("gemini"))))
       else [] end) as $matched |
      (if ($matched | length) > 0 then $matched else $all end) as $buckets |
      [
        ($buckets[] |
          (.key | ascii_downcase) as $k |
          ((.value.remaining_fraction * 100) | round | clamp_pct) as $pct |
          if ($k | test("five|5h|hour")) then {order: 1, label: "5h:\($pct)%"}
          elif ($k | test("week|7d")) then {order: 2, label: "7d:\($pct)%"}
          else {order: 3, label: "\(.key):\($pct)%"} end
        )
      ] | unique_by(.label) | sort_by(.order, .label) | map(.label) | join(" ");
    (.model.display_name // ""),
    (.effort.level // .model.effort // ""),
    (.worktree.name // ""),
    (.worktree.branch // ""),
    (.workspace.current_dir // .cwd // ""),
    (if (.context_window.current_usage | type) == "object" then
      ((.context_window.current_usage.input_tokens // 0)
        + (.context_window.current_usage.cache_creation_input_tokens // 0)
        + (.context_window.current_usage.cache_read_input_tokens // 0))
     else "" end),
    (.context_window.context_window_size // ""),
    (if (.context_window.used_percentage | type) == "number" then
      (.context_window.used_percentage | round | clamp_pct)
     else "" end),
    (if (.rate_limits | type) == "object" then claude_quota
     elif (.quota | type) == "object" then agy_quota
     else "" end)
  ' 2>/dev/null
) || true

[[ -z ${dir:-} ]] && dir="$PWD"

parts=()

# 1. Model + effort (magenta)
if [[ -n ${model:-} ]]; then
  model_label="$model"
  if [[ -n ${effort:-} ]]; then
    model_lc=$(printf '%s' "$model" | tr '[:upper:]' '[:lower:]')
    effort_lc=$(printf '%s' "$effort" | tr '[:upper:]' '[:lower:]')
    if [[ $model_lc != *"($effort_lc)"* ]]; then
      model_label="${model} (${effort})"
    fi
  fi
  parts+=("${magenta}${model_label}${reset}")
elif [[ -n ${effort:-} ]]; then
  parts+=("${magenta}effort:${effort}${reset}")
fi

# 2. Worktree or folder name (blue)
location="${wt_name:-$(basename "$dir")}"
parts+=("${blue}${location}${reset}")

# 3. Git branch (yellow when in a repo)
branch="$wt_branch"
if [[ -z $branch ]] && git -C "$dir" rev-parse --git-dir >/dev/null 2>&1; then
  branch=$(git -C "$dir" branch --show-current 2>/dev/null)
  if [[ -z $branch ]]; then
    branch="@$(git -C "$dir" rev-parse --short HEAD 2>/dev/null)"
  fi
fi
if [[ -n ${branch:-} ]]; then
  parts+=("${yellow}${branch}${reset}")
fi

# 4. Context window usage (green)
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
  if [[ ${used_pct:-} =~ ^[0-9]+$ ]]; then
    parts+=("${green}${current_fmt}/${size_fmt} (${used_pct}%)${reset}")
  else
    parts+=("${green}${current_fmt}/${size_fmt}${reset}")
  fi
elif [[ ${used_pct:-} =~ ^[0-9]+$ ]]; then
  parts+=("${green}ctx ${used_pct}%${reset}")
fi

# 5. Quota / rate-limit remaining (cyan)
if [[ -n ${quota_str:-} ]]; then
  parts+=("${cyan}${quota_str}${reset}")
fi

output="${parts[0]}"
for (( i = 1; i < ${#parts[@]}; i++ )); do
  output+="${sep}${parts[i]}"
done
printf '%s' "$output"
