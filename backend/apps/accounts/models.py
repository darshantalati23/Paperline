"""
User accounts with exactly two application roles.

* ``student``  – can register publicly, attempt published examinations and see
  only their own attempts and released results.
* ``admin``    – administrator / paper-setter. Created only by trusted
  server-side code: ``python manage.py createadmin`` or the demo seed command.

The role is never accepted from a client request.
"""

from __future__ import annotations

from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.functions import Lower

LEGACY_EMAIL_DOMAIN = "legacy.paperline.invalid"


def normalise_email(value: str | None) -> str:
    """Trim and lower-case an email address (the canonical stored form)."""
    return (value or "").strip().lower()


def legacy_email_for(username: str) -> str:
    """Placeholder address for accounts created without an email (never deliverable)."""
    local = "".join(ch if ch.isalnum() or ch in "._-+" else "_" for ch in (username or "user").lower())
    return f"{local or 'user'}@{LEGACY_EMAIL_DOMAIN}"


class Role(models.TextChoices):
    STUDENT = "student", "Student"
    ADMIN = "admin", "Administrator"


class User(AbstractUser):
    """Login identifier is the email (normalised, unique case-insensitively).

    ``username`` stays as an internal/legacy identifier. Accounts created in
    code without an email (tests, ``createsuperuser``) receive a clearly
    marked, undeliverable ``<username>@legacy.paperline.invalid`` address so
    the unique constraint holds for every row.
    """

    role = models.CharField(max_length=16, choices=Role.choices, default=Role.STUDENT)
    display_name = models.CharField(max_length=120, blank=True)

    class Meta(AbstractUser.Meta):
        constraints = [
            models.UniqueConstraint(Lower("email"), name="accounts_user_email_ci_unique"),
        ]

    def save(self, *args, **kwargs):
        self.email = normalise_email(self.email) or legacy_email_for(self.username)
        super().save(*args, **kwargs)

    @property
    def is_admin_role(self) -> bool:
        return self.role == Role.ADMIN

    @property
    def is_student_role(self) -> bool:
        return self.role == Role.STUDENT

    @property
    def public_name(self) -> str:
        return self.display_name or self.username

    def __str__(self) -> str:
        return f"{self.username} ({self.role})"
