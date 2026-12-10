"""
Public interface of the grading module.

Every other module (questions, exams, attempts, results, imports) talks to
grading *only* through the functions in this file. The implementation lives
in ``response_types.py`` (per-type validation and evaluation "facts"),
``strategies.py`` (the strategy registry that turns facts into scores),
``rules.py`` (the declarative MSQ rule engine) and ``validation.py``.

Contract summary (details in docs/ARCHITECTURE.md §5 and docs/GRADING.md):

* Numbers are exact ``fractions.Fraction`` values; in JSON they are strings.
* ``params`` are the *resolved* strategy parameters: preset version params
  shallow-merged with the question's ``params_override``.
* No function here executes user-provided code. Custom rules are data.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from fractions import Fraction
from typing import Any, Literal

QUESTION_TYPES: tuple[str, ...] = (
    "mcq",
    "msq",
    "true_false",
    "numerical",
    "text",
    "matching",
    "ordering",
    "multi_numerical",
)

Classification = Literal["correct", "partial", "incorrect", "unanswered"]


@dataclass(frozen=True)
class Issue:
    """A validation finding. ``error`` blocks saving/publishing; ``warning`` does not."""

    level: Literal["error", "warning"]
    code: str
    message: str
    path: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class ResponseInvalid(ValueError):
    """A student response payload does not fit the question (wrong shape/ids)."""

    def __init__(self, message: str, path: str = ""):
        super().__init__(message)
        self.message = message
        self.path = path


@dataclass
class GradeResult:
    score: Fraction
    max_score: Fraction
    classification: Classification
    explanation: str  # one or two plain sentences, safe to show after solution release
    details: dict[str, Any] = field(default_factory=dict)  # facts used (counts, matched rule ...)


# --- Implemented in the grading package; imported lazily to keep this file
# --- the single, readable source of the contract. ---------------------------


def validate_definition(qtype: str, definition: dict) -> list[Issue]:
    """Validate the student-visible structure of a question (options, items, fields)."""
    from .validation import validate_definition as impl

    return impl(qtype, definition)


def validate_answer_key(qtype: str, definition: dict, answer_key: dict) -> list[Issue]:
    """Validate a typed answer key against the definition (ids exist, cardinality ...)."""
    from .validation import validate_answer_key as impl

    return impl(qtype, definition, answer_key)


def validate_strategy_params(strategy: str, params: dict) -> list[Issue]:
    """Validate preset-level parameters for a strategy (schema, bounds, rule syntax)."""
    from .validation import validate_strategy_params as impl

    return impl(strategy, params)


def resolve_params(preset_params: dict, override: dict | None) -> dict:
    """Shallow-merge a question's ``params_override`` over the preset version params."""
    merged = dict(preset_params or {})
    merged.update(override or {})
    return merged


def validate_question_grading(
    qtype: str, definition: dict, answer_key: dict, strategy: str, params: dict
) -> list[Issue]:
    """Full check of one question: type/strategy compatibility, option references
    in params, score bounds, missing/conflicting cases."""
    from .validation import validate_question_grading as impl

    return impl(qtype, definition, answer_key, strategy, params)


def score_bounds(
    qtype: str, definition: dict, answer_key: dict, strategy: str, params: dict
) -> tuple[Fraction, Fraction]:
    """(minimum, maximum) achievable score for this question under this policy."""
    from .strategies import score_bounds as impl

    return impl(qtype, definition, answer_key, strategy, params)


def marking_summary(qtype: str, strategy: str, params: dict) -> str:
    """Student-safe one-line description, e.g. "+4 correct, −1 incorrect, 0 unanswered".

    Never reveals answer-dependent configuration (option weights, combinations,
    rule conditions naming options)."""
    from .strategies import marking_summary as impl

    return impl(qtype, strategy, params)


def normalize_response(qtype: str, definition: dict, payload: Any) -> dict | None:
    """Validate and canonicalise a response payload.

    Returns ``None`` when the payload represents "no answer" (``None``, an
    empty selection, blank text ...). Raises ``ResponseInvalid`` otherwise."""
    from .response_types import normalize_response as impl

    return impl(qtype, definition, payload)


def grade(
    qtype: str, definition: dict, answer_key: dict, strategy: str, params: dict, payload: Any
) -> GradeResult:
    """Deterministically grade one response (payload may be ``None``)."""
    from .strategies import grade as impl

    return impl(qtype, definition, answer_key, strategy, params, payload)


def strategy_catalogue() -> list[dict]:
    """Strategies with label, description, applicable types, parameter JSON
    Schema and default parameters — drives the visual preset editor."""
    from .strategies import strategy_catalogue as impl

    return impl()


def truth_table(
    qtype: str, definition: dict, answer_key: dict, strategy: str, params: dict
) -> dict:
    """Scoring table for MSQ-style questions.

    ``{"exhaustive": bool, "rows": [{"selected": [...], "score": "4",
    "classification": "correct", "explanation": "..."}]}``. Exhaustive (all
    2**n subsets including the empty response) when n <= 6 options, otherwise
    a representative sample."""
    from .validation import truth_table as impl

    return impl(qtype, definition, answer_key, strategy, params)


def answer_format_hint(answer_key: dict) -> str | None:
    """Student-safe hint such as "Give your answer to 3 significant figures." derived
    from a numerical answer key's precision rules; ``None`` if the key sets none."""
    from .response_types import answer_format_hint as impl

    return impl(answer_key)


def admin_explanation(qtype: str, strategy: str, params: dict) -> str:
    """PRIVATE plain-language description of the complete policy, including
    answer-dependent parts (weights, combinations, rules, groups). Never show it
    to students; ``marking_summary`` is the student-safe counterpart."""
    from .strategies import admin_explanation as impl

    return impl(qtype, strategy, params)


def rule_stats(qtype: str, definition: dict, answer_key: dict, strategy: str, params: dict) -> dict | None:
    """Precedence statistics for rule-like MSQ strategies (``msq_rules``,
    ``msq_threshold``, ``msq_combination``): per item "matches" (selections whose
    condition holds) vs "fires" (selections it actually decides, first match wins),
    plus ``total`` selections and ``default_fires``. ``None`` when not applicable."""
    from .strategies import rule_stats as impl

    return impl(qtype, definition, answer_key, strategy, params)
