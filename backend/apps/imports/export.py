"""
Export an examination draft as a Paperline ZIP (format v1.1, see docs/ZIP-FORMAT.md).

The output is exactly what ``validate.py`` accepts, so ``export -> import
(new_exam) -> export`` yields equivalent content:

* ``asset:<uuid>`` references become ``assets/<name>`` with the image copied
  into the owning question or passage folder;
* stable ids are the stored ``external_id`` or, when missing, a generated one;
* only presets that are not built in are written to ``presets.json`` (built-in
  presets exist in every Paperline installation);
* folder names carry a number and a slug for humans - the ``order`` fields are
  authoritative;
* format 1.1 carries everything the builder knows: exam policies, node policies
  (``policies`` in section/subsection.json), ``variant_key`` and ``pin_position``
  of placements, verification state / source / note of questions, presets,
  passage groups, images and instructions.

Any exam may be exported, whatever its status: the draft tables always hold
the current authoring state.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime

from apps.common.errors import ApiError
from apps.common.markdown_refs import find_asset_ids, replace_asset_refs
from apps.exams.models import Exam, ExamItem, SectionNode
from apps.exams.policies import normalise_policies
from apps.questions.models import Asset, PassageGroup, Question

from .archive import build_zip
from .mdrefs import map_strings
from .schemas import FORMAT_NAME, FORMAT_VERSION, NODE_POLICY_KEYS

_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}


def slugify(text: str, fallback: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40].strip("-")
    return slug or fallback


def dumps(data: dict) -> str:
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _minutes(seconds: int | None) -> int | float | None:
    if seconds is None:
        return None
    return seconds // 60 if seconds % 60 == 0 else round(seconds / 60, 4)


def _iso(value: datetime | None) -> str | None:
    return value.astimezone(UTC).isoformat() if value else None


class _Unique:
    """Hands out ids that are unique within one kind."""

    def __init__(self) -> None:
        self.used: set[str] = set()

    def take(self, preferred: str) -> str:
        candidate, n = preferred, 2
        while candidate in self.used:
            candidate = f"{preferred[:90]}-{n}"
            n += 1
        self.used.add(candidate)
        return candidate


class _Packer:
    """Collects the images referenced from one folder's Markdown and renames the references."""

    def __init__(self, folder: str, files: dict, cache: dict[str, Asset]):
        self.folder = folder
        self.files = files
        self.cache = cache
        self.names: dict[str, str] = {}  # asset id -> file name in this folder

    def _name(self, asset: Asset) -> str:
        key = str(asset.id)
        if key in self.names:
            return self.names[key]
        ext = _EXT.get(asset.content_type, "png")
        stem = re.sub(r"\.[A-Za-z0-9]{2,5}$", "", asset.original_name or "")
        stem = re.sub(r"[^A-Za-z0-9._-]+", "-", stem).strip("-.")[:60] or "image"
        name, n = f"{stem}.{ext}", 2
        while name in self.names.values():
            name = f"{stem}-{n}.{ext}"
            n += 1
        self.names[key] = name
        data = _read_asset(asset)
        self.files[f"{self.folder}/assets/{name}"] = data
        return name

    def text(self, value: str) -> str:
        ids = find_asset_ids(value)
        if not ids:
            return value
        missing = [i for i in ids if i not in self.cache]
        if missing:
            for asset in Asset.objects.filter(pk__in=missing):
                self.cache[str(asset.id)] = asset
        mapping = {}
        for ident in ids:
            asset = self.cache.get(ident)
            if asset is None:
                raise ApiError(
                    "export_missing_asset",
                    f"'{self.folder}' references image {ident}, which no longer exists. Fix or remove the reference first.",
                    409,
                )
            mapping[ident] = f"assets/{self._name(asset)}"
        return replace_asset_refs(value, mapping)

    def doc(self, value):
        return map_strings(value, self.text)


def _read_asset(asset: Asset) -> bytes:
    try:
        with asset.file.open("rb") as handle:
            return handle.read()
    except (OSError, ValueError):
        raise ApiError("export_missing_asset", f"The file of image {asset.id} is missing from storage.", 409)


