"""
Examination authoring: structure editing, validation report, publication
immutability and the student-safe projection.
"""

from __future__ import annotations

import io
import json
from datetime import timedelta

import pytest
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.exams import services
from apps.exams.models import Exam, ExamStatus, ExamVersion
from apps.exams.snapshot import build_paper, default_ordering, student_view
from apps.grading.models import GradingPreset
from apps.questions.models import Question

pytestmark = pytest.mark.django_db


@pytest.fixture
def admin():
    return User.objects.create_user(username="setter", password="x-long-pass-123", role=Role.ADMIN)


@pytest.fixture
def client(admin):
    c = APIClient()
    c.force_login(admin)
    return c


def mcq(external_id: str, solution: str = "Because.") -> Question:
    return Question.objects.create(
        external_id=external_id,
        type="mcq",
        content_md="Pick **b**.",
        definition={"options": [{"id": "a", "content_md": "A"}, {"id": "b", "content_md": "B"}]},
        answer_key={"correct": ["b"]},
        solution_md=solution,
        preset_version=GradingPreset.objects.get(key="mcq-4-1").latest_version(),
    )


def ready_exam(admin, n: int = 2) -> Exam:
    """A valid window-mode exam with one section and n MCQs."""
    exam = services.create_exam(title="Physics test", template_key="custom", actor=admin)
    exam.opens_at = timezone.now() - timedelta(hours=1)
    exam.closes_at = timezone.now() + timedelta(days=1)
    exam.save()
    section = exam.nodes.get()
    services.add_items(exam, section, [mcq(f"q{i}").id for i in range(n)])
    return exam


def test_create_from_template_builds_structure(client):
    res = client.post("/api/admin/exams", {"title": "Mock JEE", "template": "jee"}, format="json")
    assert res.status_code == 201
    tree = client.get(f"/api/admin/exams/{res.json()['id']}/tree").json()
    assert [s["title"] for s in tree["sections"]] == ["Physics", "Chemistry", "Mathematics"]
    assert all(len(s["subsections"]) == 2 for s in tree["sections"])


def test_layout_moves_questions_between_nodes_and_rejects_stale_layouts(client, admin):
    exam = ready_exam(admin)
    section = exam.nodes.get()
    sub = services.add_node(exam, kind="subsection", title="Part B", parent=section)
    items = list(exam.items.order_by("order").values_list("id", flat=True))
    layout = [{"id": str(section.id), "items": [str(items[1])],
               "subsections": [{"id": str(sub.id), "items": [str(items[0])]}]}]
    res = client.post(f"/api/admin/exams/{exam.id}/layout", {"sections": layout}, format="json")
    assert res.status_code == 200
    tree = res.json()
    assert [i["item_id"] for i in tree["sections"][0]["items"]] == [str(items[1])]
    assert [i["item_id"] for i in tree["sections"][0]["subsections"][0]["items"]] == [str(items[0])]

    # A layout that forgets an item (stale tab) is rejected rather than dropping it.
    stale = [{"id": str(section.id), "items": [str(items[1])], "subsections": [{"id": str(sub.id), "items": []}]}]
    res = client.post(f"/api/admin/exams/{exam.id}/layout", {"sections": stale}, format="json")
    assert res.status_code == 409 and res.json()["error"]["code"] == "stale_layout"


def test_same_question_cannot_be_placed_twice(client, admin):
    exam = ready_exam(admin, n=1)
    qid = exam.items.get().question_id
    res = client.post(f"/api/admin/exams/{exam.id}/items",
                      {"node_id": str(exam.nodes.get().id), "question_ids": [str(qid)]}, format="json")
    assert res.status_code == 409


def test_summary_reports_blocking_errors_and_publish_is_rejected(client, admin):
    exam = services.create_exam(title="Incomplete", template_key="custom", actor=admin)  # no dates, no questions
    report = client.get(f"/api/admin/exams/{exam.id}/summary").json()
    codes = {i["code"] for i in report["issues"] if i["level"] == "error"}
    assert {"window_missing", "no_questions", "empty_section"} <= codes
    assert report["can_publish"] is False
    res = client.post(f"/api/admin/exams/{exam.id}/publish")
    assert res.status_code == 400 and res.json()["error"]["code"] == "publish_blocked"
    assert not ExamVersion.objects.filter(exam=exam).exists()


def test_invalid_answer_key_blocks_publication(client, admin):
    exam = ready_exam(admin, n=1)
    q = exam.items.get().question
    q.answer_key = {"correct": ["z"]}  # not an option id
    q.save()
    report = client.get(f"/api/admin/exams/{exam.id}/summary").json()
    assert any(i["level"] == "error" and i.get("question_id") == str(q.id) for i in report["issues"])
    assert client.post(f"/api/admin/exams/{exam.id}/publish").status_code == 400


def test_timing_combinations_are_validated(admin):
    exam = ready_exam(admin)
    exam.duration_seconds = 3 * 3600  # longer than the 1-day window? no: make the window shorter
    exam.closes_at = exam.opens_at + timedelta(hours=1)
    exam.save()
    codes = {i["code"] for i in services.paper_report(exam)["issues"]}
    assert "window_too_short" in codes
    exam.allow_shortened_attempts = True
    exam.save()
    assert "window_too_short" not in {i["code"] for i in services.paper_report(exam)["issues"]}

    exam.sectional_timing = True
    exam.policies = {"shuffle": {"sections": True}}
    exam.save()
    codes = {i["code"] for i in services.paper_report(exam)["issues"]}
    assert {"sectional_shuffle", "section_duration_missing", "sectional_shortened"} <= codes


