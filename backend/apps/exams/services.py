"""
Examination authoring services: creation, structure editing, the paper
summary / validation report, duplication and publication.

All mutations of a draft bump ``Exam.draft_revision`` so that two builder
tabs can detect each other's changes.
"""

from __future__ import annotations

from collections import Counter
from fractions import Fraction

from django.db import transaction
from django.db.models import F, Max
from django.utils import timezone
from pydantic import ValidationError as PydanticValidationError

from apps.common.errors import ApiError, conflict, not_found, validation_error
from apps.common.models import audit
from apps.grading.api import Issue
from apps.grading.numbers import display_score, fraction_to_str, parse_number
from apps.questions.services import grading_overview, question_issues

from .models import Accommodation, Exam, ExamItem, ExamStatus, ExamTemplate, ExamVersion, NodeKind, SectionNode
from . import paper_checks
from .policies import normalise_node_policies, normalise_policies
from .snapshot import build_snapshot, content_hash
from .templates import DEFAULT_INSTRUCTIONS, get_template
from .timing_rules import config_from_exam, validate_timing


def bump_revision(exam: Exam) -> None:
    Exam.objects.filter(pk=exam.pk).update(draft_revision=F("draft_revision") + 1, updated_at=timezone.now())


def top_sections(exam: Exam) -> list[SectionNode]:
    return list(exam.nodes.filter(parent__isnull=True).order_by("order", "title"))


# --- Creation ------------------------------------------------------------------------


USER_TEMPLATE_PREFIX = "user:"
_TIMING_TEMPLATE_FIELDS = (
    "timing_mode", "duration_seconds", "late_entry_seconds", "allow_shortened_attempts", "sectional_timing", "hard_close",
)


def resolve_template(template_key: str) -> dict:
    """Template payload for a built-in key or ``user:<uuid>``; raises a 400 for anything else."""
    from .templates import TEMPLATES

    if template_key.startswith(USER_TEMPLATE_PREFIX):
        try:
            row = ExamTemplate.objects.filter(pk=template_key[len(USER_TEMPLATE_PREFIX):]).first()
        except (ValueError, TypeError):
            row = None
        if row is None:
            raise validation_error("Unknown exam template.", {"template": template_key})
        return row.payload
    if template_key not in TEMPLATES:
        raise validation_error("Unknown exam template.", {"template": template_key})
    return get_template(template_key)


def _build_sections(exam: Exam, specs: list[dict]) -> list[SectionNode]:
    created = []
    for s_index, spec in enumerate(specs):
        section = SectionNode.objects.create(
            exam=exam, kind=NodeKind.SECTION, title=spec["title"], order=s_index,
            instructions_md=spec.get("instructions_md", ""), duration_seconds=spec.get("duration_seconds"),
            settings=spec.get("settings") or {},
        )
        created.append(section)
        for sub_index, sub in enumerate(spec.get("subsections", [])):
            SectionNode.objects.create(
                exam=exam, parent=section, kind=NodeKind.SUBSECTION, title=sub["title"], order=sub_index,
                instructions_md=sub.get("instructions_md", ""), settings=sub.get("settings") or {},
            )
    return created


@transaction.atomic
def create_exam(*, title: str, template_key: str, actor) -> Exam:
    """New draft from a built-in template (``jee``...) or a user template (``user:<uuid>``)."""
    template = resolve_template(template_key or "custom")
    policies = dict(template.get("policies") or {})
    exam = Exam.objects.create(
        title=title.strip() or "Untitled examination",
        description="",
        instructions_md=template.get("instructions_md") or DEFAULT_INSTRUCTIONS,
        template_key=template_key if template_key else "custom",
        policies=normalise_policies(policies),
        created_by=actor,
        **{k: v for k, v in template["timing"].items() if k in _TIMING_TEMPLATE_FIELDS},
    )
    sections = _build_sections(exam, template["sections"])
    choice = template.get("section_choice")
    if choice:
        ids = [str(sections[i].id) for i in choice["section_indexes"] if i < len(sections)]
        exam.policies = normalise_policies({**exam.policies, "section_choice": {"choose": choice["choose"], "section_ids": ids}})
        exam.save(update_fields=["policies"])
    audit(actor, "exam.create", "exam", exam.id, template=template_key)
    return exam


