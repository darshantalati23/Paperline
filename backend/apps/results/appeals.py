"""
Question appeals / issue reports.

Students may report a problem with one question of one of their submitted
attempts once scores are released. Rules: one *active* (open / under review)
appeal per question per attempt; at most ``RATE_PER_HOUR`` new appeals per hour
and ``MAX_PER_ATTEMPT`` per attempt per student; the message is plain text of at
most 2000 characters. Administrators move appeals through
``open -> under_review -> accepted | rejected -> resolved``; an accepted appeal
may reference the regrade run that fixed it. Appeals never change grades by
themselves - a regrade does.
"""

from __future__ import annotations

from datetime import timedelta

from django.db import IntegrityError, transaction

from apps.attempts.models import Attempt, AttemptStatus
from apps.attempts.services import ensure_finalized, get_student_attempt
from apps.common import clock
from apps.common.errors import ApiError, conflict, forbidden, not_found, validation_error
from apps.common.models import audit

from . import release
from .models import ACTIVE_APPEAL_STATUSES, AppealCategory, AppealStatus, GradeRun, QuestionAppeal, QuestionResult

RATE_PER_HOUR = 10
MAX_PER_ATTEMPT = 30
MAX_MESSAGE = 2000

TRANSITIONS = {
    AppealStatus.OPEN: {AppealStatus.UNDER_REVIEW, AppealStatus.ACCEPTED, AppealStatus.REJECTED, AppealStatus.RESOLVED},
    AppealStatus.UNDER_REVIEW: {AppealStatus.ACCEPTED, AppealStatus.REJECTED, AppealStatus.RESOLVED},
    AppealStatus.ACCEPTED: {AppealStatus.RESOLVED},
    AppealStatus.REJECTED: set(),
    AppealStatus.RESOLVED: set(),
}


def appeal_payload(a: QuestionAppeal, *, admin: bool = False) -> dict:
    out = {
        "id": str(a.pk),
        "attempt_id": str(a.attempt_id),
        "question_key": a.question_key,
        "category": a.category,
        "message": a.message,
        "status": a.status,
        "admin_response": a.admin_response,
        "regrade_run": a.regrade_run.number if a.regrade_run_id else None,
        "created_at": a.created_at.isoformat(),
        "updated_at": a.updated_at.isoformat(),
        "resolved_at": a.resolved_at.isoformat() if a.resolved_at else None,
    }
    if admin:
        out["student"] = {"id": a.student_id, "username": a.student.username, "display_name": a.student.public_name}
        out["exam_id"] = str(a.attempt.exam_id)
        q = a.attempt.exam_version.snapshot["questions"].get(a.question_key, {})
        out["question_title"] = q.get("title", "")
        out["resolved_by"] = a.resolved_by.public_name if a.resolved_by_id else None
    return out


# --- Student -------------------------------------------------------------------------------------


def _submitted_own(user, attempt_id) -> Attempt:
    attempt = get_student_attempt(user, attempt_id)
    if attempt.status == AttemptStatus.IN_PROGRESS:
        attempt = get_student_attempt(user, ensure_finalized(attempt).pk)
    return attempt


