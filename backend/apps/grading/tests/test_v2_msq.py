"""V2 MSQ: selection limits, msq_threshold, msq_groups, rule statistics, admin explanations.

Options a-d with correct = a, c unless stated. Expected tables are written by hand.
"""

import random
from fractions import Fraction

import pytest

from apps.grading import api
from apps.grading.api import ResponseInvalid
from apps.grading.numbers import fraction_to_str

from .helpers import ALL_SUBSETS, KEY_AC, OPTIONS_ABCD, msq_table, score_of


def codes(issues, level=None):
    return sorted(i.code for i in issues if level is None or i.level == level)


def limited(**limits):
    return {**OPTIONS_ABCD, **limits}


# --- selection limits -------------------------------------------------------


def test_max_selections_is_rejected_by_normalize_response():
    definition = limited(max_selections=2)
    assert api.normalize_response("msq", definition, {"selected": ["a", "c"]}) == {"selected": ["a", "c"]}
    with pytest.raises(ResponseInvalid) as exc:
        api.normalize_response("msq", definition, {"selected": ["a", "b", "c"]})
    assert exc.value.path == "selected" and "at most 2" in exc.value.message
    assert api.normalize_response("msq", limited(max_selections=1), {"selected": ["d"]}) == {"selected": ["d"]}
    with pytest.raises(ResponseInvalid, match="at most 1 option"):
        api.normalize_response("msq", limited(max_selections=1), {"selected": ["a", "b"]})


def test_stored_response_over_the_limit_grades_as_unanswered_with_reason():
    result = api.grade("msq", limited(max_selections=2), KEY_AC, "msq_exact", {"correct": "4"}, {"selected": ["a", "b", "c"]})
    assert str(result.score) == "0" and result.classification == "unanswered"
    assert "at most 2" in result.details["invalid_response"]


def test_min_selections_violation_is_answered_and_graded_normally():
    definition = limited(min_selections=2)
    assert api.normalize_response("msq", definition, {"selected": ["a"]}) == {"selected": ["a"]}
    jee = {"full": "4", "per_correct": "1", "incorrect": "-2", "unanswered": "0"}
    result = api.grade("msq", definition, KEY_AC, "msq_subset_partial", jee, {"selected": ["a"]})
    assert (str(result.score), result.classification) == ("1", "partial")
    assert result.details["facts"]["below_min"] is True
    assert "correct_ids" not in result.details["facts"]  # answer-dependent internals stay out of stored details


@pytest.mark.parametrize(
    "limits,code",
    [
        ({"max_selections": 5}, "invalid_selection_limit"),
        ({"max_selections": 0}, "invalid_selection_limit"),
        ({"min_selections": 0}, "invalid_selection_limit"),
        ({"min_selections": 5}, "invalid_selection_limit"),
        ({"min_selections": 3, "max_selections": 2}, "invalid_selection_limit"),
        ({"max_selections": "2"}, "invalid_selection_limit"),
        ({"max_selections": True}, "invalid_selection_limit"),
        ({"max_selections": 1.5}, "invalid_selection_limit"),
    ],
)
def test_selection_limit_validation(limits, code):
    assert code in codes(api.validate_definition("msq", limited(**limits)), "error")


def test_selection_limits_accepted_when_consistent_and_not_for_mcq():
    assert api.validate_definition("msq", limited(min_selections=1, max_selections=4)) == []
    assert api.validate_definition("msq", limited(min_selections=2, max_selections=2)) == []
    assert "unexpected_key" in codes(api.validate_definition("mcq", limited(max_selections=2)), "error")


def test_limits_that_make_full_marks_impossible_are_errors():
    key3 = {"correct": ["a", "b", "c"]}
    issues = api.validate_answer_key("msq", limited(max_selections=2), key3)
    assert "selection_limits_exclude_answer" in codes(issues, "error")
    issues = api.validate_answer_key("msq", limited(min_selections=3), KEY_AC)
    assert "selection_limits_exclude_answer" in codes(issues, "error")
    # an accepted alternative that fits makes it a warning only
    ok = {"correct": ["a", "b", "c"], "accepted_sets": [["a", "d"]]}
    issues = api.validate_answer_key("msq", limited(max_selections=2), ok)
    assert codes(issues, "error") == [] and "selection_limits_exclude_answer" in codes(issues, "warning")
    assert api.validate_answer_key("msq", limited(max_selections=2), KEY_AC) == []


