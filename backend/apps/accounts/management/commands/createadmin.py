"""
Create (or promote) an administrator / paper-setter account.

    python manage.py createadmin --username setter --display-name "Paper Setter"

The password is read interactively, or from the PAPERLINE_ADMIN_PASSWORD
environment variable for non-interactive provisioning. It is never accepted as
a command-line argument (which would leak into shell history and process lists).
"""

from __future__ import annotations

import getpass
import os

from django.contrib.auth import password_validation
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import Role, User


class Command(BaseCommand):
    help = "Create or promote an administrator (paper-setter) account."

    def add_arguments(self, parser):
        parser.add_argument("--username", required=True)
        parser.add_argument("--display-name", default="")
        parser.add_argument("--email", default="")

    def handle(self, *args, **opts):
        username = opts["username"].strip()
        password = os.environ.get("PAPERLINE_ADMIN_PASSWORD")
        if not password:
            password = getpass.getpass("Password: ")
            if password != getpass.getpass("Password (again): "):
                raise CommandError("Passwords do not match.")

        user = User.objects.filter(username=username).first() or User(username=username)
        try:
            password_validation.validate_password(password, user)
        except Exception as exc:  # Django ValidationError
            raise CommandError("; ".join(getattr(exc, "messages", [str(exc)])))

        user.role = Role.ADMIN
        user.is_staff = True  # allows the Django admin site for maintenance
        user.display_name = opts["display_name"] or user.display_name
        user.email = opts["email"] or user.email
        user.set_password(password)
        user.save()
        self.stdout.write(self.style.SUCCESS(f"Administrator '{username}' is ready."))
