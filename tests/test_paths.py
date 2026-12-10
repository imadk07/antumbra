from helpers import make_run

from antumbra.families import ngram_key
from antumbra.paths import ToolNames, build_path, format_path


def test_build_path_keeps_retries_and_skips_llm() -> None:
    run = make_run("r1", ["lookup_order", "lookup_order", "ask_user"])

    assert build_path(run) == ("lookup_order", "lookup_order", "ask_user")


def test_ngram_key_detail_levels() -> None:
    # bigrams see order and retries
    assert ngram_key(("a", "b"), n=2) != ngram_key(("b", "a"), n=2)
    assert ngram_key(("a", "a", "b"), n=2) != ngram_key(("a", "b"), n=2)
    # unigrams see only which tools ran, how often
    assert ngram_key(("a", "b"), n=1) == ngram_key(("b", "a"), n=1)
    assert ngram_key(("a", "a", "b"), n=1) != ngram_key(("a", "b"), n=1)


def test_empty_path() -> None:
    run = make_run("r0", [])

    assert build_path(run) == ()
    assert format_path(()) == "(no tools)"
    assert ngram_key(()) == ngram_key(())
    assert ngram_key(()) != ngram_key(("a",))


def test_tool_names_ignore_and_rename_by_glob_first_rule_wins() -> None:
    run = make_run("r1", ["debug_dump", "search_v2", "search_v3", "ask_user"])
    names = ToolNames(
        ignore=("debug_*",), rename=(("search_v*", "search"), ("search_v2", "unused"))
    )

    assert build_path(run, names) == ("search", "search", "ask_user")


def test_outcomes_mark_failures_and_collapse_merges_only_identical_neighbours() -> None:
    run = make_run("r1", ["search", "search", "search", "ask_user"])
    first = run.steps[2].model_copy(update={"status": "error"})  # steps: agent, llm, tools...
    run = run.model_copy(update={"steps": (*run.steps[:2], first, *run.steps[3:])})

    assert build_path(run, outcomes=True) == ("search (error)", "search", "search", "ask_user")
    assert build_path(run, collapse_repeats=True) == ("search", "ask_user")
    assert build_path(run, outcomes=True, collapse_repeats=True) == (
        "search (error)",
        "search",
        "ask_user",
    )
