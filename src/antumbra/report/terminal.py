"""Terminal summary (spec §5)."""

from antumbra.coverage import STABLE, CoverageResult, Gap

TERMINAL_EXAMPLES = 2
MAX_EVAL_ONLY = 3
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
    if result.eval_only:
        lines.append(f"Eval-only families (no production runs): {len(result.eval_only):,}")
        lines.extend(f"  {f.path}" for f in result.eval_only[:MAX_EVAL_ONLY])
    lines.append(f"Method: {result.method} (baseline). Uncovered means unchecked, not broken.")
    return "\n".join(lines)


def _gap_details(gap: Gap) -> list[str]:
    facts = f"{gap.prod_runs:,} runs, {gap.runs_with_errors:,} with an error span."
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
    if result.unseen_estimate is not None:
        lines.append(
            f"Not yet seen: an estimated {result.unseen_estimate:.0%} of production runs follow "
            "paths this sample has not shown (Good-Turing)"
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
