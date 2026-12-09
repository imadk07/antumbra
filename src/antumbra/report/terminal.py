"""Terminal summary (spec §5)."""

from antumbra.coverage import CoverageResult


def render_summary(result: CoverageResult) -> str:
    lines = [
        f"Production runs: {result.prod_runs:,}    Eval runs: {result.eval_runs:,}",
        f"Path families found: {result.families:,}",
        _coverage_line(result),
    ]
    if result.gaps:
        lines.append("Biggest gaps (share of production traffic, 0 eval cases):")
        lines.extend(
            f"  {i}. {gap.share:>3.0%}  {gap.path}" for i, gap in enumerate(result.gaps, start=1)
        )
    else:
        lines.append("No uncovered path families.")
    lines.append(f"Method: {result.method} (baseline). Uncovered means unchecked, not broken.")
    return "\n".join(lines)


def _coverage_line(result: CoverageResult) -> str:
    """Whole percents, or one decimal when whole percents would show a zero-width interval."""
    low, high = result.ci_low * 100, result.ci_high * 100
    d = 1 if round(low) == round(high) else 0
    return (
        f"Trajectory coverage: {result.coverage * 100:.{d}f}% "
        f"({result.ci_level:.0%} CI {low:.{d}f} to {high:.{d}f}%)"
    )
