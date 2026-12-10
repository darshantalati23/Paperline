"""
Attempt lifecycle: start / resume, autosave, navigation, submission, expiry.

Concurrency model
-----------------
* ``start_attempt`` locks the **exam row** so two simultaneous starts by the
  same student cannot both pass the "no attempt yet" check (the unique
  constraint is the final backstop).
* Every other write locks the **attempt row** (``select_for_update``). All
  writes of one attempt are therefore serialised, which makes revision checks,
  idempotency (``op_id``) and "submit exactly once" straightforward.
* Late writes are never accepted. When a write arrives after the deadline (or
  after the exam was closed) the attempt is finalised *on the spot* in its own
  committed transaction and only then is ``attempt_closed`` raised - raising
  inside the transaction would roll the submission back.

Responses are created lazily (on first visit or first write); readers fill in
defaults for every question of the paper.
"""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
from datetime import datetime
from typing import Any, Callable, TypeVar

from django.db import transaction
from django.db.models import Q

from apps.common import clock
from apps.common.errors import ApiError, conflict, not_found
from apps.common.models import audit
from apps.exams.models import Exam, ExamStatus
from apps.grading import api as grading
from apps.integrity.models import EventKind
from apps.integrity.services import record_event

from . import navigation as nav_rules
from .models import Attempt, AttemptStatus, Response, SubmitReason
from .ordering import generate_ordering
from .timing import decide_start, parse_timing, plan_attempt, windows_by_section

log = logging.getLogger(__name__)

T = TypeVar("T")

# No 0/O, 1/I/L: a receipt code is meant to be read out or typed from a screenshot.
RECEIPT_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
RECEIPT_LENGTH = 10
SESSION_HEADER = "X-Attempt-Session"


# --- Small helpers ---------------------------------------------------------------------


def new_session_token() -> str:
    return secrets.token_urlsafe(32)  # 43 characters


def _new_receipt_code() -> str:
    while True:
        code = "".join(secrets.choice(RECEIPT_ALPHABET) for _ in range(RECEIPT_LENGTH))
        if not Attempt.objects.filter(receipt_code=code).exists():
            return code


def check_session(attempt: Attempt, token: str | None) -> None:
    """Writes must carry the active session token (``X-Attempt-Session``)."""
    if not token or not secrets.compare_digest(token, attempt.session_token):
        raise conflict(
            "session_superseded",
            "This examination is open in another window. Take over here to continue.",
        )


def get_student_attempt(user, attempt_id) -> Attempt:
    """Students only ever see their own attempts: someone else's id is a 404."""
    try:
        return Attempt.objects.select_related("exam_version", "exam").get(pk=attempt_id, user=user)
    except (Attempt.DoesNotExist, ValueError, TypeError):
        raise not_found("Attempt not found.")


def _due_reason(attempt: Attempt, now: datetime) -> str | None:
    """Why an in-progress attempt must be submitted right now (None = still open)."""
    if attempt.status != AttemptStatus.IN_PROGRESS:
        return None
    if attempt.deadline_at and now >= attempt.deadline_at:
        return SubmitReason.EXPIRED
    status = Exam.objects.filter(pk=attempt.exam_id).values_list("status", flat=True).first()
    if status == ExamStatus.CLOSED:
        return SubmitReason.EXAM_CLOSED
    return None


# --- Submission ---------------------------------------------------------------------------


