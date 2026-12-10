"""Mistake notebook and formative practice: collection, visibility, isolation."""

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.attempts import services as attempt_services
from apps.attempts.models import Attempt
from apps.exams import services as exam_services
from apps.grading.models import GradingPreset
from apps.learning.models import NotebookEntry
from apps.questions.models import Question
from apps.results import services as result_services

pytestmark = pytest.mark.django_db

OPTIONS = {"options": [{"id": "a", "content_md": "Alpha"}, {"id": "b", "content_md": "Beta"},
                       {"id": "c", "content_md": "Gamma"}]}


def make_question(ext: str, qtype: str = "mcq", topics=("kinematics",)) -> Question:
    if qtype == "mcq":
        definition, key, preset = OPTIONS, {"correct": ["b"]}, "mcq-4-1"
    else:
        definition, key, preset = OPTIONS, {"correct": ["a", "b"]}, "msq-jee-advanced"
    return Question.objects.create(
        external_id=ext, type=qtype, content_md=f"Question {ext}", definition=definition, answer_key=key,
        solution_md=f"SOLUTION-{ext}", topics=list(topics),
        preset_version=GradingPreset.objects.get(key=preset).latest_version(),
    )


@pytest.fixture
def world():
    admin = User.objects.create_user(username="setter", password="x-long-pass-123", role=Role.ADMIN,
                                     email="setter@example.com")
    student = User.objects.create_user(username="s1", password="x-long-pass-123", email="s1@example.com")
    other = User.objects.create_user(username="s2", password="x-long-pass-123", email="s2@example.com")
    exam = exam_services.create_exam(title="Learning exam", template_key="custom", actor=admin)
    exam.opens_at = timezone.now() - timedelta(hours=1)
    exam.closes_at = timezone.now() + timedelta(days=1)
    exam.save()
    q1, q2, q3 = make_question("L1"), make_question("L2", "msq", ("vectors",)), make_question("L3")
    exam_services.add_items(exam, exam.nodes.get(), [q1.id, q2.id, q3.id])
    exam_services.publish(exam.id, admin)

    def take(user, answers):
        started = attempt_services.start_attempt(user=user, exam_id=exam.id, acknowledged=True)
        attempt_id, token = started["attempt_id"], started["session_token"]
        for q, payload in answers:
            attempt_services.save_response(user, attempt_id, token, str(q.id), data={
                "base_revision": 0, "op_id": uuid4().hex, "commit": False, "payload": payload,
                "marked_for_review": False})
        attempt_services.submit_by_student(user, attempt_id, token)
        return Attempt.objects.get(pk=attempt_id)

    # Student: Q1 wrong, Q2 partial (a only), Q3 right.
    attempt = take(student, [(q1, {"selected": "a"}), (q2, {"selected": ["a"]}), (q3, {"selected": "b"})])
    take(other, [(q1, {"selected": "c"})])
    return {"admin": admin, "student": student, "other": other, "exam": exam, "attempt": attempt,
            "questions": (q1, q2, q3)}


def client_for(user) -> APIClient:
    c = APIClient()
    c.force_login(user)
    return c


def release(world):
    attempt_services.close_exam(world["exam"].id, world["admin"])
    result_services.set_release(world["exam"].id, world["admin"], scores=True, solutions=True)


def test_nothing_is_collected_before_answers_are_released(world):
    c = client_for(world["student"])
    assert c.post("/api/student/learning/notebook/sync").json()["added"] == 0
    assert c.get("/api/student/learning/notebook").json()["results"] == []
    res = c.post("/api/student/learning/bookmarks",
                 {"attempt_id": str(world["attempt"].pk), "question_key": str(world["questions"][2].id)},
                 format="json")
    assert res.status_code == 403


def test_sync_collects_incorrect_and_partial_only_and_is_idempotent(world):
    release(world)
    c = client_for(world["student"])
    assert c.post("/api/student/learning/notebook/sync").json()["added"] == 2
    assert c.post("/api/student/learning/notebook/sync").json()["added"] == 0
    rows = c.get("/api/student/learning/notebook").json()["results"]
    reasons = {r["question_key"]: r["reason"] for r in rows}
    q1, q2, _ = world["questions"]
    assert reasons == {str(q1.id): "incorrect", str(q2.id): "partial"}
    row = next(r for r in rows if r["question_key"] == str(q1.id))
    assert row["correct_answer"] == "B" and row["solution_md"] == "SOLUTION-L1"


def test_notes_tags_mastery_and_filters(world):
    release(world)
    c = client_for(world["student"])
    c.post("/api/student/learning/notebook/sync")
    entry = NotebookEntry.objects.filter(user=world["student"]).first()
    res = c.patch(f"/api/student/learning/notebook/{entry.id}",
                  {"note": "Watch units", "tags": ["revise"], "status": "mastered"}, format="json")
    assert res.status_code == 200 and res.json()["status"] == "mastered" and res.json()["mastered_at"]
    assert len(c.get("/api/student/learning/notebook?status=open").json()["results"]) == 1
    assert len(c.get("/api/student/learning/notebook?tag=revise").json()["results"]) == 1
    assert c.get("/api/student/learning/topics").json()["topics"]  # open entries per topic


def test_entries_are_private_to_their_owner(world):
    release(world)
    client_for(world["student"]).post("/api/student/learning/notebook/sync")
    entry = NotebookEntry.objects.filter(user=world["student"]).first()
    other = client_for(world["other"])
    assert other.patch(f"/api/student/learning/notebook/{entry.id}", {"note": "x"}, format="json").status_code == 404
    res = other.post("/api/student/learning/bookmarks",
                     {"attempt_id": str(world["attempt"].pk), "question_key": str(world["questions"][0].id)},
                     format="json")
    assert res.status_code == 404
    admin = client_for(world["admin"])
    assert admin.get("/api/student/learning/notebook").status_code == 403


def test_practice_grades_immediately_without_touching_attempts(world):
    release(world)
    c = client_for(world["student"])
    c.post("/api/student/learning/notebook/sync")
    before = {a.pk: (a.total_score_exact, a.status) for a in Attempt.objects.all()}
    session = c.post("/api/student/learning/practice", {"count": 5}, format="json").json()
    assert len(session["questions"]) == 2
    assert all("answer_key" not in q and "solution_md" not in q for q in session["questions"])
    q1 = next(q for q in session["questions"] if q["type"] == "mcq")
    feedback = c.post(f"/api/student/learning/practice/{session['id']}/answer",
                      {"ref": q1["ref"], "payload": {"selected": "b"}}, format="json").json()
    assert feedback["classification"] == "correct" and feedback["score"] == "4"
    assert feedback["solution_md"].startswith("SOLUTION-")
    after = {a.pk: (a.total_score_exact, a.status) for a in Attempt.objects.all()}
    assert before == after  # formative practice never changes competitive results
    assert Attempt.objects.count() == 2


def test_practice_is_unavailable_when_release_is_withdrawn(world):
    release(world)
    c = client_for(world["student"])
    c.post("/api/student/learning/notebook/sync")
    result_services.set_release(world["exam"].id, world["admin"], solutions=False)
    assert c.get("/api/student/learning/notebook").json()["results"] == []
    res = c.post("/api/student/learning/practice", {"count": 5}, format="json")
    assert res.status_code == 400 and res.json()["error"]["code"] == "nothing_to_practise"
