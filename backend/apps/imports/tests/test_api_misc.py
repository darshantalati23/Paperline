"""Access control, jobs listing, schemas, specification, prompt and the sample archive."""

import json

import pytest

from apps.imports.prompt import EXAMPLE_FILES
from apps.imports.archive import build_zip
from apps.imports.models import ImportJob
from apps.grading.models import GradingPreset

from .helpers import BASE, sample_files, upload, upload_files, zip_bytes

pytestmark = pytest.mark.django_db

NIL = "00000000-0000-0000-0000-000000000000"
ENDPOINTS = [
    ("get", "schemas"),
    ("get", "spec"),
    ("get", "prompt"),
    ("get", "sample.zip"),
    ("post", "upload"),
    ("get", "jobs"),
    ("get", f"jobs/{NIL}"),
    ("delete", f"jobs/{NIL}"),
    ("post", f"jobs/{NIL}/commit"),
    ("get", f"export/{NIL}"),
]


@pytest.mark.parametrize("method,path", ENDPOINTS)
def test_anonymous_gets_401(anon_client, method, path):
    resp = getattr(anon_client, method)(f"{BASE}/{path}")
    assert resp.status_code == 401
    assert resp.json()["error"]["code"] == "not_authenticated"


@pytest.mark.parametrize("method,path", ENDPOINTS)
def test_student_gets_403(student_client, method, path):
    resp = getattr(student_client, method)(f"{BASE}/{path}")
    assert resp.status_code == 403
    assert resp.json()["error"]["code"] == "forbidden"


def test_student_cannot_upload_an_archive(student_client):
    assert upload(student_client, zip_bytes(sample_files())).status_code == 403
    assert ImportJob.objects.count() == 0


def test_upload_requires_a_file(admin_client):
    resp = admin_client.post(f"{BASE}/upload", {}, format="multipart")
    assert resp.status_code == 400


def test_job_list_detail_and_discard(admin_client, settings):
    body = upload_files(admin_client, sample_files()).json()
    assert body["status"] == "valid"
    assert body["tree"]["sections"][0]["title"] == "Physics"
    assert "answer_key" not in json.dumps(body["tree"])  # the workspace tree never carries keys
    listed = admin_client.get(f"{BASE}/jobs").json()["results"]
    assert [j["id"] for j in listed] == [body["id"]] and listed[0]["summary"]["questions"] == 21
    from apps.imports import stagestore
    from apps.imports.models import ImportJob

    prefix = ImportJob.objects.get(pk=body["id"]).staging_dir
    assert prefix.startswith("jobs/") and body["id"] not in prefix  # unguessable, not derived from the job id
    assert stagestore.list_objects(prefix)

    assert admin_client.delete(f"{BASE}/jobs/{body['id']}").status_code == 204
    assert stagestore.list_objects(prefix) == []
    assert admin_client.get(f"{BASE}/jobs").json()["results"] == []
    detail = admin_client.get(f"{BASE}/jobs/{body['id']}").json()
    assert detail["status"] == "discarded" and detail["tree"] is None
    resp = admin_client.post(f"{BASE}/jobs/{body['id']}/commit", {"mode": "new_exam"}, format="json")
    assert resp.status_code == 409


def test_committed_job_cannot_be_discarded(admin_client):
    job = upload_files(admin_client, sample_files()).json()
    assert admin_client.post(f"{BASE}/jobs/{job['id']}/commit", {"mode": "new_exam"}, format="json").status_code == 201
    assert admin_client.delete(f"{BASE}/jobs/{job['id']}").status_code == 409


def test_unknown_job_is_404(admin_client):
    assert admin_client.get(f"{BASE}/jobs/{NIL}").status_code == 404
    assert admin_client.delete(f"{BASE}/jobs/{NIL}").status_code == 404
    assert admin_client.post(f"{BASE}/jobs/{NIL}/commit", {"mode": "new_exam"}, format="json").status_code == 404


