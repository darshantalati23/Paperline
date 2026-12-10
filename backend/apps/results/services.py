"""
Grading of attempts: persistence, status, retries and grade runs.

``grade_attempt`` is called by ``attempts.services.submit_attempt`` inside the
submission transaction. It reads only the attempt's own snapshot and stored
responses - never the mutable draft or question bank. **It never raises**: a
question (or the whole attempt) that cannot be graded is stored as an error
(no score, no classification), the attempt's grading status becomes ``error``,
an ``AuditLog`` entry ``grading.error`` is written, and the submission itself is
preserved. Administrators retry with ``retry_errors``.

Every persisted grading belongs to a ``GradeRun`` and leaves an immutable
revision (see models.py). Release control lives in ``release.py``;
``set_release`` / ``release_state`` are re-exported here for older callers.
"""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from datetime import datetime
from fractions import Fraction

from django.db import IntegrityError, connection, transaction
from django.db.models import Max
from django.utils.dateparse import parse_datetime

from apps.attempts.models import Attempt, AttemptStatus
from apps.attempts.ordering import section_of_question
from apps.common import clock
from apps.common.errors import conflict
from apps.common.models import audit
from apps.exams.models import Exam
from apps.grading.numbers import fraction_to_str, parse_number, to_decimal
from apps.integrity.models import AttemptEvent, EventKind

from . import adjustments as adj
from .compute import Computation, compute_grade
from .models import (
    AttemptGradeRevision,
    AttemptGrading,
    GradeRun,
    GradingStatus,
    QuestionResult,
    QuestionResultRevision,
    ResultStatus,
    RunKind,
)

log = logging.getLogger(__name__)


# --- Time spent per question ---------------------------------------------------------------


def time_spent_by_question(attempt: Attempt, ordering_meta: dict, end: datetime) -> dict[str, int]:
    """Whole seconds per question from ``question_enter`` / ``question_exit`` events.

    An interval left open (no exit) ends at ``end`` (the submission time) and
    never extends beyond its section window, so a student waiting between
    sectional windows does not accumulate time."""
    windows = {w["section_id"]: parse_datetime(w["ends_at"]) for w in (attempt.section_windows or [])}
    totals: dict[str, float] = defaultdict(float)

    def close(key: str, start: datetime, stop: datetime) -> None:
        limit = windows.get(ordering_meta.get(key, ("", None))[0])
        for cap in (limit, end):
            if cap is not None and stop > cap:
                stop = cap
        if stop > start:
            totals[key] += (stop - start).total_seconds()

    events = AttemptEvent.objects.filter(
        attempt=attempt, kind__in=[EventKind.QUESTION_ENTER, EventKind.QUESTION_EXIT]
    ).order_by("server_ts", "id").values_list("kind", "question_key", "server_ts")
    open_key, open_ts = None, None
    for kind, key, ts in events:
        if kind == EventKind.QUESTION_ENTER:
            if open_key is not None:
                close(open_key, open_ts, ts)
            open_key, open_ts = key, ts
        elif open_key == key:
            close(open_key, open_ts, ts)
            open_key, open_ts = None, None
    if open_key is not None:
        close(open_key, open_ts, end)
    return {k: int(v + 0.5) for k, v in totals.items()}


# --- Locks -----------------------------------------------------------------------------------------


def try_exam_lock(exam_id) -> bool:
    """Transaction-scoped, non-blocking mutex per exam for regrades and retries
    (PostgreSQL advisory lock; other databases fall back to a row lock). Must be
    called inside ``transaction.atomic()``. False means somebody else holds it."""
    if connection.vendor == "postgresql":
        key = uuid.UUID(str(exam_id)).int & ((1 << 63) - 1)
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_xact_lock(%s)", [key])
            return bool(cursor.fetchone()[0])
    Exam.objects.select_for_update().filter(pk=exam_id).first()
    return True


def require_exam_lock(exam_id) -> None:
    if not try_exam_lock(exam_id):
        raise conflict("regrade_in_progress", "A regrade or grading retry is already running for this examination.")


# --- Grade runs ------------------------------------------------------------------------------------


def current_run(exam_id) -> GradeRun | None:
    return GradeRun.objects.filter(exam_id=exam_id).order_by("-number").first()


