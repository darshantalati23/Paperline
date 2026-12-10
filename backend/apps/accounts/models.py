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


class Role(models.TextChoices):
    STUDENT = "student", "Student"
    ADMIN = "admin", "Administrator"


class User(AbstractUser):
    role = models.CharField(max_length=16, choices=Role.choices, default=Role.STUDENT)
    display_name = models.CharField(max_length=120, blank=True)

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
