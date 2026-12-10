"""Committing: new exams, merges, duplicates, preset conflicts and the "never overwrite" guarantees."""

import pytest
from django.contrib.auth import get_user_model

from apps.common.models import AuditLog
from apps.exams import services as exam_services
from apps.exams.models import Exam, ExamStatus, ExamItem, NodeKind, SectionNode
from apps.grading.models import GradingPreset, GradingPresetVersion
from apps.imports.models import ImportJob
from apps.questions.models import Asset, PassageGroup, Question

from .helpers import BASE, commit, load, dump, sample_files, upload_files

pytestmark = pytest.mark.django_db


def job_for(client, files=None):
    body = upload_files(client, files or sample_files()).json()
    assert body["status"] == "valid", body["report"]["errors"]
    return body


def new_exam(client, job_id=None, **extra):
    job_id = job_id or job_for(client)["id"]
    resp = commit(client, job_id, mode="new_exam", **extra)
    assert resp.status_code == 201, resp.content
    return resp.json()


# --- new_exam --------------------------------------------------------------------------------------------


def test_sample_imports_into_a_clean_draft(admin_client):
    result = new_exam(admin_client)
    exam = Exam.objects.get(pk=result["exam_id"])
    assert exam.status == ExamStatus.DRAFT and exam.published_version_id is None
    assert exam.title == "Paperline sample examination"
    assert result["counts"]["questions_created"] == 21
    assert result["counts"]["groups_created"] == 1
    assert result["counts"]["presets_created"] == 1
    assert result["counts"]["assets_stored"] == 4
    assert result["counts"]["sections_created"] == 4 and result["counts"]["subsections_created"] == 4
    report = exam_services.paper_report(exam)
    assert report["error_count"] == 0, report["issues"]
    assert report["totals"]["questions"] == 21
    assert result["paper"]["error_count"] == 0


def test_imported_content_is_faithful(admin_client):
    result = new_exam(admin_client)
    exam = Exam.objects.get(pk=result["exam_id"])
    q = Question.objects.get(external_id="phys-vt-graph")
    assert q.type == "mcq" and q.preset_version.ref == "mcq-4-1@1"
    assert q.answer_key == {"correct": ["c"]}
    assert "assets/" not in q.content_md and "asset:" in q.content_md
    assert "asset:" in q.solution_md  # the solution image
    assert Asset.objects.count() == 4
    # Passage group with two member questions, kept together.
    group = PassageGroup.objects.get(external_id="grp-circuit")
    assert group.questions.count() == 2 and "asset:" in group.content_md
    # Custom preset arrived as a new, non-builtin preset.
    preset = GradingPreset.objects.get(key="sample-numerical-3-0")
    assert not preset.is_builtin and preset.versions.get().params["correct"] == "3"
    # Section tree and timing.
    sections = list(exam.nodes.filter(parent__isnull=True).order_by("order"))
    assert [s.title for s in sections] == ["Physics", "Mathematics", "Pool: 3 of 5 questions", "Optional: attempt any two"]
    assert [s.external_id for s in sections] == ["physics", "maths", "pool", "optional"]
    assert exam.timing_mode == "window" and exam.duration_seconds == 7200 and exam.opens_at is not None
    assert exam.policies["shuffle"]["options"] is True and exam.policies["calculator"] == "scientific"
    direct = ExamItem.objects.filter(node=sections[0]).get()
    assert direct.question.external_id == "phys-vt-graph"


def test_commit_writes_audit_and_marks_job(admin_client, admin_user):
    job = job_for(admin_client)
    result = new_exam(admin_client, job["id"])
    record = ImportJob.objects.get(pk=job["id"])
    assert record.status == "committed" and str(record.committed_exam_id) == result["exam_id"]
    assert record.staging_dir == ""
    assert AuditLog.objects.filter(action="import.commit", target_id=job["id"], actor=admin_user).exists()
    detail = admin_client.get(f"{BASE}/jobs/{job['id']}").json()
    assert detail["status"] == "committed" and detail["committed_exam_id"] == result["exam_id"]


def test_second_commit_is_rejected(admin_client):
    job = job_for(admin_client)
    new_exam(admin_client, job["id"])
    resp = commit(admin_client, job["id"], mode="new_exam")
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "already_committed"


