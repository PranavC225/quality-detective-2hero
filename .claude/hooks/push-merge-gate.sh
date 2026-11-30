#!/usr/bin/env bash
# PreToolUse (Bash + GitHub MCP write tools): Pranav pushes and merges himself.
# Blocks `git push` and `gh pr merge` always; blocks `git merge` while on main/master;
# blocks any MCP tool routed here (merge_pull_request, push_files, create_or_update_file).
set -euo pipefail
command -v jq >/dev/null || { echo "push-merge-gate: jq not installed, guard skipped" >&2; exit 0; }

input=$(cat)
tool=$(jq -r '.tool_name // empty' <<<"$input")

block() {
  echo "push-merge-gate: $1 is blocked. Ask Pranav; he runs it himself." >&2
  exit 2
}

case "$tool" in
  mcp__*) block "$tool" ;;
  Bash) ;;
  *) exit 0 ;;
esac

cmd=$(jq -r '.tool_input.command // empty' <<<"$input")
cwd=$(jq -r '.cwd // empty' <<<"$input")
sep='(^|[;&|(`[:space:]])'
gitpre="${sep}git([[:space:]]+-[^[:space:]]+([[:space:]]+[^-[:space:]][^[:space:]]*)?)*[[:space:]]+"

if echo "$cmd" | grep -Eq "${gitpre}push([[:space:]]|$)"; then block "git push"; fi
if echo "$cmd" | grep -Eq "${sep}gh[[:space:]]+pr[[:space:]]+merge([[:space:]]|$)"; then block "gh pr merge"; fi
if echo "$cmd" | grep -Eq "${gitpre}merge([[:space:]]|$)"; then
  [ -n "$cwd" ] && cd "$cwd"
  branch=$(git branch --show-current 2>/dev/null || true)
  case "$branch" in main | master) block "git merge into $branch" ;; esac
fi
exit 0
