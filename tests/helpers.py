"""Test helpers: build Runs directly, without going through trace files."""

from antumbra.model import Run, Step, StepKind


def make_run(
    run_id: str, tools: list[str], *, with_llm: bool = True, failed: frozenset[int] = frozenset()
) -> Run:
    """A run calling ``tools`` in order; tool calls whose index is in ``failed`` have an error."""
    steps: list[Step] = []
    t = 0

    def add(kind: StepKind, name: str, error: bool = False) -> None:
        nonlocal t
        steps.append(
            Step(
                span_id=f"{run_id}-{len(steps)}",
                parent_span_id=None,
                kind=kind,
                name=name,
                start_ns=t,
                end_ns=t + 1,
                status="error" if error else "ok",
            )
        )
        t += 10

    add("agent", "agent")
    if with_llm:
        add("llm", "llm")
    for i, tool in enumerate(tools):
        add("tool", tool, i in failed)
    return Run(run_id=run_id, source="test", steps=tuple(steps))
