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

import json
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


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


class Verification(models.TextChoices):
    """Academic verification state (a human has checked the answer key and solution)."""

    UNVERIFIED = "unverified", "Unverified"
    VERIFIED = "verified", "Verified"
    NEEDS_REVIEW = "needs_review", "Needs review"


class QuestionSource(models.TextChoices):
    MANUAL = "manual", "Written in the builder"
    IMPORT = "import", "ZIP import"
    AI_IMPORT = "ai_import", "ZIP import (AI generated)"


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

    # Academic verification (see docs/V2-CONTRACTS.md and docs/api/authoring.md).
    # Hand-written questions start ``verified`` (attested by their author).
    # Editing the content, answer key or solution of a verified *imported or
    # AI-imported* question resets it to ``needs_review``.
    verification_status = models.CharField(
        max_length=16, choices=Verification.choices, default=Verification.UNVERIFIED, db_index=True
    )
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    verification_note = models.TextField(blank=True, max_length=2000)
    source = models.CharField(max_length=12, choices=QuestionSource.choices, default=QuestionSource.MANUAL, db_index=True)
    # Derived on every save (``refresh_derived``): used for duplicate detection and filters.
    content_fingerprint = models.CharField(max_length=64, blank=True, db_index=True, editable=False)
    has_image = models.BooleanField(default=False, editable=False)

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

    # --- verification reset on content edits ------------------------------------------------
    CONTENT_FIELDS = ("type", "content_md", "definition", "answer_key", "solution_md")

    @classmethod
    def from_db(cls, db, field_names, values):
        instance = super().from_db(db, field_names, values)
        instance._content_snapshot = instance._snapshot_content() if set(cls.CONTENT_FIELDS) <= set(instance.__dict__) else None
        return instance

    def _snapshot_content(self) -> str:
        return json.dumps([getattr(self, f) for f in self.CONTENT_FIELDS], sort_keys=True, default=str)

    def refresh_derived(self) -> None:
        from .fingerprint import fingerprint_question, question_has_image

        self.content_fingerprint = fingerprint_question(self)
        self.has_image = question_has_image(self)

    def save(self, *args, **kwargs):
        self.refresh_derived()
        extra = {"content_fingerprint", "has_image"}
        before = getattr(self, "_content_snapshot", None)
        self.verification_was_reset = False
        if self._state.adding and self.source == QuestionSource.MANUAL and self.verification_status == Verification.UNVERIFIED:
            # A question written by hand in the studio is attested by its author.
            # Academic verification is aimed at imported / AI-generated content.
            self.verification_status = Verification.VERIFIED
            self.verified_by_id = self.verified_by_id or self.created_by_id
            self.verified_at = self.verified_at or timezone.now()
        if (
            not self._state.adding
            and self.source != QuestionSource.MANUAL  # authors editing their own questions are not reset
            and before is not None
            and self.verification_status == Verification.VERIFIED
            and self._snapshot_content() != before
        ):
            # An academically verified question whose text, key or solution changed must be checked again.
            self.verification_status = Verification.NEEDS_REVIEW
            self.verification_was_reset = True
            extra.add("verification_status")
        update_fields = kwargs.get("update_fields")
        if update_fields is not None:
            kwargs["update_fields"] = {*update_fields, *extra}
        super().save(*args, **kwargs)
        if set(self.CONTENT_FIELDS) <= set(self.__dict__):
            self._content_snapshot = self._snapshot_content()

    def __str__(self) -> str:
        return self.title or self.external_id or str(self.id)
