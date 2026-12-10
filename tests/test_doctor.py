import random

from helpers import make_run

from antumbra.coverage import compute_coverage
from antumbra.doctor import diagnose


def test_recommends_settings_from_what_the_traces_show() -> None:
    retried = frozenset({0})
    prod = (
        [make_run(f"ok{i}", ["search_v1", "answer"]) for i in range(6)]
        + [
            make_run(f"retry{i}", ["search_v1", "search_v1", "answer"], failed=retried)
            for i in range(4)
        ]
        + [make_run(f"new{i}", ["search_v2", "answer"]) for i in range(2)]
    )
    evals = [make_run("e0", ["search_v1", "answer"])]

    d = diagnose(prod, evals)

    options = [rec.option for rec in d.recommendations]
    assert options[0] == "--outcomes"  # 4 of 12 runs retry a failed call
    assert "--rename-tool 'search_v1=search' --rename-tool 'search_v2=search'" in options
    assert "--collapse-repeats" not in options  # no working tool is called twice in a row
    assert d.runs_retrying_after_error == 4 and d.runs_repeating_a_tool == 0
    assert d.tools_no_eval_calls == ["search_v2"]
    # Merging repeats or near paths folds the failed retries into the happy path (50% -> 83%);
    # the note says so, and with --outcomes --max-edits no longer merges them.
    assert len(d.notes) == 1 and d.notes[0].endswith("it gives 50%.")
    merged = compute_coverage(prod, evals, max_edits=1).coverage
    kept_apart = compute_coverage(prod, evals, max_edits=1, outcomes=True).coverage
    assert (merged, kept_apart) == (10 / 12, 6 / 12)


def test_warns_when_paths_do_not_repeat() -> None:
    # Each run takes its own long path, as an open-ended coding agent would.
    rng = random.Random(0)
    tools = ["read", "edit", "run", "grep", "write", "plan", "search", "test"]
    prod = [make_run(f"r{i}", rng.choices(tools, k=8)) for i in range(30)]

    d = diagnose(prod, [make_run("e0", ["read", "edit"])])

    assert any("open-ended agent" in note for note in d.notes)


def test_recommends_merging_rare_paths_one_step_from_a_common_path() -> None:
    # 90 runs on one path; 10 rare variants with one extra call each, which exact families
    # would count as ten separate uncovered behaviours.
    prod = [make_run(f"c{i}", ["lookup", "refund", "notify"]) for i in range(90)] + [
        make_run(f"v{i}", ["lookup", f"extra_{i}", "refund", "notify"]) for i in range(10)
    ]
    d = diagnose(prod, [make_run("e0", ["lookup", "refund", "notify"])])
    assert d.near_common_runs == 10
    assert "--max-edits 1" in [rec.option for rec in d.recommendations]
