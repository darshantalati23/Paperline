"""
Committing a validated import job.

Everything happens in **one database transaction**: either the whole import
(presets, assets, passage groups, questions, exam structure, placements) is
created, or nothing is. Existing questions, presets and examination content
are never modified - an import only *adds* rows (or places existing bank
questions the admin explicitly chose to reuse). Imports never publish.

Request shape: ``schemas.CommitRequest`` (documented in docs/api/imports.md).

Processing order
----------------
1. parse the request and load the job (must be ``valid``);
2. resolve duplicates and preset conflicts - anything unresolved is a 400
   listing *all* open decisions;
3. build a **plan** (which question goes where) without writing anything;
4. re-validate every question that will be created under its *final* preset
   (``use_existing`` may substitute different grading parameters);
5. write: presets -> exam / nodes -> assets, groups, questions -> placements.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass, field

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from pydantic import ValidationError

from apps.common.errors import ApiError, conflict, not_found, validation_error
from apps.common.models import audit
from apps.exams import services as exam_services
from apps.exams.models import Exam, ExamItem, ExamStatus, NodeKind, SectionNode
from apps.grading.models import GradingPreset, GradingPresetVersion
from apps.questions.assets import store_image, track_written_files
from apps.questions.models import PassageGroup, Question, QuestionSource, Verification
from apps.questions.services import question_issues

from .mdrefs import map_strings, rewrite_image_targets
from . import stagestore
from .models import ImportJob, ImportStatus
from .schemas import NODE_POLICY_KEYS, CommitRequest
from .staging import existing_questions, staging_prefix_for
from .validate import preset_statuses

_KEY_RE = re.compile(r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$")

# A destination is ("skip",), ("existing", node_uuid) or ("new", archive_node_id).
Dest = tuple


@dataclass
class _Block:
    """Questions that are placed together (a single question, or a whole passage group)."""

    dest: Dest
    position: int | None
    qids: list[str]
    group_id: str | None = None


@dataclass
class _Counts:
    values: dict = field(
        default_factory=lambda: {
            "sections_created": 0,
            "subsections_created": 0,
            "groups_created": 0,
            "questions_created": 0,
            "questions_copied": 0,
            "questions_reused": 0,
            "questions_skipped": 0,
            "items_placed": 0,
            "presets_created": 0,
            "assets_stored": 0,
        }
    )

    def add(self, key: str, n: int = 1) -> None:
        self.values[key] += n


# --- Entry point -------------------------------------------------------------------------------


def parse_request(payload) -> CommitRequest:
    if not isinstance(payload, dict):
        raise validation_error("The request body must be a JSON object.")
    try:
        return CommitRequest.model_validate(payload)
    except ValidationError as exc:
        details = [{"field": ".".join(str(p) for p in e["loc"]), "message": e["msg"]} for e in exc.errors(include_url=False)]
        raise ApiError("validation_error", "The commit request is invalid.", 400, {"errors": details})


def commit_job(job_id, payload, actor) -> dict:
    """Validate the request, then create everything atomically. Returns the result summary.

    Image files are written to storage *during* the transaction. If it rolls
    back, the files it created are deleted again (compensating delete) so a
    failed import leaves no orphaned files; the staged upload is only removed
    after a successful commit.
    """
    req = parse_request(payload)
    with track_written_files() as written:
        try:
            with transaction.atomic():
                result, prefix = _commit(job_id, req, actor)
        except IntegrityError:
            written.discard_all()
            # e.g. another admin created a question with the same external id a moment ago.
            raise conflict("import_conflict", "The question bank changed while importing. Reload the import and try again.")
        except BaseException:
            written.discard_all()
            raise
    if prefix:  # only after the transaction has committed
        stagestore.delete_prefix(prefix)
    return result


def _commit(job_id, req: CommitRequest, actor) -> tuple[dict, str | None]:
    job = ImportJob.objects.select_for_update().filter(pk=job_id).first()
    if job is None:
        raise not_found("Import not found.")
    if job.status == ImportStatus.COMMITTED:
        raise conflict("already_committed", "This import has already been committed.")
    if job.status != ImportStatus.VALID:
        raise conflict("import_not_valid", f"An import with status '{job.status}' cannot be committed.")
    manifest = job.manifest
    questions: dict[str, dict] = manifest["questions"]
    counts = _Counts()

    exam = _target_exam(req, manifest, actor)  # lock + checks for merge; None for new_exam
    existing = existing_questions(manifest)

    selected = _selection(req, manifest)  # None = everything
    actions = _question_actions(req, questions, existing, selected)
    needed_refs = {questions[qid]["preset"] for qid, a in actions.items() if a in ("import", "copy")}
    presets = _resolve_presets(req, manifest, needed_refs)
    plan = _plan(req, manifest, exam, actions, existing)

    if not plan.blocks:
        raise validation_error("Nothing would be imported: every question is skipped or has no destination.")
    created_qids = [qid for b in plan.blocks for qid in b.qids if actions[qid] in ("import", "copy")]
    _revalidate(questions, created_qids, presets)

    # ---- writes begin -------------------------------------------------------------------------
    final_pv = _create_presets(manifest, presets, created_qids, actor, counts)
    if exam is None:
        exam = _create_exam(req, manifest, actor)
    created_nodes = _create_nodes(manifest, exam, plan, counts)
    staging = staging_prefix_for(job)
    asset_cache: dict[str, str] = {}  # archive path -> "asset:<uuid>"

    def localise(files: dict[str, str]):
        mapping = {rel: _store_asset(manifest, path, staging, asset_cache, actor, counts) for rel, path in files.items()}
        return lambda target: mapping.get(target)

    placed: dict = defaultdict(list)  # destination -> [(position, [(Question, pin_position)])]
    created_groups: dict[str, PassageGroup] = {}
    for block in plan.blocks:
        items: list[tuple[Question, bool, str | None]] = []
        for qid in block.qids:
            q = questions[qid]
            action = actions[qid]
            if action == "existing":
                items.append((existing[qid], q["pin_position"], q.get("variant_key")))
                counts.add("questions_reused")
                continue
            group = None
            if block.group_id:
                if block.group_id not in created_groups:
                    g = manifest["groups"][block.group_id]
                    created_groups[block.group_id] = PassageGroup.objects.create(
                        external_id=g["id"],
                        title=g["title"],
                        content_md=rewrite_image_targets(g["content_md"], localise(g["asset_files"])),
                        created_by=actor,
                    )
                    counts.add("groups_created")
                group = created_groups[block.group_id]
            pv = _pv_for(q["preset"], final_pv)
            question = _create_question(q, action, pv, localise(q["asset_files"]), group, actor, req.trust_verification)
            counts.add("questions_created")
            if action == "copy":
                counts.add("questions_copied")
            items.append((question, q["pin_position"], q.get("variant_key")))
        if items:
            placed[block.dest].append((block.position, items))
    _place(exam, placed, created_nodes, plan, counts)

    exam_services.bump_revision(exam)
    counts.values["questions_skipped"] = len(questions) - counts.values["questions_created"] - counts.values["questions_reused"]
    try:
        paper = exam_services.paper_report(exam)
        paper_summary = {k: paper[k] for k in ("error_count", "warning_count", "can_publish")}
    except Exception:  # the summary is a convenience; never fail a committed import because of it
        paper_summary = None

    result = {
        "job_id": str(job.id),
        "mode": req.mode,
        "exam_id": str(exam.id),
        "created_exam": req.mode == "new_exam",
        "counts": counts.values,
        "selection": {
            "mode": "all" if selected is None else ("sections" if req.include and req.include.section_ids else "questions"),
            "questions": len(questions) if selected is None else len(selected),
        },
        "paper": paper_summary,
    }
    job.status = ImportStatus.COMMITTED
    job.committed_at = timezone.now()
    job.committed_exam = exam
    job.commit_summary = {k: v for k, v in result.items() if k != "job_id"}
    job.staging_dir = ""
    job.save(update_fields=["status", "committed_at", "committed_exam", "commit_summary", "staging_dir"])
    audit(actor, "import.commit", "import", job.id, exam_id=str(exam.id), mode=req.mode, counts=counts.values)
    return result, staging


# --- Step 1: target exam ------------------------------------------------------------------------------


def _target_exam(req: CommitRequest, manifest: dict, actor) -> Exam | None:
    if req.mode == "new_exam":
        if req.target_exam_id or req.nodes or req.placements:
            raise validation_error("'target_exam_id', 'nodes' and 'placements' are only valid in merge mode.")
        return None
    if req.target_exam_id is None:
        raise validation_error("'target_exam_id' is required in merge mode.")
    if req.title:
        raise validation_error("'title' is only valid in new_exam mode.")
    exam = Exam.objects.select_for_update().filter(pk=req.target_exam_id).first()
    if exam is None:
        raise not_found("Target examination not found.")
    if exam.status != ExamStatus.DRAFT:
        raise conflict(
            "exam_not_draft",
            f"Only a draft examination can be merged into; this one is '{exam.status}'. "
            "Import as a new exam or duplicate the examination first.",
        )
    return exam


# --- Step 2: duplicates and presets ---------------------------------------------------------------------


def _selection(req: CommitRequest, manifest: dict) -> set[str] | None:
    """Archive question ids chosen by ``include`` (``None`` = the whole archive)."""
    if req.include is None:
        return None
    questions = manifest["questions"]
    if req.include.question_ids is not None:
        ids = req.include.question_ids
        unknown = sorted(set(ids) - set(questions))
        if unknown:
            raise validation_error("'include.question_ids' mentions questions that are not in the archive.", {"unknown": unknown})
        chosen = set(ids)
    else:
        ids = req.include.section_ids or []
        nodes = {n["id"]: n for s in manifest["sections"] for n in [s, *s["subsections"]]}
        unknown = sorted(set(ids) - set(nodes))
        if unknown:
            raise validation_error(
                "'include.section_ids' mentions sections or subsections that are not in the archive.", {"unknown": unknown}
            )
        chosen = set()
        for node_id in ids:
            node = nodes[node_id]
            containers = [node, *node.get("subsections", [])]
            for container in containers:
                for entry in container["entries"]:
                    if entry["kind"] == "question":
                        chosen.add(entry["id"])
                    else:
                        chosen.update(manifest["groups"][entry["id"]]["question_ids"])
    if not chosen:
        raise validation_error("The selection contains no questions.", {"hint": "Tick at least one question or a section that has questions."})
    return chosen


def _question_actions(req: CommitRequest, questions: dict, existing: dict, selected: set[str] | None = None) -> dict[str, str]:
    """``import | copy | existing | skip`` for every archive question."""
    unknown = sorted(set(req.duplicates) - set(questions))
    if unknown:
        raise validation_error("'duplicates' mentions questions that are not in the archive.", {"unknown": unknown})
    actions: dict[str, str] = {}
    open_decisions = []
    for qid in questions:
        if selected is not None and qid not in selected:
            actions[qid] = "skip"  # not chosen: needs no duplicate decision
            continue
        decision = req.duplicates.get(qid)
        if qid in existing:
            if decision is None:
                open_decisions.append({"question_id": qid, "existing_id": str(existing[qid].id)})
                continue
            actions[qid] = {"skip": "skip", "copy": "copy", "use_existing": "existing"}[decision]
        else:
            if decision == "use_existing":
                raise validation_error(f"'{qid}' has no existing bank question; 'use_existing' is not possible.")
            actions[qid] = "skip" if decision == "skip" else "import"
    if open_decisions:
        _unresolved(duplicates=open_decisions)
    return actions


def _unresolved(duplicates=None, presets=None):
    raise ApiError(
        "unresolved_conflicts",
        "Resolve every duplicate question and preset conflict before committing.",
        400,
        {"duplicates": duplicates or [], "presets": presets or []},
    )


def _resolve_presets(req: CommitRequest, manifest: dict, needed_refs: set[str] | None = None) -> dict[str, dict]:
    """Decide, for every preset defined in the archive, what its references mean.

    Returns ``ref -> {"kind": "existing"|"create"|"import_as", ...}``. Library
    presets that are merely *referenced* (not defined in the archive) are
    looked up later by ``_pv_for``.
    """
    entries = {f"{e['key']}@{e['version']}": e for e in manifest.get("presets", [])}
    statuses = preset_statuses(list(entries.values()))
    bad = sorted(set(req.preset_resolutions) - {r for r, s in statuses.items() if s["status"] in ("conflict", "version_missing")})
    if bad:
        raise validation_error("'preset_resolutions' mentions presets that have no conflict.", {"refs": bad})
    out: dict[str, dict] = {}
    open_decisions = []
    used_new_keys: set[str] = set()
    archive_keys = {e["key"] for e in entries.values()}
    for ref, entry in entries.items():
        st = statuses[ref]
        if needed_refs is not None and ref not in needed_refs:
            continue  # nothing imported uses it (selective import / reused questions): no decision needed
        if st["status"] == "identical":
            out[ref] = {"kind": "existing", "entry": entry}
        elif st["status"] == "new":
            out[ref] = {"kind": "create", "entry": entry}
        else:
            decision = req.preset_resolutions.get(ref)
            if decision is None:
                open_decisions.append({"ref": ref, "status": st["status"], "existing": st["existing"]})
            elif decision == "use_existing":
                if st["status"] != "conflict":
                    raise validation_error(
                        f"Preset {ref} does not exist in the library (only another version does); use 'import_as:<new-key>'."
                    )
                out[ref] = {"kind": "existing", "entry": entry}
            elif decision.startswith("import_as:"):
                new_key = decision.split(":", 1)[1]
                if not _KEY_RE.match(new_key) or len(new_key) > 64:
                    raise validation_error(f"'{new_key}' is not a valid preset key (lowercase letters, digits, - and _).")
                if GradingPreset.objects.filter(key=new_key).exists() or new_key in used_new_keys or new_key in archive_keys:
                    raise validation_error(f"The preset key '{new_key}' is already in use; choose another.")
                used_new_keys.add(new_key)
                out[ref] = {"kind": "import_as", "key": new_key, "entry": entry}
            else:
                raise validation_error(f"Unknown resolution '{decision}' for {ref}; use 'use_existing' or 'import_as:<new-key>'.")
    if open_decisions:
        _unresolved(presets=open_decisions)
    return out




# --- Step 3: the plan -----------------------------------------------------------------------------------------


@dataclass
class _Plan:
    blocks: list[_Block]
    node_dest: dict[str, Dest]  # archive section/subsection id -> destination
    target_nodes: dict[str, SectionNode]  # existing nodes of the target exam by uuid string


def _plan(req: CommitRequest, manifest: dict, exam: Exam | None, actions: dict, existing: dict) -> _Plan:
    """Decide where every question goes. Pure: reads the database, writes nothing."""
    merge = exam is not None
    sections = manifest["sections"]
    questions, groups = manifest["questions"], manifest["groups"]
    node_ids = {n["id"] for s in sections for n in [s, *s["subsections"]]}
    unknown_nodes = sorted(set(req.nodes) - node_ids)
    unknown_items = sorted(set(req.placements) - set(questions) - set(groups))
    if unknown_nodes or unknown_items:
        raise validation_error(
            "The request mentions ids that are not in the archive.", {"nodes": unknown_nodes, "placements": unknown_items}
        )
    target_nodes = {str(n.id): n for n in exam.nodes.all()} if merge else {}

    def existing_node(node_id) -> Dest:
        if node_id is None or str(node_id) not in target_nodes:
            raise validation_error("'node_id' must be a section or subsection of the target examination.", {"node_id": str(node_id)})
        return ("existing", str(node_id))

    # -- containers -----------------------------------------------------------------------------
    node_dest: dict[str, Dest] = {}
    for section in sections:
        dec = req.nodes.get(section["id"])
        action = dec.action if dec else "create"
        node_dest[section["id"]] = (
            ("skip",) if action == "skip" else existing_node(dec.node_id) if action == "existing" else ("new", section["id"])
        )
        parent = node_dest[section["id"]]
        for sub in section["subsections"]:
            dec = req.nodes.get(sub["id"])
            action = dec.action if dec else ("skip" if parent[0] == "skip" else "create")
            if action == "existing":
                node_dest[sub["id"]] = existing_node(dec.node_id)
            elif action == "skip":
                node_dest[sub["id"]] = ("skip",)
            elif parent[0] == "skip":
                raise validation_error(f"Subsection '{sub['id']}' cannot be created because its section is skipped.")
            elif parent[0] == "existing" and target_nodes[parent[1]].kind != NodeKind.SECTION:
                raise validation_error(
                    f"Subsection '{sub['id']}' cannot be created inside an existing subsection; map it to a node instead."
                )
            else:
                node_dest[sub["id"]] = ("new", sub["id"])

    # -- items --------------------------------------------------------------------------------------
    def placement(pl, container: Dest) -> tuple[Dest, int | None]:
        if pl is None or pl.action == "default":
            return container, None
        if pl.action == "skip":
            return ("skip",), None
        return existing_node(pl.node_id), pl.position

    blocks: list[_Block] = []

    def walk(container: dict) -> None:
        cdest = node_dest[container["id"]]
        for entry in container["entries"]:
            if entry["kind"] == "question":
                qid = entry["id"]
                dest, position = placement(req.placements.get(qid), cdest)
                if dest[0] != "skip" and actions[qid] != "skip":
                    blocks.append(_Block(dest, position, [qid]))
                continue
            group = groups[entry["id"]]
            dest, position = placement(req.placements.get(group["id"]), cdest)
            members = []
            for qid in group["question_ids"]:
                member_pl = req.placements.get(qid)
                if member_pl is not None and member_pl.action == "existing":
                    raise validation_error(f"'{qid}' belongs to passage group '{group['id']}'; place the whole group instead.")
                if (member_pl is not None and member_pl.action == "skip") or actions[qid] == "skip":
                    continue
                members.append(qid)
            if dest[0] != "skip" and members:
                blocks.append(_Block(dest, position, members, group["id"]))

    for section in sections:
        walk(section)
        for sub in section["subsections"]:
            walk(sub)

    _check_reused(exam, blocks, actions, existing, questions)
    return _Plan(blocks, node_dest, target_nodes)


def _check_reused(exam: Exam | None, blocks: list[_Block], actions: dict, existing: dict, questions: dict) -> None:
    """``use_existing`` must name a question of the same type that is not already in the exam."""
    in_exam = set(exam.items.values_list("question_id", flat=True)) if exam is not None else set()
    clashes = []
    for qid in (q for b in blocks for q in b.qids):
        if actions[qid] != "existing":
            continue
        bank = existing[qid]
        if bank.type != questions[qid]["type"]:
            raise validation_error(
                f"Cannot reuse '{qid}': the bank question is a {bank.type} question but the archive's is {questions[qid]['type']}."
            )
        if bank.id in in_exam:
            clashes.append({"question_id": qid, "existing_id": str(bank.id)})
    if clashes:
        raise ApiError(
            "question_already_in_exam", "Some reused questions are already in the target examination.", 400, {"questions": clashes}
        )


# --- Step 4: re-validation ---------------------------------------------------------------------------------------


def _final_policy(ref: str, presets: dict) -> tuple[str, dict] | None:
    """(strategy, params) a question's preset reference will have after the commit."""
    decision = presets.get(ref)
    if decision and decision["kind"] in ("create", "import_as"):
        return decision["entry"]["strategy"], decision["entry"]["params"]
    key, _, version = ref.partition("@")
    pv = GradingPresetVersion.objects.filter(preset__key=key, version=int(version)).first()
    return (pv.strategy, pv.params) if pv else None


