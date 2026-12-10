"""Admin monitoring: live table, force-submit, closing an exam, event timeline."""

from datetime import timedelta

import pytest

from apps.attempts.models import Attempt
from apps.common.models import AuditLog
from apps.integrity.models import AttemptEvent

from apps.attempts.tests.fixtures import Console, api, make_exam

pytestmark = pytest.mark.django_db


def code(r):
    return r.data["error"]["code"]


def running_exam(admin, clk, **kw):
    kw.setdefault("sections", [("Alpha", 2, None), ("Beta", 2, None)])
    return make_exam(admin, mode="individual", latest_start=clk.now() + timedelta(hours=2), **kw)


def test_monitor_lists_every_attempt_with_live_numbers(admin, alice, bob, clk):
    built = running_exam(admin, clk)
    a, b = Console(alice, built), Console(bob, built)
    a.start()
    b.start()
    keys = built.keys(0) + built.keys(1)
    a.answer(keys[0], {"selected": "a"})
    a.answer(keys[1], {"selected": "a"}, marked_for_review=True)
    a.client.put(a.url(f"/responses/{keys[2]}"), {"marked_for_review": True, "base_revision": 0, "op_id": "m"}, format="json", **a.headers())
    a.navigate(keys[2])
    a.hidden("p1")
    clk.advance(30)
    b.submit()

    r = api(admin).get(f"/api/admin/exams/{built.exam.id}/monitor")
    assert r.status_code == 200
    assert r.data["counts"] == {"attempts": 2, "in_progress": 1, "submitted": 1, "with_violations": 1}
    assert r.data["exam"]["question_count"] == 4 and r.data["exam"]["status"] == "published"
    rows = {row["student"]["username"]: row for row in r.data["attempts"]}
    ra, rb = rows["alice"], rows["bob"]
    assert ra["student"]["display_name"] == "Alice"
    assert ra["status"] == "in_progress" and ra["answered"] == 2 and ra["marked_for_review"] == 2 and ra["total_questions"] == 4
    assert ra["current_section"]["title"] == "Beta" and ra["violation_count"] == 1
    assert ra["started_at"] and ra["deadline_at"] and ra["last_activity_at"] and ra["submit_reason"] == ""
    assert rb["status"] == "submitted" and rb["submit_reason"] == "manual" and rb["current_section"] is None


def test_monitor_applies_lazy_expiry(admin, alice, clk):
    built = running_exam(admin, clk, duration=600)
    Console(alice, built).start()
    clk.advance(601)
    row = api(admin).get(f"/api/admin/exams/{built.exam.id}/monitor").data["attempts"][0]
    assert row["status"] == "submitted" and row["submit_reason"] == "expired"


def test_force_submit(admin, alice, clk):
    built = running_exam(admin, clk)
    c = Console(alice, built)
    c.start()
    c.answer(built.keys(0)[0], {"selected": "b"})
    r = api(admin).post(f"/api/admin/attempts/{c.attempt_id}/force-submit", {}, format="json")
    assert r.status_code == 200 and r.data["submit_reason"] == "forced"
    attempt = Attempt.objects.get(pk=c.attempt_id)
    assert attempt.status == "submitted" and attempt.graded_at and attempt.total_score_exact == "4"
    entry = AuditLog.objects.get(action="attempt.force_submit")
    assert entry.target_id == c.attempt_id and entry.actor == admin
    assert AttemptEvent.objects.filter(attempt=attempt, kind="force_submitted").count() == 1
    assert code(c.answer(built.keys(0)[1], {"selected": "a"})) == "attempt_closed"
    again = api(admin).post(f"/api/admin/attempts/{c.attempt_id}/force-submit", {}, format="json")
    assert again.status_code == 409 and code(again) == "already_submitted"
    assert api(admin).post("/api/admin/attempts/00000000-0000-0000-0000-000000000000/force-submit", {}, format="json").status_code == 404


def test_closing_an_exam_finalises_attempts_and_blocks_further_use(admin, alice, bob, clk):
    built = running_exam(admin, clk)
    a, b = Console(alice, built), Console(bob, built)
    a.start()
    b.start()
    a.answer(built.keys(0)[0], {"selected": "b"})
    b.submit()  # already done: must be left alone

    r = api(admin).post(f"/api/admin/exams/{built.exam.id}/close", {}, format="json")
    assert r.status_code == 200 and r.data["status"] == "closed" and r.data["finalised_attempts"] == 1
    built.exam.refresh_from_db()
    assert built.exam.status == "closed" and built.exam.closed_at == clk.now()
    attempt = Attempt.objects.get(pk=a.attempt_id)
    assert attempt.status == "submitted" and attempt.submit_reason == "exam_closed" and attempt.graded_at
    assert Attempt.objects.get(pk=b.attempt_id).submit_reason == "manual"
    entry = AuditLog.objects.get(action="exam.close")
    assert entry.target_id == str(built.exam.id) and entry.payload["finalised_attempts"] == 1

    # Afterwards: no writes, no new starts.
    assert code(a.answer(built.keys(0)[1], {"selected": "a"})) == "attempt_closed"
    newcomer = Console(admin.__class__.objects.create_user(username="carol", password="x", role="student"), built)
    r = newcomer.start()
    assert r.status_code == 409 and code(r) == "exam_closed"
    # Closing again is harmless.
    assert api(admin).post(f"/api/admin/exams/{built.exam.id}/close", {}, format="json").data["finalised_attempts"] == 0


def test_closing_marks_already_overdue_attempts_as_expired(admin, alice, clk):
    built = running_exam(admin, clk, duration=600)
    c = Console(alice, built)
    c.start()
    clk.advance(700)
    api(admin).post(f"/api/admin/exams/{built.exam.id}/close", {}, format="json")
    attempt = Attempt.objects.get(pk=c.attempt_id)
    assert attempt.submit_reason == "expired" and attempt.submitted_at == attempt.deadline_at


def test_a_draft_cannot_be_closed(admin, clk):
    draft = make_exam(admin, mode="untimed", duration=None, publish=False)
    r = api(admin).post(f"/api/admin/exams/{draft.exam.id}/close", {}, format="json")
    assert r.status_code == 409 and code(r) == "not_published"


def test_event_timeline_for_admins(admin, alice, clk):
    built = running_exam(admin, clk)
    c = Console(alice, built)
    c.start()
    c.answer(built.keys(0)[0], {"selected": "a"})
    c.hidden("p1")
    r = api(admin).get(f"/api/admin/attempts/{c.attempt_id}/events")
    assert r.status_code == 200 and r.data["attempt"]["student"] == "Alice"
    kinds = [e["kind"] for e in r.data["events"]]
    assert kinds[0] == "attempt_started" and "response_changed" in kinds and "visibility_hidden" in kinds
    only = api(admin).get(f"/api/admin/attempts/{c.attempt_id}/events?kind=visibility_hidden").data["events"]
    assert [e["kind"] for e in only] == ["visibility_hidden"]
    assert set(r.data["events"][0]) == {"id", "kind", "question_key", "section_id", "payload", "client_ts", "server_ts"}
