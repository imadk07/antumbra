"""OTLP/JSON trace reader.

Reads files written by the OpenTelemetry Collector file exporter (JSON Lines,
one ExportTraceServiceRequest per line) or a single pretty-printed request.
Understands OpenInference and OpenTelemetry GenAI semantic conventions.

Privacy: only structural fields are copied into the model. Attribute values
such as ``input.value``, prompts, messages and tool arguments are read past and
never stored. Span and tool names are kept, with control characters replaced,
so they cannot rewrite the terminal. Error messages name the file, line and
field, never a value from it.
"""

import json
import os
import re
from collections.abc import Iterator
from pathlib import Path
from typing import cast

from antumbra.model import Run, Step, StepKind

TRACE_SUFFIXES = {".json", ".jsonl"}

_OPENINFERENCE_KINDS: dict[str, StepKind] = {
    "TOOL": "tool",
    "RETRIEVER": "retriever",
    "LLM": "llm",
    "AGENT": "agent",
    "CHAIN": "agent",
}
_GENAI_OPERATIONS: dict[str, StepKind] = {
    "execute_tool": "tool",
    "chat": "llm",
    "text_completion": "llm",
    "generate_content": "llm",
    "invoke_agent": "agent",
    "create_agent": "agent",
}
_ERROR_CODES = {2, "2", "STATUS_CODE_ERROR"}

# The only attributes the reader looks at. Nothing else is decoded.
STRUCTURAL_KEYS = frozenset(
    {
        "openinference.span.kind",
        "gen_ai.operation.name",
        "tool.name",
        "gen_ai.tool.name",
        "error.type",
        "exception.type",
    }
)

JsonObj = dict[str, object]

# C0/C1 controls, zero-width and bidi-override characters.
_UNSAFE_CHARS = re.compile(r"[\x00-\x1f\x7f-\x9f\u200b-\u200f\u2028-\u202e\u2066-\u2069]")
MAX_NAME_LEN = 128
DEFAULT_MAX_FILE_BYTES = 512 * 1024 * 1024


class TraceReadError(Exception):
    """A trace file could not be read. The message names the file.

    The message is cleaned here, so a file name or id in it can never carry a
    control sequence to the terminal, whichever code path raised it.
    """

    def __init__(self, message: str) -> None:
        super().__init__(_clean(message))


def read_runs(
    path: Path,
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    warnings: list[str] | None = None,
) -> list[Run]:
    """Read every run under ``path`` (a file, or a directory walked recursively).

    A ``.json`` file larger than ``max_file_bytes`` is only read as JSON Lines,
    never whole. Structural warnings (no trace text) are appended to ``warnings``.
    """
    files = _trace_files(path)
    grouped: dict[str, tuple[str, dict[str, Step]]] = {}
    duplicates = 0
    for file in files:
        for request in _iter_requests(file, max_file_bytes):
            for raw in _iter_spans(request):
                trace_id, step = _parse_span(raw, file)
                _, steps = grouped.setdefault(trace_id, (str(file), {}))
                if step.span_id in steps:
                    duplicates += 1
                else:
                    steps[step.span_id] = step
    if duplicates and warnings is not None:
        warnings.append(
            f"{_clean(str(path))}: {duplicates} duplicate span id{'s' if duplicates != 1 else ''} "
            "within a trace; kept the first span seen for each."
        )
    runs = [
        Run(
            run_id=_clean(trace_id),
            source=source,
            steps=tuple(sorted(steps.values(), key=lambda s: (s.start_ns, s.end_ns, s.span_id))),
        )
        for trace_id, (source, steps) in grouped.items()
    ]
    return sorted(runs, key=lambda r: r.run_id)


def safe_name(value: str) -> str:
    """A name that is safe to print: no control sequences, valid UTF-8, bounded length."""
    value = _clean(value)
    return value if len(value) <= MAX_NAME_LEN else value[:MAX_NAME_LEN] + "..."


def _clean(value: str) -> str:
    """Valid UTF-8 with control, zero-width and bidi characters replaced by ``?``."""
    value = value.encode("utf-8", "replace").decode("utf-8")
    return _UNSAFE_CHARS.sub("?", value)


def _trace_files(path: Path) -> list[Path]:
    if not path.exists():
        raise TraceReadError(f"{path}: no such file or directory")
    if path.is_file():
        return [path]
    root = path.resolve()

    def unreadable(err: OSError) -> None:
        raise TraceReadError(f"{err.filename}: cannot read directory")

    files: list[Path] = []
    for dirpath, _dirs, names in os.walk(path, onerror=unreadable):
        for name in names:
            file = Path(dirpath) / name
            if file.suffix not in TRACE_SUFFIXES:
                continue
            if file.is_symlink() and not file.resolve().is_relative_to(root):
                raise TraceReadError(
                    f"{file}: symlink points outside {path}; pass its target directly"
                )
            if file.is_file():
                files.append(file)
    if not files:
        raise TraceReadError(f"{path}: no .json or .jsonl trace files found")
    return sorted(files)


def _parse_json(text: str, where: str) -> object:
    """``json.loads`` whose failures name the place but never the content."""
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise TraceReadError(f"{where}: invalid JSON: {e.msg}") from None
    except RecursionError:
        raise TraceReadError(f"{where}: JSON nested too deeply") from None
    except ValueError:
        raise TraceReadError(f"{where}: invalid JSON value") from None


