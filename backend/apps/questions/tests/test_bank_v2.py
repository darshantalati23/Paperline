"""V2 question bank: verification states, duplicate detection, filters/sorting, bulk operations, image-only questions."""

from __future__ import annotations

import io
from datetime import timedelta

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.common.models import AuditLog
from apps.exams import services as exam_services
from apps.questions.fingerprint import normalise_text
from apps.questions.models import PassageGroup, Question, QuestionSource, Verification

pytestmark = pytest.mark.django_db

API = "/api/admin/questions"

MCQ = {
    "type": "mcq",
    "content_md": "What is $2+2$?",
    "definition": {"options": [{"id": "a", "content_md": "3"}, {"id": "b", "content_md": "4"}]},
    "answer_key": {"correct": ["b"]},
    "preset": "mcq-4-1@1",
    "solution_md": "Add.",
}


@pytest.fixture(autouse=True)
def private_media(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path / "media"


@pytest.fixture
def admin():
    return User.objects.create_user(username="setter", password="x-long-pass-123", role=Role.ADMIN)


@pytest.fixture
def client(admin):
    c = APIClient()
    c.force_login(admin)
    return c


def make(client, **extra) -> dict:
    res = client.post(API, {**MCQ, **extra}, format="json")
    assert res.status_code == 201, res.content
    return res.json()


def png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "white").save(buf, format="PNG")
    return buf.getvalue()


# --- verification ---------------------------------------------------------------------------------------------


def make_imported(client, **fields) -> dict:
    """A question as an import would leave it: source=import, unverified."""
    q = make(client, **fields)
    Question.objects.filter(pk=q["id"]).update(
        source=QuestionSource.IMPORT, verification_status=Verification.UNVERIFIED, verified_by=None, verified_at=None
    )
    return client.get(f"{API}/{q['id']}").json()


def test_hand_written_questions_start_verified_by_their_author(client):
    q = make(client)
    assert q["verification_status"] == "verified" and q["source"] == "manual"
    assert q["verification"]["verified_by"] == "setter" and q["verification"]["verified_at"]


def test_imported_questions_stay_unverified(client):
    q = make_imported(client)
    assert q["verification"] == {"status": "unverified", "verified_by": None, "verified_at": None, "note": "", "source": "import"}


def test_authors_editing_their_own_questions_keep_verification(client):
    q = make(client)
    res = client.patch(f"{API}/{q['id']}", {"content_md": "Reworded", "base_revision": q["revision"]}, format="json")
    assert res.json()["verification_status"] == "verified"


def test_verify_endpoint_lifecycle_and_audit(client, admin):
    qid = make_imported(client)["id"]
    res = client.post(f"{API}/{qid}/verify", {"status": "verified", "note": "Checked against the textbook."}, format="json")
    assert res.status_code == 200, res.content
    v = res.json()["verification"]
    assert v["status"] == "verified" and v["verified_by"] == "setter" and v["verified_at"] and v["note"].startswith("Checked")
    assert AuditLog.objects.filter(action="question.verify", target_id=qid, actor=admin).exists()

    res = client.post(f"{API}/{qid}/verify", {"status": "needs_review", "note": "Doubt in option b"}, format="json")
    v = res.json()["verification"]
    assert v["status"] == "needs_review" and v["verified_by"] is None and v["verified_at"] is None and v["note"] == "Doubt in option b"
    assert client.post(f"{API}/{qid}/verify", {"status": "nonsense"}, format="json").status_code == 400
    assert client.post(f"{API}/{qid}/verify", {"status": "verified", "note": "x" * 2001}, format="json").status_code == 400


