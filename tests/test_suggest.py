from antumbra.coverage import CoverageResult, Gap
from antumbra.report.suggest import render_suggestions


def _result(*gaps: Gap) -> CoverageResult:
    return CoverageResult(
        prod_runs=10,
        eval_runs=1,
        families=3,
        covered_families=1,
        coverage=0.5,
        ci_low=0.2,
        ci_high=0.8,
        ngram_n=2,
        method="tool-ngram-bag(n=2)",
        gaps=list(gaps),
    )


def test_failure_driven_gaps_ask_for_fault_injection_and_others_do_not() -> None:
    retry = Gap(
        family_id="f1",
        path="search > search",
        tools=["search", "search"],
        prod_runs=3,
        share=0.3,
        runs_with_errors=2,
        failing_tools=["search"],
        example_run_ids=["r1"],
    )
    plain = Gap(
        family_id="f2",
        path="lookup",
        tools=["lookup"],
        prod_runs=2,
        share=0.2,
        runs_with_errors=1,
        failing_tools=["lookup"],
        example_run_ids=["r2"],
    )

    text = render_suggestions(_result(retry, plain))

    assert "2 of 3 runs had an error in search. An input alone" in text
    assert text.count("fault injection") == 1
