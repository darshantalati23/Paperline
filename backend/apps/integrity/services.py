"""
Event recording and tab-switch accounting.

Design notes (see docs/INTEGRITY.md for the full discussion):

* Events are append-only and always written with the *server* clock
  (``clock.now``); a client-supplied ``client_ts`` is stored beside it for
  diagnostics but is never used to decide anything.
* A "violation" is exactly one hidden period reported by the browser **after**
  the page became visible again. The server never infers violations from
  missing heartbeats, so a page refresh, a crash or a network interruption
  cannot be counted against the student.
"""

from __future__ import annotations

from datetime import datetime

from apps.common import clock

from .models import AttemptEvent, EventKind

# Hard limits that keep the telemetry endpoints cheap and the table small.
MAX_BATCH_EVENTS = 50
MAX_EVENT_PAYLOAD_CHARS = 1000


def record_event(
    attempt,
    kind: str,
    *,
    question_key: str = "",
    section_id: str = "",
    payload: dict | None = None,
    client_ts: datetime | None = None,
    client_event_id: str = "",
    at: datetime | None = None,
) -> AttemptEvent:
    """Append one event. ``at`` overrides the server timestamp (used to cap an
    open question interval at the end of its section window)."""
    return AttemptEvent.objects.create(
        attempt=attempt,
        kind=kind,
        question_key=question_key,
        section_id=section_id,
        payload=payload or {},
        client_ts=client_ts,
        client_event_id=client_event_id,
        server_ts=at or clock.now(),
    )


def hidden_period_event_id(period_id: str) -> str:
    """Stable de-duplication key for one hidden period (``AttemptEvent.client_event_id``)."""
    return f"vis:{period_id}"[:64]


def serialize_event(event: AttemptEvent) -> dict:
    return {
        "id": event.pk,
        "kind": event.kind,
        "question_key": event.question_key,
        "section_id": event.section_id,
        "payload": event.payload,
        "client_ts": event.client_ts.isoformat() if event.client_ts else None,
        "server_ts": event.server_ts.isoformat(),
    }


__all__ = ["EventKind", "record_event", "hidden_period_event_id", "serialize_event", "MAX_BATCH_EVENTS"]
