"""fixed, fractional_negative, true/false, text, component strategies and marking summaries."""

from fractions import Fraction

import pytest

from apps.grading import api
from apps.grading.numbers import display_score, fraction_to_str

from .helpers import OPTIONS_ABCD

MCQ_KEY = {"correct": ["b"]}


def grade_mcq(strategy, params, selected):
    payload = None if selected is None else {"selected": selected}
    return api.grade("mcq", OPTIONS_ABCD, MCQ_KEY, strategy, params, payload)


def test_fixed_mcq_all_outcomes():
    params = {"correct": "4", "incorrect": "-1", "unanswered": "0"}
    assert (grade_mcq("fixed", params, "b").score, grade_mcq("fixed", params, "b").classification) == (4, "correct")
    assert (grade_mcq("fixed", params, "a").score, grade_mcq("fixed", params, "a").classification) == (-1, "incorrect")
    blank = grade_mcq("fixed", params, None)
    assert (blank.score, blank.classification, blank.max_score) == (0, "unanswered", 4)


def test_mcq_with_several_accepted_options():
    key = {"correct": ["a", "b"]}
    params = {"correct": "1"}
    assert api.grade("mcq", OPTIONS_ABCD, key, "fixed", params, {"selected": "a"}).score == 1
    assert api.grade("mcq", OPTIONS_ABCD, key, "fixed", params, {"selected": "b"}).score == 1
    assert api.grade("mcq", OPTIONS_ABCD, key, "fixed", params, {"selected": "c"}).score == 0


def test_true_false():
    key, params = {"correct": False}, {"correct": "1", "incorrect": "0"}
    assert api.grade("true_false", {}, key, "fixed", params, {"value": False}).score == 1
    assert api.grade("true_false", {}, key, "fixed", params, {"value": True}).classification == "incorrect"
    assert api.grade("true_false", {}, key, "fixed", params, {"value": None}).classification == "unanswered"


def test_gate_negative_marking_is_exact():
    params = {"marks": "1", "negative_fraction": "1/3", "unanswered": "0"}
    wrong = [grade_mcq("fractional_negative", params, "a") for _ in range(3)]
    assert fraction_to_str(wrong[0].score) == "-1/3"
    assert sum(r.score for r in wrong) == Fraction(-1)  # no float drift
    assert display_score(wrong[0].score) == "-0.33"
    assert grade_mcq("fractional_negative", params, "b").score == 1
    two = {"marks": "2", "negative_fraction": "1/3"}
    assert fraction_to_str(grade_mcq("fractional_negative", two, "c").score) == "-2/3"
    assert api.score_bounds("mcq", OPTIONS_ABCD, MCQ_KEY, "fractional_negative", two) == (Fraction(-2, 3), 2)


def test_text_matching_flags():
    definition = {"max_length": 50}
    key = {"accepted": ["New  Delhi", "Delhi"], "case_sensitive": False, "normalize_whitespace": True}
    params = {"correct": "1"}

    def run(text, k=key):
        return api.grade("text", definition, k, "fixed", params, {"value": text}).score

    assert run("new delhi") == 1
    assert run("  DELHI ") == 1
    assert run("new\tdelhi") == 1
    assert run("Mumbai") == 0
    strict = {"accepted": ["Paris"], "case_sensitive": True, "normalize_whitespace": False}
    assert run("Paris", strict) == 1
    assert run("paris", strict) == 0
    assert run("Pa ris", {"accepted": ["Pa ris"], "normalize_whitespace": False}) == 1
    assert run("Pa  ris", {"accepted": ["Pa ris"], "normalize_whitespace": False}) == 0


# --- component strategy ------------------------------------------------------

