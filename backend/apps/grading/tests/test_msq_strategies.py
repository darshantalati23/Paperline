"""All 16 selections of a 4-option MSQ (correct = a, c) for every MSQ strategy.

Expected values are written out by hand: b and d are the incorrect options.
"""

import pytest

from apps.grading import api
from apps.grading.numbers import fraction_to_str

from .helpers import KEY_AC, OPTIONS_ABCD, msq_table, score_of


def expected(**by_subset):
    """Build a full 16-row table; keys are subset strings, '_' means the empty set."""
    table = {("" if k == "_" else k): v for k, v in by_subset.items()}
    assert len(table) == 16
    return table


def test_msq_exact_with_penalty():
    params = {"correct": "4", "incorrect": "-2", "unanswered": "0"}
    assert msq_table("msq_exact", params) == expected(
        _="0", a="-2", b="-2", c="-2", d="-2", ab="-2", ac="4", ad="-2", bc="-2", bd="-2",
        cd="-2", abc="-2", abd="-2", acd="-2", bcd="-2", abcd="-2",
    )  # fmt: skip
    assert api.score_bounds("msq", OPTIONS_ABCD, KEY_AC, "msq_exact", params) == (-2, 4)


def test_msq_exact_no_penalty():
    table = msq_table("msq_exact", {"correct": "2"})
    assert table["ac"] == "2"
    assert {v for k, v in table.items() if k != "ac"} == {"0"}


def test_msq_subset_partial_jee_advanced():
    params = {"full": "4", "per_correct": "1", "incorrect": "-2", "unanswered": "0"}
    assert msq_table("msq_subset_partial", params) == expected(
        _="0", a="1", b="-2", c="1", d="-2", ab="-2", ac="4", ad="-2", bc="-2", bd="-2",
        cd="-2", abc="-2", abd="-2", acd="-2", bcd="-2", abcd="-2",
    )  # fmt: skip
    assert api.score_bounds("msq", OPTIONS_ABCD, KEY_AC, "msq_subset_partial", params) == (-2, 4)


def test_msq_proportional():
    params = {"full": "4", "incorrect": "-1", "unanswered": "0"}
    assert msq_table("msq_proportional", params) == expected(
        _="0", a="2", b="-1", c="2", d="-1", ab="-1", ac="4", ad="-1", bc="-1", bd="-1",
        cd="-1", abc="-1", abd="-1", acd="-1", bcd="-1", abcd="-1",
    )  # fmt: skip
    assert api.score_bounds("msq", OPTIONS_ABCD, KEY_AC, "msq_proportional", params) == (-1, 4)


def test_msq_proportional_uses_exact_fractions():
    key = {"correct": ["a", "b", "c"]}
    assert score_of("msq_proportional", {"full": "4"}, "ab", key=key) == "8/3"
    assert score_of("msq_proportional", {"full": "4"}, "a", key=key) == "4/3"


def test_msq_weighted_with_clamping():
    params = {"weights": {"a": "2", "b": "-1", "c": "2", "d": "-1"}, "min_score": "-2", "max_score": "4"}
    assert msq_table("msq_weighted", params) == expected(
        _="0", a="2", b="-1", c="2", d="-1", ab="1", ac="4", ad="1", bc="1", bd="-2",
        cd="1", abc="3", abd="0", acd="3", bcd="0", abcd="2",
    )  # fmt: skip
    assert api.score_bounds("msq", OPTIONS_ABCD, KEY_AC, "msq_weighted", params) == (-2, 4)


def test_msq_weighted_clamp_applies():
    params = {"weights": {"a": "5", "b": "-9", "c": "5", "d": "0"}, "min_score": "-3", "max_score": "6"}
    assert score_of("msq_weighted", params, "ac") == "6"  # 10 clamped down
    assert score_of("msq_weighted", params, "b") == "-3"  # -9 clamped up
    assert api.score_bounds("msq", OPTIONS_ABCD, KEY_AC, "msq_weighted", params) == (-3, 6)


def test_msq_correct_minus_incorrect():
    params = {"per_correct": "1", "per_incorrect": "1", "min_score": "-1", "max_score": "2"}
    assert msq_table("msq_correct_minus_incorrect", params) == expected(
        _="0", a="1", b="-1", c="1", d="-1", ab="0", ac="2", ad="0", bc="0", bd="-1",
        cd="0", abc="1", abd="-1", acd="1", bcd="-1", abcd="0",
    )  # fmt: skip
    assert api.score_bounds("msq", OPTIONS_ABCD, KEY_AC, "msq_correct_minus_incorrect", params) == (-1, 2)


