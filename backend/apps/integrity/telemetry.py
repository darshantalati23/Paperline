"""
Student-facing telemetry: client-safe events and tab-switch (hidden period) accounting.

What counts as a violation
--------------------------
Exactly one *completed hidden period*: the browser reports it only after the
page is visible again (``POST visibility``). The server never counts missing
heartbeats, reloads or offline time, so refreshes and network interruptions
cannot be held against a student. Each period carries a client-generated
``period_id``; a retried report is recognised and not counted twice.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from apps.attempts.models import Attempt, SubmitReason
from apps.attempts.services import check_session, run_locked_write, submit_attempt
from apps.common.errors import ApiError

from .models import AttemptEvent, EventKind
from .services import MAX_BATCH_EVENTS, hidden_period_event_id, record_event


def record_client_events(user, attempt_id, events: list[dict[str, Any]]) -> dict:
    """Store a batch of client-safe events, skipping ids that were already stored.

    No session token is required: these events do not influence the attempt."""
    if len(events) > MAX_BATCH_EVENTS:
        raise ApiError("batch_too_large", f"At most {MAX_BATCH_EVENTS} events per request.", 413)

    def body(attempt: Attempt, now: datetime) -> dict:
        questions = attempt.exam_version.snapshot["questions"]
        wanted: dict[str, dict] = {}
        for ev in events:
            if ev.get("question_key") and ev["question_key"] not in questions:
                raise ApiError("validation_error", "Unknown question in event.", 400)
            wanted.setdefault(f"ev:{ev['id']}", ev)
        seen = set(
            AttemptEvent.objects.filter(attempt=attempt, client_event_id__in=list(wanted)).values_list("client_event_id", flat=True)
        )
        accepted = 0
        for event_id, ev in wanted.items():
            if event_id in seen:
                continue
            record_event(
                attempt,
                ev["kind"],
                question_key=ev.get("question_key", ""),
                payload=ev.get("payload") or {},
                client_ts=ev.get("client_ts"),
                client_event_id=event_id,
                at=now,
            )
            accepted += 1
        return {"accepted": accepted, "duplicates": len(events) - accepted}

    return run_locked_write(user, attempt_id, body)


def report_hidden_period(user, attempt_id, session_token: str | None, data: dict[str, Any]) -> dict:
    """Count one hidden period and apply the examination's integrity policy."""

    def body(attempt: Attempt, now: datetime) -> dict:
        check_session(attempt, session_token)
        policy = attempt.exam_version.snapshot["policies"]["integrity"]
        limit = policy["tab_switch_limit"]
        event_id = hidden_period_event_id(data["period_id"])
        if AttemptEvent.objects.filter(attempt=attempt, client_event_id=event_id).exists():
            return _verdict(attempt, limit, "none", duplicate=True)

        record_event(
            attempt,
            EventKind.VISIBILITY_HIDDEN,
            question_key=attempt.nav_state.get("open_question") or "",
            payload={
                "period_id": data["period_id"],
                "hidden_at": data["hidden_at"].isoformat(),
                "visible_at": data["visible_at"].isoformat(),
                "duration_ms": data["duration_ms"],
            },
            client_ts=data["hidden_at"],
            client_event_id=event_id,
            at=now,
        )
        attempt.violation_count += 1
        attempt.last_activity_at = now
        attempt.save(update_fields=["violation_count", "last_activity_at"])

        action = "warn"
        if attempt.violation_count > limit:
            if attempt.violation_count == limit + 1:
                record_event(
                    attempt,
                    EventKind.INTEGRITY_LIMIT,
                    payload={"limit": limit, "count": attempt.violation_count, "on_exceed": policy["on_exceed"]},
                    at=now,
                )
            if policy["on_exceed"] == "auto_submit":
                submit_attempt(attempt, SubmitReason.INTEGRITY)
                action = "auto_submitted"
        return _verdict(attempt, limit, action)

    return run_locked_write(user, attempt_id, body)


def _verdict(attempt: Attempt, limit: int, action: str, duplicate: bool = False) -> dict:
    count = attempt.violation_count
    return {
        "violation_count": count,
        "limit": limit,
        "remaining": max(0, limit - count),
        "exceeded": count > limit,
        "action": action,
        "duplicate": duplicate,
    }
