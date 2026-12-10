# Planted-gap benchmark

Does antumbra find the path families that are really there, and does the coverage number depend more on the settings than on the evals? Real traces cannot answer this, because nobody knows the true families. This benchmark plants them.

It judges kill criteria 1 and 3 in the [design spec](spec.md#kill-criteria-set-december-2026-before-the-studies-they-judge). Both were written down before the benchmark existed.

## Result in one paragraph

**Kill criterion 1 was met by v0.1's default settings.** With 20% of runs perturbed by one extra, missing or swapped step, the defaults recovered about half of the planted families (45 to 50%, against the 80% bar), and `antumbra doctor` as it then was did not recommend the setting that fixes it. With `--max-edits 1`, 100% were recovered. **Kill criterion 3 was not met:** coverage moved 8 points on average across the report's path settings at 20% noise (at most 9), under the 20-point bar. As the spec requires, the README no longer presents path families as a claim about agent behaviour; they are a path inventory. `doctor` now spots this case and recommends `--max-edits 1`; on held-out seeds, its settings recovered 98 to 100% of families. That fix was made after seeing the result, so it is an exploratory finding, not a pre-registered one.

## Setup

- **Planted structure:** 12 path families of 3 to 6 steps over 10 tools, with Zipf-like traffic (the largest family has about 12 times the traffic of the smallest). 2,000 production runs per world.
- **Evals:** every other family, from largest to smallest, gets 2 clean eval runs on its exact path. True coverage is the share of production runs in a covered planted family, about 60%.
- **Noise:** a share of production runs (0, 10, 20 or 30%) gets one inserted, dropped or swapped step, chosen at random.
- **Separation:** planted paths at least 5 edits apart, and a harder variant with families only 2 edits apart (one swapped step), where merging near paths can merge two real families.
- **Recovered:** a planted family is recovered when at least 80% of its runs fall in one found family in which it holds the most runs.
- **Settings:** the default, each change the report's settings range makes (`--ngram 1`, `--ngram 3`, `--outcomes`, `--collapse-repeats`, `--max-edits 1`), `--max-edits 2`, and whatever `antumbra doctor` recommends for that world.
- 20 seeds per noise level (0 to 19). Held-out check: seeds 1000 to 1019.

## Pre-registered results (seeds 0 to 19, v0.1 code)

Families recovered (mean over seeds, worst seed in brackets), measured coverage against the true 60%:

| Noise | Families apart | Default | `--collapse-repeats` | `--max-edits 1` | `--max-edits 2` |
|---|---|---|---|---|---|
| 20% | 5+ edits | 50% (17%), coverage 48% | 70% (33%), 49% | **100%** (100%), 56% | 100% (100%), 60% |
| 20% | 2 edits | 45% (17%), 48% | 69% (42%), 49% | **100%** (100%), 56% | 97% (83%), 62% |
| 30% | 5+ edits | 4% (0%), 42% | 11% (0%), 44% | 100% (92%), 54% | 100% (100%), 60% |
| 30% | 2 edits | 3% (0%), 42% | 10% (0%), 44% | 100% (92%), 54% | 97% (83%), 62% |

`--ngram 1`, `--ngram 3` and `--outcomes` gave the same numbers as the default here, since the benchmark has no failed steps and n-gram size rarely changes which runs share a family. At 0% noise every setting recovered every family; at 10%, the default still recovered 100%.

`antumbra doctor` (v0.1) recommended `--collapse-repeats` in about three worlds in four and nothing else, because it only suggested `--max-edits 1` when 30% of runs were one-offs. At 20% noise only 8 to 10% are, since many perturbations repeat. With its settings, 60 to 65% of families were recovered at 20% noise: still under the bar.

| Noise | Spread across the report's settings, mean (max) |
|---|---|
| 0% | 0 (0) points |
| 10% | 4 (5) points |
| 20% | 8 (9) points |
| 30% | 12 (13 to 14) points |

### Verdicts

1. **Grouping does not recover known structure: met** for the default and for v0.1 doctor's settings. Not met for `--max-edits 1`.
2. No link to missed regressions: not judged here. It needs studies of agent changes.
3. **The number depends on the settings more than on the evals: not met.** The spread stayed under 20 points at every noise level.

## What changed because of it

- **Claim dropped, as the spec says.** The README describes families as groups of near-identical tool paths, a path inventory, not as the agent's behaviours.
- **`doctor` looks for the pattern directly (exploratory).** It now counts runs on a rare path (under 1% of traffic) that is one extra or missing step from a common path, and recommends `--max-edits 1` when they are 5% or more of runs. The old one-off rule stays as a fallback. On held-out seeds 1000 to 1019 it recommended `--max-edits 1` in every world with noise, and its settings recovered 100% of families at 20% noise with families 5+ edits apart, and 99% with families 2 edits apart (98% at 30% noise). On the two real study traces it changes nothing: they have 2 to 3% such runs. On the first testbed's traces, 18% of runs are like this, and it now recommends `--max-edits 1` there as well as `--outcomes`.
- **The default stays as it is.** Changing the default would change every saved baseline. `doctor` is where the recommendation belongs, and the report already warns when the settings move the number.

## What the numbers do not say

- **The truth here is a choice.** A perturbed run of a covered family counts as covered in "true coverage", because that is what it was planted as. Arguably an extra retry or a skipped step is behaviour no eval exercised, and the default's lower number is the honest one. The benchmark measures recovery of the planted structure, not which definition is right.
- **`--max-edits 2` looks best when families are far apart, and that is the easy case.** With families one swapped step apart, it merged real families in some worlds (worst seed: 83% recovered) and overstated coverage by 2 points. A swapped tool counts as two edits on purpose, and real traces from the first testbed showed why: one swap merged unrelated paths.
- **Synthetic traffic.** Real agents have retries after failures, loops of varying length and families of very different lengths. The perturbation model is simple on purpose, so the result is a floor on what grouping must handle, not a picture of real traffic.

## Reproduce

```bash
uv run python scripts/planted_benchmark.py --seeds 20                       # families 5+ edits apart
uv run python scripts/planted_benchmark.py --seeds 20 --min-apart 2         # families 2 edits apart
uv run python scripts/planted_benchmark.py --seeds 20 --first-seed 1000     # held-out seeds
```

Each run takes about a minute. The pre-registered tables came from the code at commit `885783f`, before the `doctor` change.