def test_msq_correct_minus_incorrect_fractional_values():
    params = {"per_correct": "1/2", "per_incorrect": "1/3"}
    assert score_of("msq_correct_minus_incorrect", params, "abd") == "-1/6"  # 1/2 - 2/3


def test_msq_combination():
    params = {
        "combinations": [
            {"options": ["a", "c"], "score": "4"},
            {"options": ["c"], "score": "1"},
            {"options": ["a"], "score": "1"},
        ],
        "default": "-1",
        "unanswered": "0",
    }
    assert msq_table("msq_combination", params) == expected(
        _="0", a="1", b="-1", c="1", d="-1", ab="-1", ac="4", ad="-1", bc="-1", bd="-1",
        cd="-1", abc="-1", abd="-1", acd="-1", bcd="-1", abcd="-1",
    )  # fmt: skip
    assert api.score_bounds("msq", OPTIONS_ABCD, KEY_AC, "msq_combination", params) == (-1, 4)


def test_msq_rules_example_matches_jee_table():
    from apps.grading.builtin import BUILTIN_PRESETS

    params = next(p for p in BUILTIN_PRESETS if p[0] == "msq-rules-example")[4]
    assert msq_table("msq_rules", params) == expected(
        _="0", a="1", b="-2", c="1", d="-2", ab="-2", ac="4", ad="-2", bc="-2", bd="-2",
        cd="-2", abc="-2", abd="-2", acd="-2", bcd="-2", abcd="-2",
    )  # fmt: skip
    assert api.score_bounds("msq", OPTIONS_ABCD, KEY_AC, "msq_rules", params) == (-2, 4)


def test_accepted_alternative_set_is_exact():
    key = {"correct": ["a", "c"], "accepted_sets": [["a", "c", "d"]]}
    params = {"correct": "4", "incorrect": "-2"}
    assert score_of("msq_exact", params, "acd", key=key) == "4"
    assert score_of("msq_exact", params, "ac", key=key) == "4"
    assert score_of("msq_exact", params, "ad", key=key) == "-2"


def test_ids_other_than_abcd_and_selection_order_irrelevant():
    definition = {"options": [{"id": i, "content_md": i} for i in ("x9", "k2", "m5", "z1")]}
    key = {"correct": ["m5", "x9"]}
    params = {"full": "4", "per_correct": "1", "incorrect": "-2"}
    forward = api.grade("msq", definition, key, "msq_subset_partial", params, {"selected": ["x9", "m5"]})
    shuffled = api.grade("msq", definition, key, "msq_subset_partial", params, {"selected": ["m5", "x9"]})
    assert forward.score == shuffled.score == 4
    assert api.normalize_response("msq", definition, {"selected": ["m5", "x9"]}) == api.normalize_response(
        "msq", definition, {"selected": ["x9", "m5"]}
    )
    partial = api.grade("msq", definition, key, "msq_subset_partial", params, {"selected": ["m5"]})
    assert (partial.score, partial.classification) == (1, "partial")
    wrong = api.grade("msq", definition, key, "msq_subset_partial", params, {"selected": ["m5", "z1"]})
    assert (wrong.score, wrong.classification) == (-2, "incorrect")


def test_classification_and_explanation():
    params = {"full": "4", "per_correct": "1", "incorrect": "-2"}
    key = {"correct": ["a", "b", "c"]}
    result = api.grade("msq", OPTIONS_ABCD, key, "msq_subset_partial", params, {"selected": ["a", "b"]})
    assert result.explanation == "2 of 3 correct options selected and no incorrect option: +2 (partial credit)."
    assert result.classification == "partial"
    assert result.max_score == 4
    blank = api.grade("msq", OPTIONS_ABCD, key, "msq_subset_partial", params, None)
    assert blank.classification == "unanswered" and blank.score == 0
    full = api.grade("msq", OPTIONS_ABCD, key, "msq_subset_partial", params, {"selected": ["a", "b", "c"]})
    assert full.classification == "correct"


@pytest.mark.parametrize(
    "strategy,params",
    [
        ("msq_exact", {"correct": "4", "incorrect": "-2"}),
        ("msq_subset_partial", {"full": "4", "per_correct": "1", "incorrect": "-2"}),
        ("msq_weighted", {"weights": {"a": "2", "b": "-1", "c": "2", "d": "-1"}}),
    ],
)
def test_unanswered_score_param_is_used(strategy, params):
    result = api.grade("msq", OPTIONS_ABCD, KEY_AC, strategy, {**params, "unanswered": "-1/2"}, {"selected": []})
    assert fraction_to_str(result.score) == "-1/2"
    assert result.classification == "unanswered"