def submit_attempt(attempt: Attempt, reason: str, actor=None) -> Attempt:
    """Submit an attempt exactly once; safe to call repeatedly and concurrently.

    Runs under a row lock and grades inside the same transaction, so a
    submitted attempt is never left ungraded. For ``expired`` the recorded
    ``submitted_at`` is the deadline (the real end of the attempt) even if the
    sweep runs hours later; the actual finalisation time is kept in the event.
    """
    from apps.results.services import grade_attempt

    with transaction.atomic():
        locked = Attempt.objects.select_for_update(of=("self",)).select_related("exam_version").get(pk=attempt.pk)
        if locked.status == AttemptStatus.SUBMITTED:
            return locked
        now = clock.now()
        submitted_at = now
        if reason == SubmitReason.EXPIRED and locked.deadline_at and locked.deadline_at <= now:
            submitted_at = locked.deadline_at
        locked.status = AttemptStatus.SUBMITTED
        locked.submit_reason = reason
        locked.submitted_at = submitted_at
        locked.receipt_code = _new_receipt_code()
        locked.last_activity_at = now
        locked.save(update_fields=["status", "submit_reason", "submitted_at", "receipt_code", "last_activity_at"])

        kind = {
            SubmitReason.EXPIRED: EventKind.EXPIRED,
            SubmitReason.FORCED: EventKind.FORCE_SUBMITTED,
        }.get(reason, EventKind.SUBMITTED)
        payload = {"reason": str(reason), "finalised_at": now.isoformat()}
        if actor is not None and getattr(actor, "pk", None):
            payload["actor_id"] = actor.pk
        record_event(locked, kind, payload=payload, at=now)
        grade_attempt(locked)
    return locked


def ensure_finalized(attempt: Attempt) -> Attempt:
    """Lazy expiry: submit the attempt if its time is up or the exam was closed.

    Called on every read and write path, so a deadline is enforced even when
    the sweep command is not running. Returns the fresh attempt."""
    reason = _due_reason(attempt, clock.now())
    if reason is None:
        return attempt
    return submit_attempt(attempt, reason)


def finalize_overdue(exam: Exam | None = None) -> int:
    """Submit every overdue attempt (optionally for one exam). Used by the sweep command."""
    now = clock.now()
    qs = Attempt.objects.filter(status=AttemptStatus.IN_PROGRESS)
    qs = qs.filter(Q(deadline_at__lte=now) | Q(exam__status=ExamStatus.CLOSED))
    if exam is not None:
        qs = qs.filter(exam=exam)
    count = 0
    for attempt in qs.only("pk", "deadline_at"):
        reason = SubmitReason.EXPIRED if attempt.deadline_at and attempt.deadline_at <= now else SubmitReason.EXAM_CLOSED
        try:
            submit_attempt(attempt, reason)
            count += 1
        except Exception:  # keep sweeping; one bad attempt must not block the rest
            log.exception("Could not finalise attempt %s", attempt.pk)
    return count


def _locked_write(user, attempt_id, body: Callable[[Attempt, datetime], T]) -> T:
    """Run ``body`` with the attempt row locked and the attempt known to be open.

    If the attempt is (or has just become, via lazy expiry) submitted, the
    finalisation is committed and ``attempt_closed`` is raised afterwards."""
    closed: Attempt | None = None
    with transaction.atomic():
        try:
            attempt = Attempt.objects.select_for_update(of=("self",)).select_related("exam_version").get(pk=attempt_id, user=user)
        except (Attempt.DoesNotExist, ValueError, TypeError):
            raise not_found("Attempt not found.")
        now = clock.now()
        reason = _due_reason(attempt, now)
        if reason is not None:
            attempt = submit_attempt(attempt, reason)
        if attempt.status == AttemptStatus.SUBMITTED:
            closed = attempt
        else:
            return body(attempt, now)
    raise conflict(
        "attempt_closed",
        "This attempt has ended; no further changes are accepted.",
        {"attempt_id": str(closed.pk), "submit_reason": closed.submit_reason},
    )


run_locked_write = _locked_write  # used by the integrity module


# --- Start / resume / takeover ------------------------------------------------------------------


def _first_current(attempt: Attempt, snapshot: dict, now: datetime) -> tuple[str | None, int]:
    ctx = nav_rules.build_context(attempt, snapshot)
    accessible = nav_rules.accessible_keys(ctx, now)
    if not accessible:
        return None, 0
    return accessible[0], ctx.index[accessible[0]]