def test_title_override(admin_client):
    result = new_exam(admin_client, title="Mock test 7")
    assert Exam.objects.get(pk=result["exam_id"]).title == "Mock test 7"


def test_invalid_job_cannot_be_committed(admin_client):
    files = sample_files()
    files["notes.txt"] = "x"
    body = upload_files(admin_client, files).json()
    resp = commit(admin_client, body["id"], mode="new_exam")
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "import_not_valid"


def test_bad_payloads(admin_client):
    job = job_for(admin_client)
    assert commit(admin_client, job["id"], mode="sideways").status_code == 400
    assert commit(admin_client, job["id"], mode="merge").status_code == 400  # no target
    assert commit(admin_client, job["id"], mode="new_exam", surprise=1).status_code == 400
    assert commit(admin_client, job["id"], mode="new_exam", nodes={"physics": {"action": "skip"}}).status_code == 400
    assert commit(admin_client, job["id"], mode="new_exam", duplicates={"nope": "skip"}).status_code == 400
    assert ImportJob.objects.get(pk=job["id"]).status == "valid"  # nothing happened


def test_atomicity_nothing_is_created_when_a_commit_fails(admin_client):
    job = job_for(admin_client)
    before = (Question.objects.count(), Exam.objects.count(), Asset.objects.count(), GradingPreset.objects.count())
    resp = commit(admin_client, job["id"], mode="new_exam", duplicates={"phys-vt-graph": "use_existing"})
    assert resp.status_code == 400
    assert before == (Question.objects.count(), Exam.objects.count(), Asset.objects.count(), GradingPreset.objects.count())


# --- duplicates -------------------------------------------------------------------------------------------


def test_duplicates_must_be_resolved(admin_client):
    new_exam(admin_client)
    job = job_for(admin_client)
    assert len(job["conflicts"]["duplicates"]) == 21
    assert [p["status"] for p in job["conflicts"]["presets"]] == ["identical"]
    resp = commit(admin_client, job["id"], mode="new_exam")
    assert resp.status_code == 400
    error = resp.json()["error"]
    assert error["code"] == "unresolved_conflicts" and len(error["details"]["duplicates"]) == 21


def all_decisions(decision):
    ids = [load(sample_files(), p)["id"] for p in sample_files() if p.endswith("question.json")]
    return {qid: decision for qid in ids}


def test_duplicates_copy_never_overwrites(admin_client):
    first = new_exam(admin_client)
    original = {q.external_id: (q.id, q.content_md, q.answer_key, q.revision) for q in Question.objects.all()}
    job = job_for(admin_client)
    result = new_exam(admin_client, job["id"], duplicates=all_decisions("copy"))
    assert result["exam_id"] != first["exam_id"]
    assert result["counts"]["questions_copied"] == 21
    assert Question.objects.count() == 42
    for ext, (pk, content, key, revision) in original.items():
        q = Question.objects.get(pk=pk)
        assert (q.external_id, q.content_md, q.answer_key, q.revision) == (ext, content, key, revision)
        assert Question.objects.filter(external_id=f"{ext}-copy").exists()
    assert exam_services.paper_report(Exam.objects.get(pk=result["exam_id"]))["error_count"] == 0
    # A third import gets -copy2 ids rather than colliding.
    third = job_for(admin_client)
    again = new_exam(admin_client, third["id"], duplicates=all_decisions("copy"))
    assert again["counts"]["questions_copied"] == 21
    assert Question.objects.filter(external_id="phys-vt-graph-copy2").exists()


def test_duplicates_use_existing_places_the_bank_question(admin_client):
    new_exam(admin_client)
    ids = {q.external_id: q.id for q in Question.objects.all()}
    job = job_for(admin_client)
    result = new_exam(admin_client, job["id"], duplicates=all_decisions("use_existing"))
    assert result["counts"]["questions_created"] == 0 and result["counts"]["questions_reused"] == 21
    assert Question.objects.count() == 21
    exam = Exam.objects.get(pk=result["exam_id"])
    assert {i.question_id for i in exam.items.all()} == set(ids.values())
    assert exam_services.paper_report(exam)["error_count"] == 0


