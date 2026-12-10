"""
Navigation rules (ARCHITECTURE §6), enforced on every server write.

All functions are pure: they take the attempt's stored ordering, navigation
state, section windows and the policy block, plus ``now``. They never touch
the database, which keeps the rules easy to read and to test.

Section states reported to the console
--------------------------------------
``active``          the student may work in it now
``upcoming``        not yet reachable (sectional: window not started; sequential: not reached yet)
``finished``        the student finished it (``finish-section``)
``locked``          sectional window ended without being finished
``choice_pending``  a choice section while the student has not selected sections yet
``not_selected``    a choice section the student did not select (normally pruned from the paper)

Hierarchical policies
---------------------
The effective navigation of a *question* is the exam mode overridden by its
section's ``navigation`` and then its subsection's (``apps.exams.policies.
effective_policy``). Exam ``sequential_sections`` governs *sections*; at question
level it behaves like ``free``.

* ``free``          any question of an accessible section
* ``forward_only``  questions before the furthest one reached (in the exam, or
                    inside the overriding node) are locked
* ``sequential``    no skipping ahead (one question beyond the furthest reached
                    is allowed), but earlier questions may be revisited

Question-level lock (forward-only): a question whose index is before the
furthest-reached index can no longer be entered or changed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from apps.common.errors import ApiError, forbidden
from apps.exams.policies import EffectivePolicy, effective_policy

from .delivery import SELECTION_KEY
from .ordering import section_of_question, sequence_of
from .timing import windows_by_section


@dataclass
class NavContext:
    ordering: dict
    mode: str  # free | sequential_sections | forward_only (exam level)
    sectional: bool
    windows: dict  # section_id -> (start, end)
    nav: dict  # stored nav_state
    policies: dict = field(default_factory=dict)  # exam policies (snapshot)
    section_settings: dict = field(default_factory=dict)
    sub_settings: dict = field(default_factory=dict)
    sequence: list[str] = field(init=False)
    index: dict[str, int] = field(init=False)
    meta: dict[str, tuple[str, str | None]] = field(init=False)
    section_ids: list[str] = field(init=False)
    _policy_cache: dict = field(init=False, default_factory=dict)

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

    @property
    def choice(self) -> dict | None:
        return self.policies.get("section_choice") or None

    @property
    def selected(self) -> list[str] | None:
        chosen = self.nav.get(SELECTION_KEY)
        return list(chosen) if chosen else None

    @property
    def early_finish(self) -> bool:
        return (self.policies.get("sections") or {}).get("early_finish", True)

    # -- per-question effective policy ---------------------------------------------------------

    def policy(self, qkey: str) -> EffectivePolicy:
        cached = self._policy_cache.get(qkey)
        if cached is None:
            section_id, sub_id = self.meta[qkey]
            cached = effective_policy(
                self.policies, self.section_settings.get(section_id), self.sub_settings.get(sub_id) if sub_id else None
            )
            self._policy_cache[qkey] = cached
        return cached

    def nav_source(self, qkey: str) -> str | None:
        """Node id that overrides navigation for this question (None = exam level)."""
        pol = self.policy(qkey)
        section_id, sub_id = self.meta[qkey]
        if pol.navigation_source == "subsection":
            return sub_id
        if pol.navigation_source == "section":
            return section_id
        return None

    def node_start(self, node_id: str) -> int:
        indexes = [self.index[k] for k, (sid, sub) in self.meta.items() if node_id in (sid, sub)]
        return min(indexes) if indexes else 0

    def frontier(self, qkey: str) -> int | None:
        """Furthest index reached in the scope that governs ``qkey``'s navigation."""
        source = self.nav_source(qkey)
        if source is None:
            return self.furthest
        stored = (self.nav.get("node_furthest") or {}).get(source)
        return int(stored) if stored is not None else None


def build_context(attempt, snapshot: dict) -> NavContext:
    sections = snapshot.get("sections", [])
    return NavContext(
        ordering=attempt.ordering,
        mode=snapshot["policies"]["navigation"]["mode"],
        sectional=bool(snapshot["timing"].get("sectional_timing")),
        windows=windows_by_section(attempt.section_windows or []),
        nav=attempt.nav_state or {},
        policies=snapshot["policies"],
        section_settings={s["id"]: s.get("settings") or {} for s in sections},
        sub_settings={sub["id"]: sub.get("settings") or {} for s in sections for sub in s.get("subsections", [])},
    )


# --- Section state --------------------------------------------------------------------


def section_states(ctx: NavContext, now: datetime) -> dict[str, str]:
    finished = set(ctx.finished)
    choice_ids = set(ctx.choice["section_ids"]) if ctx.choice else set()
    selected = ctx.selected
    states: dict[str, str] = {}

    def choice_state(sid: str) -> str | None:
        if sid not in choice_ids:
            return None
        if selected is None:
            return "choice_pending"
        return None if sid in selected else "not_selected"

    if ctx.sectional:
        for sid in ctx.section_ids:
            start, end = ctx.windows[sid]
            if choice_state(sid):
                states[sid] = choice_state(sid)
            elif sid in finished:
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
            if choice_state(sid):
                states[sid] = choice_state(sid)
            elif sid in finished:
                states[sid] = "finished"
            elif not active_found:
                states[sid] = "active"
                active_found = True
            else:
                states[sid] = "upcoming"
        return states
    for sid in ctx.section_ids:
        states[sid] = choice_state(sid) or ("finished" if sid in finished else "active")
    return states


