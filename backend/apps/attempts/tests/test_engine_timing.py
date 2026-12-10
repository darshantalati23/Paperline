"""V2 timing: accommodations, hard close, pause/resume, deadline adjustment, bulk force-submit,
carry-forward, early finish, per-question timers, read-only revisit, milestones."""

from datetime import timedelta

import pytest

from apps.accounts.models import User
from apps.attempts.models import Attempt, AttemptStatus
from apps.common.models import AuditLog
from apps.integrity.models import AttemptEvent

from .fixtures import Console, api, correct_payload
from .helpers import add_subsection, build_draft, publish, v2_exam

pytestmark = pytest.mark.django_db


def code(r):
    return r.data["error"]["code"]


def student(name):
    return User.objects.create_user(username=name, password="pw-" + name, role="student")


def deadline(c):
    return Attempt.objects.get(pk=c.attempt_id).deadline_at


def add_accommodation(admin, built, user, seconds, note=""):
    r = api(admin).post(f"/api/admin/exams/{built.exam.id}/accommodations", {"user_id": user.pk, "extra_seconds": seconds, "note": note}, format="json")
    assert r.status_code == 201, r.data
    return r


# --- accommodations and hard close --------------------------------------------------------------------


def test_accommodation_extends_only_attempts_started_afterwards(admin, alice, bob, clk):
    built = v2_exam(admin, clk)
    early = Console(bob, built)
    early.start()
    add_accommodation(admin, built, alice, 900, "extra time")
    late = Console(alice, built)
    late.start()
    a = Attempt.objects.get(pk=late.attempt_id)
    assert a.extra_seconds == 900 and a.deadline_at == a.started_at + timedelta(seconds=4500)
    assert deadline(early) == Attempt.objects.get(pk=early.attempt_id).started_at + timedelta(seconds=3600)
    assert AttemptEvent.objects.get(attempt=a, kind="attempt_started").payload["extra_seconds"] == 900
    assert late.state().data["attempt"]["extra_seconds"] == 900


def window_exam(admin, clk, hard):
    built = build_draft(admin, clk, mode="window", duration=3600, opens_at=clk.now() - timedelta(minutes=1),
                        closes_at=clk.now() + timedelta(seconds=3700))
    built.exam.hard_close = hard
    built.exam.save()
    return publish(admin, built)


def test_accommodation_is_capped_by_a_hard_close(admin, alice, clk):
    built = window_exam(admin, clk, hard=True)
    add_accommodation(admin, built, alice, 600)
    c = Console(alice, built)
    c.start()
    a = Attempt.objects.get(pk=c.attempt_id)
    assert a.deadline_at == built.exam.closes_at and a.extra_seconds == 100  # only 100 s fit before the hard close


def test_accommodation_may_pass_closes_at_without_hard_close(admin, alice, clk):
    built = window_exam(admin, clk, hard=False)
    add_accommodation(admin, built, alice, 600)
    c = Console(alice, built)
    c.start()
    a = Attempt.objects.get(pk=c.attempt_id)
    assert a.deadline_at == a.started_at + timedelta(seconds=4200) and a.deadline_at > built.exam.closes_at


def test_manual_close_finalises_accommodated_attempts(admin, alice, clk):
    built = v2_exam(admin, clk)
    add_accommodation(admin, built, alice, 900)
    c = Console(alice, built)
    c.start()
    assert api(admin).post(f"/api/admin/exams/{built.exam.id}/close").status_code == 200
    assert Attempt.objects.get(pk=c.attempt_id).status == AttemptStatus.SUBMITTED


def test_hard_close_truncates_a_plain_attempt_in_individual_mode(admin, alice, clk):
    built = build_draft(admin, clk, mode="individual", duration=3600, latest_start=clk.now() + timedelta(minutes=30))
    built.exam.hard_close, built.exam.closes_at = True, clk.now() + timedelta(minutes=40)
    built.exam.save()
    publish(admin, built)
    c = Console(alice, built)
    c.start()
    assert deadline(c) == built.exam.closes_at


# --- pause / resume --------------------------------------------------------------------------------------


def admin_post(admin, path, body=None):
    return api(admin).post(f"/api/admin/{path}", body or {}, format="json")


