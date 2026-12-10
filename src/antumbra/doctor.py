"""Diagnose traces before trusting a coverage number: what was recognised, and which settings fit.

Every recommendation comes with the measurement behind it, so a user can see
why a setting is suggested instead of tuning path options blind.
"""

import re
import statistics
from collections import Counter, defaultdict
from collections.abc import Sequence

from pydantic import BaseModel

from antumbra.coverage import (
    DEFAULT_MIN_SHARE,
    SUPPORTED_CONVENTIONS,
    SettingsRange,
    compute_coverage,
)
from antumbra.families import edit_distance
from antumbra.model import Run, Step
from antumbra.paths import AbstractPath, ToolNames, build_path

RETRY_SHARE = 0.10  # runs retrying a failed tool, above which --outcomes is recommended
REPEAT_SHARE = 0.20  # runs repeating a working tool, above which --collapse-repeats is
ONE_OFF_SHARE = 0.30  # runs on one-off paths, above which --max-edits 1 is
NEAR_SHARE = 0.05  # runs on rare paths one step from a common one, above which --max-edits 1 is
OPEN_ENDED_SHARE = 0.50  # one-off runs even with --max-edits 1: paths do not repeat
_VERSION_SUFFIX = re.compile(r"(?i)[_\-.]?v?\d+$")


class Recommendation(BaseModel):
    option: str
    reason: str


class Diagnosis(BaseModel):
    prod_runs: int
    eval_runs: int
    spans_by_kind: dict[str, int]
    prod_runs_without_tools: int
    prod_tools: list[str]
    tools_no_eval_calls: list[str]
    median_path_length: float
    max_path_length: int
    runs_with_error: int
    runs_retrying_after_error: int
    runs_repeating_a_tool: int
    families: int
    one_off_runs: int
    near_common_runs: int = 0
    coverage: float
    settings_range: SettingsRange | None
    recommendations: list[Recommendation]
    notes: list[str] = []


def _tool_steps(run: Run, names: ToolNames) -> list[tuple[str, Step]]:
    steps: list[tuple[str, Step]] = []
    for step in run.steps:
        if step.kind in ("tool", "retriever") and (name := names.apply(step.name)) is not None:
            steps.append((name, step))
    return steps


def _repeats(run: Run, names: ToolNames) -> tuple[bool, bool]:
    """(retries a tool right after it failed, calls a working tool twice in a row)."""
    steps = _tool_steps(run, names)
    retry = repeat = False
    for (name, step), (next_name, _) in zip(steps, steps[1:], strict=False):
        if name == next_name:
            retry = retry or step.status == "error"
            repeat = repeat or step.status == "ok"
    return retry, repeat


def _near_common(paths: Sequence[AbstractPath]) -> int:
    """Runs on a rare path one inserted or dropped step from a common path.

    Common means 2+ runs and DEFAULT_MIN_SHARE of traffic, as in the report. Such
    runs are usually a common behaviour with one extra or missing call, which
    exact families count as separate, uncovered behaviour.
    """
    counts = Counter(paths)
    floor = max(2, DEFAULT_MIN_SHARE * len(paths))
    common = [p for p, k in counts.items() if k >= floor]
    return sum(
        k
        for p, k in counts.items()
        if k < floor and any(abs(len(p) - len(c)) == 1 and edit_distance(p, c) == 1 for c in common)
    )


def _rename_rule(name: str, base: str) -> str:
    """A shell-quoted --rename-tool rule whose glob matches only ``name``."""
    rule = re.sub(r"([*?\[])", r"[\1]", name) + "=" + base
    return "--rename-tool '" + rule.replace("'", "'\\''") + "'"


def _version_variants(tools: Sequence[str]) -> dict[str, list[str]]:
    """Tool names that differ only by a version suffix, e.g. search_v1 and search_v2."""
    by_base: defaultdict[str, list[str]] = defaultdict(list)
    for tool in tools:
        base = _VERSION_SUFFIX.sub("", tool)
        if base:
            by_base[base].append(tool)
    return {base: sorted(names) for base, names in by_base.items() if len(names) > 1}


