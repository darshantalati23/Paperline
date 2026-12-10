"""
Student catalogue and the pre-start information page.

Visibility rule (kept deliberately simple): every *published* examination is
listed. A *closed* examination is listed only if the student has an attempt in
it, or it had already opened (``start_from`` is unset or not after the closing
time) - an examination that was closed before it ever opened is not shown.

``availability`` per examination for this student:

=============  ===========================================================
in_progress    the student has an attempt that is still running
completed      the student submitted an attempt
available      no attempt, and the student could start right now
upcoming       no attempt, the start window has not opened yet
missed         no attempt, the start window has passed (or not enough time is left)
closed         no attempt, and an administrator closed the examination
=============  ===========================================================
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from fractions import Fraction

from apps.common import clock
from apps.common.errors import not_found
from apps.exams.models import Exam, ExamStatus
from apps.grading.numbers import display_score, fraction_to_str, parse_number

from .models import Attempt, AttemptStatus
from .services import ensure_finalized
from .timing import Timing, decide_start, explain_timing, parse_timing


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _schedule(t: Timing) -> dict:
    return {"start_from": _iso(t.start_from), "start_until": _iso(t.start_until), "ends_at": _iso(t.ends_at)}


def availability(exam: Exam, t: Timing, attempt: Attempt | None, now: datetime) -> str:
    if attempt is not None:
        return "completed" if attempt.status == AttemptStatus.SUBMITTED else "in_progress"
    if exam.status == ExamStatus.CLOSED:
        return "closed"
    decision = decide_start(t, now)
    if decision.allowed:
        return "available"
    return "upcoming" if decision.code == "not_open_yet" else "missed"


def _visible(exam: Exam, t: Timing, attempt: Attempt | None) -> bool:
    if exam.status == ExamStatus.PUBLISHED:
        return True
    if exam.status != ExamStatus.CLOSED:
        return False
    if attempt is not None:
        return True
    return t.start_from is None or exam.closed_at is None or t.start_from <= exam.closed_at


def _release(exam: Exam) -> dict:
    return {"scores_released": exam.scores_released_at is not None, "solutions_released": exam.solutions_released_at is not None}


def list_catalogue(user) -> dict:
    now = clock.now()
    attempts = {a.exam_id: a for a in Attempt.objects.filter(user=user)}
    # Lazy expiry so a student never sees a stale "in progress" for a finished attempt.
    for exam_id, attempt in list(attempts.items()):
        if attempt.status == AttemptStatus.IN_PROGRESS:
            attempts[exam_id] = ensure_finalized(attempt)
    exams = Exam.objects.filter(status__in=[ExamStatus.PUBLISHED, ExamStatus.CLOSED]).select_related("published_version")
    rows = []
    for exam in exams:
        if exam.published_version is None:
            continue
        snapshot = exam.published_version.snapshot
        t = parse_timing(snapshot)
        attempt = attempts.get(exam.pk)
        if not _visible(exam, t, attempt):
            continue
        avail = availability(exam, t, attempt, now)
        rows.append(
            {
                "id": str(exam.pk),
                "title": exam.title,
                "description": exam.description,
                "question_count": snapshot["totals"]["question_count"],
                "max_score": snapshot["totals"]["max_score"],
                "max_score_display": display_score(snapshot["totals"]["max_score"]),
                "duration_seconds": t.duration_seconds,
                "timing_mode": t.mode,
                "sectional_timing": t.sectional,
                "schedule": _schedule(t),
                "availability": avail,
                "attempt": {"id": str(attempt.pk), "status": attempt.status} if attempt else None,
                "results": _release(exam),
            }
        )
    rows.sort(key=lambda r: (r["schedule"]["start_from"] or "9999", r["title"]))
    groups = {name: [r["id"] for r in rows if r["availability"] == name]
              for name in ("available", "upcoming", "in_progress", "completed", "missed", "closed")}
    return {"server_now": now.isoformat(), "exams": rows, "groups": groups}


def _marking_counts(questions: list[dict]) -> list[dict]:
    counts = Counter(q["marking_summary"] for q in questions)
    return [{"summary": s, "count": n} for s, n in counts.most_common()]


def _sum_max(questions: list[dict]) -> Fraction:
    return sum((parse_number(q["max_score"]) for q in questions), Fraction(0))


def exam_detail(user, exam_id) -> dict:
    """Pre-start information, built from the published snapshot (never the draft).

    Answer keys, solutions and grading parameters are never included: only the
    student-safe ``marking_summary`` strings."""
    exam = Exam.objects.select_related("published_version").filter(pk=exam_id).first()
    attempt = Attempt.objects.filter(exam_id=exam_id, user=user).first() if exam else None
    if exam is None or exam.published_version is None or exam.status not in (ExamStatus.PUBLISHED, ExamStatus.CLOSED):
        raise not_found("Examination not found.")
    snapshot = exam.published_version.snapshot
    t = parse_timing(snapshot)
    if not _visible(exam, t, attempt):
        raise not_found("Examination not found.")
    now = clock.now()
    if attempt is not None and attempt.status == AttemptStatus.IN_PROGRESS:
        attempt = ensure_finalized(attempt)
    questions = snapshot["questions"]

    def describe(keys: list[str]) -> dict:
        qs = [questions[k] for k in keys]
        return {
            "question_count": len(qs),
            "max_score": fraction_to_str(_sum_max(qs)),
            "max_score_display": display_score(_sum_max(qs)),
            "marking": _marking_counts(qs),
        }

    sections = []
    all_questions = list(questions.values())
    for s in snapshot["sections"]:
        section_keys = list(s["items"]) + [k for sub in s["subsections"] for k in sub["items"]]
        subsections = [
            {"id": sub["id"], "title": sub["title"], "instructions_md": sub["instructions_md"], **describe(sub["items"])}
            for sub in s["subsections"]
        ]
        sections.append(
            {
                "id": s["id"],
                "title": s["title"],
                "instructions_md": s["instructions_md"],
                "duration_seconds": s.get("duration_seconds"),
                **describe(section_keys),
                "subsections": subsections,
            }
        )

    policies = snapshot["policies"]
    nav = policies["navigation"]
    integ = policies["integrity"]
    nav_text = {
        "free": "You can move freely between all questions that are currently open.",
        "sequential_sections": "Sections are taken in order. Moving to the next section locks the previous one for good.",
        "forward_only": "You can only move forward. Questions you have moved past are locked.",
    }[nav["mode"]]
    if nav["lock_on_commit"]:
        nav_text += " 'Save & Next' commits your answer; a committed answer cannot be changed."
    integ_text = (
        f"Switching away from the examination tab is recorded. You may do this {integ['tab_switch_limit']} time(s); "
        + ("the examination is submitted automatically if you exceed that."
           if integ["on_exceed"] == "auto_submit" else "exceeding it is logged and reported to the administrators.")
        + " Paperline records browser events only; it does not use your camera or microphone."
    )

    if attempt is not None:
        blocked = None
        can_start = attempt.status == AttemptStatus.IN_PROGRESS  # resuming is always allowed
    elif exam.status == ExamStatus.CLOSED:
        blocked, can_start = {"code": "exam_closed", "message": "This examination has been closed."}, False
    else:
        decision = decide_start(t, now)
        can_start = decision.allowed
        blocked = None if decision.allowed else {"code": decision.code, "message": decision.message}
    if attempt is not None and attempt.status == AttemptStatus.SUBMITTED:
        blocked = {"code": "already_submitted", "message": "You have already completed this examination."}

    return {
        "server_now": now.isoformat(),
        "id": str(exam.pk),
        "title": snapshot["exam"]["title"],
        "description": snapshot["exam"]["description"],
        "instructions_md": snapshot["exam"]["instructions_md"],
        "availability": availability(exam, t, attempt, now),
        "totals": {
            "question_count": snapshot["totals"]["question_count"],
            "max_score": snapshot["totals"]["max_score"],
            "max_score_display": display_score(snapshot["totals"]["max_score"]),
        },
        "marking": _marking_counts(all_questions),
        "sections": sections,
        "timing": {
            "mode": t.mode,
            "duration_seconds": t.duration_seconds,
            "sectional": t.sectional,
            **_schedule(t),
            "explanation": explain_timing(t),
        },
        "navigation": {"mode": nav["mode"], "lock_on_commit": nav["lock_on_commit"], "explanation": nav_text},
        "integrity": {**integ, "explanation": integ_text},
        "warnings": policies["warnings"],
        "calculator": policies["calculator"],
        "attempt": {"id": str(attempt.pk), "status": attempt.status} if attempt else None,
        "can_start": can_start,
        "start_blocked_reason": blocked,
        "results": _release(exam),
    }