def export_exam(exam: Exam) -> bytes:
    return build_zip(export_files(exam))


def export_filename(exam: Exam) -> str:
    return f"{slugify(exam.title, 'exam')}.zip"


def export_files(exam: Exam) -> dict[str, bytes | str]:
    files: dict[str, bytes | str] = {}
    cache: dict[str, Asset] = {}
    items = list(
        ExamItem.objects.filter(exam=exam)
        .select_related("question__preset_version__preset", "question__group")
        .order_by("order")
    )
    by_node: dict = {}
    for item in items:
        by_node.setdefault(item.node_id, []).append(item)

    missing = [str(i.question_id) for i in items if i.question.preset_version_id is None]
    if missing:
        raise ApiError(
            "export_incomplete",
            "Every question needs a grading preset before the examination can be exported.",
            409,
            {"question_ids": missing},
        )

    ids = {k: _Unique() for k in ("section", "subsection", "group", "question")}
    presets: dict[str, dict] = {}

    # ---- exam level -----------------------------------------------------------------------------------
    timing = {
        "mode": exam.timing_mode,
        "duration_minutes": _minutes(exam.duration_seconds),
        "opens_at": _iso(exam.opens_at),
        "closes_at": _iso(exam.closes_at),
        "late_entry_minutes": _minutes(exam.late_entry_seconds),
        "latest_start_at": _iso(exam.latest_start_at),
        "allow_shortened_attempts": exam.allow_shortened_attempts,
        "sectional_timing": exam.sectional_timing,
    }
    files["exam.json"] = dumps(
        {
            "format": FORMAT_NAME,
            "format_version": FORMAT_VERSION,
            "id": str(exam.id),
            "title": exam.title,
            "description": exam.description,
            "timing": {k: v for k, v in timing.items() if v is not None},
            "policies": normalise_policies(exam.policies),
        }
    )
    if exam.instructions_md.strip():
        files["instructions.md"] = exam.instructions_md.strip("\n") + "\n"

    # ---- tree ------------------------------------------------------------------------------------------
    sections = list(exam.nodes.filter(parent__isnull=True).order_by("order", "title"))
    for s_index, section in enumerate(sections, start=1):
        s_id = ids["section"].take(section.external_id or f"S{s_index}")
        s_dir = f"{s_index:02d}-{slugify(section.title, 'section')}"
        section_doc = {"id": s_id, "title": section.title, "order": s_index}
        if section.duration_seconds:
            section_doc["duration_minutes"] = _minutes(section.duration_seconds)
        section_doc.update(_node_policy_docs(section.settings))
        files[f"{s_dir}/section.json"] = dumps(section_doc)
        _node_instructions(files, s_dir, section)
        _entries(files, s_dir, by_node.get(section.id, []), ids, cache, presets)
        subs = list(section.children.order_by("order", "title"))
        for u_index, sub in enumerate(subs, start=1):
            u_id = ids["subsection"].take(sub.external_id or f"S{s_index}.{u_index}")
            u_dir = f"{s_dir}/{u_index:02d}-{slugify(sub.title, 'subsection')}"
            sub_doc = {"id": u_id, "title": sub.title, "order": u_index}
            sub_doc.update(_node_policy_docs(sub.settings))
            files[f"{u_dir}/subsection.json"] = dumps(sub_doc)
            _node_instructions(files, u_dir, sub)
            _entries(files, u_dir, by_node.get(sub.id, []), ids, cache, presets)

    if presets:
        files["presets.json"] = dumps({"presets": [presets[ref] for ref in sorted(presets)]})
    return files


def _node_policy_docs(settings: dict | None) -> dict:
    """Split ``SectionNode.settings`` into 1.1 ``policies`` plus any leftover legacy boolean switches."""
    raw = dict(settings or {})
    policies = {k: v for k, v in raw.items() if k in NODE_POLICY_KEYS and v is not None}
    if "questions" in raw and raw["questions"] is not None and "shuffle" not in policies:
        policies["shuffle"] = raw["questions"]  # V1 spelling
    legacy = {k: v for k, v in raw.items() if k not in NODE_POLICY_KEYS and k != "questions" and isinstance(v, bool)}
    doc: dict = {}
    if policies:
        doc["policies"] = policies
    if legacy:
        doc["settings"] = legacy
    return doc


