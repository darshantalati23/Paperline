"""V2 numeric answer keys: significant figures, decimal places and rule precedence.

All expected values are written by hand (not recomputed with the grader).
"""

import pytest

from apps.grading import api
from apps.grading.api import ResponseInvalid
from apps.grading.numbers import (
    count_decimal_places,
    count_significant_figures,
    round_places,
    round_significant,
)
from fractions import Fraction

FIXED = {"correct": "4", "incorrect": "0", "unanswered": "0"}


def score(key, text, params=FIXED, definition=None):
    result = api.grade("numerical", definition or {}, key, "fixed", params, {"value": text})
    return str(result.score)


def sf(value, figures, mode="round"):
    return {"accepted": [{"type": "significant_figures", "value": value, "figures": figures, "mode": mode}]}


def dp(value, places, rounding="half_up", exact=False):
    return {"accepted": [{"type": "decimal_places", "value": value, "places": places,
                          "rounding": rounding, "require_exact_places": exact}]}


# --- helpers ---------------------------------------------------------------


@pytest.mark.parametrize(
    "text,expected",
    [
        ("0.004050", 4), ("0.00405", 3), ("123", 3), ("1200", 2), ("1200.", 4), ("1205", 4), ("100", 1),
        ("0.5", 1), ("-0.050", 2), ("+3.0", 2), ("0", 1), ("0.00", 2), ("10.0", 3), (".5", 1), ("007", 1),
    ],
)  # fmt: skip
def test_count_significant_figures(text, expected):
    assert count_significant_figures(text) == expected


@pytest.mark.parametrize("text,expected", [("3.10", 2), ("3", 0), ("3.", 0), ("-0.500", 3), (".25", 2)])
def test_count_decimal_places(text, expected):
    assert count_decimal_places(text) == expected


@pytest.mark.parametrize(
    "value,figures,expected",
    [
        ("0.004050", 3, "0.00405"), ("2.675", 3, "2.68"), ("-2.675", 3, "-2.68"), ("1234.5", 4, "1235"),
        ("999.5", 3, "1000"), ("0.0005", 1, "0.0005"), ("123456", 2, "120000"), ("0.99951", 3, "1"), ("0", 3, "0"),
        ("1/3", 3, "0.333"), ("2/3", 2, "0.67"),
    ],
)  # fmt: skip
def test_round_significant_half_away_from_zero(value, figures, expected):
    from apps.grading.numbers import parse_number

    assert round_significant(parse_number(value), figures) == parse_number(expected)


def test_round_places_modes():
    assert round_places(Fraction("2.675"), 2) == Fraction("2.68")
    assert round_places(Fraction("2.675"), 2, "truncate") == Fraction("2.67")
    assert round_places(Fraction("-2.675"), 2) == Fraction("-2.68")
    assert round_places(Fraction("-2.675"), 2, "truncate") == Fraction("-2.67")
    assert round_places(Fraction("2.5"), 0) == 3
    assert round_places(Fraction("-2.5"), 0) == -3
    assert round_places(Fraction("2.4999999"), 0) == 2
    assert round_places(Fraction("0.005"), 2) == Fraction("0.01")
    assert round_places(Fraction("0.005"), 2, "truncate") == 0


# --- significant_figures rule ----------------------------------------------


def test_sigfig_round_mode_needs_exactly_n_figures():
    key = sf("0.004050", 3)
    assert score(key, "0.00405") == "4"
    assert score(key, ".00405") == "4"
    assert score(key, "0.004050") == "0"  # 4 s.f. written
    assert score(key, "0.0040") == "0"  # wrong value
    assert score(key, "0.00406") == "0"
    assert score(key, "0.0041") == "0"


def test_sigfig_at_least_mode_allows_extra_trailing_zeros_only():
    key = sf("0.004050", 3, "at_least")
    assert score(key, "0.00405") == "4"
    assert score(key, "0.004050") == "4"
    assert score(key, "0.0040500") == "4"
    assert score(key, "0.0040501") == "0"  # numerically different
    assert score(key, "0.0041") == "0"


def test_sigfig_rounding_boundary_is_half_away_from_zero():
    assert score(sf("2.675", 3), "2.68") == "4"
    assert score(sf("2.675", 3), "2.67") == "0"
    assert score(sf("-2.675", 3), "-2.68") == "4"
    assert score(sf("-2.675", 3), "-2.67") == "0"
    assert score(sf("1234.5", 4), "1235") == "4"
    assert score(sf("1234.4999", 4), "1234") == "4"