def start_attempt(*, user, exam_id, acknowledged: bool, takeover: bool = False) -> dict:
    """Start the student's attempt, or resume it (see module docstring for locking)."""
    if acknowledged is not True:
        raise ApiError("acknowledgement_required", "Please confirm that you have read the instructions.", 400)
    submitted_id = None
    with transaction.atomic():
        exam = Exam.objects.select_for_update(of=("self",)).select_related("published_version").filter(pk=exam_id).first()
        if exam is None or exam.status == ExamStatus.DRAFT or exam.published_version is None:
            raise not_found("Examination not found.")
        now = clock.now()
        attempt = Attempt.objects.select_for_update(of=("self",)).select_related("exam_version").filter(exam=exam, user=user).first()
        if attempt is not None:
            reason = _due_reason(attempt, now)
            if reason is not None:
                attempt = submit_attempt(attempt, reason)
            if attempt.status == AttemptStatus.SUBMITTED:
                submitted_id = attempt.pk
            else:
                return _resume(attempt, takeover, now)
        else:
            return _create(exam, user, now)
    raise conflict(
        "already_submitted",
        "You have already completed this examination.",
        {"attempt_id": str(submitted_id)},
    )


def _resume(attempt: Attempt, takeover: bool, now: datetime) -> dict:
    if not takeover:
        return {"attempt_id": str(attempt.pk), "session_token": None, "requires_takeover": True, "resumed": True}
    _rotate_session(attempt, now)
    record_event(attempt, EventKind.ATTEMPT_RESUMED, at=now)
    return {"attempt_id": str(attempt.pk), "session_token": attempt.session_token, "requires_takeover": False, "resumed": True}


def _rotate_session(attempt: Attempt, now: datetime) -> None:
    attempt.session_token = new_session_token()
    attempt.session_started_at = now
    attempt.last_activity_at = now
    attempt.save(update_fields=["session_token", "session_started_at", "last_activity_at"])
    record_event(attempt, EventKind.SESSION_TAKEOVER, at=now)


def _create(exam: Exam, user, now: datetime) -> dict:
    if exam.status == ExamStatus.CLOSED:
        raise conflict("exam_closed", "This examination has been closed.", {"start_blocked": True})
    version = exam.published_version
    snapshot = version.snapshot
    timing = parse_timing(snapshot)
    decision = decide_start(timing, now)
    if not decision.allowed:
        raise conflict(decision.code, decision.message, {"start_blocked": True})
    plan = plan_attempt(snapshot, timing, now)
    token = new_session_token()
    attempt = Attempt.objects.create(
        exam=exam,
        exam_version=version,
        user=user,
        acknowledged_at=now,
        started_at=now,
        deadline_at=plan.deadline_at,
        section_windows=plan.section_windows,
        ordering=generate_ordering(snapshot),
        nav_state={"furthest_index": 0, "finished_sections": [], "current_question": None, "open_question": None},
        session_token=token,
        session_started_at=now,
        last_activity_at=now,
    )
    record_event(attempt, EventKind.ATTEMPT_STARTED, at=now, payload={"version": version.version})
    first, index = _first_current(attempt, snapshot, now)
    if first is not None:
        ctx = nav_rules.build_context(attempt, snapshot)
        _enter_question(attempt, ctx, first, now, previous_section=None)
        attempt.nav_state["furthest_index"] = index
        attempt.save(update_fields=["nav_state"])
    return {"attempt_id": str(attempt.pk), "session_token": token, "requires_takeover": False, "resumed": False}


def takeover_attempt(user, attempt_id) -> dict:
    def body(attempt: Attempt, now: datetime) -> dict:
        _rotate_session(attempt, now)
        return {"session_token": attempt.session_token}

    return _locked_write(user, attempt_id, body)


# --- Navigation -------------------------------------------------------------------------------------


def _section_end(ctx: nav_rules.NavContext, qkey: str) -> datetime | None:
    if not ctx.sectional:
        return None
    window = ctx.windows.get(ctx.meta[qkey][0])
    return window[1] if window else None


