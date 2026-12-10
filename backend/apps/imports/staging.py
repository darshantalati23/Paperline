"""
Import jobs: creating them from an upload, describing them to the admin UI
(report, merge-workspace tree, conflicts) and discarding them.

A job is the *only* state an upload creates. Nothing reaches the question bank
or an examination until ``commit.commit_job`` runs.
"""

from __future__ import annotations

import hashlib
import os
import uuid

from django.conf import settings
from django.db import transaction

from apps.common.errors import ApiError, conflict
from apps.common.models import audit
from apps.questions.models import Question

from . import stagestore
from .archive import ArchiveRejected, Finding, read_archive
from .models import ImportJob, ImportStatus
from .validate import preset_statuses, validate_archive

EMPTY_SUMMARY = {
    "sections": 0,
    "subsections": 0,
    "groups": 0,
    "questions": 0,
    "by_type": {},
    "assets": 0,
    "presets_new": 0,
    "presets_conflicting": 0,
}


def staging_prefix_for(job: ImportJob) -> str | None:
    """The job's storage prefix, but only when it is a well-formed staging prefix."""
    return stagestore.normalise_prefix(job.staging_dir)


def _safe_filename(name: str) -> str:
    base = os.path.basename((name or "").replace("\\", "/")).strip()
    return "".join(ch for ch in base if ch.isprintable())[:255] or "upload.zip"


def create_job(uploaded, user) -> ImportJob:
    """Read, validate and record an uploaded archive."""
    limits = settings.PAPERLINE_LIMITS
    if uploaded.size > limits["ZIP_MAX_BYTES"]:
        raise ApiError(
            "payload_too_large",
            f"The archive is larger than {limits['ZIP_MAX_BYTES'] // (1024 * 1024)} MB.",
            413,
        )
    digest = hashlib.sha256()
    for chunk in uploaded.chunks():
        digest.update(chunk)
    uploaded.seek(0)

    job_id = uuid.uuid4()
    sink = stagestore.StagingSink()
    manifest: dict = {}
    summary = dict(EMPTY_SUMMARY)
    errors: list[dict] = []
    warnings: list[dict] = []
    format_version = ""
    filename = _safe_filename(uploaded.name)
    try:
        contents = read_archive(uploaded, sink)
        result = validate_archive(contents)
        errors = [e.to_dict() for e in result.errors]
        warnings = [w.to_dict() for w in result.warnings]
        summary = result.summary
        format_version = result.format_version
        if not errors:
            manifest = result.manifest
    except ArchiveRejected as exc:
        errors = [Finding(filename, exc.code, exc.message).to_dict()]
    except Exception:
        sink.discard()
        raise

    status = ImportStatus.INVALID if errors else ImportStatus.VALID
    if status == ImportStatus.INVALID:
        sink.discard()  # an invalid job can never be committed
    try:
        job = ImportJob.objects.create(
            id=job_id,
            created_by=user,
            original_filename=filename,
            size_bytes=uploaded.size,
            sha256=digest.hexdigest(),
            status=status,
            format_version=format_version[:16],
            manifest=manifest,
            report={"errors": errors, "warnings": warnings, "summary": summary},
            staging_dir=sink.prefix if status == ImportStatus.VALID and sink.names else "",
        )
        audit(user, "import.upload", "import", job.id, filename=filename, status=status, errors=len(errors))
    except Exception:
        sink.discard()
        raise
    return job


def discard_job(job_id, actor) -> ImportJob:
    """Discard a job and delete its staged objects (the objects go only after the status change is saved)."""
    with transaction.atomic():
        job = ImportJob.objects.select_for_update().get(pk=job_id)
        if job.status == ImportStatus.COMMITTED:
            raise conflict("already_committed", "A committed import cannot be discarded.")
        prefix = staging_prefix_for(job)
        job.status = ImportStatus.DISCARDED
        job.manifest = {}
        job.staging_dir = ""
        job.save(update_fields=["status", "manifest", "staging_dir"])
        audit(actor, "import.discard", "import", job.id)
    stagestore.delete_prefix(prefix)
    return job


# --- Conflicts -------------------------------------------------------------------------


def question_brief(q: dict) -> dict:
    return {
        "id": q["id"],
        "title": q["title"] or (q["content_md"] or "")[:80],
        "type": q["type"],
        "preset": q["preset"],
        "order": q["order"],
        "has_solution": bool((q["solution_md"] or "").strip()),
        "path": q["path"],
        "variant_key": q.get("variant_key"),
        "pin_position": bool(q.get("pin_position")),
        "source": q.get("source"),
        "generated_by": q.get("generated_by"),
        "verification_status": q.get("verification_status") or "unverified",
        "verification_note": q.get("verification_note") or "",
    }


