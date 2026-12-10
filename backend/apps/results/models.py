"""
Results module data model (design: docs/v2/results.md).

* ``QuestionResult`` - the *current* per-question rows of an attempt (what every
  analytics query reads). Updated in place by (re)grading.
* ``GradeRun`` / ``QuestionResultRevision`` / ``AttemptGradeRevision`` - the
  immutable history: every grading, retry or regrade writes a full snapshot of
  the attempt's rows under a run. Revisions are append-only and never deleted.
* ``AttemptGrading`` - per-attempt grading status (``pending|graded|error``) and
  a pointer to the run that produced the current rows.
* ``GradeAdjustment`` - immutable admin corrections (key replacement, dropped
  question ...) belonging to a regrade run.
* ``ReleasePolicy`` - what students may see, and when.
* ``QuestionAppeal`` - student issue reports about a question.

Scores are exact rationals (strings such as "4/3"); ``score`` is a 4-decimal
copy for sorting. Display rounding is a presentation concern.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.common.models import AppendOnlyModel


class Classification(models.TextChoices):
    CORRECT = "correct", "Fully correct"
    PARTIAL = "partial", "Partially correct"
    INCORRECT = "incorrect", "Incorrect"
    UNANSWERED = "unanswered", "Unanswered"


class ResultStatus(models.TextChoices):
    GRADED = "graded", "Graded"
    ERROR = "error", "Grading error"  # no score, no classification
    DROPPED = "dropped", "Dropped from scoring"  # excluded from score and maximum


class GradingStatus(models.TextChoices):
    PENDING = "pending", "Pending"
    GRADED = "graded", "Graded"
    ERROR = "error", "Error"


class QuestionResult(models.Model):
    """Current result of one question (see module docstring)."""

    attempt = models.ForeignKey("attempts.Attempt", on_delete=models.CASCADE, related_name="question_results")
    question_key = models.CharField(max_length=64)
    section_id = models.CharField(max_length=64)
    subsection_id = models.CharField(max_length=64, blank=True)
    position = models.PositiveIntegerField(default=0)  # position in the student's ordering

    status = models.CharField(max_length=8, choices=ResultStatus.choices, default=ResultStatus.GRADED)
    # False for questions beaten by a best-of-N rule (graded, shown, not summed).
    counted = models.BooleanField(default=True)
    score = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)  # null when status=error
    score_exact = models.CharField(max_length=64, blank=True)
    max_score = models.DecimalField(max_digits=12, decimal_places=4)
    classification = models.CharField(max_length=16, choices=Classification.choices, blank=True)
    explanation = models.TextField(blank=True)
    details = models.JSONField(default=dict, blank=True)
    response_payload = models.JSONField(null=True, blank=True)
    marked_for_review = models.BooleanField(default=False)
    # Estimated from question_enter / question_exit telemetry.
    time_spent_seconds = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["attempt", "position"]
        constraints = [
            models.UniqueConstraint(fields=["attempt", "question_key"], name="uniq_result_per_question"),
        ]


# --- Grade history ----------------------------------------------------------------------------------


class RunKind(models.TextChoices):
    INITIAL = "initial", "Initial grading"
    RETRY = "retry", "Retry after grading error"
    REGRADE = "regrade", "Regrade with adjustments"


class RunStatus(models.TextChoices):
    COMPLETED = "completed", "Completed"


class GradeRun(models.Model):
    """One version of the exam's grades. The latest completed run is the current one."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    exam = models.ForeignKey("exams.Exam", on_delete=models.CASCADE, related_name="grade_runs")
    number = models.PositiveIntegerField()  # 1-based per exam; the public "grade revision"
    kind = models.CharField(max_length=8, choices=RunKind.choices)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    reason = models.TextField(blank=True)
    parameters = models.JSONField(default=dict, blank=True)  # adjustments, preview token, summary ...
    # Cumulative effective per-question overrides after this run (a cache of the
    # replayed GradeAdjustment rows; see adjustments.py) and its hash.
    effective = models.JSONField(default=dict, blank=True)
    effective_hash = models.CharField(max_length=64, blank=True)
    status = models.CharField(max_length=10, choices=RunStatus.choices, default=RunStatus.COMPLETED)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["exam", "number"]
        constraints = [models.UniqueConstraint(fields=["exam", "number"], name="uniq_grade_run_number")]


class GradeAdjustment(AppendOnlyModel):
    """An admin-defined correction, immutable once recorded."""

    run = models.ForeignKey(GradeRun, on_delete=models.PROTECT, related_name="adjustments")
    question_key = models.CharField(max_length=64)
    kind = models.CharField(max_length=24)
    payload = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["run", "id"]


