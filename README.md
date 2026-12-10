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
Path families found: 8
Trajectory coverage: 68% (95% CI 66 to 70%)
Biggest gaps (share of production traffic, 0 eval cases):
  1. 14%  lookup_order > lookup_order > ask_user
  2.  9%  search_kb > search_web > summarise
  3.  8%  search_kb > search_kb > search_web > summarise
Method: tool-ngram-bag(n=2) (baseline). Uncovered means unchecked, not broken.
```

Point `--prod` and `--evals` at your own OTLP/JSON exports (a file or a directory of `.json` / `.jsonl` files), for example from the OpenTelemetry Collector file exporter. Useful flags:

- `--ngram N`: path detail level. `1` groups runs by which tools ran. `2` (the default) also distinguishes order and retries.
- `--format text|json|markdown`: `json` for scripts, `markdown` for pull request comments and CI summaries.
- `--save FILE`: also write the JSON result, for example as a baseline for `check`.
- `--top`: how many gaps to list.
- `--max-file-size MIB` (default 512): the largest `.json` file read whole. Larger files are only read as JSON Lines, which streams. It also caps the length of any one JSON Lines line.

If no tool spans are recognised in your traces, or no eval runs are found, Antumbra prints a warning on stderr instead of silently reporting a misleading number.

Exit codes:

- `0`: the report was produced, and `check` passed (warnings, if any, are on stderr).
- `1`: `antumbra check` failed.
- `2`: bad input, such as a missing path, invalid JSON or no production runs.
- `3`: an internal error. No trace content is shown; please report it.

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
