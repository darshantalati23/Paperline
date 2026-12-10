"""
Validation of an archive's *content*: layout, JSON documents, presets,
questions, asset references and ids. The output is a normalised manifest plus
a report of question-level errors and warnings.

Input is an ``ArchiveContents`` produced by ``archive.read_archive`` (already
size/path/type-checked, with images verified and staged). Nothing here touches
the file system or the question bank except read-only preset look-ups.

Design notes
------------
* **Folders are typed by a marker file** (``section.json``, ``subsection.json``,
  ``group.json``, ``question.json``). Folder *names* are for humans; stable ids
  and explicit ``order`` fields are authoritative (a numeric prefix that
  disagrees with ``order`` only produces a warning).
* **Questions are validated with the same code as the question bank**
  (``questions.services.question_issues`` on a transient ``Question``), so an
  imported question can never be "valid" here yet blocked at publication.
* **Nothing the grading module raises may escape**: hostile JSON is wrapped,
  so a malformed answer key becomes a report entry, not a 500.
* Timing completeness (``window`` without dates, ...) is reported as a
  *warning*: dates are usually set in the builder, and publication re-checks.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel, ValidationError

from apps.exams.timing_rules import TimingConfig, validate_timing
from apps.grading import api as grading
from apps.grading.models import GradingPresetVersion
from apps.questions.models import Question
from apps.questions.services import question_issues

from .archive import ArchiveContents, Finding
from .mdrefs import image_targets, walk_strings
from .schemas import (
    FORMAT_NAME,
    FORMAT_VERSION,
    NODE_POLICY_KEYS,
    ExamFile,
    GroupFile,
    PresetsFile,
    QuestionFile,
    SectionFile,
    SubsectionFile,
)
from .versioning import check_version, is_legacy, migrate_document

ROOT_FILES = {"exam.json", "presets.json", "instructions.md"}
FOLDER_FILES = {
    "section": {"section.json", "instructions.md"},
    "subsection": {"subsection.json", "instructions.md"},
    "group": {"group.json", "passage.md"},
    "question": {"question.json", "question.md", "solution.md"},
}
MARKERS = {"section.json": "section", "subsection.json": "subsection", "group.json": "group", "question.json": "question"}
ALLOWED_PARENTS = {
    "section": {"root"},
    "subsection": {"section"},
    "group": {"section", "subsection"},
    "question": {"section", "subsection", "group"},
}
_PREFIX_RE = re.compile(r"^(\d+)(?:[-_. ]|$)")
_EXTERNAL_RE = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.-]*:|//)")


@dataclass
class ValidationResult:
    manifest: dict
    errors: list[Finding]
    warnings: list[Finding]
    summary: dict
    format_version: str = ""

    @property
    def report(self) -> dict:
        return {
            "errors": [e.to_dict() for e in self.errors],
            "warnings": [w.to_dict() for w in self.warnings],
            "summary": self.summary,
        }


def _loc(loc: tuple) -> str:
    """('answer_key', 'correct', 0) -> 'answer_key.correct[0]'."""
    out = ""
    for part in loc:
        out += f"[{part}]" if isinstance(part, int) else (f".{part}" if out else str(part))
    return out


def _strict_pairs(pairs: list[tuple[str, Any]]) -> dict:
    """JSON object hook that rejects duplicate keys (they are silently dropped by default)."""
    seen: dict[str, Any] = {}
    for key, value in pairs:
        if key in seen:
            raise ValueError(f"duplicate key '{key}'")
        seen[key] = value
    return seen


def preset_statuses(entries: list[dict]) -> dict[str, dict]:
    """Compare archive presets with the library.

    ``status``: ``new`` (key unknown), ``identical`` (same strategy and params
    exist - reuse), ``conflict`` (same key@version, different content) or
    ``version_missing`` (key exists, this version does not). ``existing`` is a
    short description of the library entry when there is one.
    """
    out: dict[str, dict] = {}
    for entry in entries:
        ref = f"{entry['key']}@{entry['version']}"
        versions = list(GradingPresetVersion.objects.select_related("preset").filter(preset__key=entry["key"]))
        same = next((v for v in versions if v.version == entry["version"]), None)
        if same is not None:
            identical = same.strategy == entry["strategy"] and _canon(same.params) == _canon(entry["params"])
            out[ref] = {
                "status": "identical" if identical else "conflict",
                "existing": {"ref": same.ref, "name": same.preset.name, "strategy": same.strategy, "params": same.params},
            }
        elif versions:
            latest = max(versions, key=lambda v: v.version)
            out[ref] = {
                "status": "version_missing",
                "existing": {"ref": latest.ref, "name": latest.preset.name, "strategy": latest.strategy, "params": latest.params},
            }
        else:
            out[ref] = {"status": "new", "existing": None}
    return out


def _canon(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


@dataclass
class _Folder:
    path: str
    kind: str  # section | subsection | group | question
    parent: str  # parent folder path ("" = archive root)
    files: dict[str, str] = field(default_factory=dict)  # file name -> archive path
    assets: dict[str, str] = field(default_factory=dict)  # asset file name -> archive path
    model: BaseModel | None = None

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]


class _Validator:
    def __init__(self, contents: ArchiveContents):
        self.c = contents
        self.errors: list[Finding] = []
        self.warnings: list[Finding] = []
        self.folders: dict[str, _Folder] = {}
        self.presets: dict[str, dict] = {}  # ref -> entry (+ "source")
        self.preset_cache: dict[str, dict | None] = {}
        self.used_presets: set[str] = set()
        self.src_version = FORMAT_VERSION  # version declared by exam.json (documents are migrated from it)
        self.fatal = False

    # -- reporting ----------------------------------------------------------------------
    def err(self, path: str, code: str, message: str, qid: str | None = None, field_: str | None = None) -> None:
        self.errors.append(Finding(path, code, message, qid, field_))

    def warn(self, path: str, code: str, message: str, qid: str | None = None, field_: str | None = None) -> None:
        self.warnings.append(Finding(path, code, message, qid, field_))

    # -- parsing helpers ------------------------------------------------------------------
    def parse_json(self, path: str, qid: str | None = None) -> dict | None:
        text = self.c.texts.get(path)
        if text is None:
            return None
        try:
            raw = json.loads(text, object_pairs_hook=_strict_pairs)
        except (json.JSONDecodeError, ValueError, RecursionError) as exc:
            where = f" (line {exc.lineno}, column {exc.colno})" if isinstance(exc, json.JSONDecodeError) else ""
            self.err(path, "invalid_json", f"Malformed JSON{where}: {str(exc)[:160]}", qid)
            return None
        if not isinstance(raw, dict):
            self.err(path, "invalid_json", "The file must contain a JSON object.", qid)
            return None
        return raw

    def load(self, path: str, model: type[BaseModel], qid: str | None = None, kind: str = "") -> BaseModel | None:
        """Parse a JSON file with a pydantic model; report problems against ``path``.

        Documents of an older format version are migrated to the current one first (``versioning.py``).
        """
        raw = self.parse_json(path, qid)
        if raw is None:
            return None
        if kind:
            raw = migrate_document(kind, raw, self.src_version)
        try:
            return model.model_validate(raw)
        except ValidationError as exc:
            for e in exc.errors(include_url=False):
                loc = _loc(e["loc"])
                msg = e["msg"]
                if e["type"] == "extra_forbidden":
                    msg = "unknown field"
                elif e["type"] == "missing":
                    msg = "required field is missing"
                self.err(path, "schema_invalid", f"{loc}: {msg}" if loc else msg, qid or _guess_id(raw), loc or None)
            return None

    # -- main -----------------------------------------------------------------------------
    def run(self) -> ValidationResult:
        self._build_folders()
        exam = self._load_exam()
        if self.fatal:  # unreadable format version: everything else would only produce noise
            return ValidationResult(manifest={}, errors=self.errors, warnings=self.warnings, summary={}, format_version=self.src_version)
        presets_file = self._load_presets()
        self._index_presets(presets_file)

        sections: dict[str, dict] = {}
        subsections: dict[str, dict] = {}
        groups: dict[str, dict] = {}
        questions: dict[str, dict] = {}
        ids: dict[str, dict[str, str]] = {k: {} for k in ("section", "subsection", "group", "question")}

        def register(kind: str, ident: str, path: str) -> None:
            if ident in ids[kind]:
                self.err(path, "duplicate_id", f"The {kind} id '{ident}' is already used by '{ids[kind][ident]}'.")
            else:
                ids[kind][ident] = path

        # Process folders shallow-first so parents exist when children attach.
        for folder in sorted(self.folders.values(), key=lambda f: (f.path.count("/"), f.path)):
            if folder.kind == "section":
                model = self.load(f"{folder.path}/section.json", SectionFile, kind="section")
                if model is None:
                    continue
                folder.model = model
                register("section", model.id, folder.path)
                sections[folder.path] = self._node(folder, model, "section")
            elif folder.kind == "subsection":
                model = self.load(f"{folder.path}/subsection.json", SubsectionFile, kind="subsection")
                if model is None:
                    continue
                folder.model = model
                register("subsection", model.id, folder.path)
                node = self._node(folder, model, "subsection")
                parent = sections.get(folder.parent)
                if parent is not None:
                    node["parent_id"] = parent["id"]
                    parent["subsections"].append(node)
                subsections[folder.path] = node
            elif folder.kind == "group":
                model = self.load(f"{folder.path}/group.json", GroupFile)
                if model is None:
                    continue
                folder.model = model
                register("group", model.id, folder.path)
                group = self._group(folder, model)
                container = sections.get(folder.parent) or subsections.get(folder.parent)
                if container is not None:
                    group["container_id"] = container["id"]
                    container["entries"].append({"kind": "group", "id": model.id, "order": model.order, "path": folder.path})
                groups[folder.path] = group
            elif folder.kind == "question":
                qpath = f"{folder.path}/question.json"
                model = self.load(qpath, QuestionFile, kind="question")
                if model is None:
                    continue
                folder.model = model
                register("question", model.id, folder.path)
                question = self._question(folder, model)
                if question is None:
                    continue
                parent_group = groups.get(folder.parent)
                container = sections.get(folder.parent) or subsections.get(folder.parent)
                if parent_group is not None:
                    question["group_id"] = parent_group["id"]
                    question["container_id"] = parent_group["container_id"]
                    parent_group["question_entries"].append({"id": model.id, "order": model.order, "path": folder.path})
                elif container is not None:
                    question["container_id"] = container["id"]
                    container["entries"].append({"kind": "question", "id": model.id, "order": model.order, "path": folder.path})
                questions[model.id] = question

        self._check_orders(sections, subsections, groups)
        self._check_policies(sections, subsections, groups, questions)
        self._check_empty(sections, subsections, groups)
        self._check_presets_usage()
        exam_dict, instructions = self._exam_document(exam, sections)
        manifest = self._manifest(exam_dict, instructions, sections, groups, questions)
        summary = self._summary(manifest)
        return ValidationResult(
            manifest=manifest,
            errors=self.errors,
            warnings=self.warnings,
            summary=summary,
            format_version=self.src_version if exam else "",
        )

    # -- layout ----------------------------------------------------------------------------
    def _build_folders(self) -> None:
        """Group accepted members by folder and decide each folder's kind from its marker file."""
        by_dir: dict[str, _Folder] = {}

        def folder_for(path: str) -> _Folder:
            return by_dir.setdefault(path, _Folder(path=path, kind="", parent=path.rpartition("/")[0]))

        for path in self.c.texts:
            directory, _, name = path.rpartition("/")
            if directory == "":
                if name not in ROOT_FILES:
                    self.err(path, "misplaced_file", f"'{name}' must be inside a section, subsection, group or question folder.")
                continue
            folder_for(directory).files[name] = path
        for path in self.c.assets:
            parts = path.split("/")
            owner = "/".join(parts[:-2])
            if not owner:
                self.err(path, "misplaced_file", "'assets/' must be inside a question or passage-group folder.")
                continue
            folder_for(owner).assets[parts[-1]] = path
        # Ancestors without files of their own still exist as (invalid) folders.
        for directory in list(by_dir):
            parent = directory.rpartition("/")[0]
            while parent:
                folder_for(parent)
                parent = parent.rpartition("/")[0]

        for path, folder in by_dir.items():
            markers = [MARKERS[n] for n in folder.files if n in MARKERS]
            if len(markers) != 1:
                if not markers:
                    self.err(path, "missing_marker", "Folder has none of section.json, subsection.json, group.json or question.json.")
                else:
                    self.err(path, "ambiguous_folder", f"Folder contains several marker files ({', '.join(sorted(markers))}).")
                continue
            folder.kind = markers[0]
            for name, member in folder.files.items():
                if name not in FOLDER_FILES[folder.kind]:
                    self.err(member, "misplaced_file", f"'{name}' is not allowed in a {folder.kind} folder.")
            if folder.assets and folder.kind not in ("question", "group"):
                self.err(path, "assets_not_allowed", f"A {folder.kind} folder cannot have images; put 'assets/' in a question or passage-group folder.")
        for path, folder in by_dir.items():
            if folder.kind:
                parent_kind = "root" if not folder.parent else (by_dir[folder.parent].kind or "invalid")
                if parent_kind not in ALLOWED_PARENTS[folder.kind]:
                    self.err(path, "invalid_nesting", f"A {folder.kind} folder cannot be inside a {parent_kind} folder.")
                    continue
                self.folders[path] = folder
        # Drop folders whose ancestors were rejected (their errors are already reported).
        changed = True
        while changed:
            changed = False
            for path in list(self.folders):
                parent = self.folders[path].parent
                if parent and parent not in self.folders:
                    del self.folders[path]
                    changed = True

    # -- exam-level files ----------------------------------------------------------------------
    def _load_exam(self) -> ExamFile | None:
        if "exam.json" not in self.c.texts:
            self.err("exam.json", "missing_file", "exam.json is required at the root of the archive.")
            return None
        raw = self.parse_json("exam.json")
        if raw is None:
            return None
        declared = raw.get("format_version")
        problem = check_version(declared)
        if problem is not None:
            self.err("exam.json", problem[0], problem[1], field_="format_version")
            self.fatal = True
            self.src_version = str(declared)[:16]
            return None
        self.src_version = declared
        exam = self.load("exam.json", ExamFile, kind="exam")
        if exam is None:
            return None
        if raw.get("format") != FORMAT_NAME:
            self.err("exam.json", "unsupported_format", f"format must be '{FORMAT_NAME}'.", field_="format")
        if is_legacy(declared):
            self.warn(
                "exam.json",
                "migrated_from_older_version",
                f"format_version {declared} was converted to {FORMAT_VERSION} while reading; the archive itself is unchanged.",
                field_="format_version",
            )
        elif declared != FORMAT_VERSION:
            self.warn("exam.json", "newer_minor_version", f"format_version {declared} is newer than {FORMAT_VERSION}; unknown features may be ignored.")
        return exam

    def _load_presets(self) -> PresetsFile | None:
        if "presets.json" not in self.c.texts:
            return None
        return self.load("presets.json", PresetsFile)

    def _index_presets(self, presets_file: PresetsFile | None) -> None:
        if presets_file is None:
            return
        for index, entry in enumerate(presets_file.presets):
            ref = f"{entry.key}@{entry.version}"
            where = f"presets[{index}]"
            if ref in self.presets:
                self.err("presets.json", "duplicate_preset", f"{where}: preset {ref} is defined twice.", field_=where)
                continue
            try:
                issues = grading.validate_strategy_params(entry.strategy, entry.params)
            except Exception as exc:  # hostile params must not crash the upload
                issues = [grading.Issue("error", "preset_unverifiable", f"Cannot be validated ({type(exc).__name__}).", "params")]
            bad = False
            for issue in issues:
                finding_field = f"{where}.{issue.path}" if issue.path else where
                message = f"{ref}: {issue.message}"
                if issue.level == "error":
                    self.err("presets.json", issue.code, message, field_=finding_field)
                    bad = True
                else:
                    self.warn("presets.json", issue.code, message, field_=finding_field)
            if not bad:
                self.presets[ref] = {**entry.model_dump(), "source": "archive"}

    def _library_preset(self, ref: str) -> dict | None:
        if ref not in self.preset_cache:
            key, _, version = ref.partition("@")
            pv = GradingPresetVersion.objects.select_related("preset").filter(preset__key=key, version=int(version)).first()
            self.preset_cache[ref] = (
                {"key": key, "version": pv.version, "name": pv.preset.name, "strategy": pv.strategy, "params": pv.params, "source": "library"}
                if pv
                else None
            )
        return self.preset_cache[ref]

    def _check_presets_usage(self) -> None:
        for ref in self.presets:
            if ref not in self.used_presets:
                self.warn("presets.json", "unused_preset", f"Preset {ref} is defined but no question uses it; it will not be imported.")

    # -- nodes, groups, questions ---------------------------------------------------------------------
    def _prefix_check(self, folder: _Folder, order: int) -> None:
        m = _PREFIX_RE.match(folder.name)
        if m and int(m.group(1)) != order:
            self.warn(folder.path, "folder_order_mismatch", f"Folder number {int(m.group(1))} differs from order {order}; the 'order' field is authoritative.")

    def _instructions(self, folder: _Folder) -> str:
        member = folder.files.get("instructions.md")
        text = self.c.texts.get(member, "") if member else ""
        if member:
            self._forbid_images(member, text)
        return text.strip("\n")

    def _forbid_images(self, path: str, text: str) -> None:
        if image_targets(text):
            self.err(path, "image_not_supported", "Images are only supported in question, solution and passage text, not here.")

    def _node(self, folder: _Folder, model: SectionFile | SubsectionFile, kind: str) -> dict:
        self._prefix_check(folder, model.order)
        node = {
            "id": model.id,
            "kind": kind,
            "path": folder.path,
            "title": model.title,
            "order": model.order,
            "settings": dict(model.settings),
            "policies": self._node_policies(folder, model),
            "instructions_md": self._instructions(folder),
            "entries": [],
        }
        if kind == "section":
            node["duration_seconds"] = round(model.duration_minutes * 60) if model.duration_minutes else None
            node["subsections"] = []
        return node

    def _node_policies(self, folder: _Folder, model: SectionFile | SubsectionFile) -> dict:
        """The node's ``policies`` object (explicitly given keys only), checked like the exam builder does."""
        if model.policies is None:
            return {}
        given = {k: v for k, v in model.policies.model_dump(mode="json", exclude_none=True).items() if k in NODE_POLICY_KEYS}
        try:
            from apps.exams.policies import normalise_node_policies

            normalise_node_policies(given)
        except ImportError:
            pass
        except Exception as exc:
            self.err(f"{folder.path}/{'section' if isinstance(model, SectionFile) else 'subsection'}.json", "invalid_policies", f"policies: {str(exc)[:200]}", field_="policies")
        return given

    def _group(self, folder: _Folder, model: GroupFile) -> dict:
        self._prefix_check(folder, model.order)
        member = folder.files.get("passage.md")
        if member is None:
            self.err(f"{folder.path}/passage.md", "missing_file", "A passage group needs passage.md.")
            text = ""
        else:
            text = self.c.texts[member].strip("\n")
            if not text.strip():
                self.err(member, "empty_passage", "passage.md is empty.")
        files, content_refs, _ = self._resolve_images(folder, {"passage.md": text}, "", None)
        self._warn_unused_assets(folder, content_refs, set())
        return {
            "id": model.id,
            "path": folder.path,
            "title": model.title,
            "order": model.order,
            "content_md": text,
            "asset_files": files,
            "container_id": None,
            "question_entries": [],
            "question_ids": [],
        }

    def _resolve_preset(self, ref: str) -> dict | None:
        return self.presets.get(ref) or self._library_preset(ref)

    def _question(self, folder: _Folder, model: QuestionFile) -> dict | None:
        qid = model.id
        qjson = f"{folder.path}/question.json"
        self._prefix_check(folder, model.order)

        md_member = folder.files.get("question.md")
        if md_member is None:
            self.err(f"{folder.path}/question.md", "missing_file", "question.md (the question text) is required.", qid)
            content = ""
        else:
            content = self.c.texts[md_member].strip("\n")
            if not content.strip():
                self.err(md_member, "empty_content", "question.md is empty.", qid)
        sol_member = folder.files.get("solution.md")
        solution = self.c.texts[sol_member].strip("\n") if sol_member else ""

        preset = self._resolve_preset(model.preset)
        if preset is None:
            self.err(qjson, "unknown_preset", f"preset '{model.preset}' is not defined in presets.json or in the preset library.", qid, "preset")
        else:
            self.used_presets.add(model.preset)

        # Same checks as the question bank / publication gate, on a transient instance.
        if preset is not None:
            transient = Question(
                type=model.type,
                content_md=content,
                definition=model.definition,
                answer_key=model.answer_key,
                solution_md=solution,
                params_override=model.params_override,
                preset_version=GradingPresetVersion(strategy=preset["strategy"], params=preset["params"]),
            )
            try:
                issues = question_issues(transient)
            except Exception as exc:  # grading must never turn bad input into a 500
                issues = [grading.Issue("error", "validation_failed", f"The question could not be validated ({type(exc).__name__}: {str(exc)[:120]}).", "")]
            for issue in issues:
                self._grading_issue(folder, qid, issue, bool(sol_member))
        else:
            for issue in self._structure_issues(model, content):
                self._grading_issue(folder, qid, issue, bool(sol_member))

        if (model.generated_by == "ai" or model.source == "ai_import") and model.verification_status == "verified":
            self.warn(qjson, "ai_verified_ignored", "AI generated content cannot be imported as verified; it will be unverified.", qid, "verification_status")
        files, content_refs, solution_refs = self._resolve_images(
            folder, {"question.md": content, "question.json": model.definition}, solution, qid
        )
        self._warn_unused_assets(folder, content_refs, solution_refs, qid)

        return {
            "id": qid,
            "path": folder.path,
            "order": model.order,
            "type": model.type,
            "title": model.title,
            "content_md": content,
            "solution_md": solution,
            "preset": model.preset,
            "params_override": model.params_override,
            "definition": model.definition,
            "answer_key": model.answer_key,
            "difficulty": model.difficulty,
            "topics": list(dict.fromkeys(t.strip() for t in model.topics if t.strip())),
            "estimated_time_seconds": model.estimated_time_seconds,
            "shuffle_options": model.shuffle_options,
            "pin_position": model.pin_position,
            "variant_key": model.variant_key,
            "source": model.source,
            "generated_by": model.generated_by,
            "verification_status": model.verification_status,
            "verification_note": model.verification_note,
            "group_id": None,
            "container_id": None,
            "asset_files": files,
        }

    def _structure_issues(self, model: QuestionFile, content: str) -> list[grading.Issue]:
        """Definition/answer-key checks that do not need a preset (used when the preset is unknown)."""
        try:
            return grading.validate_definition(model.type, model.definition) + [
                i for i in grading.validate_answer_key(model.type, model.definition, model.answer_key) if i.level == "error"
            ]
        except Exception as exc:
            return [grading.Issue("error", "validation_failed", f"The question could not be validated ({type(exc).__name__}).", "")]

    def _grading_issue(self, folder: _Folder, qid: str, issue: grading.Issue, has_solution_file: bool) -> None:
        """Map a grading Issue to a report entry located at the right file."""
        if issue.code == "missing_solution":
            self.warn(f"{folder.path}/solution.md", "missing_solution", "solution.md is missing; students will have no detailed solution after release.", qid)
            return
        if issue.code in ("empty_content", "missing_preset"):
            return  # already reported with a more specific file path above
        head = issue.path.split(".")[0].split("[")[0]
        file = {"content_md": "question.md", "solution_md": "solution.md"}.get(head, "question.json")
        path = f"{folder.path}/{file}"
        (self.err if issue.level == "error" else self.warn)(path, issue.code, issue.message, qid, issue.path or None)

    # -- images ------------------------------------------------------------------------------------
    def _resolve_images(
        self, folder: _Folder, content_docs: dict[str, Any], solution_text: str, qid: str | None
    ) -> tuple[dict[str, str], set[str], set[str]]:
        """Check every image reference of a folder.

        Returns ``(asset_files, content_refs, solution_refs)``: the map from
        folder-relative reference (``assets/fig1.png``) to archive path for every
        *resolved* reference, and the sets of references used by the content and
        by the solution respectively.
        """
        files: dict[str, str] = {}
        content_refs: set[str] = set()
        solution_refs: set[str] = set()

        def check(target: str, where: str, bucket: set[str]) -> None:
            path = f"{folder.path}/{where}"
            if target.startswith("assets/") and "/" not in target[len("assets/") :] and target != "assets/":
                name = target[len("assets/") :]
                if name in folder.assets:
                    files[target] = folder.assets[name]
                    bucket.add(target)
                else:
                    self.err(path, "missing_asset", f"{target} is referenced but '{folder.path}/{target}' is not in the archive.", qid)
            elif target.startswith("asset:"):
                self.err(path, "asset_scheme", f"'{target}' is an internal reference; reference images as assets/<file> instead.", qid)
            elif _EXTERNAL_RE.match(target):
                self.err(path, "external_image", f"External image '{target[:80]}' is not allowed; add the image to assets/ and reference it as assets/<file>.", qid)
            else:
                self.err(path, "bad_image_ref", f"Image reference '{target[:80]}' is not of the form assets/<file>.", qid)

        for where, doc in content_docs.items():
            for text in walk_strings(doc):
                for target in image_targets(text):
                    check(target, where, content_refs)
        for target in image_targets(solution_text):
            check(target, "solution.md", solution_refs)
        return files, content_refs, solution_refs

    def _warn_unused_assets(self, folder: _Folder, content_refs: set[str], solution_refs: set[str], qid: str | None = None) -> None:
        used = {r.split("/", 1)[1] for r in content_refs | solution_refs}
        for name, path in sorted(folder.assets.items()):
            if name not in used:
                self.warn(path, "unused_asset", f"assets/{name} is not referenced by any Markdown in this folder.", qid)

    # -- cross-checks ---------------------------------------------------------------------------------
    def _check_orders(self, sections: dict, subsections: dict, groups: dict) -> None:
        def unique(label: str, items: list[tuple[int, str]]) -> None:
            seen: dict[int, str] = {}
            for order, path in items:
                if order in seen:
                    self.err(path, "duplicate_order", f"order {order} is also used by '{seen[order]}'; orders must be unique among siblings ({label}).")
                else:
                    seen[order] = path

        unique("sections", [(s["order"], s["path"]) for s in sections.values()])
        for section in sections.values():
            unique("subsections of a section", [(s["order"], s["path"]) for s in section["subsections"]])
        for container in [*sections.values(), *subsections.values()]:
            unique("questions and passage groups of one folder", [(e["order"], e["path"]) for e in container["entries"]])
        for group in groups.values():
            unique("questions of a passage group", [(e["order"], e["path"]) for e in group["question_entries"]])

    def _check_policies(self, sections: dict, subsections: dict, groups: dict, questions: dict) -> None:
        """Consistency of node policies and variant keys (warnings: the exam builder re-checks at publication)."""
        group_members = {g["id"]: g["question_entries"] for g in groups.values()}

        def count(node: dict) -> int:
            n = 0
            for entry in node["entries"]:
                n += len(group_members.get(entry["id"], [])) if entry["kind"] == "group" else 1
            return n

        pooled: set[str] = set()
        for section in sections.values():
            nodes = [section, *section["subsections"]]
            total = sum(count(n) for n in nodes)
            for node in nodes:
                policies = node.get("policies") or {}
                size = total if node is section else count(node)
                pool = policies.get("pool")
                if pool:
                    pooled.add(node["id"])
                    if pool["draw"] > size:
                        self.warn(node["path"], "pool_draw_exceeds_questions", f"pool.draw is {pool['draw']} but the node has only {size} question(s).", field_="policies.pool.draw")
                limit = policies.get("response_limit")
                if limit and limit["count"] > size:
                    self.warn(node["path"], "response_limit_exceeds_questions", f"response_limit.count is {limit['count']} but the node has only {size} question(s).", field_="policies.response_limit.count")
        by_container: dict[str, dict[str, list[str]]] = {}
        for qid, q in questions.items():
            if q.get("variant_key"):
                by_container.setdefault(q.get("container_id") or "", {}).setdefault(q["variant_key"], []).append(qid)
        sections_of = {n["id"]: s["id"] for s in sections.values() for n in [s, *s["subsections"]]}
        pooled_sections = {sections_of[n] for n in pooled if n in sections_of}
        for container, keys in by_container.items():
            if container not in pooled and sections_of.get(container) not in pooled_sections:
                for key, members in keys.items():
                    self.warn("", "variant_without_pool", f"variant_key '{key}' is used but its section has no pool policy; variants only take effect in a pool.", members[0], "variant_key")
            for key, members in keys.items():
                if len(members) == 1:
                    self.warn("", "single_variant", f"variant_key '{key}' is used by only one question, so it has no alternatives.", members[0], "variant_key")

    def _check_empty(self, sections: dict, subsections: dict, groups: dict) -> None:
        for group in groups.values():
            if not group["question_entries"]:
                self.warn(group["path"], "empty_group", "This passage group has no questions; it will not be imported.")
        for sub in subsections.values():
            if not sub["entries"]:
                self.warn(sub["path"], "empty_subsection", "This subsection has no questions.")
        for section in sections.values():
            if not section["entries"] and not any(s["entries"] for s in section["subsections"]):
                self.warn(section["path"], "empty_section", "This section has no questions.")
        if not sections:
            self.err("", "no_sections", "The archive contains no section folder (with a section.json).")

    # -- manifest ----------------------------------------------------------------------------------------
    def _exam_document(self, exam: ExamFile | None, sections: dict[str, dict]) -> tuple[dict, str]:
        instructions = ""
        member = self.c.texts.get("instructions.md")
        if member is not None:
            instructions = member.strip("\n")
            self._forbid_images("instructions.md", instructions)
        if exam is None:
            return {}, instructions
        timing = exam.timing.model_dump(mode="json")
        policies = exam.policies.model_dump()
        ordered_sections = sorted(sections.values(), key=lambda s: s["order"])
        durations = [s.get("duration_seconds") for s in ordered_sections]
        duration = round(exam.timing.duration_minutes * 60) if exam.timing.duration_minutes else None
        if exam.timing.sectional_timing and all(durations) and durations:
            total = sum(durations)
            if duration and duration != total:
                self.warn("exam.json", "duration_mismatch", "timing.duration_minutes differs from the sum of the section durations; the sum is used.", field_="timing.duration_minutes")
            duration = total
        late = exam.timing.late_entry_minutes
        cfg = TimingConfig(
            mode=exam.timing.mode,
            duration_seconds=duration,
            opens_at=exam.timing.opens_at,
            closes_at=exam.timing.closes_at,
            late_entry_seconds=round(late * 60) if late is not None else None,
            latest_start_at=exam.timing.latest_start_at,
            allow_shortened_attempts=exam.timing.allow_shortened_attempts,
            sectional_timing=exam.timing.sectional_timing,
            section_durations=durations,
            shuffle_sections=policies["shuffle"]["sections"],
        )
        try:
            for issue in validate_timing(cfg):
                self.warn("exam.json", f"timing_{issue.code}", f"{issue.message} (Fix it in the builder before publishing.)", field_=issue.path)
        except Exception:  # defensive: never fail an upload on timing arithmetic
            pass
        return (
            {
                "id": exam.id,
                "title": exam.title,
                "description": exam.description,
                "timing": timing,
                "duration_seconds": duration,
                "late_entry_seconds": cfg.late_entry_seconds,
                "policies": policies,
            },
            instructions,
        )

    def _manifest(self, exam: dict, instructions: str, sections: dict, groups: dict, questions: dict) -> dict:
        # Resolve group membership now that every question is known.
        for group in groups.values():
            members = sorted(group["question_entries"], key=lambda e: e["order"])
            group["question_ids"] = [e["id"] for e in members]
            del group["question_entries"]
        group_by_id = {g["id"]: g for g in groups.values()}

        def entries(container: dict) -> list[dict]:
            out = []
            for e in sorted(container["entries"], key=lambda e: (e["order"], e["path"])):
                out.append({"kind": e["kind"], "id": e["id"], "order": e["order"]})
            return out

        tree = []
        for section in sorted(sections.values(), key=lambda s: (s["order"], s["path"])):
            node = {k: v for k, v in section.items() if k not in ("entries", "subsections")}
            node["entries"] = entries(section)
            node["subsections"] = []
            for sub in sorted(section["subsections"], key=lambda s: (s["order"], s["path"])):
                snode = {k: v for k, v in sub.items() if k != "entries"}
                snode["entries"] = entries(sub)
                node["subsections"].append(snode)
            tree.append(node)

        assets = {p: a.to_dict() for p, a in self.c.assets.items()}
        presets = [
            {k: v for k, v in entry.items() if k != "source"}
            for ref, entry in self.presets.items()
            if entry["source"] == "archive"
        ]
        return {
            "format_version": FORMAT_VERSION,
            "source_format_version": self.src_version,
            "exam": exam,
            "instructions_md": instructions,
            "presets": presets,
            "sections": tree,
            "groups": group_by_id,
            "questions": questions,
            "assets": assets,
        }

    def _summary(self, manifest: dict) -> dict:
        questions = manifest["questions"]
        statuses = preset_statuses(manifest["presets"]) if manifest["presets"] else {}
        return {
            "sections": len(manifest["sections"]),
            "subsections": sum(len(s["subsections"]) for s in manifest["sections"]),
            "groups": len(manifest["groups"]),
            "questions": len(questions),
            "by_type": dict(Counter(q["type"] for q in questions.values())),
            "assets": len(manifest["assets"]),
            "presets_new": sum(1 for s in statuses.values() if s["status"] == "new"),
            "presets_conflicting": sum(1 for s in statuses.values() if s["status"] in ("conflict", "version_missing")),
        }


def _guess_id(raw: dict) -> str | None:
    value = raw.get("id")
    return value if isinstance(value, str) and len(value) <= 100 else None


def validate_archive(contents: ArchiveContents) -> ValidationResult:
    """Validate archive content. Reader-level findings are merged in first."""
    validator = _Validator(contents)
    result = validator.run()
    result.errors[:0] = contents.errors
    result.warnings[:0] = contents.warnings
    return result
