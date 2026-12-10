"""
Built-in grading presets (version 1, ``is_builtin=True``).

``ensure_builtin_presets`` is idempotent and runs after every ``migrate``
(see ``GradingConfig.ready``), so a fresh database - including the test
database - always contains them. Existing presets are never modified: a
preset an administrator has already versioned keeps its history.
"""

from __future__ import annotations

from django.db import transaction

from .models import GradingPreset, GradingPresetVersion
from .validation import validate_strategy_params

_RULES_JEE = {
    "rules": [
        {"label": "Blank", "when": {"type": "unanswered"}, "then": {"type": "score", "value": "0"}},
        {"label": "Exact", "when": {"type": "exact_match"}, "then": {"type": "score", "value": "4"}},
        {"label": "Any incorrect option",
         "when": {"type": "compare", "var": "incorrect_selected", "op": ">", "value": "0"},
         "then": {"type": "score", "value": "-2"}},
        {"label": "Partial: +1 per correct option",
         "when": {"type": "compare", "var": "correct_selected", "op": ">=", "value": "1"},
         "then": {"type": "expression",
                  "expr": {"op": "mul", "args": [{"var": "correct_selected"}, {"const": "1"}]}}},
    ],
    "default": {"type": "score", "value": "0"},
    "min_score": "-2",
    "max_score": "4",
}  # fmt: skip

