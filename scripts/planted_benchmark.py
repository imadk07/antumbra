"""Planted-gap benchmark: does antumbra recover known path families, and do settings move it?

Synthetic traffic with known structure: a fixed set of planted path families,
some covered by clean eval runs, with a share of production runs perturbed by
one inserted, dropped or swapped step. Because the truth is known, this
measures what real traces cannot: how many planted families are recovered,
how far measured coverage is from true coverage, and how much the number moves
across path settings. It checks kill criteria 1 and 3 in docs/spec.md.

    uv run python scripts/planted_benchmark.py --seeds 20 > results.md
"""

import argparse
import random
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import TypedDict

from antumbra.coverage import compute_coverage, run_families
from antumbra.doctor import diagnose
from antumbra.families import edit_distance
from antumbra.model import Run, Step

TOOLS = [f"tool_{c}" for c in "abcdefghij"]
FAMILIES = 12
MIN_APART = 5  # default edit distance between any two planted paths; see --min-apart
RUNS = 2000
EVAL_RUNS_PER_FAMILY = 2
RECOVERED = 0.8  # share of a planted family's runs that must land in one found family
NOISE = (0.0, 0.1, 0.2, 0.3)


class Opts(TypedDict, total=False):
    ngram_n: int
    outcomes: bool
    collapse_repeats: bool
    max_edits: int


# (label, options): the default, its neighbours as in the report's settings range, and
# --max-edits 2, which a swapped step needs, since a swap counts as two edits.
SETTINGS: list[tuple[str, Opts]] = [
    ("default", {}),
    ("--ngram 1", {"ngram_n": 1}),
    ("--ngram 3", {"ngram_n": 3}),
    ("--outcomes", {"outcomes": True}),
    ("--collapse-repeats", {"collapse_repeats": True}),
    ("--max-edits 1", {"max_edits": 1}),
    ("--max-edits 2", {"max_edits": 2}),
]
RANGE_SETTINGS = {label for label, _ in SETTINGS} - {"--max-edits 2"}  # as the report shows
DOCTOR_OPTIONS: dict[str, Opts] = {
    "--outcomes": {"outcomes": True},
    "--collapse-repeats": {"collapse_repeats": True},
    "--max-edits 1": {"max_edits": 1},
}


def make_run(run_id: str, tools: list[str]) -> Run:
    steps = [
        Step(
            span_id=f"{run_id}-{i}",
            parent_span_id=None,
            kind="tool",
            name=tool,
            start_ns=i * 10,
            end_ns=i * 10 + 1,
            status="ok",
        )
        for i, tool in enumerate(tools)
    ]
    return Run(run_id=run_id, source="planted", steps=tuple(steps))


def planted_paths(rng: random.Random, min_apart: int) -> list[list[str]]:
    """Distinct paths of 3 to 6 steps, at least ``min_apart`` edits from each other."""
    paths: list[list[str]] = []
    while len(paths) < FAMILIES:
        candidate = rng.choices(TOOLS, k=rng.randint(3, 6))
        if all(edit_distance(tuple(candidate), tuple(p)) >= min_apart for p in paths):
            paths.append(candidate)
    return paths


def perturb(path: list[str], rng: random.Random) -> list[str]:
    """One inserted, dropped or swapped step."""
    out = list(path)
    kind = rng.choice(("insert", "drop", "swap"))
    if kind == "insert":
        out.insert(rng.randint(0, len(out)), rng.choice(TOOLS))
    elif kind == "drop" and len(out) > 1:
        del out[rng.randrange(len(out))]
    else:
        i = rng.randrange(len(out))
        out[i] = rng.choice([t for t in TOOLS if t != out[i]])
    return out


@dataclass
class World:
    prod: list[Run]
    evals: list[Run]
    planted: dict[str, int]  # run id -> planted family
    true_coverage: float


def make_world(seed: int, noise: float, min_apart: int) -> World:
    rng = random.Random(seed)
    paths = planted_paths(rng, min_apart)
    weights = [1 / (i + 1) for i in range(FAMILIES)]  # Zipf-like traffic
    covered = set(range(0, FAMILIES, 2))  # every other family, big and small
    prod: list[Run] = []
    planted: dict[str, int] = {}
    for i in range(RUNS):
        fam = rng.choices(range(FAMILIES), weights=weights)[0]
        tools = perturb(paths[fam], rng) if rng.random() < noise else paths[fam]
        run_id = f"p{i:05d}"
        prod.append(make_run(run_id, tools))
        planted[run_id] = fam
    evals = [
        make_run(f"e{fam}-{k}", paths[fam])
        for fam in sorted(covered)
        for k in range(EVAL_RUNS_PER_FAMILY)
    ]
    true_cov = sum(planted[r.run_id] in covered for r in prod) / RUNS
    return World(prod, evals, planted, true_cov)


