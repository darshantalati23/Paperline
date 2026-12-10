"""Student-facing result services (access control + payloads).

Everything a student sees is filtered by the exam's effective release flags
(``release.visible_flags``). An attempt whose grading is not complete shows
"result pending review" instead of any score."""

from __future__ import annotations

from apps.attempts.models import Attempt, AttemptStatus
from apps.attempts.services import ensure_finalized, get_student_attempt
from apps.common.errors import conflict, forbidden

from apps.grading.numbers import parse_number

from . import analytics, ranking, release, services
from .models import RELEASE_FLAGS, GradingStatus

PENDING_MESSAGE = "Your result is pending review. It will appear here once the examiners have finished checking it."


def _result_state(attempt: Attempt, flags: dict) -> str:
    if attempt.status != AttemptStatus.SUBMITTED:
        return "in_progress"
    if not flags["scores"]:
        return "not_released"
    if services.grading_status(attempt) != GradingStatus.GRADED:
        return "pending_review"
    return "available"


def my_results(user) -> dict:
    attempts = Attempt.objects.filter(user=user).select_related("exam", "exam_version").order_by("-started_at", "-pk")
    rows = []
    flag_cache: dict = {}
    for a in attempts:
        a = ensure_finalized(a) if a.status == AttemptStatus.IN_PROGRESS else a
        exam = a.exam
        if exam.pk not in flag_cache:
            flag_cache[exam.pk] = release.visible_flags(exam, user)
        flags = flag_cache[exam.pk]
        state = _result_state(a, flags)
        row = {
            "attempt_id": str(a.pk),
            "exam_id": str(exam.pk),
            "exam_title": exam.title,
            "attempt_number": ranking.attempt_number(a),
            "status": a.status,
            "started_at": a.started_at.isoformat(),
            "submitted_at": a.submitted_at.isoformat() if a.submitted_at else None,
            "submit_reason": a.submit_reason,
            "receipt_code": a.receipt_code,
            "scores_released": flags["scores"],
            "solutions_released": flags["solutions"],
            "review_available": a.status == AttemptStatus.SUBMITTED and any(flags[f] for f in ("responses", "answers", "solutions")),
            "result_state": state,
            "pending_review_message": PENDING_MESSAGE if state == "pending_review" else None,
            "visible": {f: flags[f] for f in RELEASE_FLAGS},
            "grade_revision": services.grade_revision(a) if state == "available" else None,
            "score": None,
        }
        if state == "available":
            row["score"] = {
                "total": analytics.num(parse_number(a.total_score_exact)),
                "max": analytics.num(services.attempt_max_exact(a)),
            }
        rows.append(row)
    return {"results": rows}


def _own_submitted(user, attempt_id) -> Attempt:
    attempt = get_student_attempt(user, attempt_id)
    if attempt.status == AttemptStatus.IN_PROGRESS:
        attempt = get_student_attempt(user, ensure_finalized(attempt).pk)
    return attempt


def attempt_result(user, attempt_id) -> dict:
    attempt = _own_submitted(user, attempt_id)
    flags = release.visible_flags(attempt.exam, user)
    if not flags["scores"]:
        raise forbidden("results_not_released", "Results have not been released yet.")
    if attempt.status != AttemptStatus.SUBMITTED:
        raise conflict("not_submitted", "This attempt has not been submitted yet.")
    if services.grading_status(attempt) != GradingStatus.GRADED:
        return {
            "attempt": {"id": str(attempt.pk), "exam_id": str(attempt.exam_id), "exam_title": attempt.exam.title},
            "result_state": "pending_review",
            "message": PENDING_MESSAGE,
            "score": None,
        }
    payload = analytics.attempt_summary(attempt, analytics.load_results(attempt), flags)
    payload["result_state"] = "available"
    return payload


def attempt_review(user, attempt_id) -> dict:
    attempt = _own_submitted(user, attempt_id)
    flags = release.visible_flags(attempt.exam, user)
    if not any(flags[f] for f in ("responses", "answers", "solutions")):
        raise forbidden("solutions_not_released", "Solutions have not been released yet.")
    if attempt.status != AttemptStatus.SUBMITTED:
        raise conflict("not_submitted", "This attempt has not been submitted yet.")
    if services.grading_status(attempt) != GradingStatus.GRADED:
        raise conflict("result_pending_review", PENDING_MESSAGE)
    return analytics.review_payload(attempt, flags)