def _revalidate(questions: dict, qids: list[str], presets: dict) -> None:
    """Check each question to be created against the grading policy it will really get.

    With ``use_existing`` the library's version of a preset replaces the archive's,
    whose parameters may differ (for example option ids in an MSQ rule set).
    """
    failures = []
    for qid in qids:
        q = questions[qid]
        policy = _final_policy(q["preset"], presets)
        if policy is None:
            failures.append({"question_id": qid, "path": q["path"], "message": f"Preset {q['preset']} does not exist."})
            continue
        transient = Question(
            type=q["type"],
            content_md=q["content_md"],
            definition=q["definition"],
            answer_key=q["answer_key"],
            solution_md=q["solution_md"],
            params_override=q["params_override"],
            preset_version=GradingPresetVersion(strategy=policy[0], params=policy[1]),
        )
        for issue in question_issues(transient):
            if issue.level == "error":
                failures.append(
                    {"question_id": qid, "path": f"{q['path']}/question.json", "field": issue.path, "message": issue.message}
                )
    if failures:
        raise ApiError(
            "import_revalidation_failed",
            "Some questions are not valid with the chosen presets (for example after 'use_existing').",
            400,
            {"errors": failures},
        )


# --- Step 5: writes ----------------------------------------------------------------------------------------------


