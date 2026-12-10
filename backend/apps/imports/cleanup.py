"""
Storage hygiene: ``manage.py cleanup_storage``.

1. **Abandoned import jobs** - ``valid`` / ``invalid`` jobs older than N hours
   (default 48) that were never committed are marked ``expired`` and their
   staged objects are deleted.
2. **Stray staging prefixes** - objects in the ``imports`` storage that no job
   refers to any more (for example after a crash between upload and recording
   the job), older than the same threshold.
3. **Orphaned images** - see ``apps.questions.cleanup``.

Every deletion is audit-logged (``AuditLog.action == "storage.cleanup"``) in the
same transaction as the database change; one summary entry per run records the
counts and ids. A PostgreSQL advisory lock prevents two cleanups from running at
once; every row is locked with ``SKIP LOCKED`` and re-checked inside its
transaction, so work that is in progress elsewhere (an import commit, a
concurrent upload) is never disturbed.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import timedelta

from django.db import connection, transaction

from apps.common import clock
from apps.common.models import audit
from apps.questions import cleanup as asset_cleanup

from . import stagestore
from .models import ImportJob, ImportStatus

DEFAULT_OLDER_THAN_HOURS = 48
_ADVISORY_KEY = 7_315_210_001  # arbitrary constant: "paperline storage cleanup"


@contextmanager
def advisory_lock():
    """Yield ``True`` when this process holds the cleanup lock (always ``True`` off PostgreSQL)."""
    if connection.vendor != "postgresql":
        yield True
        return
    with connection.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_lock(%s)", [_ADVISORY_KEY])
        acquired = bool(cur.fetchone()[0])
    try:
        yield acquired
    finally:
        if acquired:
            with connection.cursor() as cur:
                cur.execute("SELECT pg_advisory_unlock(%s)", [_ADVISORY_KEY])


def _lock_job(job_id):
    """Lock one job row (``None`` when gone or held elsewhere); patched in tests."""
    return ImportJob.objects.select_for_update(skip_locked=True).filter(pk=job_id).first()


def expire_abandoned_jobs(*, dry_run: bool = False, older_than_hours: float = DEFAULT_OLDER_THAN_HOURS, actor=None) -> dict:
    cutoff = clock.now() - timedelta(hours=older_than_hours)
    candidates = list(
        ImportJob.objects.filter(status__in=[ImportStatus.VALID, ImportStatus.INVALID], created_at__lt=cutoff).order_by("created_at")
    )
    result = {"kind": "import_jobs", "dry_run": dry_run, "older_than_hours": older_than_hours, "candidates": len(candidates), "expired": [], "would_expire": [], "skipped": [], "objects_deleted": 0}
    if dry_run:
        result["would_expire"] = [
            {"id": str(j.id), "status": j.status, "created_at": j.created_at.isoformat(), "filename": j.original_filename, "objects": len(stagestore.list_objects(stagestore.normalise_prefix(j.staging_dir) or ""))}
            for j in candidates
        ]
        return result
    for candidate in candidates:
        with transaction.atomic():
            job = _lock_job(candidate.pk)
            # Re-check inside the transaction: it may have been committed or discarded meanwhile.
            if job is None or job.status not in (ImportStatus.VALID, ImportStatus.INVALID) or job.created_at >= cutoff:
                result["skipped"].append(str(candidate.pk))
                continue
            prefix = stagestore.normalise_prefix(job.staging_dir)
            previous = job.status
            job.status = ImportStatus.EXPIRED
            job.manifest = {}
            job.staging_dir = ""
            job.save(update_fields=["status", "manifest", "staging_dir"])
            audit(actor, "storage.cleanup", "import", job.id, kind="import_job", previous_status=previous, prefix=prefix or "")
        result["objects_deleted"] += stagestore.delete_prefix(prefix)
        result["expired"].append(str(candidate.pk))
    return result


def sweep_stray_prefixes(*, dry_run: bool = False, older_than_hours: float = DEFAULT_OLDER_THAN_HOURS, actor=None) -> dict:
    cutoff = clock.now() - timedelta(hours=older_than_hours)
    in_use = {stagestore.normalise_prefix(p) for p in ImportJob.objects.exclude(staging_dir="").values_list("staging_dir", flat=True)}
    result = {"kind": "staging_prefixes", "dry_run": dry_run, "candidates": 0, "deleted": [], "would_delete": [], "skipped_unknown_age": []}
    for prefix in stagestore.list_prefixes():
        if prefix in in_use:
            continue
        modified = stagestore.prefix_modified_at(prefix)
        if modified is None:
            result["skipped_unknown_age"].append(prefix)
            continue
        if modified.tzinfo is None:
            from django.utils import timezone

            modified = timezone.make_aware(modified)
        if modified >= cutoff:
            continue
        result["candidates"] += 1
        if dry_run:
            result["would_delete"].append(prefix)
            continue
        with transaction.atomic():
            # A job may have claimed the prefix since we listed it.
            if ImportJob.objects.filter(staging_dir=prefix).exists():
                continue
            audit(actor, "storage.cleanup", "staging", prefix.rstrip("/").rsplit("/", 1)[-1], kind="staging_prefix", prefix=prefix)
        stagestore.delete_prefix(prefix)
        result["deleted"].append(prefix)
    return result


def run_cleanup(*, dry_run: bool = False, older_than_hours: float = DEFAULT_OLDER_THAN_HOURS, asset_grace_hours: float = asset_cleanup.DEFAULT_GRACE_HOURS, actor=None) -> dict:
    """Run all cleanups. ``{"locked": True}`` when another cleanup holds the advisory lock."""
    with advisory_lock() as acquired:
        if not acquired:
            return {"locked": True, "dry_run": dry_run}
        jobs = expire_abandoned_jobs(dry_run=dry_run, older_than_hours=older_than_hours, actor=actor)
        prefixes = sweep_stray_prefixes(dry_run=dry_run, older_than_hours=older_than_hours, actor=actor)
        assets = asset_cleanup.cleanup_orphaned_assets(dry_run=dry_run, grace_hours=asset_grace_hours, actor=actor)
        result = {"locked": False, "dry_run": dry_run, "import_jobs": jobs, "staging_prefixes": prefixes, "assets": assets}
        if not dry_run and (jobs["expired"] or prefixes["deleted"] or assets["deleted"]):
            audit(
                actor,
                "storage.cleanup",
                "storage",
                "summary",
                kind="summary",
                counts={"import_jobs": len(jobs["expired"]), "staging_prefixes": len(prefixes["deleted"]), "assets": len(assets["deleted"]), "bytes": assets["bytes"]},
                ids={"import_jobs": jobs["expired"][:200], "staging_prefixes": prefixes["deleted"][:200], "assets": assets["deleted"][:200]},
                older_than_hours=older_than_hours,
                asset_grace_hours=asset_grace_hours,
            )
        return result
