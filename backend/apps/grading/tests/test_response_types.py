"""Numeric rule edges, response normalisation, empty answers and definition/answer-key validation."""

import pytest

from apps.grading import api
from apps.grading.api import ResponseInvalid

from .test_simple_strategies import MATCHING, MATCHING_KEY, MULTI, MULTI_KEY, ORDERING, ORDERING_KEY
from .helpers import OPTIONS_ABCD

FIXED = {"correct": "4", "incorrect": "-1", "unanswered": "0"}


def numeric(key, value, definition=None, params=FIXED):
    return api.grade("numerical", definition or {}, key, "fixed", params, {"value": value})


def exact(value):
    return {"accepted": [{"type": "exact", "value": value}]}


# --- numeric rules -------------------------------------------------------------


@pytest.mark.parametrize("text", ["2.5", "2.50", "+2.5", "2.5000", "02.5"])
def test_exact_matches_equivalent_spellings(text):
    assert numeric(exact("2.5"), text).classification == "correct"


def test_exact_is_not_a_float_comparison():
    assert numeric(exact("0.3"), "0.30").classification == "correct"
    assert numeric(exact("0.3"), "0.30000000000000004").classification == "incorrect"
    assert numeric(exact("1/3"), "0.3333").classification == "incorrect"


def test_range_inclusive_and_exclusive_edges():
    half_open = {"accepted": [{"type": "range", "min": "2.4", "max": "2.6", "min_inclusive": True, "max_inclusive": False}]}
    assert numeric(half_open, "2.4").classification == "correct"
    assert numeric(half_open, "2.6").classification == "incorrect"
    assert numeric(half_open, "2.5999").classification == "correct"
    assert numeric(half_open, "2.3999").classification == "incorrect"
    open_low = {"accepted": [{"type": "range", "min": "2.4", "max": "2.6", "min_inclusive": False, "max_inclusive": True}]}
    assert numeric(open_low, "2.4").classification == "incorrect"
    assert numeric(open_low, "2.6").classification == "correct"
    default_closed = {"accepted": [{"type": "range", "min": "2.4", "max": "2.6"}]}
    assert numeric(default_closed, "2.4").classification == numeric(default_closed, "2.6").classification == "correct"


def test_negative_numbers_and_ranges():
    assert numeric(exact("-2.5"), "-2.5").classification == "correct"
    assert numeric(exact("-2.5"), "2.5").classification == "incorrect"
    neg_range = {"accepted": [{"type": "range", "min": "-3", "max": "-2"}]}
    assert numeric(neg_range, "-2.5").classification == "correct"
    assert numeric(neg_range, "-3").classification == "correct"
    assert numeric(neg_range, "-3.01").classification == "incorrect"
    assert numeric(neg_range, "-1.99").classification == "incorrect"


def test_absolute_tolerance_edges():
    key = {"accepted": [{"type": "tolerance", "value": "9.8", "absolute": "0.05"}]}
    assert numeric(key, "9.85").classification == "correct"
    assert numeric(key, "9.75").classification == "correct"
    assert numeric(key, "9.851").classification == "incorrect"
    assert numeric(key, "9.749").classification == "incorrect"


def test_relative_tolerance_edges_including_negative_target():
    key = {"accepted": [{"type": "tolerance", "value": "9.8", "relative": "0.01"}]}  # +/- 0.098
    assert numeric(key, "9.898").classification == "correct"
    assert numeric(key, "9.702").classification == "correct"
    assert numeric(key, "9.8981").classification == "incorrect"
    neg = {"accepted": [{"type": "tolerance", "value": "-100", "relative": "1/100"}]}  # +/- 1
    assert numeric(neg, "-101").classification == "correct"
    assert numeric(neg, "-98.9").classification == "incorrect"


def test_multiple_accepted_rules_any_may_match():
    key = {"accepted": [{"type": "exact", "value": "1"}, {"type": "range", "min": "10", "max": "11"}]}
    assert numeric(key, "10.5").classification == "correct"
    assert numeric(key, "1").classification == "correct"
    assert numeric(key, "5").classification == "incorrect"


