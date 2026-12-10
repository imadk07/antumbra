"""Eval cases to write: a to-do list from the coverage result, structure only.

Three kinds, most actionable first: covered paths that fail in production
(the eval passes but does not try the inputs that fail), uncovered paths, and
thinly covered paths. Each item is a tool sequence with example runs to read
for realistic inputs. No trace text is included.
"""

from typing import Literal

from pydantic import BaseModel

from antumbra.coverage import CoverageResult, CoveredFamily
from antumbra.report.markdown import escape

CaseKind = Literal["failing", "uncovered", "thin"]


class SuggestedCase(BaseModel):
    kind: CaseKind = "uncovered"
    family_id: str
    tools: list[str]
    share: float
    prod_runs: int
    runs_with_errors: int = 0
    failing_tools: list[str] = []
    needs_fault_injection: bool = False
    eval_runs: int = 0
    labelled_runs: int = 0
    failed_runs: int = 0
    failing_eval_runs: int = 0
    risky: bool = False
    example_run_ids: list[str]
    example_urls: list[str]


def _failure_driven(runs_with_errors: int, runs: int) -> bool:
    """Most runs in the family had a failed step: an input alone will rarely reproduce it."""
    return runs_with_errors * 2 > runs


def _covered_case(kind: CaseKind, family: CoveredFamily) -> SuggestedCase:
    return SuggestedCase(
        kind=kind,
        family_id=family.family_id,
        tools=family.tools,
        share=family.share,
        prod_runs=family.prod_runs,
        eval_runs=family.eval_runs,
        labelled_runs=family.labelled_runs,
        failed_runs=family.failed_runs,
        example_run_ids=family.example_run_ids,
        example_urls=family.example_urls,
    )


def suggested_cases(result: CoverageResult) -> list[SuggestedCase]:
    failing = [_covered_case("failing", f) for f in result.covered_failing]
    flagged = {f.family_id for f in result.covered_failing}
    uncovered = [
        SuggestedCase(
            family_id=gap.family_id,
            tools=gap.tools,
            share=gap.share,
            prod_runs=gap.prod_runs,
            runs_with_errors=gap.runs_with_errors,
            failing_tools=gap.failing_tools,
            needs_fault_injection=_failure_driven(gap.runs_with_errors, gap.prod_runs),
            labelled_runs=gap.labelled_runs,
            failed_runs=gap.failed_runs,
            failing_eval_runs=gap.failing_eval_runs,
            risky=gap.risky,
            example_run_ids=gap.example_run_ids,
            example_urls=gap.example_urls,
        )
        for gap in result.gaps
    ]
    uncovered.sort(key=lambda c: not c.risky)  # risky first; stable, so largest first within
    thin = [_covered_case("thin", f) for f in result.thin if f.family_id not in flagged]
    return failing + uncovered + thin


def _tools(case: SuggestedCase) -> str:
    return " → ".join(escape(t) for t in case.tools) or "(no tools)"


def _examples(case: SuggestedCase, label: str) -> str:
    if case.example_urls:
        links = ", ".join(
            f"[{escape(r)}](<{u}>)"
            for r, u in zip(case.example_run_ids, case.example_urls, strict=False)
        )
    else:
        links = ", ".join(escape(r) for r in case.example_run_ids)
    return f"  - {label}: {links}"


def _evals(n: int) -> str:
    return f"{n:,} eval run{'s' if n != 1 else ''}"


def render_suggestions(result: CoverageResult) -> str:
    cases = suggested_cases(result)
    if not cases:
        return "Every production path family already has an eval case."
    lines: list[str] = []
    failing = [c for c in cases if c.kind == "failing"]
    uncovered = [c for c in cases if c.kind == "uncovered"]
    thin = [c for c in cases if c.kind == "thin"]
    if failing:
        lines += [
            "## Evals that pass where production fails",
            "",
            "Your evals take these paths, but production runs on them fail more often than "
            "average. The eval cases probably do not try the inputs that fail: write new ones "
            "from the failed runs.",
            "",
        ]
        for case in failing:
            rate = case.failed_runs / case.labelled_runs if case.labelled_runs else 0.0
            lines += [
                f"- [ ] **{_tools(case)}**: {case.failed_runs:,} of {case.labelled_runs:,} "
                f"labelled production runs failed ({rate:.0%}); covered by "
                f"{_evals(case.eval_runs)}.",
                _examples(case, "Failed runs"),
                f"  - Family id: {case.family_id}",
            ]
        lines.append("")
    if uncovered:
        lines += [
            "## Eval cases to write",
            "",
            "Production behaviours with no eval case, "
            + ("those calling a risky tool first, then " if result.risky else "")
            + "largest first. For each, write an eval input that makes the agent take this "
            "tool sequence; the example runs show realistic inputs. Uncovered means unchecked, "
            "not broken.",
            "",
        ]
        for case in uncovered:
            failed = (
                f", {case.failed_runs:,} of {case.labelled_runs:,} labelled runs failed"
                if case.labelled_runs
                else ""
            )
            lines.append(
                f"- [ ] **{case.share:.0%} of production runs** ({case.prod_runs:,} runs, "
                f"{case.runs_with_errors:,} with an error span{failed}): {_tools(case)}"
            )
            if case.risky:
                lines.append("  - Calls a risky tool: a mistake here costs more than its share.")
            if k := case.failing_eval_runs:
                lines.append(
                    f"  - An eval already takes this path and fails ({k:,} "
                    f"run{'s' if k != 1 else ''}): fix the agent or that eval before writing "
                    "another case."
                )
            if case.needs_fault_injection:
                tools = ", ".join(escape(t) for t in case.failing_tools) or "a step"
                target = "that tool" if len(case.failing_tools) <= 1 else "those tools"
                lines.append(
                    f"  - Failure-driven: {case.runs_with_errors:,} of {case.prod_runs:,} runs "
                    f"had an error in {tools}. An input alone rarely reproduces this; make "
                    f"{target} fail in the eval harness (fault injection)."
                )
            lines += [_examples(case, "Example runs"), f"  - Family id: {case.family_id}"]
        lines.append("")
    if thin:
        lines += [
            "## Paths to test more thoroughly",
            "",
            f"Covered, but by fewer than {_evals(result.min_cases)} while carrying "
            f"{result.thin_share:.0%}+ of traffic. One case rarely tries the input that breaks "
            "a path: add cases that vary the inputs, such as records in different states.",
            "",
        ]
        for case in thin:
            lines += [
                f"- [ ] **{case.share:.0%} of production runs** ({case.prod_runs:,} runs), "
                f"{_evals(case.eval_runs)}: {_tools(case)}",
                _examples(case, "Example runs"),
                f"  - Family id: {case.family_id}",
            ]
        lines.append("")
    return "\n".join(lines).rstrip()
