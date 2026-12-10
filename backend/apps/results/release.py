"""
Release policy: what students may see of their results, and when.

Flags (independent): ``scores, breakdown, responses, answers, solutions, ranks, cohort``.

* ``scores``     master switch of the result page: totals (``results_not_released`` until set).
* ``breakdown``  section / subsection / topic tables, counts, accuracy, time allocation.
* ``ranks``      rank and percentile.   ``cohort`` cohort statistics.
* ``responses``  the student's own answers and per-question marks in the review.
* ``answers``    answer keys, correct options and explanations in the review.
* ``solutions``  worked solutions in the review.

``responses``, ``answers`` and ``solutions`` are *answer-revealing*: they can only
become effective when nobody can still attempt the examination (window over,
exam closed or no end, nothing in progress, accommodations and retakes included)
- for every exam, competitive or not.

Mode: ``manual`` (effective when the administrator sets the flag), ``after_close``
(when nobody can attempt any more), ``scheduled`` (at ``release_at``). Every
effective release is additionally held back while any submitted attempt is in
grading ``error`` / ``pending``. A flag that has become effective is *materialised*
(``ReleasePolicy.released``) and stays effective until an administrator withdraws
it, so a later change of circumstances never un-releases results.
``Exam.scores_released_at`` / ``solutions_released_at`` are kept in sync.

Evaluation of scheduled / after-close releases is lazy (every student read and
admin read calls ``evaluate_release``) with the ``apply_scheduled_releases``
command as a safety net. Both are idempotent.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import Max
from django.utils.dateparse import parse_datetime

from apps.attempts.models import Attempt, AttemptStatus
from apps.attempts.services import finalize_overdue
from apps.common import clock
from apps.common.errors import conflict, not_found, validation_error
from apps.common.models import audit
from apps.exams.models import Exam, ExamStatus

from . import services
from .models import RELEASE_FLAGS, REVEALING_FLAGS, ReleaseMode, ReleasePolicy

log = logging.getLogger(__name__)

# Legacy two-switch API -> flags.
LEGACY_SCORES = ("scores", "breakdown", "ranks", "cohort")
LEGACY_SOLUTIONS = ("responses", "answers", "solutions")


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


# --- Policy row ------------------------------------------------------------------------------------------------


def get_policy(exam: Exam) -> ReleasePolicy:
    """The exam's policy; created on first use from the legacy release timestamps."""
    policy = ReleasePolicy.objects.filter(exam=exam).first()
    if policy is not None:
        return policy
    flags, released = {}, {}
    if exam.scores_released_at:
        for f in LEGACY_SCORES:
            flags[f], released[f] = True, exam.scores_released_at.isoformat()
    if exam.solutions_released_at:
        for f in LEGACY_SOLUTIONS:
            flags[f], released[f] = True, exam.solutions_released_at.isoformat()
    policy, _ = ReleasePolicy.objects.get_or_create(exam=exam, defaults={**flags, "released": released})
    return policy


# --- Blockers ------------------------------------------------------------------------------------------------------


def _max_accommodation_seconds(exam: Exam) -> int:
    try:
        from apps.exams.models import Accommodation  # type: ignore[attr-defined]

        return int(Accommodation.objects.filter(exam=exam).aggregate(m=Max("extra_seconds"))["m"] or 0)
    except Exception:  # model not present (yet)
        return 0


def can_still_attempt(exam: Exam, now: datetime | None = None) -> str | None:
    """Reason why somebody could still attempt the examination (a start window that is
    open, an attempt in progress, a retake or accommodation inside the window), or
    ``None`` when nobody can."""
    now = now or clock.now()
    if exam.status == ExamStatus.CLOSED:
        return None
    if exam.published_version is None:
        return "The examination is not published."
    timing = exam.published_version.snapshot["timing"]
    ends_at = parse_datetime(timing.get("ends_at") or "")
    if ends_at is None:
        return "The examination has no end time; close it first."
    ends_at = ends_at + timedelta(seconds=_max_accommodation_seconds(exam))
    if now <= ends_at:
        attempts = ((exam.published_version.snapshot.get("policies") or {}).get("attempts") or {})
        retakes = attempts.get("max_attempts", 1)
        hint = " Retakes are allowed." if retakes is None or (isinstance(retakes, int) and retakes > 1) else ""
        return "The examination window has not ended yet." + hint
    if Attempt.objects.filter(exam=exam, status=AttemptStatus.IN_PROGRESS).exists():
        return "Some attempts are still in progress."
    return None