def test_pause_freezes_the_clock_and_resume_shifts_the_deadline(admin, alice, clk):
    built = v2_exam(admin, clk)
    c = Console(alice, built)
    c.start()
    original = deadline(c)
    clk.advance(600)
    r = admin_post(admin, f"attempts/{c.attempt_id}/pause", {"reason": "fire alarm"})
    assert r.status_code == 200 and r.data["paused"] is True
    assert admin_post(admin, f"attempts/{c.attempt_id}/pause").status_code == 409
    clk.advance(5000)  # far beyond the original deadline
    state = c.state()
    assert state.data["attempt"]["status"] == "in_progress" and state.data["attempt"]["paused"] is True
    assert c.clock().data["paused"] is True
    blocked = c.answer(built.keys()[0], {"selected": "a"})
    assert blocked.status_code == 409 and code(blocked) == "attempt_paused"
    assert code(c.navigate(built.keys()[1])) == "attempt_paused"
    from apps.attempts.services import finalize_overdue

    assert finalize_overdue() == 0  # the sweep leaves a paused attempt alone
    resumed = admin_post(admin, f"attempts/{c.attempt_id}/resume", {"reason": "all clear"})
    assert resumed.status_code == 200 and resumed.data["paused_total_seconds"] == 5000
    assert deadline(c) == original + timedelta(seconds=5000)
    assert c.answer(built.keys()[0], {"selected": "a"}).status_code == 200
    assert admin_post(admin, f"attempts/{c.attempt_id}/resume").status_code == 409
    kinds = list(AttemptEvent.objects.filter(attempt_id=c.attempt_id, kind__in=["attempt_paused", "attempt_unpaused"]).values_list("kind", flat=True))
    assert kinds == ["attempt_paused", "attempt_unpaused"]
    assert AuditLog.objects.filter(action__in=["attempt.pause", "attempt.resume"]).count() == 2
    timing = api(admin).get(f"/api/admin/attempts/{c.attempt_id}/timing").data
    assert timing["paused"] is False and [a["kind"] for a in timing["adjustments"]] == ["attempt_paused", "attempt_unpaused"]


def test_resume_shifts_remaining_section_windows(admin, alice, clk):
    built = v2_exam(admin, clk, sectional=True, duration=1200, sections=[("S1", 2, 600), ("S2", 2, 600)])
    c = Console(alice, built)
    c.start()
    before = Attempt.objects.get(pk=c.attempt_id).section_windows
    clk.advance(100)
    admin_post(admin, f"attempts/{c.attempt_id}/pause")
    clk.advance(300)
    admin_post(admin, f"attempts/{c.attempt_id}/resume")
    a = Attempt.objects.get(pk=c.attempt_id)
    from django.utils.dateparse import parse_datetime as p

    assert p(a.section_windows[0]["starts_at"]) == p(before[0]["starts_at"])
    assert p(a.section_windows[0]["ends_at"]) == p(before[0]["ends_at"]) + timedelta(seconds=300)
    assert p(a.section_windows[1]["starts_at"]) == p(before[1]["starts_at"]) + timedelta(seconds=300)
    assert a.deadline_at == p(a.section_windows[1]["ends_at"])


def test_pause_of_a_submitted_attempt_is_refused_and_closing_the_exam_ends_a_paused_one(admin, alice, bob, clk):
    built = v2_exam(admin, clk)
    done, paused = Console(alice, built), Console(bob, built)
    done.start(), paused.start()
    done.submit()
    assert admin_post(admin, f"attempts/{done.attempt_id}/pause").status_code == 409
    admin_post(admin, f"attempts/{paused.attempt_id}/pause")
    admin_post(admin, f"exams/{built.exam.id}/close")
    a = Attempt.objects.get(pk=paused.attempt_id)
    assert a.status == AttemptStatus.SUBMITTED and a.paused_at is None


def test_question_timer_stops_while_paused(admin, alice, clk):
    built = v2_exam(admin, clk, policies={"question_timer_seconds": 60})
    c = Console(alice, built)
    c.start()
    clk.advance(20)
    admin_post(admin, f"attempts/{c.attempt_id}/pause")
    clk.advance(500)
    admin_post(admin, f"attempts/{c.attempt_id}/resume")
    timer = c.state().data["question_timers"][built.keys()[0]]
    assert timer["used_seconds"] == 20 and timer["remaining_seconds"] == 40 and timer["expired"] is False


# --- deadline adjustment ----------------------------------------------------------------------------------


