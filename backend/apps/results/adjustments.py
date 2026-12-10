"""
Regrade adjustments: validation, normalisation and application.

An *adjustment* is one administrator correction for one question key::

    {"question_key": K, "kind": "replace_key",       "answer_key": {...}}
    {"question_key": K, "kind": "accept_answers",    "values": [...], "field": "f1"?}
    {"question_key": K, "kind": "numeric_tolerance", "absolute": "0.01"}  # or "relative"
    {"question_key": K, "kind": "award_full",        "scope": "attempted" | "all"}
    {"question_key": K, "kind": "drop"}
    {"question_key": K, "kind": "marking_params",    "params": {...}}
    {"question_key": K, "kind": "reset"}             # remove every override of K

Adjustments never touch the published snapshot or stored responses. They are
folded into an *effective override map* ``{question_key: {...}}`` that is stored
on the ``GradeRun`` (and as immutable ``GradeAdjustment`` rows) and consulted by
every grading of the exam from then on::

    {"drop": true}
    {"award": "all" | "attempted"}
    {"answer_key": {...}}              replaces the snapshot key
    {"accept": [{"values": [...], "field": ...}, ...]}
    {"tolerance": {"absolute": "..."} | {"relative": "..."}}
    {"params": {...}}                  shallow-merged over the resolved params
"""

from __future__ import annotations

import copy
import hashlib
import json

from apps.common.errors import validation_error
from apps.grading import api as grading
from apps.grading.numbers import NumberFormatError, parse_number

KINDS = ("replace_key", "accept_answers", "numeric_tolerance", "award_full", "drop", "marking_params", "reset")


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def digest(value) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def effective_hash(effective: dict) -> str:
    return digest(effective or {})


# --- Applying overrides to a question --------------------------------------------------------------------------


def _as_rule(value) -> dict:
    if isinstance(value, dict):
        return copy.deepcopy(value)
    return {"type": "exact", "value": str(value)}


def _with_tolerance(rules: list, tol: dict) -> list:
    out = []
    for rule in rules:
        if isinstance(rule, dict) and rule.get("type") in ("exact", "tolerance"):
            out.append({"type": "tolerance", "value": rule["value"], **tol})
        else:
            out.append(rule)
    return out


def _accept(qtype: str, key: dict, entry: dict) -> None:
    values = entry.get("values") or []
    if qtype == "mcq":
        key["correct"] = list(key.get("correct", [])) + [v for v in values if v not in key.get("correct", [])]
    elif qtype == "msq":
        key["accepted_sets"] = list(key.get("accepted_sets") or []) + [list(v) for v in values]
    elif qtype == "text":
        key["accepted"] = list(key.get("accepted", [])) + [str(v) for v in values]
    elif qtype == "numerical":
        key["accepted"] = list(key.get("accepted", [])) + [_as_rule(v) for v in values]
    elif qtype == "multi_numerical":
        field = key.setdefault("fields", {}).setdefault(entry["field"], {"accepted": []})
        field["accepted"] = list(field.get("accepted", [])) + [_as_rule(v) for v in values]


def effective_grading(question: dict, override: dict | None) -> tuple[dict, dict]:
    """(answer_key, params) of ``question`` after ``override`` (the snapshot is never mutated)."""
    key = copy.deepcopy(question["answer_key"])
    params = dict(question["grading"]["params"])
    if not override:
        return key, params
    if "answer_key" in override:
        key = copy.deepcopy(override["answer_key"])
    for entry in override.get("accept", []):
        _accept(question["type"], key, entry)
    tol = override.get("tolerance")
    if tol:
        if question["type"] == "numerical":
            key["accepted"] = _with_tolerance(key.get("accepted", []), tol)
        elif question["type"] == "multi_numerical":
            for field in key.get("fields", {}).values():
                field["accepted"] = _with_tolerance(field.get("accepted", []), tol)
    params.update(override.get("params") or {})
    return key, params


# --- Folding adjustments into the effective map ----------------------------------------------------------------------


def fold(effective: dict, adjustment: dict) -> dict:
    """Return a new effective map with one normalised adjustment folded in."""
    out = copy.deepcopy(effective or {})
    k, kind = adjustment["question_key"], adjustment["kind"]
    cur = out.setdefault(k, {})
    if kind == "reset":
        out.pop(k, None)
        return out
    if kind == "replace_key":
        cur["answer_key"] = copy.deepcopy(adjustment["answer_key"])
        cur.pop("accept", None)
        cur.pop("tolerance", None)
    elif kind == "accept_answers":
        cur.setdefault("accept", []).append({"values": adjustment["values"], **({"field": adjustment["field"]} if adjustment.get("field") else {})})
    elif kind == "numeric_tolerance":
        cur["tolerance"] = {"absolute": adjustment["absolute"]} if "absolute" in adjustment else {"relative": adjustment["relative"]}
    elif kind == "award_full":
        cur["award"] = adjustment["scope"]
        cur.pop("drop", None)
    elif kind == "drop":
        cur["drop"] = True
        cur.pop("award", None)
    elif kind == "marking_params":
        cur["params"] = {**cur.get("params", {}), **copy.deepcopy(adjustment["params"])}
    return out


