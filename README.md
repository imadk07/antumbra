<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/logo-light.png">
    <img alt="Antumbra" src="https://raw.githubusercontent.com/imadk07/antumbra/main/docs/assets/logo-light.png" width="420">
  </picture>
</p>

<p align="center">
  <strong>Code coverage for AI agents.</strong><br>
  Shows which production behaviours no eval run exercises, with uncertainty,<br>
  and tests whether that predicts missed regressions.
</p>

<p align="center">
  <a href="https://github.com/imadk07/antumbra/actions/workflows/ci.yml"><img alt="CI" src="https://github.com/imadk07/antumbra/actions/workflows/ci.yml/badge.svg"></a>
  <a href="https://github.com/imadk07/antumbra/blob/main/LICENSE"><img alt="License: Apache-2.0" src="https://img.shields.io/badge/license-Apache--2.0-blue.svg"></a>
  <a href="https://pypi.org/project/antumbra/"><img alt="PyPI" src="https://img.shields.io/pypi/v/antumbra.svg"></a>
  <img alt="Python 3.11 to 3.13" src="https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue.svg">
  <img alt="Status: pre-alpha" src="https://img.shields.io/badge/status-pre--alpha-orange.svg">
</p>

---

Eval suites are written by hand, so they test what someone imagined. Production is full of what nobody imagined: a tool times out, the agent retries twice, then falls back to asking the user. That is how green evals still ship failures.

Antumbra reads the OpenTelemetry traces you already have, reduces every run to its sequence of tool calls, and tells you **what share of production traffic follows paths your evals never take**, with a confidence interval and the biggest gaps listed. It runs locally or as a GitHub Action, keeps no prompt or user text, and can fail a build when coverage drops.