def test_truth_table_and_bounds_exclude_selections_over_the_limit():
    definition, key = limited(max_selections=2), {"correct": ["a"]}
    params = {"per_correct": "1", "per_incorrect": "1"}
    assert api.score_bounds("msq", OPTIONS_ABCD, key, "msq_correct_minus_incorrect", params) == (-3, 1)
    assert api.score_bounds("msq", definition, key, "msq_correct_minus_incorrect", params) == (-2, 1)
    table = api.truth_table("msq", definition, key, "msq_correct_minus_incorrect", params)
    assert table["exhaustive"] and len(table["rows"]) == 11  # 1 + 4 + 6 selections of at most two
    assert max(len(r["selected"]) for r in table["rows"]) == 2
    assert table["selection_limits"] == {"min": None, "max": 2}


def test_truth_table_flags_selections_below_the_minimum():
    table = api.truth_table("msq", limited(min_selections=2), KEY_AC, "msq_exact", {"correct": "4"})
    flagged = {"".join(r["selected"]) for r in table["rows"] if r["under_min"]}
    assert flagged == {"a", "b", "c", "d"}  # the empty row is "unanswered", not under the minimum
    assert len(table["rows"]) == 16


# --- msq_threshold ----------------------------------------------------------

TIERS = {"tiers": [{"min_correct": 2, "score": "4"}, {"min_correct": 1, "score": "1"}], "default": "-1", "unanswered": "0"}


def test_threshold_table_by_hand():
    table = msq_table("msq_threshold", TIERS)
    assert table == {
        "": "0", "a": "1", "b": "-1", "c": "1", "d": "-1", "ab": "1", "ac": "4", "ad": "1", "bc": "1",
        "bd": "-1", "cd": "1", "abc": "4", "abd": "1", "acd": "4", "bcd": "1", "abcd": "4",
    }  # fmt: skip


def test_threshold_with_any_wrong_override_and_tier_order_independence():
    params = {"tiers": [{"min_correct": 1, "score": "1"}, {"min_correct": 2, "score": "4"}], "default": "0", "any_wrong": "-1"}
    assert msq_table("msq_threshold", params) == {
        "": "0", "a": "1", "b": "-1", "c": "1", "d": "-1", "ab": "-1", "ac": "4", "ad": "-1", "bc": "-1",
        "bd": "-1", "cd": "-1", "abc": "-1", "abd": "-1", "acd": "-1", "bcd": "-1", "abcd": "-1",
    }  # fmt: skip
    assert api.score_bounds("msq", OPTIONS_ABCD, KEY_AC, "msq_threshold", params) == (-1, 4)


def test_threshold_validation():
    base = {"tiers": [{"min_correct": 1, "score": "1"}]}
    dup = {"tiers": [{"min_correct": 1, "score": "1"}, {"min_correct": 1, "score": "2"}]}
    assert "duplicate_tier" in codes(api.validate_strategy_params("msq_threshold", dup), "error")
    mono = {"tiers": [{"min_correct": 1, "score": "3"}, {"min_correct": 2, "score": "1"}]}
    assert "tier_not_monotonic" in codes(api.validate_strategy_params("msq_threshold", mono), "warning")
    assert codes(api.validate_strategy_params("msq_threshold", base)) == []
    for bad in ({"tiers": []}, {"tiers": [{"min_correct": 0, "score": "1"}]}, {"tiers": [{"min_correct": "2", "score": "1"}]},
                {"tiers": [{"min_correct": 1, "score": "1", "x": 1}]},
                {"tiers": [{"min_correct": 11, "score": "1"}]}, {**base, "any_wrong": "abc"}, {}):
        assert any(i.level == "error" for i in api.validate_strategy_params("msq_threshold", bad)), bad
    over = {"tiers": [{"min_correct": 3, "score": "4"}, {"min_correct": 1, "score": "1"}]}
    issues = api.validate_question_grading("msq", OPTIONS_ABCD, KEY_AC, "msq_threshold", over)
    assert [i.path for i in issues if i.code == "tier_unreachable"] == ["params.tiers[0].min_correct"]


