"""
Pure grading computation: no database writes.

``compute_grade(attempt, effective)`` grades every *delivered* question of an
attempt from its own snapshot and stored responses, applies the exam's
effective regrade overrides, best-of-N groups and dropped questions, and
returns exact totals. It is used by initial grading, retries, regrade previews
and regrade applies, so all of them agree by construction.

Totals
------
* ``total``   = sum of scores of questions that are graded and *counted*.
* ``maximum`` = sum of maximum scores of the same questions. A dropped question
  contributes to neither; a question that lost a best-of-N selection contributes
  to neither (groups are expected to hold questions of equal maximum marks).
* Best-of-N: among the graded questions of a scoring group the N highest scores
  count; ties are broken by position in the student's paper (earlier wins).
* A question that raises while grading has ``status = "error"``, no score and no
  classification; the attempt's status becomes ``error`` and no total is
  produced (a partial total would be misleading).

Delivery (which questions the student actually received, scoring groups) comes
from ``apps.attempts.delivery`` when that module exists; otherwise every
question of the snapshot is delivered and there are no best-of groups.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from fractions import Fraction

from apps.attempts.models import Attempt
from apps.attempts.ordering import section_of_question, sequence_of
from apps.grading import api as grading
from apps.grading.numbers import fraction_to_str, parse_number

from . import adjustments as adj
from .models import ResultStatus

log = logging.getLogger(__name__)

EXPLAIN_AWARDED_ALL = "Full marks were awarded to every candidate for this question after an administrative review."
EXPLAIN_AWARDED_ATTEMPTED = "Full marks were awarded to every candidate who attempted this question after an administrative review."
EXPLAIN_DROPPED = "This question was removed from scoring after an administrative review."


# --- Delivery (lazy; falls back to "everything delivered") -------------------------------------------------


def _delivery():
    try:
        from apps.attempts import delivery  # type: ignore[attr-defined]

        return delivery
    except ImportError:
        return None


def delivered_sequence(attempt: Attempt) -> list[str]:
    """Question keys the student received, in paper order."""
    sequence = sequence_of(attempt.ordering)
    d = _delivery()
    if d is not None and hasattr(d, "delivered_keys"):
        keys = set(d.delivered_keys(attempt))
        return [k for k in sequence if k in keys]
    return sequence


def limit_groups(attempt: Attempt) -> list[dict]:
    d = _delivery()
    if d is not None and hasattr(d, "limit_groups"):
        return list(d.limit_groups(attempt))
    return []


def scoring_groups(attempt: Attempt) -> list[dict]:
    d = _delivery()
    if d is not None and hasattr(d, "scoring_groups"):
        return list(d.scoring_groups(attempt))
    return []


# --- Result structures -----------------------------------------------------------------------------------------------


@dataclass
class Row:
    key: str
    section_id: str
    subsection_id: str
    position: int
    status: str
    counted: bool
    score: Fraction | None
    max_score: Fraction
    classification: str
    explanation: str
    details: dict
    payload: object
    marked: bool
    time_spent: int = 0


@dataclass
class Computation:
    rows: list[Row] = field(default_factory=list)
    total: Fraction | None = None
    maximum: Fraction | None = None
    status: str = "graded"  # graded | error
    errors: list[dict] = field(default_factory=list)  # {"question_key", "error_class", "message"}

    @property
    def total_exact(self) -> str:
        return fraction_to_str(self.total) if self.total is not None else ""

    @property
    def max_exact(self) -> str:
        return fraction_to_str(self.maximum) if self.maximum is not None else ""


def _grade_question(q: dict, override: dict | None, payload) -> grading.GradeResult:
    key, params = adj.effective_grading(q, override)
    result = grading.grade(q["type"], q["definition"], key, q["grading"]["strategy"], params, payload)
    if override and override.get("award"):
        if override["award"] == "all" or payload is not None:
            full = result.max_score
            attempted = payload is not None
            explanation = EXPLAIN_AWARDED_ATTEMPTED if override["award"] == "attempted" else EXPLAIN_AWARDED_ALL
            result = grading.GradeResult(
                full,
                full,
                "correct" if attempted else "unanswered",
                explanation,
                {**result.details, "awarded_full": override["award"], "original_score": fraction_to_str(result.score)},
            )
    return result


def compute_grade(attempt: Attempt, effective: dict | None = None, *, spent: dict[str, int] | None = None) -> Computation:
    """Grade the attempt under ``effective`` overrides. Never raises for a bad question."""
    effective = effective or {}
    snapshot = attempt.exam_version.snapshot
    sequence = delivered_sequence(attempt)
    meta = section_of_question(attempt.ordering)
    responses = {r.question_key: r for r in attempt.responses.all()}
    comp = Computation()

    for position, key in enumerate(sequence):
        q = snapshot["questions"][key]
        resp = responses.get(key)
        payload = resp.payload if resp else None
        section_id, subsection_id = meta[key]
        base = dict(
            key=key,
            section_id=section_id,
            subsection_id=subsection_id or "",
            position=position,
            payload=payload,
            marked=bool(resp.marked_for_review) if resp else False,
            time_spent=(spent or {}).get(key, 0),
        )
        override = effective.get(key)
        if override and override.get("drop"):
            comp.rows.append(
                Row(**base, status=ResultStatus.DROPPED, counted=False, score=Fraction(0), max_score=Fraction(0),
                    classification="", explanation=EXPLAIN_DROPPED, details={"dropped": True, "max_exact": "0"})
            )
            continue
        try:
            result = _grade_question(q, override, payload)
        except Exception as exc:  # one broken question must never block a submission
            log.exception("Grading failed for question %s of attempt %s", key, attempt.pk)
            error = {"question_key": key, "error_class": type(exc).__name__, "message": str(exc)[:300]}
            comp.errors.append(error)
            comp.rows.append(
                Row(**base, status=ResultStatus.ERROR, counted=False, score=None, max_score=parse_number(q["max_score"]),
                    classification="", explanation="", details={"error": error, "max_exact": q["max_score"]})
            )
            continue
        details = {**result.details, "max_exact": fraction_to_str(result.max_score)}
        if override:
            details["adjusted"] = sorted(override)
        comp.rows.append(
            Row(**base, status=ResultStatus.GRADED, counted=True, score=result.score, max_score=result.max_score,
                classification=result.classification, explanation=result.explanation, details=details)
        )

    if comp.errors:
        comp.status = "error"
        return comp

    _apply_best_of(comp.rows, scoring_groups(attempt))
    counted = [r for r in comp.rows if r.status == ResultStatus.GRADED and r.counted]
    comp.total = sum((r.score for r in counted), Fraction(0))
    comp.maximum = _capped_maximum(counted, limit_groups(attempt))
    return comp


def _capped_maximum(counted: list[Row], groups: list[dict]) -> Fraction:
    """Sum of the counted maxima where each limited node contributes only its ``count`` largest
    (the same rule as ``attempts.delivery.attempt_max_score``; subsection groups come first).
    Without it an "answer at most N" section would inflate the denominator with questions nobody may answer."""
    by_key = {r.key: r for r in counted}
    excluded: set[str] = set()
    for group in groups:
        members = [by_key[k] for k in group.get("keys", []) if k in by_key and k not in excluded]
        n = group.get("count")
        if not n or len(members) <= n:
            continue
        members.sort(key=lambda r: (-r.max_score, r.position))
        excluded.update(r.key for r in members[n:])
    return sum((r.max_score for r in counted if r.key not in excluded), Fraction(0))


def _apply_best_of(rows: list[Row], groups: list[dict]) -> None:
    by_key = {r.key: r for r in rows}
    for group in groups:
        n = group.get("best_of")
        members = [by_key[k] for k in group.get("keys", []) if k in by_key and by_key[k].status == ResultStatus.GRADED]
        if not n or len(members) <= n:
            continue
        members.sort(key=lambda r: (-r.score, r.position))  # best first; ties: earlier position
        for loser in members[n:]:
            loser.counted = False
            loser.details = {**loser.details, "best_of_excluded": True, "best_of": n, "node_id": group.get("node_id")}
