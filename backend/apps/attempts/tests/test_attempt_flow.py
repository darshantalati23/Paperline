"""Start/resume, autosave, concurrency, expiry and submission."""

import re
from datetime import timedelta

import pytest
from django.core.management import call_command

from apps.attempts.models import Attempt, Response
from apps.integrity.models import AttemptEvent
from apps.results.models import QuestionResult

from .fixtures import Console, correct_payload, make_exam

pytestmark = pytest.mark.django_db


def code(r):
    return r.data["error"]["code"]


def exam(admin, clk, **kw):
    kw.setdefault("mode", "individual")
    kw.setdefault("latest_start", clk.now() + timedelta(hours=2))
    return make_exam(admin, **kw)


def test_acknowledgement_is_required(admin, alice, clk):
    built = exam(admin, clk)
    c = Console(alice, built)
    r = c.client.post(f"/api/student/exams/{built.exam.id}/start", {}, format="json")
    assert r.status_code == 400 and code(r) == "acknowledgement_required"
    r = c.client.post(f"/api/student/exams/{built.exam.id}/start", {"acknowledged": False}, format="json")
    assert code(r) == "acknowledgement_required"
    assert not Attempt.objects.exists()


def test_refresh_recovery_returns_same_paper_responses_and_deadline(admin, alice, clk):
    built = exam(admin, clk, n=5, policies={"shuffle": {"questions": True, "options": True}})
    c = Console(alice, built)
    c.start()
    keys = built.keys()
    first = c.state().data
    c.answer(first["paper"]["sequence"][0], {"selected": "c"})
    c.answer(first["paper"]["sequence"][1], {"selected": "a"}, marked_for_review=True)

    # "Refresh": a new tab starts again and must take over the same attempt.
    again = c.client.post(f"/api/student/exams/{built.exam.id}/start", {"acknowledged": True}, format="json")
    assert again.data["attempt_id"] == c.attempt_id
    assert again.data["session_token"] is None and again.data["requires_takeover"] is True
    resumed = c.client.post(f"/api/student/exams/{built.exam.id}/start", {"acknowledged": True, "takeover": True}, format="json")
    assert resumed.data["session_token"] and resumed.data["session_token"] != c.token
    c.token = resumed.data["session_token"]

    second = c.state().data
    assert second["paper"]["sequence"] == first["paper"]["sequence"]
    assert second["paper"]["questions"] == first["paper"]["questions"]  # same option order and labels
    assert second["attempt"]["deadline_at"] == first["attempt"]["deadline_at"]
    assert second["responses"][first["paper"]["sequence"][0]]["payload"] == {"selected": "c"}
    assert second["responses"][first["paper"]["sequence"][1]]["marked_for_review"] is True
    assert Attempt.objects.count() == 1 and sorted(second["paper"]["sequence"]) == sorted(keys)


def test_session_takeover_invalidates_the_old_token(admin, alice, clk):
    built = exam(admin, clk)
    c = Console(alice, built)
    c.start()
    old = c.token
    qkey = built.keys()[0]
    assert c.state().data["session"]["is_current"] is True
    assert c.answer(qkey, {"selected": "a"}).status_code == 200

    new = c.client.post(c.url("/takeover"), {}, format="json").data["session_token"]
    assert new != old
    assert c.state(old).data["session"]["is_current"] is False  # reads still work
    stale = c.answer(qkey, {"selected": "b"}, base_revision=1, token=old)
    assert stale.status_code == 409 and code(stale) == "session_superseded"
    assert c.navigate(qkey, token=old).status_code == 409
    assert c.submit(token=old).status_code == 409
    assert c.answer(qkey, {"selected": "b"}, base_revision=1, token=new).status_code == 200
    assert c.answer(qkey, {"selected": "c"}, base_revision=2, token=None).status_code == 409  # no header at all
    assert AttemptEvent.objects.filter(attempt_id=c.attempt_id, kind="session_takeover").count() == 1


def test_autosave_revisions_and_idempotent_retries(admin, alice, clk):
    built = exam(admin, clk)
    c = Console(alice, built)
    c.start()
    q = built.keys()[0]

    r1 = c.answer(q, {"selected": "a"}, base_revision=0, op_id="op-1")
    assert r1.status_code == 200 and r1.data["revision"] == 1 and r1.data["payload"] == {"selected": "a"}

    # The same op_id again (a lost response was retried): 200 with the stored state, no new revision.
    retry = c.answer(q, {"selected": "a"}, base_revision=0, op_id="op-1")
    assert retry.status_code == 200 and retry.data["revision"] == 1

    # A different operation based on an outdated revision is a conflict that carries the current state.
    stale = c.answer(q, {"selected": "b"}, base_revision=0, op_id="op-2")
    assert stale.status_code == 409 and code(stale) == "stale_revision"
    assert stale.data["error"]["details"]["revision"] == 1
    assert stale.data["error"]["details"]["payload"] == {"selected": "a"}

    ok = c.answer(q, {"selected": "b"}, base_revision=1, op_id="op-3")
    assert ok.status_code == 200 and ok.data["revision"] == 2
    assert Response.objects.get(attempt_id=c.attempt_id, question_key=q).payload == {"selected": "b"}
    # Missing mandatory fields are rejected by the serializer.
    bad = c.client.put(c.url(f"/responses/{q}"), {"payload": None}, format="json", **c.headers())
    assert bad.status_code == 400


