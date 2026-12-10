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

from . import delivery
from .models import Attempt, AttemptStatus
from .ordering import generate_ordering
from .services import attempts_policy, ensure_finalized, retake_block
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


def _history(attempts: list[Attempt]) -> list[dict]:
    return [
        {
            "id": str(a.pk), "number": a.number, "status": a.status, "started_at": _iso(a.started_at),
            "submitted_at": _iso(a.submitted_at), "submit_reason": a.submit_reason,
        }
        for a in sorted(attempts, key=lambda a: a.number)
    ]


def attempts_block(exam: Exam, snapshot: dict, t: Timing, attempts: list[Attempt], now: datetime) -> dict:
    """Retake information for one student: used / remaining, cooldown, can_retake, history."""
    policy = attempts_policy(snapshot)
    used = len(attempts)
    maximum = policy["max_attempts"]
    latest = max(attempts, key=lambda a: a.number) if attempts else None
    block = None
    can_retake = False
    if latest is not None and latest.status == AttemptStatus.SUBMITTED:
        found = retake_block(exam, snapshot, latest, now)
        if found is None:
            decision = decide_start(t, now)
            if not decision.allowed:
                found = (decision.code, decision.message, {})
        if found is None:
            can_retake = True
        else:
            block = {"code": found[0], "message": found[1], **({"details": found[2]} if found[2] else {})}
    return {
        "used": used,
        "max": maximum,
        "remaining": None if maximum is None else max(0, maximum - used),
        "cooldown_minutes": policy["cooldown_minutes"],
        "ranking": policy["ranking"],
        "can_retake": can_retake,
        "retake_blocked_reason": block,
        "history": _history(attempts),
    }


def _attempts_for(user) -> dict:
    grouped: dict = {}
    for a in Attempt.objects.filter(user=user).order_by("number"):
        grouped.setdefault(a.exam_id, []).append(a)
    return grouped


def _current(attempts: list[Attempt]) -> Attempt | None:
    """The running attempt if any, otherwise the latest."""
    if not attempts:
        return None
    running = [a for a in attempts if a.status == AttemptStatus.IN_PROGRESS]
    return running[-1] if running else max(attempts, key=lambda a: a.number)


def _release(exam: Exam) -> dict:
    return {"scores_released": exam.scores_released_at is not None, "solutions_released": exam.solutions_released_at is not None}


