"""The msq_rules engine, preset-level validation and question-level validation."""

from fractions import Fraction

import pytest

from apps.grading import api
from apps.grading.numbers import fraction_to_str
from apps.grading.rules import RuleSet, evaluate_rules

from .helpers import KEY_AC, OPTIONS_ABCD

SCORE0 = {"type": "score", "value": "0"}


def ruleset(rules, default=SCORE0, lo="-10", hi="10"):
    return {"rules": rules, "default": default, "min_score": lo, "max_score": hi}


def rule(when, then, label=""):
    return {"label": label, "when": when, "then": then}


def score(value):
    return {"type": "score", "value": value}


def codes(issues, level=None):
    return {i.code for i in issues if level is None or i.level == level}


def grade_rules(params, selected):
    return api.grade("msq", OPTIONS_ABCD, KEY_AC, "msq_rules", params, {"selected": selected})


def test_first_matching_rule_wins_and_default_applies():
    params = ruleset(
        [
            rule({"type": "selection_includes", "options": ["b"]}, score("-3"), "has b"),
            rule({"type": "compare", "var": "total_selected", "op": ">=", "value": "1"}, score("2"), "any"),
        ],
        default=score("7"),
    )
    assert grade_rules(params, ["b", "a"]).score == -3  # first rule wins over the broader second
    assert grade_rules(params, ["a"]).score == 2
    assert grade_rules(params, []).score == 7  # no rule matches the blank -> default
    assert grade_rules(params, ["b"]).details["matched_rule"] == 0
    assert grade_rules(params, ["a"]).explanation == 'Rule "any" applied: +2.'


def test_conditions_and_or_not_selection_variants():
    inc = {"type": "selection_includes", "options": ["a", "c"]}
    exc = {"type": "selection_excludes", "options": ["b", "d"]}
    eq = {"type": "selection_equals", "options": ["a", "d"]}
    params = ruleset(
        [
            rule(eq, score("5")),
            rule({"type": "and", "conditions": [inc, exc]}, score("4")),
            rule({"type": "or", "conditions": [{"type": "not", "condition": exc}, {"type": "unanswered"}]}, score("-1")),
        ],
        default=score("9"),
    )
    assert grade_rules(params, ["d", "a"]).score == 5
    assert grade_rules(params, ["a", "c"]).score == 4
    assert grade_rules(params, ["a", "c", "b"]).score == -1  # not(exclude b,d) is true
    assert grade_rules(params, []).score == -1
    assert grade_rules(params, ["a"]).score == 9  # includes only a -> falls to default


def test_compare_against_variable():
    params = ruleset(
        [rule({"type": "compare", "var": "correct_selected", "op": "==", "value": {"var": "total_correct"}}, score("3"))],
        default=score("-1"),
    )
    assert grade_rules(params, ["a", "c", "b"]).score == 3
    assert grade_rules(params, ["a"]).score == -1


def test_expression_arithmetic_is_exact():
    expr = {"op": "div", "args": [{"op": "mul", "args": [{"var": "correct_selected"}, {"const": "4"}]}, {"var": "total_correct"}]}
    params = ruleset([rule({"type": "compare", "var": "total_selected", "op": ">", "value": "0"}, {"type": "expression", "expr": expr})])
    assert grade_rules(params, ["a"]).score == 2
    key3 = {"correct": ["a", "b", "c"]}
    r = api.grade("msq", OPTIONS_ABCD, key3, "msq_rules", params, {"selected": ["a"]})
    assert fraction_to_str(r.score) == "4/3"


def test_expression_min_max_sub_add():
    expr = {"op": "max", "args": [
        {"op": "sub", "args": [{"const": "5"}, {"var": "incorrect_selected"}, {"const": "1"}]},
        {"op": "add", "args": [{"const": "-1"}, {"const": "-1"}]},
        {"op": "min", "args": [{"const": "0"}, {"const": "3"}]},
    ]}  # fmt: skip
    params = ruleset([], default={"type": "expression", "expr": expr})
    assert grade_rules(params, ["a", "b"]).score == 3  # max(5-1-1, -2, 0)