def _create_presets(manifest: dict, presets: dict, created_qids: list[str], actor, counts: _Counts) -> dict[str, GradingPresetVersion]:
    """Create the archive presets that questions being imported actually use (never modifying existing ones)."""
    needed = {manifest["questions"][qid]["preset"] for qid in created_qids}
    final: dict[str, GradingPresetVersion] = {}
    for ref in sorted(needed):
        decision = presets.get(ref)
        if decision is None:
            continue  # a plain library reference
        entry = decision["entry"]
        if decision["kind"] == "existing":
            final[ref] = GradingPresetVersion.objects.select_related("preset").get(
                preset__key=entry["key"], version=entry["version"]
            )
            continue
        if decision["kind"] == "create":
            preset, _ = GradingPreset.objects.get_or_create(
                key=entry["key"],
                defaults={"name": entry["name"], "description": entry["description"], "created_by": actor},
            )
            version = entry["version"]
        else:  # import_as
            preset = GradingPreset.objects.create(
                key=decision["key"], name=entry["name"], description=entry["description"], created_by=actor
            )
            version = 1
        final[ref] = GradingPresetVersion.objects.create(
            preset=preset,
            version=version,
            strategy=entry["strategy"],
            params=entry["params"],
            notes="Imported from a ZIP archive.",
            created_by=actor,
        )
        counts.add("presets_created")
    return final


