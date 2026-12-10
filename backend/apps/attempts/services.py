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
from datetime import datetime, timedelta
from typing import Any, Callable, TypeVar

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils.dateparse import parse_datetime

from apps.common import clock
from apps.common.errors import ApiError, conflict, forbidden, not_found
from apps.common.models import audit
from apps.exams.models import Accommodation, Exam, ExamStatus
from apps.grading import api as grading
from apps.integrity.models import EventKind
from apps.integrity.services import record_event

from . import delivery
from . import navigation as nav_rules
from .models import Attempt, AttemptStatus, Response, SubmitReason
from .ordering import generate_ordering
from .timing import carry_forward, decide_start, parse_timing, plan_attempt, windows_by_section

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
    # A paused attempt's clock is frozen at the instant of the pause.
    clock_now = attempt.paused_at or now
    if attempt.deadline_at and clock_now >= attempt.deadline_at:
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
        fields = ["status", "submit_reason", "submitted_at", "receipt_code", "last_activity_at"]
        if locked.paused_at:  # submitted while paused: the pause ends with the attempt
            locked.paused_total_seconds += max(0, int((now - locked.paused_at).total_seconds()))
            locked.paused_at = None
            fields += ["paused_at", "paused_total_seconds"]
        if _prune_unchosen_sections(locked):
            fields.append("ordering")
        locked.save(update_fields=fields)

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


def _prune_unchosen_sections(attempt: Attempt) -> bool:
    """Section choice never made: the choice sections are not part of the delivered set."""
    choice = delivery.choice_policy(attempt.exam_version.snapshot)
    if not choice or (attempt.nav_state or {}).get(delivery.SELECTION_KEY):
        return False
    pruned = delivery.prune_unselected(attempt.ordering, set(), set(choice["section_ids"]))
    return bool(pruned)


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
    qs = qs.filter(Q(deadline_at__lte=now, paused_at__isnull=True) | Q(exam__status=ExamStatus.CLOSED))
    if exam is not None:
        qs = qs.filter(exam=exam)
    count = 0
    for attempt in qs.only("pk", "deadline_at", "paused_at"):
        overdue = attempt.paused_at is None and attempt.deadline_at and attempt.deadline_at <= now
        reason = SubmitReason.EXPIRED if overdue else SubmitReason.EXAM_CLOSED
        try:
            submit_attempt(attempt, reason)
            count += 1
        except Exception:  # keep sweeping; one bad attempt must not block the rest
            log.exception("Could not finalise attempt %s", attempt.pk)
    return count


class CommitThenRaise(Exception):
    """Raised by a write body that has already recorded what must survive (e.g. an
    event): the transaction commits and ``error`` is raised afterwards."""

    def __init__(self, error: ApiError):
        self.error = error


def _locked_write(user, attempt_id, body: Callable[[Attempt, datetime], T], *, allow_paused: bool = False) -> T:
    """Run ``body`` with the attempt row locked and the attempt known to be open.

    If the attempt is (or has just become, via lazy expiry) submitted, the
    finalisation is committed and ``attempt_closed`` is raised afterwards.
    A paused attempt refuses writes with ``attempt_paused`` unless ``allow_paused``."""
    closed: Attempt | None = None
    deferred: ApiError | None = None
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
            if attempt.paused_at and not allow_paused:
                raise conflict(
                    "attempt_paused",
                    "This attempt is paused by an administrator. Wait for it to be resumed.",
                    {"paused_at": attempt.paused_at.isoformat()},
                )
            try:
                return body(attempt, now)
            except CommitThenRaise as exc:
                deferred = exc.error
    if deferred is not None:
        raise deferred
    raise conflict(
        "attempt_closed",
        "This attempt has ended; no further changes are accepted.",
        {"attempt_id": str(closed.pk), "submit_reason": closed.submit_reason},
    )


def run_locked_write(user, attempt_id, body, *, allow_paused: bool = True):
    """Used by the integrity module (telemetry, heartbeats): these keep working while paused."""
    return _locked_write(user, attempt_id, body, allow_paused=allow_paused)


# --- Start / resume / takeover ------------------------------------------------------------------