def create_run(
    exam_id, kind: str, *, actor=None, reason: str = "", parameters: dict | None = None, effective: dict | None = None,
    reuse_existing: bool = False,
) -> GradeRun:
    """Create the next run of the exam (race-safe: the number is unique per exam).
    With ``reuse_existing`` a concurrently created run is returned instead of numbering a new one."""
    for _ in range(8):
        if reuse_existing and (existing := current_run(exam_id)) is not None:
            return existing
        number = (GradeRun.objects.filter(exam_id=exam_id).aggregate(m=Max("number"))["m"] or 0) + 1
        previous = current_run(exam_id)
        carried = effective if effective is not None else (previous.effective if previous else {})
        try:
            with transaction.atomic():
                return GradeRun.objects.create(
                    exam_id=exam_id,
                    number=number,
                    kind=kind,
                    actor=actor if getattr(actor, "pk", None) else None,
                    reason=reason,
                    parameters=parameters or {},
                    effective=carried,
                    effective_hash=adj.effective_hash(carried),
                )
        except IntegrityError:
            continue
    raise conflict("regrade_in_progress", "Could not allocate a grade run; try again.")


def _run_for_new_grading(exam_id) -> GradeRun:
    return current_run(exam_id) or create_run(exam_id, RunKind.INITIAL, reuse_existing=True)


# --- Persistence ---------------------------------------------------------------------------------------


def _row_values(r) -> dict:
    return dict(
        section_id=r.section_id,
        subsection_id=r.subsection_id,
        position=r.position,
        status=r.status,
        counted=r.counted,
        score=to_decimal(r.score) if r.score is not None else None,
        score_exact=fraction_to_str(r.score) if r.score is not None else "",
        max_score=to_decimal(r.max_score),
        classification=r.classification,
        explanation=r.explanation,
        details=r.details,
        response_payload=r.payload,
        marked_for_review=r.marked,
        time_spent_seconds=r.time_spent,
    )


def persist_computation(attempt: Attempt, comp: Computation, run: GradeRun) -> None:
    """Write current rows, an immutable revision under ``run``, the status record and the score cache."""
    with transaction.atomic():
        existing = {q.question_key: q for q in QuestionResult.objects.filter(attempt=attempt)}
        creates, updates, revisions = [], [], []
        kept = set()
        for r in comp.rows:
            values = _row_values(r)
            kept.add(r.key)
            revisions.append(QuestionResultRevision(run=run, attempt=attempt, question_key=r.key, **values))
            row = existing.get(r.key)
            if row is None:
                creates.append(QuestionResult(attempt=attempt, question_key=r.key, **values))
            else:
                for field_name, value in values.items():
                    setattr(row, field_name, value)
                updates.append(row)
        stale_ids = [q.pk for k, q in existing.items() if k not in kept]
        if stale_ids:  # only the *current* rows; the revisions keep the history
            QuestionResult.objects.filter(pk__in=stale_ids).delete()
        if updates:
            QuestionResult.objects.bulk_update(updates, list(_row_values(comp.rows[0]).keys()))
        QuestionResult.objects.bulk_create(creates)
        QuestionResultRevision.objects.bulk_create(revisions)

        status = GradingStatus.ERROR if comp.status == "error" else GradingStatus.GRADED
        AttemptGradeRevision.objects.create(
            run=run, attempt=attempt, status=status, total_score_exact=comp.total_exact, max_score_exact=comp.max_exact
        )
        AttemptGrading.objects.update_or_create(
            attempt=attempt,
            defaults={"status": status, "current_run": run, "max_score_exact": comp.max_exact, "errors": comp.errors},
        )
        if status == GradingStatus.GRADED:
            attempt.total_score = to_decimal(comp.total)
            attempt.total_score_exact = comp.total_exact
            attempt.max_score = to_decimal(comp.maximum)
            attempt.graded_at = clock.now()
        else:
            attempt.total_score, attempt.total_score_exact, attempt.max_score, attempt.graded_at = None, "", None, None
        attempt.save(update_fields=["total_score", "total_score_exact", "max_score", "graded_at"])
        if status == GradingStatus.ERROR:
            audit(
                None, "grading.error", "attempt", attempt.pk,
                exam_id=str(attempt.exam_id), grade_run=run.number, errors=comp.errors,
            )


def _grade_into(attempt: Attempt, run: GradeRun) -> Computation:
    existing = {q.question_key: q.time_spent_seconds for q in QuestionResult.objects.filter(attempt=attempt)}
    spent = existing or time_spent_by_question(
        attempt, section_of_question(attempt.ordering), attempt.submitted_at or clock.now()
    )
    comp = compute_grade(attempt, run.effective, spent=spent)
    persist_computation(attempt, comp, run)
    return comp


def _record_failure(attempt: Attempt, run: GradeRun | None, exc: Exception) -> None:
    """Last resort when grading itself failed: keep the submission, mark the attempt as error."""
    error = [{"question_key": "", "error_class": type(exc).__name__, "message": str(exc)[:300]}]
    try:
        with transaction.atomic():
            AttemptGrading.objects.update_or_create(
                attempt=attempt, defaults={"status": GradingStatus.ERROR, "current_run": run, "errors": error}
            )
            audit(None, "grading.error", "attempt", attempt.pk, exam_id=str(attempt.exam_id), errors=error)
    except Exception:  # the submission must survive even this
        log.exception("Could not record the grading failure of attempt %s", attempt.pk)


