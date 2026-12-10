"""
Examination attempts and saved responses.

An attempt is bound to one immutable ``ExamVersion``. Everything that
decides what a student may do — deadlines, section windows, per-attempt
ordering, navigation state — is computed and stored on the server when the
attempt starts, and re-checked on every write.

Attempt state machine::

    in_progress ──(student submit | deadline passed | admin force | integrity limit | exam closed)──▶ submitted

Submission is idempotent and performed under a row lock
(``select_for_update``); grading runs once, inside the same transaction.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models


class AttemptStatus(models.TextChoices):
    IN_PROGRESS = "in_progress", "In progress"
    SUBMITTED = "submitted", "Submitted"


class SubmitReason(models.TextChoices):
    MANUAL = "manual", "Submitted by student"
    EXPIRED = "expired", "Time expired"
    FORCED = "forced", "Force-submitted by administrator"
    INTEGRITY = "integrity", "Tab-switch limit exceeded"
    EXAM_CLOSED = "exam_closed", "Examination closed"


class Attempt(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    exam = models.ForeignKey("exams.Exam", on_delete=models.CASCADE, related_name="attempts")
    exam_version = models.ForeignKey("exams.ExamVersion", on_delete=models.PROTECT, related_name="attempts")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="attempts")

    # 1-based attempt number per (exam, user); retakes increase it.
    number = models.PositiveIntegerField(default=1)

    status = models.CharField(max_length=16, choices=AttemptStatus.choices, default=AttemptStatus.IN_PROGRESS)
    submit_reason = models.CharField(max_length=16, choices=SubmitReason.choices, blank=True)

    acknowledged_at = models.DateTimeField()
    started_at = models.DateTimeField()
    # None for untimed practice attempts without a closing time.
    deadline_at = models.DateTimeField(null=True, blank=True)
    submitted_at = models.DateTimeField(null=True, blank=True)
    # Seconds granted by an accommodation when the attempt started.
    extra_seconds = models.PositiveIntegerField(default=0)
    # Exceptional pause: set while paused; the clock is frozen at this instant.
    paused_at = models.DateTimeField(null=True, blank=True)
    paused_total_seconds = models.PositiveIntegerField(default=0)

    # [{"section_id": ..., "starts_at": iso, "ends_at": iso}] for sectional timing.
    section_windows = models.JSONField(default=list, blank=True)
    # Exact per-attempt presentation order generated at start (see services.ordering).
    ordering = models.JSONField(default=dict)
    # Navigation state: current question, highest reached index, locked/finished sections.
    nav_state = models.JSONField(default=dict)

    # Single active editing session. Writes carrying another token are rejected
    # with `session_superseded` until the student explicitly takes over.
    session_token = models.CharField(max_length=64)
    session_started_at = models.DateTimeField()
    last_activity_at = models.DateTimeField()

    violation_count = models.PositiveIntegerField(default=0)
    receipt_code = models.CharField(max_length=16, blank=True)

    # Filled once by grading at submission.
    graded_at = models.DateTimeField(null=True, blank=True)
    total_score = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    total_score_exact = models.CharField(max_length=64, blank=True)  # exact fraction, e.g. "263/3"
    max_score = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)

    class Meta:
        ordering = ["-started_at"]
        constraints = [
            models.UniqueConstraint(fields=["exam", "user", "number"], name="uniq_attempt_number"),
            # At most one running attempt per (exam, user).
            models.UniqueConstraint(
                fields=["exam", "user"],
                condition=models.Q(status="in_progress"),
                name="uniq_active_attempt",
            ),
        ]
        indexes = [models.Index(fields=["exam", "status"])]

    def __str__(self) -> str:
        return f"Attempt {self.id} ({self.user_id}, {self.status})"


class Response(models.Model):
    """The latest saved state of one question within an attempt.

    Status is represented by independent properties (``visited``,
    ``payload is not None``, ``marked_for_review``, ``locked``) from which
    the palette state is derived.
    """

    attempt = models.ForeignKey(Attempt, on_delete=models.CASCADE, related_name="responses")
    question_key = models.CharField(max_length=64)  # question id inside the snapshot
    payload = models.JSONField(null=True, blank=True)  # None = no answer
    marked_for_review = models.BooleanField(default=False)
    visited = models.BooleanField(default=False)
    locked = models.BooleanField(default=False)  # committed answer (lock-on-commit policy)
    revision = models.PositiveIntegerField(default=0)
    last_op_id = models.CharField(max_length=64, blank=True)  # idempotency of retried writes
    first_visited_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["attempt", "question_key"], name="uniq_response_per_question"),
        ]