def _remap_policy_sections(src: Exam) -> dict:
    """Policies are copied verbatim; ``section_choice`` ids are re-mapped after the nodes exist."""
    policies = dict(src.policies or {})
    choice = policies.get("section_choice")
    if choice:
        policies["section_choice"] = {"choose": choice["choose"], "section_ids": [str(sid) for sid in choice["section_ids"]]}
    return policies


@transaction.atomic
def duplicate_exam(src: Exam, actor) -> Exam:
    """Copy the draft structure. Questions are *shared* bank entries, not copied."""
    copy = Exam.objects.create(
        title=f"{src.title} (copy)",
        description=src.description,
        instructions_md=src.instructions_md,
        template_key=src.template_key,
        timing_mode=src.timing_mode,
        duration_seconds=src.duration_seconds,
        opens_at=src.opens_at,
        closes_at=src.closes_at,
        late_entry_seconds=src.late_entry_seconds,
        latest_start_at=src.latest_start_at,
        allow_shortened_attempts=src.allow_shortened_attempts,
        sectional_timing=src.sectional_timing,
        hard_close=src.hard_close,
        policies=_remap_policy_sections(src),
        created_by=actor,
    )
    node_map: dict = {}  # source node id -> copied node
    sections = src.nodes.filter(parent__isnull=True).order_by("order")
    for section in sections:
        new_section = SectionNode.objects.create(
            exam=copy, kind=section.kind, title=section.title, instructions_md=section.instructions_md,
            order=section.order, duration_seconds=section.duration_seconds, settings=section.settings,
            external_id=section.external_id,
        )
        node_map[section.id] = new_section
        for sub in section.children.order_by("order"):
            node_map[sub.id] = SectionNode.objects.create(
                exam=copy, parent=new_section, kind=sub.kind, title=sub.title, instructions_md=sub.instructions_md,
                order=sub.order, settings=sub.settings, external_id=sub.external_id,
            )
    for item in src.items.order_by("order"):
        ExamItem.objects.create(
            exam=copy, node=node_map[item.node_id], question=item.question, order=item.order,
            pin_position=item.pin_position, variant_key=item.variant_key,
        )
    choice = (copy.policies or {}).get("section_choice")
    if choice:  # section ids of the source become the copy's section ids
        by_source = {str(k): v for k, v in node_map.items()}
        copy.policies = {**copy.policies, "section_choice": {
            "choose": choice["choose"], "section_ids": [str(by_source[sid].id) for sid in choice["section_ids"] if sid in by_source]}}
        copy.save(update_fields=["policies"])
    audit(actor, "exam.duplicate", "exam", copy.id, source=str(src.id))
    return copy


def validate_node_settings(raw) -> dict:
    """Normalised node policies; a 400 ``validation_error`` with details for bad input."""
    try:
        return normalise_node_policies(raw if isinstance(raw, dict) else {})
    except PydanticValidationError as exc:
        raise validation_error("Invalid section settings.", {"settings": exc.errors(include_url=False, include_context=False)})


# --- Structure editing ---------------------------------------------------------------


def next_order(qs) -> int:
    current = qs.aggregate(m=Max("order"))["m"]
    return 0 if current is None else current + 1


@transaction.atomic
def add_node(exam: Exam, *, kind: str, title: str, parent: SectionNode | None, **fields) -> SectionNode:
    if kind == NodeKind.SUBSECTION:
        if parent is None or parent.kind != NodeKind.SECTION or parent.exam_id != exam.id:
            raise validation_error("A subsection must belong to a section of this examination.")
    elif parent is not None:
        raise validation_error("Sections are top-level; use kind=subsection inside a section.")
    if "settings" in fields:
        fields["settings"] = validate_node_settings(fields["settings"])
    siblings = exam.nodes.filter(parent=parent)
    node = SectionNode.objects.create(
        exam=exam, kind=kind, title=title.strip() or "Untitled", parent=parent, order=next_order(siblings), **fields
    )
    bump_revision(exam)
    return node