def _pv_for(ref: str, final: dict[str, GradingPresetVersion]) -> GradingPresetVersion:
    if ref in final:
        return final[ref]
    key, _, version = ref.partition("@")
    pv = GradingPresetVersion.objects.select_related("preset").filter(preset__key=key, version=int(version)).first()
    if pv is None:  # validated earlier; only reachable if the library changed concurrently
        raise conflict("import_conflict", f"Preset {ref} no longer exists.")
    final[ref] = pv
    return pv


def _create_exam(req: CommitRequest, manifest: dict, actor) -> Exam:
    data = manifest["exam"]
    timing = data["timing"]
    exam = exam_services.create_exam(title=req.title or data["title"], template_key="custom", actor=actor)
    exam.nodes.all().delete()  # drop the template's placeholder section
    exam_services.apply_settings(
        exam,
        {
            "description": data["description"],
            "instructions_md": manifest["instructions_md"],
            "timing_mode": timing["mode"],
            "duration_seconds": data["duration_seconds"],
            "opens_at": parse_datetime(timing["opens_at"]) if timing["opens_at"] else None,
            "closes_at": parse_datetime(timing["closes_at"]) if timing["closes_at"] else None,
            "late_entry_seconds": data["late_entry_seconds"],
            "latest_start_at": parse_datetime(timing["latest_start_at"]) if timing["latest_start_at"] else None,
            "allow_shortened_attempts": timing["allow_shortened_attempts"],
            "sectional_timing": timing["sectional_timing"],
            "policies": data["policies"],
        },
    )
    exam.save()
    return exam


