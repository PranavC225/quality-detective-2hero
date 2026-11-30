#!/usr/bin/env bash
# PreToolUse (Bash): block `git commit` when staged changes add key-shaped strings or a .env file.
# Reports pattern name and file only, never the matched value.
set -euo pipefail
command -v jq >/dev/null || { echo "no-secrets: jq not installed, guard skipped" >&2; exit 0; }

input=$(cat)
cmd=$(jq -r '.tool_input.command // empty' <<<"$input")
cwd=$(jq -r '.cwd // empty' <<<"$input")
echo "$cmd" | grep -Eq '(^|[;&|[:space:]])git([[:space:]]+-[^[:space:]]+)*[[:space:]]+commit([[:space:]]|$)' || exit 0
[ -n "$cwd" ] && cd "$cwd"
git rev-parse --git-dir >/dev/null 2>&1 || exit 0

include_unstaged=0
echo "$cmd" | grep -Eq 'commit.*[[:space:]](-a|--all|-[a-zA-Z]*a[a-zA-Z]*)([[:space:]]|$)' && include_unstaged=1

files=$(git diff --cached --name-only)
if [ "$include_unstaged" = 1 ]; then files="$files"$'\n'"$(git diff --name-only)"; fi
while IFS= read -r f; do
  [ -z "$f" ] && continue
  case "$(basename "$f")" in
    .env.example | .env.sample | .env.template) ;;
    .env | .env.*) echo "no-secrets: $f is a secrets file and must not be committed" >&2; exit 2 ;;
  esac
done <<<"$files"

diff_added() {
  { git diff --cached -U0 -- . ':(exclude)*.env.example'
    if [ "$include_unstaged" = 1 ]; then git diff -U0 -- . ':(exclude)*.env.example'; fi
  } | awk '/^\+\+\+ b\//{file=substr($0,7); next} /^\+/ && !/^\+\+\+/{print file "\t" substr($0,2)}'
}

patterns=(
  "aws-access-key|AKIA[0-9A-Z]{16}"
  "anthropic-key|sk-ant-[A-Za-z0-9_-]{20,}"
  "openai-key|sk-(proj-)?[A-Za-z0-9_-]{20,}"
  "github-token|gh[pousr]_[A-Za-z0-9]{36}"
  "github-pat|github_pat_[A-Za-z0-9_]{20,}"
  "slack-token|xox[baprs]-[A-Za-z0-9-]{10,}"
  "groq-key|gsk_[A-Za-z0-9]{20,}"
  "google-api-key|AIza[0-9A-Za-z_-]{35}"
  "private-key|-----BEGIN [A-Z ]*PRIVATE KEY-----"
  "telegram-bot-token|[0-9]{8,10}:[A-Za-z0-9_-]{35}"
)
generic='(api[_-]?key|secret|token|password)[[:space:]]*[:=][[:space:]]*['"'"'"][^'"'"'"]{12,}['"'"'"]'

added=$(diff_added)
[ -z "$added" ] && exit 0
hits=""
report() { # $1 name, stdin: matching "file<TAB>line" rows
  local f
  while IFS=$'\t' read -r f _; do hits="$hits"$'\n'"  $1 in $f"; done
}
for p in "${patterns[@]}"; do
  name=${p%%|*}; re=${p#*|}
  report "$name" < <(grep -E -- "$re" <<<"$added" || true)
done
report generic-assignment < <(grep -Ei -- "$generic" <<<"$added" || true)

if [ -n "$hits" ]; then
  echo "no-secrets: commit blocked, staged changes look like they contain secrets:$(sort -u <<<"$hits")" >&2
  echo "Move the value to .env and reference it by name. If it is a false positive, Pranav commits himself." >&2
  exit 2
fi
exit 0