MATCHING = {
    "left": [{"id": f"l{i}", "content_md": str(i)} for i in (1, 2, 3)],
    "right": [{"id": f"r{i}", "content_md": str(i)} for i in (1, 2, 3, 4)],
}
MATCHING_KEY = {"pairs": {"l1": "r2", "l2": "r1", "l3": "r3"}}
ORDERING = {"items": [{"id": f"i{i}", "content_md": str(i)} for i in (1, 2, 3)]}
ORDERING_KEY = {"order": ["i3", "i1", "i2"]}
MULTI = {"fields": [{"id": f, "label": f} for f in ("f1", "f2", "f3")]}
MULTI_KEY = {"fields": {f"f{i}": {"accepted": [{"type": "exact", "value": str(i)}]} for i in (1, 2, 3)}}


def test_matching_per_pair_and_all_or_nothing():
    per = {"mode": "per_component", "per_component": "1", "per_wrong": "1/2"}
    res = api.grade("matching", MATCHING, MATCHING_KEY, "component", per, {"pairs": {"l1": "r2", "l2": "r3", "l3": "r3"}})
    # l3 reuses r3 -> invalid response (right item matched twice) is graded unanswered
    assert res.classification == "unanswered" and "invalid_response" in res.details
    res = api.grade("matching", MATCHING, MATCHING_KEY, "component", per, {"pairs": {"l1": "r2", "l2": "r4", "l3": "r3"}})
    assert fraction_to_str(res.score) == "3/2"  # 2 correct - 1/2 for the wrong pair
    assert res.classification == "partial" and res.max_score == 3
    partial = api.grade("matching", MATCHING, MATCHING_KEY, "component", per, {"pairs": {"l1": "r2"}})
    assert partial.score == 1  # unattempted pairs cost nothing

    aon = {"mode": "all_or_nothing", "full": "4", "incorrect": "-1"}
    assert api.grade("matching", MATCHING, MATCHING_KEY, "component", aon, {"pairs": MATCHING_KEY["pairs"]}).score == 4
    assert api.grade("matching", MATCHING, MATCHING_KEY, "component", aon, {"pairs": {"l1": "r2"}}).score == -1


def test_ordering_components():
    per = {"mode": "per_component", "per_component": "1"}
    exact = api.grade("ordering", ORDERING, ORDERING_KEY, "component", per, {"order": ["i3", "i1", "i2"]})
    assert (exact.score, exact.classification) == (3, "correct")
    one = api.grade("ordering", ORDERING, ORDERING_KEY, "component", per, {"order": ["i3", "i2", "i1"]})
    assert (one.score, one.classification) == (1, "partial")
    assert one.explanation == "1 of 3 positions correct: +1 (partial credit)."
    none = api.grade("ordering", ORDERING, ORDERING_KEY, "component", per, {"order": ["i1", "i2", "i3"]})
    assert (none.score, none.classification) == (0, "incorrect")
    aon = {"mode": "all_or_nothing", "full": "4"}
    assert api.grade("ordering", ORDERING, ORDERING_KEY, "component", aon, {"order": ["i3", "i2", "i1"]}).score == 0


def test_multi_numerical_components():
    per = {"mode": "per_component", "per_component": "2", "per_wrong": "1"}
    res = api.grade("multi_numerical", MULTI, MULTI_KEY, "component", per, {"values": {"f1": "1", "f2": "9", "f3": ""}})
    assert res.score == 1  # +2 for f1, -1 for f2, f3 blank
    assert res.details["facts"]["components_attempted"] == 2
    assert api.score_bounds("multi_numerical", MULTI, MULTI_KEY, "component", per) == (-3, 6)
    all_right = api.grade("multi_numerical", MULTI, MULTI_KEY, "component", per, {"values": {"f1": "1", "f2": "2", "f3": "3"}})
    assert (all_right.score, all_right.classification) == (6, "correct")


def test_component_bounds_for_ordering_reflect_complete_answers():
    per = {"mode": "per_component", "per_component": "1", "per_wrong": "1"}
    # A complete ordering has wrong = n - correct; extremes are all-wrong (-3) and all-right (+3).
    assert api.score_bounds("ordering", ORDERING, ORDERING_KEY, "component", per) == (-3, 3)


