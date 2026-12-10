"""
Administrator monitoring (HTTP polling; the console polls every few seconds).

Reading the monitor performs lazy expiry first, so overdue attempts are shown
as submitted instead of "in progress" even if the sweep command is not running.
"""

from __future__ import annotations

from django.db.models import Count, OuterRef, Q, Subquery

from apps.attempts.models import Attempt, AttemptStatus
from apps.attempts.ordering import section_of_question
from apps.attempts.services import finalize_overdue
from apps.common import clock
from apps.common.errors import not_found, validation_error
from apps.exams.models import Exam, ExamVersion

from .models import AttemptEvent, EventKind
from .services import serialize_event  # re-exported for the views

__all__ = ["exam_monitor", "serialize_event", "connection_state"]

# A heartbeat older than this means the console is not reaching the server (docs/v2/analytics.md).
OFFLINE_AFTER_SECONDS = 45
# No saved answer / navigation for this long while heartbeats continue -> "idle".
IDLE_AFTER_SECONDS = 300
STATUS_TOKENS = {"in_progress", "submitted", "online", "idle", "offline", "unknown", "violations", "grading_issue", "paused"}


def connection_state(attempt_status: str, now, last_heartbeat_at, hb_payload: dict | None, last_activity_at) -> dict:
    """``online | idle | offline | unknown`` from the latest heartbeat age.

    * unknown: not in progress, or no heartbeat ever received (older console / not yet sent);
    * offline: latest heartbeat older than 45 s;
    * idle:    heartbeat fresh but the page is hidden/unfocused, or no activity for 5 minutes;
    * online:  heartbeat fresh, page visible and focused.
    """
    base = {"state": "unknown", "last_heartbeat_at": _iso(last_heartbeat_at), "heartbeat_age_seconds": None, "visible": None, "focused": None}
    if attempt_status != AttemptStatus.IN_PROGRESS or last_heartbeat_at is None:
        return base
    age = (now - last_heartbeat_at).total_seconds()
    base["heartbeat_age_seconds"] = round(age, 3)
    payload = hb_payload or {}
    base["visible"], base["focused"] = payload.get("visible"), payload.get("focused")
    if age > OFFLINE_AFTER_SECONDS:
        base["state"] = "offline"
    elif payload.get("visible") is False or payload.get("focused") is False:
        base["state"] = "idle"
    elif last_activity_at is not None and (now - last_activity_at).total_seconds() > IDLE_AFTER_SECONDS:
        base["state"] = "idle"
    else:
        base["state"] = "online"
    return base


def _iso(value):
    return value.isoformat() if value else None


def exam_monitor(exam_id, *, status_filter: str = "") -> dict:
    exam = Exam.objects.filter(pk=exam_id).first()
    if exam is None:
        raise not_found("Examination not found.")
    finalize_overdue(exam)
    tokens = {t.strip() for t in (status_filter or "").split(",") if t.strip()}
    unknown = tokens - STATUS_TOKENS
    if unknown:
        raise validation_error("Unknown status filter.", {"allowed": sorted(STATUS_TOKENS), "unknown": sorted(unknown)})
    now = clock.now()
    grading_map = _grading_map(exam)

    versions = {v.pk: v.snapshot for v in ExamVersion.objects.filter(exam=exam)}
    attempts = (
        Attempt.objects.filter(exam=exam)
        .select_related("user")
        .annotate(
            answered_count=Count("responses", filter=Q(responses__payload__isnull=False)),
            marked_count=Count("responses", filter=Q(responses__marked_for_review=True)),
            hb_ts=Subquery(_latest(EventKind.HEARTBEAT).values("server_ts")[:1]),
            hb_payload=Subquery(_latest(EventKind.HEARTBEAT).values("payload")[:1]),
            paused_ts=Subquery(_latest(EventKind.ATTEMPT_PAUSED).values("server_ts")[:1]),
            unpaused_ts=Subquery(_latest(EventKind.ATTEMPT_UNPAUSED).values("server_ts")[:1]),
        )
        .order_by("started_at", "pk")
    )
    rows = []
    for a in attempts:
        paused = a.status == AttemptStatus.IN_PROGRESS and a.paused_ts is not None and (a.unpaused_ts is None or a.unpaused_ts < a.paused_ts)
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
                "paused": paused,
                "connection": connection_state(a.status, now, a.hb_ts, a.hb_payload, a.last_activity_at),
                "last_heartbeat_at": _iso(a.hb_ts),
                "grading": _grading(grading_map, a),
            }
        )
    counts_all = {
        "attempts": len(rows),
        "in_progress": sum(1 for r in rows if r["status"] == AttemptStatus.IN_PROGRESS),
        "with_violations": sum(1 for r in rows if r["violation_count"] > 0),
        "grading_issues": sum(1 for r in rows if r["grading"] and r["grading"]["status"] in ("error", "pending")),
        "by_connection": {s: sum(1 for r in rows if r["connection"]["state"] == s) for s in ("online", "idle", "offline", "unknown")},
    }
    if tokens:
        rows = [r for r in rows if _matches(r, tokens)]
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
        "counts_unfiltered": counts_all,
        "filter": sorted(tokens),
        "attempts": rows,
    }


def _latest(kind: str):
    return AttemptEvent.objects.filter(attempt=OuterRef("pk"), kind=kind).order_by("-server_ts", "-id")


def _matches(row: dict, tokens: set[str]) -> bool:
    """A row matches when it satisfies any requested token (status, connection state or flag)."""
    return any(
        (t == row["status"])
        or (t == row["connection"]["state"])
        or (t == "violations" and row["violation_count"] > 0)
        or (t == "paused" and row["paused"])
        or (t == "grading_issue" and row["grading"] is not None and row["grading"]["status"] in ("error", "pending"))
        for t in tokens
    )


def _grading_map(exam):
    """attempt id -> grading status in one query, from the results module's ``AttemptGrading``;
    None when the results module has no such model (V1). Attempts without a record are
    ``graded`` when they carry a score and ``pending`` otherwise."""
    try:
        from apps.results.models import AttemptGrading
    except ImportError:
        return None
    return dict(AttemptGrading.objects.filter(attempt__exam=exam).values_list("attempt_id", "status"))


def _grading(statuses, attempt):
    """``{"status": pending|graded|error}`` for a submitted attempt, else None."""
    if statuses is None or attempt.status != AttemptStatus.SUBMITTED:
        return None
    status = statuses.get(attempt.pk) or ("graded" if attempt.graded_at else "pending")
    return {"status": status}