def test_division_by_zero_is_zero_deterministically():
    expr = {"op": "div", "args": [{"const": "6"}, {"var": "incorrect_selected"}]}
    params = ruleset([], default={"type": "expression", "expr": expr})
    assert grade_rules(params, ["a", "c"]).score == 0  # no incorrect options -> divisor 0 -> 0
    assert grade_rules(params, ["a", "b"]).score == 6  # 6 / 1
    nested = {"op": "add", "args": [{"const": "2"}, expr]}
    assert evaluate_rules(RuleSet.model_validate(ruleset([], default={"type": "expression", "expr": nested})),
                          {"incorrect_selected": 0}).score == 2  # fmt: skip


def test_result_is_clamped_and_raw_kept():
    params = ruleset([rule({"type": "exact_match"}, score("100"))], lo="-2", hi="4")
    r = grade_rules(params, ["a", "c"])
    assert r.score == 4 and r.details["facts"]["exact"] is True
    assert "limited to the allowed range" in r.explanation


def test_unanswered_goes_through_rules_but_is_classified_unanswered():
    params = ruleset([rule({"type": "unanswered"}, score("-1"))])
    r = grade_rules(params, [])
    assert (r.score, r.classification) == (-1, "unanswered")


# --- preset-level validation ----------------------------------------------------------


def test_bad_variable_is_reported_with_path():
    params = ruleset([rule({"type": "compare", "var": "nonsense", "op": ">", "value": "1"}, score("1"))])
    issues = api.validate_strategy_params("msq_rules", params)
    assert any(i.path == "params.rules[0].when.var" and i.level == "error" for i in issues)


def test_bad_operator_value_and_unknown_condition_type():
    bad_op = ruleset([rule({"type": "compare", "var": "total_options", "op": "=>", "value": "1"}, score("1"))])
    assert any(i.path == "params.rules[0].when.op" for i in api.validate_strategy_params("msq_rules", bad_op))
    bad_value = ruleset([rule({"type": "compare", "var": "total_options", "op": ">", "value": "abc"}, score("1"))])
    assert api.validate_strategy_params("msq_rules", bad_value)
    unknown = ruleset([rule({"type": "python", "code": "1"}, score("1"))])
    assert api.validate_strategy_params("msq_rules", unknown)
    extra_key = ruleset([{"when": {"type": "unanswered"}, "then": score("0"), "eval": "1+1"}])
    assert api.validate_strategy_params("msq_rules", extra_key)


def test_missing_default_is_an_error():
    params = ruleset([])
    del params["default"]
    issues = api.validate_strategy_params("msq_rules", params)
    assert any(i.path == "params.default" and i.level == "error" for i in issues)


def test_unreachable_rule_after_always_true_rule_warns():
    always = {"type": "compare", "var": "total_options", "op": ">=", "value": "0"}
    params = ruleset([rule(always, score("1")), rule({"type": "exact_match"}, score("4"))])
    issues = api.validate_strategy_params("msq_rules", params)
    assert not codes(issues, "error")
    assert any(i.code == "unreachable_rule" and i.level == "warning" and i.path == "params.rules[1]" for i in issues)
    assert "unreachable_default" in codes(issues, "warning")


def test_impossible_condition_warns():
    never = {"type": "compare", "var": "total_options", "op": "<", "value": "0"}
    issues = api.validate_strategy_params("msq_rules", ruleset([rule(never, score("1"))]))
    assert "never_matches" in codes(issues, "warning")


def _nest(depth):
    expr = {"const": "1"}
    for _ in range(depth - 1):
        expr = {"op": "add", "args": [expr, {"const": "1"}]}
    return expr


def test_expression_depth_limit():
    ok = ruleset([], default={"type": "expression", "expr": _nest(6)})
    assert api.validate_strategy_params("msq_rules", ok) == []
    too_deep = ruleset([], default={"type": "expression", "expr": _nest(7)})
    issues = api.validate_strategy_params("msq_rules", too_deep)
    assert any("nested at most 6" in i.message for i in issues)


