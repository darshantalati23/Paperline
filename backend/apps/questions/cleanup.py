"""
Orphaned image cleanup.

An ``Asset`` is *orphaned* when nothing references it any more and it is older
than a grace period (default 24 hours - long enough for an admin to upload an
image and paste it into a question). References are looked for in:

* question text, solution text and definitions (option / item images),
* passage group text,
* examination instructions/description and section/subsection instructions,
* published snapshots (``ExamVersion.snapshot`` - attempts and results must keep working),
* staged import manifests (``ImportJob.manifest``).

Safety against concurrent writers
---------------------------------
Candidates are found with a cheap scan, but every deletion happens in its own
short transaction that (1) locks the asset row with
``SELECT ... FOR UPDATE SKIP LOCKED`` (an import commit or another cleanup
that holds the row makes us skip it; ``store_image`` takes the same lock when it
re-uses an asset), and (2) **re-checks all references inside that transaction**
before deleting. The file is removed only after the database transaction has
committed, and every deletion writes an ``AuditLog`` entry in the same
transaction.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.db import transaction
from django.db.models import TextField
from django.db.models.functions import Cast

from apps.common import clock
from apps.common.markdown_refs import find_asset_ids
from apps.common.models import audit

from .models import Asset, PassageGroup, Question

log = logging.getLogger(__name__)

DEFAULT_GRACE_HOURS = 24


def _text_sources():
    """(label, queryset-of-text-values) for every live place Markdown with images lives."""
    from apps.exams.models import Exam, SectionNode

    yield "question", Question.objects.values_list("content_md", "solution_md")
    yield "question.definition", Question.objects.annotate(_d=Cast("definition", TextField())).values_list("_d")
    yield "group", PassageGroup.objects.values_list("content_md")
    yield "exam", Exam.objects.values_list("instructions_md", "description")
    yield "node", SectionNode.objects.values_list("instructions_md")


def referenced_asset_ids() -> set[str]:
    """Every asset id mentioned by live content (one pass; snapshots and staged manifests are checked per asset)."""
    found: set[str] = set()
    for _label, rows in _text_sources():
        for row in rows.iterator(chunk_size=500):
            found.update(find_asset_ids(*row))
    return found


def asset_is_referenced(asset_id: str) -> bool:
    """Targeted, authoritative reference check for one asset (used inside the deletion transaction)."""
    from apps.exams.models import Exam, ExamVersion, SectionNode

    needle = str(asset_id).lower()
    if (
        Question.objects.filter(content_md__icontains=needle).exists()
        or Question.objects.filter(solution_md__icontains=needle).exists()
        or Question.objects.annotate(_d=Cast("definition", TextField())).filter(_d__icontains=needle).exists()
        or PassageGroup.objects.filter(content_md__icontains=needle).exists()
        or Exam.objects.filter(instructions_md__icontains=needle).exists()
        or Exam.objects.filter(description__icontains=needle).exists()
        or SectionNode.objects.filter(instructions_md__icontains=needle).exists()
    ):
        return True
    if ExamVersion.objects.filter(snapshot__asset_index__has_key=needle).exists():
        return True
    if ExamVersion.objects.annotate(_s=Cast("snapshot", TextField())).filter(_s__icontains=needle).exists():
        return True
    from apps.imports.models import ImportJob, ImportStatus

    return (
        ImportJob.objects.filter(status=ImportStatus.VALID)
        .annotate(_m=Cast("manifest", TextField()))
        .filter(_m__icontains=needle)
        .exists()
    )


def find_candidates(grace_hours: float = DEFAULT_GRACE_HOURS) -> list[Asset]:
    """Old assets that live content does not reference (to be re-checked before deletion)."""
    cutoff = clock.now() - timedelta(hours=grace_hours)
    referenced = referenced_asset_ids()
    return [a for a in Asset.objects.filter(created_at__lt=cutoff).order_by("created_at") if str(a.id) not in referenced]


def _lock_asset(asset_id):
    """Lock one asset row, or ``None`` if it is gone or held by another transaction (patched in tests)."""
    return Asset.objects.select_for_update(skip_locked=True).filter(pk=asset_id).first()


def cleanup_orphaned_assets(*, dry_run: bool = False, grace_hours: float = DEFAULT_GRACE_HOURS, actor=None) -> dict:
    """Delete orphaned assets (file and row). Returns ``{"candidates", "deleted", "skipped_locked", "skipped_referenced", ...}``."""
    candidates = find_candidates(grace_hours)
    result = {
        "kind": "assets",
        "dry_run": dry_run,
        "grace_hours": grace_hours,
        "candidates": len(candidates),
        "deleted": [],
        "would_delete": [],
        "skipped_locked": [],
        "skipped_referenced": [],
        "file_errors": [],
        "bytes": 0,
    }
    if dry_run:
        result["would_delete"] = [{"id": str(a.id), "file": a.file.name, "size": a.size, "created_at": a.created_at.isoformat()} for a in candidates]
        result["bytes"] = sum(a.size for a in candidates)
        return result

    for candidate in candidates:
        files_to_delete = None
        with transaction.atomic():
            asset = _lock_asset(candidate.pk)
            if asset is None:
                still = Asset.objects.filter(pk=candidate.pk).exists()
                if still:
                    result["skipped_locked"].append(str(candidate.pk))
                continue
            if asset.created_at >= clock.now() - timedelta(hours=grace_hours) or asset_is_referenced(str(asset.id)):
                result["skipped_referenced"].append(str(asset.id))
                continue
            files_to_delete = (asset.file.storage, asset.file.name)
            payload = {"file": asset.file.name, "sha256": asset.sha256, "size": asset.size, "original_name": asset.original_name}
            audit(actor, "storage.cleanup", "asset", asset.id, kind="asset", **payload)
            asset_id, size = str(asset.id), asset.size
            asset.delete()
        # Committed: now the file may go. A failure leaves an unreferenced file that a later run of the
        # staged-file sweep or manual maintenance can remove; the row is already gone.
        if files_to_delete:
            try:
                files_to_delete[0].delete(files_to_delete[1])
            except Exception as exc:  # pragma: no cover - depends on the storage backend
                result["file_errors"].append({"id": asset_id, "error": str(exc)[:200]})
                log.warning("could not delete asset file %s: %s", files_to_delete[1], exc)
            result["deleted"].append(asset_id)
            result["bytes"] += size
    return result