def _first_current(attempt: Attempt, snapshot: dict, now: datetime) -> tuple[str | None, int]:
    ctx = nav_rules.build_context(attempt, snapshot)
    accessible = nav_rules.accessible_keys(ctx, now)
    if not accessible:
        return None, 0
    return accessible[0], ctx.index[accessible[0]]


def attempts_policy(snapshot: dict) -> dict:
    return {"max_attempts": 1, "ranking": "first", "cooldown_minutes": 0, **((snapshot.get("policies") or {}).get("attempts") or {})}


def is_practice(snapshot: dict) -> bool:
    """Unlimited attempts on an untimed examination: retakes stay open after answers are released."""
    return attempts_policy(snapshot)["max_attempts"] is None and snapshot["timing"]["mode"] == "untimed"


def answers_revealed(exam: Exam) -> bool:
    """Has any answer-revealing release (solutions / answer keys) happened for this exam?"""
    if exam.solutions_released_at is not None:
        return True
    try:
        policy = exam.release_policy  # results.ReleasePolicy (one per exam)
    except Exception:
        return False
    released = getattr(policy, "released", None) or {}
    return bool(released.get("answers") or released.get("solutions"))


def start_attempt(*, user, exam_id, acknowledged: bool, takeover: bool = False) -> dict:
    """Start the student's attempt, resume the running one, or start a retake.

    Order of decisions (all under the exam row lock, so simultaneous starts by
    the same student create exactly one attempt):

    1. a running attempt is finalised if overdue, else resumed;
    2. no attempt yet: start attempt number 1 (``decide_start`` timing rules);
    3. all attempts submitted: ``max_attempts`` (``already_submitted`` when the
       limit is 1, else ``attempt_limit_reached``), exam closed, answers
       revealed (retake refused unless practice), ``cooldown_minutes``, then
       the same timing rules as a first attempt.
    """
    if acknowledged is not True:
        raise ApiError("acknowledgement_required", "Please confirm that you have read the instructions.", 400)
    submitted_id = None
    try:
        with transaction.atomic():
            exam = Exam.objects.select_for_update(of=("self",)).select_related("published_version").filter(pk=exam_id).first()
            if exam is None or exam.status == ExamStatus.DRAFT or exam.published_version is None:
                raise not_found("Examination not found.")
            now = clock.now()
            existing = list(
                Attempt.objects.select_for_update(of=("self",)).select_related("exam_version").filter(exam=exam, user=user).order_by("-number")
            )
            latest = existing[0] if existing else None
            if latest is not None and latest.status == AttemptStatus.IN_PROGRESS:
                reason = _due_reason(latest, now)
                if reason is not None:
                    latest = submit_attempt(latest, reason)
                if latest.status == AttemptStatus.IN_PROGRESS:
                    return _resume(latest, takeover, now)
            if latest is None:
                return _create(exam, user, now, number=1)
            allowed = attempts_policy(exam.published_version.snapshot)
            if allowed["max_attempts"] is not None and latest.number >= allowed["max_attempts"]:
                submitted_id = latest.pk
                if allowed["max_attempts"] == 1:
                    raise conflict(
                        "already_submitted",
                        "You have already completed this examination.",
                        {"attempt_id": str(submitted_id), "attempts_used": latest.number, "max_attempts": 1},
                    )
                raise conflict(
                    "attempt_limit_reached",
                    f"You have used all {allowed['max_attempts']} attempts of this examination.",
                    {"attempt_id": str(submitted_id), "attempts_used": latest.number, "max_attempts": allowed["max_attempts"]},
                )
            return _create(exam, user, now, number=latest.number + 1, previous=latest)
    except IntegrityError:
        # Backstop of the partial unique index (should be unreachable under the exam lock).
        raise conflict("attempt_in_progress", "An attempt is already in progress. Reload to resume it.", {"start_blocked": False})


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


def retake_block(exam: Exam, snapshot: dict, latest: Attempt, now: datetime) -> tuple[str, str, dict] | None:
    """Why a student with ``latest`` (submitted) cannot start another attempt now, as
    ``(code, message, details)``, or None. Shared by ``start_attempt`` and the catalogue."""
    policy = attempts_policy(snapshot)
    if policy["max_attempts"] is not None and latest.number >= policy["max_attempts"]:
        if policy["max_attempts"] == 1:
            return "already_submitted", "You have already completed this examination.", {}
        return "attempt_limit_reached", f"You have used all {policy['max_attempts']} attempts of this examination.", {}
    return _retake_timing_block(exam, snapshot, latest, now)


