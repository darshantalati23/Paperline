"""Navigation policies: free, sequential sections, forward-only and sectional timing."""

from datetime import timedelta

import pytest

from apps.attempts.models import Attempt
from apps.integrity.models import AttemptEvent

from .fixtures import Console, make_exam

pytestmark = pytest.mark.django_db


def code(r):
    return r.data["error"]["code"]


def individual(admin, clk, **kw):
    return make_exam(admin, mode="individual", latest_start=clk.now() + timedelta(hours=2), **kw)


def test_free_navigation_moves_anywhere_and_records_visits(admin, alice, clk):
    built = individual(admin, clk, n=4)
    c = Console(alice, built)
    c.start()
    keys = built.keys()
    assert c.state().data["nav"]["current_question"] == keys[0]
    r = c.navigate(keys[3])
    assert r.status_code == 200 and r.data["current_question"] == keys[3]
    assert set(r.data["accessible_question_keys"]) == set(keys)
    assert c.navigate(keys[1]).status_code == 200  # going back is fine
    state = c.state().data
    assert state["responses"][keys[3]]["visited"] is True and state["responses"][keys[2]]["visited"] is False
    assert state["nav"]["current_question"] == keys[1]
    assert c.navigate("not-a-question").status_code == 400


def test_navigate_is_idempotent_for_a_retried_op(admin, alice, clk):
    built = individual(admin, clk, n=3)
    c = Console(alice, built)
    c.start()
    k = built.keys()
    c.navigate(k[1], op_id="same")
    count = AttemptEvent.objects.filter(attempt_id=c.attempt_id, kind="question_enter").count()
    assert c.navigate(k[1], op_id="same").status_code == 200
    assert AttemptEvent.objects.filter(attempt_id=c.attempt_id, kind="question_enter").count() == count


def test_navigate_records_exit_and_enter_with_server_time(admin, alice, clk):
    built = individual(admin, clk, n=3)
    c = Console(alice, built)
    c.start()
    k = built.keys()
    clk.advance(30)
    c.navigate(k[1])
    events = list(AttemptEvent.objects.filter(attempt_id=c.attempt_id, kind__in=["question_enter", "question_exit"]).order_by("id"))
    assert [(e.kind, e.question_key) for e in events] == [("question_enter", k[0]), ("question_exit", k[0]), ("question_enter", k[1])]
    assert events[1].server_ts - events[0].server_ts == timedelta(seconds=30)


def test_sequential_sections_require_finish_section(admin, alice, clk):
    built = individual(
        admin, clk, sections=[("A", 2, None), ("B", 2, None)], policies={"navigation": {"mode": "sequential_sections"}}
    )
    c = Console(alice, built)
    c.start()
    a, b = built.keys(0), built.keys(1)
    sid_a, sid_b = built.sections[0]["id"], built.sections[1]["id"]
    state = c.state().data
    assert [s["state"] for s in state["paper"]["sections"]] == ["active", "upcoming"]
    assert state["nav"]["accessible_question_keys"] == a

    blocked = c.navigate(b[0])
    assert blocked.status_code == 403 and code(blocked) == "section_locked"
    write = c.answer(b[0], {"selected": "a"})
    assert write.status_code == 403 and code(write) == "section_locked"
    assert c.answer(a[0], {"selected": "a"}).status_code == 200

    # Finishing a section the student has not reached is not allowed.
    assert code(c.finish_section(sid_b)) == "navigation_forbidden"
    done = c.finish_section(sid_a)
    assert done.status_code == 200 and done.data["current_question"] == b[0]
    assert done.data["finished_sections"] == [sid_a] and done.data["accessible_question_keys"] == b
    assert c.finish_section(sid_a).status_code == 200  # idempotent repeat

    old = c.answer(a[0], {"selected": "b"}, base_revision=1)
    assert old.status_code == 403 and code(old) == "section_locked"
    assert c.navigate(a[1]).status_code == 403
    assert c.answer(b[0], {"selected": "c"}).status_code == 200
    assert [s["state"] for s in c.state().data["paper"]["sections"]] == ["finished", "active"]
    assert AttemptEvent.objects.filter(attempt_id=c.attempt_id, kind="section_finished").count() == 1


def test_finish_section_is_refused_when_sections_do_not_lock(admin, alice, clk):
    built = individual(admin, clk, sections=[("A", 1, None), ("B", 1, None)])
    c = Console(alice, built)
    c.start()
    assert code(c.finish_section(built.sections[0]["id"])) == "navigation_forbidden"
    assert c.finish_section("nope").status_code in (400, 403)


def test_forward_only_never_goes_back(admin, alice, clk):
    built = individual(admin, clk, n=4, policies={"navigation": {"mode": "forward_only"}})
    c = Console(alice, built)
    c.start()
    k = built.keys()
    assert c.answer(k[0], {"selected": "a"}).status_code == 200
    assert c.navigate(k[1]).data["accessible_question_keys"] == k[1:]
    back = c.navigate(k[0])
    assert back.status_code == 403 and code(back) == "navigation_forbidden"
    locked = c.answer(k[0], {"selected": "b"}, base_revision=1)
    assert locked.status_code == 403 and code(locked) == "question_locked"
    assert c.navigate(k[3]).status_code == 200  # skipping ahead is allowed ...
    assert code(c.navigate(k[2])) == "navigation_forbidden"  # ... but forfeits what was skipped
    assert c.state().data["nav"]["furthest_index"] == 3


