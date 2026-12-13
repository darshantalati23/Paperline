"""
Local demonstration data.

    python manage.py seed_demo --profile local-demo      (or PAPERLINE_DEMO_PROFILE=local-demo)

Creates/updates (idempotently) one administrator and three students with the
*published* demonstration password ``abc@1234`` (set directly with
``set_password``; password validators and public registration are unchanged),
plus demonstration examinations (``apps/common/demo.py``):

    admin@paperline.com   Demo Administrator
    a@paperline.com       Student A
    b@paperline.com       Student B
    c@paperline.com       Student C

Legacy demo users from earlier versions are migrated in place (their
attempts and exams are kept): setter -> admin@, asha -> a@, rohan -> b@.

NEVER run this on a public deployment. With DEBUG off the command refuses
unless ``--allow-production`` is passed AND the profile is given explicitly
(flag or environment variable); only the local Docker Compose stack does this.
"""

from __future__ import annotations

import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import Role, User

LOCAL_PROFILE = "local-demo"
DEMO_PASSWORD = "abc@1234"

DEMO_USERS = [
    ("admin@paperline.com", "Demo Administrator", Role.ADMIN),
    ("a@paperline.com", "Student A", Role.STUDENT),
    ("b@paperline.com", "Student B", Role.STUDENT),
    ("c@paperline.com", "Student C", Role.STUDENT),
]
LEGACY_DEMO_USERNAMES = {
    "setter": "admin@paperline.com",
    "asha": "a@paperline.com",
    "rohan": "b@paperline.com",
}


def migrate_legacy_demo_users() -> list[str]:
    """Re-point legacy demo accounts to their new emails (keeps ids, attempts, exams)."""
    lines = []
    for username, email in LEGACY_DEMO_USERNAMES.items():
        legacy = User.objects.filter(username=username).first()
        if legacy is None or User.objects.filter(email__iexact=email).exists():
            continue
        legacy.email = email
        legacy.username = email
        legacy.save()
        lines.append(f"migrated legacy demo account '{username}' -> {email}")
    return lines


def seed_accounts() -> list[str]:
    lines = migrate_legacy_demo_users()
    for email, name, role in DEMO_USERS:
        user = User.objects.filter(email__iexact=email).first()
        created = user is None
        if created:
            user = User(username=email)
        user.email = email
        user.display_name = name
        user.role = role
        user.is_staff = role == Role.ADMIN
        user.is_active = True
        user.set_password(DEMO_PASSWORD)
        user.save()
        lines.append(f"{'created' if created else 'updated'} {role} account '{email}'")
    return lines


class Command(BaseCommand):
    help = "Create local demonstration accounts and examinations (never on public deployments)."

    def add_arguments(self, parser):
        parser.add_argument("--profile", default=None, help=f"Demo profile; only '{LOCAL_PROFILE}' exists.")
        parser.add_argument("--allow-production", action="store_true")
        parser.add_argument("--accounts-only", action="store_true")

    def handle(self, *args, **opts):
        explicit = opts["profile"] or os.environ.get("PAPERLINE_DEMO_PROFILE") or None
        if not settings.DEBUG and not (opts["allow_production"] and explicit):
            raise CommandError(
                "Refusing to seed demonstration accounts with DEBUG off. "
                "Only the local Docker stack may pass --allow-production together with --profile local-demo."
            )
        profile = explicit or LOCAL_PROFILE  # DEBUG-on convenience default
        if profile != LOCAL_PROFILE:
            raise CommandError(f"Unknown demo profile '{profile}'. Available: {LOCAL_PROFILE}.")

        for line in seed_accounts():
            self.stdout.write(line)
        if opts["accounts_only"]:
            return
        try:
            from apps.common.demo import seed_demo_exams
        except ImportError:
            self.stdout.write("Demo examinations are not available yet; accounts only.")
            return
        for line in seed_demo_exams():
            self.stdout.write(line)
