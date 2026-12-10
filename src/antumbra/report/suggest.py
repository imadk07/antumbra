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
    example_run_ids: list[str]
    example_urls: list[str]


def suggested_cases(result: CoverageResult) -> list[SuggestedCase]:
    return [
        SuggestedCase(
            family_id=gap.family_id,
            tools=gap.tools,
            share=gap.share,
            prod_runs=gap.prod_runs,
            runs_with_errors=gap.runs_with_errors,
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
