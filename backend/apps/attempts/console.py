"""
Serialisers for the student examination console (ARCHITECTURE §8).

Everything a student receives passes through ``student_view`` first, so answer
keys, solutions and grading parameters cannot leak from here.
"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta

from apps.exams.policies import effective_policy
from apps.exams.snapshot import build_paper, student_view

from . import delivery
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
        "number": attempt.number,
        "extra_seconds": attempt.extra_seconds,
        "paused": attempt.paused_at is not None,
        "paused_at": _iso(attempt.paused_at),
        "paused_total_seconds": attempt.paused_total_seconds,
    }


def clock_now(attempt: Attempt, now: datetime) -> datetime:
    """The attempt's own clock: frozen at the instant of an exceptional pause."""
    return attempt.paused_at or now


def warning_milestones(attempt: Attempt, policies: dict) -> list[dict]:
    """Warnings the console should raise, as absolute instants (halfway, final minutes, extra milestones)."""
    deadline = attempt.deadline_at
    if deadline is None:
        return []
    w = policies.get("warnings") or {}
    found: dict[str, dict] = {}

    def add(kind: str, at: datetime, minutes: float) -> None:
        if at > attempt.started_at:
            found.setdefault(at.isoformat(), {"kind": kind, "at": at.isoformat(), "minutes_remaining": round(minutes, 2)})

    if w.get("halfway", True):
        half = (deadline - attempt.started_at) / 2
        add("halfway", attempt.started_at + half, half.total_seconds() / 60)
    final = w.get("final_minutes", 5)
    if final:
        add("final", deadline - timedelta(minutes=final), final)
        if final > 1:
            add("final_minute", deadline - timedelta(minutes=1), 1)
    for minutes in w.get("milestones_minutes", []):
        add("milestone", deadline - timedelta(minutes=minutes), minutes)
    return sorted(found.values(), key=lambda m: m["at"])


def _node_policy_block(policies: dict, section_settings: dict, sub_settings: dict | None, answered: int | None) -> dict:
    eff = effective_policy(policies, section_settings, sub_settings).as_dict()
    own = (sub_settings if sub_settings is not None else section_settings) or {}
    limit = own.get("response_limit")
    eff["response_limit"] = {**limit, "answered": answered} if limit else None
    return eff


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
    clock = clock_now(attempt, now)
    states = {sid: "finished" for sid in ctx.section_ids} if submitted else nav_rules.section_states(ctx, clock)
    rows = {r.question_key: r for r in attempt.responses.all()}
    keys_by_node = delivery.node_keys(attempt.ordering)

    def answered_in(node_id: str) -> int:
        return sum(1 for k in keys_by_node.get(node_id, []) if rows.get(k) is not None and rows[k].payload is not None)

    for section in paper["sections"]:
        sid = section["id"]
        window = ctx.windows.get(sid)
        section["window"] = {"starts_at": window[0].isoformat(), "ends_at": window[1].isoformat()} if window else None
        section["state"] = states[sid]
        s_settings = ctx.section_settings.get(sid) or {}
        section["choice"] = bool(ctx.choice and sid in ctx.choice["section_ids"])
        section["policy"] = _node_policy_block(snapshot["policies"], s_settings, None, answered_in(sid))
        for sub in section["subsections"]:
            sub["policy"] = _node_policy_block(snapshot["policies"], s_settings, ctx.sub_settings.get(sub["id"]) or {}, answered_in(sub["id"]))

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

    nav = nav_rules.nav_view(ctx, clock)
    if submitted:
        nav["accessible_question_keys"] = []
        nav["current_question"] = None
    nav["read_only_question_keys"] = [k for k in paper["sequence"] if nav_rules.is_read_only(ctx, k)] if not submitted else []
    integrity = dict(snapshot["policies"]["integrity"])
    integrity["violation_count"] = attempt.violation_count
    timers = {}
    for key in paper["sequence"]:
        state = nav_rules.timer_state(ctx, key, clock)
        if state:
            timers[key] = state
    response_limits = [
        {"node_id": nid, "count": own["response_limit"]["count"], "mode": own["response_limit"]["mode"], "answered": answered_in(nid)}
        for nid, own in [*ctx.section_settings.items(), *ctx.sub_settings.items()]
        if own.get("response_limit") and nid in keys_by_node
    ]
    choice = None
    if ctx.choice:
        titles = {s["id"]: s["title"] for s in snapshot["sections"]}
        choice = {
            "choose": ctx.choice["choose"],
            "sections": [{"id": sid, "title": titles.get(sid, "")} for sid in ctx.choice["section_ids"]],
            "selected": delivery.selected_sections(attempt) or None,
            "pending": not (ctx.selected) and not submitted,
        }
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
        "question_timers": timers,
        "response_limits": response_limits,
        "choice": choice,
        "warnings": {**snapshot["policies"]["warnings"], "milestones": warning_milestones(attempt, snapshot["policies"])},
    }


def build_clock(attempt: Attempt, now: datetime) -> dict:
    snapshot = attempt.exam_version.snapshot
    ctx = nav_rules.build_context(attempt, snapshot)
    submitted = attempt.status == AttemptStatus.SUBMITTED
    clock = clock_now(attempt, now)
    states = {sid: "finished" for sid in ctx.section_ids} if submitted else nav_rules.section_states(ctx, clock)
    return {
        "server_now": now.isoformat(),
        "deadline_at": _iso(attempt.deadline_at),
        "status": attempt.status,
        "section_windows": attempt.section_windows,
        "current_section_id": None if submitted else nav_rules.active_section_id(ctx, clock),
        "section_states": states,
        "paused": attempt.paused_at is not None,
        "paused_at": _iso(attempt.paused_at),
        "extra_seconds": attempt.extra_seconds,
    }
