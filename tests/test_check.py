import pytest
from helpers import make_run

from antumbra.check import run_check
from antumbra.coverage import compute_coverage
from antumbra.paths import ToolNames

EVALS = [make_run("e0", ["a"])]


def coverage(covered: int, uncovered: dict[str, int], n: int = 2):
    prod = [make_run(f"c{i}", ["a"]) for i in range(covered)]
    for tool, count in uncovered.items():
        prod += [make_run(f"{tool}{i}", [tool]) for i in range(count)]
    return compute_coverage(prod, EVALS, ngram_n=n, top=100)


def test_min_coverage_threshold() -> None:
    result = coverage(6, {"b": 4})

    assert run_check(result, min_coverage=0.6).passed
    failed = run_check(result, min_coverage=0.61)
    assert not failed.passed
    assert failed.failures == ["Coverage 60.0% is below the minimum 61.0%."]


def test_min_common_coverage_ignores_one_off_paths() -> None:
    result = coverage(6, {"b": 2, "c": 1, "d": 1})  # c and d are one-offs

    assert result.coverage == pytest.approx(0.6)
    assert run_check(result, min_common_coverage=0.75).passed  # 6 of 8 common runs
    failed = run_check(result, min_common_coverage=0.8)
    assert failed.failures == ["Common-path coverage 75.0% is below the minimum 80.0%."]
    assert not run_check(coverage(0, {"b": 1}), min_common_coverage=0.1).passed


def test_baseline_drop_and_new_gaps() -> None:
    before = coverage(8, {"b": 2})
    after = coverage(7, {"b": 2, "c": 1})

    assert run_check(after, baseline=before, max_drop=0.1).passed
    assert not run_check(after, baseline=before, max_drop=0.05).passed
    new_gap = run_check(after, baseline=before, max_drop=1, max_new_gap=0.05)
    assert new_gap.failures == [
        "New uncovered family c holds 10.0% of production traffic (limit 5.0%)."
    ]
    # b was already uncovered in the baseline, so it is not new even though it is large
    assert run_check(after, baseline=before, max_drop=1, max_new_gap=0.15).passed


def test_check_refuses_unusable_settings() -> None:
    result = coverage(1, {})
    with pytest.raises(ValueError, match="--min-coverage"):
        run_check(result)
    with pytest.raises(ValueError, match="same --ngram"):
        run_check(result, baseline=coverage(1, {}, n=1))
    with pytest.raises(ValueError, match="same --group-by"):
        run_check(
            result, min_coverage=0, baseline=result.model_copy(update={"run_unit": "session"})
        )


def test_baseline_with_other_tool_rules_is_refused() -> None:
    prod = [make_run("p0", ["a"])]
    renamed = compute_coverage(prod, EVALS, tool_names=ToolNames(rename=(("c", "d"),)))

    with pytest.raises(ValueError, match="--rename-tool"):
        run_check(compute_coverage(prod, EVALS), baseline=renamed)


def test_unmeasured_coverage_fails_the_gate_instead_of_passing_at_100_percent() -> None:
    result = compute_coverage([make_run("p0", [])], [make_run("e0", [])])

    assert result.coverage == 1.0 and not result.measured
    outcome = run_check(result, min_coverage=0.5)
    assert not outcome.passed
    assert "not measured" in outcome.failures[0]