def test_duplicates_skip_and_mixed(admin_client):
    new_exam(admin_client)
    job = job_for(admin_client)
    decisions = all_decisions("skip")
    decisions["phys-mcq-energy"] = "use_existing"
    decisions["math-pi"] = "copy"
    result = new_exam(admin_client, job["id"], duplicates=decisions)
    assert result["counts"]["questions_skipped"] == 19
    assert result["counts"]["questions_reused"] == 1 and result["counts"]["questions_created"] == 1
    assert Question.objects.count() == 22


def test_everything_skipped_is_rejected(admin_client):
    new_exam(admin_client)
    job = job_for(admin_client)
    resp = commit(admin_client, job["id"], mode="new_exam", duplicates=all_decisions("skip"))
    assert resp.status_code == 400 and "Nothing would be imported" in resp.json()["error"]["message"]


def test_use_existing_needs_an_existing_question(admin_client):
    job = job_for(admin_client)
    resp = commit(admin_client, job["id"], mode="new_exam", duplicates={"phys-vt-graph": "use_existing"})
    assert resp.status_code == 400


# --- preset conflicts ---------------------------------------------------------------------------------------


def make_conflicting_preset(strategy_params=None):
    preset = GradingPreset.objects.create(key="sample-numerical-3-0", name="Someone else's preset")
    return GradingPresetVersion.objects.create(
        preset=preset, version=1, strategy="fixed", params=strategy_params or {"correct": "10", "incorrect": "-5", "unanswered": "0"}
    )


def test_preset_conflict_requires_explicit_resolution(admin_client):
    existing = make_conflicting_preset()
    job = job_for(admin_client)
    (preset,) = job["conflicts"]["presets"]
    assert preset["status"] == "conflict" and preset["needs_resolution"]
    assert job["summary"]["presets_conflicting"] == 1
    resp = commit(admin_client, job["id"], mode="new_exam")
    assert resp.status_code == 400
    error = resp.json()["error"]
    assert error["code"] == "unresolved_conflicts" and error["details"]["presets"][0]["ref"] == "sample-numerical-3-0@1"
    assert Exam.objects.count() == 0 and Question.objects.count() == 0
    existing.refresh_from_db()
    assert existing.params["correct"] == "10"


def test_preset_conflict_use_existing(admin_client):
    existing = make_conflicting_preset()
    job = job_for(admin_client)
    result = new_exam(admin_client, job["id"], preset_resolutions={"sample-numerical-3-0@1": "use_existing"})
    assert result["counts"]["presets_created"] == 0
    assert Question.objects.get(external_id="phys-num-g").preset_version_id == existing.id
    existing.refresh_from_db()
    assert existing.params["correct"] == "10"  # never overwritten


def test_preset_conflict_import_as_new_key(admin_client):
    existing = make_conflicting_preset()
    job = job_for(admin_client)
    result = new_exam(admin_client, job["id"], preset_resolutions={"sample-numerical-3-0@1": "import_as:sample-numeric-b"})
    assert result["counts"]["presets_created"] == 1
    q = Question.objects.get(external_id="phys-num-g")
    assert q.preset_version.ref == "sample-numeric-b@1" and q.preset_version.params["correct"] == "3"
    assert GradingPresetVersion.objects.get(pk=existing.pk).params["correct"] == "10"


def test_preset_resolution_validation(admin_client):
    make_conflicting_preset()
    job = job_for(admin_client)
    for bad in ("import_as:sample-numerical-3-0", "import_as:Bad Key!", "import_as:mcq-4-1", "whatever"):
        resp = commit(admin_client, job["id"], mode="new_exam", preset_resolutions={"sample-numerical-3-0@1": bad})
        assert resp.status_code == 400, bad
    resp = commit(admin_client, job["id"], mode="new_exam", preset_resolutions={"mcq-4-1@1": "use_existing"})
    assert resp.status_code == 400


def test_identical_preset_is_reused_not_duplicated(admin_client):
    new_exam(admin_client)
    job = job_for(admin_client)
    result = new_exam(admin_client, job["id"], duplicates=all_decisions("copy"))
    assert result["counts"]["presets_created"] == 0
    assert GradingPresetVersion.objects.filter(preset__key="sample-numerical-3-0").count() == 1


