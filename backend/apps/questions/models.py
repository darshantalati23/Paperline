"""
Question bank.

A ``Question`` separates three concerns:

* **response type** (``type``) and its **definition** (options, matching
  columns, ordering items, numeric fields ...) – what the student sees;
* the **answer key** – typed per response type, never sent to students before
  solutions are released;
* the **grading policy** – a reference to an immutable preset version plus an
  optional per-question parameter override.

Shapes of ``definition``, ``answer_key`` and student response payloads are
documented in docs/ARCHITECTURE.md ("Question types") and validated by
``apps.grading.api``.

Questions are editable drafts. Publishing an examination copies every
question into the immutable examination snapshot (``exams.ExamVersion``), so
later edits never change a published paper. ``revision`` increments on every
save and is recorded in snapshots for future cross-exam analytics.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models


class QuestionType(models.TextChoices):
    MCQ = "mcq", "Single choice (MCQ)"
    MSQ = "msq", "Multiple select (MSQ)"
    TRUE_FALSE = "true_false", "True / False"
    NUMERICAL = "numerical", "Numerical answer"
    TEXT = "text", "Short text"
    MATCHING = "matching", "Matching"
    ORDERING = "ordering", "Ordering"
    MULTI_NUMERICAL = "multi_numerical", "Multiple numerical fields"


class Difficulty(models.TextChoices):
    UNSET = "", "Not set"
    EASY = "easy", "Easy"
    MEDIUM = "medium", "Medium"
    HARD = "hard", "Hard"


class Asset(models.Model):
    """An uploaded image (PNG, JPEG or WebP). Files are private.

    Markdown references assets as ``asset:<uuid>``. Students may fetch an
    asset only when it belongs to a published examination version they are
    attempting (content images), and solution images only after solutions are
    released. See ``apps.questions.views.AssetFileView``.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    file = models.FileField(upload_to="assets/%Y/%m/")
    original_name = models.CharField(max_length=255, blank=True)
    content_type = models.CharField(max_length=32)
    size = models.PositiveIntegerField()
    width = models.PositiveIntegerField(default=0)
    height = models.PositiveIntegerField(default=0)
    sha256 = models.CharField(max_length=64, db_index=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"{self.original_name or self.id} ({self.content_type})"


class PassageGroup(models.Model):
    """Shared passage / data-interpretation stem for several questions.

    Each member question is graded independently. In an examination the
    members of a group are kept together (contiguous, shuffled as one block).
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    external_id = models.CharField(max_length=100, blank=True, db_index=True)
    title = models.CharField(max_length=200, blank=True)
    content_md = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return self.title or str(self.id)


class Question(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Stable author-facing ID (from ZIP imports or typed by an admin). Used for
    # duplicate detection; unique when non-empty.
    external_id = models.CharField(max_length=100, blank=True)
    type = models.CharField(max_length=24, choices=QuestionType.choices)
    title = models.CharField(max_length=200, blank=True, help_text="Short label for lists and the paper tree.")
    content_md = models.TextField(blank=True)
    definition = models.JSONField(default=dict, blank=True)
    answer_key = models.JSONField(default=dict, blank=True)
    solution_md = models.TextField(blank=True)

    preset_version = models.ForeignKey(
        "grading.GradingPresetVersion", null=True, blank=True, on_delete=models.PROTECT, related_name="questions"
    )
    params_override = models.JSONField(null=True, blank=True)

    difficulty = models.CharField(max_length=8, choices=Difficulty.choices, blank=True, default="")
    topics = models.JSONField(default=list, blank=True)
    estimated_time_seconds = models.PositiveIntegerField(null=True, blank=True)
    shuffle_options = models.BooleanField(default=True)
    group = models.ForeignKey(PassageGroup, null=True, blank=True, on_delete=models.SET_NULL, related_name="questions")

    revision = models.PositiveIntegerField(default=1)
    is_archived = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["external_id"],
                condition=~models.Q(external_id=""),
                name="uniq_question_external_id",
            )
        ]

    def __str__(self) -> str:
        return self.title or self.external_id or str(self.id)
