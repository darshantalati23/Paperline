"""
Heartbeats: a bounded foreground-presence signal (docs/V2-CONTRACTS.md section 5).

* Requires the active session token (a superseded window cannot vouch for presence).
* Accepted at most once per ``HEARTBEAT_INTERVAL_SECONDS`` per attempt; excess -> ``429``.
* At most ``MAX_HEARTBEATS_PER_ATTEMPT`` rows are stored per attempt (about 20 hours at one
  per 15 s); beyond that the heartbeat is acknowledged but not stored.
* Never affects grading, deadlines or violation counts.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from apps.attempts.models import Attempt
from apps.attempts.services import check_session, run_locked_write
from apps.common.errors import ApiError

from .announcements import unseen_for_attempt
from .models import AttemptEvent, EventKind
from .services import record_event

HEARTBEAT_INTERVAL_SECONDS = 15
MAX_HEARTBEATS_PER_ATTEMPT = 5000


def record_heartbeat(user, attempt_id, session_token: str | None, data: dict[str, Any]) -> dict:
    def body(attempt: Attempt, now: datetime) -> dict:
        check_session(attempt, session_token)
        key = data.get("question_key") or ""
        if key and key not in attempt.exam_version.snapshot["questions"]:
            raise ApiError("validation_error", "Unknown question in heartbeat.", 400)

        last = (
            AttemptEvent.objects.filter(attempt=attempt, kind=EventKind.HEARTBEAT)
            .order_by("-server_ts", "-id")
            .values_list("server_ts", flat=True)
            .first()
        )
        if last is not None:
            wait = HEARTBEAT_INTERVAL_SECONDS - (now - last).total_seconds()
            if wait > 0:
                raise ApiError(
                    "heartbeat_rate_limited",
                    "Heartbeats are accepted at most once every 15 seconds.",
                    429,
                    {"retry_after_seconds": round(wait, 3)},
                )
        stored = AttemptEvent.objects.filter(attempt=attempt, kind=EventKind.HEARTBEAT).count() < MAX_HEARTBEATS_PER_ATTEMPT
        if stored:
            record_event(
                attempt,
                EventKind.HEARTBEAT,
                question_key=key,
                payload={"visible": bool(data["visible"]), "focused": bool(data["focused"])},
                client_ts=data.get("client_ts"),
                at=now,
            )
        return {
            "ok": True,
            "stored": stored,
            "server_ts": now.isoformat(),
            "next_in_seconds": HEARTBEAT_INTERVAL_SECONDS,
            "announcements": unseen_for_attempt(attempt),
        }

    return run_locked_write(user, attempt_id, body)
