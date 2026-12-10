"""Coverage calculator: traffic-weighted trajectory coverage with a confidence interval.

Coverage is the share of production runs whose path family has at least one
eval run. Every production run counts once, so the share is weighted by real
traffic. The eval suite is treated as fixed; the uncertainty is in how well the
production sample represents production behaviour.

That makes coverage a binomial proportion (covered runs out of N), so the
interval is the Wilson score interval. Unlike a percentile bootstrap it keeps
close to its nominal 95% when N is small or coverage is near 0% or 100%, and it
never collapses to zero width: 30 of 30 runs covered gives roughly 89% to 100%,
not 100% to 100%.
"""

import hashlib
import json
import math
import random
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from fnmatch import fnmatchcase

from pydantic import BaseModel

from antumbra.families import FamilyKey, edit_distance, method_name, ngram_key
from antumbra.model import Run
from antumbra.paths import ERROR_MARK, AbstractPath, ToolNames, build_path, format_path

MAX_EXAMPLES = 3
STABILITY_RESAMPLES = 200
STABLE = 0.8  # a gap in the top list in at least this share of resamples is stable
SETTINGS_RANGE_WARN = 0.15  # warn when other path settings move coverage more than this
DEFAULT_THIN_SHARE = 0.05  # covered families with this share of traffic or more...
DEFAULT_MIN_CASES = 3  # ...and fewer eval runs than this are thinly covered
DEFAULT_MIN_SHARE = 0.01
FLAKY_BELOW = 0.9  # a covered family one suite run reaches less often than this is flaky
SCHEMA_VERSION = 1
Z_95 = 1.959963984540054  # two-sided 95% normal quantile

SUPPORTED_CONVENTIONS = (
    "OpenInference (openinference.span.kind = TOOL or RETRIEVER), "
    "OpenTelemetry GenAI (gen_ai.operation.name = execute_tool) and "
    "Traceloop/OpenLLMetry (traceloop.span.kind = tool)"
)


class Gap(BaseModel):
    """A production path family with no matching eval run."""

    family_id: str
    path: str
    tools: list[str] = []
    prod_runs: int
    share: float
    runs_with_errors: int = 0
    failing_tools: list[str] = []
    labelled_runs: int = 0
    failed_runs: int = 0
    failing_eval_runs: int = 0
    risky: bool = False
    stability: float | None = None
    example_run_ids: list[str]
    example_urls: list[str] = []


class CoveredFamily(BaseModel):
    """A covered production family that needs more attention: thin, or failing in production."""

    family_id: str
    path: str
    tools: list[str] = []
    prod_runs: int
    share: float
    eval_runs: int
    labelled_runs: int = 0
    failed_runs: int = 0
    failure_rate: float | None = None
    failure_ci_low: float | None = None
    failure_ci_high: float | None = None
    example_run_ids: list[str] = []
    example_urls: list[str] = []


class EvalOnlyFamily(BaseModel):
    """An eval path family that no production run falls in."""

    family_id: str
    path: str
    eval_runs: int


class CommonCoverage(BaseModel):
    """Coverage of the families that carry real traffic: 2+ runs and at least ``min_share``."""

    min_share: float
    families: int
    runs: int
    coverage: float
    ci_low: float
    ci_high: float


class RiskyCoverage(BaseModel):
    """Coverage of the production runs that call a tool the user marked risky."""

    globs: list[str]
    families: int
    runs: int
    share: float
    coverage: float
    ci_low: float
    ci_high: float
    uncovered_families: int


class FlakyFamily(BaseModel):
    """A covered family that a single run of the eval suite reaches only some of the time."""

    family_id: str
    path: str
    prod_runs: int
    share: float
    probability: float
    cases: int


class RepeatCoverage(BaseModel):
    """Coverage when eval cases are run more than once: agents do not take the same path every time.

    ``expected_coverage`` is the coverage one run of the whole suite gives on
    average: each covered family counts with the probability that at least one
    case reaches it, from how often each case's runs did.
    """

    cases: int
    eval_runs: int
    repeated_cases: int
    expected_coverage: float
    flaky_below: float
    flaky: list[FlakyFamily]


class SettingVariant(BaseModel):
    """Coverage with one path setting changed from the one in use."""

    setting: str
    coverage: float


