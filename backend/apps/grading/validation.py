"""
Validation entry points behind ``grading.api``.

Three layers, from cheap to contextual:

* ``validate_definition`` / ``validate_answer_key`` - one question's structure.
* ``validate_strategy_params`` - a preset version on its own (schema, ranges,
  rule syntax, conflicting or unreachable entries). Needs no question.
* ``validate_question_grading`` - a preset *applied to* a question: type
  compatibility, option references, clamped outcomes, score bounds.

``truth_table`` lists the score for every possible selection so an author can
check a policy before saving it.
"""

from __future__ import annotations

from itertools import chain, combinations

from . import response_types
from .api import Issue
from .numbers import display_score, fraction_to_str
from .response_types import msq_facts, option_ids
from .schema import GradingConfigError
from .strategies import (
    QuestionContext,
    get_strategy,
    grade_facts,
    params_issues,
    representative_subsets,
    REGISTRY,
    score_bounds,
)

TRUTH_TABLE_EXHAUSTIVE_LIMIT = 6


def validate_definition(qtype: str, definition: dict) -> list[Issue]:
    return response_types.validate_definition(qtype, definition)


def validate_answer_key(qtype: str, definition: dict, answer_key: dict) -> list[Issue]:
    return response_types.validate_answer_key(qtype, definition, answer_key)


def validate_strategy_params(strategy: str, params: dict) -> list[Issue]:
    if strategy not in REGISTRY:
        return [Issue("error", "unknown_strategy", f'Unknown grading strategy "{strategy}".', "strategy")]
    issues, parsed = params_issues(strategy, params)
    if parsed is not None:
        issues += get_strategy(strategy).check(parsed)
    return issues


def validate_question_grading(
    qtype: str, definition: dict, answer_key: dict, strategy: str, params: dict
) -> list[Issue]:
    if strategy not in REGISTRY:
        return [Issue("error", "unknown_strategy", f'Unknown grading strategy "{strategy}".', "strategy")]
    strat = get_strategy(strategy)
    if qtype not in strat.types:
        return [
            Issue(
                "error",
                "strategy_type_mismatch",
                f'Strategy "{strategy}" cannot grade {qtype} questions (applies to: {", ".join(strat.types)}).',
                "strategy",
            )
        ]
    issues = validate_strategy_params(strategy, params)
    if qtype == "numerical":
        issues += [i for i in response_types._numerical_key_issues(answer_key or {})]
    if any(i.level == "error" for i in issues):
        return issues
    structural = validate_definition(qtype, definition) + validate_answer_key(qtype, definition, answer_key)
    if any(i.level == "error" for i in structural):
        return issues  # reported by the definition/answer-key checks; bounds would be meaningless
    ctx = QuestionContext(qtype, definition, answer_key)
    parsed = strat.Params.model_validate(params)
    issues += strat.check_question(ctx, parsed)
    if not any(i.level == "error" for i in issues):
        _, high = score_bounds(qtype, definition, answer_key, strategy, params)
        if high < 0 and not any(i.code == "negative_max_score" for i in issues):
            issues.append(Issue("error", "negative_max_score", "The maximum score for this question is negative.", "params"))
    return issues


def _row_subsets(qtype: str, ids: list[str], correct: list[str]) -> tuple[bool, list[tuple[str, ...]]]:
    if qtype == "mcq":
        return True, [(), *[(i,) for i in ids]]
    if len(ids) <= TRUTH_TABLE_EXHAUSTIVE_LIMIT:
        return True, list(chain.from_iterable(combinations(ids, k) for k in range(len(ids) + 1)))
    return False, representative_subsets(ids, correct)


def truth_table(qtype: str, definition: dict, answer_key: dict, strategy: str, params: dict) -> dict:
    """Score for each selection of an MCQ/MSQ question (see ``api.truth_table``)."""
    strat = get_strategy(strategy)
    if qtype not in ("mcq", "msq") or qtype not in strat.types:
        raise GradingConfigError("Truth tables are available for mcq/msq questions with a matching strategy.")
    ids = option_ids(definition)
    exhaustive, subsets = _row_subsets(qtype, ids, list(answer_key.get("correct", [])))
    rows = []
    for selected in subsets:
        if qtype == "msq":
            facts = msq_facts(definition, answer_key, selected)
        else:
            response = {"selected": selected[0]} if selected else None
            facts = response_types.evaluate_facts("mcq", definition, answer_key, response)
        outcome, classification = grade_facts(strategy, qtype, facts, params)
        rows.append(
            {
                "selected": list(selected),
                "score": fraction_to_str(outcome.score),
                "display_score": display_score(outcome.score),
                "classification": classification,
                "explanation": outcome.explanation,
            }
        )
    return {"exhaustive": exhaustive, "rows": rows}