def test_adjust_deadline_by_seconds_or_absolute_with_audit_and_event(admin, alice, clk):
    built = v2_exam(admin, clk)
    c = Console(alice, built)
    c.start()
    original = deadline(c)
    r = admin_post(admin, f"attempts/{c.attempt_id}/adjust-deadline", {"extra_seconds": 300, "reason": "power cut"})
    assert r.status_code == 200 and deadline(c) == original + timedelta(seconds=300)
    target = clk.now() + timedelta(minutes=5)
    assert admin_post(admin, f"attempts/{c.attempt_id}/adjust-deadline", {"deadline_at": target.isoformat()}).status_code == 200
    assert deadline(c) == target
    event = AttemptEvent.objects.filter(attempt_id=c.attempt_id, kind="deadline_adjusted").first()
    assert event.payload["reason"] == "power cut" and event.payload["delta_seconds"] == 300
    assert AuditLog.objects.filter(action="attempt.adjust_deadline").count() == 2
    assert code(admin_post(admin, f"attempts/{c.attempt_id}/adjust-deadline", {"extra_seconds": -3600})) == "deadline_in_past"
    assert admin_post(admin, f"attempts/{c.attempt_id}/adjust-deadline", {}).status_code == 400
    assert admin_post(admin, f"attempts/{c.attempt_id}/adjust-deadline", {"extra_seconds": 5, "deadline_at": target.isoformat()}).status_code == 400
    clk.advance(301)
    assert c.answer(built.keys()[0], {"selected": "a"}).status_code == 409  # the shortened deadline holds


def test_adjust_deadline_respects_hard_close_and_sections(admin, alice, clk):
    built = window_exam(admin, clk, hard=True)
    c = Console(alice, built)
    c.start()
    r = admin_post(admin, f"attempts/{c.attempt_id}/adjust-deadline", {"extra_seconds": 7200})
    assert r.status_code == 400 and code(r) == "beyond_hard_close"
    sect = v2_exam(admin, clk, title="Sect", sectional=True, duration=1200, sections=[("S1", 1, 600), ("S2", 1, 600)])
    s = Console(student("sec"), sect)
    s.start()
    assert admin_post(admin, f"attempts/{s.attempt_id}/adjust-deadline", {"extra_seconds": 120}).status_code == 200
    a = Attempt.objects.get(pk=s.attempt_id)
    assert a.section_windows[-1]["ends_at"] == a.deadline_at.isoformat()


# --- bulk force-submit --------------------------------------------------------------------------------------


def test_bulk_force_submit(admin, alice, bob, clk):
    built = v2_exam(admin, clk)
    cs = [Console(alice, built), Console(bob, built), Console(student("carol"), built)]
    for c in cs:
        c.start()
    cs[2].submit()
    other = v2_exam(admin, clk, title="Other")
    stranger = Console(student("dave"), other)
    stranger.start()
    ids = [cs[0].attempt_id, cs[1].attempt_id, cs[2].attempt_id, stranger.attempt_id, "00000000-0000-0000-0000-000000000000"]
    r = admin_post(admin, f"exams/{built.exam.id}/force-submit", {"attempt_ids": ids})
    assert r.status_code == 200
    assert sorted(x["attempt_id"] for x in r.data["submitted"]) == sorted([cs[0].attempt_id, cs[1].attempt_id])
    reasons = {x["attempt_id"]: x["reason"] for x in r.data["skipped"]}
    assert reasons[cs[2].attempt_id] == "already_submitted" and reasons[stranger.attempt_id] == "not_found"
    assert Attempt.objects.get(pk=cs[0].attempt_id).submit_reason == "forced"
    assert Attempt.objects.get(pk=stranger.attempt_id).status == AttemptStatus.IN_PROGRESS
    assert AuditLog.objects.filter(action="attempt.force_submit").count() == 2
    assert admin_post(admin, f"exams/{built.exam.id}/force-submit", {"attempt_ids": []}).status_code == 400
    assert api(alice).post(f"/api/admin/exams/{built.exam.id}/force-submit", {"attempt_ids": ids}, format="json").status_code == 403


# --- sectional: early finish and carry-forward ---------------------------------------------------------------


def sectional(admin, clk, **policies):
    return v2_exam(admin, clk, sectional=True, duration=1800, sections=[("S1", 2, 600), ("S2", 2, 600), ("S3", 2, 600)],
                   policies={"navigation": {"mode": "sequential_sections"}, **policies})


def test_early_finish_disabled_forbids_finish_section(admin, alice, clk):
    built = sectional(admin, clk, sections={"early_finish": False})
    c = Console(alice, built)
    c.start()
    r = c.finish_section(built.sections[0]["id"])
    assert r.status_code == 403 and code(r) == "early_finish_disabled"
    clk.advance(601)  # the window ends on its own
    assert c.state().data["paper"]["sections"][1]["state"] == "active"


def test_default_sectional_finish_forfeits_unused_time(admin, alice, clk):
    built = sectional(admin, clk)
    c = Console(alice, built)
    c.start()
    clk.advance(100)
    r = c.finish_section(built.sections[0]["id"])
    assert r.status_code == 200 and r.data["accessible_question_keys"] == [] and r.data["waiting_until"]