def grade_attempt(attempt: Attempt) -> None:
    """Grade (or re-grade) one attempt. Never raises; see the module docstring.

    The first grading of an attempt joins the exam's current grade run (creating
    the ``initial`` run when there is none). Grading an already-graded attempt
    again creates a ``retry`` run, so history stays append-only."""
    run = None
    try:
        with transaction.atomic():
            has_record = AttemptGrading.objects.filter(attempt=attempt, current_run__isnull=False).exists()
            if has_record:
                run = create_run(attempt.exam_id, RunKind.RETRY, reason="Re-grade of one attempt", parameters={"attempts": [str(attempt.pk)]})
            else:
                run = _run_for_new_grading(attempt.exam_id)
            _grade_into(attempt, run)
    except Exception as exc:
        log.exception("Grading attempt %s failed", attempt.pk)
        _record_failure(attempt, run, exc)


# --- Status ---------------------------------------------------------------------------------------------------


def grading_status(attempt: Attempt) -> str:
    """``pending | graded | error`` for one attempt.

    An attempt graded under older regrade overrides than the exam's current ones
    (a late submission racing a regrade) is reported ``pending`` until healed."""
    record = AttemptGrading.objects.select_related("current_run").filter(attempt=attempt).first()
    if record is None:
        return GradingStatus.GRADED if attempt.graded_at else GradingStatus.PENDING
    if record.status == GradingStatus.GRADED:
        latest = current_run(attempt.exam_id)
        if latest is not None and record.current_run is not None and record.current_run.effective_hash != latest.effective_hash:
            return GradingStatus.PENDING
    return record.status


def grading_summary(exam_id) -> dict:
    """Counts over the exam's *submitted* attempts (the counted ones)."""
    submitted = list(Attempt.objects.filter(exam_id=exam_id, status=AttemptStatus.SUBMITTED).values_list("pk", flat=True))
    latest = current_run(exam_id)
    latest_hash = latest.effective_hash if latest else None
    records = {
        r.attempt_id: r
        for r in AttemptGrading.objects.filter(attempt_id__in=submitted).select_related("current_run")
    }
    counts = {"graded": 0, "error": 0, "pending": 0}
    stale_ids, error_ids, pending_ids = [], [], []
    for pk in submitted:
        rec = records.get(pk)
        if rec is None:
            counts["pending"] += 1
            pending_ids.append(pk)
        elif rec.status == GradingStatus.ERROR:
            counts["error"] += 1
            error_ids.append(pk)
        elif rec.status == GradingStatus.PENDING:
            counts["pending"] += 1
            pending_ids.append(pk)
        elif latest_hash is not None and rec.current_run is not None and rec.current_run.effective_hash != latest_hash:
            counts["pending"] += 1
            stale_ids.append(pk)
        else:
            counts["graded"] += 1
    return {**counts, "total": len(submitted), "problems": counts["error"] + counts["pending"],
            "_error_ids": error_ids, "_pending_ids": pending_ids, "_stale_ids": stale_ids}


def public_summary(summary: dict) -> dict:
    return {k: v for k, v in summary.items() if not k.startswith("_")}


def grading_issues(exam: Exam) -> dict:
    """Admin view of grading problems: counts plus the affected attempts and their (student-data-free) errors."""
    summary = grading_summary(exam.pk)
    ids = summary["_error_ids"] + summary["_pending_ids"] + summary["_stale_ids"]
    attempts = {a.pk: a for a in Attempt.objects.filter(pk__in=ids).select_related("user")}
    records = {r.attempt_id: r for r in AttemptGrading.objects.filter(attempt_id__in=ids)}
    rows = []
    for pk in ids:
        a, rec = attempts[pk], records.get(pk)
        state = "error" if pk in summary["_error_ids"] else ("stale" if pk in summary["_stale_ids"] else "pending")
        rows.append(
            {
                "attempt_id": str(pk),
                "student": {"id": a.user_id, "username": a.user.username, "display_name": a.user.public_name},
                "status": state,
                "errors": rec.errors if rec else [],
                "updated_at": rec.updated_at.isoformat() if rec else None,
                "submitted_at": a.submitted_at.isoformat() if a.submitted_at else None,
            }
        )
    return {"exam_id": str(exam.pk), "counts": public_summary(summary), "attempts": rows}


# --- Retry -------------------------------------------------------------------------------------------------------------