def test_version_missing_needs_import_as(admin_client):
    preset = GradingPreset.objects.create(key="sample-numerical-3-0", name="Other")
    GradingPresetVersion.objects.create(preset=preset, version=2, strategy="fixed", params={"correct": "1"})
    job = job_for(admin_client)
    assert job["conflicts"]["presets"][0]["status"] == "version_missing"
    resp = commit(admin_client, job["id"], mode="new_exam", preset_resolutions={"sample-numerical-3-0@1": "use_existing"})
    assert resp.status_code == 400
    assert commit(admin_client, job["id"], mode="new_exam", preset_resolutions={"sample-numerical-3-0@1": "import_as:sample-numeric-c"}).status_code == 201


# --- merge ----------------------------------------------------------------------------------------------------


@pytest.fixture
def target(admin_user):
    """A draft exam with one section, one subsection and one bank question already placed."""
    exam = exam_services.create_exam(title="Target", template_key="custom", actor=admin_user)
    section = exam.nodes.get(parent__isnull=True)
    sub = exam_services.add_node(exam, kind=NodeKind.SUBSECTION, title="Existing sub", parent=section)
    existing = Question.objects.create(
        external_id="pre-existing",
        type="mcq",
        content_md="Pre-existing question",
        definition={"options": [{"id": "a", "content_md": "x"}, {"id": "b", "content_md": "y"}]},
        answer_key={"correct": ["a"]},
        preset_version=GradingPresetVersion.objects.get(preset__key="mcq-4-1", version=1),
    )
    exam_services.add_items(exam, sub, [existing.id])
    return exam, section, sub, existing


def merge(client, job_id, exam, **extra):
    return commit(client, job_id, mode="merge", target_exam_id=str(exam.id), **extra)


def test_merge_with_mapping_new_section_and_position(admin_client, target):
    exam, section, sub, existing = target
    job = job_for(admin_client)
    resp = merge(
        admin_client,
        job["id"],
        exam,
        nodes={
            "physics": {"action": "existing", "node_id": str(section.id)},  # physics' direct question -> existing section
            "physics-choice": {"action": "existing", "node_id": str(sub.id)},  # choice questions -> existing subsection
            "physics-numerical": {"action": "skip"},
            "physics-passage": {"action": "create"},  # new subsection under the *existing* section
            # "maths" and "math-short" default to create: a brand-new section
        },
        placements={
            "phys-mcq-energy": {"action": "existing", "node_id": str(sub.id), "position": 0},
            "phys-tf-volt": {"action": "skip"},
        },
    )
    assert resp.status_code == 200, resp.content
    body = resp.json()
    assert body["created_exam"] is False and body["exam_id"] == str(exam.id)
    exam.refresh_from_db()
    assert exam.status == ExamStatus.DRAFT
    titles = [(n.kind, n.title, n.parent.title if n.parent else None) for n in exam.nodes.order_by("parent_id", "order")]
    assert ("subsection", "Comprehension", "Section 1") in titles  # created under the mapped section
    assert ("section", "Mathematics", None) in titles
    assert not any(t[1] == "Numerical value" for t in titles)  # skipped
    sub_items = [i.question.external_id for i in sub.items.order_by("order")]
    assert sub_items == ["phys-mcq-energy", "pre-existing", "phys-msq-circular"]  # inserted at 0, others appended in archive order
    assert [i.question.external_id for i in section.items.all()] == ["phys-vt-graph"]
    assert not Question.objects.filter(external_id="phys-tf-volt").exists()
    assert not Question.objects.filter(external_id="phys-num-g").exists()
    assert Question.objects.filter(external_id="math-match-deriv").exists()
    assert body["counts"]["sections_created"] == 3 and body["counts"]["subsections_created"] == 2
    # The target exam's pre-existing content is untouched.
    assert existing.placements.count() == 1
    report = exam_services.paper_report(exam)
    # 1 pre-existing + vt-graph + (energy, msq) + 2 passage questions + 5 mathematics + 5 pool + 3 optional questions
    assert report["totals"]["questions"] == 19
    assert not [i for i in report["issues"] if i["code"] in ("group_not_contiguous", "group_split")]


