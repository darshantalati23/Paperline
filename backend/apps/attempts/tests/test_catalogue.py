"""Student catalogue grouping and the pre-start information page."""

from datetime import timedelta

import pytest

from .fixtures import Console, api, make_exam, make_mcq, make_msq

pytestmark = pytest.mark.django_db


def listing(user):
    data = api(user).get("/api/student/exams").data
    return {e["title"]: e for e in data["exams"]}, data["groups"]


def test_availability_states(admin, alice, bob, clk):
    now = clk.now()
    make_exam(admin, title="Open now", mode="individual", latest_start=now + timedelta(hours=3))
    make_exam(admin, title="Later", mode="global", duration=3600, opens_at=now + timedelta(days=1), late_entry=0)
    make_exam(admin, title="Over", mode="global", duration=3600, opens_at=now - timedelta(days=1), late_entry=0)
    submitted = make_exam(admin, title="Done", mode="individual", latest_start=now + timedelta(hours=3))
    running = make_exam(admin, title="Running", mode="individual", latest_start=now + timedelta(hours=3))
    Console(alice, running).start()
    d = Console(alice, submitted)
    d.start()
    d.submit()

    by_title, groups = listing(alice)
    assert {t: e["availability"] for t, e in by_title.items()} == {
        "Open now": "available", "Later": "upcoming", "Over": "missed", "Done": "completed", "Running": "in_progress",
    }
    assert by_title["Running"]["attempt"]["status"] == "in_progress"
    assert by_title["Done"]["attempt"]["status"] == "submitted"
    assert by_title["Open now"]["attempt"] is None
    assert set(groups) == {"available", "upcoming", "in_progress", "completed", "missed", "closed"}
    assert groups["completed"] == [by_title["Done"]["id"]]
    # Another student sees the same exams with their own state.
    other, _ = listing(bob)
    assert other["Done"]["availability"] == "available" and other["Running"]["availability"] == "available"


def test_catalogue_entry_fields(admin, alice, clk):
    now = clk.now()
    make_exam(admin, title="Fields", mode="global", duration=5400, opens_at=now + timedelta(hours=1), late_entry=600, n=4)
    e = listing(alice)[0]["Fields"]
    assert e["question_count"] == 4 and e["max_score"] == "16" and e["duration_seconds"] == 5400
    assert e["timing_mode"] == "global"
    assert e["schedule"]["start_from"] == (now + timedelta(hours=1)).isoformat()
    assert e["schedule"]["start_until"] == (now + timedelta(hours=1, seconds=600)).isoformat()
    assert e["schedule"]["ends_at"] == (now + timedelta(hours=1, seconds=5400)).isoformat()
    assert e["results"] == {"scores_released": False, "solutions_released": False}


def test_closed_exam_visibility_and_state(admin, alice, bob, clk):
    now = clk.now()
    taken = make_exam(admin, title="Taken", mode="untimed", duration=None)
    untouched = make_exam(admin, title="Untouched", mode="untimed", duration=None)
    never_opened = make_exam(admin, title="Never opened", mode="individual", opens_at=now + timedelta(days=1), latest_start=now + timedelta(days=2))
    Console(alice, taken).start()
    admin_api = api(admin)
    for b in (taken, untouched, never_opened):
        assert admin_api.post(f"/api/admin/exams/{b.exam.id}/close", {}, format="json").status_code == 200
    mine, _ = listing(alice)
    assert mine["Taken"]["availability"] == "completed"  # closing submitted it
    assert mine["Untouched"]["availability"] == "closed"
    assert "Never opened" not in mine


def test_exam_detail_describes_structure_marking_and_rules(admin, alice, clk):
    built = make_exam(
        admin, title="Detail", mode="individual", latest_start=clk.now() + timedelta(hours=1), duration=1800,
        sections=[("Maths", 2, None), ("Logic", 1, None)],
        policies={
            "navigation": {"mode": "forward_only", "lock_on_commit": True},
            "integrity": {"tab_switch_limit": 2, "on_exceed": "auto_submit"},
            "calculator": "basic",
        },
    )
    d = api(alice).get(f"/api/student/exams/{built.exam.id}").data
    assert d["title"] == "Detail" and d["instructions_md"]
    assert d["totals"] == {"question_count": 3, "max_score": "12", "max_score_display": "12"}
    assert [s["title"] for s in d["sections"]] == ["Maths", "Logic"]
    assert [s["question_count"] for s in d["sections"]] == [2, 1]
    assert d["sections"][0]["marking"] == [{"summary": d["marking"][0]["summary"], "count": 2}]
    assert d["marking"][0]["count"] == 3
    assert d["navigation"]["mode"] == "forward_only" and d["navigation"]["lock_on_commit"] is True
    assert "forward" in d["navigation"]["explanation"].lower()
    assert d["integrity"]["tab_switch_limit"] == 2 and "submitted automatically" in d["integrity"]["explanation"]
    assert "camera" in d["integrity"]["explanation"]
    assert d["calculator"] == "basic" and d["timing"]["duration_seconds"] == 1800
    assert d["timing"]["explanation"]
    assert d["can_start"] is True and d["start_blocked_reason"] is None


def test_exam_detail_explains_why_start_is_blocked(admin, alice, clk):
    now = clk.now()
    later = make_exam(admin, title="Later", mode="global", duration=3600, opens_at=now + timedelta(hours=2), late_entry=0)
    d = api(alice).get(f"/api/student/exams/{later.exam.id}").data
    assert d["can_start"] is False and d["start_blocked_reason"]["code"] == "not_open_yet"
    gone = make_exam(admin, title="Gone", mode="global", duration=3600, opens_at=now - timedelta(hours=1), late_entry=0)
    assert api(alice).get(f"/api/student/exams/{gone.exam.id}").data["start_blocked_reason"]["code"] == "late_entry_closed"
    # A running attempt can always be resumed, even when a fresh start would be refused.
    c = Console(alice, make_exam(admin, title="Resumable", mode="global", duration=3600, opens_at=now, late_entry=0))
    c.start()
    clk.advance(5)
    d = api(alice).get(f"/api/student/exams/{c.exam.id}").data
    assert d["can_start"] is True and d["attempt"]["id"] == c.attempt_id


def test_draft_exam_detail_is_not_found(admin, alice, clk):
    draft = make_exam(admin, mode="untimed", duration=None, publish=False)
    assert api(alice).get(f"/api/student/exams/{draft.exam.id}").status_code == 404
    assert api(alice).post(f"/api/student/exams/{draft.exam.id}/start", {"acknowledged": True}, format="json").status_code == 404


def test_msq_exam_detail_never_reveals_option_level_marking(admin, alice, clk):
    built = make_exam(admin, mode="untimed", duration=None, question_factory=make_msq)
    text = str(api(alice).get(f"/api/student/exams/{built.exam.id}").data)
    assert "SOLUTION-SECRET" not in text