> [!NOTE]
> **Pre-alpha.** Antumbra does not judge your agent; it audits your tests. *Uncovered means unchecked, not broken.* The evidence so far is mixed: in a [first validation study](https://github.com/imadk07/antumbra/blob/main/docs/validation.md) low coverage did not predict where failures appeared; in a [second](https://github.com/imadk07/antumbra/blob/main/docs/validation-2.md), paths no eval covered held most failures after a model swap, largely from one failure mode. Read coverage as how much of production your evals run, not as a failure forecast.

## Features

- **Trajectory coverage with honest statistics.** Traffic-weighted coverage with a 95% Wilson interval, so 30 of 30 covered runs reports roughly 89 to 100%, not a false 100%. A separate figure covers the common paths, plus a Good-Turing estimate of behaviour your sample has not shown yet.
- **The gaps, ranked.** The largest uncovered path families, how many of their runs had errors, and example trace ids or links into your tracing tool.
- **A to-do list of evals.** `antumbra suggest` turns gaps into eval cases to write, and flags gaps that need fault injection rather than a new input.
- **Settings you can trust.** Every report shows how far coverage moves under other path settings, marks gaps that only made the list by chance, and `antumbra doctor` recommends settings for your traces, with the measurement behind each one.
- **Beyond covered or not.** Give it the outcomes you already record (`--outcome 'feedback.score<0.5'` or a labels file) and it lists covered paths that still fail in production, plus busy paths covered by a single eval case. Give it your eval results too (`--eval-outcome` or `--eval-labels`) and a failing eval run no longer counts as coverage. No LLM judge, no trace text.
- **Evals are random too.** Agents do not take the same path every run. Run each eval case a few times and name the case (`--eval-case eval.case_id`): the report gives the coverage one run of your suite delivers on average, and lists covered paths it reaches only by chance.
- **Risk next to traffic.** Mark the tools whose mistakes cost most (`--risky-tool 'refund*'`) and the report adds coverage of the runs that call them, so a rare refund path is not hidden behind common harmless ones.
- **A CI gate.** Fail on a minimum coverage, a drop against a saved baseline, or a new gap above a traffic share. Markdown output for job summaries and PR comments.
- **Vendor neutral.** Plain OTLP/JSON with the OpenInference, OpenTelemetry GenAI or Traceloop/OpenLLMetry conventions, from any OpenTelemetry pipeline, for example the Collector's file exporter. Works alongside Langfuse, Phoenix or Braintrust rather than instead of them.
- **Private by design.** Only structure is read. Prompts, messages and tool arguments are never stored or printed.
- **Deterministic and fast.** No LLM in the loop: the same traces give the same number. 100,000 runs in about 5 seconds.

## Quickstart

Install from PyPI (Python 3.11 or later):

```bash
pip install antumbra        # or: uv tool install antumbra
antumbra analyze --prod traces/prod/ --evals traces/evals/
```

No traces handy? Clone the repository and generate a demo set for a synthetic support agent whose evals leave out three behaviours:

```bash
git clone https://github.com/imadk07/antumbra && cd antumbra
uv sync
uv run python scripts/make_demo_traces.py --out examples/demo
uv run antumbra analyze --prod examples/demo/prod --evals examples/demo/evals
```

```
Production runs: 2,000    Eval runs: 40
Path families found: 8 (5 covered by evals)
Trajectory coverage: 68% (95% CI 66 to 70%)
Common paths coverage: 68% (95% CI 66 to 70%), 2,000 runs in 8 families with 2+ runs and 1%+ of traffic
Not yet seen: an estimated 0% of production runs follow paths this sample has not shown (Good-Turing)
Across path settings: 68% to 92% (--max-edits 1 moves it most, to 92%)
Biggest gaps (share of production traffic, 0 eval cases):
  1. 14%  lookup_order > lookup_order > ask_user
          289 runs, 289 with an error span. Examples: prod-00004, prod-00008
  2.  9%  search_kb > search_web > summarise
          187 runs, 0 with an error span. Examples: prod-00009, prod-00014
  3.  8%  search_kb > search_kb > search_web > summarise
          165 runs, 165 with an error span. Examples: prod-00010, prod-00016
Method: tool-ngram-bag(n=2) (baseline). Uncovered means unchecked, not broken.
```

The spread across path settings also prints a warning. `antumbra doctor` explains it: 23% of these runs retry a tool that just failed, so it recommends `--outcomes`, and notes that `--max-edits 1` reaches 92% partly by merging failed calls with their retries.

Then turn the gaps into work:

```bash
antumbra doctor --prod examples/demo/prod --evals examples/demo/evals     # recommended settings, with reasons
antumbra suggest --prod examples/demo/prod --evals examples/demo/evals    # eval cases to write
antumbra check --prod examples/demo/prod --evals examples/demo/evals --min-coverage 0.7   # exits 1
```

## Where it fits

Antumbra measures the **shape** of behaviour: which tools ran, in what order, and whether they failed. It never reads what was said, so two runs on the same path count the same even if one gave the wrong answer. Pair it with an eval tool that scores answers; Antumbra tells you which behaviours those scores never see.

It suits **workflow agents with a small, fixed tool set**, such as support, helpdesk, booking or triage agents, where runs fall into repeating paths. Open-ended agents, such as coding or deep-research agents, take a nearly unique path every run, so families do not form and coverage says little. `antumbra doctor` warns when your traces look like that.

## How it works

1. **Read.** Spans are grouped into runs by trace id. Only structure is kept: span ids, kinds, names, times and status.
2. **Path.** Each run becomes its ordered tool calls, e.g. `lookup_order > lookup_order > ask_user`. With `--outcomes`, failed steps are marked: `lookup_order (error) > lookup_order`.
3. **Family.** Paths with the same bag of tool-name n-grams form one family, with a stable `family_id`. With `--max-edits N`, families whose paths differ by at most `N` steps are merged. A family is a group of near-identical tool paths, an inventory entry, not a claim about what the agent meant to do. On [planted data](https://github.com/imadk07/antumbra/blob/main/docs/benchmark.md), the default settings recovered only about half the planted families once 20% of runs had one extra, missing or swapped step; `--max-edits 1` recovered all of them, and `antumbra doctor` now recommends it when traces look like that.
4. **Coverage.** The share of production runs whose family has at least one eval run. A family that production uses and no eval reaches is a gap.

## Use it in CI

```yaml
- uses: imadk07/antumbra@v0.1.0 # or pin the release's commit SHA
  with:
    prod: traces/prod
    evals: traces/evals
    min-coverage: "0.6"
```

The report lands in the job summary, and the job fails when the gate does. Keep the `result-file` output and pass it back as `baseline` to fail on regressions instead of a fixed number. See the [Action reference](https://github.com/imadk07/antumbra/blob/main/docs/usage.md#github-action).

## Use it from Python

```python
from pathlib import Path

from antumbra import compute_coverage, read_runs, render_summary

result = compute_coverage(read_runs(Path("traces/prod")), read_runs(Path("traces/evals")))
print(render_summary(result))
```

## Documentation

- **[Usage reference](https://github.com/imadk07/antumbra/blob/main/docs/usage.md)**: every command and option, exit codes, the Action, the Python API, and how to export traces.
- **[Design spec](https://github.com/imadk07/antumbra/blob/main/docs/spec.md)**: the problem, prior art, the approaches considered, and the validation plan.
- **Validation studies**: does low coverage predict failures? [Study 1](https://github.com/imadk07/antumbra/blob/main/docs/validation.md) and [study 2](https://github.com/imadk07/antumbra/blob/main/docs/validation-2.md), and [study 3](https://github.com/imadk07/antumbra/blob/main/docs/validation-3.md) on whether evals with checks that catch faults make coverage mean more (they did not, in a small study), reported as they came out.
- **[Planted-gap benchmark](https://github.com/imadk07/antumbra/blob/main/docs/benchmark.md)**: does grouping recover known families, and how far do settings move the number? Judged against kill criteria set beforehand.
- **[Changelog](https://github.com/imadk07/antumbra/blob/main/CHANGELOG.md)**

## Privacy

Antumbra keeps trace and span ids, span kinds, start and end times, status, error type, and **span and tool names**. Attribute values such as prompts, messages, tool arguments, inputs and outputs are never stored or printed, including in error messages. Names are printed with control characters replaced, so they cannot rewrite your terminal, and escaped in Markdown, so they cannot inject links or HTML.

Standard instrumentation uses fixed names such as `lookup_order`. If your own instrumentation puts user data into a span or tool name, that data will appear in the report.

## Status and limitations

Antumbra is pre-alpha. The [two validation studies](https://github.com/imadk07/antumbra/blob/main/docs/validation.md) disagree on whether low coverage predicts failures ([study 2](https://github.com/imadk07/antumbra/blob/main/docs/validation-2.md)). Known limits today:

- Tool calls are recognised in the OpenInference, OpenTelemetry GenAI and Traceloop/OpenLLMetry conventions only.
- A run is one trace, or one session with `--group-by session`. Parallel tool calls are ordered by start time, and sub-agent calls are flattened.
- Behaviour shape only: two runs on the same path count the same, whatever they answered.
- Built for workflow agents with a small tool set, not open-ended agents whose paths rarely repeat (see [Where it fits](#where-it-fits)).
- Coverage is necessary, not sufficient: an eval that takes the right path but checks nothing, or never tries the input that breaks it, still counts as covering it. In the first validation study, the most common failure sat in a covered family. In the second, a failing eval run made a path that always failed in production count as covered; give Antumbra your eval outcomes so failing eval runs do not count.

The roadmap is in the [design spec](https://github.com/imadk07/antumbra/blob/main/docs/spec.md).

## Contributing

Issues and pull requests are welcome. Read [CONTRIBUTING.md](https://github.com/imadk07/antumbra/blob/main/CONTRIBUTING.md) for setup and the checks to run, and the [code of conduct](https://github.com/imadk07/antumbra/blob/main/CODE_OF_CONDUCT.md). Report security problems privately, as described in [SECURITY.md](https://github.com/imadk07/antumbra/blob/main/SECURITY.md).

## License

[Apache-2.0](https://github.com/imadk07/antumbra/blob/main/LICENSE)