def test_a_question_with_errors_cannot_be_verified(client):
    qid = client.post(API, {"type": "mcq", "content_md": "Half done"}, format="json").json()["id"]
    Question.objects.filter(pk=qid).update(source=QuestionSource.IMPORT, verification_status=Verification.UNVERIFIED)
    res = client.post(f"{API}/{qid}/verify", {"status": "verified"}, format="json")
    assert res.status_code == 409 and res.json()["error"]["code"] == "question_has_errors"
    assert Question.objects.get(pk=qid).verification_status == Verification.UNVERIFIED


@pytest.mark.parametrize(
    "change",
    [
        {"content_md": "What is $2+3$?"},
        {"answer_key": {"correct": ["a"]}},
        {"solution_md": "A different solution."},
        {"definition": {"options": [{"id": "a", "content_md": "5"}, {"id": "b", "content_md": "4"}]}},
    ],
)
def test_editing_academic_content_resets_verified_to_needs_review(client, admin, change):
    q = make_imported(client)
    client.post(f"{API}/{q['id']}/verify", {"status": "verified"}, format="json")
    res = client.patch(f"{API}/{q['id']}", {**change, "base_revision": q["revision"]}, format="json")
    assert res.status_code == 200, res.content
    assert res.json()["verification_status"] == "needs_review"
    assert AuditLog.objects.filter(action="question.verification_reset", target_id=q["id"]).exists()


def test_cosmetic_edits_keep_the_verification(client):
    q = make_imported(client)
    client.post(f"{API}/{q['id']}/verify", {"status": "verified"}, format="json")
    res = client.patch(
        f"{API}/{q['id']}",
        {"title": "Renamed", "topics": ["arithmetic"], "difficulty": "easy", "estimated_time_seconds": 30, "preset": "mcq-4-1@1"},
        format="json",
    )
    assert res.json()["verification_status"] == "verified"


def test_unverified_questions_do_not_change_state_on_edit(client):
    q = make_imported(client)
    res = client.patch(f"{API}/{q['id']}", {"content_md": "Changed"}, format="json")
    assert res.json()["verification_status"] == "unverified"
    assert not AuditLog.objects.filter(action="question.verification_reset").exists()


def test_model_level_reset_covers_code_paths_outside_the_api(client):
    q = make_imported(client)
    client.post(f"{API}/{q['id']}/verify", {"status": "verified"}, format="json")
    row = Question.objects.get(pk=q["id"])
    row.solution_md = "edited elsewhere"
    row.save()
    assert Question.objects.get(pk=q["id"]).verification_status == Verification.NEEDS_REVIEW


# --- duplicates ----------------------------------------------------------------------------------------------------


def test_normalisation_ignores_case_whitespace_and_markdown():
    assert normalise_text("  **What**   is  $2+2$?\n") == normalise_text("what is $2+2$?")
    assert normalise_text("- First\n- Second") == normalise_text("First Second")
    assert normalise_text("") == ""


def test_possible_duplicates_on_detail_and_filter(client):
    a = make(client, title="A")
    b = make(
        client,
        content_md="  **WHAT** is $2+2$?  ",
        definition={"options": [{"id": "x", "content_md": "4"}, {"id": "y", "content_md": "3"}]},  # same options, reordered/renamed ids
        title="B",
    )
    c = make(client, content_md="Something else entirely", title="C")
    detail = client.get(f"{API}/{a['id']}").json()
    assert [d["id"] for d in detail["possible_duplicates"]] == [b["id"]]
    assert client.get(f"{API}/{c['id']}").json()["possible_duplicates"] == []
    rows = {r["id"]: r for r in client.get(f"{API}?duplicates=1").json()["results"]}
    assert set(rows) == {a["id"], b["id"]} and rows[a["id"]]["has_duplicates"] is True
    unique = client.get(f"{API}?duplicates=0").json()["results"]
    assert [r["id"] for r in unique] == [c["id"]]


def test_different_option_sets_are_not_duplicates(client):
    a = make(client)
    make(client, definition={"options": [{"id": "a", "content_md": "3"}, {"id": "b", "content_md": "5"}]})
    assert client.get(f"{API}/{a['id']}").json()["possible_duplicates"] == []


