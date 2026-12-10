"""Start eligibility, deadlines and section windows for every timing mode (ARCHITECTURE §6)."""

from datetime import timedelta

import pytest

from apps.accounts.models import User
from apps.attempts.models import Attempt

from .fixtures import Console, make_exam

pytestmark = pytest.mark.django_db


def student(name: str) -> User:
    return User.objects.create_user(username=name, password="pw-" + name, role="student")


def code(response) -> str:
    return response.data["error"]["code"]


def deadline_of(console: Console):
    return Attempt.objects.get(pk=console.attempt_id).deadline_at


def test_global_start_window_and_common_deadline(admin, clk):
    opens = clk.now() + timedelta(minutes=10)
    built = make_exam(admin, mode="global", duration=3600, opens_at=opens, late_entry=300)

    early = Console(student("early"), built).start()
    assert early.status_code == 409 and code(early) == "not_open_yet"

    clk.set(opens)
    on_time = Console(student("ontime"), built)
    assert on_time.start().status_code == 200
    clk.set(opens + timedelta(seconds=300))  # last allowed second (inclusive)
    late = Console(student("late"), built)
    assert late.start().status_code == 200
    # Everyone shares the same deadline, regardless of when they joined.
    assert deadline_of(on_time) == deadline_of(late) == opens + timedelta(seconds=3600)

    clk.set(opens + timedelta(seconds=301))
    too_late = Console(student("toolate"), built).start()
    assert too_late.status_code == 409 and code(too_late) == "late_entry_closed"


def test_global_without_late_entry_only_allows_the_start_instant(admin, clk):
    opens = clk.now()
    built = make_exam(admin, mode="global", duration=3600, opens_at=opens, late_entry=0)
    assert Console(student("a"), built).start().status_code == 200
    clk.advance(1)
    assert code(Console(student("b"), built).start()) == "late_entry_closed"


def test_window_requires_full_duration_unless_shortened(admin, clk):
    opens, closes = clk.now() - timedelta(minutes=30), clk.now() + timedelta(minutes=60)
    built = make_exam(admin, mode="window", duration=3600, opens_at=opens, closes_at=closes)

    first = Console(student("w1"), built)
    assert first.start().status_code == 200
    assert deadline_of(first) == clk.now() + timedelta(seconds=3600)  # exactly fits: allowed

    clk.advance(60)  # now + 3600 > closes_at
    blocked = Console(student("w2"), built).start()
    assert blocked.status_code == 409 and code(blocked) == "insufficient_time"

    clk.set(closes)
    closed = Console(student("w3"), built).start()
    assert closed.status_code == 409 and code(closed) == "window_closed"


def test_window_shortened_attempt_ends_with_the_window(admin, clk):
    opens, closes = clk.now() - timedelta(minutes=30), clk.now() + timedelta(minutes=60)
    built = make_exam(admin, mode="window", duration=3600, opens_at=opens, closes_at=closes, shortened=True)
    clk.advance(40 * 60)  # only 20 minutes remain
    c = Console(student("short"), built)
    assert c.start().status_code == 200
    assert deadline_of(c) == closes
    clk.set(closes)
    assert code(Console(student("short2"), built).start()) == "window_closed"


def test_window_not_open_yet(admin, clk):
    built = make_exam(admin, mode="window", duration=3600, opens_at=clk.now() + timedelta(hours=1), closes_at=clk.now() + timedelta(hours=3))
    assert code(Console(student("early"), built).start()) == "not_open_yet"


def test_individual_gets_own_duration_until_latest_start(admin, clk):
    built = make_exam(
        admin, mode="individual", duration=1800, opens_at=clk.now(), latest_start=clk.now() + timedelta(hours=2)
    )
    a = Console(student("i1"), built)
    a.start()
    clk.advance(3600)
    b = Console(student("i2"), built)
    b.start()
    assert deadline_of(a) == a_started(a) + timedelta(seconds=1800)
    assert deadline_of(b) == deadline_of(a) + timedelta(seconds=3600)  # own countdown
    clk.set(clk.now() + timedelta(hours=1, seconds=1))  # beyond latest_start_at
    assert code(Console(student("i3"), built).start()) == "window_closed"


def a_started(console: Console):
    return Attempt.objects.get(pk=console.attempt_id).started_at


def test_untimed_deadline_is_closing_time_or_none(admin, clk):
    open_ended = make_exam(admin, mode="untimed", duration=None, title="Practice")
    c = Console(student("p1"), open_ended)
    assert c.start().status_code == 200
    assert deadline_of(c) is None
    assert c.state().data["attempt"]["deadline_at"] is None

    closing = clk.now() + timedelta(hours=1)
    bounded = make_exam(admin, mode="untimed", duration=None, closes_at=closing, title="Practice 2")
    d = Console(student("p2"), bounded)
    d.start()
    assert deadline_of(d) == closing


def test_closed_exam_rejects_new_starts(admin, clk):
    built = make_exam(admin, mode="untimed", duration=None)
    api_admin = Console(admin, built).client
    assert api_admin.post(f"/api/admin/exams/{built.exam.id}/close", {}, format="json").status_code == 200
    r = Console(student("c1"), built).start()
    assert r.status_code == 409 and code(r) == "exam_closed"


def test_start_uses_the_published_snapshot_not_the_mutable_draft(admin, clk):
    built = make_exam(admin, mode="individual", duration=1800, latest_start=clk.now() + timedelta(hours=1))
    # Someone edits the draft columns after publication: attempts must not notice.
    type(built.exam).objects.filter(pk=built.exam.pk).update(duration_seconds=60, latest_start_at=clk.now() - timedelta(days=1))
    c = Console(student("snap"), built)
    assert c.start().status_code == 200
    assert deadline_of(c) == a_started(c) + timedelta(seconds=1800)


def test_sectional_windows_from_attempt_start(admin, clk):
    built = make_exam(
        admin, mode="individual", sectional=True, duration=None, latest_start=clk.now() + timedelta(hours=1),
        sections=[("A", 2, 600), ("B", 2, 900)],
        policies={"navigation": {"mode": "sequential_sections"}},
    )
    c = Console(student("sec"), built)
    c.start()
    attempt = Attempt.objects.get(pk=c.attempt_id)
    start = attempt.started_at
    assert attempt.deadline_at == start + timedelta(seconds=1500)
    w = attempt.section_windows
    assert [x["section_id"] for x in w] == [s["id"] for s in built.sections]
    assert w[0]["starts_at"] == start.isoformat() and w[0]["ends_at"] == (start + timedelta(seconds=600)).isoformat()
    assert w[1]["ends_at"] == (start + timedelta(seconds=1500)).isoformat()


def test_sectional_windows_in_global_mode_are_fixed_from_opens_at(admin, clk):
    opens = clk.now()
    built = make_exam(
        admin, mode="global", sectional=True, duration=None, opens_at=opens, late_entry=1000,
        sections=[("A", 2, 600), ("B", 2, 600)],
    )
    clk.set(opens + timedelta(seconds=700))  # a latecomer joins during section B
    c = Console(student("latecomer"), built)
    assert c.start().status_code == 200
    state = c.state().data
    attempt = Attempt.objects.get(pk=c.attempt_id)
    assert attempt.deadline_at == opens + timedelta(seconds=1200)
    states = {s["id"]: s["state"] for s in state["paper"]["sections"]}
    assert states[built.sections[0]["id"]] == "locked"  # already over, cannot be recovered
    assert states[built.sections[1]["id"]] == "active"
    assert state["nav"]["current_question"] in built.keys(1)
