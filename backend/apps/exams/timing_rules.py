"""
Validation and derived values for examination timing configuration.

Semantics are defined in docs/ARCHITECTURE.md §6. This module answers two
questions about a configuration (it does not look at any attempt):

* ``validate_timing``  – is the combination of settings coherent?
* ``derive_schedule``  – when may attempts start, and when does the last
  possible attempt end? (Stored in the snapshot as ``timing.start_from``,
  ``timing.start_until`` and ``timing.ends_at``.)

Runtime decisions for a specific attempt (may this student start now, what is
their deadline, which section window is active) live in
``apps.attempts.timing`` and must agree with these rules.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from apps.grading.api import Issue

MIN_DURATION = 60  # seconds
MAX_DURATION = 24 * 3600


@dataclass
class TimingConfig:
    mode: str
    duration_seconds: int | None
    opens_at: datetime | None
    closes_at: datetime | None
    late_entry_seconds: int | None
    latest_start_at: datetime | None
    allow_shortened_attempts: bool
    sectional_timing: bool
    section_durations: list[int | None]  # top-level sections, in order
    shuffle_sections: bool = False

    @property
    def effective_duration(self) -> int | None:
        """Total duration; with sectional timing it is the sum of section durations."""
        if self.sectional_timing:
            if any(not d for d in self.section_durations):
                return None
            return sum(int(d) for d in self.section_durations)
        return self.duration_seconds


def config_from_exam(exam, sections) -> TimingConfig:
    policies = exam.policies or {}
    return TimingConfig(
        mode=exam.timing_mode,
        duration_seconds=exam.duration_seconds,
        opens_at=exam.opens_at,
        closes_at=exam.closes_at,
        late_entry_seconds=exam.late_entry_seconds,
        latest_start_at=exam.latest_start_at,
        allow_shortened_attempts=exam.allow_shortened_attempts,
        sectional_timing=exam.sectional_timing,
        section_durations=[s.duration_seconds for s in sections],
        shuffle_sections=bool(policies.get("shuffle", {}).get("sections")),
    )


def validate_timing(cfg: TimingConfig) -> list[Issue]:
    issues: list[Issue] = []

    def err(code: str, message: str, path: str = "timing") -> None:
        issues.append(Issue("error", code, message, path))

    duration = cfg.effective_duration

    if cfg.sectional_timing:
        if cfg.mode == "untimed":
            err("sectional_untimed", "Sectional timing needs a timed mode.")
        if any(not d for d in cfg.section_durations):
            err("section_duration_missing", "Every section needs a duration when sectional timing is on.", "sections")
        if cfg.shuffle_sections:
            err("sectional_shuffle", "Sections cannot be shuffled when they have their own time windows.", "policies.shuffle.sections")
        if cfg.mode == "window" and cfg.allow_shortened_attempts:
            err("sectional_shortened", "Shortened attempts are not supported with sectional timing.")
        if not cfg.section_durations:
            err("no_sections", "Add at least one section.", "sections")

    if cfg.mode != "untimed":
        if duration is None:
            err("duration_missing", "Set the examination duration.", "timing.duration_seconds")
        elif not MIN_DURATION <= duration <= MAX_DURATION:
            err("duration_range", "Duration must be between 1 minute and 24 hours.", "timing.duration_seconds")

    if cfg.mode == "global":
        if not cfg.opens_at:
            err("opens_at_missing", "A global examination needs a start time.", "timing.opens_at")
        late = cfg.late_entry_seconds or 0
        if duration and late >= duration:
            err("late_entry_too_long", "Late entry must end before the examination ends.", "timing.late_entry_seconds")
    elif cfg.mode == "window":
        if not cfg.opens_at or not cfg.closes_at:
            err("window_missing", "Set both the opening and the closing time.", "timing")
        elif cfg.closes_at <= cfg.opens_at:
            err("window_order", "The closing time must be after the opening time.", "timing.closes_at")
        elif duration and not cfg.allow_shortened_attempts and cfg.closes_at - cfg.opens_at < timedelta(seconds=duration):
            err(
                "window_too_short",
                "The window is shorter than the duration, so no one could start a full attempt. "
                "Lengthen the window or allow shortened attempts.",
                "timing",
            )
    elif cfg.mode == "individual":
        if not cfg.latest_start_at:
            err("latest_start_missing", "Set the latest permissible start time.", "timing.latest_start_at")
        elif cfg.opens_at and cfg.opens_at > cfg.latest_start_at:
            err("latest_start_order", "The latest start time must be after the opening time.", "timing.latest_start_at")
    elif cfg.mode == "untimed":
        if cfg.opens_at and cfg.closes_at and cfg.closes_at <= cfg.opens_at:
            err("window_order", "The closing time must be after the opening time.", "timing.closes_at")
    else:
        err("unknown_mode", f"Unknown timing mode '{cfg.mode}'.", "timing.mode")
    return issues


def derive_schedule(cfg: TimingConfig) -> dict:
    """Start window and the end of the last possible attempt (None = open-ended)."""
    duration = cfg.effective_duration
    dur = timedelta(seconds=duration or 0)
    start_from = cfg.opens_at
    start_until = None
    ends_at = None
    if cfg.mode == "global" and cfg.opens_at:
        start_until = cfg.opens_at + timedelta(seconds=cfg.late_entry_seconds or 0)
        ends_at = cfg.opens_at + dur
    elif cfg.mode == "window" and cfg.closes_at:
        start_until = cfg.closes_at if cfg.allow_shortened_attempts else cfg.closes_at - dur
        ends_at = cfg.closes_at
    elif cfg.mode == "individual" and cfg.latest_start_at:
        start_until = cfg.latest_start_at
        ends_at = cfg.latest_start_at + dur
    elif cfg.mode == "untimed":
        start_until = cfg.closes_at
        ends_at = cfg.closes_at
    return {
        "effective_duration_seconds": duration,
        "start_from": start_from.isoformat() if start_from else None,
        "start_until": start_until.isoformat() if start_until else None,
        "ends_at": ends_at.isoformat() if ends_at else None,
    }
