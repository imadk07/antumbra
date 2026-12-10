import pytest
from helpers import make_run

from antumbra.coverage import compute_coverage, run_families
from antumbra.model import Run
from antumbra.paths import ToolNames


def test_hand_worked_example() -> None:
    prod = (
        [make_run(f"a{i}", ["lookup_order", "ask_user"]) for i in range(6)]
        + [make_run(f"b{i}", ["lookup_order", "lookup_order", "ask_user"]) for i in range(3)]
        + [make_run("c0", [])]
    )
    evals = [make_run(f"e{i}", ["lookup_order", "ask_user"]) for i in range(2)]

    result = compute_coverage(prod, evals)

    assert result.prod_runs == 10
    assert result.eval_runs == 2
    assert result.coverage == pytest.approx(0.6)
    assert result.families == 3
    assert result.covered_families == 1
    assert [g.path for g in result.gaps] == ["lookup_order > lookup_order > ask_user", "(no tools)"]
    assert [g.share for g in result.gaps] == pytest.approx([0.3, 0.1])
    assert result.gaps[0].example_run_ids == ["b0", "b1", "b2"]
    # Wilson score interval for 6/10
    assert result.ci_low == pytest.approx(0.3127, abs=1e-4)
    assert result.ci_high == pytest.approx(0.8318, abs=1e-4)
    assert result.ci_method == "wilson"
    assert result.method == "tool-ngram-bag(n=2)"
    # Collapsing repeats or merging near paths folds b into a: 60% becomes 90%, worth a warning.
    assert result.settings_range is not None
    assert (result.settings_range.low, result.settings_range.high) == pytest.approx((0.6, 0.9))
    moved = {v.setting for v in result.settings_range.variants if v.coverage != result.coverage}
    assert moved == {"--collapse-repeats", "--max-edits 1"}
    assert len(result.warnings) == 1 and "from 60% to 90%" in result.warnings[0]
    # common families: a (6 runs) and b (3); c is a one-off. Good-Turing: 1 singleton / 10 runs
    assert result.common is not None
    assert (result.common.families, result.common.runs) == (2, 9)
    assert result.common.coverage == pytest.approx(6 / 9)
    assert result.unseen_estimate == pytest.approx(0.1)
    # raising min_share to 50% leaves only a, which is covered
    strict = compute_coverage(prod, evals, min_share=0.5).common
    assert strict is not None and (strict.runs, strict.coverage) == (6, 1.0)


def test_evals_equal_prod_is_full_coverage() -> None:
    prod = [make_run(f"p{i}", ["a", "b"][: i % 3]) for i in range(30)]
    evals = [make_run(f"e{i}", ["a", "b"][: i % 3]) for i in range(30)]

    result = compute_coverage(prod, evals)

    assert result.coverage == 1.0
    assert result.gaps == []
    # 30 of 30 covered still leaves real uncertainty: the interval must not collapse.
    assert result.ci_high == pytest.approx(1.0)
    assert result.ci_low == pytest.approx(0.8865, abs=1e-4)


def test_small_sample_interval_is_wide() -> None:
    result = compute_coverage([make_run("p0", ["a"])], [make_run("e0", ["a"])])

    assert result.coverage == 1.0
    assert result.ci_low < 0.25


def test_ci_width_reasonable() -> None:
    prod = [make_run(f"c{i}", ["covered"]) for i in range(580)] + [
        make_run(f"u{i}", ["uncovered"]) for i in range(420)
    ]
    evals = [make_run("e0", ["covered"])]

    result = compute_coverage(prod, evals)

    assert result.coverage == pytest.approx(0.58)
    # binomial SE ~ 0.0156, so a 95% interval is roughly 0.061 wide
    assert 0.04 < result.ci_high - result.ci_low < 0.08


def test_empty_prod_raises() -> None:
    with pytest.raises(ValueError, match="no production runs"):
        compute_coverage([], [make_run("e0", ["a"])])


def test_warns_when_no_tool_spans_recognised() -> None:
    # e.g. traces in a convention antumbra does not read: every run looks tool-less
    prod = [make_run(f"p{i}", []) for i in range(5)]
    evals = [make_run("e0", [])]

    result = compute_coverage(prod, evals)

    assert len(result.warnings) == 2
    assert "production" in result.warnings[0]
    assert "eval" in result.warnings[1]
    assert "openinference.span.kind" in result.warnings[0]


