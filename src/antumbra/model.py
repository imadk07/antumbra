"""Internal run and step model.

Structure only: these models deliberately have no field that could hold user
text, prompts, tool arguments or outputs. ``extra="forbid"`` keeps it that way.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

StepKind = Literal["llm", "tool", "retriever", "agent", "other"]


class Step(BaseModel):
    """One event in a run, reduced to its structure."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    span_id: str
    parent_span_id: str | None
    kind: StepKind
    name: str
    start_ns: int
    end_ns: int
    status: Literal["ok", "error"]
    error_type: str | None = None


class Run(BaseModel):
    """One execution of the agent: all spans of one trace, in time order."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    source: str
    steps: tuple[Step, ...]
    # Production outcome, from --outcome or --labels: True failed, False passed, None unknown.
    failed: bool | None = None
    # Eval case, from --eval-case: a hash of the case id, so repeats of one case can be grouped.
    case: str | None = None