def _close_interval(attempt: Attempt, ctx: nav_rules.NavContext, now: datetime) -> None:
    """Record ``question_exit`` for the open question, capped at its section window end
    (a student waiting between sectional windows must not accrue time)."""
    open_key = attempt.nav_state.get("open_question")
    if not open_key or open_key not in ctx.meta:
        attempt.nav_state["open_question"] = None
        return
    end = now
    limit = _section_end(ctx, open_key)
    if limit is not None and limit < end:
        end = limit
    record_event(attempt, EventKind.QUESTION_EXIT, question_key=open_key, section_id=ctx.meta[open_key][0], at=end)
    attempt.nav_state["open_question"] = None


def _enter_question(attempt: Attempt, ctx: nav_rules.NavContext, qkey: str, now: datetime, previous_section: str | None) -> None:
    section_id = ctx.meta[qkey][0]
    if section_id != previous_section:
        record_event(attempt, EventKind.SECTION_ENTER, section_id=section_id, at=now)
    record_event(attempt, EventKind.QUESTION_ENTER, question_key=qkey, section_id=section_id, at=now)
    resp, _ = Response.objects.get_or_create(attempt=attempt, question_key=qkey)
    changed = []
    if not resp.visited:
        resp.visited = True
        changed.append("visited")
    if resp.first_visited_at is None:
        resp.first_visited_at = now
        changed.append("first_visited_at")
    if changed:
        resp.save(update_fields=changed)
    nav = attempt.nav_state
    nav["current_question"] = qkey
    nav["open_question"] = qkey
    nav["furthest_index"] = max(int(nav.get("furthest_index", 0)), ctx.index[qkey])


def navigate(user, attempt_id, session_token, question_key: str, op_id: str) -> dict:
    def body(attempt: Attempt, now: datetime) -> dict:
        check_session(attempt, session_token)
        snapshot = attempt.exam_version.snapshot
        ctx = nav_rules.build_context(attempt, snapshot)
        if question_key not in ctx.index:
            raise ApiError("validation_error", "Unknown question.", 400)
        if op_id and attempt.nav_state.get("last_nav_op") == op_id:
            return nav_rules.nav_view(ctx, now)  # retried request
        nav_rules.check_navigate(ctx, question_key, now)
        previous = attempt.nav_state.get("open_question")
        if previous != question_key:
            previous_section = ctx.meta[previous][0] if previous in ctx.meta else None
            _close_interval(attempt, ctx, now)
            _enter_question(attempt, ctx, question_key, now, previous_section)
        attempt.nav_state["current_question"] = question_key
        attempt.nav_state["last_nav_op"] = op_id
        attempt.last_activity_at = now
        attempt.save(update_fields=["nav_state", "last_activity_at"])
        return nav_rules.nav_view(nav_rules.build_context(attempt, snapshot), now)

    return _locked_write(user, attempt_id, body)


def finish_section(user, attempt_id, session_token, section_id: str) -> dict:
    """Lock a section early (sequential navigation or sectional timing)."""

    def body(attempt: Attempt, now: datetime) -> dict:
        check_session(attempt, session_token)
        snapshot = attempt.exam_version.snapshot
        ctx = nav_rules.build_context(attempt, snapshot)
        outcome = nav_rules.check_finish_section(ctx, section_id, now)
        if outcome == "ok":
            open_key = attempt.nav_state.get("open_question")
            if open_key in ctx.meta and ctx.meta[open_key][0] == section_id:
                _close_interval(attempt, ctx, now)
            attempt.nav_state.setdefault("finished_sections", []).append(section_id)
            record_event(attempt, EventKind.SECTION_FINISHED, section_id=section_id, at=now)
            ctx = nav_rules.build_context(attempt, snapshot)
            accessible = nav_rules.accessible_keys(ctx, now)
            if accessible:
                _enter_question(attempt, ctx, accessible[0], now, previous_section=section_id)
            else:  # sectional: wait for the next window
                attempt.nav_state["current_question"] = None
            attempt.last_activity_at = now
            attempt.save(update_fields=["nav_state", "last_activity_at"])
            ctx = nav_rules.build_context(attempt, snapshot)
        view = nav_rules.nav_view(ctx, now)
        view["section_states"] = nav_rules.section_states(ctx, now)
        return view

    return _locked_write(user, attempt_id, body)