def existing_questions(manifest: dict) -> dict[str, Question]:
    """Bank questions whose ``external_id`` equals an archive question id."""
    ids = list(manifest.get("questions", {}))
    if not ids:
        return {}
    found = Question.objects.select_related("preset_version__preset").filter(external_id__in=ids)
    return {q.external_id: q for q in found}


def find_conflicts(manifest: dict) -> dict:
    """Duplicates (questions) and preset differences, computed against the *current* database."""
    duplicates = []
    for qid, existing in existing_questions(manifest).items():
        q = manifest["questions"][qid]
        duplicates.append(
            {
                "question_id": qid,
                "title": q["title"] or (q["content_md"] or "")[:80],
                "type": q["type"],
                "existing": {
                    "id": str(existing.id),
                    "external_id": existing.external_id,
                    "title": existing.title or (existing.content_md or "")[:80],
                    "type": existing.type,
                    "revision": existing.revision,
                    "is_archived": existing.is_archived,
                    "preset": existing.preset_version.ref if existing.preset_version else None,
                    "same_type": existing.type == q["type"],
                },
            }
        )
    statuses = preset_statuses(manifest.get("presets", []))
    presets = []
    for entry in manifest.get("presets", []):
        ref = f"{entry['key']}@{entry['version']}"
        st = statuses[ref]
        presets.append(
            {
                "ref": ref,
                "name": entry["name"],
                "strategy": entry["strategy"],
                "params": entry["params"],
                "status": st["status"],  # new | identical | conflict | version_missing
                "existing": st["existing"],
                "needs_resolution": st["status"] in ("conflict", "version_missing"),
            }
        )
    return {"duplicates": duplicates, "presets": presets}


# --- Serialisation ------------------------------------------------------------------------------


def serialize_job(job: ImportJob, *, detail: bool = False) -> dict:
    report = job.report or {}
    data = {
        "id": str(job.id),
        "status": job.status,
        "original_filename": job.original_filename,
        "size_bytes": job.size_bytes,
        "sha256": job.sha256,
        "format_version": job.format_version,
        "created_at": job.created_at.isoformat(),
        "created_by": job.created_by.public_name if job.created_by_id else None,
        "summary": report.get("summary", EMPTY_SUMMARY),
        "error_count": len(report.get("errors", [])),
        "warning_count": len(report.get("warnings", [])),
        "committed_at": job.committed_at.isoformat() if job.committed_at else None,
        "committed_exam_id": str(job.committed_exam_id) if job.committed_exam_id else None,
    }
    if detail:
        data["report"] = report
        data["commit_summary"] = job.commit_summary or {}
        if job.status == ImportStatus.VALID and job.manifest:
            data["tree"] = build_tree(job.manifest)
            data["conflicts"] = find_conflicts(job.manifest)
        else:
            data["tree"] = None
            data["conflicts"] = {"duplicates": [], "presets": []}
    return data


def build_tree(manifest: dict) -> dict:
    """The structure shown in the merge workspace (no answer keys or solutions)."""
    questions = manifest["questions"]
    groups = manifest["groups"]
    duplicates = set(existing_questions(manifest))

    def entry(e: dict) -> dict:
        if e["kind"] == "question":
            return {"kind": "question", **question_brief(questions[e["id"]]), "duplicate": e["id"] in duplicates}
        g = groups[e["id"]]
        return {
            "kind": "group",
            "id": g["id"],
            "title": g["title"],
            "order": g["order"],
            "path": g["path"],
            "questions": [
                {**question_brief(questions[qid]), "duplicate": qid in duplicates}
                for qid in g["question_ids"]
                if qid in questions
            ],
        }

    def node(n: dict) -> dict:
        out = {
            "id": n["id"],
            "kind": n["kind"],
            "title": n["title"],
            "order": n["order"],
            "path": n["path"],
            "policies": n.get("policies") or {},
            "entries": [entry(e) for e in n["entries"]],
        }
        if n["kind"] == "section":
            out["duration_seconds"] = n.get("duration_seconds")
            out["subsections"] = [node(s) for s in n["subsections"]]
        return out

    exam = manifest["exam"]
    return {
        "exam": {
            "id": exam["id"],
            "title": exam["title"],
            "description": exam["description"],
            "timing": exam["timing"],
            "policies": exam["policies"],
        },
        "sections": [node(s) for s in manifest["sections"]],
    }
