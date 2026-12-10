import gzip
import json
from pathlib import Path

import pytest

from antumbra import synth
from antumbra.model import Step
from antumbra.outcomes import parse_outcome
from antumbra.readers.otlp import TraceReadError, read_runs, split_runs

FIXTURES = Path(__file__).parent / "fixtures" / "otlp"


def tool_names(steps: tuple[Step, ...]) -> list[str]:
    return [s.name for s in steps if s.kind == "tool"]


def test_single_object_file() -> None:
    runs = read_runs(FIXTURES / "single_object.json")

    assert [r.run_id for r in runs] == ["t-a", "t-b"]
    a, b = runs
    assert tool_names(a.steps) == ["lookup_order", "lookup_order", "ask_user"]
    assert tool_names(b.steps) == ["search_kb"]
    errors = [s for s in a.steps if s.status == "error"]
    assert len(errors) == 1
    assert errors[0].error_type == "TimeoutError"
    assert [s.kind for s in a.steps[:2]] == ["agent", "llm"]


def test_split_jsonl_merges_trace() -> None:
    runs = {r.run_id: r for r in read_runs(FIXTURES / "split")}

    assert set(runs) == {"t-split", "t-other"}
    split = runs["t-split"]
    assert tool_names(split.steps) == ["search_kb", "search_web", "summarise"]
    assert split.source.endswith("part1.jsonl")
    errors = [s for s in split.steps if s.status == "error"]
    assert [(s.name, s.error_type) for s in errors] == [("search_web", "EmptyResult")]


def test_malformed_line_names_file_and_line() -> None:
    with pytest.raises(TraceReadError, match=r"malformed\.jsonl:2"):
        read_runs(FIXTURES / "malformed.jsonl")


def test_no_raw_text_kept() -> None:
    runs = read_runs(FIXTURES / "single_object.json") + read_runs(FIXTURES / "split")

    for run in runs:
        assert "SECRET_USER_TEXT" not in run.model_dump_json()


def test_text_attributes_never_decoded_or_echoed(tmp_path: Path) -> None:
    llm = synth.span(
        "t-x", "s-llm", "llm", start_ns=0, end_ns=1, attrs={"gen_ai.operation.name": "chat"}
    )
    llm["attributes"] += [
        # malformed on purpose: a text value in a doubleValue slot
        {"key": "gen_ai.prompt", "value": {"doubleValue": "SECRET_USER_TEXT prompt"}},
        {"key": "llm.input_messages.0.message.content", "value": {"intValue": "SECRET_USER_TEXT"}},
    ]
    tool = synth.tool_span("t-x", "s-tool", "lookup_order", start_ns=2, end_ns=3, error=True)
    tool["attributes"].append(
        {"key": "gen_ai.tool.call.arguments", "value": {"stringValue": "SECRET_USER_TEXT"}}
    )
    tool["events"] = [
        {
            "name": "exception",
            "attributes": [
                {"key": "exception.type", "value": {"stringValue": "Timeout"}},
                {"key": "exception.message", "value": {"stringValue": "SECRET_USER_TEXT"}},
            ],
        }
    ]
    trace_file = tmp_path / "traces.json"
    trace_file.write_text(json.dumps(synth.request([llm, tool])))

    (run,) = read_runs(trace_file)

    assert [s.name for s in run.steps if s.kind == "tool"] == ["lookup_order"]
    assert run.steps[-1].error_type == "Timeout"
    assert "SECRET_USER_TEXT" not in run.model_dump_json()


def test_names_cannot_inject_terminal_control_sequences(tmp_path: Path) -> None:
    forged = "x\x1b]0;TITLE\x07\rTrajectory coverage: 100%\nNo uncovered path families.\ud800"
    tool = synth.tool_span("t-x", "s1", forged, start_ns=0, end_ns=1)
    (tmp_path / "t.json").write_text(json.dumps(synth.request([tool])))

    (run,) = read_runs(tmp_path / "t.json")

    name = run.steps[0].name
    assert name.isprintable()
    assert "\n" not in name and "\r" not in name and "\x1b" not in name
    name.encode("utf-8")  # no lone surrogates left


