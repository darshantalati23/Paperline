"""
Provision the first administrator on a hosted deployment.

    PAPERLINE_PROVISION=1 \
    PAPERLINE_ADMIN_EMAIL=admin@example.org \
    PAPERLINE_ADMIN_PASSWORD='<strong password>' \
    DATABASE_URL='postgres://...' \
    python manage.py provision_accounts

Safety rules (each is covered by tests):

* explicit opt-in: refuses to run unless ``PAPERLINE_PROVISION=1``;
* the password is validated with the project's password validators;
* idempotent: creates the administrator if absent; if the email already
  belongs to an administrator nothing changes;
* the password of an existing administrator is reset only when
  ``--reset-password`` is passed explicitly;
* an existing non-administrator account is never promoted automatically;
* the password is read from the environment only and is never printed or logged.

Run it from a trusted local terminal against the hosted database (see
docs/DEPLOYMENT.md), or let the container entrypoint run it when
``PAPERLINE_PROVISION=1`` is set (a no-op after the first start).
"""

from __future__ import annotations

import os

from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email

from apps.accounts.models import Role, User, normalise_email
from apps.accounts.views import derive_username


class Command(BaseCommand):
    help = "Idempotently create the first administrator from PAPERLINE_ADMIN_* variables."

    def add_arguments(self, parser):
        parser.add_argument(
            "--reset-password",
            action="store_true",
            help="Also set the password of an existing administrator (default: leave it untouched).",
        )

    def handle(self, *args, **opts):
        if os.environ.get("PAPERLINE_PROVISION", "").strip() != "1":
            raise CommandError("Provisioning is opt-in: set PAPERLINE_PROVISION=1 to run this command.")

        email = normalise_email(os.environ.get("PAPERLINE_ADMIN_EMAIL"))
        if not email:
            raise CommandError("PAPERLINE_ADMIN_EMAIL is required.")
        try:
            validate_email(email)
        except ValidationError:
            raise CommandError("PAPERLINE_ADMIN_EMAIL is not a valid email address.")
        if email.endswith(".invalid"):
            raise CommandError("PAPERLINE_ADMIN_EMAIL must be a real, deliverable address.")
        password = os.environ.get("PAPERLINE_ADMIN_PASSWORD", "")
        name = (os.environ.get("PAPERLINE_ADMIN_NAME") or "").strip()

        existing = User.objects.filter(email__iexact=email).first()
        if existing is not None and existing.role != Role.ADMIN:
            raise CommandError(
                "That email already belongs to a non-administrator account; refusing to promote it automatically. "
                "Use `manage.py createadmin` from a trusted terminal if that is really intended."
            )
        if existing is not None and not opts["reset_password"]:
            self.stdout.write(f"Administrator {email} already exists; nothing changed.")
            return

        if not password:
            raise CommandError("PAPERLINE_ADMIN_PASSWORD is required to create the administrator or reset its password.")
        candidate = existing or User(
            username=derive_username(email), email=email, display_name=name or email.split("@")[0], role=Role.ADMIN
        )
        try:
            password_validation.validate_password(password, candidate)
        except ValidationError as exc:
            raise CommandError("The administrator password is too weak: " + " ".join(exc.messages))

        candidate.role = Role.ADMIN
        candidate.is_staff = True
        if existing is None or name:
            candidate.display_name = name or candidate.display_name
        candidate.set_password(password)
        candidate.save()
        verb = "password reset for" if existing is not None else "created"
        self.stdout.write(self.style.SUCCESS(f"Administrator {verb} {email}."))
