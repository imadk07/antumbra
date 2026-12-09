#!/usr/bin/env bash
# PostToolUse (Edit|Write): run ruff format on the edited Python file.
f=$(jq -r '.tool_response.filePath // .tool_input.file_path // empty')
case "$f" in
  *.py) uv run --quiet ruff format --quiet -- "$f" ;;
esac
exit 0