def _create_nodes(manifest: dict, exam: Exam, plan: _Plan, counts: _Counts) -> dict[str, SectionNode]:
    """Create the sections/subsections that will receive at least one question."""
    needed = {b.dest[1] for b in plan.blocks if b.dest[0] == "new"}
    for section in manifest["sections"]:
        if any(sub["id"] in needed for sub in section["subsections"]) and plan.node_dest[section["id"]][0] == "new":
            needed.add(section["id"])
    created: dict[str, SectionNode] = {}
    for section in manifest["sections"]:
        sdest = plan.node_dest[section["id"]]
        if sdest[0] == "new" and section["id"] in needed:
            created[section["id"]] = exam_services.add_node(
                exam,
                kind=NodeKind.SECTION,
                title=section["title"],
                parent=None,
                instructions_md=section["instructions_md"],
                duration_seconds=section.get("duration_seconds"),
                settings=_node_settings(section),
                external_id=section["id"],
            )
            counts.add("sections_created")
        for sub in section["subsections"]:
            if plan.node_dest[sub["id"]][0] == "new" and sub["id"] in needed:
                parent = created.get(section["id"]) or plan.target_nodes[sdest[1]]
                created[sub["id"]] = exam_services.add_node(
                    exam,
                    kind=NodeKind.SUBSECTION,
                    title=sub["title"],
                    parent=parent,
                    instructions_md=sub["instructions_md"],
                    settings=_node_settings(sub),
                    external_id=sub["id"],
                )
                counts.add("subsections_created")
    return created