def test_carry_forward_opens_the_next_section_immediately_and_keeps_its_end(admin, alice, clk):
    built = sectional(admin, clk, sections={"unused_time": "carry_forward"})
    c = Console(alice, built)
    c.start()
    before = Attempt.objects.get(pk=c.attempt_id)
    clk.advance(100)
    r = c.finish_section(built.sections[0]["id"])
    assert r.status_code == 200 and r.data["accessible_question_keys"] == built.keys(1)
    a = Attempt.objects.get(pk=c.attempt_id)
    from django.utils.dateparse import parse_datetime as p

    assert p(a.section_windows[1]["starts_at"]) == clk.now() and p(a.section_windows[1]["ends_at"]) == p(before.section_windows[1]["ends_at"])
    assert p(a.section_windows[0]["ends_at"]) == clk.now()
    assert a.deadline_at == before.deadline_at
    assert c.answer(built.keys(1)[0], correct_payload(built.questions[2])).status_code == 200
    state = c.state().data["paper"]["sections"]
    assert [s["state"] for s in state] == ["finished", "active", "upcoming"]


# --- per-question timers ---------------------------------------------------------------------------------------


def test_question_timer_locks_after_the_limit_and_records_one_event(admin, alice, clk):
    built = v2_exam(admin, clk, policies={"question_timer_seconds": 60})
    c = Console(alice, built)
    c.start()
    k = built.keys()
    clk.advance(30)
    timers = c.state().data["question_timers"]
    assert timers[k[0]] == {"limit_seconds": 60, "used_seconds": 30, "remaining_seconds": 30, "expired": False}
    assert c.answer(k[0], {"selected": "a"}).status_code == 200
    clk.advance(31)
    late = c.answer(k[0], {"selected": "b"}, base_revision=1)
    assert late.status_code == 403 and code(late) == "question_time_expired"
    assert code(c.answer(k[0], {"selected": "c"}, base_revision=1)) == "question_time_expired"
    events = AttemptEvent.objects.filter(attempt_id=c.attempt_id, kind="question_timer_expired")
    assert events.count() == 1 and events.first().question_key == k[0] and events.first().payload["limit_seconds"] == 60
    assert c.navigate(k[1]).status_code == 200  # moving on is allowed
    assert c.answer(k[1], {"selected": "a"}).status_code == 200  # the next question has a fresh timer
    assert c.navigate(k[0]).status_code == 200  # viewing again is allowed ...
    assert code(c.answer(k[0], {"selected": "d"}, base_revision=1)) == "question_time_expired"  # ... changing is not
    assert c.state().data["question_timers"][k[0]]["expired"] is True


def test_node_timer_overrides_the_exam_timer(admin, alice, clk):
    built = build_draft(admin, clk, n=2, policies={"question_timer_seconds": 60}, node_settings={0: {"question_timer_seconds": 0}})
    sub, qs = add_subsection(built, 0, "Timed part", 2, {"question_timer_seconds": 10})
    publish(admin, built)
    c = Console(alice, built)
    c.start()
    timers = c.state().data["question_timers"]
    assert built.keys()[0] not in timers  # section override 0 = no limit
    assert set(timers) == {str(qs[0].id), str(qs[1].id)} and timers[str(qs[0].id)]["limit_seconds"] == 10
    c.navigate(str(qs[0].id))
    clk.advance(11)
    assert code(c.answer(str(qs[0].id), {"selected": "a"})) == "question_time_expired"
    clk.advance(3000)
    assert c.answer(built.keys()[0], {"selected": "a"}).status_code == 200  # untimed question still writable


# --- read-only revisit ---------------------------------------------------------------------------------------------


def test_read_only_revisit_blocks_changes_after_leaving_a_question(admin, alice, clk):
    built = v2_exam(admin, clk, policies={"navigation": {"read_only_revisit": True}})
    c = Console(alice, built)
    c.start()
    k = built.keys()
    assert c.answer(k[0], {"selected": "a"}).status_code == 200
    assert c.answer(k[0], {"selected": "b"}, base_revision=1).status_code == 200  # still open: editable
    assert c.navigate(k[1]).status_code == 200
    r = c.answer(k[0], {"selected": "c"}, base_revision=2)
    assert r.status_code == 403 and code(r) == "read_only_revisit"
    assert c.navigate(k[0]).status_code == 200  # viewing is fine
    assert code(c.answer(k[0], {"selected": "c"}, base_revision=2)) == "read_only_revisit"  # even when it is open again
    assert c.state().data["nav"]["read_only_question_keys"] == [k[0], k[1]]  # both were left
    assert c.answer(k[2], {"selected": "a"}).status_code == 200  # never visited via navigate: first write allowed