def test_threshold_summary_is_student_safe_and_explanation_is_private():
    params = {"tiers": [{"min_correct": 3, "score": "4"}, {"min_correct": 1, "score": "1"}], "default": "0", "any_wrong": "-1"}
    summary = api.marking_summary("msq", "msq_threshold", params)
    assert summary == "Marks rise with the number of correct options chosen; max 4; −1 if any incorrect option is chosen; 0 unanswered"
    assert "3" not in summary.replace("-", "")
    text = api.admin_explanation("msq", "msq_threshold", params)
    assert "at least 3 correct options selected: +4" in text and "at least 1 correct option selected: +1" in text
    assert "any incorrect option is selected the score is −1" in text


# --- msq_groups ---------------------------------------------------------------

GROUPS = {
    "groups": [
        {"name": "Group 1", "options": ["a", "b"], "mode": "all_or_nothing", "score": "2", "otherwise": "0"},
        {"name": "Group 2", "options": ["c", "d"], "mode": "per_correct", "per_correct": "1", "per_incorrect": "1"},
    ],
    "min_score": "0", "max_score": "3", "unanswered": "0",
}  # fmt: skip


def test_groups_table_by_hand():
    assert msq_table("msq_groups", GROUPS) == {
        "": "0", "a": "2", "b": "0", "c": "1", "d": "0", "ab": "0", "ac": "3", "ad": "1", "bc": "1",
        "bd": "0", "cd": "0", "abc": "1", "abd": "0", "acd": "2", "bcd": "0", "abcd": "0",
    }  # fmt: skip
    assert api.score_bounds("msq", OPTIONS_ABCD, KEY_AC, "msq_groups", GROUPS) == (0, 3)


def test_groups_unclamped_negative_and_bounds():
    params = {**GROUPS}
    params.pop("min_score"), params.pop("max_score")
    # d alone: group 2 gives -1 and group 1 (nothing chosen, a is correct) gives 0
    assert score_of("msq_groups", params, "d") == "-1"
    assert score_of("msq_groups", params, "bd") == "-1"
    assert api.score_bounds("msq", OPTIONS_ABCD, KEY_AC, "msq_groups", params) == (-1, 3)


def test_groups_all_or_nothing_group_with_no_correct_option_rewards_avoiding_it():
    params = {"groups": [{"name": "Traps", "options": ["b", "d"], "mode": "all_or_nothing", "score": "1", "otherwise": "-1"},
                         {"name": "Real", "options": ["a", "c"], "mode": "all_or_nothing", "score": "2"}]}  # fmt: skip
    assert score_of("msq_groups", params, "ac") == "3"
    assert score_of("msq_groups", params, "a") == "1"  # Traps +1, Real 0
    assert score_of("msq_groups", params, "acb") == "1"  # Traps -1, Real +2
    assert score_of("msq_groups", params, "") == "0"  # blank is unanswered, not graded by groups


def test_groups_validation():
    overlap = {"groups": [{"name": "A", "options": ["a", "b"]}, {"name": "B", "options": ["b", "c"]}]}
    assert "overlapping_groups" in codes(api.validate_strategy_params("msq_groups", overlap), "error")
    dupname = {"groups": [{"name": "A", "options": ["a"]}, {"name": " a ", "options": ["b"]}]}
    assert "duplicate_group_name" in codes(api.validate_strategy_params("msq_groups", dupname), "error")
    for bad in ({"groups": []}, {"groups": [{"name": "", "options": ["a"]}]}, {"groups": [{"name": "A", "options": []}]},
                {"groups": [{"name": "A", "options": ["a", "a"]}]}, {"groups": [{"name": "A", "options": ["a"], "mode": "x"}]},
                {"groups": [{"name": "A", "options": ["a"], "per_incorrect": "-1"}]},
                {"groups": [{"name": "A", "options": ["a"]}], "min_score": "3", "max_score": "1"}, {}):
        assert any(i.level == "error" for i in api.validate_strategy_params("msq_groups", bad)), bad
    partial = {"groups": [{"name": "A", "options": ["a", "z"]}]}
    issues = api.validate_question_grading("msq", OPTIONS_ABCD, KEY_AC, "msq_groups", partial)
    assert "unknown_option_ref" in codes(issues, "error") and "ungrouped_option" in codes(issues, "warning")


