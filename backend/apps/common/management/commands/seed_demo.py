"""
Local demonstration data.

    python manage.py seed_demo

Creates (idempotently) one administrator and two students with *well-known
demonstration passwords*, plus demonstration examinations (see
``apps/common/demo.py``). Everything created here is labelled as
demonstration data.

NEVER run this on a public deployment: the passwords are published in the
README. The command refuses to run when DEBUG is off unless
``--allow-production`` is passed explicitly (used only by the local Docker
Compose stack, which is not exposed publicly).
"""

from __future__ import annotations

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.accounts.models import Role, User

DEMO_PASSWORD_ADMIN = "paperline-admin"
DEMO_PASSWORD_STUDENT = "paperline-student"

DEMO_USERS = [
    ("setter", "Demo Paper Setter", Role.ADMIN, DEMO_PASSWORD_ADMIN),
    ("asha", "Asha Verma (demo)", Role.STUDENT, DEMO_PASSWORD_STUDENT),
    ("rohan", "Rohan Iyer (demo)", Role.STUDENT, DEMO_PASSWORD_STUDENT),
]


class Command(BaseCommand):
    help = "Create local demonstration accounts and examinations (never on public deployments)."

    def add_arguments(self, parser):
        parser.add_argument("--allow-production", action="store_true")
        parser.add_argument("--accounts-only", action="store_true")

    def handle(self, *args, **opts):
        if not settings.DEBUG and not opts["allow_production"]:
            raise CommandError("Refusing to seed demonstration accounts with DEBUG off.")
        for username, name, role, password in DEMO_USERS:
            user, created = User.objects.get_or_create(username=username, defaults={"display_name": name, "role": role})
            user.display_name = name
            user.role = role
            user.is_staff = role == Role.ADMIN
            user.set_password(password)
            user.save()
            self.stdout.write(f"{'created' if created else 'updated'} {role} account '{username}'")
        if opts["accounts_only"]:
            return
        try:
            from apps.common.demo import seed_demo_exams
        except ImportError:
            self.stdout.write("Demo examinations are not available yet; accounts only.")
            return
        for line in seed_demo_exams():
            self.stdout.write(line)