def test_node_level_read_only_overrides_the_exam(admin, alice, clk):
    built = build_draft(admin, clk, n=2, node_settings={0: {"read_only_revisit": True}})
    publish(admin, built)
    c = Console(alice, built)
    c.start()
    c.navigate(built.keys()[1])
    assert code(c.answer(built.keys()[0], {"selected": "a"})) == "read_only_revisit"


# --- hierarchical navigation ----------------------------------------------------------------------------------------


def test_section_forward_only_override_on_a_free_exam(admin, alice, clk):
    built = build_draft(admin, clk, n=3, node_settings={0: {"navigation": "forward_only"}})
    publish(admin, built)
    c = Console(alice, built)
    c.start()
    k = built.keys()
    assert c.navigate(k[1]).status_code == 200
    back = c.navigate(k[0])
    assert back.status_code == 403 and code(back) == "navigation_forbidden"
    assert code(c.answer(k[0], {"selected": "a"})) == "question_locked"
    assert c.state().data["nav"]["accessible_question_keys"] == k[1:]
    assert c.answer(k[1], {"selected": "a"}).status_code == 200


def test_sequential_node_forbids_skipping_but_allows_revisits(admin, alice, clk):
    built = build_draft(admin, clk, n=5, node_settings={0: {"navigation": "sequential"}})
    publish(admin, built)
    c = Console(alice, built)
    c.start()
    k = built.keys()
    assert code(c.navigate(k[2])) == "navigation_forbidden"
    assert c.navigate(k[1]).status_code == 200
    assert c.navigate(k[0]).status_code == 200  # back is fine
    assert c.navigate(k[2]).status_code == 200  # one past the furthest
    assert code(c.answer(k[4], {"selected": "a"})) == "navigation_forbidden"
    assert code(c.answer(k[3], {"selected": "a"})) == "navigation_forbidden"  # not entered yet: no writes either
    assert c.answer(k[1], {"selected": "a"}).status_code == 200  # an earlier question can still be answered


def test_subsection_overrides_section_and_exam(admin, alice, clk):
    built = build_draft(admin, clk, n=1, policies={"navigation": {"mode": "forward_only"}}, node_settings={0: {"navigation": "forward_only"}})
    sub, qs = add_subsection(built, 0, "Free part", 3, {"navigation": "free"})
    publish(admin, built)
    c = Console(alice, built)
    c.start()
    keys = [str(q.id) for q in qs]
    assert c.navigate(keys[2]).status_code == 200
    assert c.navigate(keys[0]).status_code == 200  # the subsection is free despite exam + section
    assert code(c.navigate(built.keys()[0])) == "navigation_forbidden"  # the section's own question is behind the frontier


def test_exam_forward_only_with_a_free_section(admin, alice, clk):
    built = build_draft(admin, clk, sections=[("A", 2, None), ("B", 2, None)], policies={"navigation": {"mode": "forward_only"}},
                        node_settings={0: {"navigation": "free"}})
    publish(admin, built)
    c = Console(alice, built)
    c.start()
    a, b = built.keys(0), built.keys(1)
    assert c.navigate(a[1]).status_code == 200 and c.navigate(a[0]).status_code == 200  # free section
    assert c.navigate(b[0]).status_code == 200 and c.navigate(b[1]).status_code == 200
    assert c.navigate(a[0]).status_code == 200  # still free although the exam is forward-only
    assert code(c.navigate(b[0])) == "navigation_forbidden"  # section B inherits forward-only


# --- warnings --------------------------------------------------------------------------------------------------------


def test_warning_milestones_are_exposed_as_instants(admin, alice, clk):
    built = v2_exam(admin, clk, policies={"warnings": {"halfway": True, "final_minutes": 5, "milestones_minutes": [30, 10]}})
    c = Console(alice, built)
    c.start()
    w = c.state().data["warnings"]
    assert w["milestones_minutes"] == [30, 10]
    kinds = [(m["kind"], m["minutes_remaining"]) for m in w["milestones"]]
    # the 30-minute milestone coincides with the halfway point and is reported once
    assert kinds == [("halfway", 30.0), ("milestone", 10), ("final", 5), ("final_minute", 1)]
    a = Attempt.objects.get(pk=c.attempt_id)
    final = next(m for m in w["milestones"] if m["kind"] == "final")
    assert final["at"] == (a.deadline_at - timedelta(minutes=5)).isoformat()
