## What and why

<!-- What does this change, and why is it needed? Link the issue if there is one. -->

## Checklist

- [ ] `uv run pytest`, `uv run pyright`, `uv run ruff check .` and `uv run ruff format .` pass
- [ ] No trace content (input or output values, prompts, messages, tool arguments) can reach output, errors or files
- [ ] Docs and `CHANGELOG.md` (under *Unreleased*) updated for user-visible changes
- [ ] If `uv.lock` changed, `.github/action-requirements.txt` is regenerated
