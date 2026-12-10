"""
Grading strategies.

A *strategy* turns the **facts** produced by ``response_types`` (counts of
correct / incorrect selections, matched numeric rule, components correct ...)
plus validated **params** into an exact ``Fraction`` score. Presets pin a
strategy key and params; questions reference a preset version.

Each strategy declares

* ``label`` / ``description`` / ``types`` - what the preset editor shows,
* ``Params`` - a pydantic model (``extra="forbid"``, numbers as strings),
* ``grade(facts, params)`` - the score and a short human explanation,
* ``bounds(ctx, params)`` - exact (min, max) achievable score,
* ``summary(qtype, params)`` - a *student-safe* marking line that never reveals
  option weights, combination tables or rules that name option ids,
* ``check`` / ``check_question`` - preset-level and question-level diagnostics.

Classification (docs/ARCHITECTURE.md section 5): ``unanswered``; ``correct`` when
the facts say the response is fully correct; ``partial`` when the score is
positive but the response is not fully correct (or a numeric partial range
matched); otherwise ``incorrect``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from fractions import Fraction
from functools import lru_cache
from itertools import chain, combinations
from typing import Any, Literal

from pydantic import Field, ValidationError, field_validator

from .api import Classification, GradeResult, Issue, ResponseInvalid
from .numbers import display_score, fraction_to_str, parse_number
from .response_types import (
    component_count,
    evaluate_facts,
    msq_facts,
    normalize_response,
    option_ids,
    selection_limits,
)
from .rules import RuleSet, describe_action, describe_condition, eval_condition, evaluate_rules, option_refs, static_truth
from .schema import GradingConfigError, Num, StrictModel, issues_from_pydantic

ZERO = Fraction(0)
ENUMERATION_LIMIT = 12  # option count up to which bounds are computed by enumeration


# ---------------------------------------------------------------------------
# Formatting helpers (Unicode minus, exact when 2 dp would be lossy)
# ---------------------------------------------------------------------------


def fmt(value: Fraction) -> str:
    """Plain number text: 2-dp display when exact, otherwise the exact fraction."""
    shown = display_score(value)
    text = shown if parse_number(shown) == value else fraction_to_str(value)
    return text.replace("-", "−")


def signed(value: Fraction) -> str:
    """"+4", "−1/3" or "0" - for marking lines and explanations."""
    if value > 0:
        return f"+{fmt(value)}"
    return fmt(value) if value < 0 else "0"


def _plural(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def _clamp(value: Fraction, lo: Fraction | None, hi: Fraction | None) -> Fraction:
    if lo is not None:
        value = max(value, lo)
    if hi is not None:
        value = min(value, hi)
    return value


def _num(value: str | None) -> Fraction | None:
    return None if value is None else parse_number(value)


def _issue(code: str, message: str, path: str, level: str = "error") -> Issue:
    return Issue(level, code, message, path)  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# Strategy base classes
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class QuestionContext:
    qtype: str
    definition: dict
    answer_key: dict


@dataclass
class Outcome:
    score: Fraction
    explanation: str
    raw: Fraction | None = None  # before clamping, for diagnostics
    extra: dict[str, Any] = field(default_factory=dict)


def _tag(score: Fraction, correct: bool) -> str:
    if correct:
        return " (full marks)"
    return " (partial credit)" if score > 0 else ""


class Strategy:
    key: str = ""
    label: str = ""
    description: str = ""
    types: tuple[str, ...] = ()
    Params: type[StrictModel]
    defaults: dict[str, Any] = {}
    handles_unanswered = True  # msq_rules lets its rules decide instead

    def grade(self, facts: dict, p: Any) -> Outcome:
        if facts["unanswered"] and self.handles_unanswered:
            score = parse_number(p.unanswered)
            return Outcome(score, f"No answer was given: {signed(score)}.")
        return self.grade_answered(facts, p)

    def grade_answered(self, facts: dict, p: Any) -> Outcome:
        raise NotImplementedError

    def bounds(self, ctx: QuestionContext, p: Any) -> tuple[Fraction, Fraction]:
        raise NotImplementedError

    def summary(self, qtype: str, p: Any) -> str:
        raise NotImplementedError

    def explain(self, qtype: str, p: Any) -> str:
        """PRIVATE plain-language description of the whole policy (admin only)."""
        return self.summary(qtype, p)

    def stats(self, ctx: "QuestionContext", p: Any) -> dict | None:
        """Per-rule "fires for N of M selections" for rule-like strategies, else None."""
        return None

    def check(self, p: Any) -> list[Issue]:
        """Preset-level semantic checks (the schema was already validated)."""
        return []

    def check_question(self, ctx: QuestionContext, p: Any) -> list[Issue]:
        """Question-level checks: option references, clamped outcomes ..."""
        return []

    # -- helpers ---------------------------------------------------------
    def _negative_max(self, maximum: Fraction, path: str) -> list[Issue]:
        if maximum < 0:
            return [_issue("negative_max_score", "The maximum score must be 0 or more.", path)]
        return []

    def _magnitude(self, value: str, path: str) -> list[Issue]:
        if parse_number(value) < 0:
            return [_issue("negative_magnitude", "Enter a positive amount; it is subtracted automatically.", path)]
        return []


class MsqStrategy(Strategy):
    """Base for multiple-select strategies: bounds by enumerating subsets."""

    types = ("msq",)

    def subsets(self, ctx: QuestionContext) -> list[tuple[str, ...]]:
        """Every selection a student can actually submit (``max_selections`` is
        enforced when the response is normalised, so larger sets are impossible)."""
        ids = option_ids(ctx.definition)
        if len(ids) <= ENUMERATION_LIMIT:
            rows = list(chain.from_iterable(combinations(ids, k) for k in range(len(ids) + 1)))
        else:
            rows = representative_subsets(ids, ctx.answer_key.get("correct", []))
        _, top = selection_limits(ctx.definition)
        return [r for r in rows if top is None or len(r) <= top]

    def outcomes(self, ctx: QuestionContext, p: Any) -> list[tuple[tuple[str, ...], Outcome]]:
        return [
            (s, self.grade(msq_facts(ctx.definition, ctx.answer_key, s), p)) for s in self.subsets(ctx)
        ]

    def bounds(self, ctx: QuestionContext, p: Any) -> tuple[Fraction, Fraction]:
        scores = [o.score for _, o in self.outcomes(ctx, p)]
        lo, hi = min(scores), max(scores)
        if len(option_ids(ctx.definition)) > ENUMERATION_LIMIT:
            # Sampling is not exhaustive: honour declared limits when present.
            declared_lo, declared_hi = _num(getattr(p, "min_score", None)), _num(getattr(p, "max_score", None))
            lo = declared_lo if declared_lo is not None else lo
            hi = declared_hi if declared_hi is not None else hi
        return lo, hi

    def check_question(self, ctx: QuestionContext, p: Any) -> list[Issue]:
        clamped = [s for s, o in self.outcomes(ctx, p) if o.raw is not None and o.raw != o.score]
        if clamped:
            return [
                _issue(
                    "outcome_clamped",
                    f"{len(clamped)} possible selection(s) would score outside min_score/max_score "
                    "and are clamped to those limits.",
                    "params",
                    "warning",
                )
            ]
        return []


def representative_subsets(ids: list[str], correct: list[str]) -> list[tuple[str, ...]]:
    """Empty, each single option, the correct set, correct +/- one option, all options."""
    order = {i: n for n, i in enumerate(ids)}
    base = frozenset(c for c in correct if c in order)
    candidates: list[frozenset[str]] = [frozenset()]
    candidates += [frozenset([i]) for i in ids]
    candidates.append(base)
    candidates += [base - {c} for c in sorted(base, key=order.get)]  # type: ignore[arg-type]
    candidates += [base | {i} for i in ids if i not in base]
    candidates.append(frozenset(ids))
    seen: set[frozenset[str]] = set()
    rows: list[tuple[str, ...]] = []
    for c in candidates:
        if c not in seen:
            seen.add(c)
            rows.append(tuple(sorted(c, key=order.get)))  # type: ignore[arg-type]
    return rows


def _selection_rows(strategy: "MsqStrategy", ctx: QuestionContext) -> list[tuple[str, ...]] | None:
    """All selectable subsets when the question is small enough to enumerate, else None."""
    if len(option_ids(ctx.definition)) > ENUMERATION_LIMIT:
        return None
    return strategy.subsets(ctx)


# ---------------------------------------------------------------------------
# fixed
# ---------------------------------------------------------------------------


class FixedParams(StrictModel):
    correct: Num
    incorrect: Num = "0"
    unanswered: Num = "0"


class FixedStrategy(Strategy):
    key = "fixed"
    label = "Fixed marks"
    description = (
        "A fixed number of marks for a correct answer, an incorrect answer and no answer. "
        "Numerical questions with partial-credit ranges award the correct marks times the range fraction."
    )
    types = ("mcq", "true_false", "numerical", "text")
    Params = FixedParams
    defaults = {"correct": "4", "incorrect": "-1", "unanswered": "0"}

    def grade_answered(self, facts, p):
        correct, wrong = parse_number(p.correct), parse_number(p.incorrect)
        if facts["correct"]:
            return Outcome(correct, f"Correct answer: {signed(correct)}.")
        if facts.get("partial"):
            frac = facts["fraction"]
            score = correct * frac
            return Outcome(
                score,
                f"The answer falls in a partial-credit range ({fmt(frac)} of full marks): {signed(score)} (partial credit).",
            )
        return Outcome(wrong, f"Incorrect answer: {signed(wrong)}.")

    def bounds(self, ctx, p):
        correct = parse_number(p.correct)
        scores = [correct, parse_number(p.incorrect), parse_number(p.unanswered)]
        for entry in ctx.answer_key.get("partial", []) if ctx.qtype == "numerical" else []:
            try:
                scores.append(correct * parse_number(entry["fraction"]))
            except (KeyError, TypeError, ValueError):
                continue
        return min(scores), max(scores)

    def summary(self, qtype, p):
        return (
            f"{signed(parse_number(p.correct))} correct, {signed(parse_number(p.incorrect))} incorrect, "
            f"{signed(parse_number(p.unanswered))} unanswered"
        )

    def explain(self, qtype, p):
        text = (
            f"A correct answer scores {signed(parse_number(p.correct))}; an incorrect answer scores {signed(parse_number(p.incorrect))}; "
            f"leaving it blank scores {signed(parse_number(p.unanswered))}."
        )
        if qtype == "numerical":
            text += (
                " The answer key decides what is correct: its accepted rules are tried first, then its partial-credit ranges "
                "in order (first match wins); a partial match scores the correct marks times that range's fraction."
            )
        return text

    def check(self, p):
        issues = self._negative_max(parse_number(p.correct), "params.correct")
        if parse_number(p.correct) < parse_number(p.incorrect):
            issues.append(_issue("correct_below_incorrect", "A correct answer scores less than an incorrect one.", "params", "warning"))
        return issues


# ---------------------------------------------------------------------------
# fractional_negative
# ---------------------------------------------------------------------------


class FractionalNegativeParams(StrictModel):
    marks: Num
    negative_fraction: Num
    unanswered: Num = "0"


class FractionalNegativeStrategy(Strategy):
    key = "fractional_negative"
    label = "Fractional negative marking"
    description = "Full marks when correct; a wrong answer loses a fraction of the marks (GATE: 1/3 of 1 or 2 marks)."
    types = ("mcq", "true_false")
    Params = FractionalNegativeParams
    defaults = {"marks": "1", "negative_fraction": "1/3", "unanswered": "0"}

    @staticmethod
    def _penalty(p) -> Fraction:
        return -parse_number(p.marks) * parse_number(p.negative_fraction)

    def grade_answered(self, facts, p):
        if facts["correct"]:
            score = parse_number(p.marks)
            return Outcome(score, f"Correct answer: {signed(score)}.")
        score = self._penalty(p)
        return Outcome(score, f"Incorrect answer: {signed(score)}.")

    def bounds(self, ctx, p):
        scores = [parse_number(p.marks), self._penalty(p), parse_number(p.unanswered)]
        return min(scores), max(scores)

    def summary(self, qtype, p):
        return (
            f"{signed(parse_number(p.marks))} correct, {signed(self._penalty(p))} incorrect, "
            f"{signed(parse_number(p.unanswered))} unanswered"
        )

    def explain(self, qtype, p):
        return (
            f"A correct answer scores {signed(parse_number(p.marks))}. A wrong answer loses {fmt(parse_number(p.negative_fraction))} of the "
            f"marks, i.e. {signed(self._penalty(p))}. A blank answer scores {signed(parse_number(p.unanswered))}."
        )

    def check(self, p):
        issues = self._negative_max(parse_number(p.marks), "params.marks")
        fraction = parse_number(p.negative_fraction)
        if fraction < 0:
            issues.append(_issue("negative_magnitude", "negative_fraction cannot be negative.", "params.negative_fraction"))
        elif fraction > 1:
            issues.append(_issue("large_penalty", "A wrong answer loses more than the marks for a correct one.", "params.negative_fraction", "warning"))
        return issues


# ---------------------------------------------------------------------------
# MSQ strategies
# ---------------------------------------------------------------------------


def _msq_phrase(f: dict) -> str:
    text = f"{f['correct_selected']} of {f['total_correct']} correct options selected"
    wrong = f["incorrect_selected"]
    return text + (" and no incorrect option" if wrong == 0 else f" and {_plural(wrong, 'incorrect option')}")


def _msq_sentence(facts: dict, score: Fraction) -> str:
    return f"{_msq_phrase(facts)}: {signed(score)}{_tag(score, facts['exact'])}."


class MsqExactParams(StrictModel):
    correct: Num
    incorrect: Num = "0"
    unanswered: Num = "0"


class MsqExactStrategy(MsqStrategy):
    key = "msq_exact"
    label = "MSQ - all or nothing"
    description = "Marks only when exactly the correct options (or an accepted alternative set) are selected."
    Params = MsqExactParams
    defaults = {"correct": "4", "incorrect": "0", "unanswered": "0"}

    def grade_answered(self, facts, p):
        score = parse_number(p.correct) if facts["exact"] else parse_number(p.incorrect)
        return Outcome(score, _msq_sentence(facts, score))

    def summary(self, qtype, p):
        return (
            f"{signed(parse_number(p.correct))} if exactly the correct options are selected, "
            f"{signed(parse_number(p.incorrect))} otherwise, {signed(parse_number(p.unanswered))} unanswered"
        )

    def explain(self, qtype, p):
        return (
            f"Selecting exactly the correct options (or one of the accepted alternative sets) scores {signed(parse_number(p.correct))}. "
            f"Any other selection scores {signed(parse_number(p.incorrect))}. Blank scores {signed(parse_number(p.unanswered))}."
        )

    def check(self, p):
        return self._negative_max(parse_number(p.correct), "params.correct")


class MsqSubsetPartialParams(StrictModel):
    full: Num
    per_correct: Num = "0"
    incorrect: Num = "0"
    unanswered: Num = "0"


class MsqSubsetPartialStrategy(MsqStrategy):
    key = "msq_subset_partial"
    label = "MSQ - JEE Advanced partial marking"
    description = (
        "Full marks for the exact correct set. Any incorrect option scores the penalty. "
        "Otherwise each correct option chosen earns a fixed amount."
    )
    Params = MsqSubsetPartialParams
    defaults = {"full": "4", "per_correct": "1", "incorrect": "-2", "unanswered": "0"}

    def grade_answered(self, facts, p):
        if facts["exact"]:
            score = parse_number(p.full)
        elif facts["incorrect_selected"] > 0:
            score = parse_number(p.incorrect)
        else:
            score = parse_number(p.per_correct) * facts["correct_selected"]
        return Outcome(score, _msq_sentence(facts, score))

    def summary(self, qtype, p):
        return (
            f"{signed(parse_number(p.full))} for all correct options; "
            f"{signed(parse_number(p.per_correct))} per correct option if no incorrect option is chosen; "
            f"{signed(parse_number(p.incorrect))} if any incorrect option is chosen; "
            f"{signed(parse_number(p.unanswered))} unanswered"
        )

    def explain(self, qtype, p):
        return (
            f"The exact correct set scores {signed(parse_number(p.full))}. If any incorrect option is selected the score is "
            f"{signed(parse_number(p.incorrect))}. Otherwise each correct option selected adds {signed(parse_number(p.per_correct))}. "
            f"Blank scores {signed(parse_number(p.unanswered))}."
        )

    def check(self, p):
        issues = self._negative_max(parse_number(p.full), "params.full")
        if parse_number(p.per_correct) < 0:
            issues.append(_issue("negative_magnitude", "per_correct cannot be negative.", "params.per_correct"))
        return issues


class MsqProportionalParams(StrictModel):
    full: Num
    incorrect: Num = "0"
    unanswered: Num = "0"


class MsqProportionalStrategy(MsqStrategy):
    key = "msq_proportional"
    label = "MSQ - proportional"
    description = "Without any incorrect option, marks are full x (correct options chosen / total correct options)."
    Params = MsqProportionalParams
    defaults = {"full": "4", "incorrect": "0", "unanswered": "0"}

    def grade_answered(self, facts, p):
        if facts["exact"]:
            score = parse_number(p.full)
        elif facts["incorrect_selected"] > 0:
            score = parse_number(p.incorrect)
        else:
            score = parse_number(p.full) * Fraction(facts["correct_selected"], facts["total_correct"])
        return Outcome(score, _msq_sentence(facts, score))

    def summary(self, qtype, p):
        return (
            f"Up to {signed(parse_number(p.full))}, in proportion to the correct options chosen; "
            f"{signed(parse_number(p.incorrect))} if any incorrect option is chosen; "
            f"{signed(parse_number(p.unanswered))} unanswered"
        )

    def explain(self, qtype, p):
        return (
            f"The exact correct set scores {signed(parse_number(p.full))}. If any incorrect option is selected the score is "
            f"{signed(parse_number(p.incorrect))}. Otherwise the score is {signed(parse_number(p.full))} x (correct options selected / "
            f"correct options in the key). Blank scores {signed(parse_number(p.unanswered))}."
        )

    def check(self, p):
        return self._negative_max(parse_number(p.full), "params.full")


class _ClampedParams(StrictModel):
    min_score: Num | None = None
    max_score: Num | None = None

    def limits(self) -> tuple[Fraction | None, Fraction | None]:
        return _num(self.min_score), _num(self.max_score)


class MsqWeightedParams(_ClampedParams):
    weights: dict[str, Num] = Field(min_length=1)
    unanswered: Num = "0"


def _limit_issues(p: _ClampedParams) -> list[Issue]:
    lo, hi = p.limits()
    issues: list[Issue] = []
    if lo is not None and hi is not None and lo > hi:
        issues.append(_issue("min_exceeds_max", "min_score cannot exceed max_score.", "params.min_score"))
    if hi is not None and hi < 0:
        issues.append(_issue("negative_max_score", "The maximum score must be 0 or more.", "params.max_score"))
    return issues


def _limit_text(lo: Fraction | None, hi: Fraction | None) -> str:
    parts = []
    if hi is not None:
        parts.append(f"max {fmt(hi)}")
    if lo is not None and lo < 0:
        parts.append(f"min {fmt(lo)}")
    return "; " + ", ".join(parts) if parts else ""


class MsqWeightedStrategy(MsqStrategy):
    key = "msq_weighted"
    label = "MSQ - option weights"
    description = "Every option carries its own score (positive or negative); the selection scores the sum, optionally clamped."
    Params = MsqWeightedParams
    defaults = {
        "weights": {"a": "2", "b": "-1", "c": "2", "d": "-1"},
        "min_score": "-2", "max_score": "4", "unanswered": "0",
    }  # fmt: skip

    def grade_answered(self, facts, p):
        weights = {k: parse_number(v) for k, v in p.weights.items()}
        raw = sum((weights.get(o, ZERO) for o in facts["selected"]), ZERO)
        score = _clamp(raw, *p.limits())
        return Outcome(score, f"Option weights applied to your selection: {signed(score)}{_tag(score, facts['exact'])}.", raw)

    def summary(self, qtype, p):
        weights = [parse_number(v) for v in p.weights.values()]
        lo, hi = p.limits()
        top = sum((w for w in weights if w > 0), ZERO)
        bottom = sum((w for w in weights if w < 0), ZERO)
        top = min(top, hi) if hi is not None else top
        bottom = max(bottom, lo) if lo is not None else bottom
        return "Partial credit by option weights" + _limit_text(bottom, top)

    def explain(self, qtype, p):
        parts = ", ".join(f"{k} {signed(parse_number(v))}" for k, v in p.weights.items())
        lo, hi = p.limits()
        text = f"Each selected option adds its own weight ({parts}); options without a weight count 0. The sum is the score."
        if lo is not None or hi is not None:
            text += " The result is limited to " + " and ".join(
                x for x in (f"at least {fmt(lo)}" if lo is not None else "", f"at most {fmt(hi)}" if hi is not None else "") if x
            ) + "."
        return text + f" Blank scores {signed(parse_number(p.unanswered))}."

    def check(self, p):
        return _limit_issues(p)

    def check_question(self, ctx, p):
        issues = []
        ids = option_ids(ctx.definition)
        for key in p.weights:
            if key not in ids:
                issues.append(_issue("unknown_option_ref", f'Weight given for unknown option "{key}".', f"params.weights.{key}"))
        missing = [i for i in ids if i not in p.weights]
        if missing:
            issues.append(_issue("option_without_weight", f"No weight for option(s): {', '.join(missing)} (they count as 0).", "params.weights", "warning"))
        return issues + super().check_question(ctx, p)


class MsqCorrectMinusIncorrectParams(_ClampedParams):
    per_correct: Num
    per_incorrect: Num = "0"
    unanswered: Num = "0"


class MsqCorrectMinusIncorrectStrategy(MsqStrategy):
    key = "msq_correct_minus_incorrect"
    label = "MSQ - correct minus incorrect"
    description = "Each correct option adds marks and each incorrect option subtracts marks, optionally clamped."
    Params = MsqCorrectMinusIncorrectParams
    defaults = {"per_correct": "1", "per_incorrect": "1", "min_score": "0", "max_score": "4", "unanswered": "0"}

    def grade_answered(self, facts, p):
        raw = parse_number(p.per_correct) * facts["correct_selected"] - parse_number(p.per_incorrect) * facts["incorrect_selected"]
        score = _clamp(raw, *p.limits())
        return Outcome(score, _msq_sentence(facts, score), raw)

    def summary(self, qtype, p):
        lo, hi = p.limits()
        text = f"{signed(parse_number(p.per_correct))} per correct option, {signed(-parse_number(p.per_incorrect))} per incorrect option"
        return text + _limit_text(lo, hi)

    def explain(self, qtype, p):
        lo, hi = p.limits()
        text = (
            f"Each correct option selected adds {signed(parse_number(p.per_correct))} and each incorrect option selected subtracts "
            f"{fmt(parse_number(p.per_incorrect))}."
        )
        if lo is not None or hi is not None:
            text += " The result is limited to " + " and ".join(
                x for x in (f"at least {fmt(lo)}" if lo is not None else "", f"at most {fmt(hi)}" if hi is not None else "") if x
            ) + "."
        return text + f" Blank scores {signed(parse_number(p.unanswered))}."

    def check(self, p):
        issues = _limit_issues(p)
        issues += self._magnitude(p.per_incorrect, "params.per_incorrect")
        if parse_number(p.per_correct) < 0:
            issues.append(_issue("negative_magnitude", "per_correct cannot be negative.", "params.per_correct"))
        return issues


class Combination(StrictModel):
    options: list[str] = Field(min_length=1, max_length=10)
    score: Num

    @field_validator("options")
    @classmethod
    def _unique(cls, v: list[str]) -> list[str]:
        if len(set(v)) != len(v):
            raise ValueError("Option ids must be unique.")
        return v


class MsqCombinationParams(StrictModel):
    combinations: list[Combination] = Field(min_length=1, max_length=1024)
    default: Num = "0"
    unanswered: Num = "0"


class MsqCombinationStrategy(MsqStrategy):
    key = "msq_combination"
    label = "MSQ - combination table"
    description = "A table gives the score for specific combinations of selected options; every other selection gets the default."
    Params = MsqCombinationParams
    defaults = {
        "combinations": [
            {"options": ["a", "c"], "score": "4"},
            {"options": ["a"], "score": "1"},
            {"options": ["c"], "score": "1"},
        ],
        "default": "-1", "unanswered": "0",
    }  # fmt: skip

    def grade_answered(self, facts, p):
        chosen = set(facts["selected"])
        for combo in p.combinations:
            if set(combo.options) == chosen:
                score = parse_number(combo.score)
                return Outcome(score, f"Your selection matches a listed combination: {signed(score)}{_tag(score, facts['exact'])}.")
        score = parse_number(p.default)
        return Outcome(score, f"Your selection does not match any listed combination: {signed(score)}.")

    def summary(self, qtype, p):
        scores = [parse_number(c.score) for c in p.combinations] + [parse_number(p.default)]
        return f"Marks depend on the combination of options selected; max {fmt(max(scores))}, min {fmt(min(scores))}"

    def explain(self, qtype, p):
        lines = [f"{' + '.join(c.options)}: {signed(parse_number(c.score))}" for c in p.combinations]
        return (
            "The score depends on the exact set of options selected (order does not matter). "
            + "; ".join(lines)
            + f". Any other selection scores {signed(parse_number(p.default))}. Blank scores {signed(parse_number(p.unanswered))}."
        )

    def stats(self, ctx, p):
        rows = _selection_rows(self, ctx)
        if rows is None:
            return None
        matches = [0] * len(p.combinations)
        fires = [0] * len(p.combinations)
        shadow: list[set[int]] = [set() for _ in p.combinations]
        default = 0
        for sel in rows:
            if not sel:
                continue
            hits = [i for i, c in enumerate(p.combinations) if set(c.options) == set(sel)]
            for i in hits:
                matches[i] += 1
            if hits:
                fires[hits[0]] += 1
                for i in hits[1:]:
                    shadow[i].add(hits[0])
            else:
                default += 1
        items = [
            {"index": i, "label": " + ".join(c.options), "matches": matches[i], "fires": fires[i], "shadowed_by": sorted(shadow[i])}
            for i, c in enumerate(p.combinations)
        ]
        return {"kind": "combinations", "total": len(rows), "items": items, "default_fires": default,
                "unanswered": sum(1 for r in rows if not r)}

    def check(self, p):
        issues: list[Issue] = []
        first_seen: dict[frozenset[str], int] = {}
        for i, combo in enumerate(p.combinations):
            key = frozenset(combo.options)
            if key in first_seen:
                earlier = p.combinations[first_seen[key]]
                if parse_number(earlier.score) != parse_number(combo.score):
                    issues.append(_issue("conflicting_combinations", f"Combination repeats entry {first_seen[key] + 1} with a different score.", f"params.combinations[{i}]"))
                else:
                    issues.append(_issue("duplicate_combination", f"Combination repeats entry {first_seen[key] + 1}.", f"params.combinations[{i}]", "warning"))
            else:
                first_seen[key] = i
        top = max([parse_number(c.score) for c in p.combinations] + [parse_number(p.default), parse_number(p.unanswered)])
        return issues + self._negative_max(top, "params")

    def check_question(self, ctx, p):
        ids = option_ids(ctx.definition)
        return [
            _issue("unknown_option_ref", f'Unknown option "{o}" in combination.', f"params.combinations[{i}].options[{j}]")
            for i, combo in enumerate(p.combinations)
            for j, o in enumerate(combo.options)
            if o not in ids
        ]


class MsqRulesStrategy(MsqStrategy):
    key = "msq_rules"
    label = "MSQ - custom rules"
    description = (
        "An ordered list of declarative rules (conditions on counts and selected options). "
        "The first matching rule decides the score; otherwise the default applies. The result is clamped."
    )
    Params = RuleSet
    handles_unanswered = False
    defaults = {
        "rules": [
            {"label": "Blank", "when": {"type": "unanswered"}, "then": {"type": "score", "value": "0"}},
            {"label": "Exact", "when": {"type": "exact_match"}, "then": {"type": "score", "value": "4"}},
            {"label": "Any wrong option", "when": {"type": "compare", "var": "incorrect_selected", "op": ">", "value": "0"},
             "then": {"type": "score", "value": "-2"}},
            {"label": "Partial", "when": {"type": "compare", "var": "correct_selected", "op": ">=", "value": "1"},
             "then": {"type": "expression", "expr": {"op": "mul", "args": [{"var": "correct_selected"}, {"const": "1"}]}}},
        ],
        "default": {"type": "score", "value": "0"},
        "min_score": "-2", "max_score": "4",
    }  # fmt: skip

    def grade_answered(self, facts, p):  # pragma: no cover - grade() is overridden
        raise NotImplementedError

    def grade(self, facts, p):
        result = evaluate_rules(p, facts)
        if result.rule_index is None:
            why = "No rule matched, so the default score applied"
        else:
            why = f'Rule "{result.label}" applied'
        clamp_note = " (limited to the allowed range)" if result.raw != result.score else ""
        return Outcome(
            result.score,
            f"{why}: {signed(result.score)}{clamp_note}.",
            result.raw,
            {"matched_rule": result.rule_index, "matched_rule_label": result.label},
        )

    def summary(self, qtype, p):
        return f"Marks depend on the options selected; max {fmt(parse_number(p.max_score))}, min {fmt(parse_number(p.min_score))}"

    def explain(self, qtype, p):
        lines = ["Rules are checked from top to bottom; the first rule whose condition is true decides the score."]
        for i, rule in enumerate(p.rules):
            name = f' "{rule.label}"' if rule.label else ""
            lines.append(f"{i + 1}.{name} If {describe_condition(rule.when)}, then {describe_action(rule.then)}.")
        lines.append(f"If no rule matches, {describe_action(p.default)}.")
        lines.append(f"The result is limited to between {fmt(parse_number(p.min_score))} and {fmt(parse_number(p.max_score))}.")
        return "\n".join(lines)

    def stats(self, ctx, p):
        rows = _selection_rows(self, ctx)
        if rows is None:
            return None
        n = len(p.rules)
        matches, fires = [0] * n, [0] * n
        shadow: list[set[int]] = [set() for _ in range(n)]
        default = 0
        blank_default = False
        for sel in rows:
            facts = msq_facts(ctx.definition, ctx.answer_key, sel)
            hits = [i for i, r in enumerate(p.rules) if eval_condition(r.when, facts)]
            for i in hits:
                matches[i] += 1
            if hits:
                fires[hits[0]] += 1
                for i in hits[1:]:
                    shadow[i].add(hits[0])
            else:
                default += 1
                blank_default = blank_default or not sel
        items = [
            {"index": i, "label": r.label or f"Rule {i + 1}", "matches": matches[i], "fires": fires[i], "shadowed_by": sorted(shadow[i])}
            for i, r in enumerate(p.rules)
        ]
        return {"kind": "rules", "total": len(rows), "items": items, "default_fires": default,
                "unanswered": sum(1 for r in rows if not r), "blank_uses_default": blank_default}

    def check(self, p):
        issues: list[Issue] = []
        lo, hi = parse_number(p.min_score), parse_number(p.max_score)
        if lo > hi:
            issues.append(_issue("min_exceeds_max", "min_score cannot exceed max_score.", "params.min_score"))
        issues += self._negative_max(hi, "params.max_score")
        always: int | None = None
        for i, rule in enumerate(p.rules):
            if always is not None:
                issues.append(_issue("unreachable_rule", f"Rule {i + 1} can never apply because rule {always + 1} always matches.", f"params.rules[{i}]", "warning"))
            elif static_truth(rule.when) is True:
                always = i
            elif static_truth(rule.when) is False:
                issues.append(_issue("never_matches", f"Rule {i + 1} can never match.", f"params.rules[{i}].when", "warning"))
        if always is not None:
            issues.append(_issue("unreachable_default", f"The default is never used because rule {always + 1} always matches.", "params.default", "warning"))
        return issues

    def check_question(self, ctx, p):
        ids = option_ids(ctx.definition)
        issues: list[Issue] = []
        for i, rule in enumerate(p.rules):
            for opt, path in option_refs(rule.when, f"params.rules[{i}].when"):
                if opt not in ids:
                    issues.append(_issue("unknown_option_ref", f'Unknown option "{opt}".', path))
        if issues:
            return issues
        # Semantic reachability: which rule decides each possible selection?
        stats = self.stats(ctx, p)
        if stats is not None:
            for item in stats["items"]:
                i = item["index"]
                if item["fires"] > 0:
                    continue
                if item["matches"] == 0:
                    msg = f"Rule {i + 1} never matches any possible selection for this question."
                else:
                    covered = ", ".join(str(j + 1) for j in item["shadowed_by"])
                    what = (
                        "the only selection it matches is"
                        if item["matches"] == 1
                        else f"all {item['matches']} selections it matches are"
                    )
                    msg = f"Rule {i + 1} can never fire: {what} already decided by earlier rule {covered}."
                issues.append(_issue("rule_never_applies", msg, f"params.rules[{i}]", "warning"))
            if stats["blank_uses_default"]:
                blank = evaluate_rules(p, msq_facts(ctx.definition, ctx.answer_key, ()))
                if blank.score != 0:
                    issues.append(_issue(
                        "blank_uses_default",
                        f"A blank answer is not caught by any rule, so it scores the default ({signed(blank.score)}). "
                        "Add a rule for 'nothing selected' if blanks should be treated separately.",
                        "params.default", "warning",
                    ))
        return issues + super().check_question(ctx, p)



# ---------------------------------------------------------------------------
# msq_threshold
# ---------------------------------------------------------------------------


class Tier(StrictModel):
    min_correct: int = Field(ge=1, le=10, strict=True)
    score: Num


class MsqThresholdParams(StrictModel):
    tiers: list[Tier] = Field(min_length=1, max_length=10)
    default: Num = "0"
    any_wrong: Num | None = None
    unanswered: Num = "0"


class MsqThresholdStrategy(MsqStrategy):
    key = "msq_threshold"
    label = "MSQ - score tiers by correct options"
    description = (
        "Score tiers by how many correct options were chosen (for example 3 or more = 4 marks, 2 = 2 marks, 1 = 1 mark). "
        "The highest tier reached applies. Optionally, choosing any incorrect option overrides every tier with a fixed penalty."
    )
    Params = MsqThresholdParams
    defaults = {
        "tiers": [{"min_correct": 2, "score": "4"}, {"min_correct": 1, "score": "1"}],
        "default": "0", "any_wrong": "-1", "unanswered": "0",
    }  # fmt: skip

    @staticmethod
    def tier_for(p: Any, correct_selected: int) -> int | None:
        """Index of the tier with the highest ``min_correct`` that is reached."""
        best: int | None = None
        for i, t in enumerate(p.tiers):
            if t.min_correct <= correct_selected and (best is None or t.min_correct > p.tiers[best].min_correct):
                best = i
        return best

    def grade_answered(self, facts, p):
        if p.any_wrong is not None and facts["incorrect_selected"] > 0:
            score = parse_number(p.any_wrong)
            return Outcome(score, _msq_sentence(facts, score))
        best = self.tier_for(p, facts["correct_selected"])
        score = parse_number(p.default) if best is None else parse_number(p.tiers[best].score)
        return Outcome(score, _msq_sentence(facts, score))

    def summary(self, qtype, p):
        scores = [parse_number(t.score) for t in p.tiers] + [parse_number(p.default)]
        text = f"Marks rise with the number of correct options chosen; max {fmt(max(scores))}"
        if p.any_wrong is not None:
            text += f"; {signed(parse_number(p.any_wrong))} if any incorrect option is chosen"
        return text + f"; {signed(parse_number(p.unanswered))} unanswered"

    def explain(self, qtype, p):
        lines = []
        if p.any_wrong is not None:
            lines.append(f"If any incorrect option is selected the score is {signed(parse_number(p.any_wrong))}, whatever else was chosen.")
        lines.append("Otherwise the highest tier reached applies:")
        for t in sorted(p.tiers, key=lambda t: -t.min_correct):
            lines.append(f"  - at least {_plural(t.min_correct, 'correct option')} selected: {signed(parse_number(t.score))}")
        lines.append(f"  - fewer than the lowest tier: {signed(parse_number(p.default))}")
        lines.append(f"Blank scores {signed(parse_number(p.unanswered))}.")
        return "\n".join(lines)

    def stats(self, ctx, p):
        rows = _selection_rows(self, ctx)
        if rows is None:
            return None
        n = len(p.tiers)
        matches, fires = [0] * n, [0] * n
        shadow: list[set[int]] = [set() for _ in range(n)]
        default = wrong = 0
        for sel in rows:
            if not sel:
                continue
            facts = msq_facts(ctx.definition, ctx.answer_key, sel)
            reached = [i for i, t in enumerate(p.tiers) if t.min_correct <= facts["correct_selected"]]
            for i in reached:
                matches[i] += 1
            if p.any_wrong is not None and facts["incorrect_selected"] > 0:
                wrong += 1
                for i in reached:
                    shadow[i].add(-1)
                continue
            best = self.tier_for(p, facts["correct_selected"])
            if best is None:
                default += 1
            else:
                fires[best] += 1
                for i in reached:
                    if i != best:
                        shadow[i].add(best)
        items = [
            {"index": i, "label": f"At least {t.min_correct} correct", "matches": matches[i], "fires": fires[i],
             "shadowed_by": sorted(j for j in shadow[i] if j >= 0), "overridden_by_penalty": -1 in shadow[i]}
            for i, t in enumerate(p.tiers)
        ]
        return {"kind": "tiers", "total": len(rows), "items": items, "default_fires": default,
                "penalty_fires": wrong, "unanswered": sum(1 for r in rows if not r)}

    def check(self, p):
        issues: list[Issue] = []
        seen: dict[int, int] = {}
        for i, t in enumerate(p.tiers):
            if t.min_correct in seen:
                issues.append(_issue("duplicate_tier", f"Tier {i + 1} repeats the threshold of tier {seen[t.min_correct] + 1}.", f"params.tiers[{i}].min_correct"))
            else:
                seen[t.min_correct] = i
        ordered = sorted(p.tiers, key=lambda t: t.min_correct)
        for lower, upper in zip(ordered, ordered[1:]):
            if parse_number(upper.score) < parse_number(lower.score):
                issues.append(_issue("tier_not_monotonic",
                                     f"Reaching {upper.min_correct} correct options scores less than reaching only {lower.min_correct}.",
                                     "params.tiers", "warning"))
                break
        top = max([parse_number(t.score) for t in p.tiers] + [parse_number(p.default), parse_number(p.unanswered)])
        return issues + self._negative_max(top, "params.tiers")

    def check_question(self, ctx, p):
        total = len(ctx.answer_key.get("correct", []))
        issues = [
            _issue("tier_unreachable", f"Tier {i + 1} needs {t.min_correct} correct options but the question only has {total}.", f"params.tiers[{i}].min_correct", "warning")
            for i, t in enumerate(p.tiers)
            if t.min_correct > total
        ]
        return issues


# ---------------------------------------------------------------------------
# msq_groups
# ---------------------------------------------------------------------------


class Group(StrictModel):
    name: str = Field(min_length=1, max_length=80)
    options: list[str] = Field(min_length=1, max_length=10)
    mode: Literal["all_or_nothing", "per_correct"] = "all_or_nothing"
    score: Num = "0"  # all_or_nothing: awarded when this group's selection is exactly right
    otherwise: Num = "0"  # all_or_nothing: scored when it is not
    per_correct: Num = "0"  # per_correct: per correct option of this group selected
    per_incorrect: Num = "0"  # per_correct: magnitude subtracted per wrong option of this group

    @field_validator("options")
    @classmethod
    def _unique(cls, v: list[str]) -> list[str]:
        if len(set(v)) != len(v):
            raise ValueError("Option ids must be unique.")
        return v


class MsqGroupsParams(_ClampedParams):
    groups: list[Group] = Field(min_length=1, max_length=10)
    unanswered: Num = "0"


def _group_score(g: Group, selected: set[str], correct: set[str]) -> Fraction:
    members = set(g.options)
    chosen, wanted = selected & members, correct & members
    if g.mode == "all_or_nothing":
        return parse_number(g.score) if chosen == wanted else parse_number(g.otherwise)
    return parse_number(g.per_correct) * len(chosen & wanted) - parse_number(g.per_incorrect) * len(chosen - wanted)


class MsqGroupsStrategy(MsqStrategy):
    key = "msq_groups"
    label = "MSQ - option groups"
    description = (
        "Options are split into named groups (for example 'Statements about X' and 'Statements about Y'). "
        "Each group is scored on its own - all-or-nothing, or per correct option - and the group scores are added, optionally clamped."
    )
    Params = MsqGroupsParams
    defaults = {
        "groups": [
            {"name": "Group 1", "options": ["a", "b"], "mode": "all_or_nothing", "score": "2", "otherwise": "0"},
            {"name": "Group 2", "options": ["c", "d"], "mode": "per_correct", "per_correct": "1", "per_incorrect": "1"},
        ],
        "min_score": "0", "max_score": "4", "unanswered": "0",
    }  # fmt: skip

    def grade_answered(self, facts, p):
        chosen, correct = set(facts["selected"]), set(facts["correct_ids"])
        parts = [(g, _group_score(g, chosen, correct)) for g in p.groups]
        raw = sum((v for _, v in parts), ZERO)
        score = _clamp(raw, *p.limits())
        detail = "; ".join(f"{g.name} {signed(v)}" for g, v in parts)
        return Outcome(score, f"Scored by group - {detail}: {signed(score)}{_tag(score, facts['exact'])}.", raw)

    def summary(self, qtype, p):
        lo, hi = p.limits()
        return "Marks are added up from separate parts of the question" + _limit_text(lo, hi)

    def explain(self, qtype, p):
        lines = ["The options are scored in groups and the group scores are added."]
        for g in p.groups:
            opts = ", ".join(g.options)
            if g.mode == "all_or_nothing":
                lines.append(
                    f'  - "{g.name}" ({opts}): {signed(parse_number(g.score))} if exactly the correct options of this group are selected, '
                    f"otherwise {signed(parse_number(g.otherwise))}."
                )
            else:
                lines.append(
                    f'  - "{g.name}" ({opts}): {signed(parse_number(g.per_correct))} per correct option selected in this group, '
                    f"{signed(-parse_number(g.per_incorrect))} per incorrect option selected in it."
                )
        lo, hi = p.limits()
        if lo is not None or hi is not None:
            lines.append("The total is limited to " + " and ".join(
                x for x in (f"at least {fmt(lo)}" if lo is not None else "", f"at most {fmt(hi)}" if hi is not None else "") if x
            ) + ".")
        lines.append(f"Blank scores {signed(parse_number(p.unanswered))}.")
        return "\n".join(lines)

    def check(self, p):
        issues = _limit_issues(p)
        names: dict[str, int] = {}
        owner: dict[str, int] = {}
        for i, g in enumerate(p.groups):
            key = g.name.strip().casefold()
            if key in names:
                issues.append(_issue("duplicate_group_name", f'Group {i + 1} reuses the name of group {names[key] + 1}.', f"params.groups[{i}].name"))
            names.setdefault(key, i)
            for j, o in enumerate(g.options):
                if o in owner and owner[o] != i:
                    issues.append(_issue("overlapping_groups", f'Option "{o}" is in group {owner[o] + 1} and group {i + 1}; groups must not overlap.', f"params.groups[{i}].options[{j}]"))
                owner.setdefault(o, i)
            issues += self._magnitude(g.per_incorrect, f"params.groups[{i}].per_incorrect")
        return issues

    def check_question(self, ctx, p):
        ids = option_ids(ctx.definition)
        issues = [
            _issue("unknown_option_ref", f'Unknown option "{o}" in group "{g.name}".', f"params.groups[{i}].options[{j}]")
            for i, g in enumerate(p.groups)
            for j, o in enumerate(g.options)
            if o not in ids
        ]
        grouped = {o for g in p.groups for o in g.options}
        loose = [o for o in ids if o not in grouped]
        if loose:
            issues.append(_issue("ungrouped_option", f"Option(s) {', '.join(loose)} are in no group and never affect the score.", "params.groups", "warning"))
        return issues + super().check_question(ctx, p)


# ---------------------------------------------------------------------------
# component (matching / ordering / multi_numerical)
# ---------------------------------------------------------------------------

_NOUN = {"matching": "pair", "ordering": "position", "multi_numerical": "field"}


class ComponentParams(StrictModel):
    mode: Literal["all_or_nothing", "per_component"]
    full: Num = "0"
    per_component: Num = "0"
    per_wrong: Num = "0"
    incorrect: Num = "0"
    unanswered: Num = "0"


class ComponentStrategy(Strategy):
    key = "component"
    label = "Component marking"
    description = (
        "For matching, ordering and multi-field answers. All-or-nothing gives 'full' only when every part is "
        "correct (else 'incorrect'); per-component gives marks per correct part and subtracts 'per_wrong' per wrong part."
    )
    types = ("matching", "ordering", "multi_numerical")
    Params = ComponentParams
    defaults = {"mode": "per_component", "full": "0", "per_component": "1", "per_wrong": "0", "incorrect": "0", "unanswered": "0"}

    def grade_answered(self, facts, p):
        total, right, tried = facts["components_total"], facts["components_correct"], facts["components_attempted"]
        noun = _NOUN.get(facts.get("qtype", ""), "part")
        if p.mode == "all_or_nothing":
            score = parse_number(p.full) if facts["all_correct"] else parse_number(p.incorrect)
        else:
            score = parse_number(p.per_component) * right - parse_number(p.per_wrong) * (tried - right)
        text = f"{right} of {_plural(total, noun)} correct: {signed(score)}{_tag(score, facts['all_correct'])}."
        return Outcome(score, text)

    def bounds(self, ctx, p):
        n = component_count(ctx.qtype, ctx.definition)
        unanswered = parse_number(p.unanswered)
        if p.mode == "all_or_nothing":
            scores = [parse_number(p.full), parse_number(p.incorrect), unanswered]
            return min(scores), max(scores)
        per, wrong = parse_number(p.per_component), parse_number(p.per_wrong)
        # Linear in (correct, wrong): extremes sit at the corners of the reachable region.
        # An ordering answer is always complete (every item placed), so wrong = n - correct there.
        if ctx.qtype == "ordering":
            scores = [per * c - wrong * (n - c) for c in (0, n)]
        else:
            scores = [per, -wrong, per * n, -wrong * n]
        scores.append(unanswered)
        return min(scores), max(scores)

    def summary(self, qtype, p):
        noun = _NOUN.get(qtype, "part")
        u = signed(parse_number(p.unanswered))
        if p.mode == "all_or_nothing":
            return f"{signed(parse_number(p.full))} if every {noun} is correct, {signed(parse_number(p.incorrect))} otherwise, {u} unanswered"
        text = f"{signed(parse_number(p.per_component))} per correct {noun}"
        if parse_number(p.per_wrong) > 0:
            text += f", {signed(-parse_number(p.per_wrong))} per wrong {noun}"
        return f"{text}, {u} unanswered"

    def explain(self, qtype, p):
        noun = _NOUN.get(qtype, "part")
        u = signed(parse_number(p.unanswered))
        if p.mode == "all_or_nothing":
            return (
                f"If every {noun} is correct the score is {signed(parse_number(p.full))}; otherwise {signed(parse_number(p.incorrect))}. "
                f"Blank scores {u}."
            )
        text = f"Each correct {noun} adds {signed(parse_number(p.per_component))}."
        if parse_number(p.per_wrong) > 0:
            text += f" Each {noun} that was answered but is wrong subtracts {fmt(parse_number(p.per_wrong))}."
        return text + f" Blank scores {u}."

    def check(self, p):
        issues = self._magnitude(p.per_wrong, "params.per_wrong")
        if p.mode == "all_or_nothing":
            issues += self._negative_max(parse_number(p.full), "params.full")
        else:
            if parse_number(p.per_component) <= 0:
                issues.append(_issue("no_positive_marks", "per_component should be greater than 0.", "params.per_component", "warning"))
        return issues


# ---------------------------------------------------------------------------
# Registry and module-level API
# ---------------------------------------------------------------------------

REGISTRY: dict[str, Strategy] = {
    s.key: s
    for s in (
        FixedStrategy(),
        FractionalNegativeStrategy(),
        MsqExactStrategy(),
        MsqSubsetPartialStrategy(),
        MsqProportionalStrategy(),
        MsqWeightedStrategy(),
        MsqCorrectMinusIncorrectStrategy(),
        MsqCombinationStrategy(),
        MsqRulesStrategy(),
        MsqThresholdStrategy(),
        MsqGroupsStrategy(),
        ComponentStrategy(),
    )
}


def get_strategy(key: str) -> Strategy:
    try:
        return REGISTRY[key]
    except KeyError:
        raise GradingConfigError(f'Unknown grading strategy "{key}".') from None


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, default=str)


def parse_params(strategy: str, params: dict) -> Any:
    """Validated params model (cached; raises ``GradingConfigError``)."""
    return _parse_cached(strategy, _canonical(params or {}))


@lru_cache(maxsize=512)
def _parse_cached(strategy: str, params_json: str) -> Any:
    strat = get_strategy(strategy)
    try:
        return strat.Params.model_validate(json.loads(params_json))
    except ValidationError as exc:
        first = issues_from_pydantic(exc, "params")[0]
        raise GradingConfigError(f"Invalid {strategy} params at {first.path}: {first.message}") from exc


def params_issues(strategy: str, params: Any) -> tuple[list[Issue], Any]:
    """Schema issues for params (paths prefixed ``params``) and the parsed model."""
    strat = get_strategy(strategy)
    if not isinstance(params, dict):
        return [_issue("invalid_params", "params must be an object.", "params")], None
    try:
        return [], strat.Params.model_validate(params)
    except ValidationError as exc:
        return issues_from_pydantic(exc, "params"), None


def _context(qtype: str, definition: dict, answer_key: dict, strategy: str) -> tuple[Strategy, QuestionContext]:
    strat = get_strategy(strategy)
    if qtype not in strat.types:
        raise GradingConfigError(f'Strategy "{strategy}" does not apply to {qtype} questions.')
    return strat, QuestionContext(qtype, definition or {}, answer_key or {})


@lru_cache(maxsize=1024)
def _bounds_cached(qtype: str, strategy: str, blob: str) -> tuple[Fraction, Fraction]:
    definition, answer_key, params = json.loads(blob)
    strat, ctx = _context(qtype, definition, answer_key, strategy)
    return strat.bounds(ctx, parse_params(strategy, params))


def score_bounds(qtype: str, definition: dict, answer_key: dict, strategy: str, params: dict) -> tuple[Fraction, Fraction]:
    return _bounds_cached(qtype, strategy, _canonical([definition, answer_key, params]))


def marking_summary(qtype: str, strategy: str, params: dict) -> str:
    strat = get_strategy(strategy)
    return strat.summary(qtype, parse_params(strategy, params))


def admin_explanation(qtype: str, strategy: str, params: dict) -> str:
    strat = get_strategy(strategy)
    return strat.explain(qtype, parse_params(strategy, params))


def rule_stats(qtype: str, definition: dict, answer_key: dict, strategy: str, params: dict) -> dict | None:
    """Precedence statistics ("fires for N of M selections") for rule-like MSQ
    strategies, or None when the strategy has none / the question is too large to enumerate."""
    strat, ctx = _context(qtype, definition, answer_key, strategy)
    return strat.stats(ctx, parse_params(strategy, params))


def _jsonable(value: Any) -> Any:
    if isinstance(value, Fraction):
        return fraction_to_str(value)
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_jsonable(v) for v in value]
    return value


def classify(facts: dict, score: Fraction) -> Classification:
    if facts["unanswered"]:
        return "unanswered"
    if facts["correct"]:
        return "correct"
    if facts.get("partial") or score > 0:
        return "partial"
    return "incorrect"


def grade_facts(strategy: str, qtype: str, facts: dict, params: dict) -> tuple[Outcome, Classification]:
    """Score already-computed facts (used by grade() and truth tables)."""
    strat = get_strategy(strategy)
    outcome = strat.grade({**facts, "qtype": qtype}, parse_params(strategy, params))
    return outcome, classify(facts, outcome.score)


def grade(qtype: str, definition: dict, answer_key: dict, strategy: str, params: dict, payload: Any) -> GradeResult:
    _context(qtype, definition, answer_key, strategy)  # type compatibility
    invalid: str | None = None
    try:
        response = normalize_response(qtype, definition, payload)
    except ResponseInvalid as exc:
        # A stored payload that no longer fits must not abort a whole submission:
        # it is graded as unanswered and the reason is kept in the details.
        response, invalid = None, exc.message
    facts = evaluate_facts(qtype, definition, answer_key, response)
    outcome, classification = grade_facts(strategy, qtype, facts, params)
    _, maximum = score_bounds(qtype, definition, answer_key, strategy, params)
    public_facts = {k: v for k, v in facts.items() if k != "correct_ids"}  # keep the key out of stored details
    details = {"facts": _jsonable(public_facts), **outcome.extra}
    if invalid:
        details["invalid_response"] = invalid
    return GradeResult(outcome.score, maximum, classification, outcome.explanation, details)


def strategy_catalogue() -> list[dict]:
    return [
        {
            "key": s.key,
            "label": s.label,
            "description": s.description,
            "types": list(s.types),
            "params_schema": s.Params.model_json_schema(),
            "defaults": s.defaults,
        }
        for s in REGISTRY.values()
    ]
