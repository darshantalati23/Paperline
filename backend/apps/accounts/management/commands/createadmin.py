"""
Create (or promote) an administrator / paper-setter account.

    python manage.py createadmin --email setter@example.org --display-name "Paper Setter"

The password is read interactively, or from the PAPERLINE_ADMIN_PASSWORD
environment variable for non-interactive use. It is never accepted as a
command-line argument (which would leak into shell history and process lists).

``--username`` is still accepted to promote/update a legacy account that has
no real email yet. For unattended hosted provisioning prefer
``manage.py provision_accounts`` (idempotent, never promotes silently).
"""

from __future__ import annotations

import getpass
import os

from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import Role, User, normalise_email
from apps.accounts.views import derive_username


class Command(BaseCommand):
    help = "Create or promote an administrator (paper-setter) account."

    def add_arguments(self, parser):
        parser.add_argument("--email", default="", help="Login email (preferred identifier).")
        parser.add_argument("--username", default="", help="Legacy username (optional when --email is given).")
        parser.add_argument("--display-name", default="")

    def handle(self, *args, **opts):
        email = normalise_email(opts["email"])
        username = opts["username"].strip()
        if not email and not username:
            raise CommandError("Give --email (or, for a legacy account, --username).")

        password = os.environ.get("PAPERLINE_ADMIN_PASSWORD")
        if not password:
            password = getpass.getpass("Password: ")
            if password != getpass.getpass("Password (again): "):
                raise CommandError("Passwords do not match.")

        user = None
        if email:
            user = User.objects.filter(email__iexact=email).first()
        if user is None and username:
            user = User.objects.filter(username=username).first()
        if user is None:
            user = User(username=username or derive_username(email))
        if email:
            clash = User.objects.filter(email__iexact=email).exclude(pk=user.pk).first()
            if clash is not None:
                raise CommandError("Another account already uses that email.")

        user.email = email or user.email
        try:
            password_validation.validate_password(password, user)
        except ValidationError as exc:
            raise CommandError("; ".join(exc.messages))

        user.role = Role.ADMIN
        user.is_staff = True  # allows the Django admin site for maintenance
        user.display_name = opts["display_name"] or user.display_name
        user.set_password(password)
        user.save()
        self.stdout.write(self.style.SUCCESS(f"Administrator '{user.email}' is ready."))
