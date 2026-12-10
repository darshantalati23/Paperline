"""V2 telemetry: heartbeats, throttling, announcements, incidents, monitor connection state."""

from datetime import timedelta

import pytest
from django.core.cache import cache

from apps.attempts.tests.fixtures import Console, api, make_exam
from apps.integrity import heartbeat as hb_module
from apps.integrity.models import Announcement, AttemptEvent, EventKind
from apps.integrity.throttles import TelemetryThrottle

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _fresh_cache():
    cache.clear()
    yield
    cache.clear()


def code(r):
    return r.data["error"]["code"]


def started(admin, user, clk, **kw):
    built = make_exam(admin, mode="individual", latest_start=clk.now() + timedelta(hours=2), **kw)
    c = Console(user, built)
    c.start()
    return built, c


def beat(c, token="__own__", **body):
    payload = {"visible": True, "focused": True, **body}
    return c.client.post(c.url("/heartbeat"), payload, format="json", **c.headers(token))


# --- heartbeat -----------------------------------------------------------------------------------


def test_heartbeat_is_stored_and_limited_to_one_per_15_seconds(admin, alice, clk):
    built, c = started(admin, alice, clk)
    key = built.keys()[0]
    r = beat(c, question_key=key, client_ts="2030-01-01T10:00:00Z")
    assert r.status_code == 200 and r.data["ok"] and r.data["stored"] and r.data["next_in_seconds"] == 15
    clk.advance(14)
    r = beat(c)
    assert r.status_code == 429 and code(r) == "heartbeat_rate_limited"
    assert 0 < r.data["error"]["details"]["retry_after_seconds"] <= 1.0
    clk.advance(1)
    assert beat(c, visible=False, focused=False).status_code == 200
    stored = list(AttemptEvent.objects.filter(attempt_id=c.attempt_id, kind="heartbeat").order_by("id"))
    assert len(stored) == 2
    assert stored[0].question_key == key and stored[0].payload == {"visible": True, "focused": True}
    assert stored[1].payload == {"visible": False, "focused": False}
    assert stored[1].server_ts - stored[0].server_ts == timedelta(seconds=15)


def test_heartbeat_requires_the_active_session_token(admin, alice, clk):
    _, c = started(admin, alice, clk)
    assert code(beat(c, token=None)) == "session_superseded"
    assert code(beat(c, token="wrong-token")) == "session_superseded"
    assert AttemptEvent.objects.filter(kind="heartbeat").count() == 0
    old = c.token
    c.takeover()
    assert code(beat(c, token=old)) == "session_superseded"
    assert beat(c).status_code == 200


def test_heartbeat_validation_ownership_and_closed_attempt(admin, alice, bob, clk):
    built, c = started(admin, alice, clk)
    assert beat(c, question_key="bogus").status_code == 400
    assert c.client.post(c.url("/heartbeat"), {"visible": True}, format="json", **c.headers()).status_code == 400
    other = Console(bob, built)
    other.start()
    # bob cannot send heartbeats for alice's attempt
    r = other.client.post(c.url("/heartbeat"), {"visible": True, "focused": True}, format="json", **other.headers())
    assert r.status_code == 404
    c.submit()
    assert code(beat(c)) == "attempt_closed"


def test_heartbeat_storage_is_bounded(admin, alice, clk, monkeypatch):
    monkeypatch.setattr(hb_module, "MAX_HEARTBEATS_PER_ATTEMPT", 2)
    _, c = started(admin, alice, clk)
    results = []
    for _ in range(4):
        results.append(beat(c).data["stored"])
        clk.advance(15)
    assert results == [True, True, False, False]
    assert AttemptEvent.objects.filter(attempt_id=c.attempt_id, kind="heartbeat").count() == 2


def test_new_client_safe_kinds_are_accepted_and_others_still_refused(admin, alice, clk):
    _, c = started(admin, alice, clk)
    kinds = ["focus_lost", "focus_gained", "instructions_closed", "calculator_closed", "fullscreen_exit", "fullscreen_enter", "announcement_seen"]
    batch = [{"id": f"k{i}", "kind": k} for i, k in enumerate(kinds)]
    r = c.client.post(c.url("/events"), {"events": batch}, format="json")
    assert r.status_code == 200 and r.data["accepted"] == len(kinds)
    for forged in ("heartbeat", "attempt_paused", "deadline_adjusted", "question_timer_expired"):
        assert c.client.post(c.url("/events"), {"events": [{"id": "f", "kind": forged}]}, format="json").status_code == 400


