"""
Append-only attempt telemetry.

Events capture enough timing to support later analytics (question entry/exit,
response and review changes, section transitions, visibility changes,
submission and expiry) without recording keystrokes, screen contents or
other unnecessary personal data.

Browser telemetry is *not* tamper-proof: a determined student can suppress
or fake these events. Paperline treats them as a deterrent and an audit aid,
never as proof of misconduct. See docs/INTEGRITY.md.
"""

from __future__ import annotations

from django.db import models

from apps.common import clock
from apps.common.models import AppendOnlyModel


def _server_now():
    """Default for ``server_ts``: goes through ``clock.now`` so tests can move time."""
    return clock.now()


class EventKind(models.TextChoices):
    ATTEMPT_STARTED = "attempt_started"
    ATTEMPT_RESUMED = "attempt_resumed"
    SESSION_TAKEOVER = "session_takeover"
    QUESTION_ENTER = "question_enter"
    QUESTION_EXIT = "question_exit"
    RESPONSE_CHANGED = "response_changed"
    RESPONSE_CLEARED = "response_cleared"
    REVIEW_CHANGED = "review_changed"
    ANSWER_LOCKED = "answer_locked"
    SECTION_ENTER = "section_enter"
    SECTION_FINISHED = "section_finished"
    VISIBILITY_HIDDEN = "visibility_hidden"  # one event per continuous hidden period
    INTEGRITY_LIMIT = "integrity_limit"
    SUBMITTED = "submitted"
    EXPIRED = "expired"
    FORCE_SUBMITTED = "force_submitted"
    CLIENT_OFFLINE = "client_offline"
    CLIENT_ONLINE = "client_online"
    INSTRUCTIONS_OPENED = "instructions_opened"
    CALCULATOR_OPENED = "calculator_opened"
    # --- V2 (docs/V2-CONTRACTS.md) ---------------------------------------
    HEARTBEAT = "heartbeat"  # bounded foreground presence signal (max 1 / 15 s)
    INSTRUCTIONS_CLOSED = "instructions_closed"
    CALCULATOR_CLOSED = "calculator_closed"
    FOCUS_LOST = "focus_lost"
    FOCUS_GAINED = "focus_gained"
    FULLSCREEN_EXIT = "fullscreen_exit"
    FULLSCREEN_ENTER = "fullscreen_enter"
    ATTEMPT_PAUSED = "attempt_paused"
    ATTEMPT_UNPAUSED = "attempt_unpaused"
    DEADLINE_ADJUSTED = "deadline_adjusted"
    SECTIONS_SELECTED = "sections_selected"
    QUESTION_TIMER_EXPIRED = "question_timer_expired"
    ANNOUNCEMENT_SEEN = "announcement_seen"


# Kinds a browser may report through POST attempts/{id}/events. Everything
# else is written by the server only, so a client cannot forge e.g. a
# "submitted" or "question_enter" event.
CLIENT_SAFE_KINDS = frozenset(
    {
        EventKind.CLIENT_OFFLINE,
        EventKind.CLIENT_ONLINE,
        EventKind.INSTRUCTIONS_OPENED,
        EventKind.CALCULATOR_OPENED,
        # V2: focus / fullscreen / overlay / announcement signals (docs/V2-CONTRACTS.md §5).
        EventKind.INSTRUCTIONS_CLOSED,
        EventKind.CALCULATOR_CLOSED,
        EventKind.FOCUS_LOST,
        EventKind.FOCUS_GAINED,
        EventKind.FULLSCREEN_EXIT,
        EventKind.FULLSCREEN_ENTER,
        EventKind.ANNOUNCEMENT_SEEN,
    }
)


class AttemptEvent(AppendOnlyModel):
    attempt = models.ForeignKey("attempts.Attempt", on_delete=models.CASCADE, related_name="events")
    kind = models.CharField(max_length=32, choices=EventKind.choices)
    question_key = models.CharField(max_length=64, blank=True)
    section_id = models.CharField(max_length=64, blank=True)
    payload = models.JSONField(default=dict, blank=True)
    client_ts = models.DateTimeField(null=True, blank=True)
    server_ts = models.DateTimeField(default=_server_now, db_index=True)
    # Client-generated id used to de-duplicate retried batches and repeated
    # visibility reports for the same hidden period.
    client_event_id = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["server_ts", "id"]
        indexes = [models.Index(fields=["attempt", "kind"])]
        constraints = [
            models.UniqueConstraint(
                fields=["attempt", "client_event_id"],
                condition=~models.Q(client_event_id=""),
                name="uniq_client_event_per_attempt",
            )
        ]


class Announcement(AppendOnlyModel):
    """A message an administrator sends to everybody sitting an examination.

    Append-only: an announcement is never edited or withdrawn, so the record of
    what students were told stays truthful. Students receive announcements
    created at or after the start of their attempt."""

    exam = models.ForeignKey("exams.Exam", on_delete=models.CASCADE, related_name="announcements")
    message = models.CharField(max_length=500)
    created_by = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(default=_server_now, db_index=True)

    class Meta:
        ordering = ["created_at", "id"]
        indexes = [models.Index(fields=["exam", "created_at"])]