def test_no_eval_runs_warns_instead_of_silently_reporting_zero() -> None:
    result = compute_coverage([make_run("p1", ["a"])], [])

    assert result.coverage == 0
    assert any("No eval runs" in w for w in result.warnings)


def test_families_carry_stable_ids_error_counts_and_eval_only_families() -> None:
    failing = make_run("p0", ["a", "a"])
    failing = failing.model_copy(
        update={
            "steps": (*failing.steps[:-1], failing.steps[-1].model_copy(update={"status": "error"}))
        }
    )
    prod = [failing, make_run("p1", ["a", "a"]), make_run("p2", ["b"])]
    evals = [make_run("e0", ["b"]), make_run("e1", ["c"]), make_run("e2", ["c"])]

    result = compute_coverage(prod, evals)
    again = compute_coverage(list(reversed(prod)), evals)

    (gap,) = result.gaps
    assert (gap.path, gap.prod_runs, gap.runs_with_errors) == ("a > a", 2, 1)
    assert gap.failing_tools == ["a"]
    assert gap.family_id == again.gaps[0].family_id
    assert gap.family_id != compute_coverage(prod, evals, ngram_n=1).gaps[0].family_id
    assert [(f.path, f.eval_runs) for f in result.eval_only] == [("c", 2)]


def test_ignoring_every_tool_says_so_instead_of_blaming_the_conventions() -> None:
    result = compute_coverage(
        [make_run("p0", ["a"])], [make_run("e0", ["a"])], tool_names=ToolNames(ignore=("*",))
    )

    assert result.warnings[0].startswith("--ignore-tool removed every production tool")


def test_max_edits_merges_near_paths_into_the_largest_family_without_chaining() -> None:
    prod = (
        [make_run(f"a{i}", ["a", "b"]) for i in range(5)]
        + [make_run(f"b{i}", ["a", "b", "b"]) for i in range(2)]
        + [make_run("c0", ["a", "b", "b", "b"])]  # 2 edits from a > b: its own family
    )
    evals = [make_run("e0", ["a", "b", "b"]), make_run("e1", ["x", "y", "z"])]

    exact = compute_coverage(prod, evals)
    near = compute_coverage(prod, evals, max_edits=1)

    assert (exact.families, exact.coverage) == (3, 2 / 8)
    assert (near.families, near.coverage) == (2, 7 / 8)
    assert [g.path for g in near.gaps] == ["a > b > b > b"]
    assert [f.path for f in near.eval_only] == ["x > y > z"]
    assert near.method == "tool-ngram-bag(n=2, max-edits=1)"
    by_run = {r.run_id: r.covered for r in run_families(prod, evals, max_edits=1)}
    assert sum(by_run.values()) == 7 and not by_run["c0"]


def test_gap_stability_separates_a_real_gap_from_one_off_noise() -> None:
    prod = [make_run(f"big{i}", ["refund"]) for i in range(40)] + [
        make_run(f"one{i}", ["search"] * (i + 2)) for i in range(8)
    ]

    result = compute_coverage(prod, [], top=3)

    big, *one_offs = result.gaps
    assert big.path == "refund" and big.stability == 1.0
    # Eight one-off families compete for two places: each keeps its place far less often.
    assert all(g.stability is not None and g.stability < 0.5 for g in one_offs)
    # Same input, same answer: the resampling is seeded.
    assert compute_coverage(prod, [], top=3).gaps == result.gaps


def test_covered_paths_that_fail_in_production_and_thin_coverage_are_flagged() -> None:
    def runs(prefix: str, tools: list[str], n: int, failures: int) -> list[Run]:
        return [
            make_run(f"{prefix}{i}", tools).model_copy(update={"failed": i < failures})
            for i in range(n)
        ]

    prod = (
        runs("track", ["track"], 10, 6)  # covered by one eval, fails 6 of 10
        + runs("lookup", ["lookup"], 30, 1)  # covered by three evals, fails at about average
        + runs("refund", ["refund"], 10, 1)  # uncovered
    )
    evals = [make_run("e0", ["track"])] + [make_run(f"e{i}", ["lookup"]) for i in range(1, 4)]

    result = compute_coverage(prod, evals)

    assert (result.labelled_runs, result.failed_runs) == (50, 8)
    (failing,) = result.covered_failing
    assert (failing.path, failing.failed_runs, failing.labelled_runs) == ("track", 6, 10)
    assert failing.failure_ci_low is not None and failing.failure_ci_low > 8 / 50
    assert failing.example_run_ids == ["track0", "track1", "track2"]  # failed runs first
    # Thin: 5%+ of traffic and fewer than 3 eval runs. lookup has three, so it is not thin.
    assert [f.path for f in result.thin] == ["track"]
    assert [(g.path, g.failed_runs) for g in result.gaps] == [("refund", 1)]


