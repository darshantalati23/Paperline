"""Authentication, role separation, ownership and answer-leakage guarantees."""

import json
import uuid
from datetime import timedelta

import pytest

from .fixtures import SOLUTION_MARKER, Console, api, correct_payload, make_exam, make_msq

pytestmark = pytest.mark.django_db

FORBIDDEN_KEYS = ("answer_key", "solution_md", "grading", "asset_index", "accepted_sets", "params")


def assert_clean(data, *, why: str = "") -> None:
    text = json.dumps(data)
    assert SOLUTION_MARKER not in text, f"solution text leaked {why}"
    for key in FORBIDDEN_KEYS:
        assert f'"{key}"' not in text, f"{key} leaked {why}"
    assert '"correct":' not in text, f"answer key leaked {why}"


def exam(admin, clk, **kw):
    return make_exam(admin, mode="individual", latest_start=clk.now() + timedelta(hours=2), **kw)


def test_authentication_is_required_everywhere(admin, alice, clk):
    built = exam(admin, clk)
    c = Console(alice, built)
    c.start()
    anonymous = api()
    attempt = c.attempt_id
    exam_id = built.exam.id
    for method, url in [
        ("get", "/api/student/exams"),
        ("get", f"/api/student/exams/{exam_id}"),
        ("post", f"/api/student/exams/{exam_id}/start"),
        ("get", f"/api/student/attempts/{attempt}"),
        ("get", f"/api/student/attempts/{attempt}/clock"),
        ("post", f"/api/student/attempts/{attempt}/submit"),
        ("get", "/api/student/results"),
        ("get", f"/api/admin/exams/{exam_id}/monitor"),
        ("get", f"/api/admin/exams/{exam_id}/results"),
        ("post", f"/api/admin/exams/{exam_id}/close"),
    ]:
        assert getattr(anonymous, method)(url).status_code == 401, (method, url)


def test_roles_are_separated(admin, alice, clk):
    built = exam(admin, clk)
    c = Console(alice, built)
    c.start()
    exam_id, attempt = built.exam.id, c.attempt_id
    student = api(alice)
    for method, url in [
        ("get", f"/api/admin/exams/{exam_id}/monitor"),
        ("post", f"/api/admin/exams/{exam_id}/close"),
        ("post", f"/api/admin/exams/{exam_id}/release"),
        ("get", f"/api/admin/exams/{exam_id}/results"),
        ("get", f"/api/admin/exams/{exam_id}/results.csv"),
        ("post", f"/api/admin/attempts/{attempt}/force-submit"),
        ("get", f"/api/admin/attempts/{attempt}/events"),
        ("get", f"/api/admin/attempts/{attempt}/result"),
    ]:
        assert getattr(student, method)(url).status_code == 403, (method, url)
    # Administrators use preview mode, not the student attempt API.
    assert api(admin).get("/api/student/exams").status_code == 403


def test_a_student_cannot_touch_another_students_attempt(admin, alice, bob, clk):
    built = exam(admin, clk)
    a = Console(alice, built)
    a.start()
    qkey = built.keys()[0]
    b = api(bob)
    base = f"/api/student/attempts/{a.attempt_id}"
    assert b.get(base).status_code == 404
    assert b.get(base + "/clock").status_code == 404
    assert b.get(base + "/receipt").status_code == 404
    assert b.get(base + "/result").status_code == 404
    assert b.get(base + "/review").status_code == 404
    assert b.post(base + "/takeover", {}, format="json").status_code == 404
    assert b.post(base + "/submit", {}, format="json", HTTP_X_ATTEMPT_SESSION=a.token).status_code == 404
    assert b.post(base + "/navigate", {"question_key": qkey, "op_id": "x"}, format="json", HTTP_X_ATTEMPT_SESSION=a.token).status_code == 404
    body = {"payload": {"selected": "a"}, "base_revision": 0, "op_id": "o1"}
    assert b.put(f"{base}/responses/{qkey}", body, format="json", HTTP_X_ATTEMPT_SESSION=a.token).status_code == 404
    period = {"period_id": "p1", "hidden_at": "2030-01-01T00:00:00Z", "visible_at": "2030-01-01T00:00:05Z", "duration_ms": 5000}
    assert b.post(base + "/visibility", period, format="json", HTTP_X_ATTEMPT_SESSION=a.token).status_code == 404
    events = {"events": [{"id": "e1", "kind": "client_offline"}]}
    assert b.post(base + "/events", events, format="json").status_code == 404
    # ... and Alice's data is untouched.
    assert a.state().data["attempt"]["status"] == "in_progress"
    assert api(alice).get(f"/api/student/attempts/{uuid.uuid4()}").status_code == 404


def test_nothing_secret_reaches_a_student_before_release(admin, alice, clk):
    built = exam(admin, clk, sections=[("S", 2, None)], question_factory=make_msq)
    built2 = exam(admin, clk, n=3, title="MCQ exam")
    for b in (built, built2):
        c = Console(alice, b)
        r = c.start()
        assert_clean(r.data, why="in the start response")
        assert_clean(api(alice).get("/api/student/exams").data, why="in the catalogue")
        assert_clean(api(alice).get(f"/api/student/exams/{b.exam.id}").data, why="in the exam detail")
        assert_clean(c.state().data, why="in the console state")
        q = b.questions[0]
        assert_clean(c.answer(str(q.id), correct_payload(q)).data, why="in a save response")
        assert_clean(c.state().data, why="in the console state after answering")
        assert_clean(c.clock().data, why="in the clock")
        receipt = c.submit()
        assert_clean(receipt.data, why="in the receipt")
        assert_clean(c.state().data, why="in the submitted console state")
        assert_clean(api(alice).get("/api/student/results").data, why="in my results")
        # Results and review are refused until the administrator releases them.
        for suffix, code in (("/result", "results_not_released"), ("/review", "solutions_not_released")):
            r = api(alice).get(f"/api/student/attempts/{c.attempt_id}{suffix}")
            assert r.status_code == 403 and r.data["error"]["code"] == code
            assert_clean(r.data)


def test_catalogue_never_lists_drafts(admin, alice, clk):
    make_exam(admin, mode="untimed", duration=None, publish=False, title="Hidden draft")
    ids = [e["title"] for e in api(alice).get("/api/student/exams").data["exams"]]
    assert "Hidden draft" not in ids
