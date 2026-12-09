from antumbra.coverage import CoverageResult
from antumbra.report.terminal import render_summary


def coverage_line(coverage: float, low: float, high: float) -> str:
    result = CoverageResult(
        prod_runs=100_000,
        eval_runs=40,
        families=8,
        covered_families=5,
        coverage=coverage,
        ci_low=low,
        ci_high=high,
        ngram_n=2,
        method="tool-ngram-bag(n=2)",
        gaps=[],
    )
    return render_summary(result).splitlines()[2]


def test_interval_uses_a_decimal_only_when_whole_percents_would_hide_it() -> None:
    assert coverage_line(0.64, 0.57, 0.70) == "Trajectory coverage: 64% (95% CI 57 to 70%)"
    assert coverage_line(0.6812, 0.6783, 0.6841) == (
        "Trajectory coverage: 68.1% (95% CI 67.8 to 68.4%)"
    )
