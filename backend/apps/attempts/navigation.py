"""
Navigation rules (ARCHITECTURE §6), enforced on every server write.

All functions are pure: they take the attempt's stored ordering, navigation
state, section windows and the policy block, plus ``now``. They never touch
the database, which keeps the rules easy to read and to test.

Section states reported to the console
--------------------------------------
``active``    the student may work in it now
``upcoming``  not yet reachable (sectional: window not started; sequential: not reached yet)
``finished``  the student finished it (``finish-section``)
``locked``    sectional window ended without being finished

Question-level lock (forward-only): a question whose index is before the
furthest-reached index can no longer be entered or changed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from apps.common.errors import ApiError, forbidden

from .ordering import section_of_question, sequence_of
from .timing import windows_by_section


@dataclass
class NavContext:
    ordering: dict
    mode: str  # free | sequential_sections | forward_only
    sectional: bool
    windows: dict  # section_id -> (start, end)
    nav: dict  # stored nav_state
    sequence: list[str] = field(init=False)
    index: dict[str, int] = field(init=False)
    meta: dict[str, tuple[str, str | None]] = field(init=False)
    section_ids: list[str] = field(init=False)

    def __post_init__(self) -> None:
        self.sequence = sequence_of(self.ordering)
        self.index = {k: i for i, k in enumerate(self.sequence)}
        self.meta = section_of_question(self.ordering)
        self.section_ids = [s["id"] for s in self.ordering["sections"]]

    @property
    def finished(self) -> list[str]:
        return list(self.nav.get("finished_sections", []))

    @property
    def furthest(self) -> int:
        return int(self.nav.get("furthest_index", 0))


def build_context(attempt, snapshot: dict) -> NavContext:
    return NavContext(
        ordering=attempt.ordering,
        mode=snapshot["policies"]["navigation"]["mode"],
        sectional=bool(snapshot["timing"].get("sectional_timing")),
        windows=windows_by_section(attempt.section_windows or []),
        nav=attempt.nav_state or {},
    )


# --- Section state --------------------------------------------------------------------


def section_states(ctx: NavContext, now: datetime) -> dict[str, str]:
    finished = set(ctx.finished)
    states: dict[str, str] = {}
    if ctx.sectional:
        for sid in ctx.section_ids:
            start, end = ctx.windows[sid]
            if sid in finished:
                states[sid] = "finished"
            elif now >= end:
                states[sid] = "locked"
            elif now < start:
                states[sid] = "upcoming"
            else:
                states[sid] = "active"
        return states
    if ctx.mode == "sequential_sections":
        active_found = False
        for sid in ctx.section_ids:
            if sid in finished:
                states[sid] = "finished"
            elif not active_found:
                states[sid] = "active"
                active_found = True
            else:
                states[sid] = "upcoming"
        return states
    return {sid: ("finished" if sid in finished else "active") for sid in ctx.section_ids}


def accessible_keys(ctx: NavContext, now: datetime) -> list[str]:
    states = section_states(ctx, now)
    keys = [k for k in ctx.sequence if states[ctx.meta[k][0]] == "active"]
    if ctx.mode == "forward_only":
        keys = [k for k in keys if ctx.index[k] >= ctx.furthest]
    return keys


def active_section_id(ctx: NavContext, now: datetime) -> str | None:
    for sid, state in section_states(ctx, now).items():
        if state == "active":
            return sid
    return None


def next_window_start(ctx: NavContext, now: datetime) -> datetime | None:
    """For sectional timing: when the next window opens (used while the student waits)."""
    if not ctx.sectional:
        return None
    upcoming = [start for start, _ in ctx.windows.values() if start > now]
    return min(upcoming) if upcoming else None


def effective_current(ctx: NavContext, now: datetime) -> str | None:
    """The stored current question if still accessible, otherwise the first accessible one."""
    accessible = accessible_keys(ctx, now)
    current = ctx.nav.get("current_question")
    if current in accessible:
        return current
    return accessible[0] if accessible else None


def nav_view(ctx: NavContext, now: datetime) -> dict:
    accessible = accessible_keys(ctx, now)
    view = {
        "current_question": effective_current(ctx, now),
        "furthest_index": ctx.furthest,
        "finished_sections": ctx.finished,
        "accessible_question_keys": accessible,
    }
    if not accessible:
        waiting = next_window_start(ctx, now)
        view["waiting_until"] = waiting.isoformat() if waiting else None
    return view


# --- Rule checks (raise ApiError) --------------------------------------------------------


def _section_block(ctx: NavContext, qkey: str, now: datetime) -> ApiError | None:
    sid = ctx.meta[qkey][0]
    state = section_states(ctx, now)[sid]
    if state == "active":
        return None
    messages = {
        "finished": "You have finished this section; it is locked.",
        "locked": "The time for this section has ended; it is locked.",
        "upcoming": "This section is not open yet.",
    }
    return forbidden("section_locked", messages[state], {"section_id": sid, "state": state})


def check_write(ctx: NavContext, qkey: str, response_locked: bool, now: datetime) -> None:
    """Raise if a write to ``qkey`` violates the navigation policy."""
    blocked = _section_block(ctx, qkey, now)
    if blocked:
        raise blocked
    if ctx.mode == "forward_only" and ctx.index[qkey] < ctx.furthest:
        raise forbidden("question_locked", "This examination only allows moving forward; this question is locked.")
    if response_locked:
        raise forbidden("question_locked", "This answer was committed and can no longer be changed.")


def check_navigate(ctx: NavContext, qkey: str, now: datetime) -> None:
    blocked = _section_block(ctx, qkey, now)
    if blocked:
        raise blocked
    if ctx.mode == "forward_only" and ctx.index[qkey] < ctx.furthest:
        raise forbidden("navigation_forbidden", "This examination only allows moving forward.")


def check_finish_section(ctx: NavContext, section_id: str, now: datetime) -> str:
    """Validate ``finish-section``. Returns ``"already"`` for an idempotent repeat, else ``"ok"``."""
    if section_id not in ctx.section_ids:
        raise ApiError("validation_error", "Unknown section.", 400)
    if not ctx.sectional and ctx.mode != "sequential_sections":
        raise forbidden(
            "navigation_forbidden",
            "This examination does not lock sections; there is nothing to finish.",
        )
    state = section_states(ctx, now)[section_id]
    if state == "finished":
        return "already"
    if state == "active":
        return "ok"
    if state == "locked":
        raise forbidden("section_locked", "The time for this section has already ended.", {"section_id": section_id})
    raise forbidden("navigation_forbidden", "Only the current section can be finished.", {"section_id": section_id})
