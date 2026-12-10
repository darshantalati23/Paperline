"""
Administrator operations on running attempts: exceptional pause / resume,
deadline adjustment and bulk force-submit.

All of them lock the attempt row, finalise it first when it is already due
(an overdue attempt is submitted, never revived), write an ``AttemptEvent``
(for analytics) and an ``AuditLog`` entry, and refuse submitted attempts.

Pause semantics
---------------
``pause`` freezes the attempt's clock at ``paused_at`` (deadline checks use
that instant, per-question timers stop, student writes get ``409
attempt_paused``). ``resume`` moves ``deadline_at`` and the not-yet-ended part
of the sectional timetable later by the paused duration. Resuming is not capped
by a hard close (the pause was the administrator's decision); closing the exam
still finalises a paused attempt.

Deadline adjustment
-------------------
``extra_seconds`` (may be negative) or an absolute ``deadline_at``; the result
must lie in the future and, for an exam with a hard close, not beyond
``closes_at``. In sectional exams the last section window moves with it.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from django.db import transaction
from django.utils.dateparse import parse_datetime

from apps.common import clock
from apps.common.errors import ApiError, conflict, not_found, validation_error
from apps.common.models import audit
from apps.exams.models import Exam
from apps.integrity.models import EventKind
from apps.integrity.services import record_event

from . import navigation as nav_rules
from .models import Attempt, AttemptStatus
from .services import _due_reason, _timer_close, force_submit, submit_attempt
from .timing import extend_last_window, parse_timing, shift_windows

MAX_ADJUST_SECONDS = 24 * 3600
MAX_BULK = 500


def _lock(attempt_id) -> Attempt:
    try:
        return (
            Attempt.objects.select_for_update(of=("self",)).select_related("exam_version", "exam").get(pk=attempt_id)
        )
    except (Attempt.DoesNotExist, ValueError, TypeError):
        raise not_found("Attempt not found.")


def _finalise_first(attempt_id) -> None:
    """Commit the finalisation of an overdue attempt *before* the operation's own
    transaction (raising inside a transaction would roll the submission back)."""
    attempt = Attempt.objects.filter(pk=attempt_id).first()
    if attempt is not None and attempt.status == AttemptStatus.IN_PROGRESS:
        reason = _due_reason(attempt, clock.now())
        if reason is not None:
            submit_attempt(attempt, reason)


def _open_attempt(attempt: Attempt, now: datetime) -> Attempt:
    """Refuse a submitted (or, in a race, just-become-due) attempt."""
    if attempt.status == AttemptStatus.SUBMITTED or _due_reason(attempt, now) is not None:
        raise conflict("already_submitted", "This attempt was already submitted.", {"attempt_id": str(attempt.pk)})
    return attempt


def serialize_timing(attempt: Attempt) -> dict:
    iso = lambda v: v.isoformat() if v else None  # noqa: E731
    return {
        "attempt_id": str(attempt.pk),
        "status": attempt.status,
        "number": attempt.number,
        "started_at": iso(attempt.started_at),
        "deadline_at": iso(attempt.deadline_at),
        "extra_seconds": attempt.extra_seconds,
        "paused": attempt.paused_at is not None,
        "paused_at": iso(attempt.paused_at),
        "paused_total_seconds": attempt.paused_total_seconds,
        "section_windows": attempt.section_windows,
    }


def get_timing(attempt_id) -> dict:
    attempt = Attempt.objects.filter(pk=attempt_id).first()
    if attempt is None:
        raise not_found("Attempt not found.")
    events = attempt.events.filter(
        kind__in=[EventKind.ATTEMPT_PAUSED, EventKind.ATTEMPT_UNPAUSED, EventKind.DEADLINE_ADJUSTED]
    ).order_by("server_ts", "id")
    return {
        **serialize_timing(attempt),
        "adjustments": [{"kind": e.kind, "at": e.server_ts.isoformat(), **e.payload} for e in events],
    }


def pause_attempt(attempt_id, actor, reason: str = "") -> dict:
    _finalise_first(attempt_id)
    with transaction.atomic():
        attempt = _open_attempt(_lock(attempt_id), clock.now())
        if attempt.paused_at:
            raise conflict("already_paused", "This attempt is already paused.", {"paused_at": attempt.paused_at.isoformat()})
        now = clock.now()
        snapshot = attempt.exam_version.snapshot
        ctx = nav_rules.build_context(attempt, snapshot)
        open_key = attempt.nav_state.get("open_question")
        if open_key in ctx.meta:
            _timer_close(attempt, ctx, open_key, now)  # stops the question timer; stays the open question
        attempt.paused_at = now
        attempt.save(update_fields=["paused_at", "nav_state"])
        record_event(attempt, EventKind.ATTEMPT_PAUSED, at=now, payload={"reason": reason, "actor_id": getattr(actor, "pk", None)})
        audit(actor, "attempt.pause", "attempt", attempt.pk, exam_id=str(attempt.exam_id), user_id=attempt.user_id, reason=reason)
    return serialize_timing(attempt)


def resume_attempt(attempt_id, actor, reason: str = "") -> dict:
    _finalise_first(attempt_id)
    with transaction.atomic():
        attempt = _lock(attempt_id)
        now = clock.now()
        if attempt.status == AttemptStatus.SUBMITTED:
            raise conflict("already_submitted", "This attempt was already submitted.", {"attempt_id": str(attempt.pk)})
        if not attempt.paused_at:
            raise conflict("not_paused", "This attempt is not paused.")
        if _due_reason(attempt, now) is not None:  # exam closed in the meantime
            raise conflict("already_submitted", "The attempt ended while it was paused.", {"attempt_id": str(attempt.pk)})
        paused_at = attempt.paused_at
        delta = max(timedelta(0), now - paused_at)
        seconds = int(delta.total_seconds())
        if attempt.deadline_at:
            attempt.deadline_at += delta
        if attempt.section_windows:
            attempt.section_windows = shift_windows(attempt.section_windows, paused_at, delta)
        attempt.paused_total_seconds += seconds
        attempt.paused_at = None
        if attempt.nav_state.get("open_question"):
            attempt.nav_state["open_since"] = now.isoformat()
        attempt.last_activity_at = now
        attempt.save(update_fields=["deadline_at", "section_windows", "paused_total_seconds", "paused_at", "nav_state", "last_activity_at"])
        record_event(
            attempt, EventKind.ATTEMPT_UNPAUSED, at=now,
            payload={"reason": reason, "paused_seconds": seconds, "actor_id": getattr(actor, "pk", None),
                     "deadline_at": attempt.deadline_at.isoformat() if attempt.deadline_at else None},
        )
        audit(actor, "attempt.resume", "attempt", attempt.pk, exam_id=str(attempt.exam_id), user_id=attempt.user_id,
              paused_seconds=seconds, reason=reason)
    return serialize_timing(attempt)


def adjust_deadline(attempt_id, actor, *, extra_seconds: int | None = None, deadline_at: datetime | None = None, reason: str = "") -> dict:
    if (extra_seconds is None) == (deadline_at is None):
        raise validation_error("Provide exactly one of extra_seconds or deadline_at.")
    if extra_seconds is not None and not -MAX_ADJUST_SECONDS <= extra_seconds <= MAX_ADJUST_SECONDS:
        raise validation_error("extra_seconds must be within one day.")
    _finalise_first(attempt_id)
    with transaction.atomic():
        attempt = _open_attempt(_lock(attempt_id), clock.now())
        now = clock.now()
        previous = attempt.deadline_at
        if extra_seconds is not None:
            if previous is None:
                raise ApiError("no_deadline", "This attempt has no deadline to move; send deadline_at instead.", 400)
            target = previous + timedelta(seconds=extra_seconds)
        else:
            target = deadline_at
        floor = attempt.paused_at or now
        if target <= floor:
            raise ApiError("deadline_in_past", "The new deadline must be in the future. Use force-submit to end the attempt.", 400)
        cap = parse_timing(attempt.exam_version.snapshot).hard_cap
        if cap is not None and target > cap:
            raise ApiError(
                "beyond_hard_close", "This examination has a hard close; a deadline cannot be moved past it.", 400,
                {"closes_at": cap.isoformat()},
            )
        if attempt.section_windows:
            last_start = parse_datetime(attempt.section_windows[-1]["starts_at"])
            if target <= last_start:
                raise ApiError("deadline_before_section", "The deadline cannot be before the start of the last section.", 400)
            attempt.section_windows = extend_last_window(attempt.section_windows, target)
        attempt.deadline_at = target
        attempt.save(update_fields=["deadline_at", "section_windows"])
        delta = int((target - previous).total_seconds()) if previous else None
        record_event(
            attempt, EventKind.DEADLINE_ADJUSTED, at=now,
            payload={"previous": previous.isoformat() if previous else None, "new": target.isoformat(),
                     "delta_seconds": delta, "reason": reason, "actor_id": getattr(actor, "pk", None)},
        )
        audit(actor, "attempt.adjust_deadline", "attempt", attempt.pk, exam_id=str(attempt.exam_id), user_id=attempt.user_id,
              previous=previous.isoformat() if previous else None, new=target.isoformat(), delta_seconds=delta, reason=reason)
    return serialize_timing(attempt)


def bulk_force_submit(exam_id, attempt_ids: list, actor) -> dict:
    """Force-submit the selected attempts of one examination (each in its own transaction)."""
    if not Exam.objects.filter(pk=exam_id).exists():
        raise not_found("Examination not found.")
    if not isinstance(attempt_ids, list) or not attempt_ids:
        raise validation_error("Provide a non-empty attempt_ids list.")
    ids = list(dict.fromkeys(str(i) for i in attempt_ids))
    if len(ids) > MAX_BULK:
        raise validation_error(f"At most {MAX_BULK} attempts per request.")
    found = {str(a.pk): a for a in Attempt.objects.filter(exam_id=exam_id, pk__in=[i for i in ids if _is_uuid(i)])}
    submitted, skipped = [], []
    for attempt_id in ids:
        attempt = found.get(attempt_id)
        if attempt is None:
            skipped.append({"attempt_id": attempt_id, "reason": "not_found"})
            continue
        try:
            done = force_submit(attempt.pk, actor)
            submitted.append({"attempt_id": str(done.pk), "status": done.status, "submit_reason": done.submit_reason})
        except ApiError as exc:
            skipped.append({"attempt_id": attempt_id, "reason": exc.error_code})
    audit(actor, "exam.force_submit_bulk", "exam", exam_id, requested=len(ids), submitted=len(submitted), skipped=len(skipped))
    return {"submitted": submitted, "skipped": skipped}


def _is_uuid(value: str) -> bool:
    import uuid

    try:
        uuid.UUID(value)
        return True
    except (ValueError, AttributeError):
        return False
