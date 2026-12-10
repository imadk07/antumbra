"""OTLP/JSON trace reader.

Reads files written by the OpenTelemetry Collector file exporter (JSON Lines,
one ExportTraceServiceRequest per line) or a single pretty-printed request,
plain or gzip-compressed, or the same from standard input (path ``-``).
Understands the OpenInference, OpenTelemetry GenAI and Traceloop/OpenLLMetry conventions.

Privacy: only structural fields are copied into the model. Attribute values
such as ``input.value``, prompts, messages and tool arguments are read past and
never stored. Span and tool names are kept, with control characters replaced,
so they cannot rewrite the terminal. Error messages name the file, line and
field, never a value from it.
"""

import gzip
import hashlib
import io
import json
import os
import re
import sys
import zlib
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import TextIO, cast

from antumbra.model import Run, Step, StepKind
from antumbra.outcomes import OutcomeRule

TRACE_SUFFIXES = (".json", ".jsonl", ".json.gz", ".jsonl.gz")
STDIN = Path("-")
STDIN_NAME = "<stdin>"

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
# Traceloop/OpenLLMetry: traceloop.span.kind for tools, agents and workflows;
# llm.request.type for model calls. A tool span is named "<tool>.tool".
_TRACELOOP_KINDS: dict[str, StepKind] = {
    "tool": "tool",
    "agent": "agent",
    "workflow": "agent",
}
_TRACELOOP_LLM_TYPES = frozenset({"chat", "completion"})
TRACELOOP_TOOL_SUFFIX = ".tool"
_ERROR_CODES = {2, "2", "STATUS_CODE_ERROR"}

# The only attributes the reader looks at. Nothing else is decoded.
STRUCTURAL_KEYS = frozenset(
    {
        "openinference.span.kind",
        "gen_ai.operation.name",
        "tool.name",
        "gen_ai.tool.name",
        "traceloop.span.kind",
        "traceloop.entity.name",
        "llm.request.type",
        "error.type",
        "exception.type",
    }
)

# Attributes that tie the traces of one multi-turn conversation together.
# Their values are hashed straight away and never kept or printed.
SESSION_KEYS = ("session.id", "gen_ai.conversation.id")

JsonObj = dict[str, object]
AttrMatch = tuple[str, str]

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
    by_session: bool = False,
    outcome: OutcomeRule | None = None,
    case_key: str | None = None,
) -> list[Run]:
    """Read every run under ``path``: a file, ``-`` for stdin, or a directory walked recursively.

    A run is one trace, or with ``by_session`` all traces that share a
    ``session.id`` or ``gen_ai.conversation.id`` (a trace without one stays its
    own run). A session run's id is ``session-`` and a hash of the session id,
    which is never kept. A ``.json`` file larger than ``max_file_bytes`` is only
    read as JSON Lines, never whole. Structural warnings (no trace text) are
    appended to ``warnings``. With ``outcome``, a run's ``failed`` is set from
    the numeric or boolean attribute it names; the value itself is not kept.
    With ``case_key``, a run's ``case`` is a hash of that attribute's value, so
    repeated runs of one eval case can be grouped; the value itself is not kept.
    """
    runs, _ = _read(path, max_file_bytes, warnings, None, by_session, outcome, case_key=case_key)
    return runs


def split_runs(
    path: Path,
    match: AttrMatch,
    *,
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES,
    warnings: list[str] | None = None,
    by_session: bool = False,
    outcome: OutcomeRule | None = None,
    eval_outcome: OutcomeRule | None = None,
    case_key: str | None = None,
) -> tuple[list[Run], list[Run]]:
    """Read ``path`` and split it into (production, eval) runs.

    A run is an eval run when any of its spans, or a span's resource, has the
    attribute ``match = (key, value)``. Attribute values are compared, never kept.
    Production runs take ``failed`` from ``outcome``, eval runs from ``eval_outcome``.
    """
    runs, matched = _read(
        path, max_file_bytes, warnings, match, by_session, outcome, eval_outcome, case_key
    )
    evals = [r for r in runs if r.run_id in matched]
    prod = [r.model_copy(update={"case": None}) for r in runs if r.run_id not in matched]
    return prod, evals


