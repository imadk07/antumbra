"""Production outcome signals: which runs failed, from a trace attribute or a labels file.

Only a pass or fail per run is kept. The attribute's value is compared and
dropped; string values are never read, so free text such as feedback comments
cannot reach a report. A labels file holds run ids and true/false only.
"""

import json
import operator
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from antumbra.model import Run

_RULE = re.compile(r"^\s*([^<>=!\s]+)\s*(<=|>=|!=|=|<|>)\s*(\S+)\s*$")
_OPS: dict[str, Callable[[float, float], bool]] = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "=": operator.eq,
    "!=": operator.ne,
}


@dataclass(frozen=True)
class OutcomeRule:
    """``key OP value``: a run fails when one of its spans has ``key`` and the comparison holds.

    A run with no span carrying ``key`` (as a number or a boolean) is unlabelled.
    """

    key: str
    op: str
    value: float | bool

    def failed(self, attr: float | bool) -> bool | None:
        """Whether ``attr`` means failure, or None when its type does not fit the rule."""
        if isinstance(self.value, bool) != isinstance(attr, bool):
            return None
        return _OPS[self.op](attr, self.value)

    def __str__(self) -> str:
        value = str(self.value).lower() if isinstance(self.value, bool) else f"{self.value:g}"
        return f"{self.key}{self.op}{value}"


def parse_outcome(text: str) -> OutcomeRule:
    """Parse ``--outcome``, e.g. ``feedback.score<0.5`` or ``escalated=true``."""
    m = _RULE.match(text)
    if m is None:
        raise ValueError("--outcome must look like KEY<NUMBER, KEY>=NUMBER or KEY=true")
    key, op, raw = m.groups()
    if raw.lower() in ("true", "false"):
        if op not in ("=", "!="):
            raise ValueError("--outcome compares true or false with = or != only")
        return OutcomeRule(key, op, raw.lower() == "true")
    try:
        return OutcomeRule(key, op, float(raw))
    except ValueError:
        raise ValueError("--outcome must compare with a number, true or false") from None


def read_labels(path: Path) -> dict[str, bool]:
    """Labels, one `{"run_id": ..., "failed": true|false}` per line. Errors never show content."""
    labels: dict[str, bool] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError) as e:
        raise ValueError(f"{path}: cannot read labels ({type(e).__name__})") from None
    for lineno, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            raise ValueError(f"{path}:{lineno}: invalid JSON") from None
        fields = cast(dict[str, object], row) if isinstance(row, dict) else {}
        run_id, failed = fields.get("run_id"), fields.get("failed")
        if not isinstance(run_id, str) or not isinstance(failed, bool):
            raise ValueError(f'{path}:{lineno}: expected {{"run_id": string, "failed": bool}}')
        labels[run_id] = failed
    return labels


def apply_labels(
    runs: Sequence[Run], labels: dict[str, bool], warnings: list[str] | None = None
) -> list[Run]:
    """``runs`` with ``failed`` set from ``labels``, which win over an ``--outcome`` attribute."""
    known = {r.run_id for r in runs}
    unknown = sum(1 for run_id in labels if run_id not in known)
    if unknown and warnings is not None:
        warnings.append(
            f"{unknown:,} label{'s' if unknown != 1 else ''} name no production run; "
            "check that run ids are trace ids (or session ids with --group-by session)."
        )
    return [
        r.model_copy(update={"failed": labels[r.run_id]}) if r.run_id in labels else r for r in runs
    ]