# --- Responses ----------------------------------------------------------------------------------------


def response_state(resp: Response, saved_at: datetime | None = None) -> dict:
    return {
        "revision": resp.revision,
        "payload": resp.payload,
        "marked_for_review": resp.marked_for_review,
        "locked": resp.locked,
        "saved_at": (saved_at or resp.updated_at).isoformat(),
    }


def save_response(
    user,
    attempt_id,
    session_token,
    question_key: str,
    *,
    data: dict[str, Any],
) -> dict:
    """``PUT responses/{qkey}``. ``data`` holds the validated request body: ``base_revision``,
    ``op_id``, ``commit`` and optionally ``payload`` / ``marked_for_review`` (absent = unchanged)."""

    def body(attempt: Attempt, now: datetime) -> dict:
        check_session(attempt, session_token)
        snapshot = attempt.exam_version.snapshot
        question = snapshot["questions"].get(question_key)
        ctx = nav_rules.build_context(attempt, snapshot)
        if question is None or question_key not in ctx.index:
            raise not_found("Question not found in this attempt.")
        resp, _ = Response.objects.select_for_update(of=("self",)).get_or_create(attempt=attempt, question_key=question_key)

        op_id = data["op_id"]
        if resp.last_op_id == op_id:
            return response_state(resp)  # a retried request: answer with the stored state
        if data["base_revision"] != resp.revision:
            raise conflict(
                "stale_revision",
                "This answer was changed elsewhere. Reload to see the latest version.",
                {"revision": resp.revision, "payload": resp.payload, "marked_for_review": resp.marked_for_review, "locked": resp.locked},
            )
        nav_rules.check_write(ctx, question_key, resp.locked, now)

        section_id = ctx.meta[question_key][0]
        changed = False
        events: list[tuple[str, dict]] = []
        if "payload" in data:
            try:
                new_payload = grading.normalize_response(question["type"], question["definition"], data["payload"])
            except grading.ResponseInvalid as exc:
                raise ApiError("invalid_response", exc.message, 400, {"path": exc.path})
            if new_payload != resp.payload:
                kind = EventKind.RESPONSE_CLEARED if new_payload is None else EventKind.RESPONSE_CHANGED
                resp.payload = new_payload
                changed = True
                events.append((kind, {}))
        if "marked_for_review" in data and data["marked_for_review"] != resp.marked_for_review:
            resp.marked_for_review = data["marked_for_review"]
            changed = True
            events.append((EventKind.REVIEW_CHANGED, {"marked": resp.marked_for_review}))
        # Committing a blank answer would lock the student out of the question for
        # nothing, so only an actual answer is locked.
        if (
            data.get("commit")
            and snapshot["policies"]["navigation"]["lock_on_commit"]
            and resp.payload is not None
            and not resp.locked
        ):
            resp.locked = True
            changed = True
            events.append((EventKind.ANSWER_LOCKED, {}))
        if changed:
            resp.revision += 1
        resp.visited = True
        if resp.first_visited_at is None:
            resp.first_visited_at = now
        resp.last_op_id = op_id
        resp.save()
        for kind, extra in events:
            record_event(attempt, kind, question_key=question_key, section_id=section_id, at=now, payload={"revision": resp.revision, **extra})
        attempt.last_activity_at = now
        attempt.save(update_fields=["last_activity_at"])
        return response_state(resp, now)

    return _locked_write(user, attempt_id, body)


# --- Student submission and receipt ----------------------------------------------------------------------