def _retake_timing_block(exam: Exam, snapshot: dict, latest: Attempt, now: datetime):
    if exam.status == ExamStatus.CLOSED:
        return "exam_closed", "This examination has been closed.", {}
    if answers_revealed(exam) and not is_practice(snapshot):
        return (
            "retake_closed_after_release",
            "Answers have been released for this examination, so new attempts are no longer possible.",
            {},
        )
    cooldown = attempts_policy(snapshot)["cooldown_minutes"]
    if cooldown and latest.submitted_at:
        available = latest.submitted_at + timedelta(minutes=cooldown)
        if now < available:
            return (
                "cooldown_active",
                "You can start your next attempt after the waiting period.",
                {"available_at": available.isoformat(), "seconds_remaining": int((available - now).total_seconds() + 0.999)},
            )
    return None


def _accommodation_seconds(exam: Exam, user) -> int:
    row = Accommodation.objects.filter(exam=exam, user=user).first()
    return row.extra_seconds if row else 0


def _create(exam: Exam, user, now: datetime, number: int, previous: Attempt | None = None) -> dict:
    version = exam.published_version
    snapshot = version.snapshot
    if previous is not None:
        block = _retake_timing_block(exam, snapshot, previous, now)
        if block:
            code, message, details = block
            raise conflict(code, message, {"start_blocked": True, **details})
    elif exam.status == ExamStatus.CLOSED:
        raise conflict("exam_closed", "This examination has been closed.", {"start_blocked": True})
    timing = parse_timing(snapshot)
    decision = decide_start(timing, now)
    if not decision.allowed:
        raise conflict(decision.code, decision.message, {"start_blocked": True})
    plan = plan_attempt(snapshot, timing, now, extra_seconds=_accommodation_seconds(exam, user))
    token = new_session_token()
    attempt = Attempt.objects.create(
        exam=exam,
        exam_version=version,
        user=user,
        number=number,
        acknowledged_at=now,
        started_at=now,
        deadline_at=plan.deadline_at,
        extra_seconds=plan.extra_seconds,
        section_windows=plan.section_windows,
        ordering=generate_ordering(snapshot),
        nav_state={"furthest_index": 0, "finished_sections": [], "current_question": None, "open_question": None},
        session_token=token,
        session_started_at=now,
        last_activity_at=now,
    )
    payload = {"version": version.version}
    if number > 1:
        payload["number"] = number
    if plan.extra_seconds:
        payload["extra_seconds"] = plan.extra_seconds
    record_event(attempt, EventKind.ATTEMPT_STARTED, at=now, payload=payload)
    first, index = _first_current(attempt, snapshot, now)
    if first is not None:
        ctx = nav_rules.build_context(attempt, snapshot)
        _enter_question(attempt, ctx, first, now, previous_section=None)
        attempt.nav_state["furthest_index"] = index
        attempt.save(update_fields=["nav_state"])
    return {
        "attempt_id": str(attempt.pk),
        "session_token": token,
        "requires_takeover": False,
        "resumed": False,
        "attempt_number": number,
    }


def takeover_attempt(user, attempt_id) -> dict:
    def body(attempt: Attempt, now: datetime) -> dict:
        _rotate_session(attempt, now)
        return {"session_token": attempt.session_token}

    return _locked_write(user, attempt_id, body, allow_paused=True)


# --- Navigation -------------------------------------------------------------------------------------


def _section_end(ctx: nav_rules.NavContext, qkey: str) -> datetime | None:
    if not ctx.sectional:
        return None
    window = ctx.windows.get(ctx.meta[qkey][0])
    return window[1] if window else None


def _timer_close(attempt: Attempt, ctx: nav_rules.NavContext, key: str, end: datetime) -> None:
    """Fold the open interval into the question's used time (only questions with a timer are tracked)."""
    nav = attempt.nav_state
    since = nav.get("open_since")
    nav["open_since"] = None
    limit = ctx.policy(key).question_timer_seconds
    if not limit or not since:
        return
    start = parse_datetime(since)
    qtime = nav.setdefault("qtime", {})
    before = float(qtime.get(key, 0))
    if start is not None and end > start:
        qtime[key] = before + (end - start).total_seconds()
    if qtime.get(key, 0) >= limit:
        _note_timer_expired(attempt, key, ctx.meta[key][0], limit, qtime[key], at=min(end, start + timedelta(seconds=limit - before)) if start else end)


