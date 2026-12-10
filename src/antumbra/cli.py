"""Command line interface."""

from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from antumbra import __version__
from antumbra.coverage import compute_coverage
from antumbra.readers.otlp import DEFAULT_MAX_FILE_BYTES, TraceReadError, read_runs
from antumbra.report.links import check_template, with_trace_urls
from antumbra.report.terminal import render_summary

app = typer.Typer(
    help="Measure how much of your agent's production behaviour its eval suite covers.",
    no_args_is_help=True,
    add_completion=False,
    # Never render a crash with source lines or local variables: they can hold trace text.
    pretty_exceptions_enable=False,
)

INTERNAL_ERROR = 1
INPUT_ERROR = 2
MIB = 1024 * 1024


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


@app.command()
def analyze(
    prod: Annotated[
        Path, typer.Option(help="Production traces: an OTLP/JSON file or a directory of them.")
    ],
    evals: Annotated[
        Path, typer.Option(help="Eval-run traces: an OTLP/JSON file or a directory of them.")
    ],
    ngram: Annotated[
        int, typer.Option(min=1, help="Path detail level: tool-name n-gram size.")
    ] = 2,
    top: Annotated[int, typer.Option(min=1, help="Number of gaps to list.")] = 10,
    json_output: Annotated[
        bool, typer.Option("--json", help="Print the full result as JSON.")
    ] = False,
    max_file_size: Annotated[
        int,
        typer.Option(
            min=1,
            help="Largest .json file (MiB) read whole, and longest JSON Lines line.",
        ),
    ] = DEFAULT_MAX_FILE_BYTES // MIB,
    trace_url: Annotated[
        str | None,
        typer.Option(
            help="Link template for example runs, e.g. https://tracing.example/trace/{run_id}.",
        ),
    ] = None,
) -> None:
    """Compare production trajectories against eval trajectories and report coverage."""
    read_warnings: list[str] = []
    try:
        limit = max_file_size * MIB
        prod_runs = read_runs(prod, max_file_bytes=limit, warnings=read_warnings)
        eval_runs = read_runs(evals, max_file_bytes=limit, warnings=read_warnings)
        result = compute_coverage(prod_runs, eval_runs, ngram_n=ngram, top=top)
        if trace_url is not None:
            result = with_trace_urls(result, check_template(trace_url))
    except TraceReadError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(INPUT_ERROR) from None
    except ValidationError as e:
        # pydantic messages repeat input values, so name the error type only.
        typer.echo(f"error: invalid trace data ({e.error_count()} validation errors)", err=True)
        raise typer.Exit(INPUT_ERROR) from None
    except ValueError as e:
        typer.echo(f"error: {e}", err=True)
        raise typer.Exit(INPUT_ERROR) from None
    except Exception as e:
        typer.echo(f"error: internal error ({type(e).__name__}); no trace content shown", err=True)
        raise typer.Exit(INTERNAL_ERROR) from None
    for warning in read_warnings + result.warnings:
        typer.echo(f"warning: {warning}", err=True)
    typer.echo(result.model_dump_json(indent=2) if json_output else render_summary(result))