def test_too_many_arguments_and_hostile_nesting():
    many = ruleset([], default={"type": "expression", "expr": {"op": "add", "args": [{"const": "1"}] * 9}})
    assert api.validate_strategy_params("msq_rules", many)
    hostile = {"const": "1"}
    for _ in range(5000):
        hostile = {"op": "add", "args": [hostile]}
    issues = api.validate_strategy_params("msq_rules", ruleset([], default={"type": "expression", "expr": hostile}))
    assert issues and issues[0].level == "error"  # rejected without recursion errors


def test_condition_depth_limit():
    cond = {"type": "unanswered"}
    for _ in range(6):
        cond = {"type": "not", "condition": cond}
    assert any("nested at most" in i.message for i in api.validate_strategy_params("msq_rules", ruleset([rule(cond, score("1"))])))


def test_min_exceeds_max_and_negative_max():
    assert "min_exceeds_max" in codes(api.validate_strategy_params("msq_rules", ruleset([], lo="5", hi="1")), "error")
    assert "negative_max_score" in codes(api.validate_strategy_params("msq_rules", ruleset([], lo="-5", hi="-1")), "error")


def test_param_schema_errors():
    assert api.validate_strategy_params("nope", {})[0].code == "unknown_strategy"
    assert api.validate_strategy_params("fixed", {"correct": "4", "bogus": "1"})
    assert api.validate_strategy_params("fixed", {"correct": "four"})
    assert api.validate_strategy_params("fixed", {"correct": 1.5})
    assert api.validate_strategy_params("fixed", {})[0].path == "params.correct"
    assert api.validate_strategy_params("fixed", {"correct": 4}) == []  # ints are accepted
    assert api.validate_strategy_params("fixed", {"correct": "-1"})[0].code == "negative_max_score"
    assert "min_exceeds_max" in codes(api.validate_strategy_params(
        "msq_weighted", {"weights": {"a": "1"}, "min_score": "3", "max_score": "1"}))
    assert "negative_magnitude" in codes(api.validate_strategy_params(
        "msq_correct_minus_incorrect", {"per_correct": "1", "per_incorrect": "-1"}))
    assert api.validate_strategy_params("msq_weighted", {"weights": {}})
    assert api.validate_strategy_params("component", {"mode": "sometimes"})


def test_combination_duplicates():
    conflicting = {"combinations": [{"options": ["a", "c"], "score": "4"}, {"options": ["c", "a"], "score": "3"}]}
    issues = api.validate_strategy_params("msq_combination", conflicting)
    assert any(i.code == "conflicting_combinations" and i.level == "error" and i.path == "params.combinations[1]" for i in issues)
    same = {"combinations": [{"options": ["a"], "score": "1"}, {"options": ["a"], "score": "1"}]}
    issues = api.validate_strategy_params("msq_combination", same)
    assert codes(issues) == {"duplicate_combination"} and not codes(issues, "error")
    assert api.validate_strategy_params("msq_combination", {"combinations": [{"options": [], "score": "1"}]})


# --- question-level validation ---------------------------------------------------------


def test_strategy_type_mismatch():
    issues = api.validate_question_grading("msq", OPTIONS_ABCD, KEY_AC, "fixed", {"correct": "1"})
    assert codes(issues, "error") == {"strategy_type_mismatch"}
    issues = api.validate_question_grading("mcq", OPTIONS_ABCD, {"correct": ["a"]}, "msq_exact", {"correct": "1"})
    assert codes(issues, "error") == {"strategy_type_mismatch"}


def test_unknown_option_refs_in_weights_combinations_and_rules():
    weights = {"weights": {"a": "1", "zz": "2"}}
    issues = api.validate_question_grading("msq", OPTIONS_ABCD, KEY_AC, "msq_weighted", weights)
    assert any(i.code == "unknown_option_ref" and i.path == "params.weights.zz" for i in issues)
    combo = {"combinations": [{"options": ["a", "q"], "score": "1"}]}
    issues = api.validate_question_grading("msq", OPTIONS_ABCD, KEY_AC, "msq_combination", combo)
    assert any(i.code == "unknown_option_ref" and i.path == "params.combinations[0].options[1]" for i in issues)
    rules = ruleset([rule({"type": "selection_includes", "options": ["a", "nope"]}, score("1"))])
    issues = api.validate_question_grading("msq", OPTIONS_ABCD, KEY_AC, "msq_rules", rules)
    assert any(i.code == "unknown_option_ref" and i.path == "params.rules[0].when.options[1]" for i in issues)


