#!/usr/bin/env bash
# Stop: the turn cannot end while tests or the typecheck fail.
# Exit 2 blocks the stop and feeds stderr back to Claude.
input=$(cat)
# Second refusal in a row: let the turn end so the session cannot loop forever.
# Works without jq, so a missing jq can never block stopping for good.
retrying() { printf '%s' "$input" | grep -Eq '"stop_hook_active"[[:space:]]*:[[:space:]]*true'; }
cd "$(dirname "$0")/../.." || exit 0
log=$(mktemp)
uv run --quiet pytest -q >"$log" 2>&1
rc=$?
# Exit 5 = no tests collected (early in the project): not a failure.
if [ "$rc" -ne 0 ] && [ "$rc" -ne 5 ]; then
  { echo "pytest is failing:"; tail -n 30 "$log"; } >&2
  rm -f "$log"
  retrying && exit 0
  exit 2
fi
if ! uv run --quiet pyright >"$log" 2>&1; then
  { echo "pyright is failing:"; tail -n 30 "$log"; } >&2
  rm -f "$log"
  retrying && exit 0
  exit 2
fi
rm -f "$log"
exit 0
