"""Eval cases to write: a to-do list from the uncovered families, structure only.

Each item is a tool sequence that production takes and no eval does, with
example runs to read for realistic inputs. No trace text is included.
"""

from pydantic import BaseModel

from antumbra.coverage import CoverageResult
from antumbra.report.markdown import escape


class SuggestedCase(BaseModel):
    family_id: str
    tools: list[str]
    share: float
    prod_runs: int
    runs_with_errors: int
    failing_tools: list[str]
    needs_fault_injection: bool
    example_run_ids: list[str]
    example_urls: list[str]


def _failure_driven(runs_with_errors: int, runs: int) -> bool:
    """Most runs in the family had a failed step: an input alone will rarely reproduce it."""
    return runs_with_errors * 2 > runs


def suggested_cases(result: CoverageResult) -> list[SuggestedCase]:
    return [
        SuggestedCase(
            family_id=gap.family_id,
            tools=gap.tools,
            share=gap.share,
            prod_runs=gap.prod_runs,
            runs_with_errors=gap.runs_with_errors,
            failing_tools=gap.failing_tools,
            needs_fault_injection=_failure_driven(gap.runs_with_errors, gap.prod_runs),
            example_run_ids=gap.example_run_ids,
            example_urls=gap.example_urls,
        )
        for gap in result.gaps
    ]


def render_suggestions(result: CoverageResult) -> str:
    cases = suggested_cases(result)
    if not cases:
        return "Every production path family already has an eval case."
    lines = [
        "## Eval cases to write",
        "",
        "Production behaviours with no eval case, largest first. For each, write an eval "
        "input that makes the agent take this tool sequence; the example runs show "
        "realistic inputs. Uncovered means unchecked, not broken.",
        "",
    ]
    for case in cases:
        tools = " → ".join(escape(t) for t in case.tools) or "(no tools)"
        lines.append(
            f"- [ ] **{case.share:.0%} of production runs** ({case.prod_runs:,} runs, "
            f"{case.runs_with_errors:,} with an error span): {tools}"
        )
        if case.needs_fault_injection:
            failing = ", ".join(escape(t) for t in case.failing_tools) or "a step"
            target = "that tool" if len(case.failing_tools) <= 1 else "those tools"
            lines.append(
                f"  - Failure-driven: {case.runs_with_errors:,} of {case.prod_runs:,} runs had "
                f"an error in {failing}. An input alone rarely reproduces this; make "
                f"{target} fail in the eval harness (fault injection)."
            )
        if case.example_urls:
            links = ", ".join(
                f"[{escape(r)}](<{u}>)"
                for r, u in zip(case.example_run_ids, case.example_urls, strict=False)
            )
            lines.append(f"  - Example runs: {links}")
        else:
            lines.append(f"  - Example runs: {', '.join(escape(r) for r in case.example_run_ids)}")
        lines.append(f"  - Family id: {case.family_id}")
    return "\n".join(lines)