def sectional(admin, clk, nav="sequential_sections"):
    return make_exam(
        admin, mode="individual", sectional=True, duration=None, latest_start=clk.now() + timedelta(hours=2),
        sections=[("A", 2, 600), ("B", 2, 600)], policies={"navigation": {"mode": nav}},
    )


def test_sectional_timing_windows_lock_sections_and_unused_time_is_lost(admin, alice, clk):
    built = sectional(admin, clk)
    c = Console(alice, built)
    c.start()
    start = clk.now()
    a, b = built.keys(0), built.keys(1)
    state = c.state().data
    assert state["paper"]["sections"][0]["window"] == {"starts_at": start.isoformat(), "ends_at": (start + timedelta(seconds=600)).isoformat()}
    assert [s["state"] for s in state["paper"]["sections"]] == ["active", "upcoming"]
    assert state["nav"]["accessible_question_keys"] == a
    assert c.clock().data["current_section_id"] == built.sections[0]["id"]

    clk.advance(100)
    assert c.answer(a[0], {"selected": "a"}).status_code == 200
    done = c.finish_section(built.sections[0]["id"])  # finish early: the student now waits
    assert done.status_code == 200
    assert done.data["accessible_question_keys"] == [] and done.data["current_question"] is None
    assert done.data["waiting_until"] == (start + timedelta(seconds=600)).isoformat()
    assert c.answer(b[0], {"selected": "a"}).status_code == 403  # B's window has not opened
    assert c.clock().data["current_section_id"] is None

    clk.set(start + timedelta(seconds=600))  # B opens; the 500 s saved from A are not carried over
    state = c.state().data
    assert [s["state"] for s in state["paper"]["sections"]] == ["finished", "active"]
    assert state["nav"]["current_question"] == b[0]
    assert c.navigate(b[0]).status_code == 200
    assert c.answer(b[0], {"selected": "c"}).status_code == 200
    assert Attempt.objects.get(pk=c.attempt_id).deadline_at == start + timedelta(seconds=1200)

    clk.set(start + timedelta(seconds=1200))
    assert c.answer(b[1], {"selected": "a"}).status_code == 409  # whole attempt over
    assert Attempt.objects.get(pk=c.attempt_id).submit_reason == "expired"


def test_sectional_window_end_locks_a_section_that_was_not_finished(admin, alice, clk):
    built = sectional(admin, clk, nav="free")
    c = Console(alice, built)
    c.start()
    a, b = built.keys(0), built.keys(1)
    assert c.navigate(b[0]).status_code == 403  # even with free navigation only the active window is open
    clk.advance(600)
    state = c.state().data
    assert [s["state"] for s in state["paper"]["sections"]] == ["locked", "active"]
    locked = c.answer(a[0], {"selected": "a"})
    assert locked.status_code == 403 and code(locked) == "section_locked"
    assert c.navigate(b[1]).status_code == 200 and c.answer(b[1], {"selected": "a"}).status_code == 200
    assert code(c.finish_section(built.sections[0]["id"])) == "section_locked"


def test_content_of_a_future_section_is_withheld_under_sectional_timing(admin, alice, clk):
    built = sectional(admin, clk)
    c = Console(alice, built)
    c.start()
    paper = c.state().data["paper"]
    for key in built.keys(1):
        q = paper["questions"][key]
        assert q["content_md"] == "" and q["definition"] == {} and q["withheld"] is True
    for key in built.keys(0):
        assert paper["questions"][key]["content_md"] and "withheld" not in paper["questions"][key]
    clk.advance(600)
    paper = c.state().data["paper"]
    assert paper["questions"][built.keys(1)[0]]["content_md"]


def test_time_spent_is_derived_from_enter_and_exit_events(admin, alice, clk):
    from apps.results.models import QuestionResult

    built = individual(admin, clk, n=3)
    c = Console(alice, built)
    c.start()
    k = built.keys()
    clk.advance(40)  # on question 1
    c.navigate(k[1])
    clk.advance(25)  # on question 2
    c.navigate(k[0])
    clk.advance(10)  # back on question 1
    c.navigate(k[2])
    clk.advance(5)  # open interval on question 3, ended by the submission
    c.submit()
    spent = {r.question_key: r.time_spent_seconds for r in QuestionResult.objects.filter(attempt_id=c.attempt_id)}
    assert spent == {k[0]: 50, k[1]: 25, k[2]: 5}


def test_time_waiting_between_sectional_windows_is_not_counted(admin, alice, clk):
    from apps.results.models import QuestionResult

    built = sectional(admin, clk)
    c = Console(alice, built)
    c.start()
    a = built.keys(0)
    clk.advance(60)
    c.navigate(a[1])
    clk.advance(840)  # the student leaves the page open on A's second question long past the window
    c.submit()
    spent = {r.question_key: r.time_spent_seconds for r in QuestionResult.objects.filter(attempt_id=c.attempt_id)}
    assert spent[a[0]] == 60
    assert spent[a[1]] == 540  # capped at the end of section A's window (600 s), not 840