@transaction.atomic
def delete_node(node: SectionNode) -> None:
    """Delete a section/subsection and its placements (bank questions are kept)."""
    exam = node.exam
    node.delete()
    bump_revision(exam)


@transaction.atomic
def add_items(exam: Exam, node: SectionNode, question_ids: list) -> list[ExamItem]:
    from apps.questions.models import Question

    if node.exam_id != exam.id:
        raise validation_error("That section belongs to another examination.")
    existing = set(exam.items.values_list("question_id", flat=True))
    questions = {str(q.id): q for q in Question.objects.filter(pk__in=question_ids)}
    created = []
    order = next_order(node.items.all())
    for qid in question_ids:
        q = questions.get(str(qid))
        if q is None:
            raise validation_error(f"Unknown question {qid}.")
        if q.id in existing:
            raise conflict("question_already_in_exam", f"'{q.title or q.external_id or q.id}' is already in this examination.")
        created.append(ExamItem.objects.create(exam=exam, node=node, question=q, order=order))
        existing.add(q.id)
        order += 1
    bump_revision(exam)
    return created


@transaction.atomic
def apply_structure(exam: Exam, layout: list[dict]) -> None:
    """Re-order/re-parent the whole tree in one transaction.

    ``layout`` = [{"id": section, "items": [item ids], "subsections": [{"id", "items": [...]}]}].
    It must mention every existing node and item exactly once, so a stale
    client cannot silently drop anything.
    """
    nodes = {str(n.id): n for n in exam.nodes.all()}
    items = {str(i.id): i for i in exam.items.all()}
    seen_nodes: list[str] = []
    seen_items: list[str] = []
    for s_index, s in enumerate(layout):
        section = nodes.get(str(s.get("id")))
        if section is None or section.kind != NodeKind.SECTION:
            raise validation_error("Layout references an unknown section.")
        seen_nodes.append(str(section.id))
        section.order = s_index
        section.parent = None
        for i_index, item_id in enumerate(s.get("items", [])):
            item = items.get(str(item_id))
            if item is None:
                raise validation_error("Layout references an unknown question placement.")
            item.node = section
            item.order = i_index
            seen_items.append(str(item.id))
        for sub_index, sub_layout in enumerate(s.get("subsections", [])):
            sub = nodes.get(str(sub_layout.get("id")))
            if sub is None or sub.kind != NodeKind.SUBSECTION:
                raise validation_error("Layout references an unknown subsection.")
            seen_nodes.append(str(sub.id))
            sub.parent = section
            sub.order = sub_index
            for i_index, item_id in enumerate(sub_layout.get("items", [])):
                item = items.get(str(item_id))
                if item is None:
                    raise validation_error("Layout references an unknown question placement.")
                item.node = sub
                item.order = i_index
                seen_items.append(str(item.id))
    if sorted(seen_nodes) != sorted(nodes) or sorted(seen_items) != sorted(items):
        raise conflict("stale_layout", "The paper changed in another tab. Reload before reordering.")
    SectionNode.objects.bulk_update(list(nodes.values()), ["order", "parent"])
    ExamItem.objects.bulk_update(list(items.values()), ["order", "node"])
    bump_revision(exam)


# --- Settings ----------------------------------------------------------------------------


def apply_settings(exam: Exam, data: dict) -> None:
    """Update scalar settings and policies (validated by the view's serializer)."""
    if "policies" in data:
        try:
            exam.policies = normalise_policies(data.pop("policies"))
        except PydanticValidationError as exc:
            raise validation_error("Invalid examination policies.", {"policies": exc.errors(include_url=False)})
    for key, value in data.items():
        setattr(exam, key, value)


# --- Summary and validation ----------------------------------------------------------------