def grading_blocker(exam: Exam) -> dict | None:
    summary = services.grading_summary(exam.pk)
    if summary["error"] or summary["pending"]:
        return services.public_summary(summary)
    return None


# --- Evaluation ----------------------------------------------------------------------------------------------------


def _trigger_met(policy: ReleasePolicy, exam: Exam, now: datetime, any_attempt_blocker: str | None) -> bool:
    if policy.mode == ReleaseMode.MANUAL:
        return True
    if policy.mode == ReleaseMode.AFTER_CLOSE:
        return any_attempt_blocker is None
    return policy.release_at is not None and now >= policy.release_at


def _pending(policy: ReleasePolicy) -> list[str]:
    return [f for f in RELEASE_FLAGS if getattr(policy, f) and f not in (policy.released or {})]


def _sync_legacy(exam: Exam, policy: ReleasePolicy) -> None:
    released = policy.released or {}
    scores = parse_datetime(released["scores"]) if released.get("scores") else None
    solutions = parse_datetime(released["solutions"]) if released.get("solutions") else None
    Exam.objects.filter(pk=exam.pk).update(scores_released_at=scores, solutions_released_at=solutions)
    exam.scores_released_at, exam.solutions_released_at = scores, solutions


def evaluate_release(exam: Exam, *, strict: bool = False) -> ReleasePolicy:
    """Materialise every pending flag whose conditions are met (idempotent).

    ``strict`` (used when an administrator sets flags in manual mode) raises
    ``409`` instead of silently holding a blocked flag back."""
    policy = get_policy(exam)
    pending = _pending(policy)
    if not pending:
        return policy
    now = clock.now()
    revealing = [f for f in pending if f in REVEALING_FLAGS]
    if revealing:
        finalize_overdue(exam)  # lazy expiry first so "nothing in progress" is accurate
    attempt_blocker = can_still_attempt(exam, now) if (revealing or policy.mode == ReleaseMode.AFTER_CLOSE) else None
    if not _trigger_met(policy, exam, now, attempt_blocker if policy.mode == ReleaseMode.AFTER_CLOSE else None):
        return policy
    grading_block = grading_blocker(exam)
    if strict:
        if revealing and attempt_blocker:
            raise conflict(
                "exam_still_running",
                "Solutions and answers can only be released when nobody can still attempt the examination. " + attempt_blocker,
            )
        if grading_block:
            raise conflict(
                "grading_incomplete",
                "Results cannot be released while attempts have grading errors or are pending. Retry or regrade them first.",
                {"grading": grading_block},
            )
    if grading_block:
        return policy
    moment = (policy.release_at if policy.mode == ReleaseMode.SCHEDULED and policy.release_at and policy.release_at <= now else now)
    with transaction.atomic():
        locked = ReleasePolicy.objects.select_for_update().get(pk=policy.pk)
        released = dict(locked.released or {})
        newly = []
        for f in _pending(locked):
            if f in REVEALING_FLAGS and attempt_blocker:
                continue
            released[f] = _iso(moment)
            newly.append(f)
        if newly:
            locked.released = released
            locked.save(update_fields=["released", "updated_at"])
            audit(None, "exam.release.applied", "exam", exam.pk, flags=newly, mode=locked.mode)
            _sync_legacy(exam, locked)
        return locked


def visible_flags(exam: Exam, user=None) -> dict[str, bool]:
    """Effective flags for ``user`` (administrators see everything). Evaluates scheduled releases lazily."""
    if user is not None and getattr(user, "is_authenticated", False) and getattr(user, "is_admin_role", False):
        return {f: True for f in RELEASE_FLAGS}
    policy = evaluate_release(exam)
    return {f: f in (policy.released or {}) for f in RELEASE_FLAGS}


# --- Admin API -------------------------------------------------------------------------------------------------------


