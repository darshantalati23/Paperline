"""
Cross-cutting models: the append-only administrative audit log.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models


class AppendOnlyModel(models.Model):
    """Base class for records that may be created but never changed or deleted.

    Application code cannot update or delete rows of subclasses through the
    ORM instance API. (Bulk queryset operations are not used for these
    tables anywhere in the code base.)
    """

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if self.pk is not None and not self._state.adding:
            raise RuntimeError(f"{type(self).__name__} rows are append-only.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise RuntimeError(f"{type(self).__name__} rows are append-only.")


class AuditLog(AppendOnlyModel):
    """A record of a privileged action (publish, close, force-submit, release...)."""

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    action = models.CharField(max_length=64)
    target_type = models.CharField(max_length=32)
    target_id = models.CharField(max_length=64)
    payload = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["target_type", "target_id"])]

    def __str__(self) -> str:
        return f"{self.action} {self.target_type}:{self.target_id}"


def audit(actor, action: str, target_type: str, target_id, **payload) -> AuditLog:
    """Convenience helper used by services to append an audit entry."""
    return AuditLog.objects.create(
        actor=actor if getattr(actor, "is_authenticated", False) else None,
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        payload=payload,
    )