def _issue(level: str, code: str, message: str, **where) -> dict:
    return {"level": level, "code": code, "message": message, **where}


def paper_report(exam: Exam) -> dict:
    """Paper summary: hierarchy, counts, marks, keys, presets, warnings and blocking errors."""
    sections = top_sections(exam)
    items = list(
        exam.items.select_related("question__preset_version__preset", "question__group").order_by("order")
    )
    by_node: dict = {}
    for item in items:
        by_node.setdefault(item.node_id, []).append(item)

    issues: list[dict] = []
    if not exam.title.strip():
        issues.append(_issue("error", "title_missing", "Give the examination a title.", path="title"))

    try:
        normalise_policies(exam.policies)
    except PydanticValidationError:
        issues.append(_issue("error", "policies_invalid", "Examination policies are invalid.", path="policies"))

    for t in validate_timing(config_from_exam(exam, sections)):
        issues.append(_issue(t.level, t.code, t.message, path=t.path))

    number = 0
    totals_by_type: Counter = Counter()
    preset_usage: Counter = Counter()
    preset_names: dict[str, str] = {}
    grand_total = Fraction(0)
    grand_min = Fraction(0)
    min_known = True
    missing_solutions = 0
    max_by_item: dict = {}
    numbers: dict = {}

    def describe_items(node_items: list[ExamItem], node) -> tuple[list[dict], Fraction, Counter]:
        nonlocal number, grand_total, grand_min, min_known, missing_solutions
        rows = []
        node_total = Fraction(0)
        node_types: Counter = Counter()
        for item in node_items:
            q = item.question
            number += 1
            q_issues = question_issues(q)
            overview = grading_overview(q) if not any(i.level == "error" for i in q_issues) else None
            max_score = parse_number(overview["max_score"]) if overview else Fraction(0)
            max_by_item[item.id] = max_score
            numbers[item.id] = number
            if overview:
                grand_min += parse_number(overview["min_score"])
            else:
                min_known = False
            node_total += max_score
            node_types[q.type] += 1
            totals_by_type[q.type] += 1
            if q.preset_version:
                preset_usage[q.preset_version.ref] += 1
                preset_names[q.preset_version.ref] = q.preset_version.preset.name
            has_solution = bool((q.solution_md or "").strip())
            if not has_solution:
                missing_solutions += 1
            for i in q_issues:
                issues.append(
                    _issue(
                        i.level, i.code, f"Q{number}: {i.message}", path=i.path,
                        question_id=str(q.id), item_id=str(item.id), node_id=str(node.id),
                    )
                )
            rows.append(
                {
                    "item_id": str(item.id),
                    "question_id": str(q.id),
                    "number": number,
                    "title": q.title or (q.content_md or "")[:80],
                    "external_id": q.external_id,
                    "type": q.type,
                    "preset_ref": q.preset_version.ref if q.preset_version else None,
                    "max_score": fraction_to_str(max_score),
                    "max_score_display": display_score(max_score),
                    "min_score": overview["min_score"] if overview else None,
                    "variant_key": item.variant_key,
                    "verification_status": getattr(q, "verification_status", None),
                    "marking_summary": overview["marking_summary"] if overview else None,
                    "has_answer_key": bool(q.answer_key),
                    "has_solution": has_solution,
                    "error_count": sum(1 for i in q_issues if i.level == "error"),
                    "warning_count": sum(1 for i in q_issues if i.level == "warning"),
                    "group_id": str(q.group_id) if q.group_id else None,
                    "pin_position": item.pin_position,
                }
            )
        grand_total += node_total
        return rows, node_total, node_types

    def check_groups(node_items: list[ExamItem], node) -> None:
        """Passage-group members must be contiguous within one node."""
        seen_closed: set = set()
        previous = None
        for item in node_items:
            gid = item.question.group_id
            if gid is not None and gid != previous and gid in seen_closed:
                issues.append(
                    _issue("error", "group_not_contiguous",
                           f"Questions of passage '{item.question.group.title or gid}' must be next to each other.",
                           node_id=str(node.id))
                )
            if previous is not None and previous != gid:
                seen_closed.add(previous)
            previous = gid

    group_nodes: dict = {}
    section_rows = []
    for section in sections:
        direct = by_node.get(section.id, [])
        check_groups(direct, section)
        rows, total, types = describe_items(direct, section)
        sub_rows = []
        for sub in section.children.order_by("order", "title"):
            sub_items = by_node.get(sub.id, [])
            check_groups(sub_items, sub)
            s_rows, s_total, s_types = describe_items(sub_items, sub)
            total += s_total
            types.update(s_types)
            if not sub_items:
                issues.append(_issue("warning", "empty_subsection", f"Subsection '{sub.title}' has no questions.",
                                     node_id=str(sub.id)))
            for it in sub_items:
                if it.question.group_id:
                    group_nodes.setdefault(it.question.group_id, set()).add(sub.id)
            sub_rows.append(
                {"id": str(sub.id), "kind": sub.kind, "title": sub.title, "question_count": len(sub_items),
                 "max_score": fraction_to_str(s_total), "max_score_display": display_score(s_total),
                 "by_type": dict(s_types), "questions": s_rows}
            )
        for it in direct:
            if it.question.group_id:
                group_nodes.setdefault(it.question.group_id, set()).add(section.id)
        count = len(direct) + sum(r["question_count"] for r in sub_rows)
        if count == 0:
            issues.append(_issue("error", "empty_section", f"Section '{section.title}' has no questions.",
                                 node_id=str(section.id)))
        section_rows.append(
            {"id": str(section.id), "kind": section.kind, "title": section.title,
             "duration_seconds": section.duration_seconds, "question_count": count,
             "max_score": fraction_to_str(total), "max_score_display": display_score(total),
             "by_type": dict(types), "questions": rows, "subsections": sub_rows}
        )
    for gid, nodes in group_nodes.items():
        if len(nodes) > 1:
            issues.append(_issue("error", "group_split", "A passage group is split across sections.", group_id=str(gid)))

    if not sections:
        issues.append(_issue("error", "no_sections", "Add at least one section."))
    if not items:
        issues.append(_issue("error", "no_questions", "Add at least one question."))

    def add_issue(level: str, code: str, message: str, **where) -> None:
        issues.append(_issue(level, code, message, **where))

    delivered = paper_checks.PaperChecker(exam, sections, by_node, max_by_item, add_issue).run()
    findings = paper_checks.question_findings(exam, items, numbers, add_issue)

    errors = [i for i in issues if i["level"] == "error"]
    return {
        "exam_id": str(exam.id),
        "draft_revision": exam.draft_revision,
        "totals": {
            "sections": len(sections),
            "subsections": sum(len(s["subsections"]) for s in section_rows),
            "questions": len(items),
            "max_score": fraction_to_str(grand_total),
            "max_score_display": display_score(grand_total),
            "by_type": dict(totals_by_type),
            "min_score": fraction_to_str(grand_min) if min_known and items else None,
            "min_score_display": display_score(grand_min) if min_known and items else None,
            "delivered": delivered,
            "missing_solutions": missing_solutions,
            "presets": [{"ref": ref, "name": preset_names[ref], "count": n} for ref, n in preset_usage.most_common()],
        },
        "sections": section_rows,
        "duplicates": findings["duplicates"],
        "unverified": findings["unverified"],
        "missing_assets": findings["missing_assets"],
        "issues": issues,
        "error_count": len(errors),
        "warning_count": len(issues) - len(errors),
        "can_publish": not errors and exam.status != ExamStatus.CLOSED,
    }


