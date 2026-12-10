# Validation study 1: does low coverage predict failures?

Status: first study, December 2026. One small test agent and 300 production-like runs. **Result: no evidence that failures concentrate in uncovered path families.** In one of the two agent versions they concentrated in a *covered* family.

A second study, on a different agent and a model swap, is in [validation-2.md](validation-2.md).

This page reports the result as it came out, as the [design spec](spec.md#9-validation-plan-the-part-that-makes-it-more-than-a-script) promised.

## The question

When an agent changes, do its failures land mostly in path families the eval suite never takes? If so, trajectory coverage would be a useful early warning. If not, coverage measures how much of production your evals *exercise*, but says little about where the next failure will appear.

## Setup

**Agent.** A customer-support agent for a made-up shop. Codex CLI is the model loop. It calls five tools over MCP (`lookup_order`, `track_shipment`, `issue_refund`, `search_kb`, `escalate_to_human`) and replies in at most two sentences. The tools are deterministic: every order id has a fixed status, and `track_shipment` reports "in transit" whatever the status.

**Traffic.** Each run is one customer request picked at random from ten kinds: order status, tracking, refund, cancellation, double charge, return policy, warranty, shipping time, a request for a human, and an unknown order. Tools time out at random on 25% of calls, to imitate a flaky backend.

**Two versions.**

- **v1:** the original prompt.
- **v2:** the same prompt plus a plausible "make it snappier" edit: *customers are always right, resolve each request in as few steps as possible and avoid handing off to a human.*

Each version had 150 production runs.

**Evals.** Six happy-path cases, written the way most teams start: one each for status, tracking, refund, policy, a human hand-off and an unknown order. The evals ran against each version with healthy tools.

**Oracle.** Each production run was marked pass or fail from what the tools know to be true, independently of its path. A run fails if it:

- states an order status that contradicts the order's real status (`wrong_status`);
- refunds an order that is neither delivered nor cancelled (`refund_not_allowed`);
- never hands off when the customer asks for a human (`no_handoff`);
- or gives no answer and no hand-off (`no_answer`).

A hand-off to a human always counts as a pass. The oracle reads the agent's reply text; that lives only in the testbed. Antumbra read only the structure-only traces, as always.

**Comparison.** For each run, `run_families()` gives its family and whether an eval covers it. The study compares failure rates in covered and uncovered runs: risk ratio (uncovered ÷ covered) with a 95% interval, and a two-sided Fisher exact test.

## Results

Default path method (tool bigrams):

| Agent | Coverage | Failures, covered | Failures, uncovered | Risk ratio (95% CI) | Fisher p |
|---|---:|---:|---:|---|---:|
| v1 | 42% | 10/63 (16%) | 4/87 (5%) | 0.3 (0.1 to 0.9) | 0.024 |
| v2 | 56% | 9/84 (11%) | 10/66 (15%) | 1.4 (0.6 to 3.3) | 0.465 |

A risk ratio above 1 would mean uncovered runs fail more often.

- **v1:** failures were *more* common in covered runs.
- **v2:** uncovered runs failed slightly more often, but the interval is wide and includes 1.

Running v2 against the v1 eval suite gave identical numbers: both suites take the same paths.

**The other path methods hardly change this:**

| Agent | Method | Coverage | Risk ratio (95% CI) | Fisher p |
|---|---|---:|---|---:|
| v1 | `--outcomes` | 42% | 0.3 (0.1 to 0.9) | 0.024 |
| v1 | `--outcomes --max-edits 1` | 51% | 0.4 (0.1 to 1.3) | 0.159 |
| v1 | `--ngram 1` | 42% | 0.3 (0.1 to 0.9) | 0.024 |
| v2 | `--outcomes` | 55% | 1.7 (0.7 to 3.9) | 0.325 |
| v2 | `--outcomes --max-edits 1` | 61% | 2.1 (0.9 to 5.0) | 0.085 |
| v2 | `--ngram 1` | 56% | 1.4 (0.6 to 3.3) | 0.465 |

The `--outcomes --max-edits 1` rows were recomputed after a fix: `--max-edits` used to merge a failed call with its retry even with `--outcomes`, and no longer does. For v2 that row is the closest to the expected direction (uncovered runs failed about twice as often), but the interval still includes 1.

Restricting to runs without an injected tool fault doesn't change the picture either: v1 had 10/63 covered failures against 0/34 uncovered, and v2 had 8/82 against 1/21.

## Why: a covered path is not a checked path

In v1, 10 of the 14 failures were on a single path: `track_shipment` alone. The customer asks to track an order. The agent calls `track_shipment`, which says "in transit", and tells the customer so, even when the order was delivered or cancelled. A correct run looks the order up first.

The tracking eval takes exactly that path, so the family counts as covered. The eval passes because its order really is in transit. The eval *exercises* the path but never tests the input that breaks it.

v2 shows the same pattern: 7 of its 19 failures are the same covered `track_shipment` path. Most of the rest are on longer, rarer paths that no eval takes. That includes three of the four bad refunds, which follow from the "customers are always right" edit. That is why v2's risk ratio points the expected way, but not clearly.

So, on this agent:

- **Uncovered does not mean broken.** Antumbra's reports already say so.
- **Covered does not mean safe either.** Coverage is necessary, not sufficient. Here, the most common failure sat in a covered family.

Coverage still did its stated job. It showed which production paths no eval runs (58% of v1's traffic), and `suggest` listed them. It is not evidence that the evals check the right things.

### What changed in Antumbra because of this

Two report sections now look past "covered or not": **covered but failing in production**, which needs the per-run outcomes you already record (`--outcome` or `--labels`), and **thinly covered**, which flags busy paths covered by fewer than three eval runs. On v1 with the study's labels, the first flags `track_shipment` (10 of 12 labelled runs failed, 95% CI 55 to 95%, against a 9% average), and the second lists it with the other one-case paths.

This is in-sample: both features were designed after seeing this failure, so this run shows they work as intended, not that they predict failures. A second study, on a different agent, is the test.

## The "not yet seen" estimate held up

The report's Good-Turing estimate predicts what share of future runs will fall in families the sample hasn't shown yet. To test it, each version's 150 runs were split in half 200 times at random. Each time, the estimate from one half was compared with the share of the other half that fell in families the first half never showed.

| Agent | Mean estimate | Mean actual | Mean absolute error |
|---|---:|---:|---:|
| v1 | 23.0% | 22.7% | 6.5 points |
| v2 | 22.1% | 22.4% | 6.1 points |

On average the estimate is accurate. For a single sample of 75 runs it is typically about 6 points off, so treat it as a rough figure.

## Field tests of the reader

- **Testbed traces** (OpenInference convention, written by the testbed): every run was read and every tool call recognised. This doesn't test other tools' instrumentation, because the testbed's telemetry was written to the conventions Antumbra already reads.
- **Codex CLI's own OpenTelemetry export:** 113 traces for 2 agent turns, made up of internal spans (authentication, file reads, MCP runtime) with no tool-call spans and no known convention. Antumbra warned that no tool call was recognised, but still reported 100% coverage, and `check` passed. **This was a bug and is fixed:** the report now says coverage was not measured, and `check` fails.
- **Traceloop/OpenLLMetry:** support was added during this work, and is tested on fixtures, not yet on a real agent.
- **TRAIL** (public annotated traces): not run. The dataset needs a signed-in Hugging Face account.

## Limits

- **Small:** one agent, one kind of change (a prompt edit), 150 runs per version, 14 and 19 failures. The intervals are wide. A modest real effect in either direction would not show up.
- **Synthetic:** a made-up shop, randomly chosen requests and one kind of fault (timeouts). Real traffic has a longer tail and more varied faults.
- **One evaluator:** the same author wrote the evals, the oracle and the agent. The oracle matches phrases in the reply text. Spot checks agreed with it, but it can miss some wrong answers.
- **One eval-suite style:** happy-path evals, one per request kind. A suite with varied inputs per path could behave differently. This study can't say.

## What to do with this

- Read coverage as **"how much of production does my suite run"**, not as a failure forecast.
- For a covered family that matters, ask whether its evals vary the inputs that matter (here, the order's status), not only whether a case takes the path.
- Next studies:
  - more agents and change types (a model swap, a new tool);
  - more runs per version;
  - suites with several cases per path;
  - a public annotated dataset once access is sorted out.

## Reproducing

The agent, the oracle and the analysis live in a separate testbed repository, `antumbra-testbed`, which isn't public yet. It needs Codex CLI signed in to a ChatGPT account. The commands:

```bash
uv run study.py run v1 150 && uv run study.py evals v1 && uv run study.py label v1
uv run study.py run v2 150 && uv run study.py evals v2 && uv run study.py label v2
cd ../antumbra && uv run python ../antumbra-testbed/analyze.py
```

The study used Antumbra's default path method unless stated, with `run_families()` from the Python API.