def test_groups_summary_hides_structure_and_explanation_shows_it():
    summary = api.marking_summary("msq", "msq_groups", GROUPS)
    assert summary == "Marks are added up from separate parts of the question; max 3"
    assert "Group" not in summary and "(a" not in summary
    text = api.admin_explanation("msq", "msq_groups", GROUPS)
    assert '"Group 1" (a, b): +2 if exactly the correct options of this group are selected' in text
    assert '"Group 2" (c, d): +1 per correct option selected in this group, −1 per incorrect' in text


# --- rule statistics and overlap detection ------------------------------------


def rule(when, then, label=""):
    return {"label": label, "when": when, "then": then}


def score_action(value):
    return {"type": "score", "value": value}


JEE_RULES = {
    "rules": [
        rule({"type": "unanswered"}, score_action("0"), "Blank"),
        rule({"type": "exact_match"}, score_action("4"), "Exact"),
        rule({"type": "compare", "var": "incorrect_selected", "op": ">", "value": "0"}, score_action("-2"), "Wrong"),
        rule({"type": "compare", "var": "correct_selected", "op": ">=", "value": "1"},
             {"type": "expression", "expr": {"var": "correct_selected"}}, "Partial"),
    ],
    "default": score_action("0"), "min_score": "-2", "max_score": "4",
}  # fmt: skip


def test_rule_stats_counts_matches_and_fires():
    stats = api.rule_stats("msq", OPTIONS_ABCD, KEY_AC, "msq_rules", JEE_RULES)
    assert stats["kind"] == "rules" and stats["total"] == 16
    got = [(i["matches"], i["fires"], i["shadowed_by"]) for i in stats["items"]]
    # blank:1; exact (ac):1; any wrong (anything with b or d): 12; partial (a or c chosen): 12 matches, a and c fire
    assert got == [(1, 1, []), (1, 1, []), (12, 12, []), (12, 2, [1, 2])]
    assert stats["default_fires"] == 0 and stats["blank_uses_default"] is False


def test_overlap_detection_reports_which_earlier_rule_covers_it():
    rules = {
        "rules": [
            rule({"type": "compare", "var": "incorrect_selected", "op": ">", "value": "0"}, score_action("-1")),
            rule({"type": "selection_includes", "options": ["b"]}, score_action("-2")),
            rule({"type": "selection_includes", "options": ["a", "c"]}, score_action("4")),
        ],
        "default": score_action("0"), "min_score": "-2", "max_score": "4",
    }  # fmt: skip
    issues = api.validate_question_grading("msq", OPTIONS_ABCD, KEY_AC, "msq_rules", rules)
    dead = [i for i in issues if i.code == "rule_never_applies"]
    assert [i.path for i in dead] == ["params.rules[1]"]
    assert "earlier rule 1" in dead[0].message and "8 selections" in dead[0].message
    stats = api.rule_stats("msq", OPTIONS_ABCD, KEY_AC, "msq_rules", rules)
    assert [(i["matches"], i["fires"]) for i in stats["items"]] == [(12, 12), (8, 0), (4, 1)]
    assert stats["default_fires"] == 3  # blank, {a} and {c}: no wrong option and not both a and c


def test_rule_that_matches_nothing_is_reported_differently():
    rules = {"rules": [rule({"type": "selection_includes", "options": ["a"]}, score_action("1")),
                       rule({"type": "compare", "var": "total_selected", "op": ">", "value": "4"}, score_action("2"))],
             "default": score_action("0"), "min_score": "0", "max_score": "4"}  # fmt: skip
    issues = api.validate_question_grading("msq", OPTIONS_ABCD, KEY_AC, "msq_rules", rules)
    messages = [i.message for i in issues if i.code == "rule_never_applies"]
    assert messages == ["Rule 2 never matches any possible selection for this question."]