def test_published_version_is_immutable_and_unaffected_by_later_edits(client, admin):
    exam = ready_exam(admin)
    res = client.post(f"/api/admin/exams/{exam.id}/publish")
    assert res.status_code == 200, res.content
    exam.refresh_from_db()
    version = exam.published_version
    assert exam.status == ExamStatus.PUBLISHED and version.version == 1
    frozen = json.dumps(version.snapshot, sort_keys=True)

    # Edit the draft question and the preset reference after publication.
    q = exam.items.first().question
    q.content_md = "Changed after publication"
    q.answer_key = {"correct": ["a"]}
    q.preset_version = GradingPreset.objects.get(key="mcq-3-1").latest_version()
    q.save()
    version.refresh_from_db()
    assert json.dumps(version.snapshot, sort_keys=True) == frozen
    assert version.snapshot["questions"][str(q.id)]["answer_key"] == {"correct": ["b"]}

    with pytest.raises(RuntimeError):
        version.save()  # immutable at the model level


def test_republish_is_blocked_once_attempts_exist(client, admin):
    from apps.attempts.models import Attempt

    exam = ready_exam(admin)
    services.publish(exam.id, admin)
    exam.refresh_from_db()
    student = User.objects.create_user(username="s", password="x-long-pass-123")
    now = timezone.now()
    Attempt.objects.create(exam=exam, exam_version=exam.published_version, user=student, acknowledged_at=now,
                           started_at=now, session_token="t", session_started_at=now, last_activity_at=now,
                           ordering={}, nav_state={})
    res = client.post(f"/api/admin/exams/{exam.id}/publish")
    assert res.status_code == 409 and res.json()["error"]["code"] == "attempts_exist"


def test_student_view_and_preview_contain_no_answers_or_solutions(client, admin):
    exam = ready_exam(admin)
    q = exam.items.first().question
    q.solution_md = "SECRET-SOLUTION-TEXT"
    q.save()
    version = services.publish(exam.id, admin)
    view = student_view(version.snapshot)
    text = json.dumps(view)
    assert "SECRET-SOLUTION-TEXT" not in text
    assert "answer_key" not in text and '"grading"' not in text and "asset_index" not in text

    paper = build_paper(view, default_ordering(version.snapshot))
    assert paper["sequence"] and paper["questions"][paper["sequence"][0]]["number"] == 1
    labels = [o["label"] for o in paper["questions"][str(q.id)]["definition"]["options"]]
    assert labels == ["A", "B"]

    preview = client.get(f"/api/admin/exams/{exam.id}/preview")
    assert preview.status_code == 200 and preview.json()["preview"] is True
    assert "SECRET-SOLUTION-TEXT" not in preview.content.decode()
    assert "answer_key" not in preview.content.decode()


def test_solution_images_are_indexed_separately(admin):
    from apps.questions.assets import store_image

    buf = io.BytesIO()
    Image.new("RGB", (4, 4), "white").save(buf, format="PNG")
    content_img = store_image(buf.getvalue(), "c.png", admin)
    buf2 = io.BytesIO()
    Image.new("RGB", (5, 5), "black").save(buf2, format="PNG")
    solution_img = store_image(buf2.getvalue(), "s.png", admin)

    exam = ready_exam(admin, n=1)
    q = exam.items.get().question
    q.content_md = f"See ![fig](asset:{content_img.id})"
    q.solution_md = f"Worked: ![sol](asset:{solution_img.id})"
    q.save()
    version = services.publish(exam.id, admin)
    index = version.snapshot["asset_index"]
    assert index[str(content_img.id)] == "content"
    assert index[str(solution_img.id)] == "solution"
    assert str(solution_img.id) not in json.dumps(student_view(version.snapshot))


def test_duplicate_exam_shares_bank_questions(client, admin):
    exam = ready_exam(admin)
    res = client.post(f"/api/admin/exams/{exam.id}/duplicate")
    copy = Exam.objects.get(pk=res.json()["id"])
    assert copy.status == ExamStatus.DRAFT
    assert set(copy.items.values_list("question_id", flat=True)) == set(exam.items.values_list("question_id", flat=True))


def test_settings_patch_detects_concurrent_edits(client, admin):
    exam = ready_exam(admin)
    rev = client.get(f"/api/admin/exams/{exam.id}").json()["draft_revision"]
    ok = client.patch(f"/api/admin/exams/{exam.id}", {"title": "Renamed", "base_revision": rev}, format="json")
    assert ok.status_code == 200
    stale = client.patch(f"/api/admin/exams/{exam.id}", {"title": "Again", "base_revision": rev}, format="json")
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "stale_revision"
    bad_policy = client.patch(f"/api/admin/exams/{exam.id}", {"policies": {"navigation": {"mode": "teleport"}}},
                              format="json")
    assert bad_policy.status_code == 400


def test_numerical_precision_hint_reaches_the_student_paper_without_the_key(admin):
    exam = services.create_exam(title="Hint", template_key="custom", actor=admin)
    exam.opens_at = timezone.now() - timedelta(hours=1)
    exam.closes_at = timezone.now() + timedelta(days=1)
    exam.save()
    q = Question.objects.create(
        type="numerical", content_md="g?", definition={},
        answer_key={"accepted": [{"type": "significant_figures", "value": "9.807", "figures": 3, "mode": "round"}]},
        solution_md="s", preset_version=GradingPreset.objects.get(key="numerical-no-penalty").latest_version(),
    )
    services.add_items(exam, exam.nodes.get(), [q.id])
    version = services.publish(exam.id, admin)
    paper = build_paper(student_view(version.snapshot), default_ordering(version.snapshot))
    hint = paper["questions"][str(q.id)]["definition"]["answer_format_hint"]
    assert "3 significant figures" in hint and "9.8" not in hint