def recovered_share(world: World, opts: Opts) -> float:
    """Planted families with RECOVERED of their runs in one found family that they dominate."""
    found = {rf.run_id: rf.family_id for rf in run_families(world.prod, world.evals, **opts)}
    by_planted: defaultdict[int, Counter[str]] = defaultdict(Counter)
    by_found: defaultdict[str, Counter[int]] = defaultdict(Counter)
    for run_id, fam in world.planted.items():
        by_planted[fam][found[run_id]] += 1
        by_found[found[run_id]][fam] += 1
    hits = 0
    for fam, counts in by_planted.items():
        best, n = counts.most_common(1)[0]
        dominant = by_found[best].most_common(1)[0][0]
        hits += n >= RECOVERED * sum(counts.values()) and dominant == fam
    return hits / len(by_planted)


def doctor_options(world: World) -> tuple[str, Opts]:
    recs = [r.option for r in diagnose(world.prod, world.evals).recommendations]
    chosen = [o for o in recs if o in DOCTOR_OPTIONS]
    opts = Opts()
    for o in chosen:
        opts.update(DOCTOR_OPTIONS[o])
    return (" ".join(chosen) or "default"), opts


def main() -> None:
    parser = argparse.ArgumentParser(description="Planted-gap benchmark for antumbra.")
    parser.add_argument("--seeds", type=int, default=20)
    parser.add_argument(
        "--first-seed", type=int, default=0, help="Use other seeds for a held-out run."
    )
    parser.add_argument(
        "--min-apart",
        type=int,
        default=MIN_APART,
        help="Edit distance between planted paths; 2 plants families one swapped step apart.",
    )
    args = parser.parse_args()

    print(
        f"Planted-gap benchmark: {FAMILIES} planted families, {RUNS:,} production runs, "
        f"at least {args.min_apart} edits apart, half the families covered by "
        f"{EVAL_RUNS_PER_FAMILY} clean eval runs each, {args.seeds} seeds per noise level "
        f"(from seed {args.first_seed}). Noise is the share of runs with one inserted, "
        "dropped or swapped step.\n"
    )
    print("| Noise | Setting | Families recovered | Measured coverage | True coverage | Error |")
    print("|---|---|---|---|---|---|")
    spreads: dict[float, list[float]] = {}
    doctor_picks: dict[float, Counter[str]] = {}
    doctor_recovery: dict[float, list[float]] = {}
    for noise in NOISE:
        worlds = [
            make_world(seed, noise, args.min_apart)
            for seed in range(args.first_seed, args.first_seed + args.seeds)
        ]
        per_setting: dict[str, list[float]] = {}
        for label, opts in SETTINGS:
            rec: list[float] = []
            cov: list[float] = []
            err: list[float] = []
            for w in worlds:
                result = compute_coverage(w.prod, w.evals, settings_range=False, **opts)
                rec.append(recovered_share(w, opts))
                cov.append(result.coverage)
                err.append(abs(result.coverage - w.true_coverage))
            per_setting[label] = cov
            truth = statistics.mean(w.true_coverage for w in worlds)
            print(
                f"| {noise:.0%} | {label} | {statistics.mean(rec):.0%} (min {min(rec):.0%}) | "
                f"{statistics.mean(cov):.0%} | {truth:.0%} | {statistics.mean(err):.1%} |"
            )
        spreads[noise] = [
            max(per_setting[s][i] for s in RANGE_SETTINGS)
            - min(per_setting[s][i] for s in RANGE_SETTINGS)
            for i in range(len(worlds))
        ]
        picks = [doctor_options(w) for w in worlds]
        doctor_picks[noise] = Counter(label for label, _ in picks)
        doctor_recovery[noise] = [
            recovered_share(w, opts) for w, (_, opts) in zip(worlds, picks, strict=True)
        ]

    print(
        "\n| Noise | Spread across report settings (mean, max) | doctor recommends "
        "| Recovered with doctor's settings |"
    )
    print("|---|---|---|---|")
    for noise in NOISE:
        picks = ", ".join(f"{label} ({n})" for label, n in doctor_picks[noise].most_common())
        print(
            f"| {noise:.0%} | {statistics.mean(spreads[noise]) * 100:.0f} points, "
            f"{max(spreads[noise]) * 100:.0f} points | {picks} | "
            f"{statistics.mean(doctor_recovery[noise]):.0%} |"
        )


if __name__ == "__main__":
    main()
