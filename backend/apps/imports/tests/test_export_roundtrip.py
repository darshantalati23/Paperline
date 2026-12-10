"""Export format and the export -> import -> export round trip."""

import io
import json
import re
import zipfile

import pytest

from apps.exams.models import Exam
from apps.questions.models import Asset, Question

from .helpers import BASE, commit, upload

pytestmark = pytest.mark.django_db

SAMPLE_URL = f"{BASE}/sample.zip"


def import_sample(client, *, data=None, **extra):
    data = data if data is not None else client.get(SAMPLE_URL).content
    job = upload(client, data).json()
    assert job["status"] == "valid", job["report"]["errors"]
    resp = commit(client, job["id"], mode="new_exam", **extra)
    assert resp.status_code == 201, resp.content
    return resp.json()["exam_id"]


def export(client, exam_id) -> bytes:
    resp = client.get(f"{BASE}/export/{exam_id}")
    assert resp.status_code == 200, resp.content
    assert resp["Content-Type"] == "application/zip" and "attachment" in resp["Content-Disposition"]
    return resp.content


def files_of(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {n: zf.read(n) for n in zf.namelist() if not n.endswith("/")}


COPY_SUFFIX = re.compile(r"-copy\d*$")


def canonical(files: dict[str, bytes]) -> dict:
    """Content of an archive with identity-only fields (ids) removed, for equivalence checks."""
    out = {}
    for path, data in files.items():
        if path.endswith(".json"):
            doc = json.loads(data)
            doc.pop("id", None)
            out[path] = doc
        else:
            out[path] = data
    return out


def test_export_matches_the_format_and_reimports_cleanly(admin_client):
    exam_id = import_sample(admin_client)
    data = export(admin_client, exam_id)
    files = files_of(data)
    assert "exam.json" in files and "presets.json" in files and "instructions.md" in files
    presets = json.loads(files["presets.json"])["presets"]
    assert [p["key"] for p in presets] == ["sample-numerical-3-0"]  # built-in presets are not written
    assert not any(b"asset:" in v for p, v in files.items() if p.endswith((".md", ".json")))
    assert sum(1 for p in files if "/assets/" in p) == 4
    # It is a valid archive.
    job = upload(admin_client, data).json()
    assert job["status"] == "valid", job["report"]["errors"]
    assert job["report"]["warnings"] == []


def test_round_trip_equivalence(admin_client):
    first_exam = import_sample(admin_client)
    first = export(admin_client, first_exam)

    # Import the export again as copies (the bank already holds those ids), then export that.
    job = upload(admin_client, first).json()
    ids = [d["question_id"] for d in job["conflicts"]["duplicates"]]
    assert len(ids) == 13
    resp = commit(admin_client, job["id"], mode="new_exam", duplicates={i: "copy" for i in ids})
    assert resp.status_code == 201
    second_exam = resp.json()["exam_id"]
    second = export(admin_client, second_exam)

    one, two = files_of(first), files_of(second)
    assert sorted(one) == sorted(two)
    assert canonical(one) == canonical(two)
    # Ids differ only by the copy suffix.
    for path in one:
        if path.endswith("question.json"):
            a, b = json.loads(one[path])["id"], json.loads(two[path])["id"]
            assert COPY_SUFFIX.sub("", b) == a
    assert Asset.objects.count() == 4  # identical images were deduplicated, not stored twice


def test_round_trip_with_use_existing_is_identical(admin_client):
    first_exam = import_sample(admin_client)
    first = export(admin_client, first_exam)
    job = upload(admin_client, first).json()
    ids = [d["question_id"] for d in job["conflicts"]["duplicates"]]
    resp = commit(admin_client, job["id"], mode="new_exam", duplicates={i: "use_existing" for i in ids})
    assert resp.status_code == 201
    second = export(admin_client, resp.json()["exam_id"])
    one, two = files_of(first), files_of(second)
    assert sorted(one) == sorted(two)
    for path in one:
        if not path.endswith("exam.json"):  # the exam id itself is new
            assert one[path] == two[path], path
    assert Question.objects.count() == 13


def test_round_trip_into_empty_bank(admin_client):
    """Export, wipe the question bank side, import: the content survives a fresh installation."""
    exam_id = import_sample(admin_client)
    exported = export(admin_client, exam_id)
    Exam.objects.all().delete()
    Question.objects.all().delete()
    # Custom preset remains in the library (versions are immutable and protected), so it is "identical".
    job = upload(admin_client, exported).json()
    assert job["status"] == "valid" and job["conflicts"]["duplicates"] == []
    assert job["conflicts"]["presets"][0]["status"] == "identical"
    resp = commit(admin_client, job["id"], mode="new_exam")
    assert resp.status_code == 201
    assert canonical(files_of(export(admin_client, resp.json()["exam_id"]))) == canonical(files_of(exported))


def test_export_of_an_exam_built_in_the_builder(admin_client, admin_user):
    """Exam content that was not imported (no external ids, no titles) still exports and re-imports."""
    from apps.exams import services
    from apps.exams.models import NodeKind
    from apps.grading.models import GradingPresetVersion

    exam = services.create_exam(title="Hand made", template_key="custom", actor=admin_user)
    section = exam.nodes.get()
    q = Question.objects.create(
        type="mcq",
        content_md="Pick **b**.",
        definition={"options": [{"id": "a", "content_md": "A"}, {"id": "b", "content_md": "B"}]},
        answer_key={"correct": ["b"]},
        preset_version=GradingPresetVersion.objects.get(preset__key="mcq-4-1", version=1),
    )
    services.add_items(exam, section, [q.id])
    files = files_of(export(admin_client, exam.id))
    doc = json.loads(next(v for p, v in files.items() if p.endswith("question.json")))
    assert doc["id"].startswith("q-") and doc["preset"] == "mcq-4-1@1"
    job = upload(admin_client, export(admin_client, exam.id)).json()
    assert job["status"] == "valid", job["report"]["errors"]


def test_export_requires_presets_on_every_question(admin_client, admin_user):
    from apps.exams import services

    exam = services.create_exam(title="Incomplete", template_key="custom", actor=admin_user)
    q = Question.objects.create(type="mcq", content_md="No preset yet")
    services.add_items(exam, exam.nodes.get(), [q.id])
    resp = admin_client.get(f"{BASE}/export/{exam.id}")
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "export_incomplete"


def test_export_unknown_exam(admin_client):
    assert admin_client.get(f"{BASE}/export/00000000-0000-0000-0000-000000000000").status_code == 404
