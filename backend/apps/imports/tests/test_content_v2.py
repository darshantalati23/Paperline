"""V2 content module: storage-backed staging, cleanup, format 1.1, selective import, provenance, prompts."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import threading
from datetime import timedelta
from pathlib import Path

import pytest
from django.conf import settings as django_settings
from django.core.management import call_command
from django.db import connection, transaction
from django.utils import timezone
from PIL import Image

from apps.common.models import AuditLog
from apps.exams import services as exam_services
from apps.exams.models import Exam, ExamItem, SectionNode
from apps.imports import cleanup, stagestore
from apps.imports.models import ImportJob, ImportStatus
from apps.imports.versioning import migrate_document
from apps.questions import cleanup as asset_cleanup
from apps.questions.assets import store_image
from apps.questions.models import Asset, PassageGroup, Question, QuestionSource, Verification

from .helpers import BASE, commit, dump, load, sample_files, upload, upload_files, zip_bytes

pytestmark = pytest.mark.django_db


def job_for(client, files=None) -> dict:
    body = upload_files(client, files or sample_files()).json()
    assert body["status"] == "valid", body["report"]["errors"]
    return body


def new_exam(client, job_id=None, **extra) -> dict:
    job_id = job_id or job_for(client)["id"]
    resp = commit(client, job_id, mode="new_exam", **extra)
    assert resp.status_code == 201, resp.content
    return resp.json()


def png(color) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (6, 6), color).save(buf, format="PNG")
    return buf.getvalue()


def age(asset: Asset, hours: float) -> None:
    Asset.objects.filter(pk=asset.pk).update(created_at=timezone.now() - timedelta(hours=hours))


def files_under(path: Path) -> list[Path]:
    return [p for p in path.rglob("*") if p.is_file()] if path.exists() else []


# --- storage alias staging -----------------------------------------------------------------------------------------------


@pytest.fixture
def memory_staging(settings):
    settings.STORAGES = {**settings.STORAGES, "imports": {"BACKEND": "django.core.files.storage.InMemoryStorage"}}


def test_staging_uses_the_imports_storage_alias_not_the_filesystem(admin_client, memory_staging, isolated_storage):
    body = job_for(admin_client)
    job = ImportJob.objects.get(pk=body["id"])
    assert job.staging_dir.startswith("jobs/") and job.staging_dir.endswith("/")
    names = stagestore.list_objects(job.staging_dir)
    assert len(names) == 4 and all(n.endswith(".png") for n in names)
    assert files_under(isolated_storage / "staging") == []  # nothing on the local disk

    result = new_exam(admin_client, job.id)
    assert result["counts"]["assets_stored"] == 4
    assert stagestore.list_objects(job.staging_dir) == []  # staged objects are removed once committed
    job.refresh_from_db()
    assert job.status == ImportStatus.COMMITTED and job.staging_dir == ""


def test_discard_removes_staged_objects_from_the_storage(admin_client, memory_staging):
    body = job_for(admin_client)
    prefix = ImportJob.objects.get(pk=body["id"]).staging_dir
    assert stagestore.list_objects(prefix)
    assert admin_client.delete(f"{BASE}/jobs/{body['id']}").status_code == 204
    assert stagestore.list_objects(prefix) == []


def test_staged_object_names_are_unguessable_and_validated():
    a, b = stagestore.new_prefix(), stagestore.new_prefix()
    assert a != b and len(a) > 40
    for bad in ("../x", "jobs/../../etc/", "jobs/short/", "/abs/", ""):
        assert stagestore.normalise_prefix(bad) is None
    with pytest.raises(OSError):
        stagestore.read_object(a, "../../secret.png")
    with pytest.raises(OSError):
        stagestore.read_object("not-a-prefix/", "0" * 32 + ".png")


def test_legacy_absolute_staging_dir_is_still_understood(settings, isolated_storage):
    legacy = settings.IMPORT_STAGING_ROOT / "0b1c2d3e-0000-4000-8000-0123456789ab"
    assert stagestore.normalise_prefix(str(legacy)) == "0b1c2d3e-0000-4000-8000-0123456789ab/"
    assert stagestore.normalise_prefix("/somewhere/else/0b1c2d3e-0000-4000-8000-0123456789ab") is None


def test_failed_commit_removes_the_images_it_wrote(admin_client, admin_user, monkeypatch, isolated_storage):
    from apps.imports import commit as commit_module

    job = job_for(admin_client)

    def explode(exam):
        raise RuntimeError("database trouble after the images were stored")

    monkeypatch.setattr(commit_module.exam_services, "bump_revision", explode)
    with pytest.raises(RuntimeError):
        commit_module.commit_job(job["id"], {"mode": "new_exam"}, admin_user)
    media = isolated_storage / "media"
    assert files_under(media) == []  # no orphaned files from the rolled-back transaction
    assert Asset.objects.count() == 0
    record = ImportJob.objects.get(pk=job["id"])
    assert record.status == ImportStatus.VALID and stagestore.list_objects(record.staging_dir)  # can be retried


def test_image_store_failure_leaves_no_file(admin_user, monkeypatch, isolated_storage):
    def broken_save(self, *a, **k):
        raise RuntimeError("row insert failed")

    monkeypatch.setattr(Asset, "save", broken_save)
    with pytest.raises(RuntimeError):
        store_image(png("red"), "a.png", admin_user)
    assert files_under(isolated_storage / "media") == []


# --- cleanup: import jobs and staged files ----------------------------------------------------------------------------------


def old_job(admin_client, hours=100) -> ImportJob:
    job = ImportJob.objects.get(pk=job_for(admin_client)["id"])
    ImportJob.objects.filter(pk=job.pk).update(created_at=timezone.now() - timedelta(hours=hours))
    return job


def test_cleanup_dry_run_reports_without_changing_anything(admin_client, admin_user):
    job = old_job(admin_client)
    orphan = store_image(png("red"), "o.png", admin_user)
    age(orphan, 48)
    result = cleanup.run_cleanup(dry_run=True)
    assert [j["id"] for j in result["import_jobs"]["would_expire"]] == [str(job.id)]
    assert [a["id"] for a in result["assets"]["would_delete"]] == [str(orphan.id)]
    assert ImportJob.objects.get(pk=job.pk).status == ImportStatus.VALID
    assert stagestore.list_objects(job.staging_dir)
    assert Asset.objects.filter(pk=orphan.pk).exists() and orphan.file.storage.exists(orphan.file.name)
    assert not AuditLog.objects.filter(action="storage.cleanup").exists()  # nothing deleted, nothing logged


def test_cleanup_expires_old_jobs_and_deletes_their_objects(admin_client):
    old = old_job(admin_client)
    fresh = ImportJob.objects.get(pk=job_for(admin_client)["id"])
    invalid = upload_files(admin_client, {"readme.txt": "x"}).json()
    ImportJob.objects.filter(pk=invalid["id"]).update(created_at=timezone.now() - timedelta(hours=100))
    prefix = old.staging_dir

    result = cleanup.run_cleanup(older_than_hours=48)
    assert sorted(result["import_jobs"]["expired"]) == sorted([str(old.id), invalid["id"]])
    old.refresh_from_db()
    assert old.status == ImportStatus.EXPIRED and old.manifest == {} and old.staging_dir == ""
    assert stagestore.list_objects(prefix) == []
    assert ImportJob.objects.get(pk=fresh.pk).status == ImportStatus.VALID and stagestore.list_objects(fresh.staging_dir)
    assert ImportJob.objects.get(pk=invalid["id"]).status == ImportStatus.EXPIRED
    audits = AuditLog.objects.filter(action="storage.cleanup", target_type="import")
    assert audits.count() == 2
    summary = AuditLog.objects.get(action="storage.cleanup", target_type="storage")
    assert summary.payload["counts"]["import_jobs"] == 2 and str(old.id) in summary.payload["ids"]["import_jobs"]
    # An expired job is neither listed nor committable.
    assert str(old.id) not in {j["id"] for j in admin_client.get(f"{BASE}/jobs").json()["results"]}
    assert commit(admin_client, old.id, mode="new_exam").status_code == 409


def test_cleanup_never_touches_committed_jobs(admin_client):
    result = new_exam(admin_client)
    ImportJob.objects.update(created_at=timezone.now() - timedelta(hours=500))
    cleanup.run_cleanup(older_than_hours=1)
    assert ImportJob.objects.get(pk=result["job_id"]).status == ImportStatus.COMMITTED


def test_job_committed_while_cleanup_is_deciding_is_skipped(admin_client, monkeypatch):
    job = old_job(admin_client)
    original = cleanup._lock_job

    def commit_first(job_id):
        ImportJob.objects.filter(pk=job_id).update(status=ImportStatus.COMMITTED)
        return original(job_id)

    monkeypatch.setattr(cleanup, "_lock_job", commit_first)
    result = cleanup.expire_abandoned_jobs(older_than_hours=48)
    assert result["expired"] == [] and result["skipped"] == [str(job.id)]
    assert ImportJob.objects.get(pk=job.pk).status == ImportStatus.COMMITTED


def test_stray_staging_prefixes_are_swept_but_in_use_ones_are_kept(admin_client, settings):
    job = ImportJob.objects.get(pk=job_for(admin_client)["id"])
    stray = stagestore.StagingSink()
    stray.save_image(png("blue"), "png")
    young = stagestore.StagingSink()
    young.save_image(png("green"), "png")
    import os
    import time

    root = Path(settings.IMPORT_STAGING_ROOT)
    for path in (root / stray.prefix).iterdir():
        old = time.time() - 100 * 3600
        os.utime(path, (old, old))
    os.utime(root / stray.prefix, (time.time() - 100 * 3600,) * 2)
    result = cleanup.sweep_stray_prefixes(older_than_hours=48)
    assert result["deleted"] == [stray.prefix]
    assert stagestore.list_objects(stray.prefix) == []
    assert stagestore.list_objects(young.prefix) and stagestore.list_objects(job.staging_dir)  # too young / in use
    assert AuditLog.objects.filter(action="storage.cleanup", target_type="staging").exists()


# --- cleanup: orphaned images ---------------------------------------------------------------------------------------------------


def test_orphaned_assets_deleted_referenced_and_young_kept(admin_user, isolated_storage):
    orphan = store_image(png("red"), "orphan.png", admin_user)
    in_question = store_image(png("green"), "q.png", admin_user)
    in_option = store_image(png("blue"), "o.png", admin_user)
    in_group = store_image(png("yellow"), "g.png", admin_user)
    young = store_image(png("black"), "young.png", admin_user)
    Question.objects.create(type="mcq", content_md=f"![](asset:{in_question.id})")
    Question.objects.create(type="mcq", content_md="x", definition={"options": [{"id": "a", "content_md": f"![](asset:{in_option.id})"}]})
    PassageGroup.objects.create(content_md=f"![](asset:{in_group.id})")
    for asset in (orphan, in_question, in_option, in_group):
        age(asset, 48)

    result = asset_cleanup.cleanup_orphaned_assets(grace_hours=24, actor=admin_user)
    assert result["deleted"] == [str(orphan.id)] and result["candidates"] == 1
    assert not Asset.objects.filter(pk=orphan.pk).exists() and not orphan.file.storage.exists(orphan.file.name)
    for kept in (in_question, in_option, in_group, young):
        assert Asset.objects.filter(pk=kept.pk).exists() and kept.file.storage.exists(kept.file.name)
    entry = AuditLog.objects.get(action="storage.cleanup", target_type="asset")
    assert entry.target_id == str(orphan.id) and entry.actor == admin_user and entry.payload["sha256"] == orphan.sha256


def test_assets_in_exam_text_nodes_and_published_snapshots_are_kept(admin_user):
    exam = exam_services.create_exam(title="E", template_key="custom", actor=admin_user)
    node = exam.nodes.get()
    a1, a2, a3 = (store_image(png(c), "x.png", admin_user) for c in ("red", "green", "blue"))
    Exam.objects.filter(pk=exam.pk).update(instructions_md=f"![](asset:{a1.id})")
    SectionNode.objects.filter(pk=node.pk).update(instructions_md=f"![](asset:{a2.id})")
    from apps.exams.models import ExamVersion

    ExamVersion.objects.create(
        exam=exam, version=1, snapshot={"asset_index": {str(a3.id): "content"}}, content_hash="0" * 64, published_by=admin_user
    )
    a4 = store_image(png("black"), "unused.png", admin_user)
    for a in (a1, a2, a3, a4):
        age(a, 100)
    result = asset_cleanup.cleanup_orphaned_assets(grace_hours=24)
    assert result["deleted"] == [str(a4.id)]  # exam text, node text and a published snapshot all protect their images


def test_asset_referenced_by_a_staged_manifest_is_kept(admin_client, admin_user):
    asset = store_image(png("red"), "m.png", admin_user)
    age(asset, 100)
    job = ImportJob.objects.get(pk=job_for(admin_client)["id"])
    ImportJob.objects.filter(pk=job.pk).update(manifest={**job.manifest, "note": f"asset:{asset.id}"})
    assert asset_cleanup.cleanup_orphaned_assets(grace_hours=24)["deleted"] == []


def test_a_reference_added_during_cleanup_is_not_deleted(admin_user, monkeypatch):
    """The scan says orphan; before the locked re-check a question starts using the image."""
    asset = store_image(png("red"), "race.png", admin_user)
    age(asset, 100)
    original = asset_cleanup._lock_asset

    def reference_then_lock(asset_id):
        Question.objects.create(type="mcq", content_md=f"now used ![](asset:{asset_id})")
        return original(asset_id)

    monkeypatch.setattr(asset_cleanup, "_lock_asset", reference_then_lock)
    result = asset_cleanup.cleanup_orphaned_assets(grace_hours=24)
    assert result["deleted"] == [] and result["skipped_referenced"] == [str(asset.id)]
    assert Asset.objects.filter(pk=asset.pk).exists() and asset.file.storage.exists(asset.file.name)
    assert not AuditLog.objects.filter(action="storage.cleanup", target_type="asset").exists()


def test_asset_deleted_by_someone_else_meanwhile_is_ignored(admin_user, monkeypatch):
    asset = store_image(png("red"), "gone.png", admin_user)
    age(asset, 100)
    original = asset_cleanup._lock_asset

    def delete_then_lock(asset_id):
        Asset.objects.filter(pk=asset_id).delete()
        return original(asset_id)

    monkeypatch.setattr(asset_cleanup, "_lock_asset", delete_then_lock)
    result = asset_cleanup.cleanup_orphaned_assets(grace_hours=24)
    assert result["deleted"] == [] and result["skipped_locked"] == []


def test_a_row_locked_by_another_transaction_is_skipped(admin_user):
    """A second connection commits an old asset row and keeps it locked while the cleanup runs."""
    import uuid

    asset_id = uuid.uuid4()
    created, release = threading.Event(), threading.Event()
    errors: list[BaseException] = []

    def hold_lock():
        try:
            Asset.objects.create(id=asset_id, file="assets/locked.png", content_type="image/png", size=1, sha256="a" * 64)
            Asset.objects.filter(pk=asset_id).update(created_at=timezone.now() - timedelta(hours=100))
            with transaction.atomic():
                Asset.objects.select_for_update().get(pk=asset_id)
                created.set()
                release.wait(10)
        except BaseException as exc:  # pragma: no cover
            errors.append(exc)
            created.set()
        finally:
            Asset.objects.filter(pk=asset_id).delete()
            connection.close()

    thread = threading.Thread(target=hold_lock)
    thread.start()
    assert created.wait(10)
    try:
        result = asset_cleanup.cleanup_orphaned_assets(grace_hours=24)
    finally:
        release.set()
        thread.join(10)
    assert not errors
    assert result["skipped_locked"] == [str(asset_id)] and result["deleted"] == []


def test_store_image_reuse_locks_the_row_inside_a_transaction(admin_user):
    asset = store_image(png("red"), "a.png", admin_user)
    with transaction.atomic():
        again = store_image(png("red"), "b.png", admin_user)  # identical bytes: re-used, row locked until commit
    assert again.pk == asset.pk and Asset.objects.count() == 1


def test_cleanup_command_dry_run_then_real(admin_client, admin_user, capsys):
    job = old_job(admin_client)
    orphan = store_image(png("red"), "o.png", admin_user)
    age(orphan, 100)
    call_command("cleanup_storage", "--dry-run")
    out = capsys.readouterr().out
    assert str(job.id) in out and str(orphan.id) in out and "Dry run" in out
    assert Asset.objects.filter(pk=orphan.pk).exists()
    call_command("cleanup_storage", "--older-than-hours", "48")
    out = capsys.readouterr().out
    assert "Import jobs expired (were): 1" in out and "Orphaned images deleted (were): 1" in out
    assert not Asset.objects.filter(pk=orphan.pk).exists()


def test_a_second_cleanup_is_refused_while_one_runs():
    if connection.vendor != "postgresql":
        pytest.skip("advisory locks need PostgreSQL")
    with cleanup.advisory_lock() as first:
        assert first is True
        outcome = {}

        def other():
            try:
                outcome["result"] = cleanup.run_cleanup(dry_run=True)
            finally:
                connection.close()

        thread = threading.Thread(target=other)
        thread.start()
        thread.join(15)
    assert outcome["result"] == {"locked": True, "dry_run": True}


# --- format versions ---------------------------------------------------------------------------------------------------------------


def legacy_files() -> dict:
    files = sample_files()
    for path in [p for p in files if p.startswith(("03-pool/", "04-optional/"))]:
        del files[path]
    exam = load(files, "exam.json")
    exam["format_version"] = "1.0"
    dump(files, "exam.json", exam)
    for path in [p for p in files if p.endswith("question.json")]:
        q = load(files, path)
        for key in ("source", "verification_status", "verification_note", "generated_by", "variant_key"):
            q.pop(key, None)
        dump(files, path, q)
    section = load(files, "01-physics/section.json")
    section["settings"] = {"questions": False}
    dump(files, "01-physics/section.json", section)
    return files


def test_a_1_0_archive_is_migrated_to_1_1_in_memory(admin_client):
    body = upload_files(admin_client, legacy_files()).json()
    assert body["status"] == "valid", body["report"]["errors"]
    assert body["format_version"] == "1.0"  # what the archive declared
    assert "migrated_from_older_version" in {w["code"] for w in body["report"]["warnings"]}
    job = ImportJob.objects.get(pk=body["id"])
    assert job.manifest["format_version"] == "1.1" and job.manifest["source_format_version"] == "1.0"
    physics = job.manifest["sections"][0]
    assert physics["policies"] == {"shuffle": False} and physics["settings"] == {}
    exam = Exam.objects.get(pk=new_exam(admin_client, job.id)["exam_id"])
    assert exam.nodes.get(external_id="physics").settings == {"shuffle": False}


def test_migration_function_is_pure_and_explicit():
    raw = {"id": "s", "title": "S", "order": 1, "settings": {"questions": False, "custom": True}}
    migrated = migrate_document("section", raw, "1.0")
    assert migrated["policies"] == {"shuffle": False} and migrated["settings"] == {"custom": True}
    assert raw["settings"] == {"questions": False, "custom": True}  # input untouched
    assert migrate_document("section", raw, "1.1") is raw  # current documents are not touched
    assert migrate_document("exam", {"format_version": "1.0"}, "1.0")["format_version"] == "1.1"
    explicit = {"id": "s", "title": "S", "order": 1, "settings": {"questions": True}, "policies": {"shuffle": False}}
    assert migrate_document("subsection", explicit, "1.0")["policies"] == {"shuffle": False}  # explicit wins


def test_unknown_future_major_version_is_rejected_clearly(admin_client):
    files = sample_files()
    exam = load(files, "exam.json")
    exam["format_version"] = "2.0"
    dump(files, "exam.json", exam)
    body = upload_files(admin_client, files).json()
    assert body["status"] == "invalid"
    error = next(e for e in body["report"]["errors"] if e["code"] == "unsupported_version")
    assert "2.0" in error["message"] and "newer Paperline" in error["message"]
    assert len(body["report"]["errors"]) == 1  # no cascade of unrelated errors


def test_garbage_version_and_newer_minor(admin_client):
    files = sample_files()
    exam = load(files, "exam.json")
    exam["format_version"] = "1.7"
    dump(files, "exam.json", exam)
    body = upload_files(admin_client, files).json()
    assert body["status"] == "valid" and "newer_minor_version" in {w["code"] for w in body["report"]["warnings"]}
    exam["format_version"] = "banana"
    dump(files, "exam.json", exam)
    assert upload_files(admin_client, files).json()["status"] == "invalid"


def test_schema_endpoint_reports_versions(admin_client):
    body = admin_client.get(f"{BASE}/schemas").json()
    assert body["format_version"] == "1.1" and body["supported_versions"] == ["1.0", "1.1"]
    q = body["schemas"]["question"]["properties"]
    assert {"variant_key", "source", "generated_by", "verification_status", "verification_note", "pin_position"} <= set(q)
    assert "policies" in body["schemas"]["section"]["properties"]


# --- format 1.1 content ----------------------------------------------------------------------------------------------------------------------


def test_sample_is_1_1_and_covers_pool_variants_limits_verification_images(admin_client):
    files = sample_files()
    assert load(files, "exam.json")["format_version"] == "1.1"
    pool = load(files, "03-pool/section.json")
    assert pool["policies"]["pool"] == {"draw": 3}
    keys = [load(files, p) for p in files if p.endswith("question.json")]
    assert sum(1 for q in keys if q.get("variant_key") == "pool-multiplication") == 2
    assert any(q.get("pin_position") for q in keys)
    assert load(files, "04-optional/section.json")["policies"]["response_limit"] == {"count": 2, "mode": "limit"}
    assert any(q.get("verification_status") == "verified" for q in keys) and any(q.get("generated_by") == "ai" for q in keys)
    assert any("assets/" in files[p] for p in files if p.endswith("solution.md"))  # a solution image
    body = upload_files(admin_client, files).json()
    assert body["status"] == "valid" and body["report"]["warnings"] == []


def test_import_applies_node_policies_variant_keys_and_pins(admin_client):
    exam = Exam.objects.get(pk=new_exam(admin_client)["exam_id"])
    pool = exam.nodes.get(external_id="pool")
    assert pool.settings["pool"] == {"draw": 3} and pool.settings["shuffle"] is True
    assert exam.nodes.get(external_id="optional").settings["response_limit"] == {"count": 2, "mode": "limit"}
    items = {i.question.external_id: i for i in ExamItem.objects.filter(exam=exam)}
    assert items["pool-always"].pin_position is True
    assert items["pool-var-a1"].variant_key == "pool-multiplication" == items["pool-var-a2"].variant_key
    assert items["pool-prime"].variant_key == ""


def test_round_trip_keeps_policies_variants_verification_and_images(admin_client):
    first = Exam.objects.get(pk=new_exam(admin_client, trust_verification=True)["exam_id"])
    data = admin_client.get(f"{BASE}/export/{first.id}").content
    import zipfile

    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        files = {n: zf.read(n) for n in zf.namelist() if not n.endswith("/")}
    exam_json = json.loads(files["exam.json"])
    assert exam_json["format_version"] == "1.1"
    section_docs = {json.loads(v)["id"]: json.loads(v) for k, v in files.items() if k.endswith("/section.json")}
    assert section_docs["pool"]["policies"]["pool"] == {"draw": 3}
    assert section_docs["optional"]["policies"]["response_limit"] == {"count": 2, "mode": "limit"}
    questions = {json.loads(v)["id"]: json.loads(v) for k, v in files.items() if k.endswith("/question.json")}
    assert questions["pool-var-a1"]["variant_key"] == "pool-multiplication" and questions["pool-always"]["pin_position"] is True
    assert questions["phys-mcq-energy"]["verification_status"] == "verified"  # trusted on the first import
    assert questions["pool-prime"]["source"] == "ai_import" and questions["pool-prime"]["generated_by"] == "ai"
    assert questions["pool-prime"]["verification_status"] == "needs_review" and "AI assistant" in questions["pool-prime"]["verification_note"]
    assert sum(1 for k in files if "/assets/" in k) == 4

    # Re-import the export (as a different installation would): same structure, nothing lost.
    Question.objects.all().update(external_id="")
    job = upload(admin_client, data).json()
    assert job["status"] == "valid", job["report"]["errors"]
    second = Exam.objects.get(pk=new_exam(admin_client, job["id"], trust_verification=True)["exam_id"])
    assert second.nodes.get(external_id="pool").settings["pool"] == {"draw": 3}
    items = {i.question.external_id: i for i in ExamItem.objects.filter(exam=second)}
    assert items["pool-var-a2"].variant_key == "pool-multiplication"
    assert items["pool-prime"].question.verification_status == Verification.NEEDS_REVIEW
    assert items["phys-mcq-energy"].question.verification_status == Verification.VERIFIED


def test_policy_and_variant_diagnostics(admin_client):
    files = sample_files()
    pool = load(files, "03-pool/section.json")
    pool["policies"]["pool"] = {"draw": 9}
    dump(files, "03-pool/section.json", pool)
    optional = load(files, "04-optional/section.json")
    optional["policies"]["response_limit"] = {"count": 7, "mode": "best_of"}
    dump(files, "04-optional/section.json", optional)
    lone = load(files, "04-optional/001-arithmetic-1/question.json")
    lone["variant_key"] = "lonely"
    dump(files, "04-optional/001-arithmetic-1/question.json", lone)
    warnings = {w["code"] for w in upload_files(admin_client, files).json()["report"]["warnings"]}
    assert {"pool_draw_exceeds_questions", "response_limit_exceeds_questions", "variant_without_pool", "single_variant"} <= warnings


@pytest.mark.parametrize(
    "policies",
    [{"pool": {"draw": 0}}, {"response_limit": {"count": 2, "mode": "weird"}}, {"navigation": "sideways"}, {"bogus": 1}],
)
def test_invalid_node_policies_are_rejected(admin_client, policies):
    files = sample_files()
    section = load(files, "03-pool/section.json")
    section["policies"] = policies
    dump(files, "03-pool/section.json", section)
    body = upload_files(admin_client, files).json()
    assert body["status"] == "invalid"
    assert any(e["path"] == "03-pool/section.json" for e in body["report"]["errors"])


def test_unknown_answer_key_and_definition_keys_are_left_to_the_grading_engine(admin_client):
    """The ZIP schema must not pre-reject keys the grading module may accept (sig-figs rules, MSQ limits)."""
    files = sample_files()
    path = "03-pool/005-square-root/question.json"
    q = load(files, path)
    q["answer_key"]["future_key"] = 1
    dump(files, path, q)
    body = upload_files(admin_client, files).json()
    assert not any(e["code"] == "schema_invalid" and e["path"] == path for e in body["report"]["errors"])  # the schema leaves it to grading.api


def test_numeric_precision_rules_import(admin_client):
    files = sample_files()
    path = "04-optional/001-arithmetic-1/question.json"
    q = load(files, path)
    q["definition"] = {}
    q["answer_key"] = {"accepted": [{"type": "significant_figures", "value": "7.0", "figures": 2}]}
    dump(files, path, q)
    body = upload_files(admin_client, files).json()
    assert body["status"] == "valid", body["report"]["errors"]


# --- provenance and verification on import ---------------------------------------------------------------------------------------------------


def test_imported_questions_start_unverified_with_source_from_the_archive(admin_client):
    new_exam(admin_client)
    by_id = {q.external_id: q for q in Question.objects.all()}
    assert by_id["phys-vt-graph"].source == QuestionSource.IMPORT and by_id["phys-vt-graph"].verification_status == "unverified"
    # The archive claims "verified" for phys-mcq-energy, but nobody vouched for it: unverified.
    assert by_id["phys-mcq-energy"].verification_status == Verification.UNVERIFIED
    ai = by_id["pool-prime"]
    assert ai.source == QuestionSource.AI_IMPORT and ai.verification_status == Verification.NEEDS_REVIEW and "AI assistant" in ai.verification_note


def test_trust_verification_honours_verified_but_never_for_ai_content(admin_client, admin_user):
    files = sample_files()
    ai_path = "03-pool/004-prime/question.json"
    q = load(files, ai_path)
    q["verification_status"] = "verified"
    dump(files, ai_path, q)
    job = job_for(admin_client, files)
    assert "ai_verified_ignored" in {w["code"] for w in job["report"]["warnings"]}
    new_exam(admin_client, job["id"], trust_verification=True)
    by_id = {x.external_id: x for x in Question.objects.all()}
    assert by_id["phys-mcq-energy"].verification_status == Verification.VERIFIED and by_id["phys-mcq-energy"].verified_by == admin_user
    assert by_id["pool-prime"].verification_status == Verification.UNVERIFIED  # AI content is never trusted as verified
    assert by_id["phys-vt-graph"].verification_status == Verification.UNVERIFIED


def test_image_only_question_imports_and_is_valid(admin_client):
    new_exam(admin_client)
    q = Question.objects.get(external_id="math-img-triangle")
    assert q.content_md.startswith("![") and "asset:" in q.content_md and q.has_image
    from apps.questions.services import question_issues

    assert [i for i in question_issues(q) if i.level == "error"] == []


def test_import_job_tree_exposes_verification_for_the_workspace(admin_client):
    body = job_for(admin_client)
    flat = []

    def walk(node):
        for e in node["entries"]:
            flat.extend([e] if e["kind"] == "question" else e["questions"])
        for s in node.get("subsections", []):
            walk(s)

    for section in body["tree"]["sections"]:
        walk(section)
    by_id = {q["id"]: q for q in flat}
    assert by_id["pool-prime"]["generated_by"] == "ai" and by_id["pool-prime"]["verification_status"] == "needs_review"
    assert by_id["phys-mcq-energy"]["verification_status"] == "verified"
    assert by_id["pool-var-a1"]["variant_key"] == "pool-multiplication"
    assert "answer_key" not in json.dumps(body["tree"])
    assert body["tree"]["sections"][2]["policies"]["pool"] == {"draw": 3}


# --- selective import --------------------------------------------------------------------------------------------------------------------------


def test_selective_import_by_question_ids(admin_client):
    job = job_for(admin_client)
    result = new_exam(admin_client, job["id"], include={"question_ids": ["phys-vt-graph", "phys-grp-current", "math-pi"]})
    assert result["counts"]["questions_created"] == 3 and result["selection"] == {"mode": "questions", "questions": 3}
    assert {q.external_id for q in Question.objects.all()} == {"phys-vt-graph", "phys-grp-current", "math-pi"}
    exam = Exam.objects.get(pk=result["exam_id"])
    # Only the sections / subsections that receive something exist; a group member keeps its passage.
    titles = sorted(n.title for n in exam.nodes.all())
    assert titles == ["Comprehension", "Mathematics", "Physics", "Short answers"]
    assert Question.objects.get(external_id="phys-grp-current").group.external_id == "grp-circuit"
    assert result["counts"]["presets_created"] == 0  # the custom preset is used only by a question that was not selected
    assert not GradingPresetExists("sample-numerical-3-0")


def GradingPresetExists(key: str) -> bool:
    from apps.grading.models import GradingPreset

    return GradingPreset.objects.filter(key=key).exists()


def test_selective_import_by_sections(admin_client):
    result = new_exam(admin_client, include={"section_ids": ["pool", "physics-passage"]})
    assert result["selection"]["mode"] == "sections" and result["counts"]["questions_created"] == 7
    assert {q.external_id for q in Question.objects.all()} == {
        "pool-always", "pool-var-a1", "pool-var-a2", "pool-prime", "pool-sqrt", "phys-grp-current", "phys-grp-voltage",
    }
    exam = Exam.objects.get(pk=result["exam_id"])
    assert exam.nodes.get(external_id="pool").settings["pool"] == {"draw": 3}  # node policies travel with the node


def test_selective_import_needs_decisions_only_for_selected_duplicates(admin_client):
    new_exam(admin_client, include={"question_ids": ["math-pi"]})
    job = job_for(admin_client)
    again = commit(admin_client, job["id"], mode="new_exam", include={"question_ids": ["math-text-centroid"]})
    assert again.status_code == 201  # math-pi already exists but is not selected: no decision needed
    job = job_for(admin_client)
    clash = commit(admin_client, job["id"], mode="new_exam", include={"question_ids": ["math-pi"]})
    assert clash.status_code == 400 and clash.json()["error"]["code"] == "unresolved_conflicts"


@pytest.mark.parametrize(
    "include",
    [
        {"question_ids": ["nope"]},
        {"section_ids": ["nope"]},
        {"question_ids": []},
        {"question_ids": ["math-pi"], "section_ids": ["maths"]},
        {},
        {"question_ids": ["math-pi"], "extra": 1},
        "math-pi",
    ],
)
def test_selective_import_validation(admin_client, include):
    job = job_for(admin_client)
    resp = commit(admin_client, job["id"], mode="new_exam", include=include)
    assert resp.status_code == 400, resp.content
    assert not Question.objects.exists() and not Exam.objects.exists()  # nothing was created


def test_selecting_only_a_skipped_duplicate_imports_nothing(admin_client):
    new_exam(admin_client)
    job = job_for(admin_client)
    resp = commit(admin_client, job["id"], mode="new_exam", include={"question_ids": ["math-pi"]}, duplicates={"math-pi": "skip"})
    assert resp.status_code == 400 and "Nothing would be imported" in resp.json()["error"]["message"]


def test_selective_merge_into_a_draft(admin_client, admin_user):
    exam = exam_services.create_exam(title="Target", template_key="custom", actor=admin_user)
    section = exam.nodes.get()
    resp = commit(
        admin_client,
        job_for(admin_client)["id"],
        mode="merge",
        target_exam_id=str(exam.id),
        include={"question_ids": ["math-pi", "pool-prime"]},
        nodes={"maths": {"action": "existing", "node_id": str(section.id)}, "math-short": {"action": "existing", "node_id": str(section.id)}, "pool": {"action": "existing", "node_id": str(section.id)}},
    )
    assert resp.status_code == 200, resp.content
    assert sorted(i.question.external_id for i in section.items.all()) == ["math-pi", "pool-prime"]


# --- validator tooling -------------------------------------------------------------------------------------------------------------------------------


TOOL = Path(django_settings.BASE_DIR).parent / "tools" / "paperline_zip_validator.py"


def run_tool(path: Path, *extra: str) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, str(TOOL), str(path), "--json", *extra], capture_output=True, text=True, timeout=120, cwd=path.parent
    )
    return proc.returncode, json.loads(proc.stdout)


def test_standalone_validator_accepts_the_sample(tmp_path):
    path = tmp_path / "sample.zip"
    path.write_bytes(zip_bytes(sample_files()))
    code, report = run_tool(path)
    assert code == 0 and report["valid"] is True, report["errors"]
    assert report["summary"]["questions"] == 21 and report["summary"]["assets"] == 4
    assert "grading" in report["note"].lower()
    assert {w["code"] for w in report["warnings"]} == {"preset_not_in_archive"}  # library presets cannot be checked offline


def test_standalone_validator_works_without_jsonschema_and_with_the_built_in_engine(tmp_path):
    path = tmp_path / "sample.zip"
    path.write_bytes(zip_bytes(sample_files()))
    code = (
        "import sys, json; sys.modules['jsonschema'] = None; sys.path.insert(0, %r); import paperline_zip_validator as v; "
        "r = v.validate_file(__import__('pathlib').Path(%r), None); print(r['schema_engine'])" % (str(TOOL.parent), str(path))
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60).stdout.strip()
    assert out == "none"  # without schemas there is nothing to run against...
    schemas = str(Path(django_settings.BASE_DIR).parent / "docs" / "schemas")
    code2 = code.replace("None)", "__import__('pathlib').Path(%r))" % schemas)
    out2 = subprocess.run([sys.executable, "-c", code2], capture_output=True, text=True, timeout=60).stdout.strip()
    assert out2 == "built-in"


def test_standalone_validator_built_in_engine_finds_schema_errors(tmp_path):
    files = sample_files()
    q = load(files, "01-physics/001-velocity-time-graph/question.json")
    q["difficulty"] = "impossible"
    q["bogus"] = True
    dump(files, "01-physics/001-velocity-time-graph/question.json", q)
    path = tmp_path / "bad.zip"
    path.write_bytes(zip_bytes(files))
    code = (
        "import sys, json; sys.modules['jsonschema'] = None; sys.path.insert(0, %r); import paperline_zip_validator as v; "
        "from pathlib import Path; r = v.validate_file(Path(%r), Path(%r)); print(json.dumps([e['message'] for e in r['errors']]))"
        % (str(TOOL.parent), str(path), str(Path(django_settings.BASE_DIR).parent / "docs" / "schemas"))
    )
    out = json.loads(subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60).stdout)
    assert any("difficulty" in m for m in out) and any("bogus" in m and "unknown field" in m for m in out)


def test_standalone_validator_reports_broken_archives(tmp_path):
    files = sample_files()
    files["01-physics/001-velocity-time-graph/question.md"] = "![x](assets/missing.png)"
    files["notes.txt"] = "stray"
    files["../evil.json"] = "{}"
    files["03-pool/section.json"] = files["03-pool/section.json"].replace('"order": 3', '"order": 1')
    exam = load(files, "exam.json")
    path = tmp_path / "broken.zip"
    path.write_bytes(zip_bytes(files))
    code, report = run_tool(path)
    assert code == 1 and report["valid"] is False
    found = {e["code"] for e in report["errors"]}
    assert {"missing_asset", "file_not_allowed", "unsafe_path", "duplicate_order"} <= found
    exam["format_version"] = "3.0"
    files["exam.json"] = json.dumps(exam)
    path.write_bytes(zip_bytes({k: v for k, v in files.items() if not k.startswith("..")}))
    code, report = run_tool(path)
    assert code == 1 and any(e["code"] == "unsupported_version" for e in report["errors"])


def test_standalone_validator_matches_the_server_on_the_same_archives(tmp_path, admin_client):
    """Hard errors found by the tool are errors on the server too (spot-check several break types)."""
    breakers = {
        "missing_image": lambda f: f.__setitem__("01-physics/001-velocity-time-graph/question.md", "![x](assets/nope.png)"),
        "bad_json": lambda f: f.__setitem__("01-physics/section.json", "{not json"),
        "duplicate_id": lambda f: f.__setitem__("02-mathematics/section.json", f["02-mathematics/section.json"].replace('"maths"', '"physics"')),
        "extra_file": lambda f: f.__setitem__("run.exe", "MZ"),
    }
    for name, break_it in breakers.items():
        files = sample_files()
        break_it(files)
        path = tmp_path / f"{name}.zip"
        path.write_bytes(zip_bytes(files))
        code, report = run_tool(path)
        server = upload(admin_client, path.read_bytes()).json()
        assert code == 1 and server["status"] == "invalid", name
        assert {e["code"] for e in report["errors"]} & {e["code"] for e in server["report"]["errors"]}, name


def test_validate_paper_zip_command(tmp_path, capsys):
    good = tmp_path / "good.zip"
    good.write_bytes(zip_bytes(sample_files()))
    call_command("validate_paper_zip", str(good))
    out = capsys.readouterr().out
    assert "0 error(s)" in out and "format 1.1" in out
    assert not ImportJob.objects.exists()  # no job was created
    assert not any((tmp_path / "staging").rglob("*.png"))  # nothing was staged

    files = sample_files()
    files["03-pool/001-always-included/question.json"] = "{"
    bad = tmp_path / "bad.zip"
    bad.write_bytes(zip_bytes(files))
    with pytest.raises(SystemExit) as exc:
        call_command("validate_paper_zip", str(bad), "--json")
    assert exc.value.code == 1
    report = json.loads(capsys.readouterr().out)
    assert report["valid"] is False and any(e["code"] == "invalid_json" for e in report["errors"])


# --- prompt v2 ----------------------------------------------------------------------------------------------------------------------------------------------


def prompt(client, **params) -> str:
    resp = client.get(f"{BASE}/prompt", params)
    assert resp.status_code == 200, resp.content
    return resp.content.decode()


def test_prompt_modes_and_options(admin_client):
    complete = prompt(admin_client)
    assert "Mode: complete paper" in complete and "format 1.1" in complete
    assert "`significant_figures`" in complete and "`decimal_places`" in complete and "max_selections" in complete
    assert "mcq-4-1@1" in complete and "key@version" in complete or "`mcq-4-1@1`" in complete
    assert "Diagrams and figures" in complete and "separate image file" in complete
    assert "Ambiguities" in complete and "Missing information" in complete and "never invent" in complete.lower()
    assert "never `verified`" in complete

    selected = prompt(admin_client, mode="selected_sections", sections="Physics Section A; Chemistry Q1-20")
    assert "Mode: selected sections only" in selected and "Physics Section A; Chemistry Q1-20" in selected
    assert admin_client.get(f"{BASE}/prompt", {"mode": "selected_sections"}).status_code == 400

    solve = prompt(admin_client, mode="solve_supplied", verify_solutions="1")
    assert "Mode: solve the supplied questions" in solve and '"generated_by": "ai"' in solve and "ai_import" in solve
    assert "Solution checking" in solve

    plain = prompt(admin_client, preserve_diagrams="0", report_issues="0", verify_solutions="0")
    assert "does **not** need images" in plain and "Ambiguities" not in plain.split("## Your reply must contain")[1]
    assert admin_client.get(f"{BASE}/prompt", {"mode": "bogus"}).status_code == 400


def test_prompt_lists_the_current_preset_catalogue_with_strategies_and_types(admin_client):
    text = prompt(admin_client)
    assert "| `preset` value | Name | Strategy | Question types | Marking |" in text
    row = next(line for line in text.splitlines() if line.startswith("| `mcq-4-1@1`"))
    assert "`fixed`" in row and "`mcq`" in row


def test_prompt_worked_example_imports_cleanly(admin_client):
    from apps.imports.prompt import EXAMPLE_FILES

    body = upload(admin_client, zip_bytes(dict(EXAMPLE_FILES))).json()
    assert body["status"] == "valid", body["report"]["errors"]