def test_empty_drafts_are_not_duplicates_of_each_other(client):
    client.post(API, {"type": "mcq"}, format="json")
    client.post(API, {"type": "mcq"}, format="json")
    assert client.get(f"{API}?duplicates=1").json()["count"] == 0


# --- filters and sorting --------------------------------------------------------------------------------------------


def test_filters_by_verification_source_solution_and_prefix(client, admin):
    a = make(client, external_id="phy-1", title="Alpha")
    b = make(client, external_id="phy-2", title="Beta", solution_md="", content_md="Second one")
    c = make(client, external_id="chem-1", title="Gamma", content_md="Third one")
    client.post(f"{API}/{a['id']}/verify", {"status": "verified"}, format="json")
    Question.objects.filter(pk=b["id"]).update(verification_status=Verification.UNVERIFIED)
    Question.objects.filter(pk=c["id"]).update(source=QuestionSource.AI_IMPORT, verification_status=Verification.NEEDS_REVIEW)

    def ids(query: str) -> set[str]:
        return {r["id"] for r in client.get(f"{API}?{query}").json()["results"]}

    assert ids("verification=verified") == {a["id"]}
    assert ids("verification=needs_review,unverified") == {b["id"], c["id"]}
    assert ids("source=ai_import") == {c["id"]}
    assert ids("has_solution=0") == {b["id"]}
    assert ids("has_solution=1") == {a["id"], c["id"]}
    assert ids("external_prefix=phy") == {a["id"], b["id"]}
    assert client.get(f"{API}?verification=bogus").status_code == 400
    assert client.get(f"{API}?source=bogus").status_code == 400


def test_filters_by_image_group_exam_and_dates(client, admin):
    asset = client.post("/api/admin/assets", {"file": SimpleUploadedFile("f.png", png(), "image/png")}).json()
    with_image = make(client, content_md=f"See ![fig](asset:{asset['id']})", title="Img")
    plain = make(client, content_md="Plain text", title="Plain")
    group = PassageGroup.objects.create(title="G", content_md="Passage")
    grouped = make(client, content_md="Grouped", group_id=str(group.id), title="Grouped")
    exam = exam_services.create_exam(title="E", template_key="custom", actor=admin)
    exam_services.add_items(exam, exam.nodes.get(), [plain["id"]])

    def ids(query: str) -> set[str]:
        return {r["id"] for r in client.get(f"{API}?{query}").json()["results"]}

    assert ids("has_image=1") == {with_image["id"]}
    assert with_image["has_image"] is True and plain["has_image"] is False
    assert ids(f"group={group.id}") == {grouped["id"]}
    assert ids("group=none") == {with_image["id"], plain["id"]}
    assert ids("in_exam=1") == {plain["id"]}
    assert ids("in_exam=0") == {with_image["id"], grouped["id"]}

    old = timezone.now() - timedelta(days=30)
    Question.objects.filter(pk=plain["id"]).update(updated_at=old)
    cutoff = (timezone.now() - timedelta(days=7)).isoformat()
    assert plain["id"] not in ids(f"updated_after={cutoff.replace('+', '%2B')}")
    assert ids(f"updated_before={cutoff.replace('+', '%2B')}") == {plain["id"]}
    assert client.get(f"{API}?updated_after=not-a-date").status_code == 400


def test_option_images_count_as_has_image(client):
    asset = client.post("/api/admin/assets", {"file": SimpleUploadedFile("f.png", png(), "image/png")}).json()
    q = make(
        client,
        definition={"options": [{"id": "a", "content_md": f"![](asset:{asset['id']})"}, {"id": "b", "content_md": "4"}]},
    )
    assert q["has_image"] is True


