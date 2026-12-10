"""
Personal learning data: the mistake notebook and formative practice sessions.

Nothing here affects competitive attempts, grades, ranks or cohorts. Entries
are created only from a student's *own* submitted attempts, and answer keys or
solutions are shown only when the examination's release rules already allow
that student to see them (see ``apps.learning.services.answers_visible``).
"""

from __future__ import annotations

from django.conf import settings
from django.db import models


class EntryReason(models.TextChoices):
    INCORRECT = "incorrect", "Incorrect"
    PARTIAL = "partial", "Partially correct"
    UNANSWERED_HIGH_TIME = "unanswered_high_time", "Unanswered after a long look"
    BOOKMARK = "bookmark", "Bookmarked"


class EntryStatus(models.TextChoices):
    OPEN = "open", "Still practising"
    MASTERED = "mastered", "Mastered"


class NotebookEntry(models.Model):
    """One question from one of the student's attempts, kept for revision."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notebook_entries")
    attempt = models.ForeignKey("attempts.Attempt", on_delete=models.CASCADE, related_name="+")
    question_key = models.CharField(max_length=64)
    # The bank question id from the snapshot; lets us count recurring mistakes
    # on the same question across different papers and attempts.
    question_id = models.CharField(max_length=64, db_index=True)
    reason = models.CharField(max_length=24, choices=EntryReason.choices)
    status = models.CharField(max_length=12, choices=EntryStatus.choices, default=EntryStatus.OPEN)
    bookmarked = models.BooleanField(default=False)
    note = models.TextField(blank=True, max_length=5000)
    tags = models.JSONField(default=list, blank=True)
    mastered_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["user", "attempt", "question_key"], name="uniq_notebook_entry"),
        ]
        indexes = [models.Index(fields=["user", "status"])]


class PracticeSession(models.Model):
    """A formative set of questions drawn from the student's own notebook.

    ``items`` = [{"entry_id", "attempt_id", "question_key"}]; ``answers`` =
    {question_ref: {"payload", "score", "max_score", "classification", ...}}.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="practice_sessions")
    title = models.CharField(max_length=200)
    source = models.CharField(max_length=16, default="mistakes")  # mistakes | topics | selection
    items = models.JSONField(default=list)
    answers = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