def question_lock(ctx: NavContext, qkey: str, write: bool = False) -> str | None:
    """Question-level navigation block: ``"behind"`` (forward-only), ``"ahead"`` (sequential) or None.
    In a sequential node a question can be *entered* one step beyond the furthest reached, but only
    *written* once it has been entered."""
    mode = ctx.policy(qkey).navigation
    idx = ctx.index[qkey]
    if mode == "forward_only":
        frontier = ctx.frontier(qkey)
        if frontier is None:
            frontier = ctx.node_start(ctx.nav_source(qkey))
        return "behind" if idx < frontier else None
    if mode == "sequential":
        frontier = ctx.frontier(qkey)
        if frontier is None:
            frontier = ctx.node_start(ctx.nav_source(qkey)) - 1
        return "ahead" if idx > frontier + (0 if write else 1) else None
    return None


def accessible_keys(ctx: NavContext, now: datetime) -> list[str]:
    states = section_states(ctx, now)
    return [k for k in ctx.sequence if states[ctx.meta[k][0]] == "active" and question_lock(ctx, k) is None]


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


# --- Per-question timers ------------------------------------------------------------------------


def timer_used(ctx: NavContext, qkey: str, now: datetime) -> float:
    """Seconds spent on ``qkey`` (closed intervals plus the open one)."""
    used = float((ctx.nav.get("qtime") or {}).get(qkey, 0))
    since = ctx.nav.get("open_since")
    if since and ctx.nav.get("open_question") == qkey:
        from django.utils.dateparse import parse_datetime

        start = parse_datetime(since)
        if start is not None and now > start:
            used += (now - start).total_seconds()
    return used


def timer_state(ctx: NavContext, qkey: str, now: datetime) -> dict | None:
    limit = ctx.policy(qkey).question_timer_seconds
    if not limit:
        return None
    used = timer_used(ctx, qkey, now)
    return {
        "limit_seconds": limit,
        "used_seconds": int(used),
        "remaining_seconds": max(0, int(limit - used + 0.999)) if used < limit else 0,
        "expired": used >= limit,
    }


# --- Rule checks (raise ApiError) --------------------------------------------------------


def _section_block(ctx: NavContext, qkey: str, now: datetime) -> ApiError | None:
    sid = ctx.meta[qkey][0]
    state = section_states(ctx, now)[sid]
    if state == "active":
        return None
    if state in ("choice_pending", "not_selected"):
        message = (
            "Select your sections before answering questions in this part."
            if state == "choice_pending"
            else "You did not select this section."
        )
        return forbidden("section_not_selected", message, {"section_id": sid, "state": state})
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
    lock = question_lock(ctx, qkey, write=True)
    if lock == "behind":
        raise forbidden("question_locked", "This examination only allows moving forward; this question is locked.")
    if lock == "ahead":
        raise forbidden("navigation_forbidden", "Questions in this part must be taken in order.")
    if response_locked:
        raise forbidden("question_locked", "This answer was committed and can no longer be changed.")


def check_navigate(ctx: NavContext, qkey: str, now: datetime) -> None:
    blocked = _section_block(ctx, qkey, now)
    if blocked:
        raise blocked
    lock = question_lock(ctx, qkey)
    if lock == "behind":
        raise forbidden("navigation_forbidden", "This examination only allows moving forward.")
    if lock == "ahead":
        raise forbidden("navigation_forbidden", "Questions in this part must be taken in order.")


def is_read_only(ctx: NavContext, qkey: str) -> bool:
    """``read_only_revisit``: a question the student has left (navigated away from) is view-only."""
    return ctx.policy(qkey).read_only_revisit and qkey in (ctx.nav.get("left") or [])


def check_read_only(ctx: NavContext, qkey: str) -> None:
    if is_read_only(ctx, qkey):
        raise forbidden(
            "read_only_revisit",
            "You have moved on from this question; it can be viewed but not changed.",
            {"question_key": qkey},
        )


def check_finish_section(ctx: NavContext, section_id: str, now: datetime) -> str:
    """Validate ``finish-section``. Returns ``"already"`` for an idempotent repeat, else ``"ok"``."""
    if section_id not in ctx.section_ids:
        raise ApiError("validation_error", "Unknown section.", 400)
    if not ctx.sectional and ctx.mode != "sequential_sections":
        raise forbidden(
            "navigation_forbidden",
            "This examination does not lock sections; there is nothing to finish.",
        )
    if ctx.sectional and not ctx.early_finish:
        raise forbidden(
            "early_finish_disabled",
            "Sections of this examination end only when their time is up.",
            {"section_id": section_id},
        )
    state = section_states(ctx, now)[section_id]
    if state == "finished":
        return "already"
    if state == "active":
        return "ok"
    if state == "locked":
        raise forbidden("section_locked", "The time for this section has already ended.", {"section_id": section_id})
    raise forbidden("navigation_forbidden", "Only the current section can be finished.", {"section_id": section_id})