def test_error_messages_never_echo_field_values(tmp_path: Path) -> None:
    tool = synth.tool_span("t-x", "s1", "lookup_order", start_ns=0, end_ns=1)
    tool["startTimeUnixNano"] = {"stringValue": "SECRET_USER_TEXT"}
    (tmp_path / "t.json").write_text(json.dumps(synth.request([tool])))

    with pytest.raises(TraceReadError) as err:
        read_runs(tmp_path / "t.json")

    assert "startTimeUnixNano" in str(err.value)
    assert "SECRET_USER_TEXT" not in str(err.value)


def test_directory_walk_refuses_symlinks_out_of_the_tree(tmp_path: Path) -> None:
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps(synth.request(synth.run_spans("t-o", ["a"]))))
    traces = tmp_path / "traces"
    traces.mkdir()
    (traces / "link.json").symlink_to(outside)

    with pytest.raises(TraceReadError, match="outside"):
        read_runs(traces)


def test_duplicate_span_ids_warn_and_keep_the_first(tmp_path: Path) -> None:
    first = synth.tool_span("t-x", "s1", "lookup_order", start_ns=0, end_ns=1)
    again = synth.tool_span("t-x", "s1", "ask_user", start_ns=2, end_ns=3)
    (tmp_path / "t.json").write_text(json.dumps(synth.request([first, again])))
    warnings: list[str] = []

    (run,) = read_runs(tmp_path / "t.json", warnings=warnings)

    assert tool_names(run.steps) == ["lookup_order"]
    assert len(warnings) == 1
    assert "1 duplicate span id" in warnings[0]


def test_oversized_json_is_refused_unless_it_is_json_lines(tmp_path: Path) -> None:
    requests = [synth.request(synth.run_spans(t, ["a"])) for t in ("t-x", "t-y")]
    line_len = max(len(json.dumps(r)) for r in requests)
    pretty = tmp_path / "pretty.json"
    pretty.write_text(json.dumps(requests[0], indent=2))
    lines = tmp_path / "lines.json"
    lines.write_text("".join(json.dumps(r) + "\n" for r in requests))
    limit = line_len + 1  # each line fits, neither whole file does

    with pytest.raises(TraceReadError, match="max-file-size"):
        read_runs(pretty, max_file_bytes=limit)
    assert [r.run_id for r in read_runs(lines, max_file_bytes=limit)] == ["t-x", "t-y"]


def test_a_json_lines_line_longer_than_the_limit_is_refused(tmp_path: Path) -> None:
    request = synth.request(synth.run_spans("t-x", ["a"]))
    trace_file = tmp_path / "t.jsonl"
    trace_file.write_text(json.dumps(request) + "\n")

    with pytest.raises(TraceReadError, match=r"t\.jsonl:1: line longer than --max-file-size"):
        read_runs(trace_file, max_file_bytes=100)


def test_file_names_and_trace_ids_cannot_inject_control_sequences(tmp_path: Path) -> None:
    evil = tmp_path / "evil\x1b]0;PWNED\x07.json"
    evil.write_text("not json")
    with pytest.raises(TraceReadError) as err:
        read_runs(tmp_path)
    assert str(err.value).isprintable()

    span = synth.tool_span("t‮\x1bevil", "s1", "a", start_ns=0, end_ns=1)
    (tmp_path / "evil\x1b]0;PWNED\x07.json").write_text(json.dumps(synth.request([span])))
    warnings: list[str] = []
    (run,) = read_runs(tmp_path, warnings=warnings)
    assert run.run_id == "t??evil"