def _read(
    path: Path,
    max_file_bytes: int,
    warnings: list[str] | None,
    match: AttrMatch | None,
    by_session: bool = False,
    outcome: OutcomeRule | None = None,
    eval_outcome: OutcomeRule | None = None,
    case_key: str | None = None,
) -> tuple[list[Run], set[str]]:
    grouped: dict[str, tuple[str, dict[str, Step]]] = {}
    failed: dict[str, bool] = {}  # trace id -> any span failed, for traces with the attribute
    eval_failed: dict[str, bool] = {}  # the same under ``eval_outcome``
    matched: set[str] = set()
    session_of: dict[str, str] = {}
    case_of: dict[str, str] = {}
    duplicates = 0
    for file in _trace_files(path):
        source = STDIN_NAME if file == STDIN else str(file)
        for request in _iter_requests(file, max_file_bytes):
            for resource_match, raw in _iter_spans(request, match):
                trace_id, step = _parse_span(raw, file)
                if by_session and trace_id not in session_of:
                    session = _session_run_id(raw)
                    if session is not None:
                        session_of[trace_id] = session
                if case_key is not None and trace_id not in case_of:
                    case = _hashed_attr(raw, (case_key,), "case-")
                    if case is not None:
                        case_of[trace_id] = case
                for rule, verdicts in ((outcome, failed), (eval_outcome, eval_failed)):
                    if rule is not None and (verdict := _outcome(raw, rule)) is not None:
                        verdicts[trace_id] = verdicts.get(trace_id, False) or verdict
                if resource_match or (match is not None and _has_attr(raw, match)):
                    matched.add(_clean(trace_id))
                _, steps = grouped.setdefault(trace_id, (source, {}))
                if step.span_id in steps:
                    duplicates += 1
                else:
                    steps[step.span_id] = step
    if duplicates and warnings is not None:
        warnings.append(
            f"{_clean(str(path))}: {duplicates} duplicate span id{'s' if duplicates != 1 else ''} "
            "within a trace; kept the first span seen for each."
        )
    # The unit of a run: its session when grouping by session, else its trace.
    units: dict[str, tuple[str, list[Step]]] = {}
    unit_matched: set[str] = set()
    unit_failed: dict[str, bool] = {}
    unit_eval_failed: dict[str, bool] = {}
    unit_case: dict[str, str] = {}
    for trace_id, (source, steps) in grouped.items():
        unit = session_of.get(trace_id) or _clean(trace_id)
        if trace_id in case_of:
            unit_case.setdefault(unit, case_of[trace_id])
        units.setdefault(unit, (source, []))[1].extend(steps.values())
        for verdicts, unit_verdicts in ((failed, unit_failed), (eval_failed, unit_eval_failed)):
            if trace_id in verdicts:
                unit_verdicts[unit] = unit_verdicts.get(unit, False) or verdicts[trace_id]
        if _clean(trace_id) in matched:
            unit_matched.add(unit)
    runs = [
        Run(
            run_id=unit,
            source=source,
            steps=tuple(sorted(steps, key=lambda s: (s.start_ns, s.end_ns, s.span_id))),
            failed=(unit_eval_failed if unit in unit_matched else unit_failed).get(unit),
            case=unit_case.get(unit),
        )
        for unit, (source, steps) in units.items()
    ]
    return sorted(runs, key=lambda r: r.run_id), unit_matched


def _session_run_id(raw: JsonObj) -> str | None:
    """``session-`` and a hash of the span's session id, if it has one. The id itself is dropped."""
    return _hashed_attr(raw, SESSION_KEYS, "session-")


def _hashed_attr(raw: JsonObj, keys: tuple[str, ...], prefix: str) -> str | None:
    """``prefix`` and a hash of the first string or integer attribute in ``keys``.

    The value itself is dropped, so an identifier that names a user never reaches a report.
    """
    for attr in _list(raw, "attributes"):
        if attr.get("key") not in keys:
            continue
        value = attr.get("value")
        if not isinstance(value, dict):
            continue
        typed = cast(JsonObj, value)
        text = typed.get("stringValue", typed.get("intValue"))
        if isinstance(text, int) and not isinstance(text, bool):
            text = str(text)
        if isinstance(text, str) and text:
            return prefix + hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    return None


