"""
Loading helpers shared by the student and administrator analytics.

Everything here reads through models and the *public* functions of other modules
(``apps.results.services.visible_flags / ranked_attempts`` are imported lazily and have
V1 fallbacks), never through their private helpers.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from fractions import Fraction

from django.utils.dateparse import parse_datetime

from apps.attempts.models import Attempt, AttemptStatus
from apps.attempts.ordering import section_of_question, sequence_of
from apps.attempts.services import ensure_finalized, get_student_attempt
from apps.common.errors import conflict, forbidden
from apps.grading.numbers import parse_number
from apps.integrity.models import AttemptEvent
from apps.results.models import QuestionResult

from . import timeline as tl
from .config import cfg

FLAGS = ("scores", "breakdown", "responses", "answers", "solutions", "ranks", "cohort")


def _results_fn(name: str, module: str):
    """A public function of the results module: re-exported from ``services`` or defined in ``module``."""
    import importlib

    for path in ("apps.results.services", f"apps.results.{module}"):
        try:
            fn = getattr(importlib.import_module(path), name, None)
        except ImportError:
            fn = None
        if fn is not None:
            return fn
    return None


# --- release flags ---------------------------------------------------------------------------------------


def flags_for(exam, user) -> dict[str, bool]:
    """What this student may see. Uses the results module's release policy when present,
    otherwise the V1 rules (scores timestamp => scores/breakdown/ranks/cohort; solutions
    timestamp => responses/answers/solutions). Any error denies."""
    visible_flags = _results_fn("visible_flags", "release")
    if visible_flags is not None:
        try:
            raw = visible_flags(exam, user) or {}
            return {f: bool(raw.get(f)) for f in FLAGS}
        except Exception:
            return {f: False for f in FLAGS}
    scores = exam.scores_released_at is not None
    solutions = exam.solutions_released_at is not None
    return {
        "scores": scores,
        "breakdown": scores,
        "ranks": scores,
        "cohort": scores,
        "responses": solutions,
        "answers": solutions,
        "solutions": solutions,
    }


def require_flags(flags: dict, *needed: str, any_of: bool = False) -> None:
    ok = any(flags.get(f) for f in needed) if any_of else all(flags.get(f) for f in needed)
    if not ok:
        raise forbidden(
            "results_not_released",
            "These results have not been released yet.",
            {"required": list(needed), "any_of": any_of},
        )


# --- rows --------------------------------------------------------------------------------------------------


@dataclass
class Row:
    key: str
    section_id: str
    subsection_id: str
    position: int
    status: str
    counted: bool
    score: Fraction | None
    max: Fraction
    classification: str
    marked: bool
    payload: object
    stored_seconds: int
    details: dict = field(default_factory=dict)

    @property
    def graded(self) -> bool:
        return self.status == "graded"

    @property
    def summed(self) -> bool:
        """Counts toward marks and the maximum (graded, and not beaten by a best-of rule)."""
        return self.status == "graded" and self.counted

    @property
    def attempted(self) -> bool:
        return self.graded and self.classification != "unanswered"


def to_row(r: QuestionResult) -> Row:
    status = getattr(r, "status", "graded") or "graded"
    score_exact = getattr(r, "score_exact", "") or ""
    maximum = parse_number((r.details or {}).get("max_exact") or str(r.max_score))
    return Row(
        key=r.question_key,
        section_id=r.section_id,
        subsection_id=r.subsection_id or "",
        position=r.position,
        status=status,
        counted=bool(getattr(r, "counted", True)),
        score=parse_number(score_exact) if (status == "graded" and score_exact) else None,
        max=maximum,
        classification=r.classification or "",
        marked=bool(r.marked_for_review),
        payload=r.response_payload,
        stored_seconds=r.time_spent_seconds or 0,
        details=r.details or {},
    )


def load_rows(attempt_ids) -> dict:
    """attempt id -> rows in paper order, one query."""
    out: dict = defaultdict(list)
    for r in QuestionResult.objects.filter(attempt_id__in=list(attempt_ids)).order_by("attempt_id", "position"):
        out[r.attempt_id].append(to_row(r))
    return out


def totals_of(rows: list[Row]) -> tuple[Fraction, Fraction]:
    marks = sum((r.score for r in rows if r.summed), Fraction(0))
    maximum = sum((r.max for r in rows if r.summed), Fraction(0))
    return marks, maximum


# --- attempts -------------------------------------------------------------------------------------------------


def submitted_student_attempt(user, attempt_id) -> Attempt:
    attempt = get_student_attempt(user, attempt_id)  # someone else's id is a 404
    if attempt.status == AttemptStatus.IN_PROGRESS:
        attempt = get_student_attempt(user, ensure_finalized(attempt).pk)
    if attempt.status != AttemptStatus.SUBMITTED:
        raise conflict("not_submitted", "This attempt has not been submitted yet.")
    return attempt


def attempt_end(attempt: Attempt) -> datetime:
    return attempt.submitted_at or attempt.last_activity_at or attempt.started_at


def windows_of(attempt: Attempt) -> dict:
    out = {}
    for w in attempt.section_windows or []:
        a, b = parse_datetime(w.get("starts_at") or ""), parse_datetime(w.get("ends_at") or "")
        if a and b:
            out[w["section_id"]] = (a, b)
    return out


def load_events(attempt: Attempt) -> tuple[list[tl.TEvent], bool]:
    """Timeline-relevant events of one attempt, capped (returns events, truncated)."""
    limit = cfg("max_events_per_attempt")
    rows = list(
        AttemptEvent.objects.filter(attempt=attempt, kind__in=tl.TIMELINE_KINDS)
        .order_by("server_ts", "id")
        .values_list("id", "kind", "question_key", "server_ts", "payload")[: limit + 1]
    )
    return tl.to_tevents(rows[:limit]), len(rows) > limit


def timeline_for(attempt: Attempt, events: list[tl.TEvent] | None = None) -> dict:
    if events is None:
        events, truncated = load_events(attempt)
    else:
        truncated = False
    meta = section_of_question(attempt.ordering) if attempt.ordering else {}
    result = tl.build_timeline(
        start=attempt.started_at,
        end=attempt_end(attempt),
        events=events,
        question_sections={k: v[0] for k, v in meta.items()},
        windows=windows_of(attempt),
        question_order=sequence_of(attempt.ordering) if attempt.ordering else None,
    )
    result["events_truncated"] = truncated
    return result


def compact_timelines(attempts: list[Attempt]) -> dict:
    """attempt id -> ``{"telemetry", "viewing": {key: seconds}, "totals"}`` for many attempts.

    Events are read in one query per chunk of attempts (never per attempt). When more than
    ``max_cohort_timelines`` attempts are requested, returns ``{}`` and callers fall back to the
    stored per-question time."""
    if not attempts or len(attempts) > cfg("max_cohort_timelines"):
        return {}
    limit = cfg("max_events_per_attempt")
    out: dict = {}
    for i in range(0, len(attempts), 100):
        chunk = attempts[i : i + 100]
        by_attempt: dict = defaultdict(list)
        counts: dict = defaultdict(int)
        for row in (
            AttemptEvent.objects.filter(attempt_id__in=[a.pk for a in chunk], kind__in=tl.TIMELINE_KINDS)
            .order_by("attempt_id", "server_ts", "id")
            .values_list("id", "kind", "question_key", "server_ts", "payload", "attempt_id")
            .iterator(chunk_size=2000)
        ):
            if counts[row[5]] < limit:
                counts[row[5]] += 1
                by_attempt[row[5]].append(row[:5])
        for a in chunk:
            t = timeline_for(a, tl.to_tevents(by_attempt.get(a.pk, [])))
            out[a.pk] = {
                "telemetry": t["telemetry"],
                "viewing": {q["question_key"]: q["viewing_seconds"] for q in t["questions"]},
                "totals": t["totals"],
            }
    return out


# --- cohort ------------------------------------------------------------------------------------------------------


def ranked_attempts_for(exam) -> list[Attempt]:
    """One submitted, graded attempt per student (the one that counts for ranks and cohorts).

    ``apps.results.services.ranked_attempts(exam)`` decides when it exists; otherwise the V1
    rule (a single attempt per student)."""
    ranked_attempts = _results_fn("ranked_attempts", "ranking")
    if ranked_attempts is not None:
        items = list(ranked_attempts(exam))
        if items and not isinstance(items[0], Attempt):
            ids = [getattr(i, "pk", i) if not isinstance(i, tuple) else i[0] for i in items]
            by_id = {a.pk: a for a in Attempt.objects.filter(pk__in=ids)}
            items = [by_id[i] for i in ids if i in by_id]
        return [a for a in items if a.status == AttemptStatus.SUBMITTED]
    qs = Attempt.objects.filter(exam=exam, status=AttemptStatus.SUBMITTED, graded_at__isnull=False).order_by("started_at", "pk")
    seen: dict = {}
    for a in qs:
        seen.setdefault(a.user_id, a)
    return list(seen.values())


def completeness(exam, now: datetime) -> dict:
    """Why a cohort figure may still change: future starters, running attempts, retakes, grading."""
    from apps.exams.models import ExamStatus

    reasons = []
    in_progress = Attempt.objects.filter(exam=exam, status=AttemptStatus.IN_PROGRESS).count()
    if in_progress:
        reasons.append({"code": "attempts_in_progress", "count": in_progress, "message": f"{in_progress} attempt(s) are still in progress."})
    snapshot = exam.published_version.snapshot if exam.published_version else {}
    if exam.status != ExamStatus.CLOSED and exam.published_version is not None:
        latest = exam.latest_start_at
        closes = exam.closes_at
        if (latest is None or now <= latest) and (closes is None or now < closes):
            reasons.append({"code": "start_still_possible", "message": "The examination can still be started, so more participants may join."})
    policy = (snapshot.get("policies") or {}).get("attempts") or {}
    max_attempts = policy.get("max_attempts", 1)
    if exam.status != ExamStatus.CLOSED and (max_attempts is None or (isinstance(max_attempts, int) and max_attempts > 1)):
        if max_attempts is None:
            reasons.append({"code": "retakes_unlimited", "message": "Retakes are unlimited while the examination is open."})
        else:
            per_user = defaultdict(int)
            for uid in Attempt.objects.filter(exam=exam, status=AttemptStatus.SUBMITTED).values_list("user_id", flat=True):
                per_user[uid] += 1
            remaining = sum(1 for n in per_user.values() if n < max_attempts)
            if remaining:
                reasons.append({"code": "retakes_remaining", "count": remaining, "message": f"{remaining} student(s) may still retake."})
    ungraded = Attempt.objects.filter(exam=exam, status=AttemptStatus.SUBMITTED, graded_at__isnull=True).count()
    try:
        from apps.results.models import AttemptGrading

        ungraded += AttemptGrading.objects.filter(attempt__exam=exam).exclude(status="graded").count()
    except Exception:
        pass
    if ungraded:
        reasons.append({"code": "grading_unresolved", "count": ungraded, "message": "Some attempts are not graded yet."})
    return {"complete": not reasons, "reasons": reasons}
