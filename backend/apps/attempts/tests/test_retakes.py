"""Retakes: numbering, one running attempt, attempt limit, cooldown, release gating, migration."""

from datetime import timedelta

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

from apps.accounts.models import User
from apps.attempts.models import Attempt, AttemptStatus

from .fixtures import Console, api, correct_payload
from .helpers import v2_exam

pytestmark = pytest.mark.django_db


def code(r):
    return r.data["error"]["code"]


def student(name):
    return User.objects.create_user(username=name, password="pw-" + name, role="student")


def retake_exam(admin, clk, **attempts):
    return v2_exam(admin, clk, policies={"attempts": {"max_attempts": 3, **attempts}})


def test_default_policy_is_one_attempt_and_keeps_v1_error(admin, alice, clk):
    built = v2_exam(admin, clk)
    c = Console(alice, built)
    assert c.start().status_code == 200
    assert c.submit().status_code == 200
    again = Console(alice, built).start()
    assert again.status_code == 409 and code(again) == "already_submitted"
    assert Attempt.objects.get(user=alice).number == 1


def test_retake_numbers_and_one_running_attempt(admin, alice, clk):
    built = retake_exam(admin, clk)
    first = Console(alice, built)
    r = first.start()
    assert r.data["attempt_number"] == 1
    # Starting again while running resumes the same attempt, never a second one.
    again = Console(alice, built).start()
    assert again.data["attempt_id"] == r.data["attempt_id"] and again.data["resumed"] is True
    first.submit()
    second = Console(alice, built)
    r2 = second.start()
    assert r2.status_code == 200 and r2.data["attempt_number"] == 2 and r2.data["attempt_id"] != r.data["attempt_id"]
    assert list(Attempt.objects.filter(user=alice).order_by("number").values_list("number", "status")) == [
        (1, AttemptStatus.SUBMITTED), (2, AttemptStatus.IN_PROGRESS)]
    # Each attempt has its own responses.
    q = built.keys()[0]
    assert second.answer(q, correct_payload(built.questions[0])).status_code == 200
    assert second.state().data["responses"][q]["payload"] is not None
    assert first.state().data["responses"][q]["payload"] is None  # attempts are independent
    second.submit()
    third = Console(alice, built).start()
    assert third.data["attempt_number"] == 3
    Console(alice, built)  # fresh console objects do not matter
    assert Attempt.objects.filter(user=alice, status="in_progress").count() == 1


def test_attempt_limit_reached(admin, alice, clk):
    built = retake_exam(admin, clk)
    for n in (1, 2, 3):
        c = Console(alice, built)
        assert c.start().data["attempt_number"] == n
        c.submit()
    blocked = Console(alice, built).start()
    assert blocked.status_code == 409 and code(blocked) == "attempt_limit_reached"
    assert blocked.data["error"]["details"]["max_attempts"] == 3


def test_unlimited_attempts_and_ranking_does_not_change_start_rules(admin, alice, clk):
    for ranking in ("first", "latest", "highest"):
        built = v2_exam(admin, clk, policies={"attempts": {"max_attempts": None, "ranking": ranking}})
        for n in range(1, 4):
            c = Console(alice, built)
            assert c.start().data["attempt_number"] == n
            c.submit()


def test_cooldown_blocks_until_elapsed(admin, alice, clk):
    built = retake_exam(admin, clk, cooldown_minutes=30)
    c = Console(alice, built)
    c.start()
    c.submit()
    clk.advance(10 * 60)
    blocked = Console(alice, built).start()
    assert blocked.status_code == 409 and code(blocked) == "cooldown_active"
    details = blocked.data["error"]["details"]
    assert details["start_blocked"] is True and details["seconds_remaining"] == 20 * 60
    clk.advance(20 * 60)
    assert Console(alice, built).start().status_code == 200