def _note_timer_expired(attempt: Attempt, key: str, section_id: str, limit: int, used: float, at: datetime) -> None:
    expired = attempt.nav_state.setdefault("timer_expired", [])
    if key in expired:
        return
    expired.append(key)
    record_event(
        attempt, EventKind.QUESTION_TIMER_EXPIRED, question_key=key, section_id=section_id, at=at,
        payload={"limit_seconds": limit, "used_seconds": int(used)},
    )


def _close_interval(attempt: Attempt, ctx: nav_rules.NavContext, now: datetime) -> None:
    """Record ``question_exit`` for the open question, capped at its section window end
    (a student waiting between sectional windows must not accrue time)."""
    open_key = attempt.nav_state.get("open_question")
    if not open_key or open_key not in ctx.meta:
        attempt.nav_state["open_question"] = None
        attempt.nav_state["open_since"] = None
        return
    end = now
    limit = _section_end(ctx, open_key)
    if limit is not None and limit < end:
        end = limit
    record_event(attempt, EventKind.QUESTION_EXIT, question_key=open_key, section_id=ctx.meta[open_key][0], at=end)
    _timer_close(attempt, ctx, open_key, end)
    if ctx.policy(open_key).read_only_revisit:
        left = attempt.nav_state.setdefault("left", [])
        if open_key not in left:
            left.append(open_key)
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
    nav["open_since"] = now.isoformat()
    nav["furthest_index"] = max(int(nav.get("furthest_index", 0)), ctx.index[qkey])
    # Every ancestor node that sets its own navigation tracks the furthest question reached inside it.
    section_id, sub_id = ctx.meta[qkey]
    for node_id, settings in ((section_id, ctx.section_settings.get(section_id)), (sub_id, ctx.sub_settings.get(sub_id) if sub_id else None)):
        if node_id and (settings or {}).get("navigation") is not None:
            frontier = nav.setdefault("node_furthest", {})
            frontier[node_id] = max(int(frontier.get(node_id, -1)), ctx.index[qkey])


def navigate(user, attempt_id, session_token, question_key: str, op_id: str) -> dict:
    def body(attempt: Attempt, now: datetime) -> dict:
        check_session(attempt, session_token)
        snapshot = attempt.exam_version.snapshot
        ctx = nav_rules.build_context(attempt, snapshot)
        if question_key not in ctx.index:
            _raise_unselected_or_unknown(attempt, question_key)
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


def _raise_unselected_or_unknown(attempt: Attempt, question_key: str) -> None:
    section_id = delivery.unselected_keys(attempt.ordering).get(question_key)
    if section_id:
        raise forbidden("section_not_selected", "You did not select this section.", {"section_id": section_id})
    raise ApiError("validation_error", "Unknown question.", 400)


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
            fields = ["nav_state", "last_activity_at"]
            carried = _carry_forward(attempt, snapshot, section_id, now)
            if carried:
                fields.append("section_windows")
            ctx = nav_rules.build_context(attempt, snapshot)
            accessible = nav_rules.accessible_keys(ctx, now)
            if accessible:
                _enter_question(attempt, ctx, accessible[0], now, previous_section=section_id)
            else:  # sectional: wait for the next window
                attempt.nav_state["current_question"] = None
            attempt.last_activity_at = now
            attempt.save(update_fields=fields)
            ctx = nav_rules.build_context(attempt, snapshot)
        view = nav_rules.nav_view(ctx, now)
        view["section_states"] = nav_rules.section_states(ctx, now)
        return view

    return _locked_write(user, attempt_id, body)


def _carry_forward(attempt: Attempt, snapshot: dict, section_id: str, now: datetime) -> int:
    """``sections.unused_time = carry_forward``: the next section opens now and keeps its end."""
    policy = (snapshot["policies"].get("sections") or {})
    if policy.get("unused_time") != "carry_forward" or snapshot["timing"]["mode"] == "global":
        return 0
    windows, carried = carry_forward(attempt.section_windows or [], section_id, now)
    if carried:
        attempt.section_windows = windows
    return carried


