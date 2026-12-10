"""Client telemetry endpoints: batched events and hidden-period (tab switch) accounting."""

from datetime import timedelta

import pytest

from apps.attempts.models import Attempt
from apps.integrity.models import AttemptEvent
from apps.results.models import QuestionResult

from apps.attempts.tests.fixtures import Console, make_exam

pytestmark = pytest.mark.django_db


def code(r):
    return r.data["error"]["code"]


def setup(admin, user, clk, **policy):
    built = make_exam(admin, mode="individual", latest_start=clk.now() + timedelta(hours=2), policies={"integrity": policy} if policy else None)
    c = Console(user, built)
    c.start()
    return built, c


def post_events(c, events, token=None):
    return c.client.post(c.url("/events"), {"events": events}, format="json")


def test_client_safe_events_are_stored_and_deduplicated(admin, alice, clk):
    built, c = setup(admin, alice, clk)
    batch = [
        {"id": "e1", "kind": "client_offline", "client_ts": "2030-01-01T10:00:00Z"},
        {"id": "e2", "kind": "client_online", "payload": {"offline_ms": 4000}},
        {"id": "e3", "kind": "calculator_opened", "question_key": built.keys()[0]},
        {"id": "e4", "kind": "instructions_opened"},
    ]
    r = post_events(c, batch)
    assert r.status_code == 200 and r.data == {"accepted": 4, "duplicates": 0}
    retry = post_events(c, batch + [{"id": "e5", "kind": "client_online"}, {"id": "e5", "kind": "client_online"}])
    assert retry.data == {"accepted": 1, "duplicates": 5}
    stored = AttemptEvent.objects.filter(attempt_id=c.attempt_id, client_event_id__startswith="ev:")
    assert stored.count() == 5
    assert stored.get(client_event_id="ev:e2").payload == {"offline_ms": 4000}
    assert stored.get(client_event_id="ev:e1").client_ts.isoformat().startswith("2030-01-01T10:00:00")


def test_clients_cannot_forge_server_side_events(admin, alice, clk):
    _, c = setup(admin, alice, clk)
    for kind in ("submitted", "question_enter", "visibility_hidden", "expired", "attempt_started", "answer_locked"):
        r = post_events(c, [{"id": "x", "kind": kind}])
        assert r.status_code == 400, kind
    assert not AttemptEvent.objects.filter(client_event_id__startswith="ev:").exists()


def test_batch_limits(admin, alice, clk):
    built, c = setup(admin, alice, clk)
    big = [{"id": f"b{i}", "kind": "client_online"} for i in range(51)]
    r = post_events(c, big)
    assert r.status_code == 413 and code(r) == "batch_too_large"
    assert post_events(c, big[:50]).data["accepted"] == 50
    assert post_events(c, [{"id": "q", "kind": "client_online", "question_key": "bogus"}]).status_code == 400
    assert post_events(c, [{"id": "p", "kind": "client_online", "payload": {"x": "y" * 2000}}]).status_code == 400
    assert post_events(c, [{"kind": "client_online"}]).status_code == 400


def test_events_are_refused_after_submission(admin, alice, clk):
    _, c = setup(admin, alice, clk)
    c.submit()
    assert code(post_events(c, [{"id": "z", "kind": "client_online"}])) == "attempt_closed"


def test_each_hidden_period_counts_once_and_reports_the_remaining_allowance(admin, alice, clk):
    _, c = setup(admin, alice, clk, tab_switch_limit=3)
    r = c.hidden("p1")
    assert r.status_code == 200
    assert r.data == {"violation_count": 1, "limit": 3, "remaining": 2, "exceeded": False, "action": "warn", "duplicate": False}
    # The same period reported again (a retry) is not counted twice.
    dup = c.hidden("p1")
    assert dup.data["violation_count"] == 1 and dup.data["action"] == "none" and dup.data["duplicate"] is True
    assert c.hidden("p2").data["violation_count"] == 2
    assert Attempt.objects.get(pk=c.attempt_id).violation_count == 2
    assert AttemptEvent.objects.filter(attempt_id=c.attempt_id, kind="visibility_hidden").count() == 2
    assert c.state().data["integrity"]["violation_count"] == 2
    event = AttemptEvent.objects.filter(attempt_id=c.attempt_id, kind="visibility_hidden").first()
    assert event.payload["duration_ms"] == 5000 and event.payload["period_id"] == "p1"


