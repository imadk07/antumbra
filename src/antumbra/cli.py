"""Command line interface."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Annotated, NoReturn, TypeVar

import typer
from pydantic import ValidationError

from antumbra import __version__
from antumbra.check import CheckOutcome, check_settings, run_check
from antumbra.coverage import (
    DEFAULT_MIN_CASES,
    DEFAULT_MIN_SHARE,
    DEFAULT_THIN_SHARE,
    CoverageResult,
    compute_coverage,
)
from antumbra.doctor import diagnose, render_diagnosis
from antumbra.model import Run
from antumbra.outcomes import apply_labels, parse_outcome, read_labels
from antumbra.paths import ToolNames
from antumbra.readers.otlp import (
    DEFAULT_MAX_FILE_BYTES,
    STDIN,
    TraceReadError,
    read_runs,
    split_runs,
)
from antumbra.report.links import check_template, with_trace_urls
from antumbra.report.markdown import render_check_markdown, render_markdown
from antumbra.report.suggest import render_suggestions, suggested_cases
from antumbra.report.terminal import render_summary

app = typer.Typer(
    help="Measure how much of your agent's production behaviour its eval suite covers.",
    no_args_is_help=True,
    add_completion=False,
    # Never render a crash with source lines or local variables: they can hold trace text.
    pretty_exceptions_enable=False,
)

CHECK_FAILED = 1
INPUT_ERROR = 2
INTERNAL_ERROR = 3
MIB = 1024 * 1024

T = TypeVar("T")


class GroupBy(StrEnum):
    trace = "trace"
    session = "session"


class Format(StrEnum):
    text = "text"
    json = "json"
    markdown = "markdown"


Prod = Annotated[
    Path | None,
    typer.Option(help="Production traces: an OTLP/JSON file, a directory of them, or - for stdin."),
]
Evals = Annotated[
    Path | None,
    typer.Option(help="Eval-run traces: an OTLP/JSON file, a directory of them, or - for stdin."),
]
Traces = Annotated[
    Path | None,
    typer.Option(help="Production and eval traces together; split them with --eval-filter."),
]
EvalFilter = Annotated[
    str | None,
    typer.Option(
        help="With --traces: runs with this span or resource attribute are evals, e.g. "
        "deployment.environment=eval. The rest are production."
    ),
]
GroupByOpt = Annotated[
    GroupBy,
    typer.Option(
        help="What one run is: a trace, or a session (traces sharing session.id or "
        "gen_ai.conversation.id, so a multi-turn conversation counts once)."
    ),
]
Ngram = Annotated[int, typer.Option(min=1, help="Path detail level: tool-name n-gram size.")]
Outcomes = Annotated[
    bool,
    typer.Option(
        help="Mark failed steps in paths, e.g. 'search (error) > search', so a retry after "
        "a failure is its own family."
    ),
]
CollapseRepeats = Annotated[
    bool,
    typer.Option(help="Merge consecutive identical steps, so 'search > search' is 'search'."),
]
MaxEdits = Annotated[
    int,
    typer.Option(
        min=0,
        help="Merge path families whose paths differ by at most this many inserted or deleted "
        "steps (a swapped tool counts as two). 0, the default, keeps exact families.",
    ),
]
MinShare = Annotated[
    float,
    typer.Option(
        min=0.0,
        max=1.0,
        help="Common paths: families with 2+ runs and at least this share of traffic.",
    ),
]
Top = Annotated[int, typer.Option(min=1, help="Number of gaps to list.")]
OutcomeOpt = Annotated[
    str | None,
    typer.Option(
        "--outcome",
        help="Which production runs failed, from a span attribute you already record: "
        "KEY<NUMBER, KEY>=NUMBER, KEY=true and so on, e.g. 'feedback.score<0.5'. Only "
        "pass or fail is kept.",
    ),
]
Labels = Annotated[
    Path | None,
    typer.Option(
        help='Which production runs failed, from a JSON Lines file: {"run_id": ..., '
        '"failed": true}. Wins over --outcome.'
    ),
]
EvalOutcomeOpt = Annotated[
    str | None,
    typer.Option(
        "--eval-outcome",
        help="Which eval runs failed, from a span attribute your eval harness records, in "
        "the same form as --outcome, e.g. 'eval.passed=false'. Failed eval runs do not "
        "count as coverage.",
    ),
]
EvalLabels = Annotated[
    Path | None,
    typer.Option(
        help='Which eval runs failed, from a JSON Lines file: {"run_id": ..., "failed": true}. '
        "Failed eval runs do not count as coverage. Wins over --eval-outcome."
    ),
]
EvalCase = Annotated[
    str | None,
    typer.Option(
        help="The span attribute that names an eval case, e.g. 'eval.case_id'. When cases run "
        "more than once, the report adds the coverage one suite run gives on average and the "
        "paths evals reach only some of the time. The id is hashed, never kept.",
    ),
]
ThinShare = Annotated[
    float,
    typer.Option(
        min=0.0,
        max=1.0,
        help="Thinly covered: covered families with at least this share of traffic...",
    ),
]
MinCases = Annotated[int, typer.Option(min=1, help="...and fewer eval runs than this.")]
FormatOpt = Annotated[Format, typer.Option("--format", help="Output format.")]
Save = Annotated[
    Path | None,
    typer.Option(help="Also write the full JSON result to this file (use it as a --baseline)."),
]
MaxFileSize = Annotated[
    int,
    typer.Option(min=1, help="Largest .json file (MiB) read whole, and longest JSON Lines line."),
]
IgnoreTool = Annotated[
    list[str] | None,
    typer.Option(help="Leave out tools matching this glob, e.g. 'debug_*'. Repeatable."),
]
RiskyTool = Annotated[
    list[str] | None,
    typer.Option(
        help="Mark tools whose mistakes cost most, e.g. 'refund*'. Reports coverage of the "
        "runs that call one, next to traffic-weighted coverage. Repeatable."
    ),
]
RenameTool = Annotated[
    list[str] | None,
    typer.Option(
        help="Rename tools matching a glob: GLOB=NAME, e.g. 'search_v*=search'. Repeatable."
    ),
]
TraceUrl = Annotated[
    str | None,
    typer.Option(
        help="Link template for example runs, e.g. https://tracing.example/trace/{run_id}."
    ),
]


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"antumbra {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: Annotated[
        bool,
        typer.Option(
            "--version", callback=_version_callback, is_eager=True, help="Show version and exit."
        ),
    ] = False,
) -> None:
    """antumbra: trajectory coverage for agent eval suites."""


def _fail(message: str, code: int) -> NoReturn:
    typer.echo(f"error: {message}", err=True)
    raise typer.Exit(code)


def _guard(fn: Callable[[], T]) -> T:
    """Run ``fn``, turning every failure into a one-line message with no trace content."""
    try:
        return fn()
    except TraceReadError as e:
        _fail(str(e), INPUT_ERROR)
    except ValidationError as e:
        # pydantic messages repeat input values, so name the error count only.
        _fail(f"invalid trace data ({e.error_count()} validation errors)", INPUT_ERROR)
    except ValueError as e:
        _fail(str(e), INPUT_ERROR)
    except Exception as e:
        _fail(f"internal error ({type(e).__name__}); no trace content shown", INTERNAL_ERROR)


@dataclass(frozen=True)
class Inputs:
    prod: Path | None
    evals: Path | None
    traces: Path | None
    eval_filter: str | None
    group_by: GroupBy = GroupBy.trace
    outcome: str | None = None
    labels: Path | None = None
    eval_outcome: str | None = None
    eval_labels: Path | None = None
    eval_case: str | None = None

    def read(self, limit: int, warnings: list[str]) -> tuple[list[Run], list[Run]]:
        """(production runs, eval runs), each with outcomes from its own options."""
        prod, evals = self._read(limit, warnings)
        if self.labels is not None:
            prod = apply_labels(prod, read_labels(self.labels), warnings)
        if (self.outcome or self.labels) and not any(r.failed is not None for r in prod):
            warnings.append(
                "No production run has an outcome from --outcome or --labels, so failure "
                "rates are not reported."
            )
        if self.eval_labels is not None:
            evals = apply_labels(evals, read_labels(self.eval_labels), warnings)
        if (self.eval_outcome or self.eval_labels) and not any(r.failed is not None for r in evals):
            warnings.append(
                "No eval run has an outcome from --eval-outcome or --eval-labels, so every "
                "eval run counts as coverage."
            )
        return prod, evals

    def _read(self, limit: int, warnings: list[str]) -> tuple[list[Run], list[Run]]:
        rule = parse_outcome(self.outcome) if self.outcome is not None else None
        eval_rule = parse_outcome(self.eval_outcome) if self.eval_outcome is not None else None
        if self.traces is not None:
            if self.prod is not None or self.evals is not None:
                raise ValueError("give either --traces or --prod and --evals, not both")
            if self.eval_filter is None:
                raise ValueError("--traces needs --eval-filter KEY=VALUE to tell evals apart")
            key, sep, value = self.eval_filter.partition("=")
            if not (key and sep and value):
                raise ValueError("--eval-filter must look like KEY=VALUE")
            return split_runs(
                self.traces,
                (key, value),
                max_file_bytes=limit,
                warnings=warnings,
                by_session=self.group_by is GroupBy.session,
                outcome=rule,
                eval_outcome=eval_rule,
                case_key=self.eval_case,
            )
        if self.eval_filter is not None:
            raise ValueError("--eval-filter only works with --traces")
        if self.prod is None or self.evals is None:
            raise ValueError("give --prod and --evals, or --traces with --eval-filter")
        if self.prod == STDIN and self.evals == STDIN:
            raise ValueError("only one of --prod and --evals can read stdin")
        by_session = self.group_by is GroupBy.session
        return (
            read_runs(
                self.prod,
                max_file_bytes=limit,
                warnings=warnings,
                by_session=by_session,
                outcome=rule,
            ),
            read_runs(
                self.evals,
                max_file_bytes=limit,
                warnings=warnings,
                by_session=by_session,
                outcome=eval_rule,
                case_key=self.eval_case,
            ),
        )


def _tool_names(ignore: list[str] | None, rename: list[str] | None) -> ToolNames:
    rules: list[tuple[str, str]] = []
    for rule in rename or []:
        glob, sep, name = rule.rpartition("=")
        if not (glob and sep and name):
            raise ValueError("--rename-tool must look like GLOB=NAME")
        rules.append((glob, name))
    return ToolNames(ignore=tuple(ignore or ()), rename=tuple(rules))


def _analyze(
    inputs: Inputs,
    *,
    ngram: int,
    top: int,
    max_file_size: int,
    trace_url: str | None,
    tool_names: ToolNames,
    outcomes: bool,
    collapse_repeats: bool,
    min_share: float = DEFAULT_MIN_SHARE,
    max_edits: int = 0,
    list_all_gaps: bool = False,
    thin_share: float = DEFAULT_THIN_SHARE,
    min_cases: int = DEFAULT_MIN_CASES,
    risky_tools: list[str] | None = None,
) -> CoverageResult:
    warnings: list[str] = []
    template = check_template(trace_url) if trace_url is not None else None
    if template is not None and inputs.group_by is GroupBy.session:
        warnings.append(
            "With --group-by session, example run ids of sessions are hashes, not trace ids, "
            "so their --trace-url links will not resolve."
        )
    prod_runs, eval_runs = inputs.read(max_file_size * MIB, warnings)
    result = compute_coverage(
        prod_runs,
        eval_runs,
        ngram_n=ngram,
        top=top,
        tool_names=tool_names,
        outcomes=outcomes,
        collapse_repeats=collapse_repeats,
        min_share=min_share,
        max_edits=max_edits,
        list_all_gaps=list_all_gaps,
        thin_share=thin_share,
        min_cases=min_cases,
        risky_tools=risky_tools or (),
    )
    if template is not None:
        result = with_trace_urls(result, template)
    return result.model_copy(
        update={"warnings": warnings + result.warnings, "run_unit": inputs.group_by.value}
    )


def _save(result: CoverageResult, path: Path | None) -> None:
    if path is None:
        return
    try:
        path.write_text(result.model_dump_json(indent=2) + "\n", encoding="utf-8")
    except OSError as e:
        _fail(f"{path}: cannot write ({type(e).__name__})", INPUT_ERROR)


def _load_baseline(path: Path) -> CoverageResult:
    try:
        return CoverageResult.model_validate_json(path.read_bytes())
    except OSError as e:
        _fail(f"{path}: cannot read baseline ({type(e).__name__})", INPUT_ERROR)
    except ValidationError:
        _fail(f"{path}: not an antumbra JSON result (make one with --save)", INPUT_ERROR)


def _warn(result: CoverageResult) -> None:
    for warning in result.warnings:
        typer.echo(f"warning: {warning}", err=True)


@app.command()
def analyze(
    prod: Prod = None,
    evals: Evals = None,
    traces: Traces = None,
    eval_filter: EvalFilter = None,
    group_by: GroupByOpt = GroupBy.trace,
    outcome: OutcomeOpt = None,
    labels: Labels = None,
    eval_outcome: EvalOutcomeOpt = None,
    eval_labels: EvalLabels = None,
    eval_case: EvalCase = None,
    ngram: Ngram = 2,
    outcomes: Outcomes = False,
    collapse_repeats: CollapseRepeats = False,
    max_edits: MaxEdits = 0,
    min_share: MinShare = DEFAULT_MIN_SHARE,
    thin_share: ThinShare = DEFAULT_THIN_SHARE,
    min_cases: MinCases = DEFAULT_MIN_CASES,
    top: Top = 10,
    output_format: FormatOpt = Format.text,
    save: Save = None,
    max_file_size: MaxFileSize = DEFAULT_MAX_FILE_BYTES // MIB,
    trace_url: TraceUrl = None,
    ignore_tool: IgnoreTool = None,
    rename_tool: RenameTool = None,
    risky_tool: RiskyTool = None,
) -> None:
    """Compare production trajectories against eval trajectories and report coverage."""
    inputs = Inputs(
        prod,
        evals,
        traces,
        eval_filter,
        group_by,
        outcome,
        labels,
        eval_outcome,
        eval_labels,
        eval_case,
    )
    result = _guard(
        lambda: _analyze(
            inputs,
            ngram=ngram,
            top=top,
            max_file_size=max_file_size,
            trace_url=trace_url,
            tool_names=_tool_names(ignore_tool, rename_tool),
            outcomes=outcomes,
            collapse_repeats=collapse_repeats,
            max_edits=max_edits,
            min_share=min_share,
            thin_share=thin_share,
            min_cases=min_cases,
            risky_tools=risky_tool,
        )
    )
    _save(result, save)
    _warn(result)
    if output_format is Format.json:
        typer.echo(result.model_dump_json(indent=2))
    elif output_format is Format.markdown:
        typer.echo(render_markdown(result))
    else:
        typer.echo(render_summary(result))


@app.command()
def check(
    prod: Prod = None,
    evals: Evals = None,
    traces: Traces = None,
    eval_filter: EvalFilter = None,
    group_by: GroupByOpt = GroupBy.trace,
    outcome: OutcomeOpt = None,
    labels: Labels = None,
    eval_outcome: EvalOutcomeOpt = None,
    eval_labels: EvalLabels = None,
    eval_case: EvalCase = None,
    min_coverage: Annotated[
        float | None,
        typer.Option(min=0.0, max=1.0, help="Fail if coverage is below this share, e.g. 0.6."),
    ] = None,
    baseline: Annotated[
        Path | None,
        typer.Option(help="An earlier result saved with --save, to compare against."),
    ] = None,
    max_drop: Annotated[
        float,
        typer.Option(min=0.0, max=1.0, help="With --baseline: largest allowed fall in coverage."),
    ] = 0.02,
    min_common_coverage: Annotated[
        float | None,
        typer.Option(
            min=0.0,
            max=1.0,
            help="Fail if coverage of the common paths (see --min-share) is below this share.",
        ),
    ] = None,
    min_risky_coverage: Annotated[
        float | None,
        typer.Option(
            min=0.0,
            max=1.0,
            help="Fail if coverage of the runs that call a --risky-tool is below this share.",
        ),
    ] = None,
    max_new_gap: Annotated[
        float | None,
        typer.Option(
            min=0.0,
            max=1.0,
            help="With --baseline: fail if a family uncovered now but not in the baseline "
            "holds more than this share of production traffic.",
        ),
    ] = None,
    ngram: Ngram = 2,
    outcomes: Outcomes = False,
    collapse_repeats: CollapseRepeats = False,
    max_edits: MaxEdits = 0,
    min_share: MinShare = DEFAULT_MIN_SHARE,
    thin_share: ThinShare = DEFAULT_THIN_SHARE,
    min_cases: MinCases = DEFAULT_MIN_CASES,
    top: Top = 10,
    output_format: FormatOpt = Format.text,
    save: Save = None,
    max_file_size: MaxFileSize = DEFAULT_MAX_FILE_BYTES // MIB,
    trace_url: TraceUrl = None,
    ignore_tool: IgnoreTool = None,
    rename_tool: RenameTool = None,
    risky_tool: RiskyTool = None,
) -> None:
    """Like analyze, then exit 1 if coverage misses a threshold or fell from a baseline."""
    _guard(
        lambda: check_settings(
            min_coverage,
            baseline is not None,
            max_new_gap,
            min_common_coverage,
            min_risky_coverage,
            bool(risky_tool),
        )
    )
    base = _load_baseline(baseline) if baseline is not None else None
    inputs = Inputs(
        prod,
        evals,
        traces,
        eval_filter,
        group_by,
        outcome,
        labels,
        eval_outcome,
        eval_labels,
        eval_case,
    )
    full = _guard(
        lambda: _analyze(
            inputs,
            ngram=ngram,
            top=top,
            list_all_gaps=True,
            max_file_size=max_file_size,
            trace_url=trace_url,
            tool_names=_tool_names(ignore_tool, rename_tool),
            outcomes=outcomes,
            collapse_repeats=collapse_repeats,
            max_edits=max_edits,
            min_share=min_share,
            thin_share=thin_share,
            min_cases=min_cases,
            risky_tools=risky_tool,
        )
    )
    checked = _guard(
        lambda: run_check(
            full,
            min_coverage=min_coverage,
            baseline=base,
            max_drop=max_drop,
            max_new_gap=max_new_gap,
            min_common_coverage=min_common_coverage,
            min_risky_coverage=min_risky_coverage,
        )
    )
    result = full.model_copy(update={"gaps": full.gaps[:top]})
    checked = CheckOutcome(passed=checked.passed, failures=checked.failures, result=result)
    _save(result, save)
    _warn(result)
    if output_format is Format.json:
        typer.echo(checked.model_dump_json(indent=2))
    elif output_format is Format.markdown:
        typer.echo(render_check_markdown(checked))
    else:
        summary = (
            ["Coverage check passed."]
            if checked.passed
            else ["Coverage check failed:"] + [f"  - {f}" for f in checked.failures]
        )
        typer.echo("\n".join([render_summary(result), "", *summary]))
    if not checked.passed:
        raise typer.Exit(CHECK_FAILED)


@app.command()
def suggest(
    prod: Prod = None,
    evals: Evals = None,
    traces: Traces = None,
    eval_filter: EvalFilter = None,
    group_by: GroupByOpt = GroupBy.trace,
    outcome: OutcomeOpt = None,
    labels: Labels = None,
    eval_outcome: EvalOutcomeOpt = None,
    eval_labels: EvalLabels = None,
    eval_case: EvalCase = None,
    ngram: Ngram = 2,
    outcomes: Outcomes = False,
    collapse_repeats: CollapseRepeats = False,
    max_edits: MaxEdits = 0,
    thin_share: ThinShare = DEFAULT_THIN_SHARE,
    min_cases: MinCases = DEFAULT_MIN_CASES,
    top: Top = 10,
    output_format: Annotated[
        Format, typer.Option("--format", help="markdown (also for text) or json.")
    ] = Format.markdown,
    max_file_size: MaxFileSize = DEFAULT_MAX_FILE_BYTES // MIB,
    trace_url: TraceUrl = None,
    ignore_tool: IgnoreTool = None,
    rename_tool: RenameTool = None,
    risky_tool: RiskyTool = None,
) -> None:
    """List the eval cases to write next: one per uncovered family, largest first."""
    inputs = Inputs(
        prod,
        evals,
        traces,
        eval_filter,
        group_by,
        outcome,
        labels,
        eval_outcome,
        eval_labels,
        eval_case,
    )
    result = _guard(
        lambda: _analyze(
            inputs,
            ngram=ngram,
            top=top,
            max_file_size=max_file_size,
            trace_url=trace_url,
            tool_names=_tool_names(ignore_tool, rename_tool),
            outcomes=outcomes,
            collapse_repeats=collapse_repeats,
            max_edits=max_edits,
            thin_share=thin_share,
            min_cases=min_cases,
            risky_tools=risky_tool,
        )
    )
    _warn(result)
    if output_format is Format.json:
        cases = [c.model_dump() for c in suggested_cases(result)]
        typer.echo(json.dumps(cases, indent=2, ensure_ascii=False))
    else:
        typer.echo(render_suggestions(result))


@app.command()
def doctor(
    prod: Prod = None,
    evals: Evals = None,
    traces: Traces = None,
    eval_filter: EvalFilter = None,
    group_by: GroupByOpt = GroupBy.trace,
    eval_outcome: EvalOutcomeOpt = None,
    eval_labels: EvalLabels = None,
    output_format: Annotated[
        Format, typer.Option("--format", help="text (also for markdown) or json.")
    ] = Format.text,
    max_file_size: MaxFileSize = DEFAULT_MAX_FILE_BYTES // MIB,
    ignore_tool: IgnoreTool = None,
    rename_tool: RenameTool = None,
) -> None:
    """What was recognised in the traces, and the path settings that suit them, with reasons."""
    inputs = Inputs(
        prod,
        evals,
        traces,
        eval_filter,
        group_by,
        eval_outcome=eval_outcome,
        eval_labels=eval_labels,
    )
    warnings: list[str] = []

    def run() -> str:
        prod_runs, eval_runs = inputs.read(max_file_size * MIB, warnings)
        d = diagnose(prod_runs, eval_runs, _tool_names(ignore_tool, rename_tool))
        return d.model_dump_json(indent=2) if output_format is Format.json else render_diagnosis(d)

    report = _guard(run)
    for warning in warnings:
        typer.echo(f"warning: {warning}", err=True)
    typer.echo(report)