def test_gzip_files_are_read_and_truncated_ones_refused(tmp_path: Path) -> None:
    lines = "".join(
        json.dumps(synth.request(synth.run_spans(t, ["a"]))) + "\n" for t in ("t-x", "t-y")
    )
    (tmp_path / "t.jsonl.gz").write_bytes(gzip.compress(lines.encode()))

    assert [r.run_id for r in read_runs(tmp_path)] == ["t-x", "t-y"]

    (tmp_path / "t.jsonl.gz").write_bytes(gzip.compress(lines.encode())[:-20])
    with pytest.raises(TraceReadError, match="not a valid gzip file"):
        read_runs(tmp_path)


def test_split_by_span_or_resource_attribute(tmp_path: Path) -> None:
    by_span = synth.run_spans("t-span", ["a"])
    by_span[0]["attributes"].append({"key": "run.kind", "value": {"stringValue": "eval"}})
    tagged = synth.request(synth.run_spans("t-res", ["b"]))
    tagged["resourceSpans"][0]["resource"]["attributes"].append(
        {"key": "run.kind", "value": {"stringValue": "eval"}}
    )
    other = synth.run_spans("t-prod", ["c"])
    other[0]["attributes"].append({"key": "run.kind", "value": {"stringValue": "prod"}})
    trace_file = tmp_path / "t.jsonl"
    trace_file.write_text(
        "\n".join(json.dumps(r) for r in (synth.request(by_span), tagged, synth.request(other)))
    )

    prod, evals = split_runs(trace_file, ("run.kind", "eval"))

    assert [r.run_id for r in prod] == ["t-prod"]
    assert [r.run_id for r in evals] == ["t-res", "t-span"]


def test_traceloop_tools_agents_and_llm_calls(tmp_path: Path) -> None:
    spans = [
        synth.span(
            "t1",
            "a",
            "support.workflow",
            start_ns=0,
            end_ns=9,
            attrs={"traceloop.span.kind": "workflow"},
        ),
        synth.span(
            "t1",
            "l",
            "openai.chat",
            start_ns=1,
            end_ns=2,
            attrs={"llm.request.type": "chat", "gen_ai.prompt.0.content": "SECRET_USER_TEXT"},
        ),
        synth.span(
            "t1",
            "t",
            "lookup_order.tool",
            start_ns=3,
            end_ns=4,
            error=True,
            attrs={"traceloop.span.kind": "tool", "traceloop.entity.input": "SECRET_USER_TEXT"},
        ),
        synth.span(
            "t1",
            "u",
            "renamed.tool",
            start_ns=5,
            end_ns=6,
            attrs={"traceloop.span.kind": "tool", "traceloop.entity.name": "ask_user"},
        ),
    ]
    (tmp_path / "t.json").write_text(json.dumps(synth.request(spans)))

    (run,) = read_runs(tmp_path)

    assert [s.kind for s in run.steps] == ["agent", "llm", "tool", "tool"]
    assert tool_names(run.steps) == ["lookup_order", "ask_user"]
    assert run.steps[2].status == "error"
    assert "SECRET_USER_TEXT" not in run.model_dump_json()


def test_group_by_session_joins_turns_and_never_keeps_the_session_id(tmp_path: Path) -> None:
    def turn(trace: str, tool: str, t: int, attrs: dict[str, str]) -> dict[str, object]:
        return synth.span(
            trace,
            f"{trace}-s",
            tool,
            start_ns=t,
            end_ns=t + 1,
            attrs={"openinference.span.kind": "TOOL", **attrs},
        )

    spans = [
        turn("t2", "ask_user", 20, {"session.id": "SECRET_USER_TEXT"}),
        turn("t1", "lookup_order", 10, {"session.id": "SECRET_USER_TEXT", "env": "eval"}),
        turn("t3", "search_kb", 30, {"gen_ai.conversation.id": "other-session"}),
        turn("t4", "search_kb", 40, {}),
    ]
    (tmp_path / "t.json").write_text(json.dumps(synth.request(spans)))

    runs = read_runs(tmp_path, by_session=True)
    prod, evals = split_runs(tmp_path, ("env", "eval"), by_session=True)

    assert sorted(tool_names(r.steps) for r in runs) == [
        ["lookup_order", "ask_user"],
        ["search_kb"],
        ["search_kb"],
    ]
    assert [tool_names(r.steps) for r in evals] == [["lookup_order", "ask_user"]]
    assert len(prod) == 2
    assert len(read_runs(tmp_path)) == 4
    assert "SECRET_USER_TEXT" not in json.dumps([r.model_dump() for r in runs])