def test_blank_falling_to_a_nonzero_default_is_warned():
    rules = {"rules": [rule({"type": "exact_match"}, score_action("4"))], "default": score_action("-1"),
             "min_score": "-1", "max_score": "4"}  # fmt: skip
    issues = api.validate_question_grading("msq", OPTIONS_ABCD, KEY_AC, "msq_rules", rules)
    assert "blank_uses_default" in codes(issues, "warning")
    fixed = {**rules, "rules": [rule({"type": "unanswered"}, score_action("0")), *rules["rules"]]}
    assert "blank_uses_default" not in codes(api.validate_question_grading("msq", OPTIONS_ABCD, KEY_AC, "msq_rules", fixed))


def test_threshold_and_combination_stats():
    stats = api.rule_stats("msq", OPTIONS_ABCD, KEY_AC, "msq_threshold", {**TIERS, "any_wrong": "-1"})
    # tier 0 (>=2 correct) is reached by ac, abc, acd, abcd but only ac has no wrong option; tier 1 (>=1 correct) is
    # reached by 12 selections and decides only a and c; the other 12 non-empty selections hit the any-wrong penalty
    assert [(i["matches"], i["fires"]) for i in stats["items"]] == [(4, 1), (12, 2)]
    assert stats["penalty_fires"] == 12 and stats["default_fires"] == 0 and stats["total"] == 16
    combos = {"combinations": [{"options": ["a", "c"], "score": "4"}, {"options": ["c", "a"], "score": "4"}, {"options": ["a"], "score": "1"}],
              "default": "-1"}  # fmt: skip
    cs = api.rule_stats("msq", OPTIONS_ABCD, KEY_AC, "msq_combination", combos)
    assert [(i["matches"], i["fires"], i["shadowed_by"]) for i in cs["items"]] == [(1, 1, []), (1, 0, [0]), (1, 1, [])]
    assert cs["default_fires"] == 13 and cs["unanswered"] == 1  # 15 non-empty selections, 2 listed
    assert api.rule_stats("mcq", OPTIONS_ABCD, {"correct": ["a"]}, "fixed", {"correct": "1"}) is None


# --- admin explanation vs. student summary ------------------------------------


def test_rules_admin_explanation_describes_every_rule_in_words():
    text = api.admin_explanation("msq", "msq_rules", JEE_RULES)
    assert "1. \"Blank\" If nothing is selected, then score 0." in text
    assert 'If the selection is exactly the correct set (or an accepted alternative), then score 4.' in text
    assert "the number of incorrect options selected is more than 0, then score −2" in text
    assert "then score #correct_selected" not in text  # variables are described, not shown raw
    assert "between −2 and 4" in text
    assert "a" not in api.marking_summary("msq", "msq_rules", JEE_RULES).replace("Marks", "").replace("max", "").replace("depend on the options selected", "").replace("min", "")


def test_combination_and_weighted_summaries_stay_safe_but_explanations_are_complete():
    combo = {"combinations": [{"options": ["a", "c"], "score": "4"}], "default": "-1"}
    assert "a + c" not in api.marking_summary("msq", "msq_combination", combo)
    assert "a + c: +4" in api.admin_explanation("msq", "msq_combination", combo)
    weights = {"weights": {"a": "2", "b": "-1"}, "min_score": "-1", "max_score": "2"}
    assert "a +2, b −1" in api.admin_explanation("msq", "msq_weighted", weights)
    assert "+2" not in api.marking_summary("msq", "msq_weighted", weights).replace("max 2", "")


@pytest.mark.parametrize(
    "strategy,params",
    [
        ("fixed", {"correct": "4", "incorrect": "-1"}), ("fractional_negative", {"marks": "2", "negative_fraction": "1/3"}),
        ("component", {"mode": "per_component", "per_component": "1", "per_wrong": "1/2"}),
        ("component", {"mode": "all_or_nothing", "full": "4"}),
    ],
)
def test_every_strategy_has_an_explanation(strategy, params):
    from apps.grading.strategies import get_strategy

    assert api.admin_explanation(get_strategy(strategy).types[0], strategy, params).endswith(".")


# --- property: truth table row == grade() --------------------------------------