def test_refreshes_and_reconnects_never_count_as_violations(admin, alice, clk):
    built, c = setup(admin, alice, clk, tab_switch_limit=0, on_exceed="auto_submit")
    # Reload the page, take over the session, read state repeatedly, go offline and come back:
    # none of that is a hidden-period report, so nothing may be counted or submitted.
    for _ in range(3):
        c.client.post(f"/api/student/exams/{built.exam.id}/start", {"acknowledged": True, "takeover": True}, format="json")
        c.token = Attempt.objects.get(pk=c.attempt_id).session_token
        c.state()
        c.clock()
    clk.advance(900)  # a long gap with no heartbeats at all
    post_events(c, [{"id": "off", "kind": "client_offline"}, {"id": "on", "kind": "client_online"}])
    attempt = Attempt.objects.get(pk=c.attempt_id)
    assert attempt.violation_count == 0 and attempt.status == "in_progress"


def test_exceeding_the_limit_in_log_mode_keeps_the_attempt_running(admin, alice, clk):
    _, c = setup(admin, alice, clk, tab_switch_limit=2, on_exceed="log")
    c.hidden("a")
    c.hidden("b")
    third = c.hidden("c")
    assert third.data["violation_count"] == 3 and third.data["exceeded"] is True
    assert third.data["action"] == "warn" and third.data["remaining"] == 0
    c.hidden("d")
    attempt = Attempt.objects.get(pk=c.attempt_id)
    assert attempt.status == "in_progress" and attempt.violation_count == 4
    assert AttemptEvent.objects.filter(attempt=attempt, kind="integrity_limit").count() == 1  # logged once


def test_exceeding_the_limit_with_auto_submit_submits_and_grades(admin, alice, clk):
    built, c = setup(admin, alice, clk, tab_switch_limit=2, on_exceed="auto_submit")
    c.answer(built.keys()[0], {"selected": "b"})
    assert c.hidden("a").data["action"] == "warn"
    assert c.hidden("b").data["action"] == "warn"  # at the limit is still allowed
    last = c.hidden("c")
    assert last.data["action"] == "auto_submitted" and last.data["violation_count"] == 3
    attempt = Attempt.objects.get(pk=c.attempt_id)
    assert attempt.status == "submitted" and attempt.submit_reason == "integrity"
    assert attempt.graded_at is not None and QuestionResult.objects.filter(attempt=attempt).count() == 3
    assert attempt.total_score_exact == "4"
    assert code(c.hidden("d")) == "attempt_closed"
    assert code(c.answer(built.keys()[1], {"selected": "a"})) == "attempt_closed"
    assert c.submit().data["reason"] == "integrity"


def test_limit_zero_submits_on_the_first_violation(admin, alice, clk):
    _, c = setup(admin, alice, clk, tab_switch_limit=0, on_exceed="auto_submit")
    assert c.hidden("only").data["action"] == "auto_submitted"


def test_only_the_active_session_can_report_violations(admin, alice, clk):
    _, c = setup(admin, alice, clk, tab_switch_limit=3)
    old = c.token
    c.takeover()
    r = c.hidden("p", token=old)
    assert r.status_code == 409 and code(r) == "session_superseded"
    assert Attempt.objects.get(pk=c.attempt_id).violation_count == 0
    assert c.hidden("p").status_code == 200


def test_visibility_report_validation(admin, alice, clk):
    _, c = setup(admin, alice, clk)
    bad = {"period_id": "v", "hidden_at": "2030-01-01T00:00:10Z", "visible_at": "2030-01-01T00:00:00Z", "duration_ms": 1}
    assert c.client.post(c.url("/visibility"), bad, format="json", **c.headers()).status_code == 400
    assert c.client.post(c.url("/visibility"), {"period_id": "v"}, format="json", **c.headers()).status_code == 400
