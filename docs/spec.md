# Antumbra: design spec

Status: design spec. The tool is pre-alpha. The first validation study (see section 9 and [validation.md](validation.md)) found no evidence that low coverage predicts failures; the second ([validation-2.md](validation-2.md)) found that paths uncovered before a model swap held most failures after it, largely from one failure mode.

## 1. One-line pitch

Shows which production behaviours no eval run exercises, with uncertainty, and tests whether that predicts missed regressions.

An open source command line tool for workflow agents with a small tool set. It measures behaviour shape (which tools ran, in what order, whether they failed), never content, and lists the common behaviours no test touches.

## 2. Why this exists

Eval tests are written by hand, so they cover the situations someone imagined. Production traffic contains situations nobody imagined, for example a tool timing out, the agent retrying twice, then falling back to asking the user. Teams see green evals and still ship failures. Evidence this is a widespread pain:

- A June 2026 VB Pulse survey of 157 enterprise teams found half had shipped an agent or LLM feature that passed internal evals and still caused a customer-facing failure. Only 5% fully trusted their automated evals.
- A March 2026 survey of 650 technology leaders found 78% had an agent pilot but only 14% had scaled one organisation-wide.

The tool does not judge the agent. It checks the tests: "do you have tests for what production actually does?"

## 3. Prior art and where the gap is

What exists:
- Query-level coverage. Braintrust Topics (GA June 2026) and Langfuse Topics (Nov 2026, open source) cluster production traces by intent, sentiment and issues. Fireworks published a recipe: embeddings, UMAP and HDBSCAN to sample a representative eval set. A blog post (tianpan.co, "Eval Coverage as a Production Metric") describes measuring what fraction of each production cluster the eval set covers, weighted by traffic. All of these look at what users ask, not what the agent does.
- Judge calibration. AWS Labs calibrated-agent-evaluation checks how well an LLM judge catches failures and corrects failure rates. It does not measure coverage.
- Trajectory scoring. LangChain AgentEvals, Pydantic evals and Arize trajectory evals score one trace against a reference sequence. They do not measure suite coverage.
- Agent coverage research. AgentAssay (arXiv 2603.02601) defines a coverage tuple across tool, decision-path, state, boundary and model dimensions, but measured against the agent's own design and test runs. "Testing Agentic Workflows with Structural Coverage Criteria" (arXiv 2605.26521) defines coverage over static workflow graphs. VeriGrey (arXiv 2603.17639) uses tool-call sequences as fuzzing feedback. CORE (arXiv 2509.20998) scores path correctness against expected paths.

The gap, as far as a search found: nothing compares an existing eval suite against observed production trajectories, weighted by real traffic, as a standalone tool. This rests on a handful of searches, so it is "not found", not "does not exist". Re-check before announcing it as new.

Risk: Braintrust or Langfuse could add trajectory coverage. Mitigation: be vendor neutral (OpenTelemetry in), be rigorous (statistics and validation), and publish the validation study.

## 4. Goals, non-goals, anti-goals

Goals
- Read production traces and eval traces in a standard format and compute trajectory coverage with uncertainty.
- Report the largest uncovered behaviour families, with real example runs.
- Be usable in CI as a pass or fail gate.
- Publish an honest experiment testing whether low coverage predicts real failures.

Non-goals (v0.1)
- Not a tracing platform or dashboard product.
- Not an LLM judge or a correctness scorer.
- No automatic test generation (a draft export is a later feature).
- No hosted service.

Anti-goals (would be a failure even if it technically works)
- A coverage number that looks precise but is not statistically sound.
- Claiming that uncovered means broken. Uncovered only means unchecked.
- Leaking real user text from production traces into reports or exports.

## 5. User story

Priya is an AI engineer with a LangGraph support agent, 150 eval cases and CI that runs them. Evals are green but support keeps reporting odd agent behaviour.

