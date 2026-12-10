# Changelog

All notable changes to Antumbra are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/). Before 1.0, minor versions may change the command line and the JSON result.

## [Unreleased]

## [0.1.0] - 2026-12-10

The first public release.

### Added

- `antumbra analyze`: traffic-weighted trajectory coverage with a 95% Wilson interval, the biggest uncovered path families with error counts and example runs, and eval-only families.
- `antumbra check`: a CI gate on minimum coverage, common-path coverage, a drop against a saved baseline, or a new gap above a traffic share.
- Production outcomes from `--outcome` (a numeric or boolean span attribute) or `--labels` (a JSON Lines file); only pass or fail is kept. With them, the report lists covered paths that fail in production more than average, and gaps show their failed runs.
- Eval outcomes from `--eval-outcome` or `--eval-labels`: a failed eval run does not count as coverage, and a gap that a failing eval run took says so. With `--traces`, eval runs no longer take their outcome from `--outcome`.
- Thinly covered families: covered paths with 5%+ of traffic and fewer than 3 eval runs (`--thin-share`, `--min-cases`). `suggest` now lists failing, uncovered and thin paths, each JSON item with a `kind`.
- A planted-gap benchmark (`scripts/planted_benchmark.py`, `docs/benchmark.md`) that checks family recovery and how far path settings move coverage against known truth.
- `--eval-case KEY`: with eval cases run more than once, the coverage one suite run gives on average, and the covered paths it reaches less than 90% of the time. Case ids are hashed, never kept.
- `--risky-tool GLOB`: coverage of the runs that call a risky tool, next to traffic-weighted coverage. Risky gaps are always listed and come first in `suggest`; `check --min-risky-coverage` gates on them.
- `antumbra doctor`: what was recognised in the traces and the path settings that suit them, each with the measurement behind it. It warns when paths do not repeat, as with open-ended agents, where coverage says little, and recommends `--max-edits 1` when 5% or more of runs are on a rare path one step from a common one.
- `antumbra suggest`: a checklist of eval cases to write, one per uncovered family; failure-driven gaps name the failing tools and recommend fault injection.
- Common-path coverage (families with 2+ runs and `--min-share` of traffic) and a Good-Turing estimate of behaviour not yet seen.
- `--group-by session` counts the traces of one conversation (`session.id` or `gen_ai.conversation.id`) as one run; the session id is hashed and never kept.
- Every report shows how far coverage moves when one path setting is changed (*Across path settings*), and warns when the spread is over 15 points.
- Each listed gap has a stability figure: how often it stays in the top list when production runs are resampled. Gaps that make the list by chance are marked uncertain.
- Path options: `--ngram`, `--outcomes` (mark failed steps), `--collapse-repeats`, `--max-edits` (merge near-identical paths), `--ignore-tool` and `--rename-tool`.
- OTLP/JSON reader for the OpenInference, OpenTelemetry GenAI and Traceloop/OpenLLMetry conventions: files, directories, gzip and stdin; one trace set split by `--eval-filter`.
- Text, JSON and Markdown output, `--save` for baselines, and `--trace-url` links into tracing tools.
- A GitHub Action that writes the report to the job summary, and a typed Python API, including `run_families` to join each run's family and coverage with your own labels.

### Fixed during field tests

- `--max-edits` no longer merges a failed call with its retry when `--outcomes` is on.
- When no tool call is recognised in production traces, the report now says coverage was not measured, and `check` fails, instead of showing 100% (found on Codex's own telemetry, which has no tool-call spans).

### Documentation

- [Validation study 1](docs/validation.md): on one support agent, failures did not concentrate in uncovered path families; the unseen estimate matched held-out data on average.

### Security

- Only trace structure is read. Attribute values such as prompts, messages and tool arguments are never stored or printed, and names are sanitised for the terminal and escaped in Markdown.

[Unreleased]: https://github.com/imadk07/antumbra/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/imadk07/antumbra/releases/tag/v0.1.0