# --- Publication -----------------------------------------------------------------------------


@transaction.atomic
def publish(exam_id, actor) -> ExamVersion:
    """Validate the draft and freeze it into a new immutable ExamVersion."""
    exam = Exam.objects.select_for_update().get(pk=exam_id)
    if exam.status == ExamStatus.CLOSED:
        raise conflict("exam_closed", "A closed examination cannot be published again. Duplicate it instead.")
    if exam.attempts.exists():
        raise conflict(
            "attempts_exist",
            "Students have already started this examination, so its published paper can no longer change. "
            "Duplicate the examination to publish a revised paper.",
        )
    report = paper_report(exam)
    if report["error_count"]:
        raise ApiError(
            "publish_blocked",
            f"Fix {report['error_count']} error(s) before publishing.",
            400,
            {"issues": [i for i in report["issues"] if i["level"] == "error"]},
        )
    snapshot = build_snapshot(exam, strict=True)
    version_number = (exam.versions.aggregate(m=Max("version"))["m"] or 0) + 1
    snapshot["exam"]["version"] = version_number
    version = ExamVersion.objects.create(
        exam=exam, version=version_number, snapshot=snapshot, content_hash=content_hash(snapshot), published_by=actor
    )
    exam.published_version = version
    exam.status = ExamStatus.PUBLISHED
    exam.published_at = timezone.now()
    exam.save(update_fields=["published_version", "status", "published_at", "updated_at"])
    audit(actor, "exam.publish", "exam", exam.id, version=version_number, content_hash=version.content_hash)
    return version


