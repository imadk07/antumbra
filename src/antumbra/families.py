"""Path comparer, option A (spec §8): tool-name n-gram bags.

Two paths are in the same family when their multisets of tool-name n-grams,
padded with start ``^`` and end ``$`` markers, are equal. ``n`` is the detail
level: n=1 keeps which tools ran and how often; n=2 also keeps adjacent order,
so a retry (``a > a``) or a reordering is a different family.

Option B will replace this module behind the same idea: a key per path.
"""

from collections import Counter

from antumbra.paths import AbstractPath

FamilyKey = tuple[tuple[AbstractPath, int], ...]

START = "^"
END = "$"


def ngram_key(path: AbstractPath, n: int = 2) -> FamilyKey:
    """The sorted multiset of n-grams over ``^ + path + $``."""
    if n < 1:
        raise ValueError(f"n-gram size must be at least 1, got {n}")
    padded: AbstractPath = (START, *path, END)
    # max(1, ...): a path shorter than n still yields one (whole, padded) gram.
    grams = [padded[i : i + n] for i in range(max(1, len(padded) - n + 1))]
    return tuple(sorted(Counter(grams).items()))


def method_name(n: int, *, outcomes: bool = False, collapse_repeats: bool = False) -> str:
    """The method as text. Results with different methods have incomparable families."""
    options = "".join(
        [", outcomes" if outcomes else "", ", collapse-repeats" if collapse_repeats else ""]
    )
    return f"tool-ngram-bag(n={n}{options})"