# --- Section choice -------------------------------------------------------------------------------------


def select_sections(user, attempt_id, session_token, section_ids: list[str]) -> dict:
    """``POST select-sections``: choose exactly ``choose`` of the choice sections. Final.

    Repeating the same selection is accepted (retried request); a different one
    is ``409 selection_final``. The unselected choice sections leave the delivered
    paper (``ordering["unselected"]`` keeps them for maximum-marks arithmetic)."""

    def body(attempt: Attempt, now: datetime) -> dict:
        check_session(attempt, session_token)
        snapshot = attempt.exam_version.snapshot
        choice = delivery.choice_policy(snapshot)
        if not choice:
            raise ApiError("no_section_choice", "This examination has no optional sections.", 400)
        wanted = list(dict.fromkeys(section_ids))
        existing = (attempt.nav_state or {}).get(delivery.SELECTION_KEY)
        if existing:
            if sorted(existing) == sorted(wanted):
                return _selection_view(attempt, snapshot, now)
            raise conflict("selection_final", "Your section selection is final and cannot be changed.", {"selected": existing})
        if len(wanted) != len(section_ids) or len(wanted) != choice["choose"] or not set(wanted) <= set(choice["section_ids"]):
            raise ApiError(
                "invalid_selection",
                f"Select exactly {choice['choose']} of the optional sections.",
                400,
                {"choose": choice["choose"], "section_ids": choice["section_ids"]},
            )
        order = [s["id"] for s in attempt.ordering["sections"] if s["id"] in wanted]
        ctx = nav_rules.build_context(attempt, snapshot)
        pruned = delivery.prune_unselected(attempt.ordering, set(wanted), set(choice["section_ids"]))
        attempt.nav_state[delivery.SELECTION_KEY] = order
        record_event(attempt, EventKind.SECTIONS_SELECTED, at=now, payload={"section_ids": order, "unselected": pruned})
        # If the current question sat in a section that just left the paper, move on.
        ctx = nav_rules.build_context(attempt, snapshot)
        open_key = attempt.nav_state.get("open_question")
        if open_key and open_key not in ctx.index:
            attempt.nav_state["open_question"] = None
            attempt.nav_state["open_since"] = None
        current = attempt.nav_state.get("current_question")
        if current and current not in ctx.index:
            attempt.nav_state["current_question"] = None
        accessible = nav_rules.accessible_keys(ctx, now)
        if attempt.nav_state.get("current_question") is None and accessible:
            _enter_question(attempt, ctx, accessible[0], now, previous_section=None)
        attempt.last_activity_at = now
        attempt.save(update_fields=["nav_state", "ordering", "last_activity_at"])
        return _selection_view(attempt, snapshot, now)

    return _locked_write(user, attempt_id, body)


def _selection_view(attempt: Attempt, snapshot: dict, now: datetime) -> dict:
    ctx = nav_rules.build_context(attempt, snapshot)
    return {
        "selected": delivery.selected_sections(attempt),
        "nav": nav_rules.nav_view(ctx, now),
        "section_states": nav_rules.section_states(ctx, now),
    }


# --- Responses ----------------------------------------------------------------------------------------


def response_state(resp: Response, saved_at: datetime | None = None) -> dict:
    return {
        "revision": resp.revision,
        "payload": resp.payload,
        "marked_for_review": resp.marked_for_review,
        "locked": resp.locked,
        "saved_at": (saved_at or resp.updated_at).isoformat(),
    }


