"""Links from report entries to the runs in the user's own tracing tool."""

from urllib.parse import quote

from antumbra.coverage import CoverageResult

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
    """A copy of ``result`` whose gaps carry a link for each example run."""
    gaps = [
        gap.model_copy(
            update={"example_urls": [trace_url(template, r) for r in gap.example_run_ids]}
        )
        for gap in result.gaps
    ]
    return result.model_copy(update={"gaps": gaps})
