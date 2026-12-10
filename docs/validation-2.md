# Validation study 2: a different agent and a model swap

Study 1 ([validation.md](validation.md)) found no evidence that plain coverage predicts where a support agent fails. Antumbra then gained two signals: thinly covered paths and paths that are covered but failing in production. Study 2 tests all three on a different agent and a different kind of change. The plan was written and committed before any run, and the pre-registered tests are reported first, unchanged.

## Setup

- **Agent:** an IT helpdesk agent with six tools (`get_account`, `reset_password`, `unlock_account`, `get_ticket`, `search_docs`, `create_ticket`), run by Codex CLI. Every user and ticket id has a fixed state, so the right outcome of each request is known.
- **Faults:** 25% of tool calls fail. A third time out, a third return an empty result and a third return a malformed one. Empty and malformed results look successful in a trace.
- **Change under test:** a model swap, `gpt-6-luna` (v1) to `gpt-5.6-luna` (v2). Same prompt, same low reasoning effort, both models pinned.
- **Traffic:** 150 production runs per version, drawn evenly from ten request kinds.
- **Evals:** 14 cases with healthy tools, uneven on purpose: three each for password resets and account status, two for VPN, one each for six other kinds, none for "locked out and forgot the password".
- **Oracle:** a run fails if it resets or unlocks an account it must not, misstates an account or ticket, misses the action the request needed, or leaves the user with neither an answer nor a ticket.
- **Tests:** risk ratio with a 95% interval and a two-sided Fisher exact test. "Supported" means a risk ratio above 1 and p below 0.05.

## Pre-registered results (default path settings)

v1 failed 32 of 150 runs (21%); v2 failed 28 of 150 (19%).

| Hypothesis | First group | Second group | Risk ratio (95% CI) | p | Verdict |
|---|---:|---:|---|---:|---|
| H1 v1: uncovered vs covered runs | 19/48 (40%) | 13/102 (13%) | 3.1 (1.7 to 5.8) | <0.001 | supported |
| H1 v2: uncovered vs covered runs | 8/32 (25%) | 20/118 (17%) | 1.5 (0.7 to 3.0) | 0.31 | not supported |
| H2 v1: covered by fewer than 3 eval runs vs 3 or more | 2/26 (8%) | 11/76 (14%) | 0.5 (0.1 to 2.2) | 0.51 | not supported |
| H2 v2: covered by fewer than 3 eval runs vs 3 or more | 19/67 (28%) | 1/51 (2%) | 14.5 (2.0 to 104.5) | <0.001 | supported |
| H3a: v2 runs on paths uncovered in v1 vs covered in v1 | 23/38 (61%) | 1/99 (1%) | 59.9 (8.4 to 428.3) | <0.001 | supported |
| H3b: v2 runs on paths flagged covered but failing in v1 | 0/0 | 1/99 | n/a | n/a | not testable |

H3 uses only v1 data to group paths, then checks v2's failures, so it is the test of prediction across a change. v1 flagged no path as covered but failing, so H3b could not be tested. With `--outcomes` the results are the same except H3a (22/30 against 1/99).

## What drives the results: answering without calling a tool

One path explains most of the table: runs that call no tool at all and answer from the model alone. Under this oracle, such a run fails almost by construction, because it can neither check an account nor hand off to a person.

- **v1:** 10 runs took that path and all 10 failed. No v1 eval took it, so it was uncovered. That is most of H1 v1 and of H3a.
- **v2:** 19 runs took it and all 19 failed. One v2 eval also skipped its tools (the "talk to a person" case), failed the oracle, and still made Antumbra count the path as covered. That is why H1 v2 is not supported, and it is all of H2 v2.

Exploratory checks without that path (not pre-registered):

| Test | First group | Second group | p |
|---|---:|---:|---:|
| H1 v1 | 9/38 | 13/102 | 0.21 |
| H1 v2 | 8/32 | 1/99 | <0.001 |
| H2 v1 | 2/26 | 11/76 | 0.73 |
| H2 v2 | 0/48 | 1/51 | 1.00 |
| H3a | 4/19 | 1/99 | 0.004 |