def test_sigfig_trailing_zero_convention_for_integers():
    key = sf("1200", 2)
    assert score(key, "1200") == "4"  # no decimal point: trailing zeros are not significant
    assert score(key, "1200.") == "0"  # 4 s.f.
    assert score(sf("1200", 2, "at_least"), "1200.") == "4"
    # 999.5 rounds up to 1000 at 3 s.f.; plain "1000" has 1 s.f., so only at_least with a point works
    assert score(sf("999.5", 3), "1000") == "0"
    assert score(sf("999.5", 3, "at_least"), "1000.") == "4"


def test_sigfig_zero_value():
    assert score(sf("0", 3), "0.000") == "4"
    assert score(sf("0", 3), "0") == "0"  # "0" is 1 s.f.


def test_sigfig_negative_numbers_and_sign_ignored_for_counting():
    key = sf("-0.004050", 3)
    assert score(key, "-0.00405") == "4"
    assert score(key, "0.00405") == "0"
    assert score(key, "-0.004050") == "0"


def test_scientific_notation_is_not_accepted_for_typed_answers():
    with pytest.raises(ResponseInvalid):
        api.normalize_response("numerical", {}, {"value": "4.05e-3"})


def test_normalize_keeps_typed_text_including_trailing_zeros():
    assert api.normalize_response("numerical", {}, {"value": " 0.004050 "}) == {"value": "0.004050"}
    assert api.normalize_response("numerical", {}, {"value": "+3.0"}) == {"value": "+3.0"}
    assert api.normalize_response("multi_numerical", {"fields": [{"id": "f", "label": "x"}]},
                                  {"values": {"f": "2.50"}}) == {"values": {"f": "2.50"}}


# --- decimal_places rule ---------------------------------------------------


def test_decimal_places_half_up_value_only():
    key = dp("3.14159", 2)
    assert score(key, "3.14") == "4"
    assert score(key, "3.140") == "4"  # extra zero allowed without require_exact_places
    assert score(key, "3.1") == "0"
    assert score(key, "3.15") == "0"
    assert score(key, "3.14159") == "0"


def test_decimal_places_require_exact_places():
    key = dp("3.14159", 2, exact=True)
    assert score(key, "3.14") == "4"
    assert score(key, "3.140") == "0"
    assert score(key, "3.1") == "0"
    key0 = dp("2.5", 0, exact=True)
    assert score(key0, "3") == "4"
    assert score(key0, "3.") == "4"
    assert score(key0, "3.0") == "0"
    assert score(dp("3.1", 2, exact=True), "3.10") == "4"
    assert score(dp("3.1", 2, exact=True), "3.1") == "0"


def test_decimal_places_rounding_modes_at_the_boundary():
    assert score(dp("2.675", 2, "half_up"), "2.68") == "4"
    assert score(dp("2.675", 2, "half_up"), "2.67") == "0"
    assert score(dp("2.675", 2, "truncate"), "2.67") == "4"
    assert score(dp("2.675", 2, "truncate"), "2.68") == "0"
    assert score(dp("-2.675", 2, "half_up"), "-2.68") == "4"
    assert score(dp("-2.675", 2, "truncate"), "-2.67") == "4"
    assert score(dp("0.005", 2, "truncate"), "0") == "4"
    assert score(dp("0.005", 2, "half_up"), "0.01") == "4"


# --- validation ------------------------------------------------------------


@pytest.mark.parametrize(
    "rule",
    [
        {"type": "significant_figures", "value": "1", "figures": 0},
        {"type": "significant_figures", "value": "1", "figures": 16},
        {"type": "significant_figures", "value": "1", "figures": 2.5},
        {"type": "significant_figures", "value": "1", "figures": True},
        {"type": "significant_figures", "value": "1", "figures": 3, "mode": "exactly"},
        {"type": "significant_figures", "value": "abc", "figures": 3},
        {"type": "significant_figures", "figures": 3},
        {"type": "decimal_places", "value": "1", "places": -1},
        {"type": "decimal_places", "value": "1", "places": 13},
        {"type": "decimal_places", "value": "1", "places": 2, "rounding": "ceil"},
        {"type": "decimal_places", "value": "1", "places": 2, "extra": 1},
    ],
)  # fmt: skip
def test_invalid_precision_rules_are_errors(rule):
    issues = api.validate_answer_key("numerical", {}, {"accepted": [rule]})
    assert issues and all(i.level == "error" for i in issues)


