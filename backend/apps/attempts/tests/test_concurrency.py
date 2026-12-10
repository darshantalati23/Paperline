"""Concurrency: simultaneous starts / submits, write-vs-deadline and takeover-vs-write races.

Each worker uses its own database connection (threads + ``transaction=True``)."""

import threading
from datetime import timedelta

import pytest
from django.db import connection, connections
from django.db.models import Count

from apps.accounts.models import User
from apps.attempts import services
from apps.attempts.models import Attempt, AttemptStatus
from apps.common import clock as clock_module
from apps.common.errors import ApiError
from apps.integrity.models import AttemptEvent
from apps.results.models import QuestionResult

from .fixtures import Console, correct_payload
from .helpers import v2_exam

pytestmark = pytest.mark.django_db(transaction=True)


def run_parallel(*calls):
    """Run callables in separate threads (each with its own connection); return their outcomes."""
    barrier = threading.Barrier(len(calls))
    out = [None] * len(calls)

    def worker(i, fn):
        try:
            barrier.wait(timeout=10)
            out[i] = ("ok", fn())
        except ApiError as exc:
            out[i] = ("error", exc.error_code)
        except Exception as exc:  # pragma: no cover - surfaced by the assertion
            out[i] = ("crash", repr(exc))
        finally:
            connections.close_all()

    threads = [threading.Thread(target=worker, args=(i, fn)) for i, fn in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    return out


def make_student(name="alice"):
    return User.objects.create_user(username=name, password="pw-" + name, role="student")


def test_simultaneous_starts_create_exactly_one_attempt(admin, clk):
    user = make_student()
    built = v2_exam(admin, clk, policies={"attempts": {"max_attempts": 3}})
    start = lambda: services.start_attempt(user=user, exam_id=built.exam.pk, acknowledged=True)  # noqa: E731
    results = run_parallel(*[start] * 6)
    assert all(kind == "ok" for kind, _ in results), results
    assert Attempt.objects.filter(user=user).count() == 1
    ids = {payload["attempt_id"] for _, payload in results}
    assert len(ids) == 1
    # exactly one start created the attempt; the others resumed it
    assert sorted(bool(p["resumed"]) for _, p in results).count(False) == 1


def test_simultaneous_starts_after_a_submission_create_one_retake(admin, clk):
    user = make_student()
    built = v2_exam(admin, clk, policies={"attempts": {"max_attempts": 3}})
    c = Console(user, built)
    c.start()
    c.submit()
    start = lambda: services.start_attempt(user=user, exam_id=built.exam.pk, acknowledged=True)  # noqa: E731
    results = run_parallel(*[start] * 5)
    assert all(kind == "ok" for kind, _ in results), results
    assert sorted(Attempt.objects.filter(user=user).values_list("number", flat=True)) == [1, 2]
    assert Attempt.objects.filter(user=user, status=AttemptStatus.IN_PROGRESS).count() == 1


def test_simultaneous_submits_give_one_receipt_and_one_grading(admin, clk):
    user = make_student()
    built = v2_exam(admin, clk)
    c = Console(user, built)
    c.start()
    key = built.keys()[0]
    c.answer(key, correct_payload(built.questions[0]))
    attempt_id = c.attempt_id
    token = c.token
    submit = lambda: services.submit_by_student(user, attempt_id, token)  # noqa: E731
    results = run_parallel(*[submit] * 6)
    assert all(kind == "ok" for kind, _ in results), results
    assert len({payload["receipt_code"] for _, payload in results}) == 1
    attempt = Attempt.objects.get(pk=attempt_id)
    assert attempt.status == AttemptStatus.SUBMITTED and attempt.graded_at is not None
    assert QuestionResult.objects.filter(attempt=attempt).count() == len(built.keys())
    assert AttemptEvent.objects.filter(attempt=attempt, kind="submitted").count() == 1


def test_write_racing_the_deadline_is_either_saved_before_or_rejected_after(admin, clk, monkeypatch):
    user = make_student()
    built = v2_exam(admin, clk)
    c = Console(user, built)
    c.start()
    key = built.keys()[0]
    deadline = Attempt.objects.get(pk=c.attempt_id).deadline_at
    # One write lands exactly on the deadline (rejected), one just before it (accepted).
    stamps = iter([deadline - timedelta(seconds=1), deadline])
    lock = threading.Lock()

    def tick():
        with lock:
            return next(stamps, deadline)

    monkeypatch.setattr(clock_module, "now", tick)
    write = lambda: services.save_response(  # noqa: E731
        user, c.attempt_id, c.token, key, data={"payload": {"selected": "b"}, "base_revision": 0, "op_id": "race-1"}
    )
    submit = lambda: services.submit_by_student(user, c.attempt_id, c.token)  # noqa: E731
    out = run_parallel(write, submit)
    attempt = Attempt.objects.get(pk=c.attempt_id)
    assert attempt.status == AttemptStatus.SUBMITTED
    assert AttemptEvent.objects.filter(attempt=attempt, kind__in=["submitted", "expired"]).count() == 1
    assert all(kind in ("ok", "error") for kind, _ in out), out
    # whatever was reported as saved is really in the stored answer; nothing is saved after the attempt ended
    saved = [r for kind, r in out if kind == "ok" and isinstance(r, dict) and "revision" in r and "receipt_code" not in r]
    row = attempt.responses.filter(question_key=key).first()
    assert (row is not None and row.payload == {"selected": "b"}) == bool(saved)


def test_takeover_racing_a_write_never_lets_the_old_session_write_afterwards(admin, clk):
    user = make_student()
    built = v2_exam(admin, clk)
    c = Console(user, built)
    c.start()
    old = c.token
    key = built.keys()[0]
    write = lambda: services.save_response(  # noqa: E731
        user, c.attempt_id, old, key, data={"payload": {"selected": "b"}, "base_revision": 0, "op_id": "t-1"}
    )
    take = lambda: services.takeover_attempt(user, c.attempt_id)  # noqa: E731
    out = run_parallel(write, take)
    assert out[1][0] == "ok"
    new = out[1][1]["session_token"]
    assert new != old
    # In either order the outcome is consistent: a write either happened first (and is kept) or failed as superseded.
    assert out[0][0] == "ok" or out[0][1] == "session_superseded"
    after = run_parallel(lambda: services.save_response(
        user, c.attempt_id, old, key, data={"payload": {"selected": "c"}, "base_revision": 1, "op_id": "t-2"}))
    assert after[0] == ("error", "session_superseded")
    assert Attempt.objects.get(pk=c.attempt_id).session_token == new