def _iter_lines(file: Path, max_line_bytes: int) -> Iterator[JsonObj]:
    """Stream a JSON Lines file, one request per line, without holding the file in memory.

    A line longer than ``max_line_bytes`` (counted in characters) is refused
    rather than read whole.
    """
    try:
        with file.open(encoding="utf-8") as handle:
            lineno = 0
            while line := handle.readline(max_line_bytes + 1):
                lineno += 1
                where = f"{file}:{lineno}"
                if len(line) > max_line_bytes:
                    raise TraceReadError(f"{where}: line longer than --max-file-size")
                if line.strip():
                    yield _as_request(_parse_json(line, where), where)
    except UnicodeDecodeError:
        raise TraceReadError(f"{file}: not valid UTF-8") from None
    except OSError as e:
        raise TraceReadError(f"{file}: cannot read file ({type(e).__name__})") from None


def _iter_requests(file: Path, max_file_bytes: int) -> Iterator[JsonObj]:
    if file.suffix == ".jsonl":
        yield from _iter_lines(file, max_file_bytes)
        return
    try:
        size = file.stat().st_size
    except OSError as e:
        raise TraceReadError(f"{file}: cannot read file ({type(e).__name__})") from None
    if size > max_file_bytes:
        # Too big to hold whole: accept it only as JSON Lines, which streams.
        yielded = False
        try:
            for request in _iter_lines(file, max_file_bytes):
                yielded = True
                yield request
        except TraceReadError:
            if yielded:
                raise
            raise TraceReadError(
                f"{file}: larger than --max-file-size and not JSON Lines; "
                "convert it to .jsonl or raise --max-file-size"
            ) from None
        return
    # A ``.json`` file is one request, or JSON Lines under a .json name (the
    # Collector file exporter does this). Try the whole file first.
    try:
        text = file.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise TraceReadError(f"{file}: not valid UTF-8") from None
    except OSError as e:
        raise TraceReadError(f"{file}: cannot read file ({type(e).__name__})") from None
    try:
        whole = _parse_json(text, str(file))
    except TraceReadError:
        del text
        yield from _iter_lines(file, max_file_bytes)
        return
    yield _as_request(whole, str(file))


def _as_request(obj: object, where: str) -> JsonObj:
    if not isinstance(obj, dict):
        raise TraceReadError(f"{where}: expected an OTLP JSON object with resourceSpans")
    return cast(JsonObj, obj)


def _list(obj: JsonObj, key: str) -> list[JsonObj]:
    value = obj.get(key)
    if not isinstance(value, list):
        return []
    return [cast(JsonObj, v) for v in cast(list[object], value) if isinstance(v, dict)]


def _iter_spans(request: JsonObj) -> Iterator[JsonObj]:
    for resource_spans in _list(request, "resourceSpans"):
        scopes = _list(resource_spans, "scopeSpans") or _list(
            resource_spans, "instrumentationLibrarySpans"
        )
        for scope_spans in scopes:
            yield from _list(scope_spans, "spans")


def _structural_attrs(obj: JsonObj) -> dict[str, str]:
    """String values of the few attributes the reader needs; every other value is skipped.

    Values such as ``input.value``, prompts, messages and tool arguments are never
    decoded, so a malformed or text-bearing value cannot reach an error message.
    """
    out: dict[str, str] = {}
    for attr in _list(obj, "attributes"):
        key = attr.get("key")
        if not isinstance(key, str) or key not in STRUCTURAL_KEYS:
            continue
        value = attr.get("value")
        text = cast(JsonObj, value).get("stringValue") if isinstance(value, dict) else None
        if isinstance(text, str) and text:
            out[key] = safe_name(text)
    return out


def _nanos(raw: JsonObj, key: str, file: Path) -> int:
    value = raw.get(key, 0)
    try:
        return int(str(value))
    except ValueError:
        raise TraceReadError(
            f"{file}: span has a non-integer {key} ({type(value).__name__})"
        ) from None


def _classify(attrs: dict[str, str]) -> StepKind:
    oi_kind = attrs.get("openinference.span.kind")
    if oi_kind is not None:
        return _OPENINFERENCE_KINDS.get(oi_kind.upper(), "other")
    operation = attrs.get("gen_ai.operation.name")
    if operation is not None:
        return _GENAI_OPERATIONS.get(operation, "other")
    return "other"


def _error_type(raw: JsonObj, attrs: dict[str, str]) -> str | None:
    error_type = attrs.get("error.type")
    if error_type is not None:
        return error_type
    for event in _list(raw, "events"):
        if event.get("name") == "exception":
            return _structural_attrs(event).get("exception.type")
    return None


def _parse_span(raw: JsonObj, file: Path) -> tuple[str, Step]:
    trace_id = raw.get("traceId")
    if not isinstance(trace_id, str) or not trace_id:
        raise TraceReadError(f"{file}: span without a traceId")
    span_id = raw.get("spanId")
    if not isinstance(span_id, str) or not span_id:
        raise TraceReadError(f"{file}: span without a spanId in trace {safe_name(trace_id)}")
    parent = raw.get("parentSpanId")
    attrs = _structural_attrs(raw)
    kind = _classify(attrs)
    raw_name = raw.get("name")
    span_name = safe_name(raw_name) if isinstance(raw_name, str) else ""
    if kind == "tool":
        name = attrs.get("tool.name") or attrs.get("gen_ai.tool.name") or span_name
    else:
        name = span_name
    status = raw.get("status")
    code = cast(JsonObj, status).get("code") if isinstance(status, dict) else None
    is_error = code in _ERROR_CODES
    step = Step(
        span_id=span_id,
        parent_span_id=parent if isinstance(parent, str) and parent else None,
        kind=kind,
        name=name,
        start_ns=_nanos(raw, "startTimeUnixNano", file),
        end_ns=_nanos(raw, "endTimeUnixNano", file),
        status="error" if is_error else "ok",
        error_type=_error_type(raw, attrs) if is_error else None,
    )
    return trace_id, step