class SettingsRange(BaseModel):
    """How coverage moves when one path setting at a time is changed."""

    low: float
    high: float
    variants: list[SettingVariant]

    def biggest(self, coverage: float) -> SettingVariant | None:
        """The variant that moves coverage furthest from ``coverage``."""
        return max(self.variants, key=lambda v: abs(v.coverage - coverage), default=None)


class CoverageResult(BaseModel):
    schema_version: int = SCHEMA_VERSION
    prod_runs: int
    eval_runs: int
    families: int
    covered_families: int
    coverage: float
    ci_low: float
    ci_high: float
    ci_level: float = 0.95
    ci_method: str = "wilson"
    ngram_n: int
    method: str
    run_unit: str = "trace"
    measured: bool = True
    tool_rules: list[str] = []
    common: CommonCoverage | None = None
    risky: RiskyCoverage | None = None
    repeats: RepeatCoverage | None = None
    unseen_estimate: float | None = None
    settings_range: SettingsRange | None = None
    labelled_runs: int = 0
    failed_runs: int = 0
    failed_eval_runs: int = 0
    thin_share: float = DEFAULT_THIN_SHARE
    min_cases: int = DEFAULT_MIN_CASES
    thin: list[CoveredFamily] = []
    covered_failing: list[CoveredFamily] = []
    gaps: list[Gap]
    uncovered_family_ids: list[str] = []
    eval_only: list[EvalOnlyFamily] = []
    warnings: list[str] = []


def _repeat_coverage(
    evals: Sequence[Run],
    families: dict[FamilyKey, "_Family"],
    eval_families: dict[FamilyKey, "_Family"],
    ngram_n: int,
    n: int,
) -> RepeatCoverage | None:
    """Expected coverage of one suite run, when some eval case has 2+ runs; else None.

    A case reaches a family with probability p, the share of its runs that passed
    on a path in that family (failed runs count in the share but never reach).
    One suite run covers the family with probability 1 - product of (1 - p) over
    cases. A run without a case id is a case of its own, with p of 0 or 1.
    """
    runs_of: dict[str, list[str]] = {}
    for run in evals:
        runs_of.setdefault(run.case or "run-" + run.run_id, []).append(run.run_id)
    if all(len(ids) < 2 for ids in runs_of.values()):
        return None
    family_of = {rid: key for key, f in eval_families.items() for rid in f.run_ids}
    flaky: list[FlakyFamily] = []
    expected = 0.0
    for key, family in families.items():
        if key not in eval_families:
            continue
        miss, reaching = 1.0, 0
        for ids in runs_of.values():
            hits = sum(family_of.get(rid) == key for rid in ids)
            if hits:
                reaching += 1
                miss *= 1 - hits / len(ids)
        probability = 1 - miss
        expected += probability * len(family.run_ids)
        if probability < FLAKY_BELOW:
            flaky.append(
                FlakyFamily(
                    family_id=family_id(key, ngram_n),
                    path=format_path(family.representative()),
                    prod_runs=len(family.run_ids),
                    share=len(family.run_ids) / n,
                    probability=probability,
                    cases=reaching,
                )
            )
    return RepeatCoverage(
        cases=len(runs_of),
        eval_runs=len(evals),
        repeated_cases=sum(1 for ids in runs_of.values() if len(ids) >= 2),
        expected_coverage=expected / n,
        flaky_below=FLAKY_BELOW,
        flaky=sorted(flaky, key=lambda f: (-f.prod_runs, f.path)),
    )


def _is_risky(family: "_Family", globs: Sequence[str]) -> bool:
    """Whether any path in the family calls a tool matching one of ``globs``."""
    return bool(globs) and any(
        fnmatchcase(tool.removesuffix(ERROR_MARK), glob)
        for path in family.paths
        for tool in path
        for glob in globs
    )


def family_id(key: FamilyKey, n: int) -> str:
    """A short id for a family, stable across runs and machines for the same n."""
    digest = hashlib.sha256(json.dumps([n, key], ensure_ascii=False).encode("utf-8"))
    return digest.hexdigest()[:12]


