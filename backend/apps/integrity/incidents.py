"""
Incident review for administrators: one list per attempt of everything that may deserve a
second look - tab switches, lost window focus, fullscreen exits, offline periods and
integrity-limit events - with server timestamps.

Incidents are *observations*, never findings of misconduct (docs/INTEGRITY.md): a student's
network, laptop or browser can produce every one of them.
"""

from __future__ import annotations

from collections import defaultdict

from apps.attempts.models import Attempt
from apps.common.errors import not_found
from apps.exams.models import Exam

from .models import AttemptEvent, EventKind

INCIDENT_KINDS = ("violation", "focus", "fullscreen", "offline", "limit")
MAX_INCIDENT_EVENTS = 50_000

_SOURCE_KINDS = [
    EventKind.VISIBILITY_HIDDEN,
    EventKind.FOCUS_LOST,
    EventKind.FOCUS_GAINED,
    EventKind.FULLSCREEN_EXIT,
    EventKind.FULLSCREEN_ENTER,
    EventKind.CLIENT_ONLINE,
    EventKind.INTEGRITY_LIMIT,
]


def exam_incidents(exam_id, *, kind: str | None = None, attempt_id: str | None = None) -> dict:
    from apps.analytics.timeline import OFFLINE_GAP_SECONDS, presence_gaps

    exam = Exam.objects.filter(pk=exam_id).first()
    if exam is None:
        raise not_found("Examination not found.")
    attempts_qs = Attempt.objects.filter(exam=exam).select_related("user").order_by("started_at", "pk")
    if attempt_id:
        attempts_qs = attempts_qs.filter(pk=attempt_id)
    attempts = list(attempts_qs)
    ids = [a.pk for a in attempts]

    by_attempt: dict = defaultdict(list)
    rows = AttemptEvent.objects.filter(attempt_id__in=ids, kind__in=_SOURCE_KINDS).order_by("attempt_id", "server_ts", "id").values_list(
        "attempt_id", "kind", "question_key", "server_ts", "payload"
    )[:MAX_INCIDENT_EVENTS]
    for aid, k, qkey, ts, payload in rows:
        by_attempt[aid].append((k, qkey, ts, payload or {}))

    # Heartbeat gaps (silence) need every presence signal; only fetch timestamps.
    signals: dict = defaultdict(list)
    has_heartbeat: set = set()
    for aid, ts, k in (
        AttemptEvent.objects.filter(attempt_id__in=ids).order_by("attempt_id", "server_ts").values_list("attempt_id", "server_ts", "kind")[:MAX_INCIDENT_EVENTS * 4]
    ):
        signals[aid].append(ts)
        if k == EventKind.HEARTBEAT:
            has_heartbeat.add(aid)

    out = []
    totals = defaultdict(int)
    for a in attempts:
        items: list[dict] = []
        open_focus = None
        for k, qkey, ts, payload in by_attempt.get(a.pk, []):
            if k == EventKind.VISIBILITY_HIDDEN:
                items.append(
                    {
                        "kind": "violation",
                        "type": "tab_hidden",
                        "at": ts.isoformat(),
                        "duration_seconds": round((payload.get("duration_ms") or 0) / 1000.0, 3),
                        "question_key": qkey,
                    }
                )
            elif k == EventKind.FOCUS_LOST:
                open_focus = ts
            elif k == EventKind.FOCUS_GAINED and open_focus is not None:
                items.append(
                    {"kind": "focus", "type": "focus_lost", "at": open_focus.isoformat(), "duration_seconds": round((ts - open_focus).total_seconds(), 3), "question_key": qkey}
                )
                open_focus = None
            elif k == EventKind.FULLSCREEN_EXIT:
                items.append({"kind": "fullscreen", "type": "fullscreen_exit", "at": ts.isoformat(), "duration_seconds": None, "question_key": qkey})
            elif k == EventKind.CLIENT_ONLINE and payload.get("offline_ms"):
                items.append(
                    {"kind": "offline", "type": "client_reported_offline", "at": ts.isoformat(), "duration_seconds": round(payload["offline_ms"] / 1000.0, 3), "question_key": qkey}
                )
            elif k == EventKind.INTEGRITY_LIMIT:
                items.append({"kind": "limit", "type": "integrity_limit", "at": ts.isoformat(), "duration_seconds": None, "question_key": qkey, "detail": payload})
        if a.pk in has_heartbeat:
            end = a.submitted_at or a.last_activity_at
            for g0, g1 in presence_gaps(signals[a.pk], a.started_at, end):
                items.append(
                    {
                        "kind": "offline",
                        "type": "silence",
                        "at": g0.isoformat(),
                        "duration_seconds": round((g1 - g0).total_seconds(), 3),
                        "question_key": "",
                        "detail": f"No heartbeat or event for more than {OFFLINE_GAP_SECONDS} s.",
                    }
                )
        if kind:
            items = [i for i in items if i["kind"] == kind]
        items.sort(key=lambda i: i["at"])
        counts = {k: sum(1 for i in items if i["kind"] == k) for k in INCIDENT_KINDS}
        for k, v in counts.items():
            totals[k] += v
        if attempt_id or items:
            out.append(
                {
                    "attempt_id": str(a.pk),
                    "student": {"id": a.user_id, "username": a.user.username, "display_name": a.user.public_name},
                    "status": a.status,
                    "violation_count": a.violation_count,
                    "counts": counts,
                    "incidents": items,
                }
            )
    return {
        "exam": {"id": str(exam.pk), "title": exam.title},
        "note": "Observations from browser telemetry, which is not tamper-proof. They are not findings of misconduct.",
        "totals": {k: totals[k] for k in INCIDENT_KINDS},
        "attempts": out,
    }
