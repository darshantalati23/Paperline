"""
Grading presets.

A *preset* is a named, reusable grading policy ("MCQ +4/−1", "JEE Advanced
MSQ partial credit", ...). Its behaviour lives in immutable *versions*: each
version pins a strategy key (see ``apps.grading.strategies``) and a validated
parameter document. Editing a preset in the UI always creates a new version,
so questions and published examinations that reference an older version keep
exactly the behaviour they were authored with.

Questions reference a specific ``GradingPresetVersion``.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models


class GradingPreset(models.Model):
    key = models.SlugField(max_length=64, unique=True, help_text="Stable identifier, e.g. 'mcq-4-1'.")
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    is_builtin = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    archived = models.BooleanField(default=False)

    class Meta:
        ordering = ["key"]

    def __str__(self) -> str:
        return self.key

    def latest_version(self) -> "GradingPresetVersion | None":
        return self.versions.order_by("-version").first()


class GradingPresetVersion(models.Model):
    """Immutable once created (enforced in ``save``)."""

    preset = models.ForeignKey(GradingPreset, on_delete=models.PROTECT, related_name="versions")
    version = models.PositiveIntegerField()
    strategy = models.CharField(max_length=64)
    params = models.JSONField(default=dict)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["preset__key", "version"]
        constraints = [
            models.UniqueConstraint(fields=["preset", "version"], name="uniq_preset_version"),
        ]

    def save(self, *args, **kwargs):
        if self.pk is not None and not self._state.adding:
            raise RuntimeError("Preset versions are immutable; create a new version instead.")
        super().save(*args, **kwargs)

    @property
    def ref(self) -> str:
        """Human/ZIP reference string, e.g. ``mcq-4-1@1``."""
        return f"{self.preset.key}@{self.version}"

    def __str__(self) -> str:
        return self.ref