@transaction.atomic
def unpublish(exam_id, actor) -> Exam:
    """Withdraw a published exam back to draft while nobody has started it."""
    exam = Exam.objects.select_for_update().get(pk=exam_id)
    if exam.status != ExamStatus.PUBLISHED:
        raise conflict("not_published", "Only a published examination can be withdrawn.")
    if exam.attempts.exists():
        raise conflict("attempts_exist", "Students have already started this examination.")
    exam.status = ExamStatus.DRAFT
    exam.published_version = None
    exam.save(update_fields=["status", "published_version", "updated_at"])
    audit(actor, "exam.unpublish", "exam", exam.id)
    return exam


# --- User-defined templates --------------------------------------------------------------------------


def template_payload(exam: Exam) -> dict:
    """Structure + policies + timing defaults of an exam. No questions, no dates."""
    sections = top_sections(exam)
    policies = normalise_policies(exam.policies)
    choice = policies.pop("section_choice", None)
    payload = {
        "version": 1,
        "instructions_md": exam.instructions_md,
        "timing": {field: getattr(exam, field) for field in _TIMING_TEMPLATE_FIELDS},
        "policies": policies,
        "sections": [
            {
                "title": sec.title, "instructions_md": sec.instructions_md, "duration_seconds": sec.duration_seconds,
                "settings": normalise_node_policies(sec.settings) if _valid_settings(sec.settings) else {},
                "subsections": [
                    {"title": sub.title, "instructions_md": sub.instructions_md,
                     "settings": normalise_node_policies(sub.settings) if _valid_settings(sub.settings) else {}}
                    for sub in sec.children.order_by("order", "title")
                ],
            }
            for sec in sections
        ],
        "section_choice": None,
    }
    if choice:
        index = {str(sec.id): i for i, sec in enumerate(sections)}
        payload["section_choice"] = {
            "choose": choice["choose"], "section_indexes": [index[sid] for sid in choice["section_ids"] if sid in index],
        }
    return payload


def _valid_settings(raw) -> bool:
    try:
        normalise_node_policies(raw)
        return True
    except PydanticValidationError:
        return False


@transaction.atomic
def save_as_template(exam: Exam, *, name: str, description: str, actor) -> ExamTemplate:
    name = name.strip()
    if not name:
        raise validation_error("Give the template a name.")
    row = ExamTemplate.objects.create(name=name[:120], description=description[:500], payload=template_payload(exam), created_by=actor)
    audit(actor, "exam_template.create", "exam_template", row.id, exam_id=str(exam.id), name=row.name)
    return row