@dataclass
class _Family:
    run_ids: list[str] = field(default_factory=list[str])
    paths: Counter[AbstractPath] = field(default_factory=Counter[AbstractPath])
    runs_with_errors: int = 0
    failing_tools: Counter[str] = field(default_factory=Counter[str])
    labelled: int = 0
    failed_run_ids: list[str] = field(default_factory=list[str])

    def add(self, run: Run, path: AbstractPath, names: ToolNames | None = None) -> None:
        self.run_ids.append(run.run_id)
        self.labelled += run.failed is not None
        if run.failed:
            self.failed_run_ids.append(run.run_id)
        self.paths[path] += 1
        self.runs_with_errors += any(s.status == "error" for s in run.steps)
        failed = {
            s.name if names is None else names.apply(s.name)
            for s in run.steps
            if s.status == "error" and s.kind in ("tool", "retriever")
        }
        self.failing_tools.update(name for name in failed if name is not None)

    def merge(self, other: "_Family") -> None:
        self.run_ids.extend(other.run_ids)
        self.paths.update(other.paths)
        self.runs_with_errors += other.runs_with_errors
        self.failing_tools.update(other.failing_tools)
        self.labelled += other.labelled
        self.failed_run_ids.extend(other.failed_run_ids)

    def most_failing_tools(self) -> list[str]:
        """Tools with an error span, by the number of runs they failed in."""
        return [name for name, _ in sorted(self.failing_tools.items(), key=lambda i: (-i[1], i[0]))]

    def representative(self) -> AbstractPath:
        """The most common exact path in the family; ties broken lexicographically."""
        _, _, path = min((-count, format_path(p), p) for p, count in self.paths.items())
        return path


def _merge_near_paths(
    families: dict[FamilyKey, _Family],
    eval_families: dict[FamilyKey, _Family],
    failing_eval_families: dict[FamilyKey, _Family],
    max_edits: int,
) -> tuple[dict[FamilyKey, _Family], dict[FamilyKey, _Family], dict[FamilyKey, _Family]]:
    """Merge families whose paths differ by at most ``max_edits`` steps.

    Production families are taken largest first; each joins the first (largest)
    group whose leader's path is within ``max_edits`` of its own, or leads a new
    group. Only leaders are compared, so near matches cannot chain. Eval families
    join production groups the same way, or stay on their own. Paths whose failed
    steps differ (with ``--outcomes``) are never merged, so a retry after a failure
    does not fold into the path where the tool worked.
    """

    def order(item: tuple[FamilyKey, _Family]) -> tuple[int, str]:
        return -len(item[1].run_ids), format_path(item[1].representative())

    leaders: list[tuple[FamilyKey, AbstractPath]] = []
    merged: dict[FamilyKey, _Family] = {}

    def leader_for(path: AbstractPath) -> FamilyKey | None:
        return next(
            (
                key
                for key, lead in leaders
                if abs(len(lead) - len(path)) <= max_edits
                and _failed_steps(lead) == _failed_steps(path)
                and edit_distance(lead, path) <= max_edits
            ),
            None,
        )

    for key, family in sorted(families.items(), key=order):
        leader = leader_for(family.representative())
        if leader is None:
            leaders.append((key, family.representative()))
            merged[key] = _Family()
            leader = key
        merged[leader].merge(family)

    def join(evals: dict[FamilyKey, _Family]) -> dict[FamilyKey, _Family]:
        joined: dict[FamilyKey, _Family] = {}
        for key, family in sorted(evals.items(), key=order):
            leader = leader_for(family.representative()) or key
            joined.setdefault(leader, _Family()).merge(family)
        return joined

    return merged, join(eval_families), join(failing_eval_families)


def _failed_steps(path: AbstractPath) -> AbstractPath:
    return tuple(step for step in path if step.endswith(ERROR_MARK))


