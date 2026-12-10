"""
Serialisers for the student examination console (ARCHITECTURE §8).

Everything a student receives passes through ``student_view`` first, so answer
keys, solutions and grading parameters cannot leak from here.
"""

from __future__ import annotations

import secrets
from datetime import datetime

from apps.exams.snapshot import build_paper, student_view

from . import navigation as nav_rules
from .models import Attempt, AttemptStatus


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def attempt_block(attempt: Attempt) -> dict:
    return {
        "id": str(attempt.pk),
        "status": attempt.status,
        "started_at": _iso(attempt.started_at),
        "deadline_at": _iso(attempt.deadline_at),
        "submitted_at": _iso(attempt.submitted_at),
        "submit_reason": attempt.submit_reason,
        "receipt_code": attempt.receipt_code,
        "violation_count": attempt.violation_count,
    }


def _withhold(question: dict) -> dict:
    """Replace a question's content while its sectional window has not opened."""
    return {
        "key": question["key"],
        "number": question["number"],
        "type": question["type"],
        "content_md": "",
        "definition": {},
        "marking_summary": question["marking_summary"],
        "max_score": question["max_score"],
        "min_score": question["min_score"],
        "group_id": None,
        "section_id": question["section_id"],
        "subsection_id": question["subsection_id"],
        "withheld": True,
    }


def build_console_state(attempt: Attempt, session_header: str | None, now: datetime) -> dict:
    snapshot = attempt.exam_version.snapshot
    view = student_view(snapshot)
    paper = build_paper(view, attempt.ordering)
    ctx = nav_rules.build_context(attempt, snapshot)
    submitted = attempt.status == AttemptStatus.SUBMITTED
    states = {sid: "finished" for sid in ctx.section_ids} if submitted else nav_rules.section_states(ctx, now)

    for section in paper["sections"]:
        sid = section["id"]
        window = ctx.windows.get(sid)
        section["window"] = {"starts_at": window[0].isoformat(), "ends_at": window[1].isoformat()} if window else None
        section["state"] = states[sid]

    # Sectional timing: the content of a section that has not opened yet is not sent
    # (the student must not preview later sections). The console refetches the
    # attempt when the next window starts.
    if ctx.sectional and not submitted:
        withheld_sections = {sid for sid, st in states.items() if st == "upcoming"}
        if withheld_sections:
            kept_groups = set()
            for key, q in list(paper["questions"].items()):
                if q["section_id"] in withheld_sections:
                    paper["questions"][key] = _withhold(q)
                elif q.get("group_id"):
                    kept_groups.add(q["group_id"])
            paper["groups"] = {gid: g for gid, g in paper["groups"].items() if gid in kept_groups}

    rows = {r.question_key: r for r in attempt.responses.all()}
    responses = {}
    for key in paper["sequence"]:
        r = rows.get(key)
        responses[key] = {
            "payload": r.payload if r else None,
            "marked_for_review": r.marked_for_review if r else False,
            "visited": r.visited if r else False,
            "locked": r.locked if r else False,
            "revision": r.revision if r else 0,
        }

    nav = nav_rules.nav_view(ctx, now)
    if submitted:
        nav["accessible_question_keys"] = []
        nav["current_question"] = None
    integrity = dict(snapshot["policies"]["integrity"])
    integrity["violation_count"] = attempt.violation_count
    return {
        "server_now": now.isoformat(),
        "attempt": attempt_block(attempt),
        "exam": {
            "id": snapshot["exam"]["id"],
            "title": snapshot["exam"]["title"],
            "instructions_md": snapshot["exam"]["instructions_md"],
            "policies": snapshot["policies"],
            "timing": snapshot["timing"],
        },
        "paper": paper,
        "responses": responses,
        "nav": nav,
        "session": {"is_current": bool(session_header) and secrets.compare_digest(session_header, attempt.session_token)},
        "integrity": integrity,
    }


def build_clock(attempt: Attempt, now: datetime) -> dict:
    snapshot = attempt.exam_version.snapshot
    ctx = nav_rules.build_context(attempt, snapshot)
    submitted = attempt.status == AttemptStatus.SUBMITTED
    states = {sid: "finished" for sid in ctx.section_ids} if submitted else nav_rules.section_states(ctx, now)
    return {
        "server_now": now.isoformat(),
        "deadline_at": _iso(attempt.deadline_at),
        "status": attempt.status,
        "section_windows": attempt.section_windows,
        "current_section_id": None if submitted else nav_rules.active_section_id(ctx, now),
        "section_states": states,
    }
