"""
Question bank services: validation reports and serialisation helpers.

Questions are saved even when incomplete (the builder autosaves drafts);
problems are reported as ``issues``. Only publication of an examination
rejects questions with errors.
"""

from __future__ import annotations

from fractions import Fraction

from apps.grading import api as grading
from apps.grading.numbers import display_score, fraction_to_str

from .models import Question


def resolved_grading(question: Question) -> tuple[str | None, dict]:
    """(strategy, resolved params) for a question, or (None, {}) when no preset is set."""
    pv = question.preset_version
    if pv is None:
        return None, {}
    return pv.strategy, grading.resolve_params(pv.params, question.params_override)


def question_issues(question: Question) -> list[grading.Issue]:
    """Every problem that would block publication of an exam containing this question."""
    issues: list[grading.Issue] = []
    if question.type not in grading.QUESTION_TYPES:
        return [grading.Issue("error", "unknown_type", f"Unknown question type '{question.type}'.", "type")]
    if not (question.content_md or "").strip() and not question.group_id:
        issues.append(grading.Issue("error", "empty_content", "The question has no content.", "content_md"))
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
    }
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