def create_appeal(user, attempt_id, *, question_key: str, category: str, message: str) -> dict:
    attempt = _submitted_own(user, attempt_id)
    if attempt.status != AttemptStatus.SUBMITTED:
        raise conflict("not_submitted", "This attempt has not been submitted yet.")
    if not release.visible_flags(attempt.exam, user)["scores"]:
        raise forbidden("results_not_released", "Appeals open when results are released.")
    if category not in AppealCategory.values:
        raise validation_error("Unknown category.", {"allowed": AppealCategory.values})
    message = (message or "").strip()
    if not message:
        raise validation_error("Please describe the problem.")
    if len(message) > MAX_MESSAGE:
        raise validation_error(f"The message can have at most {MAX_MESSAGE} characters.")
    if not QuestionResult.objects.filter(attempt=attempt, question_key=question_key).exists():
        raise not_found("Question not found in this attempt.")
    since = clock.now() - timedelta(hours=1)
    if QuestionAppeal.objects.filter(student=user, created_at__gte=since).count() >= RATE_PER_HOUR:
        raise ApiError("rate_limited", "You are sending reports too quickly. Please try again later.", 429)
    if QuestionAppeal.objects.filter(attempt=attempt, student=user).count() >= MAX_PER_ATTEMPT:
        raise ApiError("rate_limited", "You have reached the maximum number of reports for this attempt.", 429)
    try:
        with transaction.atomic():
            appeal = QuestionAppeal.objects.create(
                attempt=attempt, question_key=question_key, student=user, category=category, message=message
            )
    except IntegrityError:
        raise conflict("appeal_exists", "You already have an open report for this question.")
    audit(user, "appeal.created", "attempt", attempt.pk, appeal_id=str(appeal.pk), question_key=question_key, category=category)
    return appeal_payload(appeal)


def list_for_attempt(user, attempt_id) -> dict:
    attempt = get_student_attempt(user, attempt_id)  # own attempts only
    items = QuestionAppeal.objects.filter(attempt=attempt, student=user).select_related("regrade_run")
    return {"appeals": [appeal_payload(a) for a in items]}


# --- Administrator ----------------------------------------------------------------------------------


def list_for_exam(exam, status: str | None = None) -> dict:
    qs = QuestionAppeal.objects.filter(attempt__exam=exam).select_related(
        "student", "attempt", "attempt__exam_version", "regrade_run", "resolved_by"
    )
    if status:
        if status not in AppealStatus.values:
            raise validation_error("Unknown status.", {"allowed": AppealStatus.values})
        qs = qs.filter(status=status)
    items = list(qs)
    counts = {s: 0 for s in AppealStatus.values}
    for a in QuestionAppeal.objects.filter(attempt__exam=exam).values_list("status", flat=True):
        counts[a] += 1
    return {"counts": counts, "appeals": [appeal_payload(a, admin=True) for a in items]}


def update_appeal(appeal_id, actor, *, status: str | None, admin_response: str | None, regrade_run_id=None) -> dict:
    with transaction.atomic():
        appeal = (
            QuestionAppeal.objects.select_for_update(of=("self",))
            .select_related("student", "attempt", "attempt__exam_version", "regrade_run", "resolved_by")
            .filter(pk=appeal_id)
            .first()
        )
        if appeal is None:
            raise not_found("Appeal not found.")
        if status is not None and status != appeal.status:
            if status not in AppealStatus.values:
                raise validation_error("Unknown status.", {"allowed": AppealStatus.values})
            if status not in TRANSITIONS[appeal.status]:
                raise conflict("invalid_transition", f"An appeal cannot move from {appeal.status} to {status}.")
            appeal.status = status
            if status in (AppealStatus.ACCEPTED, AppealStatus.REJECTED, AppealStatus.RESOLVED):
                appeal.resolved_at = clock.now()
                appeal.resolved_by = actor
        if admin_response is not None:
            appeal.admin_response = admin_response.strip()[:4000]
        if appeal.status == AppealStatus.REJECTED and not appeal.admin_response:
            raise validation_error("Explain why the report was rejected (admin_response).")
        if regrade_run_id:
            run = GradeRun.objects.filter(pk=regrade_run_id, exam_id=appeal.attempt.exam_id).first()
            if run is None:
                raise validation_error("That regrade run does not belong to this examination.")
            appeal.regrade_run = run
        appeal.save()
        audit(actor, "appeal.updated", "attempt", appeal.attempt_id, appeal_id=str(appeal.pk), status=appeal.status)
    return appeal_payload(appeal, admin=True)


__all__ = ["create_appeal", "list_for_attempt", "list_for_exam", "update_appeal", "ACTIVE_APPEAL_STATUSES"]