def test_telemetry_endpoints_are_throttled(admin, alice, clk, monkeypatch):
    monkeypatch.setattr(TelemetryThrottle, "get_rate", lambda self: "3/min")
    _, c = started(admin, alice, clk)
    codes = [c.client.post(c.url("/events"), {"events": []}, format="json").status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]
    cache.clear()
    assert c.client.post(c.url("/events"), {"events": []}, format="json").status_code == 200
    # heartbeat and visibility share the same scope
    cache.clear()
    codes = [beat(c).status_code if i != 1 else c.hidden("p").status_code for i in range(5)]
    assert codes[-1] == 429


# --- announcements ---------------------------------------------------------------------------------


def test_announcements_flow(admin, alice, bob, clk):
    built, c = started(admin, alice, clk)
    adm = api(admin)
    url = f"/api/admin/exams/{built.exam.id}/announcements"
    assert adm.post(url, {"message": "  "}, format="json").status_code == 400
    assert api(alice).post(url, {"message": "hi"}, format="json").status_code == 403
    clk.advance(60)
    r = adm.post(url, {"message": "Two minutes added to Section 1."}, format="json")
    assert r.status_code == 201 and r.data["message"].startswith("Two minutes")
    first = r.data["id"]
    # a student who starts later does not receive messages sent before the attempt began
    clk.advance(60)
    late = Console(bob, built)
    late.start()
    assert late.client.get(late.url("/announcements")).data == {"announcements": [], "unseen": 0}
    got = c.client.get(c.url("/announcements"))
    assert got.data["unseen"] == 1 and got.data["announcements"][0]["id"] == first and got.data["announcements"][0]["seen"] is False
    # the heartbeat carries the unseen ones in light form
    hb = beat(c)
    assert hb.data["announcements"] == [{"id": first, "message": "Two minutes added to Section 1.", "created_at": r.data["created_at"]}]
    # acknowledge via the client-safe events endpoint
    ack = c.client.post(c.url("/events"), {"events": [{"id": "ack1", "kind": "announcement_seen", "payload": {"announcement_id": first}}]}, format="json")
    assert ack.data["accepted"] == 1
    clk.advance(15)
    assert beat(c).data["announcements"] == []
    assert c.client.get(c.url("/announcements")).data["announcements"][0]["seen"] is True
    # bob cannot read alice's announcements
    assert late.client.get(c.url("/announcements")).status_code == 404
    listing = adm.get(url).data["announcements"]
    assert [a["message"] for a in listing] == ["Two minutes added to Section 1."] and listing[0]["created_by"] == "Ada Admin"


def test_announcements_are_append_only(admin, alice, clk):
    built, _ = started(admin, alice, clk)
    api(admin).post(f"/api/admin/exams/{built.exam.id}/announcements", {"message": "x"}, format="json")
    a = Announcement.objects.get()
    a.message = "changed"
    with pytest.raises(RuntimeError):
        a.save()
    with pytest.raises(RuntimeError):
        a.delete()


# --- monitor -----------------------------------------------------------------------------------------