def _check_response_limits(attempt: Attempt, ctx: nav_rules.NavContext, snapshot: dict, question_key: str) -> None:
    """``response_limit.mode == limit``: refuse the (N+1)-th answered question of a node
    (the question's subsection and its section are both checked)."""
    section_id, sub_id = ctx.meta[question_key]
    section = next(s for s in snapshot["sections"] if s["id"] == section_id)
    keys_by_node = delivery.node_keys(ctx.ordering)
    scopes = []
    if sub_id:
        sub = next(x for x in section["subsections"] if x["id"] == sub_id)
        scopes.append((sub_id, sub.get("settings") or {}))
    scopes.append((section_id, section.get("settings") or {}))
    for node_id, settings in scopes:
        limit = settings.get("response_limit")
        if not limit or limit.get("mode") != "limit":
            continue
        answered = (
            Response.objects.filter(attempt=attempt, question_key__in=keys_by_node[node_id], payload__isnull=False)
            .exclude(question_key=question_key)
            .count()
        )
        if answered >= limit["count"]:
            raise conflict(
                "response_limit_reached",
                f"You can answer at most {limit['count']} question(s) here. Clear an answer to choose another question.",
                {"node_id": node_id, "count": limit["count"], "answered": answered},
            )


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
        if question is not None and question_key not in ctx.index:
            section_id = delivery.unselected_keys(attempt.ordering).get(question_key)
            if section_id:
                raise forbidden("section_not_selected", "You did not select this section.", {"section_id": section_id})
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
        nav_rules.check_read_only(ctx, question_key)
        timer = nav_rules.timer_state(ctx, question_key, now)
        if timer and timer["expired"]:
            _note_timer_expired(attempt, question_key, ctx.meta[question_key][0], timer["limit_seconds"], timer["used_seconds"], at=now)
            attempt.save(update_fields=["nav_state"])
            raise CommitThenRaise(
                forbidden(
                    "question_time_expired",
                    "The time for this question is over; it can no longer be changed.",
                    {"question_key": question_key, "limit_seconds": timer["limit_seconds"]},
                )
            )

        section_id = ctx.meta[question_key][0]
        changed = False
        new_payload = resp.payload
        payload_event = None
        events: list[tuple[str, dict]] = []
        if "payload" in data:
            try:
                new_payload = grading.normalize_response(question["type"], question["definition"], data["payload"])
            except grading.ResponseInvalid as exc:
                raise ApiError("invalid_response", exc.message, 400, {"path": exc.path})
            if new_payload != resp.payload:
                if new_payload is not None and resp.payload is None:
                    _check_response_limits(attempt, ctx, snapshot, question_key)
                payload_event = EventKind.RESPONSE_CLEARED if new_payload is None else EventKind.RESPONSE_CHANGED
                resp.payload = new_payload
                changed = True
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
        if payload_event is not None:
            # Response history (V2 contract §3): what the answer became, and when.
            record_event(
                attempt, payload_event, question_key=question_key, section_id=section_id, at=now,
                payload={"payload": resp.payload, "marked_for_review": resp.marked_for_review, "revision": resp.revision},
            )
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
    for key in sorted(delivery.delivered_keys(attempt)):
        r = rows.get(key)
        items.append([key, r.payload if r else None, bool(r.marked_for_review) if r else False])
    canonical = json.dumps(items, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def receipt_for(attempt: Attempt) -> dict:
    rows = list(attempt.responses.all())
    receipt = {
        "attempt_id": str(attempt.pk),
        "exam_title": attempt.exam_version.snapshot["exam"]["title"],
        "submitted_at": attempt.submitted_at.isoformat() if attempt.submitted_at else None,
        "reason": attempt.submit_reason,
        "receipt_code": attempt.receipt_code,
        "answered": sum(1 for r in rows if r.payload is not None),
        "marked_for_review": sum(1 for r in rows if r.marked_for_review),
        "total_questions": len(delivery.delivered_keys(attempt)),
        "responses_digest": final_responses_digest(attempt),
        "digest_algorithm": "sha256",
    }
    try:  # results module (lazy import; omitted when unavailable)
        from apps.results.services import grade_revision

        revision = grade_revision(attempt)
        if revision is not None:
            receipt["grade_revision"] = revision
    except Exception:
        pass
    return receipt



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
            overdue = attempt.paused_at is None and attempt.deadline_at is not None and attempt.deadline_at <= now
            submit_attempt(attempt, SubmitReason.EXPIRED if overdue else SubmitReason.EXAM_CLOSED, actor=actor)
            finalised += 1
        if newly_closed or finalised:
            audit(actor, "exam.close", "exam", exam.pk, finalised_attempts=finalised, already_closed=not newly_closed)
    return {"status": exam.status, "closed_at": exam.closed_at.isoformat() if exam.closed_at else None, "finalised_attempts": finalised}
