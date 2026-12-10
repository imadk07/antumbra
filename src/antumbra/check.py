"""CI gate: pass or fail a coverage result against a threshold or an earlier result.

Coverage values are compared as point estimates. The confidence interval is in
the report, so a reviewer can judge whether a small change is noise.
"""

from pydantic import BaseModel

from antumbra.coverage import CoverageResult

# Shares are floats: 0.8 - 0.7 is 0.10000000000000009. Equal-at-the-limit passes.
_EPS = 1e-9


def check_settings(
    min_coverage: float | None,
    has_baseline: bool,
    max_new_gap: float | None,
    min_common_coverage: float | None = None,
    min_risky_coverage: float | None = None,
    has_risky_tools: bool = False,
) -> None:
    """ValueError for a combination of settings that cannot be checked."""
    if max_new_gap is not None and not has_baseline:
        raise ValueError("--max-new-gap needs --baseline")
    if min_risky_coverage is not None and not has_risky_tools:
        raise ValueError("--min-risky-coverage needs --risky-tool")
    thresholds = (min_coverage, min_common_coverage, min_risky_coverage)
    if all(t is None for t in thresholds) and not has_baseline:
        raise ValueError(
            "give --min-coverage, --min-common-coverage, --min-risky-coverage or --baseline"
        )


class CheckOutcome(BaseModel):
    passed: bool
    failures: list[str]
    result: CoverageResult


def run_check(
    result: CoverageResult,
    *,
    min_coverage: float | None = None,
    baseline: CoverageResult | None = None,
    max_drop: float = 0.02,
    max_new_gap: float | None = None,
    min_common_coverage: float | None = None,
    min_risky_coverage: float | None = None,
) -> CheckOutcome:
    """Check ``result``. ``result.gaps`` must hold every gap, not only the top ones."""
    check_settings(
        min_coverage,
        baseline is not None,
        max_new_gap,
        min_common_coverage,
        min_risky_coverage,
        # A result made with risky tools that no run calls has no ``risky``; it fails below.
        min_risky_coverage is not None,
    )
    failures: list[str] = []
    if not result.measured:
        failures.append(
            "No production run has a recognised tool call, so coverage was not measured. "
            "Check the trace conventions (see the warning)."
        )
    if min_coverage is not None and result.coverage < min_coverage - _EPS:
        failures.append(f"Coverage {result.coverage:.1%} is below the minimum {min_coverage:.1%}.")
    if min_common_coverage is not None:
        common = result.common
        if common is None:
            failures.append(
                "No path family has 2+ runs and enough traffic, so common-path coverage "
                "cannot be checked; collect more production runs."
            )
        elif common.coverage < min_common_coverage - _EPS:
            failures.append(
                f"Common-path coverage {common.coverage:.1%} is below the minimum "
                f"{min_common_coverage:.1%}."
            )
    if min_risky_coverage is not None:
        risky = result.risky
        if risky is None:
            failures.append(
                "No production run calls a --risky-tool, so risky-path coverage cannot be "
                "checked; check the tool names."
            )
        elif risky.coverage < min_risky_coverage - _EPS:
            failures.append(
                f"Risky-path coverage {risky.coverage:.1%} is below the minimum "
                f"{min_risky_coverage:.1%} ({risky.uncovered_families:,} uncovered families "
                "call a risky tool)."
            )
    if baseline is not None:
        if baseline.method != result.method:
            raise ValueError(
                f"--baseline was made with {baseline.method}, this run uses {result.method}; "
                "use the same --ngram, --outcomes and --collapse-repeats"
            )
        if baseline.run_unit != result.run_unit:
            raise ValueError(
                f"--baseline counted one run per {baseline.run_unit}, this run counts one per "
                f"{result.run_unit}; use the same --group-by"
            )
        if baseline.tool_rules != result.tool_rules:
            raise ValueError(
                "--baseline was made with different --ignore-tool or --rename-tool rules; "
                "use the same ones, so families can be matched"
            )
        drop = baseline.coverage - result.coverage
        if drop > max_drop + _EPS:
            failures.append(
                f"Coverage fell from {baseline.coverage:.1%} to {result.coverage:.1%}, "
                f"more than the allowed {max_drop * 100:.1f} points."
            )
        if max_new_gap is not None:
            known = set(baseline.uncovered_family_ids)
            failures.extend(
                f"New uncovered family {gap.path} holds {gap.share:.1%} of production "
                f"traffic (limit {max_new_gap:.1%})."
                for gap in result.gaps
                if gap.family_id not in known and gap.share > max_new_gap + _EPS
            )
    return CheckOutcome(passed=not failures, failures=failures, result=result)
