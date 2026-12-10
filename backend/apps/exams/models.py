"""
Examinations: editable drafts and immutable published versions.

Draft structure (editable, relational)::

    Exam
     └─ SectionNode (kind=section, parent=None)          ordered
         ├─ ExamItem (question placed directly in a section)
         └─ SectionNode (kind=subsection, parent=section) ordered
             └─ ExamItem

``SectionNode`` is a composite: sections and subsections share one table and
one interface. Depth is limited to two levels. Within a section, direct
questions are presented before its subsections.

Publishing validates the draft and freezes it into an ``ExamVersion`` whose
``snapshot`` contains *everything* needed to run and grade attempts
(questions, answer keys, resolved grading parameters, policies). Attempts
reference the version, never the mutable draft.

State machine (``Exam.status``)::

    draft ──publish──▶ published ──close──▶ closed
      ▲                   │
      └──(re-publish allowed only while no attempt exists)
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models


class ExamStatus(models.TextChoices):
    DRAFT = "draft", "Draft"
    PUBLISHED = "published", "Published"
    CLOSED = "closed", "Closed"


class TimingMode(models.TextChoices):
    UNTIMED = "untimed", "Untimed practice"
    GLOBAL = "global", "Global synchronised start"
    WINDOW = "window", "Individual countdown within a window"
    INDIVIDUAL = "individual", "Individual duration, latest start time"


class Exam(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    instructions_md = models.TextField(blank=True)
    # Built-in template key, or ``user:<uuid>`` for a user-defined template.
    template_key = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=16, choices=ExamStatus.choices, default=ExamStatus.DRAFT)

    # --- Timing (authoritative values are UTC) ---------------------------
    timing_mode = models.CharField(max_length=16, choices=TimingMode.choices, default=TimingMode.WINDOW)
    duration_seconds = models.PositiveIntegerField(null=True, blank=True)
    opens_at = models.DateTimeField(null=True, blank=True)
    closes_at = models.DateTimeField(null=True, blank=True)
    # GLOBAL mode: students may start until opens_at + late_entry_seconds.
    late_entry_seconds = models.PositiveIntegerField(null=True, blank=True)
    # INDIVIDUAL mode: the last moment an attempt may begin.
    latest_start_at = models.DateTimeField(null=True, blank=True)
    # WINDOW mode: allow a start whose full duration no longer fits before closes_at.
    allow_shortened_attempts = models.BooleanField(default=False)
    # Top-level sections have their own fixed, sequential time windows.
    sectional_timing = models.BooleanField(default=False)
    # Hard close: no attempt (including accommodations and retakes) may run past
    # ``closes_at``. Without it ``closes_at`` only limits when attempts may start
    # (window mode also truncates the attempt, as in V1).
    hard_close = models.BooleanField(default=False)

    # Navigation, shuffling, integrity, warnings, calculator ... validated by
    # ``apps.exams.policies.ExamPolicies`` (pydantic).
    policies = models.JSONField(default=dict, blank=True)

    published_version = models.ForeignKey(
        "ExamVersion", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    published_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    # Result release is controlled independently for scores and solutions.
    scores_released_at = models.DateTimeField(null=True, blank=True)
    solutions_released_at = models.DateTimeField(null=True, blank=True)

    # Incremented by every draft mutation; used by the builder's autosave to
    # detect concurrent edits from two admin tabs.
    draft_revision = models.PositiveIntegerField(default=1)

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self) -> str:
        return self.title


class NodeKind(models.TextChoices):
    SECTION = "section", "Section"
    SUBSECTION = "subsection", "Subsection"


class SectionNode(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="nodes")
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.CASCADE, related_name="children")
    kind = models.CharField(max_length=16, choices=NodeKind.choices)
    external_id = models.CharField(max_length=100, blank=True)
    title = models.CharField(max_length=200)
    instructions_md = models.TextField(blank=True)
    order = models.PositiveIntegerField(default=0)
    # Only meaningful for top-level sections when Exam.sectional_timing is on.
    duration_seconds = models.PositiveIntegerField(null=True, blank=True)
    # Per-node shuffle opt-outs, e.g. {"questions": false}.
    settings = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["order", "title"]

    def __str__(self) -> str:
        return f"{self.kind}: {self.title}"


class ExamItem(models.Model):
    """Placement of a bank question inside a section or subsection."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="items")
    node = models.ForeignKey(SectionNode, on_delete=models.CASCADE, related_name="items")
    question = models.ForeignKey("questions.Question", on_delete=models.PROTECT, related_name="placements")
    order = models.PositiveIntegerField(default=0)
    # Keep this question at its authored position when questions are shuffled.
    pin_position = models.BooleanField(default=False)
    # Items of one node that share a non-empty variant key are alternatives:
    # exactly one is delivered per attempt (see apps.attempts.ordering).
    variant_key = models.CharField(max_length=64, blank=True, default="")

    class Meta:
        ordering = ["order"]
        constraints = [
            models.UniqueConstraint(fields=["exam", "question"], name="uniq_question_per_exam"),
        ]


class ExamVersion(models.Model):
    """Immutable published snapshot of an examination (see snapshot schema in ARCHITECTURE.md)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="versions")
    version = models.PositiveIntegerField()
    snapshot = models.JSONField()
    content_hash = models.CharField(max_length=64)
    published_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    published_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["exam", "version"]
        constraints = [models.UniqueConstraint(fields=["exam", "version"], name="uniq_exam_version")]

    def save(self, *args, **kwargs):
        if self.pk is not None and not self._state.adding:
            raise RuntimeError("Published examination versions are immutable.")
        super().save(*args, **kwargs)


class Accommodation(models.Model):
    """Extra time granted to one student for one examination.

    Applied to attempts started *after* it exists (``Attempt.extra_seconds``
    stores what was actually granted). It never moves a deadline past
    ``closes_at`` when the exam has a hard close.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    exam = models.ForeignKey(Exam, on_delete=models.CASCADE, related_name="accommodations")
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="accommodations")
    extra_seconds = models.PositiveIntegerField(default=0)
    note = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [models.UniqueConstraint(fields=["exam", "user"], name="uniq_accommodation_per_student")]


class ExamTemplate(models.Model):
    """A user-defined, reusable exam structure (sections, node policies, exam
    policies, timing defaults). Never contains questions or dates."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=120)
    description = models.CharField(max_length=500, blank=True)
    payload = models.JSONField(default=dict)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "-created_at"]