def test_partial_ranges_award_fraction_of_correct_marks():
    key = {
        "accepted": [{"type": "exact", "value": "2.5"}],
        "partial": [
            {"match": {"type": "range", "min": "2", "max": "3"}, "fraction": "1/2"},
            {"match": {"type": "range", "min": "1", "max": "4"}, "fraction": "1/4"},
        ],
    }
    full = numeric(key, "2.5")
    assert (full.score, full.classification) == (4, "correct")
    half = numeric(key, "2.9")  # first matching partial entry wins
    assert (half.score, half.classification) == (2, "partial")
    quarter = numeric(key, "3.5")
    assert (quarter.score, quarter.classification) == (1, "partial")
    miss = numeric(key, "9")
    assert (miss.score, miss.classification) == (-1, "incorrect")
    assert api.score_bounds("numerical", {}, key, "fixed", FIXED) == (-1, 4)


def test_numeric_response_validation():
    d = {"integer_only": False}
    assert api.normalize_response("numerical", d, {"value": " 3 "}) == {"value": "3"}
    assert api.normalize_response("numerical", d, {"value": ".5"}) == {"value": ".5"}
    assert api.normalize_response("numerical", d, {"value": "-2.5"}) == {"value": "-2.5"}
    for bad in ("abc", "1e3", "1,5", "--1", "1.2.3", "0x10", "NaN", "inf", "1/2"):
        with pytest.raises(ResponseInvalid):
            api.normalize_response("numerical", d, {"value": bad})
    with pytest.raises(ResponseInvalid):
        api.normalize_response("numerical", d, {"value": 1.5})  # floats are rejected
    with pytest.raises(ResponseInvalid):
        api.normalize_response("numerical", d, {"value": True})


def test_integer_only_enforced():
    d = {"integer_only": True}
    assert api.normalize_response("numerical", d, {"value": "3"}) == {"value": "3"}
    assert api.normalize_response("numerical", d, {"value": "3.0"}) == {"value": "3.0"}
    with pytest.raises(ResponseInvalid):
        api.normalize_response("numerical", d, {"value": "3.5"})


# --- empty answers and invalid payloads ---------------------------------------------


@pytest.mark.parametrize(
    "qtype,definition,payload",
    [
        ("mcq", OPTIONS_ABCD, None),
        ("mcq", OPTIONS_ABCD, {"selected": None}),
        ("mcq", OPTIONS_ABCD, {"selected": ""}),
        ("msq", OPTIONS_ABCD, {"selected": []}),
        ("msq", OPTIONS_ABCD, {"selected": None}),
        ("true_false", {}, {"value": None}),
        ("numerical", {}, {"value": ""}),
        ("numerical", {}, {"value": "   "}),
        ("text", {"max_length": 10}, {"value": "   "}),
        ("matching", MATCHING, {"pairs": {}}),
        ("matching", MATCHING, {"pairs": {"l1": "", "l2": None}}),
        ("ordering", ORDERING, {"order": []}),
        ("multi_numerical", MULTI, {"values": {"f1": "", "f2": "  "}}),
        ("multi_numerical", MULTI, {"values": {}}),
    ],
)
def test_blank_payloads_normalise_to_none(qtype, definition, payload):
    assert api.normalize_response(qtype, definition, payload) is None


@pytest.mark.parametrize(
    "qtype,definition,payload",
    [
        ("mcq", OPTIONS_ABCD, {"selected": "zz"}),
        ("mcq", OPTIONS_ABCD, {"selected": ["a"]}),
        ("mcq", OPTIONS_ABCD, {"selected": "a", "extra": 1}),
        ("mcq", OPTIONS_ABCD, "a"),
        ("msq", OPTIONS_ABCD, {"selected": ["a", "a"]}),
        ("msq", OPTIONS_ABCD, {"selected": ["a", "q"]}),
        ("msq", OPTIONS_ABCD, {"selected": "a"}),
        ("true_false", {}, {"value": "true"}),
        ("text", {"max_length": 3}, {"value": "abcd"}),
        ("matching", MATCHING, {"pairs": {"l9": "r1"}}),
        ("matching", MATCHING, {"pairs": {"l1": "r9"}}),
        ("matching", MATCHING, {"pairs": {"l1": "r1", "l2": "r1"}}),
        ("ordering", ORDERING, {"order": ["i1", "i2"]}),
        ("ordering", ORDERING, {"order": ["i1", "i1", "i2"]}),
        ("ordering", ORDERING, {"order": ["i1", "i2", "i9"]}),
        ("multi_numerical", MULTI, {"values": {"f9": "1"}}),
        ("multi_numerical", MULTI, {"values": {"f1": "abc"}}),
    ],
)
def test_invalid_payloads_raise(qtype, definition, payload):
    with pytest.raises(ResponseInvalid):
        api.normalize_response(qtype, definition, payload)


