"""
Runtime timing decisions for attempts.

``apps.exams.timing_rules`` validates a *configuration* and derives the
schedule; this module answers the per-student questions at run time and must
agree with ARCHITECTURE §6:

* may this student start now, and if not, why not (``decide_start``)
* what is the attempt deadline and the sectional windows (``plan_attempt``)

Everything is read from the **published snapshot** (``snapshot["timing"]``),
never from the mutable draft columns on ``Exam``. Functions are pure: the
caller supplies ``now`` (from ``apps.common.clock``) so they are trivial to
test.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from django.utils.dateparse import parse_datetime


def _dt(value: str | None) -> datetime | None:
    return parse_datetime(value) if value else None


@dataclass(frozen=True)
class Timing:
    mode: str
    duration_seconds: int | None
    opens_at: datetime | None
    closes_at: datetime | None
    late_entry_seconds: int | None
    latest_start_at: datetime | None
    allow_shortened_attempts: bool
    sectional: bool
    start_from: datetime | None
    start_until: datetime | None
    ends_at: datetime | None

    @property
    def duration(self) -> timedelta:
        return timedelta(seconds=self.duration_seconds or 0)


def parse_timing(snapshot: dict) -> Timing:
    t = snapshot["timing"]
    return Timing(
        mode=t["mode"],
        duration_seconds=t.get("effective_duration_seconds") or t.get("duration_seconds"),
        opens_at=_dt(t.get("opens_at")),
        closes_at=_dt(t.get("closes_at")),
        late_entry_seconds=t.get("late_entry_seconds"),
        latest_start_at=_dt(t.get("latest_start_at")),
        allow_shortened_attempts=bool(t.get("allow_shortened_attempts")),
        sectional=bool(t.get("sectional_timing")),
        start_from=_dt(t.get("start_from")),
        start_until=_dt(t.get("start_until")),
        ends_at=_dt(t.get("ends_at")),
    )


# --- Start eligibility ---------------------------------------------------------------


@dataclass(frozen=True)
class StartDecision:
    allowed: bool
    code: str = ""  # not_open_yet | late_entry_closed | insufficient_time | window_closed
    message: str = ""


_OK = StartDecision(True)


def _blocked(code: str, message: str) -> StartDecision:
    return StartDecision(False, code, message)


def decide_start(t: Timing, now: datetime) -> StartDecision:
    """May a student with no attempt yet begin at ``now``? (table in ARCHITECTURE §6)"""
    if t.opens_at and now < t.opens_at:
        return _blocked("not_open_yet", "This examination has not opened yet.")

    if t.mode == "global":
        # opens_at <= now <= opens_at + late_entry   (late_entry 0 = only at the start instant)
        if t.start_until and now > t.start_until:
            return _blocked(
                "late_entry_closed",
                "The examination has started and late entry is closed."
                if t.late_entry_seconds
                else "The examination has started; this examination does not allow late entry.",
            )
        return _OK

    if t.mode == "window":
        if t.closes_at and now >= t.closes_at:
            return _blocked("window_closed", "The examination window has closed.")
        if not t.allow_shortened_attempts and t.closes_at and now + t.duration > t.closes_at:
            return _blocked(
                "insufficient_time",
                "There is not enough time left in the window to complete a full-length attempt.",
            )
        return _OK

    if t.mode == "individual":
        if t.latest_start_at and now > t.latest_start_at:
            return _blocked("window_closed", "The latest permitted start time has passed.")
        return _OK

    # untimed
    if t.closes_at and now >= t.closes_at:
        return _blocked("window_closed", "This examination is closed.")
    return _OK


# --- Deadlines and section windows -----------------------------------------------------


@dataclass(frozen=True)
class AttemptPlan:
    deadline_at: datetime | None
    section_windows: list[dict]  # [{"section_id", "starts_at", "ends_at"}] ISO strings; [] unless sectional


def plan_attempt(snapshot: dict, t: Timing, started_at: datetime) -> AttemptPlan:
    """Deadline and sectional windows for an attempt starting at ``started_at``.

    Sectional windows are fixed once: from ``opens_at`` in global mode (so a
    latecomer joins mid-way and has already lost earlier sections) and from the
    attempt start otherwise. The deadline is the end of the last window.
    """
    windows: list[dict] = []
    if t.sectional:
        anchor = t.opens_at if t.mode == "global" and t.opens_at else started_at
        cursor = anchor
        for section in snapshot["sections"]:
            end = cursor + timedelta(seconds=section.get("duration_seconds") or 0)
            windows.append({"section_id": section["id"], "starts_at": cursor.isoformat(), "ends_at": end.isoformat()})
            cursor = end
        deadline = cursor
    elif t.mode == "global":
        deadline = (t.opens_at or started_at) + t.duration
    elif t.mode == "untimed":
        deadline = t.closes_at
    else:
        deadline = started_at + t.duration
    if t.mode == "window" and t.closes_at and deadline is not None:
        deadline = min(deadline, t.closes_at)  # shortened attempts end with the window
    return AttemptPlan(deadline, windows)


def windows_by_section(section_windows: list[dict]) -> dict[str, tuple[datetime, datetime]]:
    return {w["section_id"]: (parse_datetime(w["starts_at"]), parse_datetime(w["ends_at"])) for w in section_windows}


# --- Student-facing wording -------------------------------------------------------------


def _fmt_duration(seconds: int | None) -> str:
    if not seconds:
        return "no fixed duration"
    hours, rem = divmod(seconds, 3600)
    minutes = rem // 60
    parts = []
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if minutes or not hours:
        parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    return " ".join(parts)


def explain_timing(t: Timing) -> str:
    """Plain-language description shown on the pre-start page."""
    dur = _fmt_duration(t.duration_seconds)
    if t.mode == "global":
        late = (
            f"You may join up to {_fmt_duration(t.late_entry_seconds)} after the start, but the clock does not stop for latecomers."
            if t.late_entry_seconds
            else "You must start at the opening time; late entry is not allowed."
        )
        text = f"Everyone starts together and the examination lasts {dur} from the opening time. {late}"
    elif t.mode == "window":
        text = f"You have {dur} from the moment you start, within the availability window."
        if t.allow_shortened_attempts:
            text += " If you start late, your attempt ends when the window closes and may be shorter."
        else:
            text += " You can only start if the full duration fits before the window closes."
    elif t.mode == "individual":
        text = f"You have {dur} from the moment you start. The latest permitted start time applies."
    else:
        text = "This is an untimed practice examination."
        if t.closes_at:
            text += " It closes at the time shown."
    if t.sectional:
        text += (
            " Each section has its own fixed time window; when a window ends the section locks, and unused"
            " time does not carry over to the next section. You may finish a section early."
        )
    return text
