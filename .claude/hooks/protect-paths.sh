#!/usr/bin/env bash
# PreToolUse (Edit|Write|MultiEdit|NotebookEdit): block edits to secrets, lockfiles, CI workflows.
set -euo pipefail
command -v jq >/dev/null || { echo "protect-paths: jq not installed, guard skipped" >&2; exit 0; }

path=$(jq -r '.tool_input.file_path // .tool_input.notebook_path // empty')
[ -z "$path" ] && exit 0

reason=""
case "$(basename "$path")" in
  .env.example | .env.sample | .env.template) exit 0 ;;
  .env | .env.*) reason="secrets file" ;;
  uv.lock) reason="lockfile (change it with uv add / uv remove / uv lock inside the container)" ;;
  allow-test-edits) reason="fix-test-lock override switch" ;;
esac
case "$path" in
  */.github/workflows/* | .github/workflows/*) reason="CI workflow" ;;
esac

if [ -n "$reason" ]; then
  echo "protect-paths: $path is a $reason. Pranav edits it himself." >&2
  exit 2
fi
exit 0
