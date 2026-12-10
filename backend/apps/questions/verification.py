"""Academic verification of bank questions."""

from __future__ import annotations

from apps.common.errors import ApiError, validation_error
from apps.common.models import audit

from .models import Question, Verification
from .services import question_issues


def set_verification(question: Question, status: str, note: str, actor, *, save: bool = True) -> Question:
    """Set the verification state.

    ``verified`` requires a question without blocking issues (a key that cannot
    even be graded cannot have been checked) and records who/when. Other states
    clear the verifier. The note is replaced by the given one.
    """
    if status not in Verification.values:
        raise validation_error("status must be unverified, verified or needs_review.")
    if status == Verification.VERIFIED:
        errors = [i for i in question_issues(question) if i.level == "error"]
        if errors:
            raise ApiError(
                "question_has_errors",
                "A question with errors cannot be marked verified; fix them first.",
                409,
                {"issues": [i.to_dict() for i in errors][:10]},
            )
        question.verified_by = actor if getattr(actor, "is_authenticated", False) else None
        question.verified_at = _now()
    else:
        question.verified_by = None
        question.verified_at = None
    question.verification_status = status
    question.verification_note = note or ""
    if save:
        question.save(update_fields=["verification_status", "verified_by", "verified_at", "verification_note", "updated_at"])
    return question


def _now():
    from apps.common import clock

    return clock.now()


def record_reset(question: Question, actor) -> None:
    audit(actor, "question.verification_reset", "question", question.id, revision=question.revision)
