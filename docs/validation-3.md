# Validation study 3: do evals with checks that catch faults make coverage mean more?

**Result: no.** Counting a path as covered only when its eval case has a check that catches an injected fault cut coverage from about 67% to 15 to 24%, and did not separate production failures any better: runs on covered-but-unverified paths failed no more often than runs on verified ones, in either version. The study was pre-registered before any run, and is small.

## Why this study

Coverage counts a path as covered when an eval run takes it, however weak that eval's check is. Code coverage has the same flaw: Inozemtseva and Holmes (ICSE 2014) found coverage only weakly related to test-suite effectiveness once suite size is controlled for. The standard fix is mutation testing: a test only counts if it fails when you break something. Here that means injecting tool faults into each eval case and checking whether its own check notices.

## Setup

- **Agent and data:** study 2's helpdesk agent on its first model, its 150 production runs per version (before and after a model swap) with oracle labels, and its 14 eval cases. Coverage uses passing eval runs only.
- **Checks, assigned before any run:** real suites mix strong and weak checks. The 7 cases at even positions got a **strong** check, study 2's oracle; the 7 at odd positions got a **weak** check of the kind teams often write: a non-empty reply after at least one tool call.
- **Mutation runs:** each case ran 3 more times with tool calls failing at rate 0.5 (timeouts, empty and malformed results). 42 runs, none dropped.
- **Fault-sensitive case:** its own check failed on at least one mutation run in which a fault actually hit a tool call. **Verified paths:** those a passing clean run of a fault-sensitive case takes.

Pre-registration, code and per-case results: `study3/PREREGISTRATION.md`, `study3.py`, `analyze3.py` and `study3/results.md` in the testbed repository.

## Results

**3 of 14 cases were fault-sensitive**, all with strong checks (a password reset, VPN and MFA). No weak check failed on any faulted run. 17 of the 42 mutation runs had no fault hit a tool call, since many cases make only one or two calls.

| | Plain coverage | Verified coverage |
|---|---|---|
| Before the model swap | 68% | 15% |
| After the model swap | 66% | 24% |

Pre-registered test (risk ratio with 95% CI, two-sided Fisher p):

| Version | Covered, unverified | Verified | Risk ratio | p | Verdict |
|---|---|---|---|---|---|
| Before the swap | 10/80 failed (12%) | 3/22 (14%) | 0.9 (0.3 to 3.0) | 1.00 | not supported |
| After the swap | 0/63 (0%) | 1/36 (3%) | 0.2 (0.0 to 4.6) | 0.36 | not supported |

## What this means

- **Weak checks are invisible to coverage, and this measures it.** Half the suite's cases had checks that passed through every injected fault. Plain coverage counted their paths exactly like the strong cases' paths.
- **But "verified" did not predict failures better here.** Covered paths were already rarely failing (after the swap, 1 failure in 99 covered runs), so there was little left to separate. Study 2 already found that nearly all failures sat on paths no eval covered.
- **A strong check that does not fail under faults is not always weak.** In 3 of the 7 strong cases, faults hit tool calls but the oracle passed every run, so the agent still did the right thing, for example by retrying or handing off; the seventh strong case had no faulted run. Mutation testing an agent mixes two things: how strict the check is, and how robust the agent is. A cleaner design would inject faults the agent cannot recover from, such as a wrong account state, so a correct check must fail.

No Antumbra change follows from this result. A team that wants verified coverage can already get it: pass only the eval runs of fault-sensitive cases as `--evals`, or mark the others failed with `--eval-labels`.

## Limits

- 14 eval cases, 3 mutation runs each, one agent, one model swap.
- Check strength was assigned by position, not chosen as a team would.
- Faults were random, so some cases were barely exercised (one case had no faulted run at all).
