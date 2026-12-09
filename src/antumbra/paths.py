"""Path builder: reduce a run to an abstract path of tool calls."""

from antumbra.model import Run

AbstractPath = tuple[str, ...]

NO_TOOLS = "(no tools)"


def build_path(run: Run) -> AbstractPath:
    """Names of the run's tool and retriever steps, in order. Repeats (retries) are kept."""
    return tuple(s.name for s in run.steps if s.kind in ("tool", "retriever"))


def format_path(path: AbstractPath) -> str:
    """Human-readable path, e.g. ``lookup_order > ask_user``."""
    return " > ".join(path) if path else NO_TOOLS