def test_invalid_payloads_are_rejected_and_clearing_works(admin, alice, clk):
    built = exam(admin, clk)
    c = Console(alice, built)
    c.start()
    q = built.keys()[0]
    bad = c.answer(q, {"selected": "zzz"})
    assert bad.status_code == 400 and code(bad) == "invalid_response"
    assert c.answer(q, {"selected": ["a", "b"]}).status_code == 400  # MCQ takes one id
    assert c.answer(str(__import__("uuid").uuid4()), {"selected": "a"}).status_code == 404
    c.answer(q, {"selected": "a"}, base_revision=0, op_id="a")
    cleared = c.answer(q, None, base_revision=1, op_id="b")
    assert cleared.status_code == 200 and cleared.data["payload"] is None
    kinds = list(AttemptEvent.objects.filter(attempt_id=c.attempt_id, question_key=q).values_list("kind", flat=True))
    assert "response_changed" in kinds and "response_cleared" in kinds


def test_marked_for_review_is_independent_of_the_answer(admin, alice, clk):
    built = exam(admin, clk)
    c = Console(alice, built)
    c.start()
    q = built.keys()[0]
    r = c.client.put(c.url(f"/responses/{q}"), {"marked_for_review": True, "base_revision": 0, "op_id": "m1"}, format="json", **c.headers())
    assert r.status_code == 200 and r.data["marked_for_review"] is True and r.data["payload"] is None
    r = c.answer(q, {"selected": "d"}, base_revision=1, op_id="m2")  # answering keeps the flag (not sent)
    assert r.data["marked_for_review"] is True and r.data["payload"] == {"selected": "d"}
    r = c.client.put(c.url(f"/responses/{q}"), {"marked_for_review": False, "base_revision": 2, "op_id": "m3"}, format="json", **c.headers())
    assert r.data["marked_for_review"] is False and r.data["payload"] == {"selected": "d"}
    assert AttemptEvent.objects.filter(attempt_id=c.attempt_id, kind="review_changed").count() == 2


def test_lock_on_commit_locks_the_answer(admin, alice, clk):
    built = exam(admin, clk, policies={"navigation": {"mode": "free", "lock_on_commit": True}})
    c = Console(alice, built)
    c.start()
    q0, q1 = built.keys()[:2]
    # Committing a blank answer must not lock the question.
    blank = c.answer(q0, None, base_revision=0, op_id="b1", commit=True)
    assert blank.data["locked"] is False
    saved = c.answer(q0, {"selected": "a"}, base_revision=0, op_id="c1", commit=True)
    assert saved.status_code == 200 and saved.data["locked"] is True
    locked = c.answer(q0, {"selected": "b"}, base_revision=saved.data["revision"], op_id="c2")
    assert locked.status_code == 403 and code(locked) == "question_locked"
    # A retried commit still answers 200 rather than "locked".
    assert c.answer(q0, {"selected": "a"}, base_revision=0, op_id="c1", commit=True).status_code == 200
    # Other questions are unaffected; saving without commit does not lock.
    assert c.answer(q1, {"selected": "a"}, base_revision=0, op_id="d1").data["locked"] is False
    assert c.state().data["responses"][q0]["locked"] is True
    assert AttemptEvent.objects.filter(attempt_id=c.attempt_id, kind="answer_locked").count() == 1


def test_late_write_is_rejected_and_attempt_finalised(admin, alice, clk):
    built = exam(admin, clk, duration=600)
    c = Console(alice, built)
    c.start()
    q = built.keys()[0]
    assert c.answer(q, {"selected": "b"}, base_revision=0, op_id="ok").status_code == 200
    deadline = Attempt.objects.get(pk=c.attempt_id).deadline_at

    clk.set(deadline - timedelta(seconds=1))
    assert c.answer(q, {"selected": "c"}, base_revision=1, op_id="last").status_code == 200

    clk.set(deadline)  # the deadline instant itself is already too late
    late = c.answer(q, {"selected": "a"}, base_revision=2, op_id="late")
    assert late.status_code == 409 and code(late) == "attempt_closed"

    attempt = Attempt.objects.get(pk=c.attempt_id)
    assert attempt.status == "submitted" and attempt.submit_reason == "expired"
    assert attempt.submitted_at == deadline
    assert Response.objects.get(attempt=attempt, question_key=q).payload == {"selected": "c"}  # late write not applied
    assert attempt.graded_at is not None and QuestionResult.objects.filter(attempt=attempt).count() == 3
    assert AttemptEvent.objects.filter(attempt=attempt, kind="expired").count() == 1
    assert c.navigate(q).status_code == 409


