"""
Cross-module answer-leakage sweep.

A submitted student calls *every* student-facing read endpoint before any
release and after a scores-only release. No response may contain the
solution text, answer keys, private grading parameters or another
student's identity. This guards against leaks through granular analytics,
receipts, learning features and appeals — not just the console.
"""

from __future__ import annotations

import json
from datetime import timedelta
from uuid import uuid4

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import Role, User
from apps.attempts import services as attempt_services
from apps.exams import services as exam_services
from apps.grading.models import GradingPreset
from apps.questions.models import Question
from apps.results import services as result_services

pytestmark = pytest.mark.django_db

SECRET_SOLUTION = "SECRET-SOLUTION-7Q"
SECRET_OPTION_FLAG = "correct"  # the JSON key of answer keys


def _student_reads(attempt_id: str, exam_id: str, question_key: str) -> list[str]:
    a = f"/api/student/attempts/{attempt_id}"
    return [
        "/api/student/exams",
        f"/api/student/exams/{exam_id}",
        a,
        f"{a}/clock",
        f"{a}/receipt",
        f"{a}/announcements",
        "/api/student/results",
        f"{a}/result",
        f"{a}/review",
        f"{a}/appeals",
        *[f"/api/student/analytics/attempts/{attempt_id}/{view}" for view in (
            "overview", "time-strategy", "sections-topics", "compare", "questions",
            "review-flags", "response-changes", "recommendations")],
        "/api/student/analytics/history",
        "/api/student/learning/notebook",
        "/api/student/learning/topics",
        "/api/student/learning/practice",
    ]


@pytest.fixture
def world():
    admin = User.objects.create_user(username="setter", password="x-long-pass-123", role=Role.ADMIN,
                                     email="setter@example.com")
    alice = User.objects.create_user(username="alice", password="x-long-pass-123", email="alice@example.com",
                                     display_name="Alice Unique-Peer-Name")
    bob = User.objects.create_user(username="bob", password="x-long-pass-123", email="bob@example.com")
    exam = exam_services.create_exam(title="Leak sweep", template_key="custom", actor=admin)
    exam.opens_at = timezone.now() - timedelta(hours=1)
    exam.closes_at = timezone.now() + timedelta(days=1)
    exam.save()
    q = Question.objects.create(
        type="msq", content_md="Pick the vectors", solution_md=SECRET_SOLUTION,
        definition={"options": [{"id": k, "content_md": k.upper()} for k in "abcd"]},
        answer_key={"correct": ["a", "c"]},
        preset_version=GradingPreset.objects.get(key="msq-jee-advanced").latest_version(),
    )
    exam_services.add_items(exam, exam.nodes.get(), [q.id])
    exam_services.publish(exam.id, admin)

    def take(user, selected):
        started = attempt_services.start_attempt(user=user, exam_id=exam.id, acknowledged=True)
        aid, token = started["attempt_id"], started["session_token"]
        attempt_services.save_response(user, aid, token, str(q.id), data={
            "base_revision": 0, "op_id": uuid4().hex, "commit": False,
            "payload": {"selected": selected}, "marked_for_review": False})
        attempt_services.submit_by_student(user, aid, token)
        return aid

    bob_attempt = take(bob, ["a"])
    alice_attempt = take(alice, ["a", "b"])
    return {"admin": admin, "bob": bob, "exam": exam, "q": q, "bob_attempt": bob_attempt,
            "alice_attempt": alice_attempt}


def sweep(user, paths: list[str]) -> str:
    client = APIClient()
    client.force_login(user)
    bodies = []
    for path in paths:
        res = client.get(path)
        assert res.status_code < 500, f"{path} → {res.status_code}"
        bodies.append(res.content.decode())
    return "\n".join(bodies)


def assert_no_secrets(blob: str, world) -> None:
    assert SECRET_SOLUTION not in blob
    assert '"answer_key"' not in blob
    assert '"params"' not in blob and '"weights"' not in blob
    assert "admin_explanation" not in blob
    assert "Alice Unique-Peer-Name" not in blob and "alice@example.com" not in blob
    assert world["alice_attempt"] not in blob  # no peer attempt ids


def test_nothing_secret_before_any_release(world):
    paths = _student_reads(world["bob_attempt"], str(world["exam"].id), str(world["q"].id))
    assert_no_secrets(sweep(world["bob"], paths), world)


def test_scores_only_release_still_hides_answers_and_solutions(world):
    attempt_services.close_exam(world["exam"].id, world["admin"])
    result_services.set_release(world["exam"].id, world["admin"], scores=True)
    paths = _student_reads(world["bob_attempt"], str(world["exam"].id), str(world["q"].id))
    blob = sweep(world["bob"], paths)
    assert_no_secrets(blob, world)
    # Scores are visible now, so the sweep did reach real data.
    assert '"score' in blob


def test_after_full_release_solutions_appear_but_peers_stay_private(world):
    attempt_services.close_exam(world["exam"].id, world["admin"])
    result_services.set_release(world["exam"].id, world["admin"], scores=True, solutions=True)
    paths = _student_reads(world["bob_attempt"], str(world["exam"].id), str(world["q"].id))
    blob = sweep(world["bob"], paths)
    assert SECRET_SOLUTION in json.loads(json.dumps(blob))  # released to the owner as intended
    assert "Alice Unique-Peer-Name" not in blob and world["alice_attempt"] not in blob


def test_other_students_attempt_endpoints_are_not_found(world):
    client = APIClient()
    client.force_login(world["bob"])
    for path in _student_reads(world["alice_attempt"], str(world["exam"].id), str(world["q"].id)):
        if world["alice_attempt"] in path:
            assert client.get(path).status_code in (403, 404), path