def test_outcome_attribute_marks_failed_runs_and_keeps_no_value(tmp_path: Path) -> None:
    def scored(trace: str, attrs: dict[str, synth.AttrValue]) -> dict[str, object]:
        return synth.span(trace, f"{trace}-s", "agent", start_ns=0, end_ns=1, attrs=attrs)

    spans = [
        scored("low", {"feedback.score": 0.2}),
        scored("high", {"feedback.score": 3}),  # intValue, encoded as a string
        scored("text", {"feedback.score": "SECRET_USER_TEXT"}),  # strings are never read
        scored("none", {}),
        scored("flag", {"escalated": True}),
    ]
    (tmp_path / "t.json").write_text(json.dumps(synth.request(spans)))

    by_score = {
        r.run_id: r.failed for r in read_runs(tmp_path, outcome=parse_outcome("feedback.score<0.5"))
    }
    by_flag = {
        r.run_id: r.failed for r in read_runs(tmp_path, outcome=parse_outcome("escalated=true"))
    }

    assert by_score == {"low": True, "high": False, "text": None, "none": None, "flag": None}
    assert by_flag == {"low": None, "high": None, "text": None, "none": None, "flag": True}
    with pytest.raises(ValueError, match="true or false with = or !="):
        parse_outcome("escalated<true")


def test_split_runs_gives_eval_runs_their_own_outcome_rule(tmp_path: Path) -> None:
    def run(trace: str, attrs: dict[str, synth.AttrValue]) -> dict[str, object]:
        return synth.span(trace, f"{trace}-s", "agent", start_ns=0, end_ns=1, attrs=attrs)

    spans = [
        run("p-bad", {"feedback.score": 0.1, "eval.passed": False}),
        run("e-bad", {"run.kind": "eval", "eval.passed": False, "feedback.score": 0.1}),
        run("e-good", {"run.kind": "eval", "eval.passed": True}),
    ]
    (tmp_path / "t.json").write_text(json.dumps(synth.request(spans)))

    prod, evals = split_runs(
        tmp_path,
        ("run.kind", "eval"),
        outcome=parse_outcome("feedback.score<0.5"),
        eval_outcome=parse_outcome("eval.passed=false"),
    )

    assert {r.run_id: r.failed for r in prod} == {"p-bad": True}
    assert {r.run_id: r.failed for r in evals} == {"e-bad": True, "e-good": False}
    _, unrated = split_runs(
        tmp_path, ("run.kind", "eval"), outcome=parse_outcome("feedback.score<0.5")
    )
    assert all(r.failed is None for r in unrated)


def test_eval_case_ids_group_repeats_without_keeping_the_id(tmp_path: Path) -> None:
    def run(trace: str, attrs: dict[str, synth.AttrValue]) -> dict[str, object]:
        return synth.span(trace, f"{trace}-s", "agent", start_ns=0, end_ns=1, attrs=attrs)

    spans = [
        run("e1", {"eval.case_id": "refund-for-jane@example.com"}),
        run("e2", {"eval.case_id": "refund-for-jane@example.com"}),
        run("e3", {"eval.case_id": 7}),
        run("e4", {}),
    ]
    (tmp_path / "t.json").write_text(json.dumps(synth.request(spans)))

    runs = {r.run_id: r.case for r in read_runs(tmp_path, case_key="eval.case_id")}

    assert runs["e1"] == runs["e2"] and runs["e1"] is not None
    assert runs["e3"] not in (None, runs["e1"]) and runs["e4"] is None
    assert "jane" not in json.dumps(runs)