def test_reads_finalise_lazily_and_the_sweep_command_covers_walk_aways(admin, alice, bob, clk):
    built = exam(admin, clk, duration=600)
    a, b = Console(alice, built), Console(bob, built)
    a.start()
    b.start()
    clk.advance(601)
    assert a.state().data["attempt"]["status"] == "submitted"  # lazy expiry on read
    assert a.state().data["attempt"]["submit_reason"] == "expired"
    assert Attempt.objects.get(pk=b.attempt_id).status == "in_progress"  # nobody looked yet
    call_command("expire_attempts")
    assert Attempt.objects.get(pk=b.attempt_id).status == "submitted"
    assert not Attempt.objects.filter(status="in_progress").exists()


def test_submission_is_idempotent_and_returns_a_receipt(admin, alice, clk):
    built = exam(admin, clk)
    c = Console(alice, built)
    c.start()
    q0, q1, _ = built.keys()
    c.answer(q0, {"selected": "b"}, base_revision=0, op_id="1")
    c.client.put(c.url(f"/responses/{q1}"), {"marked_for_review": True, "base_revision": 0, "op_id": "2"}, format="json", **c.headers())

    first = c.submit()
    second = c.submit()
    assert first.status_code == second.status_code == 200
    assert first.data == second.data
    receipt = first.data
    assert re.fullmatch(r"[A-HJ-KM-NP-Z2-9]{10}", receipt["receipt_code"])
    assert receipt["answered"] == 1 and receipt["marked_for_review"] == 1 and receipt["total_questions"] == 3
    assert receipt["reason"] == "manual" and receipt["exam_title"] == "Mock exam"
    assert re.fullmatch(r"[0-9a-f]{64}", receipt["responses_digest"])
    assert c.client.get(c.url("/receipt")).data == receipt

    attempt = Attempt.objects.get(pk=c.attempt_id)
    assert AttemptEvent.objects.filter(attempt=attempt, kind="submitted").count() == 1
    assert QuestionResult.objects.filter(attempt=attempt).count() == 3
    # A late retry from an old session or after takeover still returns the receipt (idempotent).
    assert c.submit(token="whatever").data["receipt_code"] == receipt["receipt_code"]
    # Writes and a new start are refused afterwards.
    assert code(c.answer(q0, {"selected": "a"}, base_revision=1)) == "attempt_closed"
    again = c.client.post(f"/api/student/exams/{built.exam.id}/start", {"acknowledged": True}, format="json")
    assert again.status_code == 409 and code(again) == "already_submitted"


def test_receipt_digest_changes_with_the_answers(admin, alice, bob, clk):
    built = exam(admin, clk)
    digests = []
    for user, option in ((alice, "a"), (bob, "b")):
        c = Console(user, built)
        c.start()
        c.answer(built.keys()[0], {"selected": option})
        digests.append(c.submit().data["responses_digest"])
    assert digests[0] != digests[1]


def test_receipt_is_not_available_before_submission(admin, alice, clk):
    built = exam(admin, clk)
    c = Console(alice, built)
    c.start()
    r = c.client.get(c.url("/receipt"))
    assert r.status_code == 409 and code(r) == "not_submitted"


def test_only_one_attempt_per_student(admin, alice, clk):
    built = exam(admin, clk)
    Console(alice, built).start()
    Console(alice, built).start(takeover=True)
    assert Attempt.objects.filter(user=alice, exam=built.exam).count() == 1


def test_grading_uses_option_ids_not_displayed_letters(admin, alice, clk):
    built = exam(admin, clk, n=6, policies={"shuffle": {"options": True, "questions": True}})
    c = Console(alice, built)
    c.start()
    paper = c.state().data["paper"]
    for q in built.questions:  # the correct option has id "b" whatever letter it was shown with
        shown = paper["questions"][str(q.id)]["definition"]["options"]
        assert {o["label"] for o in shown} == {"A", "B", "C", "D"}
        assert c.answer(str(q.id), {"selected": "b"}).status_code == 200
    c.submit()
    attempt = Attempt.objects.get(pk=c.attempt_id)
    assert str(attempt.total_score_exact) == "24"  # 6 x +4, regardless of the displayed order
    assert set(QuestionResult.objects.filter(attempt=attempt).values_list("classification", flat=True)) == {"correct"}


def test_events_record_the_attempt_timeline(admin, alice, clk):
    built = exam(admin, clk)
    c = Console(alice, built)
    c.start()
    kinds = list(AttemptEvent.objects.filter(attempt_id=c.attempt_id).values_list("kind", flat=True))
    assert kinds[:3] == ["attempt_started", "section_enter", "question_enter"]
    c.answer(built.keys()[0], correct_payload(built.questions[0]))
    c.submit()
    kinds = list(AttemptEvent.objects.filter(attempt_id=c.attempt_id).values_list("kind", flat=True))
    assert "response_changed" in kinds and kinds[-1] == "submitted"
