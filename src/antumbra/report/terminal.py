"""Terminal summary (spec §5)."""

from antumbra.coverage import CoverageResult, Gap

TERMINAL_EXAMPLES = 2
MAX_EVAL_ONLY = 3
INDENT = " " * 10


def render_summary(result: CoverageResult) -> str:
    lines = [
        f"Production runs: {result.prod_runs:,}    Eval runs: {result.eval_runs:,}",
        f"Path families found: {result.families:,} ({result.covered_families:,} covered by evals)",
        _coverage_line(result),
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
    if gap.example_urls:
        return [f"{INDENT}{facts} Examples:"] + [
            f"{INDENT}  {url}" for url in gap.example_urls[:TERMINAL_EXAMPLES]
        ]
    examples = ", ".join(gap.example_run_ids[:TERMINAL_EXAMPLES])
    return [f"{INDENT}{facts} Examples: {examples}"]


def _coverage_line(result: CoverageResult) -> str:
    """Whole percents, or one decimal when whole percents would show a zero-width interval."""
    low, high = result.ci_low * 100, result.ci_high * 100
    d = 1 if round(low) == round(high) else 0
    return (
        f"Trajectory coverage: {result.coverage * 100:.{d}f}% "
        f"({result.ci_level:.0%} CI {low:.{d}f} to {high:.{d}f}%)"
    )