def _node_settings(node: dict) -> dict:
    """``SectionNode.settings``: legacy switches plus the node policies (format 1.1 ``policies``)."""
    merged = dict(node.get("settings") or {})
    merged.update({k: v for k, v in (node.get("policies") or {}).items() if k in NODE_POLICY_KEYS})
    return merged


def _has_variant_field() -> bool:
    """The exam engine adds ``ExamItem.variant_key``; until it exists variant keys are ignored."""
    return any(f.name == "variant_key" for f in ExamItem._meta.get_fields())


def _store_asset(manifest: dict, archive_path: str, staging: str | None, cache: dict, actor, counts: _Counts) -> str:
    """Store one staged image through the normal asset pipeline; returns its ``asset:<uuid>`` reference."""
    if archive_path in cache:
        return cache[archive_path]
    meta = manifest["assets"][archive_path]
    staged_name = meta["staged_name"]
    if staging is None or staged_name.rsplit("/", 1)[-1] != staged_name:
        raise conflict("staging_missing", "The staged files of this import are gone; upload the archive again.")
    try:
        data = stagestore.read_object(staging, staged_name)
    except OSError:
        raise conflict("staging_missing", "The staged files of this import are gone; upload the archive again.")
    asset = store_image(data, archive_path.rsplit("/", 1)[-1], actor)
    counts.add("assets_stored")
    cache[archive_path] = f"asset:{asset.id}"
    return cache[archive_path]


