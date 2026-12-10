import json
from pathlib import Path

from typer.testing import CliRunner

from antumbra import synth
from antumbra.cli import app
from antumbra.coverage import CoverageResult

FIXTURES = Path(__file__).parent / "fixtures"
DEMO = FIXTURES / "demo"
runner = CliRunner()


def analyze(*extra: str, prod: Path = DEMO / "prod", evals: Path = DEMO / "evals"):
    return runner.invoke(app, ["analyze", "--prod", str(prod), "--evals", str(evals), *extra])


def test_analyze_demo_fixtures() -> None:
    result = analyze()

    assert result.exit_code == 0, result.output
    lines = result.stdout.splitlines()
    assert lines[0] == "Production runs: 200    Eval runs: 10"
    assert lines[1] == "Path families found: 8 (5 covered by evals)"
    # 72 of 200 runs fall in the 3 families the evals leave out: 27 + 26 + 19.
    assert lines[2] == "Trajectory coverage: 64% (95% CI 57 to 70%)"
    assert lines[3].startswith("Common paths coverage: 64% (95% CI 57 to 70%), 200 runs")
    assert lines[4].startswith("Not yet seen: an estimated 0% of production runs")
    assert lines[5] == "Across path settings: 64% to 90% (--max-edits 1 moves it most, to 90%)"
    assert lines[7:10:2] + lines[11:12] == [
        "  1. 14%  lookup_order > lookup_order > ask_user",
        "  2. 13%  search_kb > search_web > summarise",
        "  3. 10%  search_kb > search_kb > search_web > summarise",
    ]
    assert lines[8].startswith("          27 runs, 27 with an error span. Examples: prod-")
    assert lines[-1].endswith("Uncovered means unchecked, not broken.")

    as_json = analyze("--format", "json")
    assert as_json.exit_code == 0
    parsed = CoverageResult.model_validate_json(as_json.stdout)
    assert parsed.coverage == 0.64
    assert [g.prod_runs for g in parsed.gaps] == [27, 26, 19]

    for output in (result.output, as_json.output):
        assert "SECRET_USER_TEXT" not in output
    # A 26-point spread across path settings is worth a warning, on stderr only.
    assert result.stderr.startswith("warning: Coverage ranges from 64% to 90%")


def test_analyze_warns_on_stderr_when_no_tools_recognised(tmp_path: Path) -> None:
    # A tool span in a convention antumbra does not read.
    span = synth.span(
        "t1", "s1", "lookup_order", start_ns=0, end_ns=1, attrs={"langsmith.span.kind": "tool"}
    )
    (tmp_path / "t.json").write_text(json.dumps(synth.request([span])))

    result = analyze(prod=tmp_path, evals=tmp_path)

    assert result.exit_code == 0
    assert "warning: No tool or retriever spans found in production traces" in result.stderr


def test_analyze_bad_input_exits_2() -> None:
    missing = analyze(prod=Path("/nonexistent/traces"))
    assert missing.exit_code == 2
    assert "/nonexistent/traces" in missing.stderr

    malformed = analyze(prod=FIXTURES / "otlp" / "malformed.jsonl")
    assert malformed.exit_code == 2
    assert "malformed.jsonl:2" in malformed.stderr


def test_crash_prints_no_trace_content(tmp_path: Path) -> None:
    good = json.dumps(synth.request(synth.run_spans("t1", ["lookup_order"])))
    deep = "[" * 100_000 + "]" * 100_000
    (tmp_path / "t.jsonl").write_text(good + "\n" + deep + "\n")

    result = analyze(prod=tmp_path, evals=tmp_path)

    assert result.exit_code == 2
    assert "t.jsonl:2" in result.stderr
    assert "SECRET_USER_TEXT" not in result.stderr
    assert "Traceback" not in result.stderr