def wilson_interval(successes: int, n: int, z: float = Z_95) -> tuple[float, float]:
    """Wilson score interval for a binomial proportion."""
    if n <= 0:
        raise ValueError("n must be positive")
    p = successes / n
    z2 = z * z
    denom = 1 + z2 / n
    center = (p + z2 / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / denom
    return max(0.0, center - half), min(1.0, center + half)


def _no_tools_warning(which: str) -> str:
    return (
        f"No tool or retriever spans found in {which} traces, so every {which} run has the "
        f"path (no tools). antumbra reads {SUPPORTED_CONVENTIONS}; tool spans in other "
        "conventions are not recognised."
    )


@dataclass
class _Groups:
    families: dict[FamilyKey, _Family]
    eval_families: dict[FamilyKey, _Family]
    failing_eval_families: dict[FamilyKey, _Family]
    eval_paths: list[AbstractPath]
    prod_has_tools: bool
    prod_has_tool_spans: bool

    @property
    def eval_keys(self) -> set[FamilyKey]:
        return set(self.eval_families)


def _group(
    prod: Sequence[Run],
    evals: Sequence[Run],
    *,
    ngram_n: int,
    tool_names: ToolNames | None,
    outcomes: bool,
    collapse_repeats: bool,
    max_edits: int,
) -> _Groups:
    """Production and eval runs grouped into path families.

    Eval runs marked failed (``Run.failed``) go into ``failing_eval_families``
    and do not count as covering a path.
    """

    def path_of(run: Run) -> AbstractPath:
        return build_path(run, tool_names, outcomes=outcomes, collapse_repeats=collapse_repeats)

    eval_paths = [path_of(r) for r in evals]
    eval_families: dict[FamilyKey, _Family] = {}
    failing_eval_families: dict[FamilyKey, _Family] = {}
    for run, path in zip(evals, eval_paths, strict=True):
        target = failing_eval_families if run.failed else eval_families
        target.setdefault(ngram_key(path, ngram_n), _Family()).add(run, path)
    families: dict[FamilyKey, _Family] = {}
    prod_has_tools = prod_has_tool_spans = False
    for run in prod:
        path = path_of(run)
        prod_has_tools = prod_has_tools or bool(path)
        prod_has_tool_spans = prod_has_tool_spans or bool(build_path(run))
        families.setdefault(ngram_key(path, ngram_n), _Family()).add(run, path, tool_names)
    if max_edits > 0:
        families, eval_families, failing_eval_families = _merge_near_paths(
            families, eval_families, failing_eval_families, max_edits
        )
    return _Groups(
        families,
        eval_families,
        failing_eval_families,
        eval_paths,
        prod_has_tools,
        prod_has_tool_spans,
    )


class RunFamily(BaseModel):
    """The family one production run falls in, and whether any eval run covers it."""

    run_id: str
    family_id: str
    covered: bool


def run_families(
    prod: Sequence[Run],
    evals: Sequence[Run],
    *,
    ngram_n: int = 2,
    tool_names: ToolNames | None = None,
    outcomes: bool = False,
    collapse_repeats: bool = False,
    max_edits: int = 0,
) -> list[RunFamily]:
    """Each production run's family and coverage, with the same options as ``compute_coverage``.

    Use it to join coverage with your own per-run labels, such as failures.
    """
    groups = _group(
        prod,
        evals,
        ngram_n=ngram_n,
        tool_names=tool_names,
        outcomes=outcomes,
        collapse_repeats=collapse_repeats,
        max_edits=max_edits,
    )
    return sorted(
        (
            RunFamily(
                run_id=run_id, family_id=family_id(key, ngram_n), covered=key in groups.eval_keys
            )
            for key, family in groups.families.items()
            for run_id in family.run_ids
        ),
        key=lambda r: r.run_id,
    )


def _neighbour_settings(
    ngram_n: int, outcomes: bool, collapse_repeats: bool, max_edits: int
) -> list[tuple[str, dict[str, int | bool]]]:
    """Each other reasonable value of one path setting, with a label naming the change."""
    current: dict[str, int | bool] = {
        "ngram_n": ngram_n,
        "outcomes": outcomes,
        "collapse_repeats": collapse_repeats,
        "max_edits": max_edits,
    }
    changes: list[tuple[str, dict[str, int | bool]]] = [
        (f"--ngram {n}", {"ngram_n": n}) for n in (1, 2, 3) if n != ngram_n
    ]
    changes.append(
        ("without --outcomes", {"outcomes": False})
        if outcomes
        else ("--outcomes", {"outcomes": True})
    )
    changes.append(
        ("without --collapse-repeats", {"collapse_repeats": False})
        if collapse_repeats
        else ("--collapse-repeats", {"collapse_repeats": True})
    )
    changes.append(
        ("--max-edits 0", {"max_edits": 0}) if max_edits else ("--max-edits 1", {"max_edits": 1})
    )
    return [(label, current | change) for label, change in changes]


def _settings_range(
    prod: Sequence[Run],
    evals: Sequence[Run],
    coverage: float,
    tool_names: ToolNames | None,
    current: tuple[int, bool, bool, int],
) -> SettingsRange:
    variants: list[SettingVariant] = []
    for label, opts in _neighbour_settings(*current):
        groups = _group(
            prod,
            evals,
            ngram_n=int(opts["ngram_n"]),
            tool_names=tool_names,
            outcomes=bool(opts["outcomes"]),
            collapse_repeats=bool(opts["collapse_repeats"]),
            max_edits=int(opts["max_edits"]),
        )
        covered = sum(len(f.run_ids) for k, f in groups.families.items() if k in groups.eval_keys)
        variants.append(SettingVariant(setting=label, coverage=covered / len(prod)))
    shares = [coverage, *(v.coverage for v in variants)]
    return SettingsRange(low=min(shares), high=max(shares), variants=variants)


def _poisson(rng: random.Random, lam: float) -> int:
    """A Poisson draw: exact for small means, normal approximation above 30."""
    if lam > 30:
        return max(0, round(rng.gauss(lam, math.sqrt(lam))))
    limit, k, p = math.exp(-lam), 0, rng.random()
    while p > limit:
        k += 1
        p *= rng.random()
    return k


def _gap_stability(counts: list[int], top: int) -> list[float]:
    """For gaps in ranked order, the share of resamples in which each stays in the top ``top``.

    A Poisson bootstrap: each family's run count is redrawn as Poisson(count),
    which approximates resampling the production runs with replacement. Ties keep
    the original order, and a family drawn with no runs is no gap at all. The
    seed is fixed, so the same input always gives the same answer.
    """
    rng = random.Random(0)
    kept = [0] * len(counts)
    for _ in range(STABILITY_RESAMPLES):
        drawn = [(-_poisson(rng, c), i) for i, c in enumerate(counts)]
        for neg_count, i in sorted(drawn)[:top]:
            kept[i] += neg_count < 0
    return [k / STABILITY_RESAMPLES for k in kept]


def _attention(
    families: dict[FamilyKey, _Family],
    eval_families: dict[FamilyKey, _Family],
    ngram_n: int,
    n: int,
    labelled: int,
    failed: int,
    thin_share: float,
    min_cases: int,
) -> tuple[list[CoveredFamily], list[CoveredFamily]]:
    """(thinly covered families, covered families failing more than average), largest first."""
    base_rate = failed / labelled if labelled else 0.0
    thin: list[CoveredFamily] = []
    failing: list[CoveredFamily] = []
    for key, family in families.items():
        if key not in eval_families:
            continue
        runs, cases = len(family.run_ids), len(eval_families[key].run_ids)
        item = CoveredFamily(
            family_id=family_id(key, ngram_n),
            path=format_path(family.representative()),
            tools=list(family.representative()),
            prod_runs=runs,
            share=runs / n,
            eval_runs=cases,
            labelled_runs=family.labelled,
            failed_runs=len(family.failed_run_ids),
            example_run_ids=family.run_ids[:MAX_EXAMPLES],
        )
        if runs / n >= thin_share - 1e-9 and cases < min_cases:
            thin.append(item)
        if family.labelled and family.failed_run_ids:
            low, high = wilson_interval(len(family.failed_run_ids), family.labelled)
            if low > base_rate:
                failing.append(
                    item.model_copy(
                        update={
                            "failure_rate": len(family.failed_run_ids) / family.labelled,
                            "failure_ci_low": low,
                            "failure_ci_high": high,
                            # Failed runs are the ones worth reading first.
                            "example_run_ids": family.failed_run_ids[:MAX_EXAMPLES],
                        }
                    )
                )
    thin.sort(key=lambda f: (-f.prod_runs, f.path))
    failing.sort(key=lambda f: (-f.failed_runs, f.path))
    return thin, failing


def compute_coverage(
    prod: Sequence[Run],
    evals: Sequence[Run],
    *,
    ngram_n: int = 2,
    top: int = 10,
    tool_names: ToolNames | None = None,
    outcomes: bool = False,
    collapse_repeats: bool = False,
    min_share: float = DEFAULT_MIN_SHARE,
    max_edits: int = 0,
    settings_range: bool = True,
    list_all_gaps: bool = False,
    thin_share: float = DEFAULT_THIN_SHARE,
    min_cases: int = DEFAULT_MIN_CASES,
    risky_tools: Sequence[str] = (),
) -> CoverageResult:
    """Coverage of ``prod`` by ``evals``.

    Besides the overall share it reports ``common``: coverage of the families with
    at least two runs and ``min_share`` of traffic, so a long tail of one-off paths
    does not hide how well the frequent behaviour is tested. ``unseen_estimate`` is
    the Good-Turing estimate of the share of production runs whose family has not
    appeared in the sample at all: families seen once, divided by runs.
    ``max_edits`` merges families whose paths differ by at most that many steps.
    ``settings_range`` also computes coverage with each path setting changed in
    turn, so the report can say how much the number depends on those settings.
    Each listed gap has a ``stability``: the share of resamples of production in
    which it stays in the top ``top`` gaps. ``list_all_gaps`` lists every gap
    instead of the top ``top``, as ``check`` needs.

    Two lists look past "covered or not". ``thin``: covered families with at
    least ``thin_share`` of traffic and fewer than ``min_cases`` eval runs, where
    one eval case may not try the inputs that matter. ``covered_failing``: when
    production runs carry outcomes (``Run.failed``), covered families whose
    failure rate is above the overall rate even at the low end of its 95% CI.

    ``risky_tools`` are globs for tools whose mistakes cost the most, such as
    ``refund*``. ``risky`` then reports coverage of the production runs that call
    one, and each gap says whether it does, so a rare refund path is not hidden
    behind common harmless ones.

    When eval cases are run more than once (``Run.case`` groups the repeats),
    ``repeats`` reports the coverage one run of the suite gives on average, and
    the covered families it reaches less than 90% of the time.

    Eval runs marked failed (``Run.failed``) do not count as coverage: an eval
    that takes a path and fails has not shown the path works. Each gap counts
    the failing eval runs that took it in ``failing_eval_runs``.
    """
    if not prod:
        raise ValueError("no production runs")

    groups = _group(
        prod,
        evals,
        ngram_n=ngram_n,
        tool_names=tool_names,
        outcomes=outcomes,
        collapse_repeats=collapse_repeats,
        max_edits=max_edits,
    )
    families, eval_families, eval_keys = groups.families, groups.eval_families, groups.eval_keys
    eval_paths, prod_has_tools = groups.eval_paths, groups.prod_has_tools
    prod_has_tool_spans = groups.prod_has_tool_spans
    covered_runs = sum(len(f.run_ids) for key, f in families.items() if key in eval_keys)

    n = len(prod)
    ci_low, ci_high = wilson_interval(covered_runs, n)

    warnings: list[str] = []
    if prod_has_tool_spans and not prod_has_tools:
        warnings.append(
            "--ignore-tool removed every production tool, so every run has the path (no tools)."
        )
    elif not prod_has_tools:
        warnings.append(_no_tools_warning("production"))
    if not evals:
        warnings.append(
            "No eval runs found, so nothing counts as covered. Check --evals or --eval-filter."
        )
    elif not any(eval_paths):
        warnings.append(_no_tools_warning("eval"))
    failing_evals = groups.failing_eval_families
    failed_evals = sum(len(f.run_ids) for f in failing_evals.values())
    if evals and failed_evals == len(evals):
        warnings.append("Every eval run failed, so nothing counts as covered.")

    common_keys = [k for k, f in families.items() if len(f.run_ids) >= max(2, min_share * n)]
    common_runs = sum(len(families[k].run_ids) for k in common_keys)
    common: CommonCoverage | None = None
    if common_runs:
        common_covered = sum(len(families[k].run_ids) for k in common_keys if k in eval_keys)
        low, high = wilson_interval(common_covered, common_runs)
        common = CommonCoverage(
            min_share=min_share,
            families=len(common_keys),
            runs=common_runs,
            coverage=common_covered / common_runs,
            ci_low=low,
            ci_high=high,
        )
    risky_keys = {k for k, f in families.items() if _is_risky(f, risky_tools)}
    risky: RiskyCoverage | None = None
    if risky_tools:
        risky_runs = sum(len(families[k].run_ids) for k in risky_keys)
        if risky_runs:
            risky_covered = sum(len(families[k].run_ids) for k in risky_keys if k in eval_keys)
            low, high = wilson_interval(risky_covered, risky_runs)
            risky = RiskyCoverage(
                globs=list(risky_tools),
                families=len(risky_keys),
                runs=risky_runs,
                share=risky_runs / n,
                coverage=risky_covered / risky_runs,
                ci_low=low,
                ci_high=high,
                uncovered_families=sum(1 for k in risky_keys if k not in eval_keys),
            )
        else:
            warnings.append(
                "No production run calls a tool matching --risky-tool "
                f"{', '.join(risky_tools)}; check the tool names in antumbra doctor."
            )
    repeats = _repeat_coverage(evals, families, eval_families, ngram_n, n)
    singletons = sum(1 for f in families.values() if len(f.run_ids) == 1)
    coverage = covered_runs / n
    spread: SettingsRange | None = None
    if settings_range and prod_has_tools:
        spread = _settings_range(
            prod, evals, coverage, tool_names, (ngram_n, outcomes, collapse_repeats, max_edits)
        )
        mover = spread.biggest(coverage)
        if mover is not None and spread.high - spread.low > SETTINGS_RANGE_WARN + 1e-9:
            warnings.append(
                f"Coverage ranges from {spread.low:.0%} to {spread.high:.0%} across path "
                f"settings ({mover.setting} gives {mover.coverage:.0%}), so the number depends "
                "on how paths are defined. Run antumbra doctor for a recommended setting."
            )

    gaps = sorted(
        (
            Gap(
                family_id=family_id(key, ngram_n),
                path=format_path(family.representative()),
                tools=list(family.representative()),
                prod_runs=len(family.run_ids),
                share=len(family.run_ids) / n,
                runs_with_errors=family.runs_with_errors,
                failing_tools=family.most_failing_tools(),
                labelled_runs=family.labelled,
                failed_runs=len(family.failed_run_ids),
                failing_eval_runs=len(failing_evals[key].run_ids) if key in failing_evals else 0,
                risky=key in risky_keys,
                example_run_ids=family.run_ids[:MAX_EXAMPLES],
            )
            for key, family in families.items()
            if key not in eval_keys
        ),
        key=lambda g: (-g.prod_runs, g.path),
    )
    labelled = sum(f.labelled for f in families.values())
    failed = sum(len(f.failed_run_ids) for f in families.values())
    thin, failing = _attention(
        families, eval_families, ngram_n, n, labelled, failed, thin_share, min_cases
    )
    stability = _gap_stability([g.prod_runs for g in gaps], top)
    gaps = [g.model_copy(update={"stability": st}) for g, st in zip(gaps, stability, strict=True)]

    return CoverageResult(
        prod_runs=n,
        eval_runs=len(evals),
        families=len(families),
        covered_families=sum(1 for key in families if key in eval_keys),
        coverage=coverage,
        ci_low=ci_low,
        ci_high=ci_high,
        ngram_n=ngram_n,
        method=method_name(
            ngram_n, outcomes=outcomes, collapse_repeats=collapse_repeats, max_edits=max_edits
        ),
        tool_rules=tool_names.rules() if tool_names is not None else [],
        measured=prod_has_tools,
        common=common,
        risky=risky,
        repeats=repeats,
        unseen_estimate=singletons / n,
        settings_range=spread,
        labelled_runs=labelled,
        failed_runs=failed,
        failed_eval_runs=failed_evals,
        thin_share=thin_share,
        min_cases=min_cases,
        thin=thin,
        covered_failing=failing,
        # Risky gaps are always listed, however little traffic they carry.
        gaps=gaps if list_all_gaps else gaps[:top] + [g for g in gaps[top:] if g.risky],
        uncovered_family_ids=sorted(g.family_id for g in gaps),
        eval_only=sorted(
            (
                EvalOnlyFamily(
                    family_id=family_id(key, ngram_n),
                    path=format_path(family.representative()),
                    eval_runs=len(family.run_ids),
                )
                for key, family in eval_families.items()
                if key not in families
            ),
            key=lambda f: (-f.eval_runs, f.path),
        ),
        warnings=warnings,
    )
