"""
Question bank services: validation reports and serialisation helpers.

Questions are saved even when incomplete (the builder autosaves drafts);
problems are reported as ``issues``. Only publication of an examination
rejects questions with errors.
"""

from __future__ import annotations

import re
from fractions import Fraction

from apps.grading import api as grading
from apps.grading.numbers import display_score, fraction_to_str

from .fingerprint import normalise_text
from .models import Question


def resolved_grading(question: Question) -> tuple[str | None, dict]:
    """(strategy, resolved params) for a question, or (None, {}) when no preset is set."""
    pv = question.preset_version
    if pv is None:
        return None, {}
    return pv.strategy, grading.resolve_params(pv.params, question.params_override)


_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"))
_ANY_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(\s*<?[^)\s>]+>?(?:\s+\"[^\"]*\")?\s*\)")


def content_is_blank(markdown: str | None) -> bool:
    """True when there is nothing a student could read. An image counts as content."""
    return not (markdown or "").translate(_ZERO_WIDTH).strip()


def is_image_only(markdown: str | None) -> bool:
    text = _ANY_IMAGE_RE.sub("", (markdown or "").translate(_ZERO_WIDTH))
    return bool(_ANY_IMAGE_RE.search(markdown or "")) and not normalise_text(text)


def _has_blank_alt(markdown: str | None) -> bool:
    return any(not m.group(1).strip() for m in _ANY_IMAGE_RE.finditer(markdown or ""))


def question_issues(question: Question) -> list[grading.Issue]:
    """Every problem that would block publication of an exam containing this question."""
    issues: list[grading.Issue] = []
    if question.type not in grading.QUESTION_TYPES:
        return [grading.Issue("error", "unknown_type", f"Unknown question type '{question.type}'.", "type")]
    if content_is_blank(question.content_md) and not question.group_id:
        issues.append(grading.Issue("error", "empty_content", "The question has no content.", "content_md"))
    elif is_image_only(question.content_md) and _has_blank_alt(question.content_md):
        issues.append(
            grading.Issue(
                "warning",
                "image_only_without_alt",
                "The question is only an image with no alt text; add a short description for accessibility.",
                "content_md",
            )
        )
    issues += grading.validate_definition(question.type, question.definition or {})
    issues += grading.validate_answer_key(question.type, question.definition or {}, question.answer_key or {})
    strategy, params = resolved_grading(question)
    if strategy is None:
        issues.append(grading.Issue("error", "missing_preset", "Choose a grading preset.", "preset_version"))
    elif not any(i.level == "error" for i in issues):
        issues += grading.validate_question_grading(
            question.type, question.definition or {}, question.answer_key or {}, strategy, params
        )
    if not (question.solution_md or "").strip():
        issues.append(grading.Issue("warning", "missing_solution", "No detailed solution has been written.", "solution_md"))
    return issues


def grading_overview(question: Question) -> dict | None:
    """Bounds and marking summary when the question's grading is valid, else None."""
    strategy, params = resolved_grading(question)
    if strategy is None:
        return None
    try:
        low, high = grading.score_bounds(
            question.type, question.definition or {}, question.answer_key or {}, strategy, params
        )
        summary = grading.marking_summary(question.type, strategy, params)
    except Exception:  # invalid configuration: the issues list explains why
        return None
    return {
        "min_score": fraction_to_str(Fraction(low)),
        "max_score": fraction_to_str(Fraction(high)),
        "max_score_display": display_score(Fraction(high)),
        "marking_summary": summary,
    }


def serialize_verification(question: Question) -> dict:
    by = question.verified_by
    return {
        "status": question.verification_status,
        "verified_by": (by.public_name if by else None),
        "verified_at": question.verified_at.isoformat() if question.verified_at else None,
        "note": question.verification_note,
        "source": question.source,
    }


def possible_duplicates(question: Question, limit: int = 10) -> list[dict]:
    """Other questions with the same normalised content fingerprint (archived ones included, flagged)."""
    if not question.content_fingerprint or question._state.adding:
        return []
    rows = (
        Question.objects.filter(content_fingerprint=question.content_fingerprint)
        .exclude(pk=question.pk)
        .order_by("-updated_at")[:limit]
    )
    return [
        {
            "id": str(r.id),
            "external_id": r.external_id,
            "title": r.title or (r.content_md or "")[:80],
            "is_archived": r.is_archived,
            "verification_status": r.verification_status,
        }
        for r in rows
    ]


def serialize_question(question: Question, *, with_issues: bool = True, brief: bool = False) -> dict:
    pv = question.preset_version
    data = {
        "id": str(question.id),
        "external_id": question.external_id,
        "type": question.type,
        "title": question.title,
        "difficulty": question.difficulty,
        "topics": question.topics or [],
        "estimated_time_seconds": question.estimated_time_seconds,
        "preset": (
            {"key": pv.preset.key, "version": pv.version, "name": pv.preset.name, "strategy": pv.strategy, "ref": pv.ref}
            if pv
            else None
        ),
        "group_id": str(question.group_id) if question.group_id else None,
        "revision": question.revision,
        "is_archived": question.is_archived,
        "updated_at": question.updated_at.isoformat() if question.updated_at else None,
        "verification": serialize_verification(question),
        "verification_status": question.verification_status,
        "source": question.source,
        "has_image": question.has_image,
        "has_solution": bool((question.solution_md or "").strip()),
    }
    if hasattr(question, "has_duplicates"):  # annotated by the list view
        data["has_duplicates"] = bool(question.has_duplicates)
    if not brief:
        data.update(
            {
                "content_md": question.content_md,
                "definition": question.definition or {},
                "answer_key": question.answer_key or {},
                "solution_md": question.solution_md,
                "params_override": question.params_override,
                "shuffle_options": question.shuffle_options,
                "group": (
                    {"id": str(question.group.id), "title": question.group.title, "content_md": question.group.content_md}
                    if question.group_id
                    else None
                ),
                "possible_duplicates": possible_duplicates(question),
                "usage": [
                    {"exam_id": str(p.exam_id), "exam_title": p.exam.title, "exam_status": p.exam.status}
                    for p in question.placements.select_related("exam").all()
                ],
            }
        )
    else:
        data["snippet"] = (question.content_md or "")[:160]
    if with_issues:
        issues = question_issues(question)
        data["issues"] = [i.to_dict() for i in issues]
        data["error_count"] = sum(1 for i in issues if i.level == "error")
        data["grading"] = grading_overview(question) if data["error_count"] == 0 else None
    return data
