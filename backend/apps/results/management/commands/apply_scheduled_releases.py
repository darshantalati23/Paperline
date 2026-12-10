"""Evaluate scheduled / after-close result releases (safety net; reads also evaluate lazily). Idempotent."""

from django.core.management.base import BaseCommand

from apps.results.release import apply_scheduled_releases


class Command(BaseCommand):
    help = "Apply result releases whose schedule or after-close condition has been met."

    def handle(self, *args, **options):
        out = apply_scheduled_releases()
        self.stdout.write(f"examined {out['examined']} polic(ies), released flags on {out['released']}")
