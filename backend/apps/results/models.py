"""
Per-question grading results, written exactly once when an attempt is graded.

Scores are computed with exact rational arithmetic (``fractions.Fraction``)
and stored twice: as an exact fraction string (authoritative, e.g. "4/3")
and as a 4-decimal ``Decimal`` for sorting and aggregation. Display rounding
is a presentation concern (2 decimal places, half-up; see docs/GRADING.md).
"""

from __future__ import annotations

from django.db import models


class Classification(models.TextChoices):
    CORRECT = "correct", "Fully correct"
    PARTIAL = "partial", "Partially correct"
    INCORRECT = "incorrect", "Incorrect"
    UNANSWERED = "unanswered", "Unanswered"


class QuestionResult(models.Model):
    attempt = models.ForeignKey("attempts.Attempt", on_delete=models.CASCADE, related_name="question_results")
    question_key = models.CharField(max_length=64)
    section_id = models.CharField(max_length=64)
    subsection_id = models.CharField(max_length=64, blank=True)
    position = models.PositiveIntegerField(default=0)  # position in the student's ordering

    score = models.DecimalField(max_digits=12, decimal_places=4)
    score_exact = models.CharField(max_length=64)
    max_score = models.DecimalField(max_digits=12, decimal_places=4)
    classification = models.CharField(max_length=16, choices=Classification.choices)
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
