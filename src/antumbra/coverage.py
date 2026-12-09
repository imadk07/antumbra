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

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from pydantic import BaseModel

from antumbra.families import FamilyKey, method_name, ngram_key
from antumbra.model import Run
from antumbra.paths import AbstractPath, build_path, format_path

MAX_EXAMPLES = 3
Z_95 = 1.959963984540054  # two-sided 95% normal quantile

SUPPORTED_CONVENTIONS = (
    "OpenInference (openinference.span.kind = TOOL or RETRIEVER) and "
    "OpenTelemetry GenAI (gen_ai.operation.name = execute_tool)"
)


class Gap(BaseModel):
    """A production path family with no matching eval run."""

    path: str
    prod_runs: int
    share: float
    example_run_ids: list[str]


class CoverageResult(BaseModel):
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
    gaps: list[Gap]
    warnings: list[str] = []


@dataclass
class _Family:
    run_ids: list[str] = field(default_factory=list[str])
    paths: Counter[AbstractPath] = field(default_factory=Counter[AbstractPath])

    def representative(self) -> str:
        """The most common exact path in the family; ties broken lexicographically."""
        _, path = min((-count, format_path(p)) for p, count in self.paths.items())
        return path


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


def compute_coverage(
    prod: Sequence[Run],
    evals: Sequence[Run],
    *,
    ngram_n: int = 2,
    top: int = 10,
) -> CoverageResult:
    if not prod:
        raise ValueError("no production runs")

    eval_paths = [build_path(r) for r in evals]
    eval_keys = {ngram_key(p, ngram_n) for p in eval_paths}

    families: dict[FamilyKey, _Family] = {}
    covered_runs = 0
    prod_has_tools = False
    for run in prod:
        path = build_path(run)
        prod_has_tools = prod_has_tools or bool(path)
        key = ngram_key(path, ngram_n)
        covered_runs += key in eval_keys
        family = families.setdefault(key, _Family())
        family.run_ids.append(run.run_id)
        family.paths[path] += 1

    n = len(prod)
    ci_low, ci_high = wilson_interval(covered_runs, n)

    warnings: list[str] = []
    if not prod_has_tools:
        warnings.append(_no_tools_warning("production"))
    if not evals:
        warnings.append(
            "No eval runs found, so nothing counts as covered. Check the eval traces path."
        )
    elif not any(eval_paths):
        warnings.append(_no_tools_warning("eval"))

    gaps = sorted(
        (
            Gap(
                path=family.representative(),
                prod_runs=len(family.run_ids),
                share=len(family.run_ids) / n,
                example_run_ids=family.run_ids[:MAX_EXAMPLES],
            )
            for key, family in families.items()
            if key not in eval_keys
        ),
        key=lambda g: (-g.prod_runs, g.path),
    )

    return CoverageResult(
        prod_runs=n,
        eval_runs=len(evals),
        families=len(families),
        covered_families=sum(1 for key in families if key in eval_keys),
        coverage=covered_runs / n,
        ci_low=ci_low,
        ci_high=ci_high,
        ngram_n=ngram_n,
        method=method_name(ngram_n),
        gaps=gaps[:top],
        warnings=warnings,
    )