def test_sorting(client):
    for title in ("b", "a", "c"):
        make(client, title=title, content_md=f"text {title}")
    titles = lambda sort: [r["title"] for r in client.get(f"{API}?sort={sort}").json()["results"]]  # noqa: E731
    assert titles("title") == ["a", "b", "c"] and titles("-title") == ["c", "b", "a"]
    assert titles("-created")[0] == "c"
    assert client.get(f"{API}?sort=bogus").status_code == 400


# --- image-only questions --------------------------------------------------------------------------------------------


def test_image_only_question_is_valid_not_empty(client):
    asset = client.post("/api/admin/assets", {"file": SimpleUploadedFile("f.png", png(), "image/png")}).json()
    body = make(client, content_md=f"![The whole question](asset:{asset['id']})")
    assert body["error_count"] == 0, body["issues"]
    assert "empty_content" not in {i["code"] for i in body["issues"]}
    assert "image_only_without_alt" not in {i["code"] for i in body["issues"]}


def test_image_only_question_without_alt_text_gets_a_warning(client):
    asset = client.post("/api/admin/assets", {"file": SimpleUploadedFile("f.png", png(), "image/png")}).json()
    body = make(client, content_md=f"![](asset:{asset['id']})")
    assert body["error_count"] == 0
    assert "image_only_without_alt" in {i["code"] for i in body["issues"] if i["level"] == "warning"}


@pytest.mark.parametrize("blank", ["", "   \n ", "​​"])
def test_blank_content_is_still_an_error(client, blank):
    body = make(client, content_md=blank)
    assert "empty_content" in {i["code"] for i in body["issues"]}


# --- bulk operations ----------------------------------------------------------------------------------------------------


def bulk(client, ids, action, value=None, **extra):
    return client.post(f"{API}/bulk", {"question_ids": ids, "action": action, "value": value, **extra}, format="json")


def three(client):
    return [make(client, title=t, content_md=f"Question {t}")["id"] for t in "abc"]


def test_bulk_set_difficulty_topics_time_and_archive(client, admin):
    ids = three(client)
    assert bulk(client, ids, "set_difficulty", "hard").json()["succeeded"] == 3
    assert bulk(client, ids, "add_topics", ["algebra", " graphs "]).json()["applied"] is True
    assert bulk(client, ids[:1], "remove_topics", ["algebra"]).json()["succeeded"] == 1
    assert bulk(client, ids, "set_estimated_time", 45).json()["succeeded"] == 3
    rows = {r.id: r for r in Question.objects.filter(pk__in=ids)}
    assert all(r.difficulty == "hard" and r.estimated_time_seconds == 45 for r in rows.values())
    first = rows[next(i for i in rows if str(i) == ids[0])]
    assert first.topics == ["graphs"]
    assert bulk(client, ids, "set_estimated_time", None).json()["applied"] is True
    assert bulk(client, ids, "archive").json()["succeeded"] == 3
    assert Question.objects.filter(pk__in=ids, is_archived=True).count() == 3
    assert bulk(client, ids, "unarchive").json()["succeeded"] == 3
    assert AuditLog.objects.filter(action="question.bulk.set_difficulty", actor=admin).exists()


def test_bulk_set_preset_checks_the_question_type(client):
    ids = three(client)
    msq = client.post(
        API,
        {
            "type": "msq",
            "content_md": "Pick",
            "definition": {"options": [{"id": "a", "content_md": "1"}, {"id": "b", "content_md": "2"}]},
            "answer_key": {"correct": ["a"]},
        },
        format="json",
    ).json()["id"]
    ok = bulk(client, ids, "set_preset", "mcq-4-1@1").json()
    assert ok["applied"] is True
    assert Question.objects.get(pk=ids[0]).preset_version.ref == "mcq-4-1@1"
    bad = bulk(client, [*ids, msq], "set_preset", "mcq-4-1@1").json()  # a single-choice preset cannot grade an MSQ
    assert bad["applied"] is False and bad["failed"] == 1
    failed = next(r for r in bad["results"] if not r["ok"])
    assert failed["id"] == msq and failed["code"] == "preset_not_applicable"
    assert client.post(f"{API}/bulk", {"question_ids": ids, "action": "set_preset", "value": "no-such@1"}, format="json").status_code == 400


