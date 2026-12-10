"""Question bank API and private asset delivery."""

from __future__ import annotations

import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.questions.models import Asset, Question

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin_client():
    admin = User.objects.create_user(username="setter", password="x-long-pass-123", role=Role.ADMIN)
    c = APIClient()
    c.force_login(admin)
    return c


def png_bytes(color="white") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color).save(buf, format="PNG")
    return buf.getvalue()


MCQ = {
    "type": "mcq",
    "content_md": "What is $2+2$?",
    "definition": {"options": [{"id": "a", "content_md": "3"}, {"id": "b", "content_md": "4"}]},
    "answer_key": {"correct": ["b"]},
    "preset": "mcq-4-1@1",
}


def test_create_reports_issues_instead_of_rejecting_drafts(admin_client):
    res = admin_client.post("/api/admin/questions", {"type": "msq", "content_md": ""}, format="json")
    assert res.status_code == 201  # incomplete drafts are saved (autosave)
    codes = {i["code"] for i in res.json()["issues"]}
    assert "empty_content" in codes and "missing_preset" in codes
    assert res.json()["error_count"] > 0


def test_valid_question_has_grading_overview(admin_client):
    res = admin_client.post("/api/admin/questions", {**MCQ, "solution_md": "4."}, format="json")
    body = res.json()
    assert body["error_count"] == 0, body["issues"]
    assert body["grading"]["max_score"] == "4" and body["grading"]["min_score"] == "-1"
    assert "4" in body["grading"]["marking_summary"]


def test_autosave_detects_stale_revisions(admin_client):
    created = admin_client.post("/api/admin/questions", MCQ, format="json").json()
    qid, rev = created["id"], created["revision"]
    first = admin_client.patch(f"/api/admin/questions/{qid}", {"title": "One", "base_revision": rev}, format="json")
    assert first.status_code == 200 and first.json()["revision"] == rev + 1
    stale = admin_client.patch(f"/api/admin/questions/{qid}", {"title": "Two", "base_revision": rev}, format="json")
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "stale_revision"


def test_search_and_filters(admin_client):
    admin_client.post("/api/admin/questions", {**MCQ, "title": "Kinematics one", "topics": ["kinematics"]}, format="json")
    admin_client.post("/api/admin/questions", {**MCQ, "title": "Optics one", "topics": ["optics"]}, format="json")
    assert admin_client.get("/api/admin/questions?q=optics").json()["count"] == 1
    assert admin_client.get("/api/admin/questions?topic=kinematics").json()["count"] == 1
    assert admin_client.get("/api/admin/topics").json()["topics"] == ["kinematics", "optics"]


def test_validate_endpoint_returns_truth_table_for_msq(admin_client):
    payload = {
        "type": "msq",
        "content_md": "Pick vectors",
        "definition": {"options": [{"id": k, "content_md": k} for k in "abcd"]},
        "answer_key": {"correct": ["a", "c"]},
        "preset": "msq-jee-advanced",
    }
    body = admin_client.post("/api/admin/questions/validate", payload, format="json").json()
    assert body["truth_table"]["exhaustive"] is True
    assert len(body["truth_table"]["rows"]) == 16


def test_external_id_must_be_unique(admin_client):
    admin_client.post("/api/admin/questions", {**MCQ, "external_id": "phy-1"}, format="json")
    res = admin_client.post("/api/admin/questions", {**MCQ, "external_id": "phy-1"}, format="json")
    assert res.status_code == 400 and res.json()["error"]["code"] == "duplicate_external_id"


def test_image_upload_validates_real_content(admin_client):
    ok = admin_client.post("/api/admin/assets", {"file": SimpleUploadedFile("fig.png", png_bytes(), "image/png")})
    assert ok.status_code == 201 and ok.json()["content_type"] == "image/png"
    assert ok.json()["markdown"].startswith("![")

    fake = admin_client.post(
        "/api/admin/assets", {"file": SimpleUploadedFile("evil.png", b"<script>alert(1)</script>", "image/png")}
    )
    assert fake.status_code == 400
    assert Asset.objects.count() == 1


def test_assets_are_private(admin_client):
    asset_id = admin_client.post(
        "/api/admin/assets", {"file": SimpleUploadedFile("fig.png", png_bytes(), "image/png")}
    ).json()["id"]
    assert admin_client.get(f"/api/assets/{asset_id}").status_code == 200

    assert APIClient().get(f"/api/assets/{asset_id}").status_code == 401
    student = User.objects.create_user(username="s", password="x-long-pass-123")
    sc = APIClient()
    sc.force_login(student)
    # A student without an attempt on a version containing the image gets a 404.
    assert sc.get(f"/api/assets/{asset_id}").status_code == 404


def test_delete_in_use_question_is_refused(admin_client):
    from apps.exams import services

    admin = User.objects.get(username="setter")
    qid = admin_client.post("/api/admin/questions", MCQ, format="json").json()["id"]
    exam = services.create_exam(title="E", template_key="custom", actor=admin)
    services.add_items(exam, exam.nodes.get(), [qid])
    res = admin_client.delete(f"/api/admin/questions/{qid}")
    assert res.status_code == 409 and res.json()["error"]["code"] == "question_in_use"
    assert Question.objects.filter(pk=qid).exists()
