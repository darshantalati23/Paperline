"""
ZIP import staging.

An upload is parsed and validated into an ``ImportJob`` *without* touching
the question bank or any examination. The admin reviews the report, maps
imported questions onto a draft (merge workspace) and resolves conflicts;
only then is the selection committed in a single transaction. Imports never
publish an examination.
"""

from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models


class ImportStatus(models.TextChoices):
    INVALID = "invalid", "Invalid (errors must be fixed)"
    VALID = "valid", "Validated, ready to commit"
    COMMITTED = "committed", "Committed"
    DISCARDED = "discarded", "Discarded"
    EXPIRED = "expired", "Expired (never committed)"


class ImportJob(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    original_filename = models.CharField(max_length=255)
    size_bytes = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=ImportStatus.choices)
    format_version = models.CharField(max_length=16, blank=True)
    # Normalised, validated content of the archive (sections, questions, presets).
    manifest = models.JSONField(default=dict, blank=True)
    # {"errors": [...], "warnings": [...]} each with path / question id / message.
    report = models.JSONField(default=dict, blank=True)
    # Storage prefix (``storages["imports"]``) holding validated staged images until commit/discard.
    staging_dir = models.CharField(max_length=500, blank=True)
    committed_at = models.DateTimeField(null=True, blank=True)
    committed_exam = models.ForeignKey(
        "exams.Exam", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    commit_summary = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-created_at"]