def list_catalogue(user) -> dict:
    now = clock.now()
    grouped = _attempts_for(user)
    # Lazy expiry so a student never sees a stale "in progress" for a finished attempt.
    for exam_id, rows in grouped.items():
        grouped[exam_id] = [ensure_finalized(a) if a.status == AttemptStatus.IN_PROGRESS else a for a in rows]
    attempts = {exam_id: _current(rows) for exam_id, rows in grouped.items()}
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
                "question_count": snapshot["totals"].get("delivered_question_count", snapshot["totals"]["question_count"]),
                "max_score": snapshot["totals"].get("delivered_max_score", snapshot["totals"]["max_score"]),
                "max_score_display": display_score(snapshot["totals"].get("delivered_max_score", snapshot["totals"]["max_score"])),
                "duration_seconds": t.duration_seconds,
                "timing_mode": t.mode,
                "sectional_timing": t.sectional,
                "schedule": _schedule(t),
                "availability": avail,
                "attempt": {"id": str(attempt.pk), "status": attempt.status, "number": attempt.number} if attempt else None,
                "attempts": attempts_block(exam, snapshot, t, grouped.get(exam.pk, []), now),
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
    student-safe ``marking_summary`` strings. Counts and marks describe what an
    attempt *delivers* (pools, optional questions and choice sections applied)."""
    exam = Exam.objects.select_related("published_version").filter(pk=exam_id).first()
    rows = list(Attempt.objects.filter(exam_id=exam_id, user=user).order_by("number")) if exam else []
    if exam is None or exam.published_version is None or exam.status not in (ExamStatus.PUBLISHED, ExamStatus.CLOSED):
        raise not_found("Examination not found.")
    snapshot = exam.published_version.snapshot
    t = parse_timing(snapshot)
    rows = [ensure_finalized(a) if a.status == AttemptStatus.IN_PROGRESS else a for a in rows]
    attempt = _current(rows)
    if not _visible(exam, t, attempt):
        raise not_found("Examination not found.")
    now = clock.now()
    questions = snapshot["questions"]
    # What one attempt delivers (deterministic stand-in seed; marks are equal by validation).
    delivered_order = generate_ordering(snapshot, seed="summary")
    delivered_nodes = delivery.node_keys(delivered_order)

    def describe(node_id: str) -> dict:
        qs = [questions[k] for k in delivered_nodes.get(node_id, [])]
        return {
            "question_count": len(qs),
            "max_score": fraction_to_str(_sum_max(qs)),
            "max_score_display": display_score(_sum_max(qs)),
            "marking": _marking_counts(qs),
        }

    choice = snapshot["policies"].get("section_choice")
    sections = []
    for s in snapshot["sections"]:
        subsections = [
            {"id": sub["id"], "title": sub["title"], "instructions_md": sub["instructions_md"], **describe(sub["id"]),
             "response_limit": (sub.get("settings") or {}).get("response_limit"),
             "navigation": (sub.get("settings") or {}).get("navigation")}
            for sub in s["subsections"]
        ]
        settings = s.get("settings") or {}
        sections.append(
            {
                "id": s["id"],
                "title": s["title"],
                "instructions_md": s["instructions_md"],
                "duration_seconds": s.get("duration_seconds"),
                **describe(s["id"]),
                "response_limit": settings.get("response_limit"),
                "navigation": settings.get("navigation"),
                "choice": bool(choice and s["id"] in choice["section_ids"]),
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
    if nav.get("read_only_revisit"):
        nav_text += " Once you leave a question you can view it again but not change it."
    integ_text = (
        f"Switching away from the examination tab is recorded. You may do this {integ['tab_switch_limit']} time(s); "
        + ("the examination is submitted automatically if you exceed that."
           if integ["on_exceed"] == "auto_submit" else "exceeding it is logged and reported to the administrators.")
        + " Paperline records browser events only; it does not use your camera or microphone."
    )

    attempts = attempts_block(exam, snapshot, t, rows, now)
    latest = max(rows, key=lambda a: a.number) if rows else None
    if attempt is not None and attempt.status == AttemptStatus.IN_PROGRESS:
        blocked, can_start = None, True  # resuming is always allowed
    elif latest is None:
        if exam.status == ExamStatus.CLOSED:
            blocked, can_start = {"code": "exam_closed", "message": "This examination has been closed."}, False
        else:
            decision = decide_start(t, now)
            can_start = decision.allowed
            blocked = None if decision.allowed else {"code": decision.code, "message": decision.message}
    else:
        can_start = attempts["can_retake"]
        blocked = attempts["retake_blocked_reason"]
        if blocked is not None:
            blocked = {k: v for k, v in blocked.items() if k != "details"} | ({"details": blocked["details"]} if "details" in blocked else {})

    totals = snapshot["totals"]
    delivered_max = totals.get("delivered_max_score", totals["max_score"])
    return {
        "server_now": now.isoformat(),
        "id": str(exam.pk),
        "title": snapshot["exam"]["title"],
        "description": snapshot["exam"]["description"],
        "instructions_md": snapshot["exam"]["instructions_md"],
        "availability": availability(exam, t, attempt, now),
        "totals": {
            "question_count": totals.get("delivered_question_count", totals["question_count"]),
            "max_score": delivered_max,
            "max_score_display": display_score(delivered_max),
        },
        "bank_question_count": totals["question_count"],
        "marking": _marking_counts([questions[k] for k in delivery.delivered_keys_of(snapshot, delivered_order)]),
        "sections": sections,
        "timing": {
            "mode": t.mode,
            "duration_seconds": t.duration_seconds,
            "sectional": t.sectional,
            **_schedule(t),
            "hard_close": t.hard_close,
            "explanation": explain_timing(t),
        },
        "navigation": {
            "mode": nav["mode"], "lock_on_commit": nav["lock_on_commit"],
            "read_only_revisit": nav.get("read_only_revisit", False), "explanation": nav_text,
        },
        "integrity": {**integ, "explanation": integ_text},
        "warnings": policies["warnings"],
        "calculator": policies["calculator"],
        "section_rules": policies.get("sections"),
        "question_timer_seconds": policies.get("question_timer_seconds"),
        "section_choice": (
            {"choose": choice["choose"], "section_ids": choice["section_ids"]} if choice else None
        ),
        "attempts": attempts,
        "attempt": {"id": str(attempt.pk), "status": attempt.status, "number": attempt.number} if attempt else None,
        "can_start": can_start,
        "start_blocked_reason": blocked,
        "results": _release(exam),
    }
