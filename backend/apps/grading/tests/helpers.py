"""Shared fixtures-as-functions for the grading tests."""

from itertools import chain, combinations

from apps.grading import api
from apps.grading.numbers import fraction_to_str

OPTIONS_ABCD = {"options": [{"id": i, "content_md": i.upper()} for i in "abcd"]}
KEY_AC = {"correct": ["a", "c"]}

# Every one of the 16 selections of a/b/c/d, in a fixed readable order.
ALL_SUBSETS = [
    "".join(c) for c in chain.from_iterable(combinations("abcd", k) for k in range(5))
]


def score_of(strategy: str, params: dict, selection: str, *, definition=None, key=None) -> str:
    """Exact score string for selecting the option letters in ``selection``."""
    result = api.grade(
        "msq", definition or OPTIONS_ABCD, key or KEY_AC, strategy, params, {"selected": list(selection)}
    )
    return fraction_to_str(result.score)


def msq_table(strategy: str, params: dict) -> dict[str, str]:
    return {s: score_of(strategy, params, s) for s in ALL_SUBSETS}
