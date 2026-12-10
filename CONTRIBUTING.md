# Contributing to Antumbra

Thanks for your interest. Antumbra is small on purpose, so the best contributions are focused: a bug fix, a new trace convention, a clearer report, or evidence from running it on real traces.

## Before you start

- For anything larger than a small fix, open an issue first so we can agree on the approach.
- Read the [design spec](docs/spec.md) for what the project is for, and what it deliberately is not.
- Report security problems privately, as described in [SECURITY.md](SECURITY.md), not in a public issue.

## Development setup

You need [uv](https://docs.astral.sh/uv/). Python 3.11 or newer is installed by uv if missing.

```bash
git clone https://github.com/imadk07/antumbra && cd antumbra
uv sync
uv run antumbra --help
```

## Checks

Run all four before opening a pull request. CI runs the same on Python 3.11 to 3.13.

```bash
uv run pytest
uv run pyright          # strict on src/
uv run ruff check .
uv run ruff format .
```

## Ground rules

- **Never keep or print trace content.** The reader keeps only structure: span ids, kind, name, times, status and error type. No input or output values, prompts, messages or tool arguments may reach output, error messages or files. A change that weakens this will not be merged.
- **Reports must never imply that uncovered means broken.** Uncovered means unchecked.
- **Keep tests few and aimed at logic that can be wrong.** Do not test libraries, getters or data classes.
- **Small commits** with messages that say why, not only what.
- **Update the docs** ([README](README.md), [usage reference](docs/usage.md)) and add a line to the [changelog](CHANGELOG.md) under *Unreleased* for any user-visible change.

## Dependencies

The GitHub Action installs from `.github/action-requirements.txt`, a hash-locked export of `uv.lock`. After any lockfile change, regenerate it, or CI fails:

```bash
uv export --frozen --no-dev --no-emit-project --no-header --format requirements-txt -o .github/action-requirements.txt
```

## Trace format gotchas

- OTLP/JSON encodes `intValue` and the `*TimeUnixNano` fields as strings.
- `status.code` can be an int (`2`) or the enum string `"STATUS_CODE_ERROR"`.
- The Collector file exporter writes JSON Lines, one request per line, even when the file is named `.json`.

## License

By contributing, you agree that your contributions are licensed under the [Apache-2.0 license](LICENSE).
