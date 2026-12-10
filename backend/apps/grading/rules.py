"""
Declarative rule engine for ``msq_rules``.

Authors describe scoring as *data*: an ordered list of rules (condition ->
action) plus a default. This module validates that data with pydantic and
interprets it with a small, total, side-effect-free evaluator. Nothing is
ever passed to ``eval``/``exec`` and no user-supplied text is executed.

Determinism notes
-----------------
* All arithmetic uses ``Fraction``.
* ``div`` by zero evaluates to ``0`` (documented behaviour, never an error).
* Expression depth is limited to 6 and operations take at most 8 arguments, so
  evaluation cost is bounded.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Annotated, Any, Literal, Union

from pydantic import Discriminator, Field, Tag, field_validator, model_validator

from .numbers import parse_number
from .schema import Num, StrictModel

MAX_EXPR_DEPTH = 6
MAX_EXPR_ARGS = 8
MAX_CONDITION_DEPTH = 6
MAX_RULES = 50
_RAW_DEPTH_LIMIT = 40  # cheap guard before pydantic recurses over hostile input

VarName = Literal[
    "correct_selected", "incorrect_selected", "total_selected", "total_correct",
    "total_incorrect", "total_options", "missed_correct",
]  # fmt: skip
CompareOp = Literal["==", "!=", "<", "<=", ">", ">="]


# --- expressions ------------------------------------------------------------


class ConstExpr(StrictModel):
    const: Num


class VarExpr(StrictModel):
    var: VarName


class OpExpr(StrictModel):
    op: Literal["add", "sub", "mul", "div", "min", "max"]
    args: list["Expr"] = Field(min_length=1, max_length=MAX_EXPR_ARGS)

    @model_validator(mode="after")
    def _arity(self) -> "OpExpr":
        if self.op in ("sub", "div") and len(self.args) < 2:
            raise ValueError(f'"{self.op}" needs at least two arguments.')
        return self


def _expr_tag(value: Any) -> str:
    if isinstance(value, dict):
        if "const" in value:
            return "expr_const"
        if "op" in value:
            return "expr_op"
        return "expr_var"
    return {ConstExpr: "expr_const", OpExpr: "expr_op"}.get(type(value), "expr_var")


Expr = Annotated[
    Union[
        Annotated[ConstExpr, Tag("expr_const")],
        Annotated[VarExpr, Tag("expr_var")],
        Annotated[OpExpr, Tag("expr_op")],
    ],
    Discriminator(_expr_tag),
]


def expr_depth(expr: Any) -> int:
    if isinstance(expr, OpExpr):
        return 1 + max(expr_depth(a) for a in expr.args)
    return 1


# --- conditions -------------------------------------------------------------


class UnansweredCond(StrictModel):
    type: Literal["unanswered"]


class ExactMatchCond(StrictModel):
    type: Literal["exact_match"]


class VarRef(StrictModel):
    var: VarName


def _value_tag(value: Any) -> str:
    return "value_var" if isinstance(value, (dict, VarRef)) else "value_num"


class CompareCond(StrictModel):
    type: Literal["compare"]
    var: VarName
    op: CompareOp
    value: Annotated[
        Union[Annotated[Num, Tag("value_num")], Annotated[VarRef, Tag("value_var")]],
        Discriminator(_value_tag),
    ]


class _SelectionCond(StrictModel):
    options: list[str] = Field(min_length=1, max_length=10)

    @field_validator("options")
    @classmethod
    def _unique(cls, v: list[str]) -> list[str]:
        if len(set(v)) != len(v):
            raise ValueError("Option ids must be unique.")
        return v


class SelectionEqualsCond(_SelectionCond):
    type: Literal["selection_equals"]


class SelectionIncludesCond(_SelectionCond):
    type: Literal["selection_includes"]


class SelectionExcludesCond(_SelectionCond):
    type: Literal["selection_excludes"]


class AndCond(StrictModel):
    type: Literal["and"]
    conditions: list["Condition"] = Field(min_length=1, max_length=8)


class OrCond(StrictModel):
    type: Literal["or"]
    conditions: list["Condition"] = Field(min_length=1, max_length=8)


class NotCond(StrictModel):
    type: Literal["not"]
    condition: "Condition"


Condition = Annotated[
    Union[
        UnansweredCond, ExactMatchCond, CompareCond, SelectionEqualsCond, SelectionIncludesCond,
        SelectionExcludesCond, AndCond, OrCond, NotCond,
    ],
    Field(discriminator="type"),
]  # fmt: skip


def condition_depth(cond: Any) -> int:
    if isinstance(cond, (AndCond, OrCond)):
        return 1 + max(condition_depth(c) for c in cond.conditions)
    if isinstance(cond, NotCond):
        return 1 + condition_depth(cond.condition)
    return 1


# --- actions and rule set ---------------------------------------------------


class ScoreAction(StrictModel):
    type: Literal["score"]
    value: Num


class ExpressionAction(StrictModel):
    type: Literal["expression"]
    expr: Expr

    @field_validator("expr")
    @classmethod
    def _depth(cls, v: Any) -> Any:
        if expr_depth(v) > MAX_EXPR_DEPTH:
            raise ValueError(f"Expressions may be nested at most {MAX_EXPR_DEPTH} levels deep.")
        return v


Action = Annotated[Union[ScoreAction, ExpressionAction], Field(discriminator="type")]


class Rule(StrictModel):
    label: str = Field(default="", max_length=120)
    when: Condition
    then: Action

    @field_validator("when")
    @classmethod
    def _depth(cls, v: Any) -> Any:
        if condition_depth(v) > MAX_CONDITION_DEPTH:
            raise ValueError(f"Conditions may be nested at most {MAX_CONDITION_DEPTH} levels deep.")
        return v


def _raw_depth(obj: Any) -> int:
    """Nesting depth of raw JSON, computed iteratively (hostile input safe)."""
    deepest = 0
    stack: list[tuple[Any, int]] = [(obj, 1)]
    while stack:
        node, depth = stack.pop()
        deepest = max(deepest, depth)
        if depth > _RAW_DEPTH_LIMIT:
            return depth
        children = node.values() if isinstance(node, dict) else node if isinstance(node, list) else ()
        stack.extend((c, depth + 1) for c in children)
    return deepest


class RuleSet(StrictModel):
    """Parameters of the ``msq_rules`` strategy."""

    rules: list[Rule] = Field(max_length=MAX_RULES)
    default: Action
    min_score: Num
    max_score: Num

    @model_validator(mode="before")
    @classmethod
    def _not_absurdly_deep(cls, data: Any) -> Any:
        if _raw_depth(data) > _RAW_DEPTH_LIMIT:
            raise ValueError("The rule document is nested too deeply.")
        return data


for _model in (OpExpr, AndCond, OrCond, NotCond, CompareCond, ExpressionAction, Rule, RuleSet):
    _model.model_rebuild()


# --- evaluation -------------------------------------------------------------


def eval_expr(expr: Any, facts: dict) -> Fraction:
    if isinstance(expr, ConstExpr):
        return parse_number(expr.const)
    if isinstance(expr, VarExpr):
        return Fraction(facts[expr.var])
    values = [eval_expr(a, facts) for a in expr.args]
    op = expr.op
    if op == "add":
        return sum(values, Fraction(0))
    if op == "mul":
        result = Fraction(1)
        for v in values:
            result *= v
        return result
    if op == "min":
        return min(values)
    if op == "max":
        return max(values)
    if op == "sub":
        return values[0] - sum(values[1:], Fraction(0))
    result = values[0]  # div: left to right; any zero divisor makes the whole result 0
    for divisor in values[1:]:
        if divisor == 0:
            return Fraction(0)
        result /= divisor
    return result


_OPS = {
    "==": lambda a, b: a == b, "!=": lambda a, b: a != b, "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, ">=": lambda a, b: a >= b,
}  # fmt: skip


def eval_condition(cond: Any, facts: dict) -> bool:
    if isinstance(cond, UnansweredCond):
        return bool(facts["unanswered"])
    if isinstance(cond, ExactMatchCond):
        return bool(facts["exact"])
    if isinstance(cond, CompareCond):
        left = Fraction(facts[cond.var])
        right = Fraction(facts[cond.value.var]) if isinstance(cond.value, VarRef) else parse_number(cond.value)
        return _OPS[cond.op](left, right)
    selected = set(facts["selected"])
    if isinstance(cond, SelectionEqualsCond):
        return selected == set(cond.options)
    if isinstance(cond, SelectionIncludesCond):
        return set(cond.options) <= selected
    if isinstance(cond, SelectionExcludesCond):
        return not (set(cond.options) & selected)
    if isinstance(cond, AndCond):
        return all(eval_condition(c, facts) for c in cond.conditions)
    if isinstance(cond, OrCond):
        return any(eval_condition(c, facts) for c in cond.conditions)
    return not eval_condition(cond.condition, facts)


def eval_action(action: Any, facts: dict) -> Fraction:
    if isinstance(action, ScoreAction):
        return parse_number(action.value)
    return eval_expr(action.expr, facts)


@dataclass(frozen=True)
class RuleOutcome:
    score: Fraction  # after clamping
    raw: Fraction  # before clamping
    rule_index: int | None  # None => default applied
    label: str


def evaluate_rules(ruleset: RuleSet, facts: dict) -> RuleOutcome:
    """First matching rule wins; otherwise the default; then clamp."""
    index: int | None = None
    label = "default"
    action = ruleset.default
    for i, rule in enumerate(ruleset.rules):
        if eval_condition(rule.when, facts):
            index, label, action = i, rule.label or f"rule {i + 1}", rule.then
            break
    raw = eval_action(action, facts)
    lo, hi = parse_number(ruleset.min_score), parse_number(ruleset.max_score)
    return RuleOutcome(min(max(raw, lo), hi), raw, index, label)


# --- static analysis --------------------------------------------------------


def static_truth(cond: Any) -> bool | None:
    """True/False when a condition is constant for *every* possible response,
    otherwise None. Only comparisons of a count against a constant are
    decided (counts are never negative); this is deliberately conservative."""
    if isinstance(cond, CompareCond) and not isinstance(cond.value, VarRef):
        c = parse_number(cond.value)
        zero = Fraction(0)
        if cond.op == ">=" and c <= zero:
            return True
        if cond.op == "<" and c <= zero:
            return False
        if cond.op == ">" and c < zero:
            return True
        if cond.op == "<=" and c < zero:
            return False
        if cond.op == "==" and c < zero:
            return False
        if cond.op == "!=" and c < zero:
            return True
        return None
    if isinstance(cond, AndCond):
        parts = [static_truth(c) for c in cond.conditions]
        return False if False in parts else True if all(p is True for p in parts) else None
    if isinstance(cond, OrCond):
        parts = [static_truth(c) for c in cond.conditions]
        return True if True in parts else False if all(p is False for p in parts) else None
    if isinstance(cond, NotCond):
        inner = static_truth(cond.condition)
        return None if inner is None else not inner
    return None


def option_refs(cond: Any, path: str) -> list[tuple[str, str]]:
    """(option id, JSON path) for every option id a condition names."""
    if isinstance(cond, (SelectionEqualsCond, SelectionIncludesCond, SelectionExcludesCond)):
        return [(o, f"{path}.options[{i}]") for i, o in enumerate(cond.options)]
    if isinstance(cond, (AndCond, OrCond)):
        return [r for i, c in enumerate(cond.conditions) for r in option_refs(c, f"{path}.conditions[{i}]")]
    if isinstance(cond, NotCond):
        return option_refs(cond.condition, f"{path}.condition")
    return []


# --- plain-language descriptions (admin only) --------------------------------

_VAR_WORDS = {
    "correct_selected": "the number of correct options selected",
    "incorrect_selected": "the number of incorrect options selected",
    "total_selected": "the number of options selected",
    "total_correct": "the number of correct options in the key",
    "total_incorrect": "the number of incorrect options in the key",
    "total_options": "the number of options",
    "missed_correct": "the number of correct options left unselected",
}
_OP_WORDS = {"==": "equals", "!=": "is not", "<": "is less than", "<=": "is at most", ">": "is more than", ">=": "is at least"}
_INFIX = {"add": " + ", "sub": " − ", "mul": " × ", "div": " ÷ "}


def _plain(value: str) -> str:
    return value.strip().replace("-", "−")


def describe_expr(expr: Any) -> str:
    if isinstance(expr, ConstExpr):
        return _plain(expr.const)
    if isinstance(expr, VarExpr):
        return _VAR_WORDS[expr.var].replace("the number of ", "#")
    parts = [describe_expr(a) for a in expr.args]
    if expr.op in ("min", "max"):
        return f"{expr.op}({', '.join(parts)})"
    return "(" + _INFIX[expr.op].join(parts) + ")"


def describe_condition(cond: Any) -> str:
    if isinstance(cond, UnansweredCond):
        return "nothing is selected"
    if isinstance(cond, ExactMatchCond):
        return "the selection is exactly the correct set (or an accepted alternative)"
    if isinstance(cond, CompareCond):
        right = _VAR_WORDS[cond.value.var] if isinstance(cond.value, VarRef) else _plain(cond.value)
        return f"{_VAR_WORDS[cond.var]} {_OP_WORDS[cond.op]} {right}"
    if isinstance(cond, SelectionEqualsCond):
        return f"exactly {', '.join(cond.options)} {'is' if len(cond.options) == 1 else 'are'} selected"
    if isinstance(cond, SelectionIncludesCond):
        return f"{', '.join(cond.options)} {'is' if len(cond.options) == 1 else 'are all'} selected"
    if isinstance(cond, SelectionExcludesCond):
        return f"none of {', '.join(cond.options)} is selected" if len(cond.options) > 1 else f"{cond.options[0]} is not selected"
    if isinstance(cond, AndCond):
        return " and ".join(f"({describe_condition(c)})" if isinstance(c, OrCond) else describe_condition(c) for c in cond.conditions)
    if isinstance(cond, OrCond):
        return " or ".join(describe_condition(c) for c in cond.conditions)
    return f"it is not true that {describe_condition(cond.condition)}"


def describe_action(action: Any) -> str:
    if isinstance(action, ScoreAction):
        return f"score {_plain(action.value)}"
    return f"score {describe_expr(action.expr)}"