def fold_all(effective: dict, adjustments: list[dict]) -> dict:
    for adj in adjustments:
        effective = fold(effective, adj)
    return effective


# --- Validation ------------------------------------------------------------------------------------------------------------


def _bad(message: str, **details):
    return validation_error(message, details or None)


def _number(value, label: str) -> str:
    try:
        parse_number(value)
    except (NumberFormatError, TypeError) as exc:
        raise _bad(f"{label}: {exc}")
    return str(value)


def normalise(raw: list, questions: dict[str, dict]) -> list[dict]:
    """Validate a request's adjustment list against the snapshot questions and
    return normalised copies. Raises a 400 ``validation_error`` listing problems."""
    if not isinstance(raw, list) or not raw:
        raise _bad("adjustments must be a non-empty list.")
    if len(raw) > 200:
        raise _bad("At most 200 adjustments per regrade.")
    out: list[dict] = []
    problems: list[dict] = []
    effective: dict = {}  # to validate later adjustments on top of earlier ones
    for index, item in enumerate(raw):
        where = f"adjustments[{index}]"
        try:
            adj = _normalise_one(item, questions)
            effective = fold(effective, adj)
            if adj["kind"] != "reset":
                _check_grading(questions[adj["question_key"]], effective.get(adj["question_key"]))
            out.append(adj)
        except Exception as exc:  # ApiError carries .message
            problems.append({"path": where, "message": getattr(exc, "message", None) or str(exc)})
    if problems:
        raise validation_error("Some adjustments are invalid.", {"problems": problems})
    return out


def _normalise_one(item, questions: dict[str, dict]) -> dict:
    if not isinstance(item, dict):
        raise _bad("Each adjustment must be an object.")
    key, kind = item.get("question_key"), item.get("kind")
    if kind not in KINDS:
        raise _bad(f"Unknown adjustment kind {kind!r}.", allowed=list(KINDS))
    if key not in questions:
        raise _bad(f"Unknown question {key!r}.")
    q = questions[key]
    adj: dict = {"question_key": key, "kind": kind}
    if kind == "replace_key":
        if not isinstance(item.get("answer_key"), dict):
            raise _bad("replace_key needs an answer_key object.")
        adj["answer_key"] = item["answer_key"]
    elif kind == "accept_answers":
        values = item.get("values")
        if not isinstance(values, list) or not values:
            raise _bad("accept_answers needs a non-empty values list.")
        if q["type"] not in ("mcq", "msq", "text", "numerical", "multi_numerical"):
            raise _bad(f"accept_answers is not available for {q['type']} questions; use replace_key.")
        if q["type"] == "multi_numerical":
            field = item.get("field")
            if field not in q["answer_key"].get("fields", {}):
                raise _bad("multi_numerical needs the id of an existing field in 'field'.")
            adj["field"] = field
        if q["type"] == "msq" and not all(isinstance(v, list) for v in values):
            raise _bad("For msq, values is a list of option-id lists (accepted sets).")
        adj["values"] = values
    elif kind == "numeric_tolerance":
        if q["type"] not in ("numerical", "multi_numerical"):
            raise _bad("numeric_tolerance applies to numerical questions only.")
        given = [n for n in ("absolute", "relative") if item.get(n) is not None]
        if len(given) != 1:
            raise _bad("Give exactly one of absolute or relative.")
        value = _number(item[given[0]], given[0])
        if parse_number(value) < 0:
            raise _bad("A tolerance cannot be negative.")
        adj[given[0]] = value
    elif kind == "award_full":
        if item.get("scope") not in ("attempted", "all"):
            raise _bad('award_full needs an explicit scope: "attempted" (only students who answered) or "all" (everyone).')
        adj["scope"] = item["scope"]
    elif kind == "marking_params":
        if not isinstance(item.get("params"), dict) or not item["params"]:
            raise _bad("marking_params needs a non-empty params object.")
        adj["params"] = item["params"]
    return adj


def _check_grading(question: dict, override: dict | None) -> None:
    """Reject adjustments whose resulting key/params the grading engine would not accept."""
    if override is None or not (set(override) & {"answer_key", "accept", "tolerance", "params"}):
        return
    spec = question["grading"]
    key, params = effective_grading(question, override)
    issues = list(grading.validate_answer_key(question["type"], question["definition"], key))
    issues += grading.validate_question_grading(question["type"], question["definition"], key, spec["strategy"], params)
    errors = [i for i in issues if i.level == "error"]
    if errors:
        raise _bad("; ".join(f"{i.path or 'adjustment'}: {i.message}" for i in errors[:3]))


def describe(effective: dict) -> list[dict]:
    """Human-readable list of the effective overrides (for admins; contains answer keys)."""
    return [{"question_key": k, **v} for k, v in sorted(effective.items())]


__all__ = ["KINDS", "normalise", "fold", "fold_all", "effective_grading", "effective_hash", "digest", "canonical", "describe"]