def set_release(
    exam_id,
    actor,
    *,
    scores: bool | None = None,
    solutions: bool | None = None,
    flags: dict | None = None,
    mode: str | None = None,
    release_at: datetime | None = None,
    clear_release_at: bool = False,
) -> dict:
    """Change the release policy. ``scores`` / ``solutions`` are the V1 switches (each
    maps to a group of flags); ``flags`` sets individual flags; ``None`` leaves a setting unchanged."""
    exam = Exam.objects.filter(pk=exam_id).first()
    if exam is None:
        raise not_found("Examination not found.")
    wants_reveal = bool(solutions) or any(bool(v) for k, v in (flags or {}).items() if k in REVEALING_FLAGS)
    if wants_reveal:
        finalize_overdue(exam)
    changes: dict[str, bool] = {}
    if scores is not None:
        changes.update({f: bool(scores) for f in LEGACY_SCORES})
    if solutions is not None:
        changes.update({f: bool(solutions) for f in LEGACY_SOLUTIONS})
    for name, value in (flags or {}).items():
        if name not in RELEASE_FLAGS:
            raise validation_error(f"Unknown release flag {name!r}.", {"allowed": list(RELEASE_FLAGS)})
        changes[name] = bool(value)
    if mode is not None and mode not in ReleaseMode.values:
        raise validation_error(f"Unknown release mode {mode!r}.", {"allowed": ReleaseMode.values})

    with transaction.atomic():
        exam = Exam.objects.select_for_update(of=("self",)).select_related("published_version").get(pk=exam_id)
        if exam.status == ExamStatus.DRAFT:
            raise conflict("not_published", "Only a published or closed examination has results.")
        policy = ReleasePolicy.objects.select_for_update().filter(exam=exam).first() or get_policy(exam)
        new_mode = mode or policy.mode
        new_at = None if clear_release_at else (release_at or policy.release_at)
        if new_mode == ReleaseMode.SCHEDULED and new_at is None and any(getattr(policy, f) or changes.get(f) for f in RELEASE_FLAGS):
            raise validation_error("Scheduled release needs release_at.")
        policy.mode, policy.release_at = new_mode, new_at
        released = dict(policy.released or {})
        for name, value in changes.items():
            setattr(policy, name, value)
            if not value:
                released.pop(name, None)  # withdrawing is always allowed
        policy.released = released
        policy.updated_by = actor if getattr(actor, "pk", None) else None
        policy.save()
        _sync_legacy(exam, policy)
        # Manual mode takes effect now and must not be silently held back.
        if policy.mode == ReleaseMode.MANUAL and any(v for v in changes.values()):
            policy = evaluate_release(exam, strict=True)
        else:
            policy = evaluate_release(exam)
        extras = {k: v for k, v in {"flags": flags, "mode": mode, "release_at": _iso(release_at)}.items() if v is not None}
        audit(actor, "exam.release", "exam", exam.pk, scores=scores, solutions=solutions, **extras)
    return release_state(exam)


def release_state(exam: Exam) -> dict:
    policy = get_policy(exam)
    effective = {f: f in (policy.released or {}) for f in RELEASE_FLAGS}
    pending = _pending(policy)
    blocked = None
    if pending:
        blocked = {"grading": grading_blocker(exam), "attempts": can_still_attempt(exam) if any(f in REVEALING_FLAGS for f in pending) else None}
    exam.refresh_from_db(fields=["scores_released_at", "solutions_released_at"])
    return {
        "scores_released": effective["scores"],
        "solutions_released": effective["solutions"],
        "scores_released_at": _iso(exam.scores_released_at),
        "solutions_released_at": _iso(exam.solutions_released_at),
        "policy": {
            "mode": policy.mode,
            "release_at": _iso(policy.release_at),
            "flags": {f: bool(getattr(policy, f)) for f in RELEASE_FLAGS},
            "effective": effective,
            "released_at": dict(policy.released or {}),
            "pending": pending,
            "blocked": blocked,
        },
    }


def apply_scheduled_releases() -> dict:
    """Safety net for the management command: evaluate every policy with pending flags."""
    applied = 0
    examined = 0
    for policy in ReleasePolicy.objects.exclude(mode=ReleaseMode.MANUAL).select_related("exam", "exam__published_version"):
        if not _pending(policy):
            continue
        examined += 1
        before = set(policy.released or {})
        try:
            after = set(evaluate_release(policy.exam).released or {})
        except Exception:
            log.exception("Release evaluation failed for exam %s", policy.exam_id)
            continue
        if after - before:
            applied += 1
    return {"examined": examined, "released": applied}
