"""Student-facing result services (access control + payloads)."""

from __future__ import annotations

from apps.attempts.models import Attempt, AttemptStatus
from apps.attempts.services import ensure_finalized, get_student_attempt
from apps.common.errors import conflict, forbidden
from apps.grading.numbers import parse_number

from . import analytics


def my_results(user) -> dict:
    attempts = Attempt.objects.filter(user=user).select_related("exam", "exam_version").order_by("-started_at")
    rows = []
    for a in attempts:
        a = ensure_finalized(a) if a.status == AttemptStatus.IN_PROGRESS else a
        exam = a.exam
        scores_released = exam.scores_released_at is not None
        submitted = a.status == AttemptStatus.SUBMITTED
        row = {
            "attempt_id": str(a.pk),
            "exam_id": str(exam.pk),
            "exam_title": exam.title,
            "status": a.status,
            "started_at": a.started_at.isoformat(),
            "submitted_at": a.submitted_at.isoformat() if a.submitted_at else None,
            "submit_reason": a.submit_reason,
            "receipt_code": a.receipt_code,
            "scores_released": scores_released,
            "solutions_released": exam.solutions_released_at is not None,
            "score": None,
        }
        if submitted and scores_released and a.graded_at:
            row["score"] = {
                "total": analytics.num(parse_number(a.total_score_exact)),
                "max": analytics.num(parse_number(a.exam_version.snapshot["totals"]["max_score"])),
            }
        rows.append(row)
    return {"results": rows}


def _released_attempt(user, attempt_id, *, solutions: bool) -> Attempt:
    attempt = get_student_attempt(user, attempt_id)
    if attempt.status == AttemptStatus.IN_PROGRESS:
        attempt = get_student_attempt(user, ensure_finalized(attempt).pk)
    exam = attempt.exam
    if solutions:
        if exam.solutions_released_at is None:
            raise forbidden("solutions_not_released", "Solutions have not been released yet.")
    elif exam.scores_released_at is None:
        raise forbidden("results_not_released", "Results have not been released yet.")
    if attempt.status != AttemptStatus.SUBMITTED:
        raise conflict("not_submitted", "This attempt has not been submitted yet.")
    return attempt


def attempt_result(user, attempt_id) -> dict:
    attempt = _released_attempt(user, attempt_id, solutions=False)
    return analytics.attempt_summary(attempt, analytics.load_results(attempt))


def attempt_review(user, attempt_id) -> dict:
    attempt = _released_attempt(user, attempt_id, solutions=True)
    return analytics.review_payload(attempt)