def _copy_external_id(base: str) -> str:
    """``Q1`` -> ``Q1-copy`` -> ``Q1-copy2`` ... (unique in the bank, at most 100 characters)."""
    n = 1
    while True:
        suffix = "-copy" if n == 1 else f"-copy{n}"
        candidate = base[: 100 - len(suffix)] + suffix
        if not Question.objects.filter(external_id=candidate).exists():
            return candidate
        n += 1


def _provenance(q: dict, actor, trust_verification: bool) -> dict:
    """Source and verification fields of an imported question.

    ``source`` is ``ai_import`` for archives that say ``generated_by: "ai"`` (or
    ``source: "ai_import"``), else ``import``. Verification always starts as
    ``unverified`` (or ``needs_review`` when the archive says so): an archive can
    claim ``verified``, but only an administrator ticking "trust verification"
    in the commit request makes that claim count.
    """
    ai = q.get("generated_by") == "ai" or q.get("source") == "ai_import"
    declared = q.get("verification_status") or "unverified"
    fields: dict = {
        "source": QuestionSource.AI_IMPORT if ai else QuestionSource.IMPORT,
        "verification_status": Verification.UNVERIFIED,
        "verification_note": q.get("verification_note") or "",
    }
    if declared == "needs_review":
        fields["verification_status"] = Verification.NEEDS_REVIEW
    elif declared == "verified" and trust_verification and not ai:
        fields.update(
            verification_status=Verification.VERIFIED,
            verified_by=actor if getattr(actor, "is_authenticated", False) else None,
            verified_at=timezone.now(),
            verification_note=(q.get("verification_note") or "") or "Marked verified in the archive; trusted by the importing administrator.",
        )
    return fields


