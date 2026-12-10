"""Path builder: reduce a run to an abstract path of tool calls."""

from dataclasses import dataclass
from fnmatch import fnmatchcase

from antumbra.model import Run

AbstractPath = tuple[str, ...]

NO_TOOLS = "(no tools)"
ERROR_MARK = " (error)"


@dataclass(frozen=True)
class ToolNames:
    """How to clean up tool names before building paths.

    ``ignore`` drops tools whose name matches any glob. ``rename`` maps names that
    match a glob to a new name; the first matching rule wins. Both use the
    original name, for example to merge versions: ``("search_v*", "search")``.
    """

    ignore: tuple[str, ...] = ()
    rename: tuple[tuple[str, str], ...] = ()

    def rules(self) -> list[str]:
        """The rules as text, recorded in results so a baseline can be matched."""
        return [f"ignore {g}" for g in self.ignore] + [f"rename {g}={n}" for g, n in self.rename]

    def apply(self, name: str) -> str | None:
        if any(fnmatchcase(name, glob) for glob in self.ignore):
            return None
        return next((new for glob, new in self.rename if fnmatchcase(name, glob)), name)


def build_path(
    run: Run,
    names: ToolNames | None = None,
    *,
    outcomes: bool = False,
    collapse_repeats: bool = False,
) -> AbstractPath:
    """Names of the run's tool and retriever steps, in order. Repeats (retries) are kept.

    ``outcomes`` marks failed steps, e.g. ``search (error)``, so a retry after a
    failure is told apart from two calls that both worked. ``collapse_repeats``
    merges consecutive identical steps into one, after outcomes are marked, so
    ``a > a`` becomes ``a`` but ``a (error) > a`` stays.
    """
    path: list[str] = []
    for step in run.steps:
        if step.kind not in ("tool", "retriever"):
            continue
        name = step.name if names is None else names.apply(step.name)
        if name is None:
            continue
        if outcomes and step.status == "error":
            name += ERROR_MARK
        if not (collapse_repeats and path and path[-1] == name):
            path.append(name)
    return tuple(path)


def format_path(path: AbstractPath) -> str:
    """Human-readable path, e.g. ``lookup_order > ask_user``."""
    return " > ".join(path) if path else NO_TOOLS
