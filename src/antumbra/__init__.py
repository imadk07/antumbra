"""antumbra: trajectory coverage of an agent's eval suite against production traces.

The command line is the main interface. The same steps are available from Python::

    from antumbra import compute_coverage, read_runs, render_summary

    result = compute_coverage(read_runs(prod_dir), read_runs(evals_dir))
    print(render_summary(result))
"""

__version__ = "0.1.0"

from antumbra.check import CheckOutcome, run_check
from antumbra.coverage import (
    CommonCoverage,
    CoverageResult,
    EvalOnlyFamily,
    Gap,
    RunFamily,
    compute_coverage,
    run_families,
)
from antumbra.model import Run, Step
from antumbra.paths import ToolNames
from antumbra.readers.otlp import TraceReadError, read_runs, split_runs
from antumbra.report.markdown import render_markdown
from antumbra.report.terminal import render_summary

__all__ = [
    "CheckOutcome",
    "CommonCoverage",
    "CoverageResult",
    "EvalOnlyFamily",
    "Gap",
    "Run",
    "RunFamily",
    "Step",
    "ToolNames",
    "TraceReadError",
    "__version__",
    "compute_coverage",
    "read_runs",
    "render_markdown",
    "render_summary",
    "run_check",
    "run_families",
    "split_runs",
]