def _node_instructions(files: dict, directory: str, node: SectionNode) -> None:
    if node.instructions_md.strip():
        files[f"{directory}/instructions.md"] = node.instructions_md.strip("\n") + "\n"


def _entries(files: dict, parent_dir: str, items: list[ExamItem], ids: dict, cache: dict, presets: dict) -> None:
    """Write the questions and passage groups of one node (groups = runs of the same group)."""
    position = 0
    index = 0
    while index < len(items):
        question = items[index].question
        position += 1
        if question.group_id is None:
            _question(files, parent_dir, position, items[index], ids, cache, presets)
            index += 1
            continue
        end = index
        while end < len(items) and items[end].question.group_id == question.group_id:
            end += 1
        _group(files, parent_dir, position, question.group, items[index:end], ids, cache, presets)
        index = end


def _group(files, parent_dir, position, group: PassageGroup, members: list[ExamItem], ids, cache, presets) -> None:
    g_id = ids["group"].take(group.external_id or f"g-{group.id.hex[:12]}")
    g_dir = f"{parent_dir}/{position:03d}-{slugify(group.title, 'passage')}"
    packer = _Packer(g_dir, files, cache)
    files[f"{g_dir}/passage.md"] = packer.text(group.content_md).strip("\n") + "\n"
    doc = {"id": g_id, "order": position}
    if group.title:
        doc = {"id": g_id, "title": group.title, "order": position}
    files[f"{g_dir}/group.json"] = dumps(doc)
    for n, item in enumerate(members, start=1):
        _question(files, g_dir, n, item, ids, cache, presets)


def _question(files, parent_dir, position, item: ExamItem, ids, cache, presets) -> None:
    q: Question = item.question
    q_id = ids["question"].take(q.external_id or f"q-{q.id.hex[:12]}")
    label = q.title or q.external_id or "question"
    q_dir = f"{parent_dir}/{position:03d}-{slugify(label, 'question')}"
    packer = _Packer(q_dir, files, cache)

    pv = q.preset_version
    if not pv.preset.is_builtin:
        presets[pv.ref] = {
            "key": pv.preset.key,
            "version": pv.version,
            "name": pv.preset.name,
            "description": pv.preset.description,
            "strategy": pv.strategy,
            "params": pv.params,
        }

    doc: dict = {"id": q_id, "order": position, "type": q.type}
    if q.title:
        doc["title"] = q.title
    doc["preset"] = pv.ref
    if q.params_override:
        doc["params_override"] = q.params_override
    doc["definition"] = packer.doc(q.definition or {})
    doc["answer_key"] = q.answer_key or {}
    if q.difficulty:
        doc["difficulty"] = q.difficulty
    if q.topics:
        doc["topics"] = list(q.topics)
    if q.estimated_time_seconds is not None:
        doc["estimated_time_seconds"] = q.estimated_time_seconds
    if not q.shuffle_options:
        doc["shuffle_options"] = False
    if item.pin_position:
        doc["pin_position"] = True
    variant_key = getattr(item, "variant_key", "") or ""  # ExamItem.variant_key is added by the exam engine
    if variant_key:
        doc["variant_key"] = variant_key
    doc["source"] = q.source
    if q.source == "ai_import":
        doc["generated_by"] = "ai"
    doc["verification_status"] = q.verification_status
    if (q.verification_note or "").strip():
        doc["verification_note"] = q.verification_note.strip()[:2000]

    files[f"{q_dir}/question.md"] = packer.text(q.content_md).strip("\n") + "\n"
    if (q.solution_md or "").strip():
        files[f"{q_dir}/solution.md"] = packer.text(q.solution_md).strip("\n") + "\n"
    files[f"{q_dir}/question.json"] = dumps(doc)
