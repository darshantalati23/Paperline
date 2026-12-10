"""
Administrator monitoring (HTTP polling; the console polls every few seconds).

Reading the monitor performs lazy expiry first, so overdue attempts are shown
as submitted instead of "in progress" even if the sweep command is not running.
"""

from __future__ import annotations

from django.db.models import Count, Q

from apps.attempts.models import Attempt, AttemptStatus
from apps.attempts.ordering import section_of_question
from apps.attempts.services import finalize_overdue
from apps.common import clock
from apps.common.errors import not_found
from apps.exams.models import Exam, ExamVersion

from .services import serialize_event  # re-exported for the views

__all__ = ["exam_monitor", "serialize_event"]


def _iso(value):
    return value.isoformat() if value else None


def exam_monitor(exam_id) -> dict:
    exam = Exam.objects.filter(pk=exam_id).first()
    if exam is None:
        raise not_found("Examination not found.")
    finalize_overdue(exam)

    versions = {v.pk: v.snapshot for v in ExamVersion.objects.filter(exam=exam)}
    attempts = (
        Attempt.objects.filter(exam=exam)
        .select_related("user")
        .annotate(
            answered_count=Count("responses", filter=Q(responses__payload__isnull=False)),
            marked_count=Count("responses", filter=Q(responses__marked_for_review=True)),
        )
        .order_by("started_at")
    )
    rows = []
    for a in attempts:
        snapshot = versions[a.exam_version_id]
        total = snapshot["totals"]["question_count"]
        current = a.nav_state.get("current_question")
        section = None
        if current and a.status == AttemptStatus.IN_PROGRESS:
            meta = section_of_question(a.ordering)  # deferred field loads here, one row at a time
            if current in meta:
                sid = meta[current][0]
                title = next((s["title"] for s in snapshot["sections"] if s["id"] == sid), "")
                section = {"id": sid, "title": title}
        rows.append(
            {
                "attempt_id": str(a.pk),
                "student": {"id": a.user_id, "username": a.user.username, "display_name": a.user.public_name},
                "status": a.status,
                "started_at": _iso(a.started_at),
                "deadline_at": _iso(a.deadline_at),
                "submitted_at": _iso(a.submitted_at),
                "submit_reason": a.submit_reason,
                "answered": a.answered_count,
                "total_questions": total,
                "marked_for_review": a.marked_count,
                "current_question": current if a.status == AttemptStatus.IN_PROGRESS else None,
                "current_section": section,
                "last_activity_at": _iso(a.last_activity_at),
                "violation_count": a.violation_count,
            }
        )
    in_progress = sum(1 for r in rows if r["status"] == AttemptStatus.IN_PROGRESS)
    return {
        "server_now": clock.now().isoformat(),
        "exam": {
            "id": str(exam.pk),
            "title": exam.title,
            "status": exam.status,
            "closed_at": _iso(exam.closed_at),
            "question_count": exam.published_version.snapshot["totals"]["question_count"] if exam.published_version else 0,
        },
        "counts": {
            "attempts": len(rows),
            "in_progress": in_progress,
            "submitted": len(rows) - in_progress,
            "with_violations": sum(1 for r in rows if r["violation_count"] > 0),
        },
        "attempts": rows,
    }