def safe_name(value: str) -> str:
    """A name that is safe to print: no control sequences, valid UTF-8, bounded length."""
    value = _clean(value)
    return value if len(value) <= MAX_NAME_LEN else value[:MAX_NAME_LEN] + "..."


def _clean(value: str) -> str:
    """Valid UTF-8 with control, zero-width and bidi characters replaced by ``?``."""
    value = value.encode("utf-8", "replace").decode("utf-8")
    return _UNSAFE_CHARS.sub("?", value)


def _trace_files(path: Path) -> list[Path]:
    if path == STDIN:
        return [STDIN]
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
            if not name.endswith(TRACE_SUFFIXES):
                continue
            if file.is_symlink() and not file.resolve().is_relative_to(root):
                raise TraceReadError(
                    f"{file}: symlink points outside {path}; pass its target directly"
                )
            if file.is_file():
                files.append(file)
    if not files:
        raise TraceReadError(f"{path}: no .json, .jsonl or .gz trace files found")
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


@contextmanager
def _open_text(file: Path) -> Generator[TextIO]:
    """The file (or stdin) as UTF-8 text, decompressed if its name ends in ``.gz``."""
    where = STDIN_NAME if file == STDIN else str(file)
    try:
        if file == STDIN:
            buffer = getattr(sys.stdin, "buffer", None)
            yield io.TextIOWrapper(buffer, encoding="utf-8") if buffer else sys.stdin
        elif file.name.endswith(".gz"):
            with gzip.open(file, "rt", encoding="utf-8") as handle:
                yield handle
        else:
            with file.open(encoding="utf-8") as handle:
                yield handle
    except UnicodeDecodeError:
        raise TraceReadError(f"{where}: not valid UTF-8") from None
    except (EOFError, zlib.error, gzip.BadGzipFile):
        raise TraceReadError(f"{where}: not a valid gzip file") from None
    except OSError as e:
        raise TraceReadError(f"{where}: cannot read file ({type(e).__name__})") from None


def _lines(head: str, handle: TextIO | None, max_len: int) -> Iterator[str]:
    """Lines of ``head`` and then of ``handle``, reading no line past ``max_len + 1`` chars.

    ``head`` is text already read from ``handle``; its last line may continue there.
    """
    for line in _split_lines(head):
        room = max_len + 1 - len(line)
        if handle is not None and not line.endswith("\n") and room > 0:
            line += handle.readline(room)
        yield line
    if handle is not None:
        while line := handle.readline(max_len + 1):
            yield line


def _split_lines(text: str) -> Iterator[str]:
    """Lines of ``text`` with their endings, one slice at a time (no copy of the whole text)."""
    start = 0
    while start < len(text):
        end = text.find("\n", start)
        end = len(text) if end == -1 else end + 1
        yield text[start:end]
        start = end


def _parse_lines(lines: Iterator[str], where: str, max_len: int) -> Iterator[JsonObj]:
    """One request per non-blank line. A line longer than ``max_len`` chars is refused."""
    for lineno, line in enumerate(lines, start=1):
        at = f"{where}:{lineno}"
        if len(line) > max_len:
            raise TraceReadError(f"{at}: line longer than --max-file-size")
        if line.strip():
            yield _as_request(_parse_json(line, at), at)