def test_failing_eval_runs_do_not_count_as_coverage_even_after_merging() -> None:
    prod = [make_run(f"a{i}", ["search", "answer"]) for i in range(4)] + [
        make_run(f"b{i}", ["lookup"]) for i in range(2)
    ]
    passing = make_run("e-pass", ["lookup"])
    failing = make_run("e-fail", ["search", "answer"]).model_copy(update={"failed": True})

    result = compute_coverage(prod, [passing, failing])
    merged = compute_coverage(prod, [passing, failing], max_edits=1)

    assert result.coverage == pytest.approx(2 / 6)
    assert result.failed_eval_runs == 1
    assert [(g.path, g.failing_eval_runs) for g in result.gaps] == [("search > answer", 1)]
    assert {r.run_id: r.covered for r in run_families(prod, [passing, failing])}["a0"] is False
    # A near path merged with the failing eval's path still finds it.
    near = compute_coverage(
        prod, [make_run("e", ["search"]).model_copy(update={"failed": True})], max_edits=1
    )
    assert near.gaps[0].failing_eval_runs == 1 and near.coverage == 0.0
    assert merged.coverage == pytest.approx(2 / 6)
    everything_failed = compute_coverage(prod, [failing])
    assert "Every eval run failed" in " ".join(everything_failed.warnings)


def test_risky_paths_get_their_own_coverage_and_always_make_the_gap_list() -> None:
    # Harmless traffic hides one uncovered refund path at 2% of traffic.
    prod = (
        [make_run(f"faq{i}", ["search_kb"]) for i in range(85)]
        + [make_run(f"ord{i}", ["lookup_order"]) for i in range(8)]
        + [make_run(f"esc{i}", ["escalate"]) for i in range(5)]
        + [
            make_run(f"ref{i}", ["lookup_order", "issue_refund"], failed=frozenset({1}))
            for i in range(2)
        ]
    )
    evals = [make_run("e0", ["search_kb"]), make_run("e1", ["lookup_order"])]

    result = compute_coverage(prod, evals, top=1, outcomes=True, risky_tools=["*refund*"])

    assert result.coverage == pytest.approx(0.93)
    assert result.risky is not None
    assert (result.risky.runs, result.risky.coverage, result.risky.uncovered_families) == (2, 0, 1)
    # top=1 lists only the larger escalate gap; the risky gap is listed regardless,
    # and the error mark on issue_refund does not stop the glob from matching.
    assert [(g.path, g.risky) for g in result.gaps] == [
        ("escalate", False),
        ("lookup_order > issue_refund (error)", True),
    ]


def test_repeated_eval_cases_give_expected_coverage_and_flag_paths_reached_by_chance() -> None:
    prod = [make_run(f"x{i}", ["lookup", "refund"]) for i in range(50)] + [
        make_run(f"y{i}", ["lookup", "escalate"]) for i in range(50)
    ]

    def case(run_id: str, tools: list[str], name: str, *, failed: bool = False) -> Run:
        return make_run(run_id, tools).model_copy(update={"case": name, "failed": failed})

    evals = [
        # Case a takes the refund path in half its runs; case b always escalates, but one of
        # its two runs failed, so it reaches escalate half the time too.
        case("a1", ["lookup", "refund"], "a"),
        case("a2", ["lookup", "refund"], "a"),
        case("a3", ["lookup", "escalate"], "a"),
        case("a4", ["lookup", "escalate"], "a"),
        case("b1", ["lookup", "escalate"], "b"),
        case("b2", ["lookup", "escalate"], "b", failed=True),
    ]

    result = compute_coverage(prod, evals)

    assert result.coverage == 1.0  # every path was taken by some passing eval run
    assert result.repeats is not None
    # refund: 1 - (1 - 2/4) = 0.5; escalate: 1 - (1 - 2/4)(1 - 1/2) = 0.75
    assert result.repeats.expected_coverage == pytest.approx((50 * 0.5 + 50 * 0.75) / 100)
    assert [(f.path, f.probability) for f in result.repeats.flaky] == [
        ("lookup > escalate", 0.75),
        ("lookup > refund", 0.5),
    ]
    assert compute_coverage(prod, evals[:1]).repeats is None  # no case ran twice
