"""
Bulk operations on bank questions (``POST /api/admin/questions/bulk``).

All items are processed inside one database transaction.  Each item runs in its
own savepoint so a failure is reported *per item*; with ``atomic`` (the
default) any failed item rolls the whole request back, with ``atomic: false``
the successful items are kept.  Either way the response lists one result per
requested id.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from apps.common.errors import ApiError, validation_error
from apps.common.models import audit
from apps.grading import api as grading

from .models import Difficulty, Question, Verification
from .services import question_issues

MAX_ITEMS = 200
ACTIONS = (
    "set_preset",
    "set_difficulty",
    "add_topics",
    "remove_topics",
    "set_estimated_time",
    "set_verification",
    "archive",
    "unarchive",
    "duplicate",
)


class ItemError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass
class _Ctx:
    actor: object
    value: object
    results: dict


def _clean_topics(value) -> list[str]:
    if not isinstance(value, list) or not value or len(value) > 20:
        raise validation_error("'value' must be a list of 1 to 20 topic names.")
    topics: dict[str, None] = {}
    for t in value:
        if not isinstance(t, str) or not t.strip() or len(t.strip()) > 60:
            raise validation_error("Topics must be non-empty strings of at most 60 characters.")
        topics.setdefault(t.strip(), None)
    return list(topics)


def validate_value(action: str, value):
    """Check and normalise the action's ``value`` once, before touching any question."""
    from .views import resolve_preset_ref

    if action == "set_preset":
        if not isinstance(value, str) or not value:
            raise validation_error("'value' must be a preset reference such as 'mcq-4-1@1'.")
        return resolve_preset_ref(value)
    if action == "set_difficulty":
        if value not in {c for c, _ in Difficulty.choices}:
            raise validation_error("'value' must be '', 'easy', 'medium' or 'hard'.")
        return value
    if action in ("add_topics", "remove_topics"):
        return _clean_topics(value)
    if action == "set_estimated_time":
        if value is not None and (isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 36_000):
            raise validation_error("'value' must be a number of seconds (0-36000) or null.")
        return value
    if action == "set_verification":
        if isinstance(value, str):
            value = {"status": value}
        if not isinstance(value, dict) or value.get("status") not in {c for c, _ in Verification.choices}:
            raise validation_error("'value' must be a status or {status, note} with status unverified|verified|needs_review.")
        note = value.get("note", "")
        if not isinstance(note, str) or len(note) > 2000:
            raise validation_error("The note must be text of at most 2000 characters.")
        return {"status": value["status"], "note": note.strip()}
    return None  # archive / unarchive / duplicate take no value


def _apply(question: Question, action: str, value, ctx: _Ctx) -> dict | None:
    from .views import duplicate_question

    if action == "set_preset":
        pv = value
        types = next((s["types"] for s in grading.strategy_catalogue() if s["key"] == pv.strategy), None)
        if types is not None and question.type not in types:
            raise ItemError("preset_not_applicable", f"Preset {pv.ref} cannot grade {question.type} questions.")
        question.preset_version = pv
        question.params_override = None
    elif action == "set_difficulty":
        question.difficulty = value
    elif action == "add_topics":
        merged = dict.fromkeys([*(question.topics or []), *value])
        if len(merged) > 20:
            raise ItemError("too_many_topics", "A question can have at most 20 topics.")
        question.topics = list(merged)
    elif action == "remove_topics":
        drop = set(value)
        question.topics = [t for t in (question.topics or []) if t not in drop]
    elif action == "set_estimated_time":
        question.estimated_time_seconds = value
    elif action == "set_verification":
        from .verification import set_verification

        try:
            set_verification(question, value["status"], value["note"], ctx.actor, save=False)
        except ApiError as exc:
            raise ItemError(exc.error_code, exc.message)
    elif action == "archive":
        question.is_archived = True
    elif action == "unarchive":
        question.is_archived = False
    elif action == "duplicate":
        copy = duplicate_question(question, ctx.actor)
        return {"new_id": str(copy.id)}
    if action != "duplicate":
        question.save()
    return None


def run_bulk(question_ids: list, action: str, value, actor, *, atomic: bool = True) -> dict:
    if action not in ACTIONS:
        raise validation_error(f"Unknown action '{action}'.", {"actions": list(ACTIONS)})
    if not isinstance(question_ids, list) or not question_ids:
        raise validation_error("'question_ids' must be a non-empty list.")
    if len(question_ids) > MAX_ITEMS:
        raise validation_error(f"At most {MAX_ITEMS} questions can be changed at once.")
    ids = list(dict.fromkeys(str(q) for q in question_ids))
    normalised = validate_value(action, value)

    results: list[dict] = []
    ctx = _Ctx(actor, normalised, {})
    with transaction.atomic():
        found = {str(q.id): q for q in Question.objects.select_for_update().filter(pk__in=_uuids(ids))}
        for qid in ids:
            question = found.get(qid)
            if question is None:
                results.append({"id": qid, "ok": False, "code": "not_found", "message": "Question not found."})
                continue
            try:
                with transaction.atomic():
                    extra = _apply(question, action, normalised, ctx)
                results.append({"id": qid, "ok": True, **(extra or {})})
            except ItemError as exc:
                results.append({"id": qid, "ok": False, "code": exc.code, "message": exc.message})
        failed = [r for r in results if not r["ok"]]
        applied = not (atomic and failed)
        if not applied:
            transaction.set_rollback(True)
        else:
            ok_ids = [r["id"] for r in results if r["ok"]]
            if ok_ids:
                audit(actor, f"question.bulk.{action}", "question", ok_ids[0], count=len(ok_ids), ids=ok_ids[:200], value=_audit_value(action, normalised))
    return {
        "action": action,
        "atomic": atomic,
        "applied": applied,
        "succeeded": 0 if not applied else len(results) - len(failed),
        "failed": len(failed),
        "results": results,
    }


def _audit_value(action: str, value):
    if action == "set_preset":
        return value.ref
    return value


def _uuids(ids: list[str]):
    import uuid

    out = []
    for i in ids:
        try:
            out.append(uuid.UUID(i))
        except ValueError:
            pass
    return out
