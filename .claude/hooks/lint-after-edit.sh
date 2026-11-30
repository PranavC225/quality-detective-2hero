#!/usr/bin/env bash
# PostToolUse (Edit|Write|MultiEdit): ruff check --fix + ruff format on the edited .py file.
# Runs inside the project's dev container (no host installs). Assumes the container's working_dir
# is the bind-mounted project root. Override service name with HARNESS_DEV_SERVICE and the ruff
# command with HARNESS_RUFF (e.g. "ruff" for an image with ruff on PATH) via the "env" block in
# .claude/settings.json. Default matches the Makefile: ruff as a uv dev dependency.
set -euo pipefail
command -v jq >/dev/null || exit 0

path=$(jq -r '.tool_input.file_path // empty')
case "$path" in *.py) ;; *) exit 0 ;; esac
[ -f "$path" ] || exit 0

root="${CLAUDE_PROJECT_DIR:-$(git -C "$(dirname "$path")" rev-parse --show-toplevel 2>/dev/null || pwd)}"
compose=""
for f in compose.yaml compose.yml docker-compose.yml docker-compose.yaml; do
  if [ -f "$root/$f" ]; then compose="$f"; break; fi
done
if [ -z "$compose" ]; then
  echo "lint-after-edit: no compose file in $root, ruff skipped (no host installs)" >&2
  exit 0
fi
if ! docker info >/dev/null 2>&1; then
  echo "lint-after-edit: docker not running, ruff skipped" >&2
  exit 0
fi

svc="${HARNESS_DEV_SERVICE:-dev}"
ruff="${HARNESS_RUFF:-uv run ruff}"
rel="${path#"$root"/}"
cd "$root"
if [ -n "$(docker compose ps -q --status running "$svc" 2>/dev/null)" ]; then
  run=(docker compose exec -T "$svc")
else
  run=(docker compose run --rm --no-deps -T "$svc")
fi

# Fix first so format cleans up after removed lines; format still runs when unfixable lint remains.
if out=$("${run[@]}" sh -c "r=0; $ruff check --fix --quiet \"\$1\" || r=1; $ruff format --quiet \"\$1\" || r=1; exit \$r" _ "$rel" 2>&1); then
  exit 0
fi
echo "lint-after-edit: ruff failed on $rel" >&2
echo "$out" >&2
exit 2
