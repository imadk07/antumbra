import pytest

from antumbra.report.links import check_template, trace_url


def test_run_ids_are_percent_encoded_into_the_template() -> None:
    template = check_template("https://tracing.example/t/{run_id}?view=1")

    assert trace_url(template, "a/b c?#") == "https://tracing.example/t/a%2Fb%20c%3F%23?view=1"


@pytest.mark.parametrize("bad", ["https://tracing.example/t/", "javascript:alert(1)//{run_id}"])
def test_bad_templates_are_refused(bad: str) -> None:
    with pytest.raises(ValueError):
        check_template(bad)
