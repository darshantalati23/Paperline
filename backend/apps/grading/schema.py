"""
Shared pydantic helpers for grading JSON contracts.

* ``Num`` - a number carried as a JSON *string* ("4", "-1.5", "1/3"). Ints are
  accepted and converted; floats are rejected (see ``numbers.parse_number``).
* ``issues_from_pydantic`` - turn a pydantic ``ValidationError`` into
  ``api.Issue`` objects with JSON-ish paths such as ``params.rules[2].when``.
"""

from __future__ import annotations

from typing import Annotated, Any, Iterable

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, ValidationError

from .api import Issue
from .numbers import NumberFormatError, parse_number


class GradingConfigError(ValueError):
    """The strategy / params / question combination cannot be graded."""


def _coerce_number(value: Any) -> Any:
    if isinstance(value, int) and not isinstance(value, bool):
        return str(value)
    return value


def _check_number(value: str) -> str:
    try:
        parse_number(value)
    except NumberFormatError as exc:
        raise ValueError(str(exc)) from exc
    return value.strip()


Num = Annotated[str, BeforeValidator(_coerce_number), AfterValidator(_check_number)]


class StrictModel(BaseModel):
    """Base for every grading contract: unknown keys are errors, not ignored."""

    model_config = ConfigDict(extra="forbid")


# Discriminator tags that pydantic inserts into error locations; they are noise
# for an author reading "params.rules[1].when.compare.var".
_NOISE_SEGMENTS = {
    "unanswered", "exact_match", "compare", "selection_equals", "selection_includes",
    "selection_excludes", "and", "or", "not", "score", "expression",
    "expr_const", "expr_var", "expr_op", "value_num", "value_var",
    "exact", "range", "tolerance", "significant_figures", "decimal_places",
}  # fmt: skip


def format_path(prefix: str, loc: Iterable[Any]) -> str:
    path = prefix
    for seg in loc:
        if isinstance(seg, int):
            path += f"[{seg}]"
        elif seg in _NOISE_SEGMENTS:
            continue
        else:
            path += f".{seg}" if path else str(seg)
    return path


def issues_from_pydantic(
    exc: ValidationError, prefix: str, code: str = "invalid_params"
) -> list[Issue]:
    issues: list[Issue] = []
    for err in exc.errors():
        message = str(err.get("msg", "Invalid value")).removeprefix("Value error, ")
        if err.get("type") == "missing":
            message = "This field is required."
        issues.append(Issue("error", code, message, format_path(prefix, err.get("loc", ()))))
    return issues