def _create_question(
    q: dict, action: str, pv: GradingPresetVersion, fn, group: PassageGroup | None, actor, trust_verification: bool = False
) -> Question:
    def text(value: str) -> str:
        return rewrite_image_targets(value, fn)

    return Question.objects.create(
        **_provenance(q, actor, trust_verification),
        external_id=q["id"] if action == "import" else _copy_external_id(q["id"]),
        type=q["type"],
        title=q["title"],
        content_md=text(q["content_md"]),
        definition=map_strings(q["definition"], text),
        answer_key=q["answer_key"],
        solution_md=text(q["solution_md"]),
        preset_version=pv,
        params_override=q["params_override"],
        difficulty=q["difficulty"],
        topics=q["topics"],
        estimated_time_seconds=q["estimated_time_seconds"],
        shuffle_options=q["shuffle_options"],
        group=group,
        created_by=actor,
    )


def _variant(variant_key: str | None) -> dict:
    return {"variant_key": variant_key} if variant_key and _has_variant_field() else {}


def _place(exam: Exam, placed: dict, created_nodes: dict, plan: _Plan, counts: _Counts) -> None:
    """Create the ExamItems. New nodes get archive order; existing nodes get insert/append semantics."""
    for dest, groups_of_items in placed.items():
        if dest[0] == "new":
            node = created_nodes[dest[1]]
            order = 0
            for _, items in groups_of_items:
                for question, pin, variant in items:
                    ExamItem.objects.create(
                        exam=exam, node=node, question=question, order=order, pin_position=pin, **_variant(variant)
                    )
                    order += 1
                    counts.add("items_placed")
            continue
        node = plan.target_nodes[dest[1]]
        current = list(node.items.order_by("order"))
        inserts: dict[int, list] = defaultdict(list)
        appended: list = []
        for position, items in groups_of_items:
            if position is None:
                appended.extend(items)
            else:
                inserts[min(position, len(current))].extend(items)
        ordered: list = []  # ExamItem (existing) or (Question, pin) tuple (new)
        for index in range(len(current) + 1):
            ordered.extend(inserts.get(index, []))
            if index < len(current):
                ordered.append(current[index])
        ordered.extend(appended)
        moved = []
        for order, entry in enumerate(ordered):
            if isinstance(entry, ExamItem):
                if entry.order != order:
                    entry.order = order
                    moved.append(entry)
            else:
                question, pin, variant = entry
                ExamItem.objects.create(
                    exam=exam, node=node, question=question, order=order, pin_position=pin, **_variant(variant)
                )
                counts.add("items_placed")
        if moved:
            ExamItem.objects.bulk_update(moved, ["order"])