def test_bulk_is_atomic_by_default_and_partial_on_request(client):
    ids = three(client)
    ghost = "00000000-0000-4000-8000-000000000000"
    res = bulk(client, [*ids, ghost], "set_difficulty", "easy").json()
    assert res["applied"] is False and res["succeeded"] == 0 and res["failed"] == 1
    assert [r["code"] for r in res["results"] if not r["ok"]] == ["not_found"]
    assert not Question.objects.filter(pk__in=ids, difficulty="easy").exists()  # nothing applied

    res = bulk(client, [*ids, ghost], "set_difficulty", "easy", atomic=False).json()
    assert res["applied"] is True and res["succeeded"] == 3 and res["failed"] == 1
    assert Question.objects.filter(pk__in=ids, difficulty="easy").count() == 3


def test_bulk_set_verification_and_its_rules(client, admin):
    ids = three(client)
    res = bulk(client, ids, "set_verification", {"status": "verified", "note": "Batch check"}).json()
    assert res["succeeded"] == 3
    assert set(Question.objects.filter(pk__in=ids).values_list("verification_status", "verified_by", "verification_note")) == {
        ("verified", admin.pk, "Batch check")
    }
    broken = client.post(API, {"type": "mcq", "content_md": "No key"}, format="json").json()["id"]
    res = bulk(client, [ids[0], broken], "set_verification", "verified").json()
    assert res["applied"] is False
    assert next(r for r in res["results"] if not r["ok"])["code"] == "question_has_errors"
    assert bulk(client, ids, "set_verification", "bogus").status_code == 400


def test_bulk_duplicate_creates_independent_copies(client):
    ids = three(client)
    res = bulk(client, ids, "duplicate").json()
    assert res["succeeded"] == 3 and all(r["new_id"] for r in res["results"])
    assert Question.objects.count() == 6
    copy = Question.objects.get(pk=res["results"][0]["new_id"])
    assert copy.external_id == "" and copy.title.endswith("(copy)")
    # Copies keep provenance: hand-written originals → verified copies; imported → unverified.
    assert copy.source == QuestionSource.MANUAL and copy.verification_status == Verification.VERIFIED
    imported = make_imported(client, title="Imported")
    res = bulk(client, [imported["id"]], "duplicate").json()
    imported_copy = Question.objects.get(pk=res["results"][0]["new_id"])
    assert imported_copy.source == QuestionSource.IMPORT and imported_copy.verification_status == Verification.UNVERIFIED


def test_bulk_validation_errors(client):
    ids = three(client)
    assert bulk(client, ids, "explode").status_code == 400
    assert bulk(client, [], "archive").status_code == 400
    assert bulk(client, ids, "set_difficulty", "impossible").status_code == 400
    assert bulk(client, ids, "add_topics", []).status_code == 400
    assert bulk(client, ids, "set_estimated_time", -5).status_code == 400
    assert bulk(client, [ids[0]] * 201, "archive").status_code == 400
    # duplicate ids in the request are processed once
    assert bulk(client, [ids[0], ids[0]], "archive").json()["succeeded"] == 1


def test_bulk_and_verify_are_admin_only(client):
    ids = three(client)
    student = User.objects.create_user(username="pupil", password="x-long-pass-123", role=Role.STUDENT)
    sc = APIClient()
    sc.force_login(student)
    assert sc.post(f"{API}/bulk", {"question_ids": ids, "action": "archive"}, format="json").status_code == 403
    assert sc.post(f"{API}/{ids[0]}/verify", {"status": "verified"}, format="json").status_code == 403
    assert APIClient().post(f"{API}/bulk", {}, format="json").status_code in (401, 403)