def diagnose(
    prod: Sequence[Run], evals: Sequence[Run], tool_names: ToolNames | None = None
) -> Diagnosis:
    """What the traces contain, how they behave, and the path settings that suit them."""
    if not prod:
        raise ValueError("no production runs")
    names = tool_names or ToolNames()
    n = len(prod)
    kinds = Counter(step.kind for run in prod for step in run.steps)
    paths = [build_path(run, names) for run in prod]
    tools = Counter(tool for path in paths for tool in path)
    eval_tools = {tool for run in evals for tool in build_path(run, names)}
    flags = [_repeats(run, names) for run in prod]
    retrying = sum(retry for retry, _ in flags)
    repeating = sum(repeat for _, repeat in flags)
    result = compute_coverage(prod, evals, tool_names=names)
    one_offs = round((result.unseen_estimate or 0.0) * n)
    near = _near_common(paths)

    recs: list[Recommendation] = []
    if not tools:
        recs.append(
            Recommendation(
                option="(instrumentation)",
                reason=f"No tool call was recognised. antumbra reads {SUPPORTED_CONVENTIONS}; "
                "check that your tool spans carry one of these attributes.",
            )
        )
    if retrying >= RETRY_SHARE * n and retrying:
        recs.append(
            Recommendation(
                option="--outcomes",
                reason=f"{retrying / n:.0%} of runs retry a tool right after it failed. Without "
                "--outcomes those retries share a family with runs where the tool worked twice.",
            )
        )
    if repeating >= REPEAT_SHARE * n and repeating:
        pair = " (with --outcomes, so failed calls stay separate)" if retrying else ""
        recs.append(
            Recommendation(
                option="--collapse-repeats",
                reason=f"{repeating / n:.0%} of runs call a working tool twice in a row, such as "
                f"paging through results. --collapse-repeats{pair} counts that as one step.",
            )
        )
    if near >= NEAR_SHARE * n and near:
        recs.append(
            Recommendation(
                option="--max-edits 1",
                reason=f"{near / n:.0%} of runs are on a rare path one extra or missing step from "
                "a common path. Without --max-edits 1 each counts as separate, usually uncovered "
                "behaviour.",
            )
        )
    elif one_offs >= ONE_OFF_SHARE * n and one_offs:
        recs.append(
            Recommendation(
                option="--max-edits 1",
                reason=f"{one_offs / n:.0%} of runs are on a path no other run took. "
                "--max-edits 1 merges paths one step apart; or gate on common paths with "
                "--min-common-coverage.",
            )
        )
    for base, variants in sorted(_version_variants(sorted(tools)).items()):
        rules = " ".join(_rename_rule(v, base) for v in variants)
        recs.append(
            Recommendation(
                option=rules,
                reason=f"{', '.join(variants)} look like versions of one tool; without renaming, "
                "a version change splits every family that uses it.",
            )
        )

    notes: list[str] = []
    if one_offs >= OPEN_ENDED_SHARE * n and one_offs:
        merged = compute_coverage(prod, evals, tool_names=names, max_edits=1, settings_range=False)
        still = round((merged.unseen_estimate or 0.0) * n)
        if still >= OPEN_ENDED_SHARE * n:
            notes.append(
                f"{still / n:.0%} of runs are on a path no other run took, even with --max-edits "
                "1. Paths this varied look like an open-ended agent; antumbra suits workflow "
                "agents whose runs repeat, so read coverage here as a rough inventory only."
            )
    mover = result.settings_range.biggest(result.coverage) if result.settings_range else None
    if (
        mover is not None
        and mover.setting in ("--collapse-repeats", "--max-edits 1")
        and mover.setting not in {rec.option for rec in recs}
    ):
        both = compute_coverage(
            prod,
            evals,
            tool_names=names,
            outcomes=True,
            collapse_repeats=mover.setting == "--collapse-repeats",
            max_edits=1 if mover.setting == "--max-edits 1" else 0,
            settings_range=False,
        )
        notes.append(
            f"{mover.setting} raises coverage to {mover.coverage:.0%} by merging paths, but it "
            "also merges a failed call with its retry. With --outcomes as well, which keeps "
            f"failed calls apart, it gives {both.coverage:.0%}."
        )

    lengths = [len(p) for p in paths]
    return Diagnosis(
        prod_runs=n,
        eval_runs=len(evals),
        spans_by_kind=dict(sorted(kinds.items())),
        prod_runs_without_tools=sum(1 for p in paths if not p),
        prod_tools=[t for t, _ in sorted(tools.items(), key=lambda i: (-i[1], i[0]))],
        tools_no_eval_calls=sorted(set(tools) - eval_tools),
        median_path_length=statistics.median(lengths),
        max_path_length=max(lengths),
        runs_with_error=sum(1 for r in prod if any(s.status == "error" for s in r.steps)),
        runs_retrying_after_error=retrying,
        runs_repeating_a_tool=repeating,
        families=result.families,
        one_off_runs=one_offs,
        near_common_runs=near,
        coverage=result.coverage,
        settings_range=result.settings_range,
        recommendations=recs,
        notes=notes,
    )


def render_diagnosis(d: Diagnosis) -> str:
    """Plain-text report. Tool names come from traces and are printed as names only."""
    n = d.prod_runs

    def share(count: int) -> str:
        return f"{count:,} ({count / n:.0%})"

    spans = ", ".join(f"{count:,} {kind}" for kind, count in d.spans_by_kind.items())
    lines = [
        f"Production runs: {n:,}    Eval runs: {d.eval_runs:,}",
        f"Spans read (production): {spans or 'none'}"
        + (
            " ('other' spans are not tool calls and are ignored)"
            if "other" in d.spans_by_kind
            else ""
        ),
        f"Runs with no tool call: {share(d.prod_runs_without_tools)}",
        f"Tools in production: {len(d.prod_tools):,}"
        + (
            f" ({', '.join(d.prod_tools[:8])}{', ...' if len(d.prod_tools) > 8 else ''})"
            if d.prod_tools
            else ""
        ),
    ]
    if d.tools_no_eval_calls:
        lines.append(f"Tools no eval calls: {', '.join(d.tools_no_eval_calls)}")
    lines += [
        f"Path length: median {d.median_path_length:g}, longest {d.max_path_length:,}",
        f"Runs with an error span: {share(d.runs_with_error)}",
        f"Runs retrying a tool that just failed: {share(d.runs_retrying_after_error)}",
        f"Runs repeating a tool that worked: {share(d.runs_repeating_a_tool)}",
        f"Path families: {d.families:,}; runs on a one-off path: {share(d.one_off_runs)}",
        f"Runs on a rare path one step from a common path: {share(d.near_common_runs)}",
        f"Coverage with the default settings: {d.coverage:.0%}",
    ]
    if (r := d.settings_range) is not None:
        lines.append(f"Coverage across path settings: {r.low:.0%} to {r.high:.0%}")
        lines += [f"  {v.setting}: {v.coverage:.0%}" for v in r.variants]
    lines.append("")
    if d.recommendations:
        lines.append("Recommended:")
        for rec in d.recommendations:
            lines += [f"  {rec.option}", f"      {rec.reason}"]
    else:
        lines.append("The default settings suit these traces.")
    lines += [f"Note: {note}" for note in d.notes]
    return "\n".join(lines)