def final_responses_digest(attempt: Attempt) -> str:
    """SHA-256 over the final answers (canonical JSON, every question of the paper).

    Lets a student prove later which answers were recorded; it covers payloads
    and review flags but not timing."""
    rows = {r.question_key: r for r in attempt.responses.all()}
    items = []
    for key in sorted(attempt.exam_version.snapshot["questions"]):
        r = rows.get(key)
        items.append([key, r.payload if r else None, bool(r.marked_for_review) if r else False])
    canonical = json.dumps(items, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def receipt_for(attempt: Attempt) -> dict:
    rows = list(attempt.responses.all())
    return {
        "attempt_id": str(attempt.pk),
        "exam_title": attempt.exam_version.snapshot["exam"]["title"],
        "submitted_at": attempt.submitted_at.isoformat() if attempt.submitted_at else None,
        "reason": attempt.submit_reason,
        "receipt_code": attempt.receipt_code,
        "answered": sum(1 for r in rows if r.payload is not None),
        "marked_for_review": sum(1 for r in rows if r.marked_for_review),
        "total_questions": attempt.exam_version.snapshot["totals"]["question_count"],
        "responses_digest": final_responses_digest(attempt),
        "digest_algorithm": "sha256",
    }


def submit_by_student(user, attempt_id, session_token) -> dict:
    """``POST submit``: idempotent. A repeat (or a submit that races the deadline)
    returns the receipt of the already-submitted attempt."""
    with transaction.atomic():
        try:
            attempt = Attempt.objects.select_for_update(of=("self",)).select_related("exam_version").get(pk=attempt_id, user=user)
        except (Attempt.DoesNotExist, ValueError, TypeError):
            raise not_found("Attempt not found.")
        reason = _due_reason(attempt, clock.now())
        if reason is not None:
            attempt = submit_attempt(attempt, reason)
        elif attempt.status == AttemptStatus.IN_PROGRESS:
            check_session(attempt, session_token)
            attempt = submit_attempt(attempt, SubmitReason.MANUAL)
        return receipt_for(attempt)


def get_receipt(user, attempt_id) -> dict:
    attempt = ensure_finalized(get_student_attempt(user, attempt_id))
    if attempt.status != AttemptStatus.SUBMITTED:
        raise conflict("not_submitted", "This attempt has not been submitted yet.")
    return receipt_for(attempt)


# --- Administrator operations -------------------------------------------------------------------------------


def force_submit(attempt_id, actor) -> Attempt:
    with transaction.atomic():
        try:
            attempt = Attempt.objects.select_for_update(of=("self",)).get(pk=attempt_id)
        except (Attempt.DoesNotExist, ValueError, TypeError):
            raise not_found("Attempt not found.")
        if attempt.status == AttemptStatus.SUBMITTED:
            raise conflict("already_submitted", "This attempt was already submitted.", {"attempt_id": str(attempt.pk)})
        attempt = submit_attempt(attempt, SubmitReason.FORCED, actor=actor)
        audit(actor, "attempt.force_submit", "attempt", attempt.pk, exam_id=str(attempt.exam_id), user_id=attempt.user_id)
    return attempt


def close_exam(exam_id, actor) -> dict:
    """Close an examination: no new starts, no further writes; every open attempt is submitted."""
    with transaction.atomic():
        exam = Exam.objects.select_for_update(of=("self",)).filter(pk=exam_id).first()
        if exam is None:
            raise not_found("Examination not found.")
        if exam.status == ExamStatus.DRAFT:
            raise conflict("not_published", "Only a published examination can be closed.")
        now = clock.now()
        newly_closed = exam.status != ExamStatus.CLOSED
        if newly_closed:
            exam.status = ExamStatus.CLOSED
            exam.closed_at = now
            exam.save(update_fields=["status", "closed_at", "updated_at"])
        finalised = 0
        open_attempts = Attempt.objects.select_for_update(of=("self",)).filter(exam=exam, status=AttemptStatus.IN_PROGRESS)
        for attempt in list(open_attempts):
            overdue = attempt.deadline_at is not None and attempt.deadline_at <= now
            submit_attempt(attempt, SubmitReason.EXPIRED if overdue else SubmitReason.EXAM_CLOSED, actor=actor)
            finalised += 1
        if newly_closed or finalised:
            audit(actor, "exam.close", "exam", exam.pk, finalised_attempts=finalised, already_closed=not newly_closed)
    return {"status": exam.status, "closed_at": exam.closed_at.isoformat() if exam.closed_at else None, "finalised_attempts": finalised}
