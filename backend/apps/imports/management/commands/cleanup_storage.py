"""Expire abandoned import jobs and delete orphaned staged files and images."""

import json

from django.core.management.base import BaseCommand

from apps.imports import cleanup


class Command(BaseCommand):
    help = (
        "Expire import jobs that were never committed, remove stray staged files and delete orphaned images. "
        "Every deletion is audit-logged (action storage.cleanup). Use --dry-run first."
    )

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Only report what would be deleted.")
        parser.add_argument("--older-than-hours", type=float, default=cleanup.DEFAULT_OLDER_THAN_HOURS, help="Age of abandoned imports (default 48).")
        parser.add_argument("--asset-grace-hours", type=float, default=cleanup.asset_cleanup.DEFAULT_GRACE_HOURS, help="Minimum age of an unreferenced image before it is deleted (default 24).")
        parser.add_argument("--json", action="store_true", help="Print the full result as JSON.")

    def handle(self, *args, **options):
        result = cleanup.run_cleanup(
            dry_run=options["dry_run"],
            older_than_hours=options["older_than_hours"],
            asset_grace_hours=options["asset_grace_hours"],
        )
        if options["json"]:
            self.stdout.write(json.dumps(result, indent=2, default=str))
            return
        if result.get("locked"):
            self.stdout.write(self.style.WARNING("Another cleanup is already running; nothing done."))
            return
        verb = "would be" if options["dry_run"] else "were"
        jobs, prefixes, assets = result["import_jobs"], result["staging_prefixes"], result["assets"]
        listed = jobs["would_expire"] if options["dry_run"] else jobs["expired"]
        self.stdout.write(f"Import jobs expired ({verb}): {len(listed)}")
        for item in listed:
            self.stdout.write(f"  - {item['id'] if isinstance(item, dict) else item}")
        listed = prefixes["would_delete"] if options["dry_run"] else prefixes["deleted"]
        self.stdout.write(f"Stray staging folders deleted ({verb}): {len(listed)}")
        for item in listed:
            self.stdout.write(f"  - {item}")
        listed = assets["would_delete"] if options["dry_run"] else assets["deleted"]
        self.stdout.write(f"Orphaned images deleted ({verb}): {len(listed)} ({assets['bytes']} bytes)")
        for item in listed:
            self.stdout.write(f"  - {item['id'] + ' ' + item['file'] if isinstance(item, dict) else item}")
        if assets["skipped_locked"]:
            self.stdout.write(f"Skipped (in use by another transaction): {len(assets['skipped_locked'])}")
        if options["dry_run"]:
            self.stdout.write(self.style.WARNING("Dry run: nothing was deleted."))