def test_valid_precision_rules_have_no_issues():
    assert api.validate_answer_key("numerical", {}, sf("0.004050", 3)) == []
    assert api.validate_answer_key("numerical", {}, dp("3.14159", 2, exact=True)) == []


def test_answer_format_hint_never_reveals_the_value():
    assert api.answer_format_hint(sf("0.004050", 3)) == "Give your answer to 3 significant figures."
    assert api.answer_format_hint(sf("5", 1, "at_least")) == "Give your answer to at least 1 significant figure."
    assert api.answer_format_hint(dp("3.14159", 2, exact=True)) == "Give your answer to exactly 2 decimal places."
    assert api.answer_format_hint(dp("3.14159", 1)) == "Give your answer to 1 decimal place."
    assert api.answer_format_hint({"accepted": [{"type": "exact", "value": "1"}]}) is None


# --- precedence: accepted rules, then partial rules in order ------------------


def test_all_rule_kinds_work_together_with_documented_precedence():
    key = {
        "accepted": [
            {"type": "range", "min": "9", "max": "11", "min_inclusive": False, "max_inclusive": True},
            {"type": "range", "min": "20", "max": "30"},  # multiple accepted ranges
            {"type": "exact", "value": "50"},
            {"type": "tolerance", "value": "100", "absolute": "0.5"},
            {"type": "tolerance", "value": "-200", "relative": "0.01"},
            {"type": "significant_figures", "value": "0.004050", "figures": 3},
        ],
        "partial": [
            {"match": {"type": "exact", "value": "0.00405"}, "fraction": "3/4"},
            {"match": {"type": "range", "min": "8", "max": "12"}, "fraction": "1/2"},
            {"match": {"type": "range", "min": "0", "max": "12"}, "fraction": "1/4"},  # later, broader
        ],
    }  # fmt: skip
    assert api.validate_answer_key("numerical", {}, key) == []
    expect = {
        "9": "2",  # exclusive lower edge: not accepted, first partial range (1/2 of 4) matches
        "9.0001": "4",
        "11": "4",  # inclusive upper edge
        "11.0001": "2",  # outside accepted, first partial range wins over the broader 1/4 range
        "20": "4", "30": "4", "30.0001": "0", "50": "4", "49.9999": "0",
        "100.5": "4", "100.5001": "0", "99.5": "4",
        "-198": "4", "-202": "4", "-202.01": "0",  # relative 1% of |-200| = 2
        "0.00405": "4",  # accepted (3 s.f.) outranks the 3/4 partial entry
        "0.004050": "3",  # wrong s.f. format: accepted fails, partial exact 0.00405 matches -> 3/4 of 4
        "5": "1",  # only the broad 1/4 partial range
        "12.5": "0",
    }  # fmt: skip
    for text, wanted in expect.items():
        assert score(key, text) == wanted, text


def test_partial_with_precision_rules_and_classification():
    key = {"accepted": [{"type": "significant_figures", "value": "0.004050", "figures": 3}],
           "partial": [{"match": {"type": "exact", "value": "0.00405"}, "fraction": "1/2"}]}  # fmt: skip
    full = api.grade("numerical", {}, key, "fixed", FIXED, {"value": "0.00405"})
    wrong_format = api.grade("numerical", {}, key, "fixed", FIXED, {"value": "0.004050"})
    assert (str(full.score), full.classification) == ("4", "correct")
    assert (str(wrong_format.score), wrong_format.classification) == ("2", "partial")


def test_multi_numerical_field_uses_precision_rules():
    definition = {"fields": [{"id": "f1", "label": "x"}, {"id": "f2", "label": "y"}]}
    key = {"fields": {"f1": {"accepted": sf("1.234", 3)["accepted"]}, "f2": {"accepted": dp("2.5", 2, exact=True)["accepted"]}}}
    params = {"mode": "per_component", "per_component": "1", "per_wrong": "0", "unanswered": "0"}
    got = api.grade("multi_numerical", definition, key, "component", params, {"values": {"f1": "1.23", "f2": "2.5"}})
    assert str(got.score) == "1"  # f1 right; f2 lacks the second decimal
    got = api.grade("multi_numerical", definition, key, "component", params, {"values": {"f1": "1.230", "f2": "2.50"}})
    assert str(got.score) == "1"  # f1 has 4 s.f.; f2 right
