"""Deterministic fixtures for the analytics tests: real attempts, then a scripted event log."""

from __future__ import annotations

from datetime import timedelta

from apps.accounts.models import User
from apps.attempts.models import Attempt, Response
from apps.attempts.tests.fixtures import Console, api, make_exam, make_mcq
from apps.integrity.models import AttemptEvent
from apps.results.services import set_release


def student(name: str) -> User:
    return User.objects.create_user(username=name, password="pw-" + name, role="student", display_name=name.title())


def individual(admin, clk, **kw):
    kw.setdefault("latest_start", clk.now() + timedelta(hours=2))
    return make_exam(admin, mode="individual", **kw)


def release(admin, built, *flags):
    """Close the exam (so answer-revealing flags are allowed) and release the given flags."""
    api(admin).post(f"/api/admin/exams/{built.exam.id}/close", {}, format="json")
    set_release(built.exam.id, admin, flags={f: True for f in flags})


def take(user, built, answers: dict, *, seconds: int = 600, marked: tuple = ()):
    """Start, answer {index: option or None}, wait ``seconds`` and submit. Returns the console."""
    c = Console(user, built)
    assert c.start().status_code == 200
    keys = [str(q.id) for q in built.questions]
    for index, option in answers.items():
        if option is not None:
            extra = {"marked_for_review": True} if index in marked else {}
            assert c.answer(keys[index], {"selected": option}, **extra).status_code == 200
    return c, keys, seconds


def finish(c, seconds: int, clk):
    clk.advance(seconds)
    assert c.submit().status_code == 200
    return Attempt.objects.get(pk=c.attempt_id)


def script(attempt: Attempt, rows: list[tuple]) -> None:
    """Replace the attempt's telemetry with an exact log: ``(kind, question_key, offset_seconds, payload)``."""
    AttemptEvent.objects.filter(attempt=attempt).delete()
    AttemptEvent.objects.bulk_create(
        AttemptEvent(attempt=attempt, kind=k, question_key=q, payload=p or {}, server_ts=attempt.started_at + timedelta(seconds=off))
        for k, q, off, p in rows
    )


def heartbeats(start=15, stop=600, step=15, skip=()):
    return [("heartbeat", "", s, {"visible": True, "focused": True}) for s in range(start, stop, step) if s not in skip]


def mcq_with(topics, est=None):
    def factory():
        return make_mcq(topics=topics, estimated_time_seconds=est)

    return factory


def exam_with_questions(admin, clk, specs, **kw):
    """``specs`` = [(topics, estimated_time_seconds), ...] in one section."""
    it = iter(specs)

    def factory():
        topics, est = next(it)
        return make_mcq(topics=topics, estimated_time_seconds=est)

    return individual(admin, clk, n=len(specs), question_factory=factory, **kw)


def mark_visited(attempt: Attempt, key: str) -> None:
    Response.objects.update_or_create(attempt=attempt, question_key=key, defaults={"visited": True})