def serialize_user_template(row: ExamTemplate) -> dict:
    payload = row.payload or {}
    return {
        "id": f"{USER_TEMPLATE_PREFIX}{row.id}",
        "key": f"{USER_TEMPLATE_PREFIX}{row.id}",
        "label": row.name,
        "name": row.name,
        "description": row.description,
        "built_in": False,
        "section_titles": [s["title"] for s in payload.get("sections", [])],
        "timing_mode": (payload.get("timing") or {}).get("timing_mode"),
        "created_by": row.created_by.public_name if row.created_by else None,
        "created_at": row.created_at.isoformat(),
    }


@transaction.atomic
def delete_template(template_id, actor) -> None:
    row = ExamTemplate.objects.filter(pk=template_id).first()
    if row is None:
        raise not_found("Template not found.")
    audit(actor, "exam_template.delete", "exam_template", row.id, name=row.name)
    row.delete()


# --- Accommodations -------------------------------------------------------------------------------------


MAX_ACCOMMODATION_SECONDS = 24 * 3600


def serialize_accommodation(row: Accommodation) -> dict:
    from apps.attempts.models import Attempt, AttemptStatus

    active = Attempt.objects.filter(exam_id=row.exam_id, user_id=row.user_id, status=AttemptStatus.IN_PROGRESS).first()
    return {
        "id": str(row.id),
        "exam_id": str(row.exam_id),
        "user": {"id": row.user_id, "username": row.user.username, "display_name": row.user.public_name, "email": row.user.email},
        "extra_seconds": row.extra_seconds,
        "note": row.note,
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
        # An accommodation applies to attempts that start afterwards; a running attempt keeps its deadline
        # (use POST attempts/<id>/adjust-deadline for that one).
        "running_attempt_id": str(active.pk) if active else None,
    }


def _accommodation_user(data: dict):
    from apps.accounts.models import User

    qs = User.objects.filter(role="student")
    user = None
    if data.get("user_id") is not None:
        user = qs.filter(pk=data["user_id"]).first()
    elif data.get("email"):
        user = qs.filter(email__iexact=data["email"].strip()).first()
    elif data.get("username"):
        user = qs.filter(username=data["username"]).first()
    if user is None:
        raise validation_error("Unknown student. Provide user_id, email or username of a student account.")
    return user


@transaction.atomic
def create_accommodation(exam: Exam, data: dict, actor) -> Accommodation:
    if exam.status == ExamStatus.CLOSED:
        raise conflict("exam_closed", "This examination is closed.")
    user = _accommodation_user(data)
    if Accommodation.objects.filter(exam=exam, user=user).exists():
        raise conflict("accommodation_exists", "This student already has an accommodation; edit it instead.")
    row = Accommodation.objects.create(
        exam=exam, user=user, extra_seconds=data["extra_seconds"], note=data.get("note", ""), created_by=actor
    )
    audit(actor, "accommodation.create", "exam", exam.id, exam_id=str(exam.id), user_id=user.pk, extra_seconds=row.extra_seconds)
    return row


@transaction.atomic
def update_accommodation(row: Accommodation, data: dict, actor) -> Accommodation:
    for field in ("extra_seconds", "note"):
        if field in data:
            setattr(row, field, data[field])
    row.save()
    audit(actor, "accommodation.update", "exam", row.exam_id, exam_id=str(row.exam_id), user_id=row.user_id, extra_seconds=row.extra_seconds)
    return row


@transaction.atomic
def delete_accommodation(row: Accommodation, actor) -> None:
    audit(actor, "accommodation.delete", "exam", row.exam_id, exam_id=str(row.exam_id), user_id=row.user_id)
    row.delete()


# --- Bulk item operations --------------------------------------------------------------------------------


BULK_ACTIONS = ("move", "remove", "pin", "unpin", "set_variant")


