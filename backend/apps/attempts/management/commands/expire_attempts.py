"""Sweep: submit every attempt whose deadline has passed or whose exam was closed.

Lazy expiry already finalises attempts whenever they are read or written; this
command (run every minute from cron or a loop) covers students who simply
walked away, so their attempts are graded and the monitor is accurate.
"""

from django.core.management.base import BaseCommand

from apps.attempts.services import finalize_overdue


class Command(BaseCommand):
    help = "Submit overdue attempts (deadline passed or examination closed)."

    def handle(self, *args, **options):
        count = finalize_overdue()
        self.stdout.write(f"Finalised {count} overdue attempt(s).")
