"""
Role-based permission classes.

Roles live on the user record (`accounts.User.role`) and can only be changed
by trusted server-side code (the `createadmin` management command or the
Django admin). Clients never supply a role.
"""

from __future__ import annotations

from rest_framework.permissions import BasePermission


class IsAdminRole(BasePermission):
    """Administrator / paper-setter accounts only."""

    message = "Administrator access is required."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and user.is_admin_role)


class IsStudentRole(BasePermission):
    """Student accounts only (administrators use the preview mode instead)."""

    message = "Student access is required."

    def has_permission(self, request, view) -> bool:
        user = request.user
        return bool(user and user.is_authenticated and user.is_student_role)
