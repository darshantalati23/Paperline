"""
Administrator announcements (append-only) and their delivery to students.

Delivery contract for the console (see docs/v2/analytics.md):

* ``GET /api/student/attempts/{id}/announcements`` -> ``{"announcements": [{id, message, created_at, seen}]}``
* Every heartbeat response carries ``announcements`` = the *unseen* ones in the light form
  ``{id, message, created_at}``.
* The console acknowledges one by posting a client-safe event
  ``{"id": "<unique>", "kind": "announcement_seen", "payload": {"announcement_id": <id>}}``
  to ``POST attempts/{id}/events``.
"""

from __future__ import annotations

from apps.common.errors import ApiError, not_found
from apps.common.models import audit
from apps.exams.models import Exam

from .models import Announcement, AttemptEvent, EventKind

MAX_ANNOUNCEMENTS_PER_ATTEMPT = 50


def create_announcement(exam_id, actor, message: str) -> dict:
    message = (message or "").strip()
    if not message:
        raise ApiError("validation_error", "The announcement is empty.", 400)
    exam = Exam.objects.filter(pk=exam_id).first()
    if exam is None:
        raise not_found("Examination not found.")
    a = Announcement.objects.create(exam=exam, message=message, created_by=actor if getattr(actor, "pk", None) else None)
    audit(actor, "exam.announcement", "exam", exam.pk, announcement_id=a.pk)
    return serialize(a)


def serialize(a: Announcement, seen: bool | None = None) -> dict:
    out = {"id": a.pk, "message": a.message, "created_at": a.created_at.isoformat()}
    if seen is not None:
        out["seen"] = seen
    return out


def _seen_ids(attempt) -> set[int]:
    seen: set[int] = set()
    qs = AttemptEvent.objects.filter(attempt=attempt, kind=EventKind.ANNOUNCEMENT_SEEN).values_list("payload", flat=True)[:500]
    for payload in qs:
        value = (payload or {}).get("announcement_id")
        if isinstance(value, int):
            seen.add(value)
        elif isinstance(value, str) and value.isdigit():
            seen.add(int(value))
    return seen


def _visible_to(attempt):
    return Announcement.objects.filter(exam_id=attempt.exam_id, created_at__gte=attempt.started_at).order_by("created_at", "id")


def unseen_for_attempt(attempt) -> list[dict]:
    seen = _seen_ids(attempt)
    return [serialize(a) for a in _visible_to(attempt)[:MAX_ANNOUNCEMENTS_PER_ATTEMPT] if a.pk not in seen]


def list_for_student(user, attempt_id) -> dict:
    from apps.attempts.services import get_student_attempt

    attempt = get_student_attempt(user, attempt_id)
    seen = _seen_ids(attempt)
    items = [serialize(a, a.pk in seen) for a in _visible_to(attempt)[:MAX_ANNOUNCEMENTS_PER_ATTEMPT]]
    return {"announcements": items, "unseen": sum(1 for i in items if not i["seen"])}


def list_for_admin(exam_id) -> dict:
    exam = Exam.objects.filter(pk=exam_id).first()
    if exam is None:
        raise not_found("Examination not found.")
    rows = Announcement.objects.filter(exam=exam).select_related("created_by").order_by("created_at", "id")
    return {
        "announcements": [
            {**serialize(a), "created_by": a.created_by.public_name if a.created_by else None} for a in rows
        ]
    }