# (key, name, description, strategy, params)
BUILTIN_PRESETS: list[tuple[str, str, str, str, dict]] = [
    ("mcq-4-1", "MCQ +4 / -1", "Single choice: 4 marks correct, 1 mark deducted when wrong.", "fixed",
     {"correct": "4", "incorrect": "-1", "unanswered": "0"}),
    ("mcq-3-1", "MCQ +3 / -1", "Single choice: 3 marks correct, 1 mark deducted when wrong.", "fixed",
     {"correct": "3", "incorrect": "-1", "unanswered": "0"}),
    ("mcq-1-0", "MCQ +1 / 0", "Single choice: 1 mark, no negative marking. Override the params for other values.",
     "fixed", {"correct": "1", "incorrect": "0", "unanswered": "0"}),
    ("gate-mcq-1", "GATE MCQ 1 mark", "1 mark; a wrong answer loses 1/3 mark.", "fractional_negative",
     {"marks": "1", "negative_fraction": "1/3", "unanswered": "0"}),
    ("gate-mcq-2", "GATE MCQ 2 marks", "2 marks; a wrong answer loses 2/3 mark.", "fractional_negative",
     {"marks": "2", "negative_fraction": "1/3", "unanswered": "0"}),
    ("true-false-1", "True/False +1", "1 mark for the right answer, no negative marking.", "fixed",
     {"correct": "1", "incorrect": "0", "unanswered": "0"}),
    ("msq-exact-no-penalty", "MSQ all-or-nothing (+2)", "2 marks only for the exact correct set.", "msq_exact",
     {"correct": "2", "incorrect": "0", "unanswered": "0"}),
    ("msq-exact-penalty", "MSQ all-or-nothing (+4 / -2)", "4 marks for the exact set, 2 deducted otherwise.",
     "msq_exact", {"correct": "4", "incorrect": "-2", "unanswered": "0"}),
    ("msq-jee-advanced", "MSQ JEE Advanced partial", "Full 4; +1 per correct option when nothing wrong is chosen; -2 for any wrong option.",
     "msq_subset_partial", {"full": "4", "per_correct": "1", "incorrect": "-2", "unanswered": "0"}),
    ("msq-proportional", "MSQ proportional", "Full 4 scaled by the share of correct options chosen; 0 if any wrong option.",
     "msq_proportional", {"full": "4", "incorrect": "0", "unanswered": "0"}),
    ("msq-weighted", "MSQ option weights (example)", "Example weights for options a-d; edit the weights to match the question.",
     "msq_weighted", {"weights": {"a": "2", "b": "-1", "c": "2", "d": "-1"}, "min_score": "-2", "max_score": "4", "unanswered": "0"}),
    ("msq-correct-minus-incorrect", "MSQ correct minus incorrect", "+1 per correct option, -1 per incorrect option, between 0 and 4.",
     "msq_correct_minus_incorrect", {"per_correct": "1", "per_incorrect": "1", "min_score": "0", "max_score": "4", "unanswered": "0"}),
    ("msq-combination", "MSQ combination table (example)", "Example table: a+c = 4, a alone = 1, c alone = 1, anything else -1.",
     "msq_combination", {"combinations": [{"options": ["a", "c"], "score": "4"}, {"options": ["a"], "score": "1"},
                                          {"options": ["c"], "score": "1"}], "default": "-1", "unanswered": "0"}),
    ("msq-rules-example", "MSQ custom rules (JEE Advanced equivalent)", "A rule set that reproduces JEE Advanced partial marking.",
     "msq_rules", _RULES_JEE),
    ("numerical-no-penalty", "Numerical +4 / 0", "4 marks for a correct value, nothing otherwise.", "fixed",
     {"correct": "4", "incorrect": "0", "unanswered": "0"}),
    ("numerical-penalty", "Numerical +4 / -1", "4 marks for a correct value, 1 deducted when wrong.", "fixed",
     {"correct": "4", "incorrect": "-1", "unanswered": "0"}),
    ("text-exact", "Short text +1", "1 mark for an accepted answer.", "fixed",
     {"correct": "1", "incorrect": "0", "unanswered": "0"}),
    ("matching-all-or-nothing", "Matching all-or-nothing", "4 marks only if every pair is right.", "component",
     {"mode": "all_or_nothing", "full": "4", "incorrect": "0", "unanswered": "0"}),
    ("matching-per-pair", "Matching per pair", "1 mark for each correct pair.", "component",
     {"mode": "per_component", "per_component": "1", "per_wrong": "0", "unanswered": "0"}),
    ("ordering-all-or-nothing", "Ordering all-or-nothing", "4 marks only for the exact order.", "component",
     {"mode": "all_or_nothing", "full": "4", "incorrect": "0", "unanswered": "0"}),
    ("ordering-per-position", "Ordering per position", "1 mark for each item in the right position.", "component",
     {"mode": "per_component", "per_component": "1", "per_wrong": "0", "unanswered": "0"}),
    ("multi-numeric-per-field", "Multi-numeric per field", "1 mark for each correct field.", "component",
     {"mode": "per_component", "per_component": "1", "per_wrong": "0", "unanswered": "0"}),
    # --- added in V2 (new keys only; version 1 of the keys above is never touched) ---
    ("numerical-sigfig-4-0", "Numerical +4 / 0 (significant-figure key)",
     "4 marks, no penalty. Pair it with an answer key that uses a significant_figures rule (for example 3 s.f.); "
     "add a partial entry to give half marks for the right value written with the wrong precision.",
     "fixed", {"correct": "4", "incorrect": "0", "unanswered": "0"}),
    ("numerical-decimals-4-1", "Numerical +4 / -1 (decimal-places key)",
     "4 marks, 1 deducted when wrong. Pair it with an answer key that uses a decimal_places rule (for example 2 places).",
     "fixed", {"correct": "4", "incorrect": "-1", "unanswered": "0"}),
    ("msq-pick-2-correct-minus-incorrect", "MSQ choose 2: +2 per correct, -1 per wrong",
     "For 'select exactly two' questions (set max_selections to 2 on the question): +2 for each correct option, "
     "1 deducted for each wrong one, never below 0.",
     "msq_correct_minus_incorrect",
     {"per_correct": "2", "per_incorrect": "1", "min_score": "0", "max_score": "4", "unanswered": "0"}),
    ("msq-threshold-example", "MSQ score tiers (3+ correct = 4, 2 = 2, 1 = 1)",
     "Score by how many correct options were chosen: 3 or more = 4, 2 = 2, 1 = 1; any wrong option = -1.",
     "msq_threshold",
     {"tiers": [{"min_correct": 3, "score": "4"}, {"min_correct": 2, "score": "2"}, {"min_correct": 1, "score": "1"}],
      "default": "0", "any_wrong": "-1", "unanswered": "0"}),
    ("msq-groups-example", "MSQ option groups (example)",
     "Example for options a-d: group 1 (a, b) is all-or-nothing for 2 marks, group 2 (c, d) gives +1 per correct and -1 per wrong; total 0 to 3.",
     "msq_groups",
     {"groups": [{"name": "Group 1", "options": ["a", "b"], "mode": "all_or_nothing", "score": "2", "otherwise": "0"},
                 {"name": "Group 2", "options": ["c", "d"], "mode": "per_correct", "per_correct": "1", "per_incorrect": "1"}],
      "min_score": "0", "max_score": "3", "unanswered": "0"}),
]  # fmt: skip


def ensure_builtin_presets(using: str = "default") -> int:
    """Create any missing built-in preset (with version 1). Returns how many were created."""
    created = 0
    for key, name, description, strategy, params in BUILTIN_PRESETS:
        errors = [i for i in validate_strategy_params(strategy, params) if i.level == "error"]
        if errors:  # a programming error in this file, never a data problem
            raise RuntimeError(f"Built-in preset {key} is invalid: {errors[0].message} ({errors[0].path})")
        with transaction.atomic(using=using):
            preset, was_created = GradingPreset.objects.using(using).get_or_create(
                key=key, defaults={"name": name, "description": description, "is_builtin": True}
            )
            if was_created or not preset.versions.exists():
                GradingPresetVersion.objects.using(using).create(
                    preset=preset, version=1, strategy=strategy, params=params, notes="Built-in preset."
                )
                created += int(was_created)
    return created