def test_check_exit_codes_at_the_threshold(tmp_path: Path) -> None:
    # The demo fixtures have exactly 64% coverage.
    saved = tmp_path / "base.json"
    passed = runner.invoke(
        app,
        [
            "check",
            "--prod",
            str(DEMO / "prod"),
            "--evals",
            str(DEMO / "evals"),
            "--min-coverage",
            "0.64",
            "--save",
            str(saved),
        ],
    )
    failed = runner.invoke(
        app,
        [
            "check",
            "--prod",
            str(DEMO / "prod"),
            "--evals",
            str(DEMO / "evals"),
            "--min-coverage",
            "0.65",
        ],
    )

    assert passed.exit_code == 0, passed.output
    assert passed.output.rstrip().endswith("Coverage check passed.")
    assert failed.exit_code == 1
    assert "Coverage 64.0% is below the minimum 65.0%" in failed.output
    assert CoverageResult.model_validate_json(saved.read_text()).coverage == 0.64


def test_reads_evals_from_stdin() -> None:
    evals = (DEMO / "evals" / "traces.jsonl").read_text()

    result = runner.invoke(
        app, ["analyze", "--prod", str(DEMO / "prod"), "--evals", "-"], input=evals
    )

    assert result.exit_code == 0, result.output
    assert result.stdout.splitlines()[0] == "Production runs: 200    Eval runs: 10"


def test_suggest_lists_gaps_as_tool_sequences_without_trace_text() -> None:
    result = runner.invoke(
        app,
        [
            "suggest",
            "--prod",
            str(DEMO / "prod"),
            "--evals",
            str(DEMO / "evals"),
            "--format",
            "json",
            "--top",
            "1",
        ],
    )

    assert result.exit_code == 0, result.output
    (case,) = [c for c in json.loads(result.stdout) if c["kind"] == "uncovered"]
    assert case["tools"] == ["lookup_order", "lookup_order", "ask_user"]
    assert case["prod_runs"] == 27
    assert "SECRET_USER_TEXT" not in result.output


def test_labels_file_sets_outcomes_and_warns_about_unknown_run_ids(tmp_path: Path) -> None:
    labels = tmp_path / "labels.jsonl"
    labels.write_text(
        '{"run_id": "prod-00004", "failed": true}\n'
        '{"run_id": "prod-00005", "failed": false}\n'
        '{"run_id": "no-such-run", "failed": true}\n'
    )

    result = analyze("--labels", str(labels), "--format", "json")

    assert result.exit_code == 0, result.output
    parsed = CoverageResult.model_validate_json(result.stdout)
    assert (parsed.labelled_runs, parsed.failed_runs) == (2, 1)
    assert "warning: 1 label name no production run" in result.stderr
    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"run_id": "prod-00004", "failed": "SECRET_USER_TEXT"}\n')
    refused = analyze("--labels", str(bad))
    assert refused.exit_code == 2 and "bad.jsonl:1" in refused.stderr
    assert "SECRET_USER_TEXT" not in refused.output


def test_eval_labels_take_failing_eval_runs_out_of_coverage(tmp_path: Path) -> None:
    labels = tmp_path / "eval-labels.jsonl"
    labels.write_text(
        '{"run_id": "eval-004", "failed": true}\n{"run_id": "eval-009", "failed": true}\n'
    )

    before = CoverageResult.model_validate_json(analyze("--format", "json").stdout)
    result = analyze("--eval-labels", str(labels), "--format", "json")
    text = analyze("--eval-labels", str(labels))

    assert result.exit_code == 0, result.output
    after = CoverageResult.model_validate_json(result.stdout)
    assert after.failed_eval_runs == 2 and after.coverage < before.coverage
    (gap,) = [g for g in after.gaps if g.failing_eval_runs]
    assert gap.tools == ["lookup_order", "escalate"] and gap.failing_eval_runs == 2
    assert "Eval outcomes: 2 of 10 eval runs failed" in text.stdout
    assert "Taken by 2 failing eval runs." in text.stdout
