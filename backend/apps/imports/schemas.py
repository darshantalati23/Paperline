"""
Pydantic models for every JSON file of the Paperline ZIP format (v1.0) and for
the commit request.

These models are the single machine-readable definition of the format. They
are used for three things:

* validating uploaded archives (``validate.py``),
* generating the JSON Schemas published in ``docs/schemas`` and served by
  ``GET /api/admin/imports/schemas`` (and embedded in the AI prompt),
* validating the ``commit`` payload.

Every model forbids unknown keys, so a typo such as ``"anwser_key"`` is
reported instead of silently ignored.

Question ``definition`` / ``answer_key`` documents are deliberately typed as
plain objects here: their shape depends on ``type`` and is validated by
``apps.grading.api`` (the same code that guards the question bank).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

from apps.exams.policies import ExamPolicies
from apps.grading.api import QUESTION_TYPES

FORMAT_NAME = "paperline-exam"
FORMAT_VERSION = "1.0"

ID_PATTERN = r"^[A-Za-z0-9_.:-]{1,100}$"
PRESET_KEY_PATTERN = r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$"
PRESET_REF_PATTERN = r"^[a-z0-9]+(?:[-_][a-z0-9]+)*@[0-9]+$"

StableId = Annotated[str, StringConstraints(pattern=ID_PATTERN)]
PresetKey = Annotated[str, StringConstraints(pattern=PRESET_KEY_PATTERN, max_length=64)]
PresetRef = Annotated[str, StringConstraints(pattern=PRESET_REF_PATTERN, max_length=80)]
Order = Annotated[int, Field(ge=0, le=100_000, description="Position among siblings; unique per parent.")]
Minutes = Annotated[float, Field(gt=0, le=1440)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- exam.json ---------------------------------------------------------------


class TimingSpec(_Strict):
    """Exam timing. Semantics per mode are defined in docs/ARCHITECTURE.md section 6.

    Incomplete timing (for example ``window`` without dates) is accepted by the
    import - it becomes a warning - because dates are usually set in the
    builder; the draft cannot be *published* until the timing is coherent.
    """

    mode: Literal["untimed", "global", "window", "individual"]
    duration_minutes: Minutes | None = None
    opens_at: AwareDatetime | None = Field(default=None, description="ISO 8601 with a UTC offset.")
    closes_at: AwareDatetime | None = None
    late_entry_minutes: Annotated[float, Field(ge=0, le=1440)] | None = None
    latest_start_at: AwareDatetime | None = None
    allow_shortened_attempts: bool = False
    sectional_timing: bool = False


class ExamFile(_Strict):
    format: Literal["paperline-exam"]
    format_version: Annotated[str, StringConstraints(pattern=r"^[0-9]+\.[0-9]+$")]
    id: StableId
    title: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    description: Annotated[str, StringConstraints(max_length=5000)] = ""
    timing: TimingSpec
    policies: ExamPolicies = ExamPolicies()


# --- presets.json -------------------------------------------------------------


class PresetEntry(_Strict):
    """A grading preset *version* shipped with the archive.

    ``strategy`` and ``params`` are validated by ``grading.api.validate_strategy_params``.
    """

    key: PresetKey
    version: Annotated[int, Field(ge=1, le=100_000)]
    name: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    description: Annotated[str, StringConstraints(max_length=2000)] = ""
    strategy: Annotated[str, StringConstraints(min_length=1, max_length=64)]
    params: dict[str, Any]


class PresetsFile(_Strict):
    presets: Annotated[list[PresetEntry], Field(max_length=200)]


# --- section / subsection / group ------------------------------------------------


class SectionFile(_Strict):
    id: StableId
    title: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    order: Order
    duration_minutes: Minutes | None = Field(
        default=None, description="Only used when exam timing.sectional_timing is true."
    )
    settings: dict[str, bool] = Field(default_factory=dict, description='Per-node switches, e.g. {"shuffle": false}.')


class SubsectionFile(_Strict):
    id: StableId
    title: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    order: Order
    settings: dict[str, bool] = Field(default_factory=dict)


class GroupFile(_Strict):
    """A shared passage / data-interpretation stem. The passage text is ``passage.md``."""

    id: StableId
    title: Annotated[str, StringConstraints(max_length=200)] = ""
    order: Order


# --- question.json -------------------------------------------------------------------

QuestionTypeName = Literal[QUESTION_TYPES]  # type: ignore[valid-type]


class QuestionFile(_Strict):
    id: StableId
    order: Order
    type: QuestionTypeName
    title: Annotated[str, StringConstraints(max_length=200)] = ""
    preset: PresetRef = Field(description="Grading preset version, e.g. 'mcq-4-1@1'.")
    params_override: dict[str, Any] | None = Field(
        default=None, description="Shallow override of the preset's params for this question."
    )
    definition: dict[str, Any] = Field(description="Student-visible structure; shape depends on 'type'.")
    answer_key: dict[str, Any] = Field(description="Typed answer key; shape depends on 'type'.")
    difficulty: Literal["", "easy", "medium", "hard"] = ""
    topics: Annotated[list[Annotated[str, StringConstraints(min_length=1, max_length=60)]], Field(max_length=20)] = (
        Field(default_factory=list)
    )
    estimated_time_seconds: Annotated[int, Field(ge=0, le=36_000)] | None = None
    shuffle_options: bool = True
    pin_position: bool = False


# --- commit request ----------------------------------------------------------------------


class NodeDecision(_Strict):
    """What to do with an archive section / subsection when merging.

    ``create``   - create it as a new section (or subsection under the mapped parent);
    ``existing`` - place its questions in the existing node ``node_id`` of the target exam;
    ``skip``     - do not import it or anything inside it.
    """

    action: Literal["create", "existing", "skip"] = "create"
    node_id: UUID | None = None


class PlacementDecision(_Strict):
    """Per question (or whole passage group) override of the container's decision.

    ``position`` is the 0-based index among the *existing* items of the target
    node before the import; omitted means "append". Archive order is kept
    among items that share a position.
    """

    action: Literal["default", "existing", "skip"] = "default"
    node_id: UUID | None = None
    position: Annotated[int, Field(ge=0)] | None = None


class CommitRequest(_Strict):
    mode: Literal["new_exam", "merge"]
    target_exam_id: UUID | None = Field(default=None, description="Required for mode 'merge' (a draft exam).")
    title: Annotated[str, StringConstraints(min_length=1, max_length=200)] | None = Field(
        default=None, description="Optional title override for mode 'new_exam'."
    )
    preset_resolutions: dict[str, str] = Field(
        default_factory=dict,
        description="For each conflicting preset 'key@version': 'use_existing' or 'import_as:<new-key>'.",
    )
    duplicates: dict[str, Literal["skip", "copy", "use_existing"]] = Field(
        default_factory=dict,
        description="For each archive question id that already exists in the bank (same external_id).",
    )
    nodes: dict[str, NodeDecision] = Field(default_factory=dict, description="Merge mode: archive node id -> decision.")
    placements: dict[str, PlacementDecision] = Field(
        default_factory=dict, description="Merge mode: archive question or group id -> placement override."
    )


# Registry used by the schema endpoint, the management command and the AI prompt.
SCHEMA_MODELS: dict[str, type[BaseModel]] = {
    "exam": ExamFile,
    "presets": PresetsFile,
    "section": SectionFile,
    "subsection": SubsectionFile,
    "group": GroupFile,
    "question": QuestionFile,
    "commit-request": CommitRequest,
}


def json_schemas() -> dict[str, dict]:
    """JSON Schema (draft 2020-12) for each document, keyed by short name."""
    out: dict[str, dict] = {}
    for name, model in SCHEMA_MODELS.items():
        schema = model.model_json_schema()
        schema = {"$schema": "https://json-schema.org/draft/2020-12/schema", **schema}
        out[name] = schema
    return out