def test_monitor_connection_states_and_status_filter(admin, alice, bob, clk):
    built = make_exam(admin, mode="individual", latest_start=clk.now() + timedelta(hours=2))
    users = {}
    from apps.accounts.models import User

    carol = User.objects.create_user(username="carol", password="pw-carol-1", role="student", display_name="Carol")
    dave = User.objects.create_user(username="dave", password="pw-dave-1", role="student", display_name="Dave")
    for name, u in (("alice", alice), ("bob", bob), ("carol", carol), ("dave", dave)):
        users[name] = Console(u, built)
        users[name].start()
    beat(users["alice"])  # visible + focused -> online
    beat(users["bob"], visible=False, focused=False)  # idle
    beat(users["carol"])  # will go stale -> offline
    # dave never sends a heartbeat -> unknown
    clk.advance(50)
    beat(users["alice"])
    beat(users["bob"], visible=False, focused=False)
    mon = api(admin).get(f"/api/admin/exams/{built.exam.id}/monitor")
    rows = {r["student"]["username"]: r for r in mon.data["attempts"]}
    assert rows["alice"]["connection"]["state"] == "online" and rows["alice"]["connection"]["heartbeat_age_seconds"] == 0
    assert rows["bob"]["connection"]["state"] == "idle" and rows["bob"]["connection"]["visible"] is False
    assert rows["carol"]["connection"]["state"] == "offline" and rows["carol"]["connection"]["heartbeat_age_seconds"] == 50
    assert rows["dave"]["connection"]["state"] == "unknown" and rows["dave"]["last_heartbeat_at"] is None
    assert rows["alice"]["last_heartbeat_at"] == rows["alice"]["connection"]["last_heartbeat_at"]
    assert mon.data["counts_unfiltered"]["by_connection"] == {"online": 1, "idle": 1, "offline": 1, "unknown": 1}
    # filters
    def usernames(q):
        r = api(admin).get(f"/api/admin/exams/{built.exam.id}/monitor?status={q}")
        assert r.status_code == 200
        return sorted(x["student"]["username"] for x in r.data["attempts"])

    assert usernames("offline") == ["carol"]
    assert usernames("online,idle") == ["alice", "bob"]
    assert usernames("in_progress") == ["alice", "bob", "carol", "dave"]
    assert api(admin).get(f"/api/admin/exams/{built.exam.id}/monitor?status=bogus").status_code == 400
    # a submitted attempt is no longer "online", and shows its grading status when the results module has one
    users["alice"].submit()
    row = {r["student"]["username"]: r for r in api(admin).get(f"/api/admin/exams/{built.exam.id}/monitor").data["attempts"]}["alice"]
    assert row["connection"]["state"] == "unknown"
    assert row["grading"] == {"status": "graded"}
    assert usernames("grading_issue") == []
    assert usernames("submitted") == ["alice"]


# --- incidents -----------------------------------------------------------------------------------------


def test_incident_review(admin, alice, clk):
    built, c = started(admin, alice, clk)
    beat(c)
    clk.advance(10)
    c.client.post(c.url("/events"), {"events": [{"id": "f1", "kind": "focus_lost"}]}, format="json")
    clk.advance(40)
    c.client.post(c.url("/events"), {"events": [{"id": "f2", "kind": "focus_gained"}, {"id": "fs", "kind": "fullscreen_exit"}, {"id": "on", "kind": "client_online", "payload": {"offline_ms": 8000}}]}, format="json")
    c.hidden("p1", duration_ms=12000)
    clk.advance(60)  # silence: last signal 60 s ago -> offline from +45 s
    c.submit()
    r = api(admin).get(f"/api/admin/exams/{built.exam.id}/incidents")
    assert r.status_code == 200
    assert r.data["totals"] == {"violation": 1, "focus": 1, "fullscreen": 1, "offline": 2, "limit": 0}
    (a,) = r.data["attempts"]
    assert a["student"]["username"] == "alice" and a["violation_count"] == 1
    by_type = {i["type"]: i for i in a["incidents"]}
    assert by_type["focus_lost"]["duration_seconds"] == 40
    assert by_type["tab_hidden"]["duration_seconds"] == 12
    assert by_type["client_reported_offline"]["duration_seconds"] == 8
    assert by_type["silence"]["duration_seconds"] == 15  # 60 s of silence minus the 45 s grace
    assert by_type["fullscreen_exit"]["at"]
    only = api(admin).get(f"/api/admin/exams/{built.exam.id}/incidents?kind=offline").data
    assert only["totals"]["offline"] == 2 and all(i["kind"] == "offline" for i in only["attempts"][0]["incidents"])
    assert api(admin).get(f"/api/admin/exams/{built.exam.id}/incidents?kind=bogus").status_code == 400
    assert api(alice).get(f"/api/admin/exams/{built.exam.id}/incidents").status_code == 403
