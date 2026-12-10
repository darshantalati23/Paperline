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

from apps.common.errors import ApiError, conflict, validation_error
from apps.common.models import audit
from apps.grading.api import Issue
from apps.grading.numbers import display_score, fraction_to_str, parse_number
from apps.questions.services import grading_overview, question_issues

from .models import Exam, ExamItem, ExamStatus, ExamVersion, NodeKind, SectionNode
from .policies import normalise_policies
from .snapshot import build_snapshot, content_hash
from .templates import DEFAULT_INSTRUCTIONS, get_template
from .timing_rules import config_from_exam, validate_timing


def bump_revision(exam: Exam) -> None:
    Exam.objects.filter(pk=exam.pk).update(draft_revision=F("draft_revision") + 1, updated_at=timezone.now())


def top_sections(exam: Exam) -> list[SectionNode]:
    return list(exam.nodes.filter(parent__isnull=True).order_by("order", "title"))


# --- Creation ------------------------------------------------------------------------


@transaction.atomic
def create_exam(*, title: str, template_key: str, actor) -> Exam:
    template = get_template(template_key)
    exam = Exam.objects.create(
        title=title.strip() or "Untitled examination",
        description="",
        instructions_md=DEFAULT_INSTRUCTIONS,
        template_key=template_key if template_key else "custom",
        policies=normalise_policies(template["policies"]),
        created_by=actor,
        **template["timing"],
    )
    for s_index, s in enumerate(template["sections"]):
        section = SectionNode.objects.create(
            exam=exam,
            kind=NodeKind.SECTION,
            title=s["title"],
            order=s_index,
            duration_seconds=s.get("duration_seconds"),
        )
        for sub_index, sub in enumerate(s.get("subsections", [])):
            SectionNode.objects.create(
                exam=exam, parent=section, kind=NodeKind.SUBSECTION, title=sub["title"], order=sub_index
            )
    audit(actor, "exam.create", "exam", exam.id, template=template_key)
    return exam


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
        policies=src.policies,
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
            pin_position=item.pin_position,
        )
    audit(actor, "exam.duplicate", "exam", copy.id, source=str(src.id))
    return copy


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
    missing_solutions = 0

    def describe_items(node_items: list[ExamItem], node) -> tuple[list[dict], Fraction, Counter]:
        nonlocal number, grand_total, missing_solutions
        rows = []
        node_total = Fraction(0)
        node_types: Counter = Counter()
        for item in node_items:
            q = item.question
            number += 1
            q_issues = question_issues(q)
            overview = grading_overview(q) if not any(i.level == "error" for i in q_issues) else None
            max_score = parse_number(overview["max_score"]) if overview else Fraction(0)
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
            "missing_solutions": missing_solutions,
            "presets": [{"ref": ref, "name": preset_names[ref], "count": n} for ref, n in preset_usage.most_common()],
        },
        "sections": section_rows,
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
