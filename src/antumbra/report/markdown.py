"""Markdown report, for pull request comments and CI job summaries.

Every name from a trace is escaped, so a span or tool name cannot add a link,
an image, HTML or a table cell to the rendered page.
"""

import re

from antumbra.check import CheckOutcome
from antumbra.coverage import STABLE, CoverageResult, CoveredFamily, Gap

_PUNCTUATION = re.compile(r"([!-/:-@\[-`{-~])")
MAX_EVAL_ONLY = 10
MAX_FLAKY = 10
MD_EXAMPLES = 3


def escape(text: str) -> str:
    """Backslash-escape every ASCII punctuation character, so it renders as itself."""
    return _PUNCTUATION.sub(r"\\\1", text)


def render_markdown(result: CoverageResult) -> str:
    lines = [
        "## Antumbra trajectory coverage",
        "",
        _headline(result),
        "",
        *_tail_lines(result),
        "| Production runs | Eval runs | Path families | Covered families |",
        "| ---: | ---: | ---: | ---: |",
        f"| {result.prod_runs:,} | {result.eval_runs:,} | {result.families:,} "
        f"| {result.covered_families:,} |",
        "",
    ]
    if result.gaps:
        lines += [
            "### Biggest gaps",
            "",
            "| # | Share | Path | Runs | With an error span | Stable | Examples |",
            "| ---: | ---: | --- | ---: | ---: | ---: | --- |",
        ]
        lines += [_gap_row(i, gap) for i, gap in enumerate(result.gaps, start=1)]
        lines.append("")
    else:
        lines += ["No uncovered path families.", ""]
    lines += _attention_sections(result)
    if result.eval_only:
        lines += [f"**Eval-only families** (no production runs): {len(result.eval_only):,}", ""]
        lines += [f"- {escape(f.path)}" for f in result.eval_only[:MAX_EVAL_ONLY]]
        lines.append("")
    if result.warnings:
        lines += [f"> **Warning:** {escape(w)}" for w in result.warnings]
        lines.append("")
    lines.append(
        f"<sub>Method: {escape(result.method)} (baseline). "
        "Uncovered means unchecked, not broken.</sub>"
    )
    return "\n".join(lines)


def _headline(result: CoverageResult) -> str:
    if not result.measured:
        return "**Coverage not measured:** no tool calls were recognised in production traces."
    return (
        f"**{result.coverage:.0%}** of production runs fall in path families the evals cover "
        f"({result.ci_level:.0%} CI {result.ci_low:.0%} to {result.ci_high:.0%})."
    )


def _tail_lines(result: CoverageResult) -> list[str]:
    lines: list[str] = []
    if not result.measured:
        return lines
    if (c := result.common) is not None:
        lines.append(
            f"- Common paths ({c.runs:,} runs in {c.families:,} families with 2+ runs and "
            f"{c.min_share:.0%}+ of traffic): **{c.coverage:.0%}** covered "
            f"({result.ci_level:.0%} CI {c.ci_low:.0%} to {c.ci_high:.0%})."
        )
    if (r := result.risky) is not None:
        lines.append(
            f"- Risky paths ({r.runs:,} runs, {r.share:.0%} of traffic, calling "
            f"{', '.join(escape(g) for g in r.globs)}): **{r.coverage:.0%}** covered "
            f"({result.ci_level:.0%} CI {r.ci_low:.0%} to {r.ci_high:.0%}); "
            f"{r.uncovered_families:,} of {r.families:,} families uncovered."
        )
    if (rp := result.repeats) is not None:
        lines.append(
            f"- Repeated evals: one run of the suite covers an expected "
            f"**{rp.expected_coverage:.0%}** of production ({rp.repeated_cases:,} of "
            f"{rp.cases:,} cases run more than once)."
        )
        lines += [
            f"  - Reached only by chance: {escape(f.path)} ({f.share:.0%} of traffic), covered "
            f"by one suite run {f.probability:.0%} of the time."
            for f in rp.flaky[:MAX_FLAKY]
        ]
    if result.unseen_estimate is not None:
        lines.append(
            f"- Not yet seen: an estimated {result.unseen_estimate:.0%} of production runs "
            "follow paths this sample has not shown (Good-Turing)."
        )
    if result.labelled_runs:
        lines.append(
            f"- Production outcomes: {result.failed_runs:,} of {result.labelled_runs:,} "
            f"labelled runs failed ({result.failed_runs / result.labelled_runs:.0%})."
        )
    if k := result.failed_eval_runs:
        lines.append(
            f"- Eval outcomes: {k:,} of {result.eval_runs:,} eval runs failed and do not count "
            "as coverage."
        )
    if (r := result.settings_range) is not None and (mover := r.biggest(result.coverage)):
        lines.append(
            f"- Across path settings: {r.low:.0%} to {r.high:.0%} "
            f"({escape(mover.setting)} moves it most, to {mover.coverage:.0%})."
        )
    return [*lines, ""] if lines else []