1. `pip install antumbra`, then `antumbra init` to point at production traces and eval traces (or have it record traces while running her eval suite).
2. `antumbra analyze --prod traces/prod/ --evals traces/evals/`
3. She reads a summary:
```
Production runs: 8,412    Eval runs: 150
Path families found: 37
Trajectory coverage: 58% (95% CI 54 to 62%)
Biggest gaps (share of production traffic, 0 eval cases):
  1. 14%  lookup_order > timeout > retry > timeout > ask_user
  2.  9%  search_kb > empty > search_web > summarise
  3.  6%  runs longer than 10 steps
```
4. She opens the HTML report and sees three real example runs for each gap.
5. She writes new eval cases for the top gaps.
6. She adds `antumbra check --min-coverage 0.60` to CI so coverage cannot silently fall.
7. Later runs show a coverage trend, so a model provider update that shifts behaviour is visible.

## 6. Key concepts

- Run: one execution of the agent from user request to final response.
- Step: one event in a run: model call, tool call, tool result, retry, handoff, error.
- Path: the run reduced to an ordered list of abstract steps, with text and argument values removed. Example: `lookup_order > timeout > lookup_order > timeout > ask_user`.
- Path family: a group of paths treated as the same behaviour.
- Coverage: the share of production traffic that falls in path families which have at least one matching eval run.

## 7. Functionality (building blocks)

| Block | Responsibility |
|---|---|
| Trace reader | Load OpenTelemetry traces (OpenInference and GenAI semantic conventions) into one internal run and step model. Later: Langfuse and LangSmith exports. |
| Path builder | Turn each run into an abstract path. Detail level is configurable (see section 8). |
| Path comparer | Decide when two paths are the same behaviour and group them into families. |
| Coverage calculator | Traffic-weighted coverage with confidence intervals. |
| Reporter | Terminal summary, static HTML report with example runs, JSON output. |
| CI check | Exit code against a threshold, and against newly appeared large uncovered families. |
| Snapshot store | Save each analysis so trends can be shown. |
| Exporter (later) | Draft eval cases from uncovered families, structure only, with redaction. |

## 8. Approaches considered

Decision 1: how to represent and compare a path.

A. Tool-name n-grams. Each run becomes a bag of n-grams of tool names. Simple, fast, easy to explain. Loses outcome information such as success versus timeout.
B. Abstracted step sequence with outcome labels, grouped by edit distance and clustering (HDBSCAN or hierarchical). Keeps structure and outcomes, still explainable to a user. More tuning needed.
C. Learned sequence embeddings. Possibly the best grouping, but harder to explain and harder to trust as a CI gate.

Build B, ship A as the baseline to compare against, and treat C as a later experiment. Reason: explainable families matter for a tool people act on, and comparing A, B and C is itself a useful result for the write-up.

Decision 2: how to compute coverage statistics.

- Simple weighted share of covered production runs. Coverage is a binomial proportion, so the confidence interval is a Wilson score interval. Unlike a bootstrap, it stays honest with few runs or coverage near 0% or 100%.
- Add an estimate of the probability mass of path families not yet seen at all, using a Good-Turing style estimator, so the report can say "an estimated X% of behaviour has not appeared in the sample yet". This is untested and needs validating.

Start with the Wilson interval, add the unseen-mass estimate once the core works.

Decision 3: what to build first.

One thin end-to-end slice first (read traces, build paths with option A, compute coverage, print the terminal summary), then swap in option B, then the HTML report, then the CI check. Do not build the exporter or trend view before the validation experiment.

Decision 4: stack. Python 3.11+, pydantic for the data model, scikit-learn and hdbscan for clustering, typer for the CLI, jinja2 for the HTML report, pytest for tests, uv or pip for packaging.

Decision 5: first input format. OTLP/JSON as written by the OpenTelemetry Collector file exporter (resourceSpans > scopeSpans > spans), reading both OpenInference and GenAI semantic-convention attributes.

## 9. Validation plan (the part that makes it more than a script)

Claim to test: low coverage on a path family predicts a higher failure rate when the agent changes.