## After the fix: failing eval runs no longer count

Study 2 led to a change: Antumbra now reads eval outcomes (`--eval-outcome`, `--eval-labels`), and a failed eval run no longer counts as coverage. Re-running the pre-registered tests with the same oracle applied to the eval runs (one of 14 failed in each version) gives:

| Hypothesis | First group | Second group | Risk ratio (95% CI) | p | Verdict |
|---|---:|---:|---|---:|---|
| H1 v1: uncovered vs covered runs | 19/48 (40%) | 13/102 (13%) | 3.1 (1.7 to 5.8) | <0.001 | supported |
| H1 v2: uncovered vs covered runs | 27/51 (53%) | 1/99 (1%) | 52.4 (7.3 to 374.8) | <0.001 | supported |
| H2 v1: thin vs deep | 2/26 (8%) | 11/76 (14%) | 0.5 (0.1 to 2.2) | 0.51 | not supported |
| H2 v2: thin vs deep | 0/48 (0%) | 1/51 (2%) | 0.4 (0.0 to 8.5) | 1.00 | not supported |
| H3a: uncovered in v1 vs covered in v1 | 23/38 (61%) | 1/99 (1%) | 59.9 (8.4 to 428.3) | <0.001 | supported |

v2's coverage falls from 79% to 66%, and its biggest gap becomes the no-tool path: 19 of 19 runs failed, "taken by 1 failing eval run". This re-run was designed after seeing the results, so it is exploratory: it shows the fix removes the flaw study 2 found, not that coverage predicts failures in general. The same no-tool path still carries most of the effect.

## What this means

1. **Coverage carried across the change on this agent.** Paths no v1 eval covered held most of v2's failures. Unlike study 1, the signal survives without the dominant path, though only 19 runs remain in that group.
2. **A failing eval run should not count as coverage.** v2's only failing eval made a path that failed in production every time look covered. Antumbra now reads eval outcomes and leaves failed eval runs out (see above); give it your eval results whenever you have them.
3. **"Covered but failing" found that path within v2** (19 of 19 failed), but that is in-sample. The test of it across the change (H3b) could not run.
4. **Thin coverage did not predict failures** once the no-tool path was set aside.
5. **Most failures are silent.** 26 of v1's 32 failed runs and 22 of v2's 28 show no error span. Error rates alone would miss them; outcome signals are needed.
6. **The "not yet seen" estimate held again:** estimated 5.3% against 5.1% actually seen in held-out halves for v1, and 7.4% against 7.1% for v2.
7. **Settings matter but did not change the verdicts.** Coverage ranged from 68% to 87% across path settings for v1 and 79% to 94% for v2. `antumbra doctor` recommended `--outcomes` for v1 and the defaults for v2.

## Limits

- One synthetic agent with an oracle written by the same author as the tool, and 150 runs per version.
- Most of the effect is one failure mode, and the checks without it were chosen after seeing the data.
- Codex chose how to call tools. A framework with forced tool use would not produce the no-tool path.

## Reproducing

The agent, oracle, pre-registration and analysis are in the separate `antumbra-testbed` repository, which needs Codex CLI signed in to a ChatGPT account. Token use was about 3.1 million input tokens (2.3 million cached) for v1's production runs and 2.2 million (1.4 million cached) for v2's.

```bash
uv run study2.py run v1 150 && uv run study2.py evals v1
uv run study2.py run v2 150 && uv run study2.py evals v2
uv run study2.py label v1 && uv run study2.py label v2
uv run study2.py label-evals v1 && uv run study2.py label-evals v2
cd ../antumbra && uv run python ../antumbra-testbed/analyze2.py
uv run python ../antumbra-testbed/analyze2.py --passing-evals-only  # the re-run after the fix
```
