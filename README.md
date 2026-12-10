# Antumbra

**Status: pre-alpha, unvalidated.** The coverage metric has not yet been shown to predict real failures. A validation study will follow v0.1.

Antumbra is an open source command line tool. It measures how much of what an AI agent really does in production is covered by its eval suite, and lists the common behaviours that no test touches.

Eval tests are written by hand, so they cover the situations someone imagined. Production traffic contains situations nobody imagined: a tool times out, the agent retries twice, then it falls back to asking the user. Antumbra does not judge the agent. It checks the tests: *do you have tests for what production actually does?*

- Reads OpenTelemetry traces (OTLP/JSON, with OpenInference or GenAI semantic conventions). It is vendor neutral.
- Reduces each run to an abstract path of tool calls. Attribute values (prompts, messages, tool arguments, inputs and outputs) are never stored or printed.
- Reports traffic-weighted trajectory coverage with a 95% confidence interval, and the largest uncovered path families.

Uncovered means unchecked, not broken.

## Quickstart

Antumbra is not on PyPI yet; the first release will be `v0.1.0`. Until then, install it from a clone with [uv](https://docs.astral.sh/uv/) and point it at your traces:

```bash
uv tool install .
antumbra analyze --prod traces/prod/ --evals traces/evals/
```

To try it on a demo dataset, run it from a clone of [the repository](https://github.com/imadk07/antumbra):

```bash
uv sync
uv run python scripts/make_demo_traces.py --out examples/demo
uv run antumbra analyze --prod examples/demo/prod --evals examples/demo/evals
```

This generates traces for a synthetic support agent whose evals leave out three behaviours, then reports:

```
Production runs: 2,000    Eval runs: 40
Path families found: 8 (5 covered by evals)
Trajectory coverage: 68% (95% CI 66 to 70%)
Common paths coverage: 68% (95% CI 66 to 70%), 2,000 runs in 8 families with 2+ runs and 1%+ of traffic
Not yet seen: an estimated 0% of production runs follow paths this sample has not shown (Good-Turing)
Biggest gaps (share of production traffic, 0 eval cases):
  1. 14%  lookup_order > lookup_order > ask_user
          289 runs, 289 with an error span. Examples: prod-00004, prod-00008
  2.  9%  search_kb > search_web > summarise
          187 runs, 0 with an error span. Examples: prod-00009, prod-00014
  3.  8%  search_kb > search_kb > search_web > summarise
          165 runs, 165 with an error span. Examples: prod-00010, prod-00016
Method: tool-ngram-bag(n=2) (baseline). Uncovered means unchecked, not broken.
```

Real agents often produce a long tail of one-off paths, which pulls the overall number down. "Common paths coverage" counts only the families with at least two runs and `--min-share` (default 1%) of traffic, so you can see how well the frequent behaviour is tested. "Not yet seen" is the Good-Turing estimate of behaviour the sample has not shown at all: the share of runs whose path appeared exactly once. It is an estimate, not a measurement, and is unvalidated.

The examples are trace ids: open them in your tracing tool to see what happened, or pass `--trace-url 'https://your-tracing-tool/trace/{run_id}'` to print links. If an eval family matches no production run, an "Eval-only families" section lists it.

Point `--prod` and `--evals` at your own OTLP/JSON exports (see [Getting traces in](#getting-traces-in)). Useful flags:

- `--ngram N`: path detail level. `1` groups runs by which tools ran. `2` (the default) also distinguishes order and retries.
- `--outcomes`: mark failed steps, so `search (error) > search` (a retry after a failure) is a different family from `search > search` (two calls that both worked).
- `--collapse-repeats`: merge consecutive identical steps, so `search > search` counts as `search`. On its own it also merges a failed call with its retry, which can hide failure paths; use it with `--outcomes` so a retry after a failure stays visible. Path detail can move the coverage number a lot: try the report with and without these before choosing a gate.
- `--format text|json|markdown`: `json` for scripts, `markdown` for pull request comments and CI summaries.
- `--save FILE`: also write the JSON result, for example as a baseline for `check`.
- `--top`: how many gaps to list.
- `--trace-url TEMPLATE`: link each example run into your tracing tool; `{run_id}` is replaced by the trace id.
- `--ignore-tool GLOB`, `--rename-tool GLOB=NAME` (repeatable): drop noisy tools, or merge names such as `search_v*=search`, before paths are compared.
- `--max-file-size MIB` (default 512): the largest `.json` file read whole. Larger files are only read as JSON Lines, which streams. It also caps the length of any one JSON Lines line.

If no tool spans are recognised in your traces, or no eval runs are found, Antumbra prints a warning on stderr instead of silently reporting a misleading number.

Exit codes:

- `0`: the report was produced, and `check` passed (warnings, if any, are on stderr).
- `1`: `antumbra check` failed.
- `2`: bad input, such as a missing path, invalid JSON or no production runs.
- `3`: an internal error. No trace content is shown; please report it.

## Commands

- `antumbra analyze`: the coverage report.
- `antumbra check`: the same, then exit `1` if coverage is below `--min-coverage`, fell more than `--max-drop` (default 0.02) from a `--baseline` result, if common-path coverage is below `--min-common-coverage`, or, with `--max-new-gap SHARE`, if a family that was not uncovered in the baseline now is and holds more than that share of traffic. Coverage is compared as a point estimate; the confidence interval is in the report. A baseline must use the same `--ngram`, `--outcomes`, `--collapse-repeats`, `--ignore-tool` and `--rename-tool` settings, so families can be matched.
- `antumbra suggest`: the eval cases to write next, as a Markdown checklist (or `--format json`): one per uncovered family, with its tool sequence, traffic share and example runs. When most of a family's runs had a failed step, it names the failing tools and says to inject that fault in the eval harness, since no input alone will reproduce it.

## Using it in CI

With the GitHub Action, the report goes to the job summary and the job fails when the check fails:

```yaml
- uses: imadk07/antumbra@main # pin to a release commit SHA once v0.1.0 is out
  id: coverage
  with:
    prod: traces/prod
    evals: traces/evals
    min-coverage: "0.6"
```

Inputs: `prod`, `evals`, `traces`, `eval-filter`, `min-coverage`, `min-common-coverage`, `min-share`, `baseline`, `max-drop`, `max-new-gap`, `ngram`, `outcomes`, `collapse-repeats`, `top`, `trace-url`. Outputs: `coverage`, `passed`, and `result-file`, a JSON result you can keep (for example as an artifact) and pass as `baseline` next time. Without `min-coverage`, `min-common-coverage` or `baseline` it only reports. The action installs antumbra's locked, hash-checked dependencies into its own virtual environment and leaves your job's Python unchanged.

Anywhere else, run the CLI directly:

```bash
antumbra check --prod traces/prod --evals traces/evals --min-coverage 0.6 --format markdown --save coverage.json
```

## Using it from Python

```python
from pathlib import Path

from antumbra import compute_coverage, read_runs, render_summary

result = compute_coverage(read_runs(Path("traces/prod")), read_runs(Path("traces/evals")))
print(result.coverage, [gap.tools for gap in result.gaps])
print(render_summary(result))
```

The package is typed (`py.typed`). The JSON result has a `schema_version` field, which changes when the format does.

## Getting traces in

Antumbra reads OTLP/JSON: a file, a directory of `.json`, `.jsonl`, `.json.gz` or `.jsonl.gz` files, or `-` for stdin.

**Production and eval traces in separate places:** `--prod DIR --evals DIR`.

**Both in one place**, which is common when evals export to the same backend: tag eval runs with an attribute, for example the resource attribute `deployment.environment=eval`, and split on it:

```bash
antumbra analyze --traces traces/ --eval-filter deployment.environment=eval
```

A run counts as an eval when any of its spans, or a span's resource, has that attribute value. The value is compared and never stored.

**Writing OTLP/JSON files.** If your agent already exports OpenTelemetry traces, add the [Collector file exporter](https://github.com/open-telemetry/opentelemetry-collector-contrib/tree/main/exporter/fileexporter) next to your existing backend:

```yaml
receivers:
  otlp:
    protocols:
      grpc:
      http:
exporters:
  file:
    path: ./traces/prod/traces.jsonl
    rotation:
      max_megabytes: 100
service:
  pipelines:
    traces:
      receivers: [otlp]
      exporters: [file] # plus the exporter for your tracing backend
```

The file exporter only compresses with zstd. Antumbra reads gzip, so decompress zstd files through stdin: `zstd -dc traces.jsonl.zst | antumbra analyze --prod - --evals traces/evals/`.

## What Antumbra keeps from your traces

Only structure: trace and span ids, span kinds, start and end times, status, error type, and **span and tool names**. Attribute values such as prompts, messages, tool arguments, inputs and outputs are never stored or printed, including in error messages.

Names are printed in the report, with control characters replaced so they cannot rewrite your terminal. Standard instrumentation uses fixed names such as `lookup_order`. If your own instrumentation puts user data into a span or tool name, that data will appear in the report.

## How it works

1. **Read.** Spans are grouped into runs by trace id. Tool calls are recognised by the OpenInference (`openinference.span.kind=TOOL`) or GenAI (`gen_ai.operation.name=execute_tool`) conventions.
2. **Path.** Each run becomes its ordered list of tool names, for example `lookup_order > lookup_order > ask_user`.
3. **Family.** Paths with the same multiset of tool-name n-grams form one family. This is the simple baseline; an outcome-aware, clustering-based comparer comes next.
4. **Coverage.** The share of production runs whose family has at least one eval run. Coverage is a binomial proportion, so the 95% CI is a Wilson score interval. It stays honest with few runs or coverage near 0% or 100%: 30 of 30 covered reports roughly 89 to 100%, not 100 to 100%.

## Docs

- [Design spec](https://github.com/imadk07/antumbra/blob/main/docs/spec.md)
- [Security policy](https://github.com/imadk07/antumbra/blob/main/SECURITY.md)

## License

Apache-2.0