def test_merge_default_creates_everything_new(admin_client, target):
    exam, *_ = target
    body = merge(admin_client, job_for(admin_client)["id"], exam).json()
    assert body["counts"]["questions_created"] == 21
    assert exam.nodes.filter(parent__isnull=True).count() == 5  # Section 1 + Physics + Mathematics + Pool + Optional
    assert exam.items.count() == 22


def test_merge_rejects_published_and_closed(admin_client, target):
    exam, *_ = target
    job = job_for(admin_client)
    for status in (ExamStatus.PUBLISHED, ExamStatus.CLOSED):
        Exam.objects.filter(pk=exam.pk).update(status=status)
        resp = merge(admin_client, job["id"], exam)
        assert resp.status_code == 409 and resp.json()["error"]["code"] == "exam_not_draft"
    assert Question.objects.count() == 1
    assert ImportJob.objects.get(pk=job["id"]).status == "valid"


def test_merge_unknown_exam_and_foreign_node(admin_client, admin_user, target):
    exam, *_ = target
    job = job_for(admin_client)
    other = exam_services.create_exam(title="Other", template_key="custom", actor=admin_user)
    foreign = other.nodes.get()
    resp = merge(admin_client, job["id"], exam, nodes={"physics": {"action": "existing", "node_id": str(foreign.id)}})
    assert resp.status_code == 400
    resp = merge(admin_client, job["id"], exam, placements={"phys-tf-volt": {"action": "existing", "node_id": str(foreign.id)}})
    assert resp.status_code == 400
    resp = commit(admin_client, job["id"], mode="merge", target_exam_id="00000000-0000-0000-0000-000000000000")
    assert resp.status_code == 404
    assert Question.objects.count() == 1


def test_merge_group_rules(admin_client, target):
    exam, section, sub, _ = target
    job = job_for(admin_client)
    resp = merge(admin_client, job["id"], exam, placements={"phys-grp-current": {"action": "existing", "node_id": str(sub.id)}})
    assert resp.status_code == 400  # a member cannot leave its group
    resp = merge(admin_client, job["id"], exam, placements={"grp-circuit": {"action": "existing", "node_id": str(sub.id)}})
    assert resp.status_code == 200
    members = [i.question.external_id for i in sub.items.order_by("order")]
    assert members == ["pre-existing", "phys-grp-current", "phys-grp-voltage"]


def test_merge_subsection_cannot_be_created_under_skipped_section(admin_client, target):
    exam, *_ = target
    job = job_for(admin_client)
    resp = merge(admin_client, job["id"], exam, nodes={"physics": {"action": "skip"}, "physics-choice": {"action": "create"}})
    assert resp.status_code == 400


def test_merge_use_existing_already_in_exam_is_rejected(admin_client, target):
    exam, section, sub, existing = target
    files = sample_files()
    doc = load(files, "01-physics/01-choice/001-energy/question.json")
    doc["id"] = "pre-existing"
    dump(files, "01-physics/01-choice/001-energy/question.json", doc)
    job = job_for(admin_client, files)
    resp = merge(admin_client, job["id"], exam, duplicates={"pre-existing": "use_existing"})
    assert resp.status_code == 400 and resp.json()["error"]["code"] == "question_already_in_exam"
    # ...but importing it as a copy is fine
    assert merge(admin_client, job["id"], exam, duplicates={"pre-existing": "copy"}).status_code == 200


def test_merge_skipped_duplicates_leave_bank_untouched(admin_client, target):
    exam, section, sub, existing = target
    files = sample_files()
    doc = load(files, "01-physics/01-choice/001-energy/question.json")
    doc["id"] = "pre-existing"
    doc["definition"]["options"][0]["content_md"] = "DIFFERENT"
    dump(files, "01-physics/01-choice/001-energy/question.json", doc)
    job = job_for(admin_client, files)
    assert [d["question_id"] for d in job["conflicts"]["duplicates"]] == ["pre-existing"]
    assert merge(admin_client, job["id"], exam).status_code == 400  # unresolved
    assert merge(admin_client, job["id"], exam, duplicates={"pre-existing": "skip"}).status_code == 200
    existing.refresh_from_db()
    assert existing.definition["options"][0]["content_md"] == "x" and existing.revision == 1