def test_weighted_warns_for_option_without_weight():
    issues = api.validate_question_grading("msq", OPTIONS_ABCD, KEY_AC, "msq_weighted", {"weights": {"a": "2", "c": "2"}})
    assert [i.level for i in issues if i.code == "option_without_weight"] == ["warning"]
    full = {"weights": {"a": "2", "b": "-1", "c": "2", "d": "-1"}}
    assert api.validate_question_grading("msq", OPTIONS_ABCD, KEY_AC, "msq_weighted", full) == []


def test_outcome_clamped_warning_and_dead_rule_warning():
    weights = {"weights": {"a": "5", "b": "0", "c": "5", "d": "0"}, "max_score": "6"}
    issues = api.validate_question_grading("msq", OPTIONS_ABCD, KEY_AC, "msq_weighted", weights)
    assert "outcome_clamped" in codes(issues, "warning")
    dead = ruleset(
        [rule({"type": "unanswered"}, score("0")), rule({"type": "unanswered"}, score("1")), rule({"type": "exact_match"}, score("4"))],
    )
    issues = api.validate_question_grading("msq", OPTIONS_ABCD, KEY_AC, "msq_rules", dead)
    assert any(i.code == "rule_never_applies" and i.path == "params.rules[1]" for i in issues)


def test_negative_max_for_question_is_an_error():
    issues = api.validate_question_grading("mcq", OPTIONS_ABCD, {"correct": ["a"]}, "fixed", {"correct": "-1"})
    assert "negative_max_score" in codes(issues, "error")


def test_numerical_partial_fraction_range_checked_at_question_level():
    key = {"accepted": [{"type": "exact", "value": "1"}], "partial": [{"match": {"type": "exact", "value": "2"}, "fraction": "2"}]}
    issues = api.validate_question_grading("numerical", {}, key, "fixed", {"correct": "4"})
    assert any(i.level == "error" and "answer_key.partial" in i.path for i in issues)


def test_definition_errors_do_not_crash_question_validation():
    assert api.validate_question_grading("msq", {"options": []}, {"correct": []}, "msq_exact", {"correct": "1"}) == []


# --- truth tables -----------------------------------------------------------------------


def test_truth_table_is_exhaustive_for_four_options():
    params = {"full": "4", "per_correct": "1", "incorrect": "-2"}
    table = api.truth_table("msq", OPTIONS_ABCD, KEY_AC, "msq_subset_partial", params)
    assert table["exhaustive"] is True and len(table["rows"]) == 16
    rows = {"".join(r["selected"]): r for r in table["rows"]}
    assert rows[""]["classification"] == "unanswered" and rows[""]["score"] == "0"
    assert rows["ac"]["score"] == "4" and rows["ac"]["classification"] == "correct"
    assert rows["a"]["display_score"] == "1" and rows["a"]["classification"] == "partial"
    assert rows["abcd"]["score"] == "-2" and rows["abcd"]["explanation"]
    assert {"selected", "score", "display_score", "classification", "explanation"} <= set(rows["ac"])


def test_truth_table_samples_for_many_options():
    definition = {"options": [{"id": f"o{i}", "content_md": "x"} for i in range(8)]}
    key = {"correct": ["o1", "o3"]}
    table = api.truth_table("msq", definition, key, "msq_exact", {"correct": "4"})
    assert table["exhaustive"] is False
    selections = [tuple(r["selected"]) for r in table["rows"]]
    assert () in selections and ("o1", "o3") in selections and tuple(f"o{i}" for i in range(8)) in selections
    assert ("o1",) in selections and ("o0", "o1", "o3") in selections
    assert len(selections) == len(set(selections))


def test_bounds_with_many_options_use_enumeration():
    definition = {"options": [{"id": f"o{i}", "content_md": "x"} for i in range(10)]}
    key = {"correct": ["o0", "o1", "o2"]}
    params = {"per_correct": "1", "per_incorrect": "2"}
    assert api.score_bounds("msq", definition, key, "msq_correct_minus_incorrect", params) == (-14, 3)
    assert Fraction(-14) == -14