@pytest.mark.parametrize("qtype", ["matching", "ordering", "multi_numerical", "mcq", "msq", "true_false", "numerical", "text"])
def test_every_type_grades_none_as_unanswered(qtype):
    cases = {
        "mcq": (OPTIONS_ABCD, MCQ_KEY, "fixed", {"correct": "4", "incorrect": "-1"}),
        "msq": (OPTIONS_ABCD, {"correct": ["a"]}, "msq_exact", {"correct": "4"}),
        "true_false": ({}, {"correct": True}, "fixed", {"correct": "1"}),
        "numerical": ({}, {"accepted": [{"type": "exact", "value": "1"}]}, "fixed", {"correct": "4"}),
        "text": ({}, {"accepted": ["x"]}, "fixed", {"correct": "1"}),
        "matching": (MATCHING, MATCHING_KEY, "component", {"mode": "per_component", "per_component": "1"}),
        "ordering": (ORDERING, ORDERING_KEY, "component", {"mode": "per_component", "per_component": "1"}),
        "multi_numerical": (MULTI, MULTI_KEY, "component", {"mode": "per_component", "per_component": "1"}),
    }
    definition, key, strategy, params = cases[qtype]
    result = api.grade(qtype, definition, key, strategy, params, None)
    assert (result.score, result.classification) == (0, "unanswered")


def test_marking_summaries_are_student_safe():
    assert api.marking_summary("mcq", "fixed", {"correct": "4", "incorrect": "-1"}) == "+4 correct, −1 incorrect, 0 unanswered"
    assert api.marking_summary("mcq", "fractional_negative", {"marks": "1", "negative_fraction": "1/3"}) == (
        "+1 correct, −1/3 incorrect, 0 unanswered"
    )
    weighted = api.marking_summary(
        "msq", "msq_weighted", {"weights": {"a": "2", "b": "-1", "c": "2", "d": "-1"}, "min_score": "-2", "max_score": "4"}
    )
    assert weighted == "Partial credit by option weights; max 4, min −2"
    combo = api.marking_summary("msq", "msq_combination", {"combinations": [{"options": ["a", "c"], "score": "4"}], "default": "-1"})
    assert combo == "Marks depend on the combination of options selected; max 4, min −1"
    from apps.grading.builtin import BUILTIN_PRESETS

    rules = next(p for p in BUILTIN_PRESETS if p[0] == "msq-rules-example")[4]
    text = api.marking_summary("msq", "msq_rules", rules)
    assert "incorrect_selected" not in text and text == "Marks depend on the options selected; max 4, min −2"
    assert api.marking_summary("matching", "component", {"mode": "per_component", "per_component": "1", "per_wrong": "1/2"}) == (
        "+1 per correct pair, −0.5 per wrong pair, 0 unanswered"
    )


def test_strategy_type_mismatch_and_unknown_strategy_raise_on_grade():
    from apps.grading.schema import GradingConfigError

    with pytest.raises(GradingConfigError):
        api.grade("msq", OPTIONS_ABCD, {"correct": ["a"]}, "fixed", {"correct": "1"}, None)
    with pytest.raises(GradingConfigError):
        api.grade("mcq", OPTIONS_ABCD, MCQ_KEY, "nope", {}, None)


def test_catalogue_describes_every_strategy():
    catalogue = {c["key"]: c for c in api.strategy_catalogue()}
    assert set(catalogue) == {
        "fixed", "fractional_negative", "msq_exact", "msq_subset_partial", "msq_proportional", "msq_weighted",
        "msq_correct_minus_incorrect", "msq_combination", "msq_rules", "msq_threshold", "msq_groups", "component",
    }  # fmt: skip
    for entry in catalogue.values():
        assert entry["label"] and entry["description"] and entry["types"]
        assert entry["params_schema"]["type"] == "object"
        assert api.validate_strategy_params(entry["key"], entry["defaults"]) == []
