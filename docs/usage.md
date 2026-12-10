# Antumbra usage reference

Everything the [README](../README.md) leaves out: every command and option, exit codes, the GitHub Action, the Python API and how to get traces in.

- [Commands](#commands)
- [Options](#options)
- [Reading the report](#reading-the-report)
- [Exit codes](#exit-codes)
- [GitHub Action](#github-action)
- [Python API](#python-api)
- [Getting traces in](#getting-traces-in)

## Commands

| Command | What it does |
| --- | --- |
| `antumbra analyze` | The coverage report: runs, families, coverage with a 95% CI, the biggest gaps with example runs, and eval-only families. |
| `antumbra check` | The same report, then exit `1` when a gate fails (see [Gate options](#gate-options-check)). |
| `antumbra doctor` | What the traces contain and the path settings that suit them, each with the measurement behind it: spans read by kind, runs with no tool call, tools no eval calls, how often runs retry a failed tool or repeat a working one, the share of one-off paths, runs on a rare path one extra or missing step from a common path (5% or more makes it recommend `--max-edits 1`), coverage under each path setting, and recommended options. It warns when most runs stay on one-off paths even with `--max-edits 1`, which suggests an open-ended agent that antumbra does not suit. Run it first on new traces, or when the report warns that coverage depends on path settings. |
| `antumbra suggest` | The eval cases to write next, as a Markdown checklist or JSON, most actionable first: covered paths that fail in production (with outcomes; write cases from the failed runs), uncovered families (one case each; when most runs had a failed step it names the failing tools and says to inject that fault in the eval harness, since no input alone will reproduce it), and thinly covered paths (add cases that vary the inputs). Each JSON item has a `kind`: `failing`, `uncovered` or `thin`. |

All four take the same inputs; `doctor` takes `--ignore-tool` and `--rename-tool` but no other path options, since choosing those is its job.

## Options

### Inputs

| Option | Meaning |
| --- | --- |
| `--prod PATH`, `--evals PATH` | Production and eval-run traces: an OTLP/JSON file, a directory of them, or `-` for stdin (only one of the two). |
| `--traces PATH --eval-filter KEY=VALUE` | One trace set; runs where any span or resource has that attribute value are evals, the rest are production. |
| `--group-by trace\|session` | Default `trace`: one trace is one run. `session` joins the traces that share a `session.id` (OpenInference) or `gen_ai.conversation.id` (GenAI) into one run, so a multi-turn conversation counts once; a trace without one stays its own run. The session id is hashed at once and never kept: a session run's id is `session-` and that hash, so `--trace-url` links do not resolve for it. |
| `--max-file-size MIB` | Default 512. The largest `.json` file read whole; larger files are only read as JSON Lines, which streams. Also caps the length of one JSON Lines line. |

### Path detail

| Option | Meaning |
| --- | --- |
| `--ngram N` | Default `2`. Paths are compared as bags of tool-name n-grams. `1` groups runs by which tools ran (and how often); `2` also distinguishes order and retries. |
| `--outcomes` | Mark failed steps, so `search (error) > search` (a retry after a failure) is a different family from `search > search` (two calls that both worked). |
| `--collapse-repeats` | Merge consecutive identical steps, so `search > search` counts as `search`. On its own it also merges a failed call with its retry, which can hide failure paths; use it with `--outcomes`. |
| `--max-edits N` | Default `0`. Merge families whose paths differ by at most `N` inserted or deleted steps (a different tool in the same place counts as two), so near-identical paths stop splitting the long tail. Families are taken largest first; each joins the largest group whose leading path is within `N` edits, or leads a new group. Only leaders are compared, so near matches cannot chain. With `--outcomes`, paths whose failed steps differ are never merged. |
| `--ignore-tool GLOB` | Leave out matching tools, e.g. `debug_*`. Repeatable. |
| `--rename-tool GLOB=NAME` | Rename matching tools, e.g. `search_v*=search`. Repeatable; the first matching rule wins. |
| `--eval-case KEY` | The span attribute that names an eval case, e.g. `eval.case_id`. Agents do not take the same path every run, so run each case several times: when some case has 2+ runs, the report adds the coverage one run of the suite gives on average, and lists covered paths it reaches less than 90% of the time. The id is hashed and never kept. |
| `--risky-tool GLOB` | Tools whose mistakes cost most, e.g. `'refund*'` or `'delete_*'`. Repeatable. The report adds coverage of the runs that call one, next to traffic-weighted coverage, and always lists their gaps however rare; `suggest` puts them first. Matched against tool names after `--rename-tool`. Not taken by `doctor`. |
| `--min-share SHARE` | Default `0.01`. Common paths are families with 2+ runs and at least this share of traffic (`analyze` and `check`). |

Path detail can move the coverage number a lot. Every report shows how far (the *Across path settings* line), and warns when the spread is over 15 points.

### Outcomes and depth

Coverage says whether an eval takes a path, not whether it tries the inputs that break it. These options look further, without judging any text.

| Option | Meaning |
| --- | --- |
| `--outcome RULE` | Which production runs failed, from a span attribute you already record, such as user feedback, a score from your eval platform or an escalation flag: `KEY<NUMBER`, `KEY<=NUMBER`, `KEY>NUMBER`, `KEY>=NUMBER`, `KEY=NUMBER`, `KEY!=NUMBER`, `KEY=true` or `KEY=false`. Examples: `'feedback.score<0.5'`, `'escalated=true'`. A run fails when any of its spans matches; a run with no span carrying the attribute as a number or boolean is unlabelled. String values are never read, and only pass or fail is kept. |
| `--labels FILE` | Which production runs failed, from JSON Lines: `{"run_id": "<trace id>", "failed": true}`. Wins over `--outcome`. Ids that match no run are counted in a warning. |
| `--eval-outcome RULE`, `--eval-labels FILE` | Which eval runs failed, in the same forms as `--outcome` and `--labels`, e.g. `'eval.passed=false'`. A failed eval run does not count as coverage: it took the path but did not show the path works. With `--traces`, eval runs take their outcome only from these options, never from `--outcome`. Also accepted by `doctor`. |
| `--thin-share SHARE`, `--min-cases N` | Defaults `0.05` and `3`. A covered family is *thinly covered* when it carries at least `SHARE` of traffic and has fewer than `N` eval runs. Repeated runs of one eval case count separately. |

### Output

| Option | Meaning |
| --- | --- |
| `--format text\|json\|markdown` | `text` for the terminal, `json` for scripts, `markdown` for pull request comments and CI job summaries. `suggest` defaults to `markdown`. |
| `--save FILE` | Also write the full JSON result, for example as a later `--baseline`. |
| `--top N` | Default 10. How many gaps to list. |
| `--trace-url TEMPLATE` | Turn example run ids into links, e.g. `https://tracing.example/trace/{run_id}`. |

### Gate options (`check`)

| Option | Fails when |
| --- | --- |
| `--min-coverage SHARE` | Coverage is below this share. |
| `--min-common-coverage SHARE` | Coverage of the common paths is below this share, or no family is common enough to measure. |
| `--min-risky-coverage SHARE` | Coverage of the runs that call a `--risky-tool` is below this share, or no run calls one. Needs `--risky-tool`. |
| `--baseline FILE --max-drop SHARE` | Coverage fell more than `SHARE` (default 0.02) since a result saved with `--save`. |
| `--baseline FILE --max-new-gap SHARE` | A family that was not a gap in the baseline now is, and holds more than `SHARE` of traffic. |

Give at least one of `--min-coverage`, `--min-common-coverage`, `--min-risky-coverage` or `--baseline`. Coverage is compared as a point estimate; the confidence interval is in the report, so a reviewer can judge whether a small change is noise. A baseline must use the same `--group-by`, `--ngram`, `--outcomes`, `--collapse-repeats`, `--max-edits`, `--ignore-tool` and `--rename-tool` settings, so families can be matched; `check` refuses one that does not.

## Reading the report

```
Production runs: 2,000    Eval runs: 40
Path families found: 8 (5 covered by evals)
Trajectory coverage: 68% (95% CI 66 to 70%)
Common paths coverage: 68% (95% CI 66 to 70%), 2,000 runs in 8 families with 2+ runs and 1%+ of traffic
Not yet seen: an estimated 0% of production runs follow paths this sample has not shown (Good-Turing)
Across path settings: 64% to 90% (--max-edits 1 moves it most, to 90%)
Biggest gaps (share of production traffic, 0 eval cases):
  1. 14%  lookup_order > lookup_order > ask_user
          289 runs, 289 with an error span. Examples: prod-00004, prod-00008
```

- **Trajectory coverage**: the share of production runs whose path family has at least one eval run, with a Wilson score 95% interval.
- **Common paths coverage**: the same, counting only families with 2+ runs and `--min-share` of traffic. Real agents produce a long tail of one-off paths that pulls the overall number down; this line shows how well the frequent behaviour is tested.
- **Not yet seen**: the Good-Turing estimate of behaviour the sample has not shown at all, i.e. the share of runs whose path appeared exactly once. It is an estimate, not a measurement. In the [validation study](validation.md) it matched held-out data on average, but a single sample of 75 runs was typically about 6 points off.
- **Across path settings**: coverage recomputed with one path setting changed at a time (`--ngram` 1, 2 and 3, `--outcomes` on or off, `--collapse-repeats` on or off, `--max-edits` 0 or 1), and the change that moves it most. A wide range means the headline number depends on how paths are defined; pick the setting that matches what you mean by "the same behaviour" before gating on it. A spread over 15 points also prints a warning. In JSON: `settings_range`.
- **Biggest gaps**: uncovered families, largest first, with how many of their runs had an error span and example run ids (trace ids) to open in your tracing tool. Each gap is resampled 200 times (a seeded Poisson bootstrap of production runs): when it stays in the top `--top` in fewer than 80% of resamples, the report says its place in the list is uncertain, so a small gap that only made the list by chance is not mistaken for a priority. In JSON: `stability`.
- **Production outcomes** (with `--outcome` or `--labels`): how many labelled production runs failed. Each gap also shows its failed runs.
- **Repeated evals** (with `--eval-case`, once a case has 2+ runs): the coverage one run of the suite gives on average. A case reaches a path with the share of its runs that passed on it; a path counts with the chance that at least one case reaches it. Covered paths reached less than 90% of the time are listed as reached only by chance. In JSON: `repeats`.
- **Risky paths coverage** (with `--risky-tool`): coverage of the production runs that call a risky tool, with its interval, the share of traffic they carry and how many of their families are uncovered. Each gap says whether it calls one. In JSON: `risky`, and `risky` on each gap.
- **Eval outcomes** (with `--eval-outcome` or `--eval-labels`): how many eval runs failed and so do not count as coverage. A gap that a failing eval run took says so, and `suggest` says to fix the agent or that eval before writing another case. In JSON: `failed_eval_runs`, and `failing_eval_runs` on each gap.
- **Covered but failing in production** (with outcomes): covered families whose failure rate is above the overall rate even at the low end of its 95% Wilson interval. The eval takes the path but probably does not try the inputs that fail; the failed runs are listed first. In JSON: `covered_failing`.
- **Thinly covered**: covered families with `--thin-share` of traffic and fewer than `--min-cases` eval runs. In JSON: `thin`.
- **Eval-only families**: eval paths that no production run takes, listed when present.

If no tool spans are recognised, or no eval runs are found, a warning goes to stderr instead of a silently misleading number.

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | The report was produced, and `check` passed. Warnings, if any, are on stderr. |
| `1` | `antumbra check` failed. |
| `2` | Bad input, such as a missing path, invalid JSON or no production runs. |
| `3` | Internal error. No trace content is shown; please [report it](https://github.com/imadk07/antumbra/issues). |

## GitHub Action

The action runs `check` (or `analyze` when no gate is set), writes the Markdown report to the job summary, and fails the job when the check fails.

```yaml
- uses: imadk07/antumbra@main # pin to a release commit SHA once v0.1.0 is out
  id: coverage
  with:
    prod: traces/prod
    evals: traces/evals
    min-coverage: "0.6"
    outcomes: "true"
```

| Input | Default | Meaning |
| --- | --- | --- |
| `prod`, `evals` | | Production and eval traces (file or directory). |
| `traces`, `eval-filter` | | One trace set split by an attribute, `KEY=VALUE`. |
| `min-coverage` | | Fail below this coverage. |
| `min-common-coverage` | | Fail below this common-path coverage. |
| `min-risky-coverage` | | Fail below this coverage of runs that call a risky tool. |
| `risky-tools` | | Risky tool globs, one per line. |
| `eval-case` | | Span attribute naming an eval case, for repeated eval runs. |
| `min-share` | `0.01` | Traffic share that makes a family common. |
| `baseline` | | An earlier `result-file` to compare against. |
| `max-drop` | `0.02` | With `baseline`, the largest allowed fall in coverage. |
| `max-new-gap` | | With `baseline`, fail on a new gap above this share. |
| `group-by` | `trace` | `session` to count a multi-turn conversation as one run. |
| `ngram` | `2` | Path detail level. |
| `outcomes`, `collapse-repeats` | `false` | Set to `"true"` to enable. |
| `max-edits` | `0` | Merge families within this many steps of each other. |
| `outcome` | | Which production runs failed, from a span attribute, e.g. `feedback.score<0.5`. |
| `labels` | | Which production runs failed, from a JSON Lines file. |
| `eval-outcome`, `eval-labels` | | Which eval runs failed, the same way; failed eval runs do not count as coverage. |
| `thin-share`, `min-cases` | `0.05`, `3` | When a covered family counts as thinly covered. |
| `top` | `10` | Number of gaps listed. |
| `trace-url` | | Link template containing `{run_id}`. |

Outputs: `coverage` (a share between 0 and 1), `passed`, and `result-file`, a JSON result you can keep (for example as an artifact) and pass as `baseline` next time. The action installs Antumbra's locked, hash-checked dependencies into its own virtual environment and leaves your job's Python unchanged.

## Python API

```python
from pathlib import Path

from antumbra import compute_coverage, read_runs, render_summary, run_check

result = compute_coverage(
    read_runs(Path("traces/prod")),
    read_runs(Path("traces/evals")),
    outcomes=True,
)
print(result.coverage, result.common, [gap.tools for gap in result.gaps])
print(render_summary(result))
print(run_check(result, min_coverage=0.6).passed)
```

To check whether failures concentrate where your evals are missing, join each run's family and coverage with your own per-run labels:

```python
from antumbra import run_families

covered = {r.run_id: r.covered for r in run_families(prod_runs, eval_runs, outcomes=True)}
```

Or let Antumbra do the comparison: give production runs an outcome and read `covered_failing` and `thin` from the result.

```python
from antumbra import apply_labels, parse_outcome, read_labels

prod = read_runs(Path("traces/prod"), outcome=parse_outcome("feedback.score<0.5"))
prod = apply_labels(prod, read_labels(Path("labels.jsonl")))  # optional; wins over the attribute
result = compute_coverage(prod, read_runs(Path("traces/evals")))
print([(f.path, f.failed_runs, f.labelled_runs) for f in result.covered_failing])
```

Exported: `read_runs`, `split_runs`, `compute_coverage`, `run_families`, `run_check`, `diagnose`, `parse_outcome`, `read_labels`, `apply_labels`, `render_summary`, `render_markdown`, and the `CoverageResult`, `CommonCoverage`, `CoveredFamily`, `SettingsRange`, `RunFamily`, `Gap`, `EvalOnlyFamily`, `CheckOutcome`, `Diagnosis`, `OutcomeRule`, `Run`, `Step` and `ToolNames` models. The package is typed (`py.typed`), and `python -m antumbra` works like the `antumbra` command. The JSON result has a `schema_version` field, which changes when the format does, and stable `family_id`s, so results can be diffed across runs.

## Getting traces in

Antumbra reads OTLP/JSON: a file, a directory of `.json`, `.jsonl`, `.json.gz` or `.jsonl.gz` files, or `-` for stdin. Tool calls are recognised by the [OpenInference](https://github.com/Arize-ai/openinference) convention (`openinference.span.kind` = `TOOL` or `RETRIEVER`) the [OpenTelemetry GenAI](https://opentelemetry.io/docs/specs/semconv/gen-ai/) convention (`gen_ai.operation.name` = `execute_tool`), and the [Traceloop/OpenLLMetry](https://github.com/traceloop/openllmetry) convention (`traceloop.span.kind` = `tool`; the tool name is `traceloop.entity.name`, or the span name without its `.tool` suffix). Spans are grouped into runs by trace id, or by session with `--group-by session`.

**Production and eval traces in separate places:** `--prod DIR --evals DIR`.

**Both in one place**, which is common when evals export to the same backend: tag eval runs with an attribute, for example the resource attribute `deployment.environment=eval`, and split on it:

```bash
antumbra analyze --traces traces/ --eval-filter deployment.environment=eval
```

The value is compared and never stored.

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

The Collector writes JSON Lines even when the file is named `.json`; Antumbra handles both. The file exporter only compresses with zstd, and Antumbra reads gzip, so decompress zstd files through stdin: `zstd -dc traces.jsonl.zst | antumbra analyze --prod - --evals traces/evals/`.