def test_schemas_endpoint(admin_client):
    body = admin_client.get(f"{BASE}/schemas").json()
    assert set(body["schemas"]) == {"exam", "presets", "section", "subsection", "group", "question", "commit-request"}
    question = body["schemas"]["question"]
    assert question["additionalProperties"] is False and "answer_key" in question["required"]
    policies = body["schemas"]["exam"]["$defs"]["ExamPolicies"]
    assert "navigation" in policies["properties"]  # the policies schema comes from ExamPolicies


def test_generated_schema_files_are_current():
    from django.conf import settings
    from apps.imports.schemas import json_schemas

    folder = settings.BASE_DIR.parent / "docs" / "schemas"
    for name, schema in json_schemas().items():
        assert json.loads((folder / f"{name}.schema.json").read_text(encoding="utf-8")) == schema, (
            f"docs/schemas/{name}.schema.json is stale: run `manage.py export_zip_schemas`"
        )


def test_spec_endpoint(admin_client):
    resp = admin_client.get(f"{BASE}/spec")
    assert resp.status_code == 200 and resp["Content-Type"].startswith("text/markdown")
    text = resp.content.decode()
    assert text.startswith("# Paperline ZIP format") and "format_version" in text


def test_sample_zip_endpoint_and_clean_import(admin_client):
    resp = admin_client.get(f"{BASE}/sample.zip")
    assert resp.status_code == 200 and resp["Content-Type"] == "application/zip"
    body = upload(admin_client, resp.content).json()
    assert body["status"] == "valid"
    assert body["report"]["errors"] == [] and body["report"]["warnings"] == []


def test_committed_sample_zip_file_matches_the_builder(admin_client):
    """docs/samples/paperline-sample-exam.zip must be regenerated when the sample changes."""
    from django.conf import settings
    import zipfile, io

    path = settings.BASE_DIR.parent / "docs" / "samples" / "paperline-sample-exam.zip"
    assert path.is_file(), "run `manage.py build_sample_zip`"
    on_disk = zipfile.ZipFile(io.BytesIO(path.read_bytes()))
    built = zipfile.ZipFile(io.BytesIO(build_zip(sample_files())))
    assert sorted(on_disk.namelist()) == sorted(built.namelist())
    assert upload(admin_client, path.read_bytes()).json()["status"] == "valid"


def test_prompt_contains_live_presets_schemas_and_rules(admin_client):
    GradingPreset.objects.create(key="my-new-preset", name="Brand new preset")
    from apps.grading.models import GradingPresetVersion

    GradingPresetVersion.objects.create(
        preset=GradingPreset.objects.get(key="my-new-preset"), version=3, strategy="fixed", params={"correct": "7", "incorrect": "-2"}
    )
    resp = admin_client.get(f"{BASE}/prompt", {"exam_title": "Mock 5", "notes": "Questions 1-30 are physics."})
    assert resp.status_code == 200 and resp["Content-Type"].startswith("text/markdown")
    text = resp.content.decode()
    assert "`my-new-preset@3`" in text and "`mcq-4-1@1`" in text and "`msq-jee-advanced@1`" in text
    assert "+7" in text or "7" in text
    assert '"additionalProperties": false' in text  # embedded JSON Schemas
    assert "Mock 5" in text and "Questions 1-30 are physics." in text
    assert "reviewed by an administrator" in text
    assert "Never invent" in text or "Never **invent**" in text or "**Never invent**" in text
    assert "NOT requested" in text and "Do **not** solve" in text


def test_prompt_verification_switch(admin_client):
    text = admin_client.get(f"{BASE}/prompt", {"verify_solutions": "1"}).content.decode()
    assert "Solution verification (requested)" in text and "Verification findings" in text
    assert "NOT requested" not in text


def test_prompt_rejects_oversized_input(admin_client):
    assert admin_client.get(f"{BASE}/prompt", {"notes": "x" * 5000}).status_code == 400


def test_prompt_worked_example_is_a_valid_archive(admin_client):
    """The example the prompt teaches must itself import without errors or warnings."""
    body = upload(admin_client, build_zip(EXAMPLE_FILES)).json()
    assert body["status"] == "valid", body["report"]["errors"]
    assert body["report"]["warnings"] == []
