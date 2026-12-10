"""
Typed examination policies stored in ``Exam.policies`` (JSON).

Pydantic models give us three things from one definition:
  * validation of admin input (unknown keys are rejected),
  * defaults for omitted keys,
  * a JSON Schema used by the ZIP specification (``exam.json`` → ``policies``).

Timing lives in real columns on ``Exam`` (they are queried and indexed);
everything else that shapes an attempt lives here.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NavigationPolicy(_Strict):
    """How a student may move through the paper (enforced by the server)."""

    # free                 – any question of any currently accessible section
    # sequential_sections  – sections in order; leaving a section locks it
    # forward_only         – questions in order; earlier questions cannot be revisited
    mode: Literal["free", "sequential_sections", "forward_only"] = "free"
    # When true, "Save & Next" commits the answer and it can no longer be changed.
    lock_on_commit: bool = False


class ShufflePolicy(_Strict):
    """Per-attempt randomisation, generated and persisted at attempt start."""

    sections: bool = False  # not allowed together with sectional timing
    subsections: bool = False
    questions: bool = False  # passage groups move as one block; pinned items stay
    options: bool = False  # questions may opt out (Question.shuffle_options = False)


class IntegrityPolicy(_Strict):
    # Number of tab-switch (hidden page) events permitted before the policy action.
    tab_switch_limit: int = Field(default=3, ge=0, le=100)
    # log         – record and warn only
    # auto_submit – submit the attempt when the limit is exceeded
    on_exceed: Literal["log", "auto_submit"] = "log"
    # Hidden periods separated by less than this much visible time are merged
    # into one event (debounces flickering visibility changes).
    debounce_ms: int = Field(default=1500, ge=0, le=60_000)


class WarningPolicy(_Strict):
    halfway: bool = True
    # Warn when this many minutes remain (0 disables). A one-minute warning is
    # always shown when final_minutes >= 1.
    final_minutes: int = Field(default=5, ge=0, le=60)


class ExamPolicies(_Strict):
    navigation: NavigationPolicy = NavigationPolicy()
    shuffle: ShufflePolicy = ShufflePolicy()
    integrity: IntegrityPolicy = IntegrityPolicy()
    warnings: WarningPolicy = WarningPolicy()
    calculator: Literal["none", "basic", "scientific"] = "none"


def normalise_policies(raw: dict | None) -> dict:
    """Validate and fill defaults. Raises ``pydantic.ValidationError`` on bad input."""
    return ExamPolicies.model_validate(raw or {}).model_dump()
