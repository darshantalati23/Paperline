"""
The eight question response types.

For each type this module knows how to

1. validate the author-facing ``definition`` and ``answer_key``,
2. validate and canonicalise a student ``payload`` (``normalize_response``),
3. compare a canonical response with the answer key and return **facts**
   (``evaluate_facts``) - plain data such as ``correct_selected`` or
   ``components_correct`` that grading strategies turn into marks.

Strategies never look at raw payloads, so adding a marking scheme never
requires touching response handling and vice versa.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal
from fractions import Fraction
from typing import Annotated, Any, Literal, Union

from pydantic import Field, ValidationError, model_validator

from .api import Issue, ResponseInvalid
from .numbers import parse_number
from .schema import Num, StrictModel, issues_from_pydantic

_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,40}$")
_NUMERIC_TEXT_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")
_MAX_NUMERIC_TEXT = 40
DEFAULT_TEXT_MAX_LENGTH = 500


# ---------------------------------------------------------------------------
# Numeric answer rules (shared by numerical and multi_numerical)
# ---------------------------------------------------------------------------


class ExactRule(StrictModel):
    type: Literal["exact"]
    value: Num


class RangeRule(StrictModel):
    type: Literal["range"]
    min: Num
    max: Num
    min_inclusive: bool = True
    max_inclusive: bool = True

    @model_validator(mode="after")
    def _ordered(self) -> "RangeRule":
        lo, hi = parse_number(self.min), parse_number(self.max)
        if lo > hi:
            raise ValueError("min must be less than or equal to max.")
        if lo == hi and not (self.min_inclusive and self.max_inclusive):
            raise ValueError("A range with min equal to max must include both ends.")
        return self


class ToleranceRule(StrictModel):
    type: Literal["tolerance"]
    value: Num
    absolute: Num | None = None
    relative: Num | None = None

    @model_validator(mode="after")
    def _one_tolerance(self) -> "ToleranceRule":
        if (self.absolute is None) == (self.relative is None):
            raise ValueError('Give exactly one of "absolute" or "relative".')
        tol = parse_number(self.absolute if self.absolute is not None else self.relative)
        if tol < 0:
            raise ValueError("A tolerance cannot be negative.")
        return self


NumericRule = Annotated[Union[ExactRule, RangeRule, ToleranceRule], Field(discriminator="type")]


class PartialEntry(StrictModel):
    match: NumericRule
    fraction: Num

    @model_validator(mode="after")
    def _fraction_in_unit_interval(self) -> "PartialEntry":
        if not Fraction(0) <= parse_number(self.fraction) <= Fraction(1):
            raise ValueError("fraction must be between 0 and 1.")
        return self


class NumericalKey(StrictModel):
    accepted: list[NumericRule] = Field(min_length=1)
    partial: list[PartialEntry] = Field(default_factory=list)


class MultiNumericalKey(StrictModel):
    fields: dict[str, NumericalFieldKey]


class NumericalFieldKey(StrictModel):
    accepted: list[NumericRule] = Field(min_length=1)


MultiNumericalKey.model_rebuild()


class TextKey(StrictModel):
    accepted: list[str] = Field(min_length=1)
    case_sensitive: bool = False
    normalize_whitespace: bool = True

    @model_validator(mode="after")
    def _non_blank(self) -> "TextKey":
        if any(not a.strip() for a in self.accepted):
            raise ValueError("Accepted answers cannot be blank.")
        return self


def rule_matches(rule: Any, value: Fraction) -> bool:
    """Exact (Fraction) test of one numeric rule. Edges are inclusive for
    ``exact``/``tolerance``; ``range`` follows its own inclusive flags."""
    if isinstance(rule, ExactRule):
        return value == parse_number(rule.value)
    if isinstance(rule, RangeRule):
        lo, hi = parse_number(rule.min), parse_number(rule.max)
        above = value >= lo if rule.min_inclusive else value > lo
        below = value <= hi if rule.max_inclusive else value < hi
        return above and below
    target = parse_number(rule.value)
    if rule.absolute is not None:
        allowed = parse_number(rule.absolute)
    else:
        allowed = parse_number(rule.relative) * abs(target)
    return abs(value - target) <= allowed


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def _issue(code: str, message: str, path: str, level: str = "error") -> Issue:
    return Issue(level, code, message, path)  # type: ignore[arg-type]


def _items(definition: dict, key: str) -> list[dict]:
    items = definition.get(key) if isinstance(definition, dict) else None
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def item_ids(definition: dict, key: str) -> list[str]:
    """Ids of ``definition[key]`` items in authored order (ignoring malformed items)."""
    return [i["id"] for i in _items(definition, key) if isinstance(i.get("id"), str)]


def option_ids(definition: dict) -> list[str]:
    return item_ids(definition, "options")


def component_count(qtype: str, definition: dict) -> int:
    key = {"matching": "left", "ordering": "items", "multi_numerical": "fields"}[qtype]
    return len(item_ids(definition, key))


def _check_items(
    definition: dict,
    key: str,
    min_n: int,
    max_n: int,
    issues: list[Issue],
    *,
    text_field: str = "content_md",
) -> None:
    raw = definition.get(key)
    path = f"definition.{key}"
    if not isinstance(raw, list):
        issues.append(_issue("missing_items", f'"{key}" must be a list.', path))
        return
    if not min_n <= len(raw) <= max_n:
        issues.append(
            _issue("item_count", f"Provide between {min_n} and {max_n} entries in \"{key}\".", path)
        )
    seen: set[str] = set()
    for i, item in enumerate(raw):
        ipath = f"{path}[{i}]"
        if not isinstance(item, dict):
            issues.append(_issue("invalid_item", "Each entry must be an object.", ipath))
            continue
        ident = item.get("id")
        if not isinstance(ident, str) or not _ID_RE.match(ident):
            issues.append(
                _issue("invalid_id", "id must be 1-40 letters, digits, '_', '-' or '.'.", f"{ipath}.id")
            )
        elif ident in seen:
            issues.append(_issue("duplicate_id", f'Duplicate id "{ident}".', f"{ipath}.id"))
        else:
            seen.add(ident)
        text = item.get(text_field)
        if not isinstance(text, str) or not text.strip():
            issues.append(_issue("empty_content", f"{text_field} cannot be empty.", f"{ipath}.{text_field}"))


def _unique_id_list(
    value: Any, valid: list[str], path: str, issues: list[Issue], *, what: str = "option"
) -> list[str]:
    """Check ``value`` is a list of unique known ids; return the usable ids."""
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        issues.append(_issue("invalid_ids", f"Expected a list of {what} ids.", path))
        return []
    out: list[str] = []
    for i, v in enumerate(value):
        if v not in valid:
            issues.append(_issue("unknown_option_ref", f'Unknown {what} id "{v}".', f"{path}[{i}]"))
        elif v in out:
            issues.append(_issue("duplicate_id", f'Duplicate {what} id "{v}".', f"{path}[{i}]"))
        else:
            out.append(v)
    return out


# ---------------------------------------------------------------------------
# Definition validation
# ---------------------------------------------------------------------------


def validate_definition(qtype: str, definition: Any) -> list[Issue]:
    issues: list[Issue] = []
    if not isinstance(definition, dict):
        return [_issue("invalid_definition", "definition must be an object.", "definition")]
    if qtype in ("mcq", "msq"):
        _check_items(definition, "options", 2, 10, issues)
    elif qtype == "true_false":
        pass
    elif qtype == "numerical":
        if "integer_only" in definition and not isinstance(definition["integer_only"], bool):
            issues.append(_issue("invalid_flag", "integer_only must be true or false.", "definition.integer_only"))
        if "unit" in definition and not isinstance(definition["unit"], str):
            issues.append(_issue("invalid_unit", "unit must be text.", "definition.unit"))
    elif qtype == "text":
        ml = definition.get("max_length", DEFAULT_TEXT_MAX_LENGTH)
        if isinstance(ml, bool) or not isinstance(ml, int) or not 1 <= ml <= 10000:
            issues.append(_issue("invalid_max_length", "max_length must be 1-10000.", "definition.max_length"))
    elif qtype == "matching":
        _check_items(definition, "left", 2, 20, issues)
        _check_items(definition, "right", 2, 20, issues)
        if len(item_ids(definition, "right")) < len(item_ids(definition, "left")):
            issues.append(
                _issue("too_few_right", "There must be at least as many right items as left items.", "definition.right")
            )
    elif qtype == "ordering":
        _check_items(definition, "items", 2, 20, issues)
    elif qtype == "multi_numerical":
        _check_items(definition, "fields", 1, 10, issues, text_field="label")
    else:
        issues.append(_issue("unknown_type", f'Unknown question type "{qtype}".', "type"))
    return issues


# ---------------------------------------------------------------------------
# Answer-key validation
# ---------------------------------------------------------------------------


def _numerical_key_issues(answer_key: dict, prefix: str = "answer_key") -> list[Issue]:
    try:
        NumericalKey.model_validate(answer_key)
    except ValidationError as exc:
        return issues_from_pydantic(exc, prefix, "invalid_answer_key")
    return []


def validate_answer_key(qtype: str, definition: Any, answer_key: Any) -> list[Issue]:
    issues: list[Issue] = []
    if not isinstance(answer_key, dict):
        return [_issue("invalid_answer_key", "answer_key must be an object.", "answer_key")]
    definition = definition if isinstance(definition, dict) else {}

    if qtype in ("mcq", "msq"):
        ids = option_ids(definition)
        correct = _unique_id_list(answer_key.get("correct"), ids, "answer_key.correct", issues)
        if not correct and not issues:
            issues.append(_issue("empty_correct", "Mark at least one correct option.", "answer_key.correct"))
        if qtype == "mcq" and "accepted_sets" in answer_key:
            issues.append(_issue("unexpected_key", "accepted_sets applies to msq only.", "answer_key.accepted_sets"))
        if qtype == "msq" and "accepted_sets" in answer_key:
            sets = answer_key["accepted_sets"]
            if not isinstance(sets, list):
                issues.append(_issue("invalid_accepted_sets", "accepted_sets must be a list of lists.", "answer_key.accepted_sets"))
            else:
                seen = [frozenset(correct)]
                for i, s in enumerate(sets):
                    path = f"answer_key.accepted_sets[{i}]"
                    members = _unique_id_list(s, ids, path, issues)
                    if isinstance(s, list) and not s:
                        issues.append(_issue("empty_correct", "An accepted set cannot be empty.", path))
                    elif members and frozenset(members) in seen:
                        issues.append(_issue("duplicate_set", "This set repeats another correct set.", path, "warning"))
                    seen.append(frozenset(members))
        extra = set(answer_key) - {"correct", "accepted_sets"}
        for k in sorted(extra):
            issues.append(_issue("unexpected_key", f'Unexpected key "{k}".', f"answer_key.{k}"))
    elif qtype == "true_false":
        if not isinstance(answer_key.get("correct"), bool):
            issues.append(_issue("invalid_correct", "correct must be true or false.", "answer_key.correct"))
    elif qtype == "numerical":
        issues += _numerical_key_issues(answer_key)
    elif qtype == "text":
        try:
            TextKey.model_validate(answer_key)
        except ValidationError as exc:
            issues += issues_from_pydantic(exc, "answer_key", "invalid_answer_key")
    elif qtype == "matching":
        left, right = item_ids(definition, "left"), item_ids(definition, "right")
        pairs = answer_key.get("pairs")
        if not isinstance(pairs, dict):
            issues.append(_issue("invalid_pairs", "pairs must map every left id to a right id.", "answer_key.pairs"))
        else:
            for lid in left:
                if lid not in pairs:
                    issues.append(_issue("missing_pair", f'Left item "{lid}" has no match.', f"answer_key.pairs.{lid}"))
            for lid, rid in pairs.items():
                if lid not in left:
                    issues.append(_issue("unknown_option_ref", f'Unknown left id "{lid}".', f"answer_key.pairs.{lid}"))
                elif rid not in right:
                    issues.append(_issue("unknown_option_ref", f'Unknown right id "{rid}".', f"answer_key.pairs.{lid}"))
            values = [v for v in pairs.values() if isinstance(v, str)]
            if len(values) != len(set(values)):
                issues.append(_issue("duplicate_match", "Each right item can be matched only once.", "answer_key.pairs"))
    elif qtype == "ordering":
        ids = item_ids(definition, "items")
        order = answer_key.get("order")
        if not isinstance(order, list) or sorted(map(str, order)) != sorted(ids) or len(set(map(str, order))) != len(order):
            issues.append(_issue("not_permutation", "order must list every item exactly once.", "answer_key.order"))
    elif qtype == "multi_numerical":
        fids = item_ids(definition, "fields")
        try:
            key = MultiNumericalKey.model_validate(answer_key)
        except ValidationError as exc:
            issues += issues_from_pydantic(exc, "answer_key", "invalid_answer_key")
        else:
            for fid in fids:
                if fid not in key.fields:
                    issues.append(_issue("missing_field_key", f'Field "{fid}" has no accepted answer.', f"answer_key.fields.{fid}"))
            for fid in key.fields:
                if fid not in fids:
                    issues.append(_issue("unknown_option_ref", f'Unknown field id "{fid}".', f"answer_key.fields.{fid}"))
    else:
        issues.append(_issue("unknown_type", f'Unknown question type "{qtype}".', "type"))
    return issues


# ---------------------------------------------------------------------------
# Response normalisation
# ---------------------------------------------------------------------------


def _expect_keys(payload: Any, allowed: set[str]) -> dict:
    if not isinstance(payload, dict):
        raise ResponseInvalid("The response must be an object.")
    unknown = set(payload) - allowed
    if unknown:
        raise ResponseInvalid(f'Unexpected key "{sorted(unknown)[0]}".', sorted(unknown)[0])
    return payload


def parse_numeric_text(value: Any, *, integer_only: bool = False, path: str = "value") -> tuple[str, Fraction] | None:
    """Parse a student's numeric string. Returns (canonical text, exact value) or
    ``None`` for blank input. Accepts an optional sign, digits and one decimal point."""
    if value is None:
        return None
    if isinstance(value, bool) or isinstance(value, float) or not isinstance(value, (str, int)):
        raise ResponseInvalid("Numeric answers must be sent as text.", path)
    text = str(value).strip()
    if not text:
        return None
    if len(text) > _MAX_NUMERIC_TEXT or not _NUMERIC_TEXT_RE.match(text):
        raise ResponseInvalid("Enter a number such as 12, -3.5 or .25.", path)
    number = Fraction(Decimal(text))
    if integer_only and number.denominator != 1:
        raise ResponseInvalid("Enter a whole number.", path)
    return text, number


def normalize_response(qtype: str, definition: dict, payload: Any) -> dict | None:
    if payload is None:
        return None
    if qtype in ("mcq", "msq"):
        ids = option_ids(definition)
        data = _expect_keys(payload, {"selected"})
        sel = data.get("selected")
        if qtype == "mcq":
            if sel is None or sel == "":
                return None
            if not isinstance(sel, str):
                raise ResponseInvalid("selected must be a single option id.", "selected")
            if sel not in ids:
                raise ResponseInvalid("Unknown option.", "selected")
            return {"selected": sel}
        if sel is None:
            return None
        if not isinstance(sel, list) or not all(isinstance(s, str) for s in sel):
            raise ResponseInvalid("selected must be a list of option ids.", "selected")
        if len(set(sel)) != len(sel):
            raise ResponseInvalid("An option was selected more than once.", "selected")
        unknown = [s for s in sel if s not in ids]
        if unknown:
            raise ResponseInvalid("Unknown option.", "selected")
        return {"selected": [i for i in ids if i in sel]} if sel else None
    if qtype == "true_false":
        data = _expect_keys(payload, {"value"})
        if data.get("value") is None:
            return None
        if not isinstance(data["value"], bool):
            raise ResponseInvalid("value must be true or false.", "value")
        return {"value": data["value"]}
    if qtype == "numerical":
        data = _expect_keys(payload, {"value"})
        parsed = parse_numeric_text(data.get("value"), integer_only=bool(definition.get("integer_only")))
        return None if parsed is None else {"value": parsed[0]}
    if qtype == "text":
        data = _expect_keys(payload, {"value"})
        value = data.get("value")
        if value is None:
            return None
        if not isinstance(value, str):
            raise ResponseInvalid("value must be text.", "value")
        value = value.strip()
        if not value:
            return None
        if len(value) > int(definition.get("max_length", DEFAULT_TEXT_MAX_LENGTH)):
            raise ResponseInvalid("The answer is too long.", "value")
        return {"value": value}
    if qtype == "matching":
        left, right = item_ids(definition, "left"), item_ids(definition, "right")
        data = _expect_keys(payload, {"pairs"})
        pairs = data.get("pairs")
        if pairs is None:
            return None
        if not isinstance(pairs, dict):
            raise ResponseInvalid("pairs must be an object.", "pairs")
        clean: dict[str, str] = {}
        for lid, rid in pairs.items():
            if rid is None or rid == "":
                continue
            if lid not in left:
                raise ResponseInvalid("Unknown left item.", f"pairs.{lid}")
            if not isinstance(rid, str) or rid not in right:
                raise ResponseInvalid("Unknown right item.", f"pairs.{lid}")
            clean[lid] = rid
        if len(set(clean.values())) != len(clean):
            raise ResponseInvalid("A right item was matched more than once.", "pairs")
        return {"pairs": {lid: clean[lid] for lid in left if lid in clean}} if clean else None
    if qtype == "ordering":
        ids = item_ids(definition, "items")
        data = _expect_keys(payload, {"order"})
        order = data.get("order")
        if order is None or order == []:
            return None
        if not isinstance(order, list) or not all(isinstance(o, str) for o in order):
            raise ResponseInvalid("order must be a list of item ids.", "order")
        if len(set(order)) != len(order):
            raise ResponseInvalid("An item appears more than once.", "order")
        if sorted(order) != sorted(ids):
            raise ResponseInvalid("order must contain every item exactly once.", "order")
        return {"order": list(order)}
    if qtype == "multi_numerical":
        fids = item_ids(definition, "fields")
        data = _expect_keys(payload, {"values"})
        values = data.get("values")
        if values is None:
            return None
        if not isinstance(values, dict):
            raise ResponseInvalid("values must be an object.", "values")
        clean_values: dict[str, str] = {}
        for fid, raw in values.items():
            if fid not in fids:
                raise ResponseInvalid("Unknown field.", f"values.{fid}")
            parsed = parse_numeric_text(raw, integer_only=False, path=f"values.{fid}")
            if parsed is not None:
                clean_values[fid] = parsed[0]
        return {"values": {f: clean_values[f] for f in fids if f in clean_values}} if clean_values else None
    raise ResponseInvalid(f'Unknown question type "{qtype}".')


# ---------------------------------------------------------------------------
# Facts
# ---------------------------------------------------------------------------


def msq_facts(definition: dict, answer_key: dict, selected: list[str] | set[str] | frozenset[str]) -> dict:
    """Facts for a multiple-select response (``selected`` may be empty)."""
    ids = option_ids(definition)
    correct = set(answer_key.get("correct", []))
    chosen = set(selected)
    accepted = [set(s) for s in answer_key.get("accepted_sets", []) or []]
    correct_selected = len(chosen & correct)
    incorrect_selected = len(chosen - correct)
    exact = bool(chosen) and (chosen == correct or chosen in accepted)
    return {
        "unanswered": not chosen,
        "selected": [i for i in ids if i in chosen],
        "correct_selected": correct_selected,
        "incorrect_selected": incorrect_selected,
        "total_selected": len(chosen),
        "total_correct": len(correct),
        "total_incorrect": len(ids) - len(correct),
        "total_options": len(ids),
        "missed_correct": len(correct) - correct_selected,
        "exact": exact,
        "correct": exact,
    }


def normalize_text(value: str, key: dict) -> str:
    text = unicodedata.normalize("NFC", value)
    if key.get("normalize_whitespace", True):
        text = " ".join(text.split())
    if not key.get("case_sensitive", False):
        text = text.casefold()
    return text


def _first_match(rules: list[Any], value: Fraction) -> int | None:
    for i, rule in enumerate(rules):
        if rule_matches(rule, value):
            return i
    return None


def evaluate_facts(qtype: str, definition: dict, answer_key: dict, response: dict | None) -> dict:
    """Compare a *normalised* response with the answer key."""
    if qtype in ("matching", "ordering", "multi_numerical"):
        total = component_count(qtype, definition)
        facts = {"unanswered": response is None, "components_total": total,
                 "components_correct": 0, "components_attempted": 0}  # fmt: skip
        if response is not None:
            if qtype == "matching":
                given = response["pairs"]
                facts["components_attempted"] = len(given)
                facts["components_correct"] = sum(1 for k, v in given.items() if answer_key["pairs"].get(k) == v)
            elif qtype == "ordering":
                order = response["order"]
                facts["components_attempted"] = len(order)
                facts["components_correct"] = sum(1 for a, b in zip(order, answer_key["order"]) if a == b)
            else:
                key = MultiNumericalKey.model_validate(answer_key)
                values = response["values"]
                facts["components_attempted"] = len(values)
                correct = 0
                for fid, text in values.items():
                    if _first_match(key.fields[fid].accepted, Fraction(Decimal(text))) is not None:
                        correct += 1
                facts["components_correct"] = correct
        facts["all_correct"] = total > 0 and facts["components_correct"] == total
        facts["correct"] = facts["all_correct"]
        return facts

    if qtype == "msq":  # also for blanks: rules may inspect the (all-zero) counts
        return msq_facts(definition, answer_key, response["selected"] if response else [])
    if response is None:
        return {"unanswered": True, "correct": False}
    if qtype == "mcq":
        return {"unanswered": False, "selected": response["selected"],
                "correct": response["selected"] in answer_key["correct"]}  # fmt: skip
    if qtype == "true_false":
        return {"unanswered": False, "correct": response["value"] == answer_key["correct"]}
    if qtype == "numerical":
        key = NumericalKey.model_validate(answer_key)
        value = Fraction(Decimal(response["value"]))
        hit = _first_match(key.accepted, value)
        facts = {"unanswered": False, "correct": hit is not None, "partial": False,
                 "fraction": Fraction(1) if hit is not None else Fraction(0), "rule_index": hit}  # fmt: skip
        if hit is None:
            for i, entry in enumerate(key.partial):
                if rule_matches(entry.match, value):
                    facts.update(partial=True, fraction=parse_number(entry.fraction), rule_index=i)
                    break
        return facts
    if qtype == "text":
        wanted = {normalize_text(a, answer_key) for a in answer_key["accepted"]}
        return {"unanswered": False, "correct": normalize_text(response["value"], answer_key) in wanted}
    raise ResponseInvalid(f'Unknown question type "{qtype}".')