def test_canonical_forms():
    assert api.normalize_response("msq", OPTIONS_ABCD, {"selected": ["c", "a"]}) == {"selected": ["a", "c"]}
    assert api.normalize_response("text", {"max_length": 20}, {"value": "  hi  "}) == {"value": "hi"}
    assert api.normalize_response("matching", MATCHING, {"pairs": {"l2": "r1", "l1": "r2"}}) == {"pairs": {"l1": "r2", "l2": "r1"}}
    assert api.normalize_response("multi_numerical", MULTI, {"values": {"f2": " 4 ", "f1": ""}}) == {"values": {"f2": "4"}}


# --- definition / answer key validation ---------------------------------------------


def codes(issues, level="error"):
    return {i.code for i in issues if i.level == level}


def test_definition_validation():
    assert api.validate_definition("mcq", OPTIONS_ABCD) == []
    assert "item_count" in codes(api.validate_definition("mcq", {"options": [{"id": "a", "content_md": "x"}]}))
    dup = {"options": [{"id": "a", "content_md": "x"}, {"id": "a", "content_md": "y"}]}
    assert "duplicate_id" in codes(api.validate_definition("msq", dup))
    blank = {"options": [{"id": "a", "content_md": "x"}, {"id": "b", "content_md": " "}]}
    assert "empty_content" in codes(api.validate_definition("mcq", blank))
    eleven = {"options": [{"id": f"o{i}", "content_md": "x"} for i in range(11)]}
    assert "item_count" in codes(api.validate_definition("mcq", eleven))
    assert "too_few_right" in codes(
        api.validate_definition("matching", {"left": MATCHING["left"], "right": MATCHING["right"][:2]})
    )
    assert api.validate_definition("ordering", ORDERING) == []
    assert "invalid_max_length" in codes(api.validate_definition("text", {"max_length": 0}))


def test_answer_key_validation():
    assert api.validate_answer_key("msq", OPTIONS_ABCD, {"correct": ["a", "c"]}) == []
    assert "unknown_option_ref" in codes(api.validate_answer_key("msq", OPTIONS_ABCD, {"correct": ["z"]}))
    assert "empty_correct" in codes(api.validate_answer_key("msq", OPTIONS_ABCD, {"correct": []}))
    assert "duplicate_id" in codes(api.validate_answer_key("msq", OPTIONS_ABCD, {"correct": ["a", "a"]}))
    bad_set = {"correct": ["a"], "accepted_sets": [["a", "z"]]}
    assert "unknown_option_ref" in codes(api.validate_answer_key("msq", OPTIONS_ABCD, bad_set))
    # numerical
    assert api.validate_answer_key("numerical", {}, exact("1")) == []
    inverted = {"accepted": [{"type": "range", "min": "5", "max": "1"}]}
    bad = api.validate_answer_key("numerical", {}, inverted)
    assert bad and bad[0].path.startswith("answer_key.accepted[0]")
    both = {"accepted": [{"type": "tolerance", "value": "1", "absolute": "1", "relative": "1"}]}
    assert api.validate_answer_key("numerical", {}, both)
    too_big = {"accepted": [{"type": "exact", "value": "1"}], "partial": [{"match": {"type": "exact", "value": "2"}, "fraction": "3/2"}]}
    assert api.validate_answer_key("numerical", {}, too_big)
    assert api.validate_answer_key("numerical", {}, {"accepted": []})
    # matching / ordering / multi
    assert api.validate_answer_key("matching", MATCHING, MATCHING_KEY) == []
    assert "missing_pair" in codes(api.validate_answer_key("matching", MATCHING, {"pairs": {"l1": "r1"}}))
    assert "not_permutation" in codes(api.validate_answer_key("ordering", ORDERING, {"order": ["i1", "i2"]}))
    assert api.validate_answer_key("ordering", ORDERING, ORDERING_KEY) == []
    assert api.validate_answer_key("multi_numerical", MULTI, MULTI_KEY) == []
    assert "missing_field_key" in codes(api.validate_answer_key("multi_numerical", MULTI, {"fields": {"f1": MULTI_KEY["fields"]["f1"]}}))
    assert api.validate_answer_key("true_false", {}, {"correct": True}) == []
    assert api.validate_answer_key("true_false", {}, {"correct": "yes"})
    assert api.validate_answer_key("text", {}, {"accepted": []})
    assert api.validate_answer_key("text", {}, {"accepted": ["x"]}) == []