def random_config(rng: random.Random):
    n = rng.randint(2, 5)
    ids = [chr(ord("a") + i) for i in range(n)]
    correct = rng.sample(ids, rng.randint(1, n))
    key = {"correct": sorted(correct)}
    limits = {}
    if rng.random() < 0.4:
        limits["max_selections"] = rng.randint(max(1, len(correct)), n)
    if rng.random() < 0.3:
        limits["min_selections"] = rng.randint(1, min(len(correct), limits.get("max_selections", n)))
    definition = {"options": [{"id": i, "content_md": i.upper()} for i in ids], **limits}
    num = lambda: str(rng.randint(-3, 5))  # noqa: E731
    strategy = rng.choice(["msq_exact", "msq_subset_partial", "msq_proportional", "msq_weighted", "msq_correct_minus_incorrect",
                           "msq_combination", "msq_rules", "msq_threshold", "msq_groups"])
    if strategy == "msq_exact":
        params = {"correct": str(rng.randint(1, 5)), "incorrect": str(-rng.randint(0, 3))}
    elif strategy in ("msq_subset_partial",):
        params = {"full": "4", "per_correct": str(rng.randint(0, 2)), "incorrect": str(-rng.randint(0, 3))}
    elif strategy == "msq_proportional":
        params = {"full": "6", "incorrect": str(-rng.randint(0, 3))}
    elif strategy == "msq_weighted":
        params = {"weights": {i: num() for i in ids}}
    elif strategy == "msq_correct_minus_incorrect":
        params = {"per_correct": str(rng.randint(1, 3)), "per_incorrect": str(rng.randint(0, 3)), "min_score": "-2", "max_score": "6"}
    elif strategy == "msq_combination":
        combos = [{"options": rng.sample(ids, rng.randint(1, n)), "score": num()} for _ in range(rng.randint(1, 4))]
        params = {"combinations": [c for c in combos], "default": num()}
    elif strategy == "msq_rules":
        params = {
            "rules": [rule({"type": "exact_match"}, score_action("4")),
                      rule({"type": "compare", "var": "incorrect_selected", "op": rng.choice([">", ">=", "=="]), "value": str(rng.randint(0, 2))}, score_action("-1")),
                      rule({"type": "selection_includes", "options": [rng.choice(ids)]}, score_action("1"))],
            "default": score_action("0"), "min_score": "-1", "max_score": "4",
        }  # fmt: skip
    elif strategy == "msq_threshold":
        mins = rng.sample(range(1, 4), rng.randint(1, 3))
        params = {"tiers": [{"min_correct": m, "score": num()} for m in mins], "default": num()}
        if rng.random() < 0.5:
            params["any_wrong"] = num()
    else:
        shuffled = ids[:]
        rng.shuffle(shuffled)
        cut = rng.randint(1, n)
        parts = [shuffled[:cut], shuffled[cut:]] if cut < n else [shuffled]
        params = {"groups": [
            {"name": f"G{i}", "options": part, "mode": rng.choice(["all_or_nothing", "per_correct"]), "score": num().lstrip("-"),
             "otherwise": num(), "per_correct": str(rng.randint(0, 3)), "per_incorrect": str(rng.randint(0, 2))}
            for i, part in enumerate(parts)
        ]}  # fmt: skip
    return definition, key, strategy, params


@pytest.mark.parametrize("seed", range(60))
def test_truth_table_rows_equal_grade_for_random_configs(seed):
    rng = random.Random(seed)
    definition, key, strategy, params = random_config(rng)
    if api.validate_strategy_params(strategy, params) and any(i.level == "error" for i in api.validate_strategy_params(strategy, params)):
        pytest.skip("random params rejected by validation")
    table = api.truth_table("msq", definition, key, strategy, params)
    assert table["exhaustive"]
    n = len(definition["options"])
    top = definition.get("max_selections", n)
    assert table["rows"]
    scores = []
    for row in table["rows"]:
        result = api.grade("msq", definition, key, strategy, params, {"selected": row["selected"]} if row["selected"] else None)
        assert fraction_to_str(result.score) == row["score"], (strategy, params, row["selected"])
        assert result.classification == row["classification"]
        assert len(row["selected"]) <= top
        scores.append(result.score)
    low, high = api.score_bounds("msq", definition, key, strategy, params)
    assert (low, high) == (min(scores), max(scores))
    assert result.max_score == high