- Build two or three small agents (for example a support agent and a research agent) with several tools.
- Generate production-like traces by running them on varied tasks with injected faults: tool timeouts, empty results, malformed outputs.
- Write an eval suite that deliberately covers only some behaviours.
- Run antumbra, then make agent changes (prompt tweak, model swap) and measure whether failures concentrate in uncovered families.
- Also test on public annotated trace sets where possible: TRAIL (148 annotated OpenTelemetry traces), AgentRx (115 annotated failed trajectories), Who&When (127 failure logs). These are small and mostly benchmark tasks, so they test the reader and failure labels but are weak proxies for real production traffic.
- Compare path representations A, B and C on the same data.

Report the result honestly even if coverage turns out only weakly predictive.

First results: [validation.md](validation.md). On one support agent (300 runs, a prompt change), failures did not concentrate in uncovered families; the most common failure was on a covered path whose eval never tried the breaking input. The Good-Turing unseen estimate matched held-out data on average.

### Kill criteria (set December 2026, before the studies they judge)

Each one is checked in a pre-registered study and published whichever way it comes out. Meeting one means the claim it guards is dropped from the README, not quietly reworded.

1. **Grouping does not recover known structure.** On the planted-gap benchmark, with 20% of runs perturbed by one inserted, dropped or swapped step, fewer than 80% of planted families are recovered under the default settings or the settings `antumbra doctor` recommends. A planted family is recovered when at least 80% of its runs fall in one found family that no other planted family dominates. If met: drop "path families" as a claim about agent behaviour and present the tool as a path inventory.
2. **No link to missed regressions.** In two further pre-registered studies of an agent change, at least one on a real agent, the 95% confidence interval of the risk ratio (failure rate on paths uncovered before the change over the rate on covered paths) includes 1 in both. If met: drop "tests whether that predicts missed regressions" from the pitch.
3. **The number depends on the settings more than on the evals.** On the planted-gap benchmark, the spread of coverage across the standard path settings exceeds 20 percentage points at 20% noise. If met: stop reporting a single headline number and report the range first.

A third study ([validation-3.md](validation-3.md)) tested counting only evals whose checks catch injected faults: weak checks caught none, but "verified" coverage did not separate failures better than plain coverage.

Kill criteria 1 and 3 were judged on the [planted-gap benchmark](benchmark.md): criterion 1 was met by v0.1's default settings (about half the planted families recovered at 20% noise), criterion 3 was not (8 points of spread). The claim it guards was dropped from the README, and `doctor` was changed afterwards to recommend the setting that recovers them.

## 10. Risks and open questions

- Synthetic traces may not resemble real production. Mitigation: use public sets and, if possible, one real agent in production use.
- Choosing the path detail level is subtle: too detailed and nothing matches, too coarse and everything matches. It is a core experiment, not an afterthought.
- Production traces contain user data. v0.1 reads and reports structure only, and the report must not print raw text unless explicitly enabled.
- Platform competition (section 3).
- Validation study timing: v0.1 ships first, clearly labelled unvalidated. The study follows.
- License: Apache-2.0.

## 11. References

- VB Pulse, enterprise AI evaluation gap, June 2026 (venturebeat.com).
- AI Accelerator Institute, "AI agents keep breaking in production" (March 2026 survey figures).
- AgentAssay, arXiv 2603.02601.
- Testing Agentic Workflows with Structural Coverage Criteria, arXiv 2605.26521.
- VeriGrey, arXiv 2603.17639.
- CORE: Full-Path Evaluation of LLM Agents, arXiv 2509.20998.
- AgentRx, arXiv 2602.02475 (Microsoft Research).
- TRAIL, arXiv 2505.08638.
- Braintrust Topics (braintrust.dev/blog/topics-ga), Langfuse Topics (langfuse.com/blog/introducing-topics).
- Fireworks, "Turning production logs into evaluation datasets".
- AWS Labs calibrated-agent-evaluation (awslabs.github.io/calibrated-agent-evaluation).
- tianpan.co, "Eval Coverage as a Production Metric" (April 2026).