def retry_errors(exam: Exam, actor, *, attempt: Attempt | None = None, reason: str = "") -> dict:
    """Re-grade every attempt in ``error`` / ``pending`` / stale state (or just ``attempt``)
    under the current overrides, as a new ``retry`` run. Returns what happened."""
    with transaction.atomic():
        require_exam_lock(exam.pk)
        summary = grading_summary(exam.pk)
        wanted = set(summary["_error_ids"] + summary["_pending_ids"] + summary["_stale_ids"])
        if attempt is not None:
            wanted &= {attempt.pk}
        targets = list(Attempt.objects.filter(pk__in=wanted).select_related("exam_version").order_by("submitted_at", "pk"))
        if not targets:
            return {"run": None, "retried": 0, "fixed": 0, "still_error": 0, "attempts": []}
        run = create_run(
            exam.pk, RunKind.RETRY, actor=actor, reason=reason or "Retry after grading error",
            parameters={"attempts": [str(a.pk) for a in targets]},
        )
        outcome = []
        for a in targets:
            try:
                with transaction.atomic():
                    comp = _grade_into(a, run)
                outcome.append((a.pk, comp.status))
            except Exception as exc:
                log.exception("Retry of attempt %s failed", a.pk)
                _record_failure(a, run, exc)
                outcome.append((a.pk, "error"))
        fixed = sum(1 for _, s in outcome if s == "graded")
        audit(actor, "grading.retry", "exam", exam.pk, grade_run=run.number, retried=len(outcome), fixed=fixed)
    return {
        "run": run_payload(run),
        "retried": len(outcome),
        "fixed": fixed,
        "still_error": len(outcome) - fixed,
        "attempts": [{"attempt_id": str(pk), "status": s} for pk, s in outcome],
    }


def heal_stale(exam: Exam) -> int:
    """Bring attempts graded under outdated overrides up to date (no-op when none; skipped while a regrade runs)."""
    summary = grading_summary(exam.pk)
    if not summary["_stale_ids"]:
        return 0
    try:
        with transaction.atomic():
            if not try_exam_lock(exam.pk):
                return 0
            targets = list(Attempt.objects.filter(pk__in=summary["_stale_ids"]).select_related("exam_version"))
            run = create_run(exam.pk, RunKind.RETRY, reason="Applied current adjustments to late submissions",
                             parameters={"attempts": [str(a.pk) for a in targets]})
            for a in targets:
                _grade_into(a, run)
            return len(targets)
    except Exception:
        log.exception("Healing stale grades of exam %s failed", exam.pk)
        return 0


# --- Run payloads -------------------------------------------------------------------------------------------------------


def run_payload(run: GradeRun | None) -> dict | None:
    if run is None:
        return None
    return {
        "id": str(run.pk),
        "number": run.number,
        "kind": run.kind,
        "reason": run.reason,
        "actor": run.actor.public_name if run.actor_id else None,
        "created_at": run.created_at.isoformat(),
        "status": run.status,
    }


def grade_revision(attempt: Attempt) -> dict | None:
    """The run that produced the attempt's current rows (``grade_revision`` in receipts and results)."""
    record = AttemptGrading.objects.select_related("current_run__actor").filter(attempt=attempt).first()
    if record is None or record.current_run is None:
        return None
    r = record.current_run
    return {"run_id": str(r.pk), "number": r.number, "kind": r.kind, "at": r.created_at.isoformat()}


def attempt_max_exact(attempt: Attempt) -> Fraction:
    """Exact maximum of the attempt under the current run (dropped/best-of aware)."""
    record = AttemptGrading.objects.filter(attempt=attempt).only("max_score_exact").first()
    if record is not None and record.max_score_exact:
        return parse_number(record.max_score_exact)
    if attempt.max_score is not None:
        return Fraction(attempt.max_score)
    return parse_number(attempt.exam_version.snapshot["totals"]["max_score"])


# --- Release control (see release.py) ------------------------------------------------------------------------


def set_release(exam_id, actor, **kwargs) -> dict:
    from . import release

    return release.set_release(exam_id, actor, **kwargs)


def release_state(exam: Exam) -> dict:
    from . import release

    return release.release_state(exam)


__all__ = [
    "grade_attempt", "grading_status", "grading_summary", "grading_issues", "retry_errors", "heal_stale",
    "current_run", "create_run", "run_payload", "grade_revision", "attempt_max_exact", "set_release", "release_state",
    "time_spent_by_question", "persist_computation", "require_exam_lock", "try_exam_lock", "ResultStatus",
]


# --- Stable public entry points for other modules ---------------------------------
# Analytics and learning import these from ``apps.results.services``. They are
# thin lazy wrappers (release/ranking import this module, so a top-level import
# would be circular).


def visible_flags(exam, user=None) -> dict:
    """Release flags currently effective for ``user`` on ``exam`` (see release.py)."""
    from .release import visible_flags as impl

    return impl(exam, user)


def ranked_attempts(exam):
    """One counted submitted attempt per student under the exam's ranking policy."""
    from .ranking import ranked_attempts as impl

    return impl(exam)