def render_check_markdown(outcome: CheckOutcome) -> str:
    report = render_markdown(outcome.result)
    if outcome.passed:
        return report + "\n\n**Coverage check passed.**"
    failures = "\n".join(f"- {escape(f)}" for f in outcome.failures)
    return report + f"\n\n**Coverage check failed:**\n\n{failures}"


def _stability(gap: Gap) -> str:
    """Share of resamples that keep the gap in the list; flagged when below ``STABLE``."""
    if gap.stability is None:
        return ""
    return f"{gap.stability:.0%}" + ("" if gap.stability >= STABLE else " (uncertain)")


def _failing_evals(gap: Gap) -> str:
    k = gap.failing_eval_runs
    risky = " (risky tool)" if gap.risky else ""
    return risky + (f" (taken by {k:,} failing eval run{'s' if k != 1 else ''})" if k else "")


def _gap_row(i: int, gap: Gap) -> str:
    ids = gap.example_run_ids[:MD_EXAMPLES]
    if gap.example_urls:
        examples = ", ".join(
            f"[{escape(r)}](<{url}>)" for r, url in zip(ids, gap.example_urls, strict=False)
        )
    else:
        examples = ", ".join(escape(r) for r in ids)
    return (
        f"| {i} | {gap.share:.0%} | {escape(gap.path)}{_failing_evals(gap)} | {gap.prod_runs:,} "
        f"| {gap.runs_with_errors:,} | {_stability(gap)} | {examples} |"
    )


def _links(item: CoveredFamily) -> str:
    ids = item.example_run_ids[:MD_EXAMPLES]
    if item.example_urls:
        return ", ".join(
            f"[{escape(r)}](<{url}>)" for r, url in zip(ids, item.example_urls, strict=False)
        )
    return ", ".join(escape(r) for r in ids)


def _attention_sections(result: CoverageResult) -> list[str]:
    lines: list[str] = []
    if result.covered_failing:
        lines += [
            "### Covered but failing in production",
            "",
            "Families an eval covers whose production failure rate is above average, even at "
            "the low end of its 95% CI. The evals take this path but may not try the inputs "
            "that fail.",
            "",
            "| # | Share | Path | Failed / labelled | Failure rate (95% CI) | Eval runs "
            "| Failed runs |",
            "| ---: | ---: | --- | ---: | --- | ---: | --- |",
        ]
        for i, f in enumerate(result.covered_failing, start=1):
            low, high = f.failure_ci_low or 0.0, f.failure_ci_high or 0.0
            lines.append(
                f"| {i} | {f.share:.0%} | {escape(f.path)} | {f.failed_runs:,} / "
                f"{f.labelled_runs:,} | {f.failure_rate or 0.0:.0%} ({low:.0%} to {high:.0%}) "
                f"| {f.eval_runs:,} | {_links(f)} |"
            )
        lines.append("")
    if result.thin:
        lines += [
            "### Thinly covered",
            "",
            f"Covered families with {result.thin_share:.0%}+ of traffic and fewer than "
            f"{result.min_cases:,} eval runs.",
            "",
            "| # | Share | Path | Runs | Eval runs | Examples |",
            "| ---: | ---: | --- | ---: | ---: | --- |",
        ]
        lines += [
            f"| {i} | {f.share:.0%} | {escape(f.path)} | {f.prod_runs:,} | {f.eval_runs:,} "
            f"| {_links(f)} |"
            for i, f in enumerate(result.thin, start=1)
        ]
        lines.append("")
    return lines