class AttemptGrading(models.Model):
    """Grading status of one attempt, results-owned (the attempts app keeps only the score cache)."""

    attempt = models.OneToOneField("attempts.Attempt", on_delete=models.CASCADE, related_name="grading_record")
    status = models.CharField(max_length=8, choices=GradingStatus.choices, default=GradingStatus.PENDING)
    current_run = models.ForeignKey(GradeRun, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    max_score_exact = models.CharField(max_length=64, blank=True)
    # [{"question_key", "error_class", "message"}] - never student data.
    errors = models.JSONField(default=list, blank=True)
    updated_at = models.DateTimeField(auto_now=True)


class AttemptGradeRevision(AppendOnlyModel):
    run = models.ForeignKey(GradeRun, on_delete=models.PROTECT, related_name="attempt_revisions")
    attempt = models.ForeignKey("attempts.Attempt", on_delete=models.CASCADE, related_name="grade_revisions")
    status = models.CharField(max_length=8, choices=GradingStatus.choices)
    total_score_exact = models.CharField(max_length=64, blank=True)
    max_score_exact = models.CharField(max_length=64, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["attempt", "run__number"]
        constraints = [models.UniqueConstraint(fields=["run", "attempt"], name="uniq_attempt_revision_per_run")]


class QuestionResultRevision(AppendOnlyModel):
    run = models.ForeignKey(GradeRun, on_delete=models.PROTECT, related_name="question_revisions")
    attempt = models.ForeignKey("attempts.Attempt", on_delete=models.CASCADE, related_name="question_result_revisions")
    question_key = models.CharField(max_length=64)
    section_id = models.CharField(max_length=64)
    subsection_id = models.CharField(max_length=64, blank=True)
    position = models.PositiveIntegerField(default=0)
    status = models.CharField(max_length=8, choices=ResultStatus.choices)
    counted = models.BooleanField(default=True)
    score = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    score_exact = models.CharField(max_length=64, blank=True)
    max_score = models.DecimalField(max_digits=12, decimal_places=4)
    classification = models.CharField(max_length=16, blank=True)
    explanation = models.TextField(blank=True)
    details = models.JSONField(default=dict, blank=True)
    response_payload = models.JSONField(null=True, blank=True)
    marked_for_review = models.BooleanField(default=False)
    time_spent_seconds = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["attempt", "run__number", "position"]
        constraints = [models.UniqueConstraint(fields=["run", "attempt", "question_key"], name="uniq_revision_per_question")]
        indexes = [models.Index(fields=["attempt", "question_key"])]


# --- Release policy --------------------------------------------------------------------------------------

RELEASE_FLAGS = ("scores", "breakdown", "responses", "answers", "solutions", "ranks", "cohort")
# Flags that reveal what the correct answers are (withheld while anybody can still attempt).
REVEALING_FLAGS = ("responses", "answers", "solutions")


class ReleaseMode(models.TextChoices):
    MANUAL = "manual", "Manual"
    AFTER_CLOSE = "after_close", "After the examination closes"
    SCHEDULED = "scheduled", "At a scheduled time"


class ReleasePolicy(models.Model):
    exam = models.OneToOneField("exams.Exam", on_delete=models.CASCADE, related_name="release_policy")
    # Desired flags.
    scores = models.BooleanField(default=False)
    breakdown = models.BooleanField(default=False)
    responses = models.BooleanField(default=False)
    answers = models.BooleanField(default=False)
    solutions = models.BooleanField(default=False)
    ranks = models.BooleanField(default=False)
    cohort = models.BooleanField(default=False)
    mode = models.CharField(max_length=12, choices=ReleaseMode.choices, default=ReleaseMode.MANUAL)
    release_at = models.DateTimeField(null=True, blank=True)
    # Materialised state: flag -> ISO time at which it became effective. A flag
    # that has been released stays released until an administrator withdraws it.
    released = models.JSONField(default=dict, blank=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)


# --- Appeals -----------------------------------------------------------------------------------------------


class AppealCategory(models.TextChoices):
    WRONG_KEY = "wrong_key", "The answer key looks wrong"
    AMBIGUOUS = "ambiguous", "The question is ambiguous"
    CONTENT_ERROR = "content_error", "Typo or error in the question"
    WRONG_MARKING = "wrong_marking", "My answer was marked incorrectly"
    TECHNICAL = "technical", "Technical problem during the attempt"
    OTHER = "other", "Other"


class AppealStatus(models.TextChoices):
    OPEN = "open", "Open"
    UNDER_REVIEW = "under_review", "Under review"
    ACCEPTED = "accepted", "Accepted"
    REJECTED = "rejected", "Rejected"
    RESOLVED = "resolved", "Resolved"


ACTIVE_APPEAL_STATUSES = (AppealStatus.OPEN, AppealStatus.UNDER_REVIEW)


class QuestionAppeal(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    attempt = models.ForeignKey("attempts.Attempt", on_delete=models.CASCADE, related_name="appeals")
    question_key = models.CharField(max_length=64)
    student = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    category = models.CharField(max_length=16, choices=AppealCategory.choices)
    message = models.TextField(max_length=2000)
    status = models.CharField(max_length=14, choices=AppealStatus.choices, default=AppealStatus.OPEN)
    admin_response = models.TextField(blank=True)
    regrade_run = models.ForeignKey(GradeRun, null=True, blank=True, on_delete=models.SET_NULL, related_name="appeals")
    resolved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["attempt", "question_key"],
                condition=Q(status__in=["open", "under_review"]),
                name="uniq_active_appeal_per_question",
            )
        ]
