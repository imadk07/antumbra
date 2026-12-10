"""Terminal summary (spec §5)."""

from antumbra.coverage import STABLE, CoverageResult, CoveredFamily, Gap

TERMINAL_EXAMPLES = 2
MAX_EVAL_ONLY = 3
MAX_ATTENTION = 5
MAX_FLAKY = 5
INDENT = " " * 10


def render_summary(result: CoverageResult) -> str:
    lines = [
        f"Production runs: {result.prod_runs:,}    Eval runs: {result.eval_runs:,}",
        f"Path families found: {result.families:,} ({result.covered_families:,} covered by evals)",
        _coverage_line(result),
        *_tail_lines(result),
    ]
    if result.gaps:
        lines.append("Biggest gaps (share of production traffic, 0 eval cases):")
        for i, gap in enumerate(result.gaps, start=1):
            lines.append(f"  {i}. {gap.share:>3.0%}  {gap.path}")
            lines.extend(_gap_details(gap))
    else:
        lines.append("No uncovered path families.")
    lines.extend(_attention_lines(result))
    if result.eval_only:
        lines.append(f"Eval-only families (no production runs): {len(result.eval_only):,}")
        lines.extend(f"  {f.path}" for f in result.eval_only[:MAX_EVAL_ONLY])
    lines.append(f"Method: {result.method} (baseline). Uncovered means unchecked, not broken.")
    return "\n".join(lines)


def _gap_details(gap: Gap) -> list[str]:
    facts = "Calls a risky tool. " if gap.risky else ""
    facts += f"{gap.prod_runs:,} runs, {gap.runs_with_errors:,} with an error span."
    if gap.labelled_runs:
        facts += f" {gap.failed_runs:,} of {gap.labelled_runs:,} labelled runs failed."
    if k := gap.failing_eval_runs:
        facts += f" Taken by {k:,} failing eval run{'s' if k != 1 else ''}."
    if gap.stability is not None and gap.stability < STABLE:
        facts += f" Place in this list uncertain: kept in {gap.stability:.0%} of resamples."
    if gap.example_urls:
        return [f"{INDENT}{facts} Examples:"] + [
            f"{INDENT}  {url}" for url in gap.example_urls[:TERMINAL_EXAMPLES]
        ]
    examples = ", ".join(gap.example_run_ids[:TERMINAL_EXAMPLES])
    return [f"{INDENT}{facts} Examples: {examples}"]


def _coverage_line(result: CoverageResult) -> str:
    if not result.measured:
        return "Trajectory coverage: not measured (no tool calls recognised in production)"
    return "Trajectory coverage: " + _with_interval(
        result.coverage, result.ci_low, result.ci_high, result.ci_level
    )


def _tail_lines(result: CoverageResult) -> list[str]:
    """Coverage of the common families, and the estimated share of unseen behaviour."""
    lines: list[str] = []
    if not result.measured:
        return lines
    if (c := result.common) is not None:
        covered = _with_interval(c.coverage, c.ci_low, c.ci_high, result.ci_level)
        lines.append(
            f"Common paths coverage: {covered}, {c.runs:,} runs in {c.families:,} "
            f"families with 2+ runs and {c.min_share:.0%}+ of traffic"
        )
    if (r := result.risky) is not None:
        covered = _with_interval(r.coverage, r.ci_low, r.ci_high, result.ci_level)
        lines.append(
            f"Risky paths coverage: {covered}, {r.runs:,} runs ({r.share:.0%} of traffic) "
            f"calling {', '.join(r.globs)}; {r.uncovered_families:,} of {r.families:,} "
            "families uncovered"
        )
    if (rp := result.repeats) is not None:
        lines.append(
            f"Repeated evals: one run of the suite covers an expected {rp.expected_coverage:.0%} "
            f"of production ({rp.repeated_cases:,} of {rp.cases:,} cases run more than once, "
            f"{rp.eval_runs:,} eval runs)"
        )
        lines += [
            f"  Reached only by chance: {f.path}, {f.share:.0%} of traffic, covered by one suite "
            f"run {f.probability:.0%} of the time"
            for f in rp.flaky[:MAX_FLAKY]
        ]
    if result.unseen_estimate is not None:
        lines.append(
            f"Not yet seen: an estimated {result.unseen_estimate:.0%} of production runs follow "
            "paths this sample has not shown (Good-Turing)"
        )
    if result.labelled_runs:
        lines.append(
            f"Production outcomes: {result.failed_runs:,} of {result.labelled_runs:,} labelled "
            f"runs failed ({result.failed_runs / result.labelled_runs:.0%})"
        )
    if k := result.failed_eval_runs:
        lines.append(
            f"Eval outcomes: {k:,} of {result.eval_runs:,} eval runs failed and do not count "
            "as coverage"
        )
    if (r := result.settings_range) is not None and (mover := r.biggest(result.coverage)):
        lines.append(
            f"Across path settings: {r.low:.0%} to {r.high:.0%} "
            f"({mover.setting} moves it most, to {mover.coverage:.0%})"
        )
    return lines


def _with_interval(value: float, ci_low: float, ci_high: float, level: float) -> str:
    """Whole percents, or one decimal when whole percents would show a zero-width interval."""
    low, high = ci_low * 100, ci_high * 100
    d = 1 if round(low) == round(high) else 0
    return f"{value * 100:.{d}f}% ({level:.0%} CI {low:.{d}f} to {high:.{d}f}%)"


def _examples(item: CoveredFamily) -> str:
    if item.example_urls:
        return " ".join(item.example_urls[:TERMINAL_EXAMPLES])
    return ", ".join(item.example_run_ids[:TERMINAL_EXAMPLES])


def _cases(n: int) -> str:
    return f"{n:,} eval run{'s' if n != 1 else ''}"


def _attention_lines(result: CoverageResult) -> list[str]:
    """Covered families that still need work: failing in production, or thinly covered."""
    lines: list[str] = []
    if result.covered_failing:
        rate = result.failed_runs / result.labelled_runs if result.labelled_runs else 0.0
        lines.append(f"Covered but failing in production (above the {rate:.0%} average):")
        for i, f in enumerate(result.covered_failing[:MAX_ATTENTION], start=1):
            low, high = f.failure_ci_low or 0.0, f.failure_ci_high or 0.0
            lines += [
                f"  {i}. {f.share:>3.0%}  {f.path}",
                f"{INDENT}{f.failed_runs:,} of {f.labelled_runs:,} labelled runs failed "
                f"({f.failure_rate or 0.0:.0%}, 95% CI {low * 100:.0f} to {high:.0%}); "
                f"{_cases(f.eval_runs)}. Failed runs: {_examples(f)}",
            ]
        lines.extend(_more(result.covered_failing))
    if result.thin:
        lines.append(
            f"Thinly covered ({result.thin_share:.0%}+ of traffic, fewer than "
            f"{_cases(result.min_cases)}):"
        )
        for i, f in enumerate(result.thin[:MAX_ATTENTION], start=1):
            lines += [
                f"  {i}. {f.share:>3.0%}  {f.path}",
                f"{INDENT}{f.prod_runs:,} runs, {_cases(f.eval_runs)}.",
            ]
        lines.extend(_more(result.thin))
    return lines


def _more(items: list[CoveredFamily]) -> list[str]:
    extra = len(items) - MAX_ATTENTION
    return [f"  ... and {extra:,} more (see --format json)"] if extra > 0 else []
