"""Synthetic OTLP/JSON trace builder.

Used for test fixtures and the demo dataset, and later for the validation study.
Every tool span carries ``input.value = "SECRET_USER_TEXT"`` so privacy tests can
check that raw text never leaks into antumbra's output.
"""

import json
import random
from pathlib import Path
from typing import Any, Literal

AttrValue = str | int | float | bool
Convention = Literal["openinference", "genai"]

SECRET_TEXT = "SECRET_USER_TEXT"


def _encode_value(value: AttrValue) -> dict[str, Any]:
    # bool first: bool is a subclass of int.
    if isinstance(value, bool):
        return {"boolValue": value}
    if isinstance(value, int):
        return {"intValue": str(value)}
    if isinstance(value, float):
        return {"doubleValue": value}
    return {"stringValue": value}


def span(
    trace_id: str,
    span_id: str,
    name: str,
    *,
    start_ns: int,
    end_ns: int,
    parent_span_id: str | None = None,
    attrs: dict[str, AttrValue] | None = None,
    error: bool = False,
) -> dict[str, Any]:
    """One OTLP/JSON span. Times are encoded as strings, as OTLP/JSON does."""
    out: dict[str, Any] = {
        "traceId": trace_id,
        "spanId": span_id,
        "name": name,
        "kind": 1,
        "startTimeUnixNano": str(start_ns),
        "endTimeUnixNano": str(end_ns),
        "attributes": [{"key": k, "value": _encode_value(v)} for k, v in (attrs or {}).items()],
        "status": {"code": 2} if error else {},
    }
    if parent_span_id is not None:
        out["parentSpanId"] = parent_span_id
    return out


def tool_span(
    trace_id: str,
    span_id: str,
    tool: str,
    *,
    start_ns: int,
    end_ns: int,
    convention: Convention = "openinference",
    error: bool = False,
    parent_span_id: str | None = None,
) -> dict[str, Any]:
    """A tool-call span in either semantic convention."""
    attrs: dict[str, AttrValue]
    if convention == "openinference":
        attrs = {"openinference.span.kind": "TOOL", "tool.name": tool}
    else:
        attrs = {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": tool}
    attrs["input.value"] = SECRET_TEXT
    return span(
        trace_id,
        span_id,
        f"tool {tool}" if convention == "openinference" else f"execute_tool {tool}",
        start_ns=start_ns,
        end_ns=end_ns,
        parent_span_id=parent_span_id,
        attrs=attrs,
        error=error,
    )


def run_spans(
    trace_id: str,
    tools: list[str],
    *,
    convention: Convention = "openinference",
    t0_ns: int = 0,
    step_ns: int = 1_000_000,
) -> list[dict[str, Any]]:
    """One run: a root agent span, one LLM span, then one span per tool, in order."""
    n = len(tools) + 2
    root_id = f"{trace_id}-root"
    if convention == "openinference":
        agent_attrs: dict[str, AttrValue] = {"openinference.span.kind": "AGENT"}
        llm_attrs: dict[str, AttrValue] = {
            "openinference.span.kind": "LLM",
            "llm.token_count.total": 42,
        }
    else:
        agent_attrs = {"gen_ai.operation.name": "invoke_agent"}
        llm_attrs = {"gen_ai.operation.name": "chat", "gen_ai.usage.input_tokens": 42}
    llm_attrs["input.value"] = SECRET_TEXT
    spans = [
        span(
            trace_id,
            root_id,
            "agent",
            start_ns=t0_ns,
            end_ns=t0_ns + n * step_ns,
            attrs=agent_attrs,
        ),
        span(
            trace_id,
            f"{trace_id}-llm",
            "llm",
            start_ns=t0_ns + step_ns,
            end_ns=t0_ns + 2 * step_ns - 1,
            parent_span_id=root_id,
            attrs=llm_attrs,
        ),
    ]
    for i, tool in enumerate(tools):
        start = t0_ns + (i + 2) * step_ns
        spans.append(
            tool_span(
                trace_id,
                f"{trace_id}-t{i}",
                tool,
                start_ns=start,
                end_ns=start + step_ns - 1,
                convention=convention,
                parent_span_id=root_id,
            )
        )
    return spans


def request(spans: list[dict[str, Any]], service_name: str = "agent") -> dict[str, Any]:
    """Wrap spans in an OTLP ExportTraceServiceRequest envelope."""
    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [{"key": "service.name", "value": {"stringValue": service_name}}]
                },
                "scopeSpans": [{"scope": {"name": "antumbra.synth"}, "spans": spans}],
            }
        ]
    }


# A support agent's behaviour mix: (path, share of production traffic, covered by evals?).
DEMO_MIX: list[tuple[list[str], float, bool]] = [
    (["lookup_order", "ask_user"], 0.25, True),
    (["search_kb", "summarise"], 0.18, True),
    (["lookup_order", "lookup_order", "ask_user"], 0.14, False),  # retry after a timeout
    (["search_kb", "search_web", "summarise"], 0.10, False),  # KB came back empty
    (["lookup_order", "refund", "ask_user"], 0.10, True),
    ([], 0.09, True),  # answered without tools
    (["search_kb", "search_kb", "search_web", "summarise"], 0.08, False),
    (["lookup_order", "escalate"], 0.06, True),
]


def _demo_run(trace_id: str, tools: list[str], convention: Convention, t0_ns: int) -> str:
    spans = run_spans(trace_id, tools, convention=convention, t0_ns=t0_ns)
    # A repeated tool call is a retry: mark the first attempt as a timeout.
    if len(tools) >= 2 and tools[0] == tools[1]:
        spans[2]["status"] = {"code": 2, "message": "timed out"}
        spans[2]["attributes"].append({"key": "error.type", "value": {"stringValue": "Timeout"}})
    return json.dumps(request(spans))


def write_demo(out_dir: Path, *, seed: int = 0, n_prod: int = 2000, n_eval: int = 40) -> None:
    """Write ``prod/traces.jsonl`` and ``evals/traces.jsonl`` for a synthetic support agent.

    Production runs are drawn from DEMO_MIX by traffic share. Evals cycle through the
    covered paths only, so the 3 uncovered paths become the gaps.
    """
    rng = random.Random(seed)
    paths = [tools for tools, _, _ in DEMO_MIX]
    weights = [share for _, share, _ in DEMO_MIX]
    covered = [tools for tools, _, is_covered in DEMO_MIX if is_covered]

    def convention() -> Convention:
        return "openinference" if rng.random() < 0.5 else "genai"

    prod_lines = [
        _demo_run(f"prod-{i:05d}", tools, convention(), i * 10_000_000)
        for i, tools in enumerate(rng.choices(paths, weights=weights, k=n_prod))
    ]
    eval_lines = [
        _demo_run(f"eval-{i:03d}", covered[i % len(covered)], convention(), i * 10_000_000)
        for i in range(n_eval)
    ]
    for name, lines in (("prod", prod_lines), ("evals", eval_lines)):
        target = out_dir / name
        target.mkdir(parents=True, exist_ok=True)
        (target / "traces.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
