"""
Grading of attempts and release control.

``grade_attempt`` is called by ``attempts.services.submit_attempt`` inside the
submission transaction. It reads only the attempt's own snapshot and stored
responses - never the mutable draft or question bank - and is idempotent
(re-grading replaces the rows).
"""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import datetime
from fractions import Fraction

from django.db import transaction
from django.utils.dateparse import parse_datetime

from apps.attempts.models import Attempt, AttemptStatus
from apps.attempts.ordering import section_of_question, sequence_of
from apps.attempts.services import finalize_overdue
from apps.common import clock
from apps.common.errors import conflict, not_found
from apps.common.models import audit
from apps.exams.models import Exam, ExamStatus
from apps.grading import api as grading
from apps.grading.numbers import fraction_to_str, parse_number, to_decimal
from apps.integrity.models import AttemptEvent, EventKind

from .models import QuestionResult

log = logging.getLogger(__name__)


# --- Time spent per question ---------------------------------------------------------------


def time_spent_by_question(attempt: Attempt, ordering_meta: dict, end: datetime) -> dict[str, int]:
    """Whole seconds per question from ``question_enter`` / ``question_exit`` events.

    An interval left open (no exit) ends at ``end`` (the submission time) and
    never extends beyond its section window, so a student waiting between
    sectional windows does not accumulate time."""
    windows = {w["section_id"]: parse_datetime(w["ends_at"]) for w in (attempt.section_windows or [])}
    totals: dict[str, float] = defaultdict(float)

    def close(key: str, start: datetime, stop: datetime) -> None:
        limit = windows.get(ordering_meta.get(key, ("", None))[0])
        for cap in (limit, end):
            if cap is not None and stop > cap:
                stop = cap
        if stop > start:
            totals[key] += (stop - start).total_seconds()

    events = AttemptEvent.objects.filter(
        attempt=attempt, kind__in=[EventKind.QUESTION_ENTER, EventKind.QUESTION_EXIT]
    ).order_by("server_ts", "id").values_list("kind", "question_key", "server_ts")
    open_key, open_ts = None, None
    for kind, key, ts in events:
        if kind == EventKind.QUESTION_ENTER:
            if open_key is not None:
                close(open_key, open_ts, ts)
            open_key, open_ts = key, ts
        elif open_key == key:
            close(open_key, open_ts, ts)
            open_key, open_ts = None, None
    if open_key is not None:
        close(open_key, open_ts, end)
    return {k: int(v + 0.5) for k, v in totals.items()}


# --- Grading -----------------------------------------------------------------------------------


def grade_attempt(attempt: Attempt) -> None:
    """Grade every question of the attempt's snapshot in the student's sequence order."""
    snapshot = attempt.exam_version.snapshot
    sequence = sequence_of(attempt.ordering)
    meta = section_of_question(attempt.ordering)
    responses = {r.question_key: r for r in attempt.responses.all()}
    end = attempt.submitted_at or clock.now()
    spent = time_spent_by_question(attempt, meta, end)

    rows: list[QuestionResult] = []
    total, maximum = Fraction(0), Fraction(0)
    for position, key in enumerate(sequence):
        q = snapshot["questions"][key]
        resp = responses.get(key)
        payload = resp.payload if resp else None
        spec = q["grading"]
        try:
            result = grading.grade(q["type"], q["definition"], q["answer_key"], spec["strategy"], spec["params"], payload)
        except Exception:  # never let one question block a submission; surface it in the details
            log.exception("Grading failed for question %s of attempt %s", key, attempt.pk)
            result = grading.GradeResult(
                Fraction(0),
                parse_number(q["max_score"]),
                "unanswered" if payload is None else "incorrect",
                "This answer could not be graded automatically; an administrator has been notified in the log.",
                {"grading_error": True},
            )
        total += result.score
        maximum += result.max_score
        section_id, subsection_id = meta[key]
        rows.append(
            QuestionResult(
                attempt=attempt,
                question_key=key,
                section_id=section_id,
                subsection_id=subsection_id or "",
                position=position,
                score=to_decimal(result.score),
                score_exact=fraction_to_str(result.score),
                max_score=to_decimal(result.max_score),
                classification=result.classification,
                explanation=result.explanation,
                details={**result.details, "max_exact": fraction_to_str(result.max_score)},
                response_payload=payload,
                marked_for_review=bool(resp.marked_for_review) if resp else False,
                time_spent_seconds=spent.get(key, 0),
            )
        )
    with transaction.atomic():
        QuestionResult.objects.filter(attempt=attempt).delete()
        QuestionResult.objects.bulk_create(rows)
        attempt.total_score = to_decimal(total)
        attempt.total_score_exact = fraction_to_str(total)
        attempt.max_score = to_decimal(maximum)
        attempt.graded_at = clock.now()
        attempt.save(update_fields=["total_score", "total_score_exact", "max_score", "graded_at"])


# --- Release control ------------------------------------------------------------------------------


def _can_still_attempt(exam: Exam, now: datetime) -> str | None:
    """Reason why somebody could still attempt the exam, or None when nobody can."""
    if exam.status == ExamStatus.CLOSED:
        return None
    if exam.published_version is None:
        return "The examination is not published."
    ends_at = parse_datetime(exam.published_version.snapshot["timing"].get("ends_at") or "")
    if ends_at is None:
        return "The examination has no end time; close it first."
    if now <= ends_at:
        return "The examination window has not ended yet."
    if Attempt.objects.filter(exam=exam, status=AttemptStatus.IN_PROGRESS).exists():
        return "Some attempts are still in progress."
    return None


def set_release(exam_id, actor, *, scores: bool | None = None, solutions: bool | None = None) -> dict:
    """Set or clear the release timestamps. ``None`` leaves a setting unchanged.

    Solutions may only be released when nobody can still attempt the exam
    (exam closed, or past its last possible deadline with no attempt running)."""
    exam = Exam.objects.filter(pk=exam_id).first()
    if exam is None:
        raise not_found("Examination not found.")
    if solutions:
        finalize_overdue(exam)  # lazy expiry first so "no attempt in progress" is accurate
    with transaction.atomic():
        exam = Exam.objects.select_for_update(of=("self",)).select_related("published_version").get(pk=exam_id)
        if exam.status == ExamStatus.DRAFT:
            raise conflict("not_published", "Only a published or closed examination has results.")
        now = clock.now()
        if solutions:
            blocker = _can_still_attempt(exam, now)
            if blocker:
                raise conflict(
                    "exam_still_running",
                    "Solutions can only be released when nobody can still attempt the examination. " + blocker,
                )
        if scores is not None:
            exam.scores_released_at = (exam.scores_released_at or now) if scores else None
        if solutions is not None:
            exam.solutions_released_at = (exam.solutions_released_at or now) if solutions else None
        exam.save(update_fields=["scores_released_at", "solutions_released_at", "updated_at"])
        audit(actor, "exam.release", "exam", exam.pk, scores=scores, solutions=solutions)
    return release_state(exam)


def release_state(exam: Exam) -> dict:
    return {
        "scores_released": exam.scores_released_at is not None,
        "solutions_released": exam.solutions_released_at is not None,
        "scores_released_at": exam.scores_released_at.isoformat() if exam.scores_released_at else None,
        "solutions_released_at": exam.solutions_released_at.isoformat() if exam.solutions_released_at else None,
    }
