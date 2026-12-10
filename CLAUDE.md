# Antumbra

Read `docs/spec.md` (what and why) before changing code. If present, `docs/development-workflow.md` (how we work), `docs/plans/` (slice plans) and `docs/audits/` are local-only: read them, never commit them.

## Checks

- `uv run pytest`
- `uv run pyright` (strict on `src/`)
- `uv run ruff check .` and `uv run ruff format .`

Run all four before saying a change is done. The Stop hook runs pytest and pyright.

## Rules

- Never keep or print raw trace text: no input/output values, prompts, messages or tool arguments. The reader keeps only structure (span ids, kind, name, times, status, error type).
- Reports must never imply uncovered means broken.
- Keep tests few and aimed at the logic that can be wrong. Do not test libraries, getters or data classes.
- Small commits. Build the core (paths, families, coverage) sequentially, not in parallel worktrees.

## Gotchas

- OTLP/JSON encodes `intValue` and the `*TimeUnixNano` fields as strings. `status.code` can be an int (2) or the enum string `"STATUS_CODE_ERROR"`.
- Collector file-exporter output is JSON Lines (one request per line), even when the file is named `.json`.
- The GitHub Action installs from `.github/action-requirements.txt`, a hashed export of `uv.lock`. After any lockfile change (including Dependabot PRs), regenerate it: `uv export --frozen --no-dev --no-emit-project --no-header --format requirements-txt -o .github/action-requirements.txt`. CI fails until it matches.
