"""Links from report entries to the runs in the user's own tracing tool."""

from typing import TypeVar
from urllib.parse import quote

from antumbra.coverage import CoverageResult, CoveredFamily, Gap

T = TypeVar("T", Gap, CoveredFamily)

PLACEHOLDER = "{run_id}"


def check_template(template: str) -> str:
    """The template itself, or ValueError if it cannot produce a link per run."""
    if PLACEHOLDER not in template:
        raise ValueError(f"--trace-url must contain {PLACEHOLDER}")
    if not template.startswith(("https://", "http://")):
        raise ValueError("--trace-url must start with https:// or http://")
    return template


def trace_url(template: str, run_id: str) -> str:
    """``template`` with ``{run_id}`` replaced by the percent-encoded run id."""
    return template.replace(PLACEHOLDER, quote(run_id, safe=""))


def with_trace_urls(result: CoverageResult, template: str) -> CoverageResult:
    """A copy of ``result`` whose gaps and covered families carry a link per example run."""

    def linked(items: list[T]) -> list[T]:
        return [
            item.model_copy(
                update={"example_urls": [trace_url(template, r) for r in item.example_run_ids]}
            )
            for item in items
        ]

    return result.model_copy(
        update={
            "gaps": linked(result.gaps),
            "thin": linked(result.thin),
            "covered_failing": linked(result.covered_failing),
        }
    )
