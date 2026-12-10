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

from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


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
    # After leaving a question it can be viewed but no longer changed
    # (403 ``read_only_revisit``). Section/subsection settings may override it.
    read_only_revisit: bool = False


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
    # Full-screen expectation reported to the console: off | prompt (asked, not enforced) | required.
    fullscreen: Literal["off", "prompt", "required"] = "off"


class WarningPolicy(_Strict):
    halfway: bool = True
    # Warn when this many minutes remain (0 disables). A one-minute warning is
    # always shown when final_minutes >= 1.
    final_minutes: int = Field(default=5, ge=0, le=60)
    # Extra "N minutes left" warnings (distinct, 1-600 each, at most 10).
    milestones_minutes: list[Annotated[int, Field(ge=1, le=600)]] = Field(default_factory=list, max_length=10)

    @field_validator("milestones_minutes")
    @classmethod
    def _unique_sorted(cls, value: list[int]) -> list[int]:
        if len(set(value)) != len(value):
            raise ValueError("milestones_minutes must not repeat a value")
        return sorted(value, reverse=True)


class AttemptsPolicy(_Strict):
    """Retakes. ``max_attempts`` null = unlimited (practice). ``ranking`` is read by results/analytics only."""

    max_attempts: int | None = Field(default=1, ge=1, le=1000)
    ranking: Literal["first", "latest", "highest"] = "first"
    cooldown_minutes: int = Field(default=0, ge=0, le=525_600)


class SectionsPolicy(_Strict):
    # false: ``finish-section`` is refused (sectional timing only; the window decides).
    early_finish: bool = True
    # forfeit (V1) | carry_forward (individual-start sectional exams: the next
    # window opens immediately and keeps its original end).
    unused_time: Literal["forfeit", "carry_forward"] = "forfeit"


class SectionChoice(_Strict):
    """The student must select exactly ``choose`` of ``section_ids`` (final)."""

    choose: int = Field(ge=1, le=100)
    section_ids: list[str] = Field(min_length=2, max_length=100)

    @field_validator("section_ids")
    @classmethod
    def _distinct(cls, value: list[str]) -> list[str]:
        if len(set(value)) != len(value):
            raise ValueError("section_ids must be distinct")
        return value

    @model_validator(mode="after")
    def _k_within(self):
        if self.choose > len(self.section_ids):
            raise ValueError("choose cannot exceed the number of choice sections")
        return self


class ExamPolicies(_Strict):
    navigation: NavigationPolicy = NavigationPolicy()
    shuffle: ShufflePolicy = ShufflePolicy()
    integrity: IntegrityPolicy = IntegrityPolicy()
    warnings: WarningPolicy = WarningPolicy()
    calculator: Literal["none", "basic", "scientific"] = "none"
    attempts: AttemptsPolicy = AttemptsPolicy()
    sections: SectionsPolicy = SectionsPolicy()
    # Seconds allowed per question (null = no per-question limit). Nodes may override.
    question_timer_seconds: int | None = Field(default=None, ge=5, le=7200)
    section_choice: SectionChoice | None = None


def normalise_policies(raw: dict | None) -> dict:
    """Validate and fill defaults. Raises ``pydantic.ValidationError`` on bad input."""
    return ExamPolicies.model_validate(raw or {}).model_dump()


# --- Node (section / subsection) policies --------------------------------------------------
#
# ``SectionNode.settings`` holds only what the node overrides; an absent key
# inherits from the parent (subsection -> section -> exam).


class ResponseLimit(_Strict):
    count: int = Field(ge=1, le=1000)
    # limit   - at most ``count`` answered questions in the node (409 response_limit_reached)
    # best_of - any number may be answered; only the best ``count`` scores count (grading time)
    mode: Literal["limit", "best_of"] = "limit"


class PoolPolicy(_Strict):
    draw: int = Field(ge=1, le=1000)


class NodePolicies(_Strict):
    shuffle: bool | None = None  # None = inherit the exam shuffle flags
    # Legacy V1 spelling of ``shuffle`` (``{"questions": false}``); folded into ``shuffle``.
    questions: bool | None = None
    # free | sequential (no skipping ahead, revisits allowed) | forward_only (no going back)
    navigation: Literal["free", "sequential", "forward_only"] | None = None
    read_only_revisit: bool | None = None
    # null/absent inherits; 0 = no limit (cancels an exam-level timer)
    question_timer_seconds: int | None = Field(default=None, ge=0, le=7200)
    response_limit: ResponseLimit | None = None
    pool: PoolPolicy | None = None


def normalise_node_policies(raw: dict | None) -> dict:
    """Validate node settings and return only the keys that are set. Raises ``ValidationError``."""
    model = NodePolicies.model_validate(raw or {})
    data = model.model_dump(exclude_none=True)
    legacy = data.pop("questions", None)
    if legacy is not None and "shuffle" not in data:
        data["shuffle"] = legacy
    return data


def safe_node_policies(raw: dict | None) -> dict:
    """``normalise_node_policies`` that falls back to the raw dict (used for preview of broken drafts)."""
    try:
        return normalise_node_policies(raw)
    except Exception:
        return dict(raw or {})


@dataclass(frozen=True)
class EffectivePolicy:
    """What applies to the questions of one node after inheritance (document precedence:
    subsection overrides section overrides exam)."""

    navigation: str  # free | sequential | forward_only (question level)
    navigation_source: str  # exam | section | subsection
    read_only_revisit: bool
    question_timer_seconds: int | None
    shuffle_questions: bool
    shuffle_subsections: bool

    def as_dict(self) -> dict:
        return {
            "navigation": self.navigation,
            "navigation_source": self.navigation_source,
            "read_only_revisit": self.read_only_revisit,
            "question_timer_seconds": self.question_timer_seconds,
            "shuffle_questions": self.shuffle_questions,
        }


_EXAM_NAV_TO_QUESTION = {"free": "free", "sequential_sections": "free", "forward_only": "forward_only"}


def effective_policy(exam_policies: dict, section: dict | None = None, subsection: dict | None = None) -> EffectivePolicy:
    """Resolve the policy for a question in ``subsection`` of ``section`` (either settings dict may be None)."""
    nav = (exam_policies.get("navigation") or {})
    shuffle = (exam_policies.get("shuffle") or {})
    navigation = _EXAM_NAV_TO_QUESTION.get(nav.get("mode", "free"), "free")
    source = "exam"
    read_only = bool(nav.get("read_only_revisit", False))
    timer = exam_policies.get("question_timer_seconds") or None
    shuffle_q = bool(shuffle.get("questions", False))
    shuffle_sub = bool(shuffle.get("subsections", False))
    for level, settings in (("section", section), ("subsection", subsection)):
        if not settings:
            continue
        if settings.get("navigation") is not None:
            navigation, source = settings["navigation"], level
        if settings.get("read_only_revisit") is not None:
            read_only = bool(settings["read_only_revisit"])
        if settings.get("question_timer_seconds") is not None:
            timer = settings["question_timer_seconds"] or None
        flag = settings.get("shuffle", settings.get("questions"))
        if flag is not None:
            shuffle_q = bool(flag)
            if level == "section":
                shuffle_sub = bool(flag)
    return EffectivePolicy(navigation, source, read_only, timer, shuffle_q, shuffle_sub)
