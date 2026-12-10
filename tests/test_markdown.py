from antumbra.coverage import CoverageResult, Gap
from antumbra.report.markdown import render_markdown


def test_trace_names_cannot_add_links_images_html_or_cells() -> None:
    forged = "![x](https://evil.example/p.png) [click](https://evil.example) <b>hi</b> | `x`"
    gap = Gap(family_id="f", path=forged, prod_runs=1, share=1.0, example_run_ids=["r|1"])
    result = CoverageResult(
        prod_runs=1,
        eval_runs=0,
        families=1,
        covered_families=0,
        coverage=0.0,
        ci_low=0.0,
        ci_high=0.79,
        ngram_n=2,
        method="tool-ngram-bag(n=2)",
        gaps=[gap],
    )

    row = next(line for line in render_markdown(result).splitlines() if "evil" in line)

    for raw in ("![", "](", "[click]", "<b>", "`x`", "r|1"):
        assert raw not in row
    # 7 data columns means 8 unescaped pipes; the forged ones are escaped
    assert row.replace("\\|", "").count("|") == 8