def test_retake_obeys_timing_rules(admin, alice, clk):
    opens, closes = clk.now() - timedelta(minutes=5), clk.now() + timedelta(minutes=30)
    built = v2_exam(admin, clk, mode="window", duration=1200, opens_at=opens, closes_at=closes,
                      policies={"attempts": {"max_attempts": 2}})
    c = Console(alice, built)
    assert c.start().status_code == 200
    c.submit()
    clk.advance(15 * 60)  # 15 min left in the window, 20 needed
    r = Console(alice, built).start()
    assert r.status_code == 409 and code(r) == "insufficient_time"
    clk.advance(20 * 60)
    assert code(Console(alice, built).start()) == "window_closed"


def test_retake_refused_after_answers_released_unless_practice(admin, alice, clk):
    from django.utils import timezone as tz

    built = retake_exam(admin, clk)
    c = Console(alice, built)
    c.start()
    c.submit()
    from apps.exams.models import Exam

    Exam.objects.filter(pk=built.exam.pk).update(solutions_released_at=tz.now())
    blocked = Console(alice, built).start()
    assert blocked.status_code == 409 and code(blocked) == "retake_closed_after_release"

    practice = v2_exam(admin, clk, title="Practice", mode="untimed", duration=None,
                         policies={"attempts": {"max_attempts": None}})
    p = Console(alice, practice)
    p.start()
    p.submit()
    Exam.objects.filter(pk=practice.exam.pk).update(solutions_released_at=tz.now())
    assert Console(alice, practice).start().status_code == 200


def test_expired_attempt_is_finalised_then_retake_starts(admin, alice, clk):
    built = retake_exam(admin, clk)
    c = Console(alice, built)
    c.start()
    clk.advance(3601)
    r = Console(alice, built).start()
    assert r.status_code == 200 and r.data["attempt_number"] == 2
    first = Attempt.objects.get(user=alice, number=1)
    assert first.status == AttemptStatus.SUBMITTED and first.submit_reason == "expired"


def test_catalogue_and_detail_expose_attempt_counts_and_history(admin, alice, clk):
    built = retake_exam(admin, clk, cooldown_minutes=10)
    c = Console(alice, built)
    c.start()
    c.submit()
    row = next(e for e in api(alice).get("/api/student/exams").data["exams"] if e["id"] == str(built.exam.id))
    a = row["attempts"]
    assert (a["used"], a["max"], a["remaining"], a["can_retake"]) == (1, 3, 2, False)
    assert a["retake_blocked_reason"]["code"] == "cooldown_active"
    assert a["history"][0]["number"] == 1 and a["history"][0]["status"] == "submitted"
    assert row["availability"] == "completed" and row["attempt"]["number"] == 1
    clk.advance(601)
    detail = api(alice).get(f"/api/student/exams/{built.exam.id}").data
    assert detail["can_start"] is True and detail["attempts"]["can_retake"] is True and detail["start_blocked_reason"] is None


@pytest.mark.django_db(transaction=True)
def test_migration_numbers_existing_attempts_and_swaps_constraints(admin, alice, clk):
    """Existing rows get number 1; the old unique constraint is replaced by the V2 ones."""
    executor = MigrationExecutor(connection)
    executor.migrate([("attempts", "0001_initial")])
    old_apps = executor.loader.project_state([("attempts", "0001_initial")]).apps
    built = v2_exam(admin, clk)  # uses current models, create attempt rows through the historical model below
    OldAttempt = old_apps.get_model("attempts", "Attempt")
    version = built.exam.published_version
    now = timezone.now()
    OldAttempt.objects.create(
        exam_id=built.exam.pk, exam_version_id=version.pk, user_id=alice.pk, acknowledged_at=now, started_at=now,
        session_token="t", session_started_at=now, last_activity_at=now, ordering={}, nav_state={},
    )
    executor = MigrationExecutor(connection)
    executor.migrate(executor.loader.graph.leaf_nodes())
    row = Attempt.objects.get(user=alice)
    assert row.number == 1 and row.extra_seconds == 0 and row.paused_at is None
    names = {c.name for c in Attempt._meta.constraints}
    assert {"uniq_attempt_number", "uniq_active_attempt"} <= names and "uniq_attempt_per_student" not in names