def _iter_requests(file: Path, max_file_bytes: int) -> Iterator[JsonObj]:
    """The requests in one file. Memory use stays near ``max_file_bytes`` characters.

    ``.jsonl`` is always JSON Lines. Anything else is one request, or JSON Lines
    under another name (the Collector file exporter writes JSON Lines to
    ``.json``): read up to the limit and parse it whole if it fits; otherwise it
    must be JSON Lines, which streams.
    """
    where = STDIN_NAME if file == STDIN else str(file)
    with _open_text(file) as handle:
        if file.name.removesuffix(".gz").endswith(".jsonl"):
            yield from _parse_lines(_lines("", handle, max_file_bytes), where, max_file_bytes)
            return
        head = handle.read(max_file_bytes + 1)
        if len(head) <= max_file_bytes:
            try:
                whole = _parse_json(head, where)
            except TraceReadError:
                yield from _parse_lines(_lines(head, None, max_file_bytes), where, max_file_bytes)
                return
            yield _as_request(whole, where)
            return
        yielded = False
        try:
            for request in _parse_lines(
                _lines(head, handle, max_file_bytes), where, max_file_bytes
            ):
                yielded = True
                yield request
        except TraceReadError:
            if yielded:
                raise
            raise TraceReadError(
                f"{where}: larger than --max-file-size and not JSON Lines; "
                "convert it to .jsonl or raise --max-file-size"
            ) from None


def _as_request(obj: object, where: str) -> JsonObj:
    if not isinstance(obj, dict):
        raise TraceReadError(f"{where}: expected an OTLP JSON object with resourceSpans")
    return cast(JsonObj, obj)


def _list(obj: JsonObj, key: str) -> list[JsonObj]:
    value = obj.get(key)
    if not isinstance(value, list):
        return []
    return [cast(JsonObj, v) for v in cast(list[object], value) if isinstance(v, dict)]


def _iter_spans(request: JsonObj, match: AttrMatch | None) -> Iterator[tuple[bool, JsonObj]]:
    """(resource has the ``match`` attribute, span) for every span in the request."""
    for resource_spans in _list(request, "resourceSpans"):
        resource = resource_spans.get("resource")
        resource_match = (
            match is not None
            and isinstance(resource, dict)
            and _has_attr(cast(JsonObj, resource), match)
        )
        scopes = _list(resource_spans, "scopeSpans") or _list(
            resource_spans, "instrumentationLibrarySpans"
        )
        for scope_spans in scopes:
            for raw in _list(scope_spans, "spans"):
                yield resource_match, raw


def _has_attr(obj: JsonObj, match: AttrMatch) -> bool:
    """Whether ``obj`` has attribute ``key`` with a scalar value equal to ``value``.

    The value is compared as text and never kept. Booleans compare as ``true`` or ``false``.
    """
    key, expected = match
    for attr in _list(obj, "attributes"):
        if attr.get("key") != key:
            continue
        value = attr.get("value")
        if not isinstance(value, dict):
            continue
        typed = cast(JsonObj, value)
        for kind in ("stringValue", "intValue", "doubleValue", "boolValue"):
            raw = typed.get(kind)
            if isinstance(raw, bool):
                raw = "true" if raw else "false"
            if raw is not None and str(raw) == expected:
                return True
    return False


def _outcome(raw: JsonObj, rule: OutcomeRule) -> bool | None:
    """Whether the span's ``rule.key`` attribute means failure; None if absent or not a number
    or boolean. String values are never decoded."""
    for attr in _list(raw, "attributes"):
        if attr.get("key") != rule.key:
            continue
        value = attr.get("value")
        if not isinstance(value, dict):
            return None
        typed = cast(JsonObj, value)
        flag = typed.get("boolValue")
        if isinstance(flag, bool):
            return rule.failed(flag)
        for kind in ("intValue", "doubleValue"):
            number = typed.get(kind)
            if isinstance(number, bool) or number is None:
                continue
            try:
                return rule.failed(float(cast(str | int | float, number)))
            except (TypeError, ValueError):
                return None
        return None
    return None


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
    traceloop_kind = attrs.get("traceloop.span.kind")
    if traceloop_kind is not None:
        return _TRACELOOP_KINDS.get(traceloop_kind.lower(), "other")
    if attrs.get("llm.request.type") in _TRACELOOP_LLM_TYPES:
        return "llm"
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
        name = (
            attrs.get("tool.name")
            or attrs.get("gen_ai.tool.name")
            or attrs.get("traceloop.entity.name")
            or span_name.removesuffix(TRACELOOP_TOOL_SUFFIX)
        )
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