@transaction.atomic
def bulk_items(exam: Exam, *, item_ids: list, action: str, node_id=None, variant_key=None, actor=None) -> dict:
    """Apply one action to many placements atomically (all or nothing)."""
    if action not in BULK_ACTIONS:
        raise validation_error(f"action must be one of {', '.join(BULK_ACTIONS)}.")
    if not isinstance(item_ids, list) or not item_ids:
        raise validation_error("Provide a non-empty item_ids list.")
    wanted = list(dict.fromkeys(str(i) for i in item_ids))
    items = {str(i.id): i for i in exam.items.select_for_update().select_related("node")}
    unknown = [i for i in wanted if i not in items]
    if unknown:
        raise validation_error("Some placements do not belong to this examination.", {"item_ids": unknown})
    chosen = sorted((items[i] for i in wanted), key=lambda it: (it.node.order, it.node.parent_id is not None, it.order))
    if action == "move":
        node = exam.nodes.filter(pk=node_id).first() if node_id else None
        if node is None:
            raise validation_error("Provide the target node_id.")
        order = next_order(node.items.exclude(pk__in=[i.pk for i in chosen]))
        for item in chosen:
            item.node, item.order = node, order
            order += 1
        ExamItem.objects.bulk_update(chosen, ["node", "order"])
    elif action == "remove":
        ExamItem.objects.filter(pk__in=[i.pk for i in chosen]).delete()
    elif action in ("pin", "unpin"):
        for item in chosen:
            item.pin_position = action == "pin"
        ExamItem.objects.bulk_update(chosen, ["pin_position"])
    else:  # set_variant
        key = (variant_key or "").strip()
        if len(key) > 64:
            raise validation_error("variant_key is at most 64 characters.")
        for item in chosen:
            item.variant_key = key
        ExamItem.objects.bulk_update(chosen, ["variant_key"])
    bump_revision(exam)
    audit(actor, "exam.items_bulk", "exam", exam.id, bulk_action=action, count=len(chosen), node_id=str(node_id) if node_id else None)
    return {"action": action, "count": len(chosen)}


_COPY_SKIP = {
    "id", "external_id", "revision", "created_at", "updated_at", "created_by", "content_fingerprint",
    "verification_status", "verified_by", "verified_at", "verification_note",
}


@transaction.atomic
def duplicate_items(exam: Exam, *, item_ids: list, actor) -> list[ExamItem]:
    """Copy the bank questions behind the selected placements and place each copy right
    after its original (same section / subsection, same pin; no variant key)."""
    from apps.questions.models import Question

    if not isinstance(item_ids, list) or not item_ids:
        raise validation_error("Provide a non-empty item_ids list.")
    wanted = list(dict.fromkeys(str(i) for i in item_ids))
    items = {str(i.id): i for i in exam.items.select_for_update().select_related("question")}
    unknown = [i for i in wanted if i not in items]
    if unknown:
        raise validation_error("Some placements do not belong to this examination.", {"item_ids": unknown})
    copies_after: dict = {}  # original item id -> new item
    created: list[ExamItem] = []
    for item_id in wanted:
        original = items[item_id]
        src = original.question
        values = {f.name: getattr(src, f.name) for f in Question._meta.concrete_fields if f.name not in _COPY_SKIP}
        values["title"] = f"{src.title} (copy)"[:200] if src.title else ""
        values["created_by"] = actor if getattr(actor, "pk", None) else None
        copy = Question.objects.create(**values)
        new_item = ExamItem.objects.create(
            exam=exam, node=original.node, question=copy, order=original.order, pin_position=original.pin_position
        )
        copies_after[original.id] = new_item
        created.append(new_item)
    # Re-number every affected node: copies directly after their originals.
    for node_id in {i.node_id for i in items.values() if i.id in copies_after}:
        ordered = list(ExamItem.objects.filter(node_id=node_id).order_by("order", "id"))
        sequence: list[ExamItem] = []
        copy_ids = {c.id for c in created}
        for it in [i for i in ordered if i.id not in copy_ids]:
            sequence.append(it)
            if it.id in copies_after:
                sequence.append(copies_after[it.id])
        for index, it in enumerate(sequence):
            it.order = index
        ExamItem.objects.bulk_update(sequence, ["order"])
    bump_revision(exam)
    audit(actor, "exam.items_duplicate", "exam", exam.id, count=len(created))
    return created
