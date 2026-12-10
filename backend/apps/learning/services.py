"""
Mistake notebook and formative practice.

Rules (documented in docs/v2/learning.md):

* Entries come only from the student's own **submitted** attempts, and only
  when the exam's release rules already let that student see correct answers
  (``answers_visible``). Hidden again if a release is withdrawn.
* Automatically collected: ``incorrect`` and ``partial`` questions, plus
  ``unanswered_high_time`` — unanswered questions the student viewed for at
  least ``max(60 s, 1.5 × setter's estimated time)`` (or 120 s when the setter
  gave no estimate). Viewing time is not solving effort; the label says so.
* Practice grades answers immediately with the same grading engine and shows
  the explanation and solution. It never creates attempts, never changes
  grades, ranks or cohorts, and only uses questions already released to the
  student.
"""

from __future__ import annotations

from collections import Counter
from fractions import Fraction

from django.db import transaction
from django.utils import timezone

from apps.attempts.models import Attempt, AttemptStatus
from apps.common.errors import ApiError, not_found, validation_error
from apps.exams.snapshot import build_paper, student_view
from apps.grading import api as grading
from apps.grading.numbers import display_score, fraction_to_str

from .models import EntryReason, EntryStatus, NotebookEntry, PracticeSession

HIGH_TIME_FLOOR_SECONDS = 60
HIGH_TIME_DEFAULT_SECONDS = 120
HIGH_TIME_FACTOR = Fraction(3, 2)
MAX_PRACTICE_QUESTIONS = 30


# --- Visibility ------------------------------------------------------------------------


def answers_visible(exam, user) -> bool:
    """May this student see correct answers for this exam?

    Uses the results module's granular release flags when available, else the
    V1 rule (solutions released)."""
    try:
        from apps.results.services import visible_flags  # V2 release policy
    except ImportError:
        visible_flags = None
    if visible_flags is not None:
        try:
            flags = visible_flags(exam, user)
            return bool(flags.get("answers") or flags.get("solutions"))
        except Exception:  # never widen access because of an unexpected error
            return False
    return exam.solutions_released_at is not None


# --- Notebook ---------------------------------------------------------------------------


def _high_time_threshold(question: dict) -> int:
    expected = question.get("estimated_time_seconds")
    if not expected:
        return HIGH_TIME_DEFAULT_SECONDS
    return max(HIGH_TIME_FLOOR_SECONDS, int(HIGH_TIME_FACTOR * expected))


def _reason_for(result, question: dict) -> str | None:
    classification = getattr(result, "classification", None)
    if getattr(result, "status", "graded") == "error":
        return None  # never collect items whose grading is unresolved
    if classification == "incorrect":
        return EntryReason.INCORRECT
    if classification == "partial":
        return EntryReason.PARTIAL
    if classification == "unanswered" and result.time_spent_seconds >= _high_time_threshold(question):
        return EntryReason.UNANSWERED_HIGH_TIME
    return None


@transaction.atomic
def sync_notebook(user) -> int:
    """Collect new mistakes from released attempts. Idempotent; returns entries added."""
    added = 0
    attempts = Attempt.objects.filter(user=user, status=AttemptStatus.SUBMITTED).select_related(
        "exam", "exam_version"
    )
    for attempt in attempts:
        if not answers_visible(attempt.exam, user):
            continue
        questions = attempt.exam_version.snapshot["questions"]
        existing = set(
            NotebookEntry.objects.filter(user=user, attempt=attempt).values_list("question_key", flat=True)
        )
        for result in attempt.question_results.all():
            if result.question_key in existing or result.question_key not in questions:
                continue
            question = questions[result.question_key]
            reason = _reason_for(result, question)
            if reason is None:
                continue
            NotebookEntry.objects.create(
                user=user,
                attempt=attempt,
                question_key=result.question_key,
                question_id=question.get("id", result.question_key),
                reason=reason,
            )
            added += 1
    return added


def visible_entries(user):
    """Entries whose exam currently lets this student see answers."""
    entries = NotebookEntry.objects.filter(user=user).select_related("attempt__exam", "attempt__exam_version")
    cache: dict = {}
    for entry in entries:
        exam = entry.attempt.exam
        if exam.pk not in cache:
            cache[exam.pk] = answers_visible(exam, user)
        if cache[exam.pk]:
            yield entry


def _labelled_question(attempt: Attempt, key: str) -> dict:
    """The question as the student saw it in that attempt (option labels kept)."""
    snapshot = attempt.exam_version.snapshot
    paper = build_paper(student_view(snapshot), attempt.ordering)
    return paper["questions"].get(key) or {}


def describe_answer(question: dict, labelled: dict) -> str:
    """Plain-text correct answer using the labels the student saw."""
    key = question.get("answer_key") or {}
    qtype = question["type"]
    definition = labelled.get("definition") or {}
    if qtype in ("mcq", "msq"):
        labels = {o["id"]: o.get("label", o["id"]) for o in definition.get("options", [])}
        return ", ".join(labels.get(i, i) for i in key.get("correct", []))
    if qtype == "true_false":
        return "True" if key.get("correct") else "False"
    if qtype == "text":
        return " / ".join(key.get("accepted", []))
    if qtype == "numerical":
        parts = []
        for rule in key.get("accepted", []):
            if rule.get("type") == "range":
                parts.append(f"{rule.get('min')} to {rule.get('max')}")
            else:
                parts.append(str(rule.get("value", "")))
        return " or ".join(p for p in parts if p)
    if qtype == "matching":
        left = {o["id"]: o.get("label", o["id"]) for o in definition.get("left", [])}
        right = {o["id"]: o.get("label", o["id"]) for o in definition.get("right", [])}
        return "; ".join(f"{left.get(l, l)} → {right.get(r, r)}" for l, r in (key.get("pairs") or {}).items())
    if qtype == "ordering":
        items = {o["id"]: o.get("content_md", o["id"]) for o in definition.get("items", [])}
        return " → ".join(items.get(i, i) for i in key.get("order", []))
    if qtype == "multi_numerical":
        fields = {f["id"]: f.get("label", f["id"]) for f in definition.get("fields", [])}
        out = []
        for fid, rules in (key.get("fields") or {}).items():
            first = (rules.get("accepted") or [{}])[0]
            out.append(f"{fields.get(fid, fid)}: {first.get('value', '')}")
        return "; ".join(out)
    return ""


def serialize_entry(entry: NotebookEntry, *, recurrence: Counter | None = None) -> dict:
    attempt = entry.attempt
    snapshot = attempt.exam_version.snapshot
    question = snapshot["questions"].get(entry.question_key, {})
    labelled = _labelled_question(attempt, entry.question_key)
    result = attempt.question_results.filter(question_key=entry.question_key).first()
    group = snapshot.get("groups", {}).get(question.get("group_id") or "")
    return {
        "id": entry.id,
        "exam": {"id": str(attempt.exam_id), "title": snapshot["exam"]["title"]},
        "attempt_id": str(attempt.pk),
        "question_key": entry.question_key,
        "number": labelled.get("number"),
        "reason": entry.reason,
        "status": entry.status,
        "bookmarked": entry.bookmarked,
        "note": entry.note,
        "tags": entry.tags,
        "topics": question.get("topics", []),
        "difficulty": question.get("difficulty", ""),
        "type": question.get("type"),
        "content_md": question.get("content_md", ""),
        "definition": labelled.get("definition", {}),
        "group": {"title": group["title"], "content_md": group["content_md"]} if group else None,
        "your_response": result.response_payload if result else None,
        "score": display_score(result.score) if result else None,
        "max_score": display_score(result.max_score) if result else None,
        "classification": result.classification if result else None,
        "time_spent_seconds": result.time_spent_seconds if result else None,
        "correct_answer": describe_answer(question, labelled),
        "answer_key": question.get("answer_key"),
        "solution_md": question.get("solution_md", ""),
        "recurrence": (recurrence or Counter()).get(entry.question_id, 1),
        "created_at": entry.created_at.isoformat(),
        "mastered_at": entry.mastered_at.isoformat() if entry.mastered_at else None,
    }


def recurrence_counts(user) -> Counter:
    """How many times each bank question appears among the student's entries."""
    return Counter(NotebookEntry.objects.filter(user=user).values_list("question_id", flat=True))


def get_entry(user, entry_id) -> NotebookEntry:
    entry = NotebookEntry.objects.filter(user=user, pk=entry_id).select_related(
        "attempt__exam", "attempt__exam_version"
    ).first()
    if entry is None or not answers_visible(entry.attempt.exam, user):
        raise not_found("Notebook entry not found.")
    return entry


def bookmark(user, attempt_id, question_key: str) -> NotebookEntry:
    """Bookmark a question from one of the student's submitted, released attempts."""
    attempt = Attempt.objects.filter(user=user, pk=attempt_id, status=AttemptStatus.SUBMITTED).select_related(
        "exam", "exam_version"
    ).first()
    if attempt is None:
        raise not_found("Attempt not found.")
    if not answers_visible(attempt.exam, user):
        raise ApiError("answers_not_released", "Questions can be saved once answers are released.", 403)
    question = attempt.exam_version.snapshot["questions"].get(question_key)
    if question is None:
        raise not_found("Question not found in this attempt.")
    entry, created = NotebookEntry.objects.get_or_create(
        user=user,
        attempt=attempt,
        question_key=question_key,
        defaults={"question_id": question.get("id", question_key), "reason": EntryReason.BOOKMARK, "bookmarked": True},
    )
    if not created and not entry.bookmarked:
        entry.bookmarked = True
        entry.save(update_fields=["bookmarked", "updated_at"])
    return entry


def update_entry(entry: NotebookEntry, data: dict) -> NotebookEntry:
    if "note" in data:
        entry.note = str(data["note"])[:5000]
    if "tags" in data:
        tags = data["tags"]
        if not isinstance(tags, list) or len(tags) > 20 or any(not isinstance(t, str) or len(t) > 40 for t in tags):
            raise validation_error("Tags must be a list of up to 20 short strings.")
        entry.tags = list(dict.fromkeys(t.strip() for t in tags if t.strip()))
    if "bookmarked" in data:
        entry.bookmarked = bool(data["bookmarked"])
    if "status" in data:
        if data["status"] not in EntryStatus.values:
            raise validation_error("Unknown status.")
        entry.status = data["status"]
        entry.mastered_at = timezone.now() if entry.status == EntryStatus.MASTERED else None
    entry.save()
    return entry


def weak_topics(user) -> list[dict]:
    """Open entries per topic (a question with several topics counts once per topic)."""
    counter: Counter = Counter()
    for entry in visible_entries(user):
        if entry.status != EntryStatus.OPEN:
            continue
        question = entry.attempt.exam_version.snapshot["questions"].get(entry.question_key, {})
        for topic in question.get("topics", []) or ["(untagged)"]:
            counter[topic] += 1
    return [{"topic": t, "open_entries": n} for t, n in counter.most_common()]


# --- Practice ------------------------------------------------------------------------------


def _ref(item: dict) -> str:
    return f"{item['attempt_id']}:{item['question_key']}"


@transaction.atomic
def create_practice(user, *, entry_ids: list | None = None, topics: list | None = None, count: int = 10) -> PracticeSession:
    count = max(1, min(int(count or 10), MAX_PRACTICE_QUESTIONS))
    entries = [e for e in visible_entries(user)]
    if entry_ids:
        wanted = {int(i) for i in entry_ids}
        chosen = [e for e in entries if e.id in wanted]
        source = "selection"
    elif topics:
        wanted_topics = set(topics)
        chosen = []
        for e in entries:
            q = e.attempt.exam_version.snapshot["questions"].get(e.question_key, {})
            if e.status == EntryStatus.OPEN and wanted_topics & set(q.get("topics", [])):
                chosen.append(e)
        source = "topics"
    else:
        chosen = [e for e in entries if e.status == EntryStatus.OPEN]
        source = "mistakes"
    chosen = chosen[:count]
    if not chosen:
        raise ApiError("nothing_to_practise", "There are no released questions matching that selection yet.", 400)
    items = [{"entry_id": e.id, "attempt_id": str(e.attempt_id), "question_key": e.question_key} for e in chosen]
    count_label = f"{len(items)} question" + ("" if len(items) == 1 else "s")
    title = f"Practice · {timezone.localdate():%d %b %Y} · {count_label}"
    return PracticeSession.objects.create(user=user, title=title, source=source, items=items)


def get_session(user, session_id) -> PracticeSession:
    session = PracticeSession.objects.filter(user=user, pk=session_id).first()
    if session is None:
        raise not_found("Practice session not found.")
    return session


def _item_context(user, item: dict):
    attempt = Attempt.objects.filter(user=user, pk=item["attempt_id"]).select_related("exam", "exam_version").first()
    if attempt is None or not answers_visible(attempt.exam, user):
        return None, None, None
    question = attempt.exam_version.snapshot["questions"].get(item["question_key"])
    if question is None:
        return None, None, None
    return attempt, question, _labelled_question(attempt, item["question_key"])


def serialize_session(user, session: PracticeSession) -> dict:
    questions = []
    for index, item in enumerate(session.items, start=1):
        attempt, question, labelled = _item_context(user, item)
        if question is None:
            questions.append({"ref": _ref(item), "number": index, "unavailable": True})
            continue
        group = attempt.exam_version.snapshot.get("groups", {}).get(question.get("group_id") or "")
        answered = session.answers.get(_ref(item))
        entry = {
            "ref": _ref(item),
            "number": index,
            "exam_title": attempt.exam_version.snapshot["exam"]["title"],
            "type": question["type"],
            "content_md": question["content_md"],
            "definition": labelled.get("definition", {}),
            "group": {"title": group["title"], "content_md": group["content_md"]} if group else None,
            "marking_summary": question.get("marking_summary"),
            "feedback": answered,
        }
        questions.append(entry)
    return {
        "id": session.id,
        "title": session.title,
        "source": session.source,
        "created_at": session.created_at.isoformat(),
        "completed_at": session.completed_at.isoformat() if session.completed_at else None,
        "formative_note": "Practice is for learning only: it never changes your grades, ranks or results.",
        "questions": questions,
    }


@transaction.atomic
def answer_practice(user, session_id, ref: str, payload) -> dict:
    session = PracticeSession.objects.select_for_update().filter(user=user, pk=session_id).first()
    if session is None:
        raise not_found("Practice session not found.")
    item = next((i for i in session.items if _ref(i) == ref), None)
    if item is None:
        raise not_found("That question is not part of this session.")
    attempt, question, labelled = _item_context(user, item)
    if question is None:
        raise ApiError("question_unavailable", "This question is no longer available for practice.", 409)
    try:
        normalised = grading.normalize_response(question["type"], question["definition"], payload)
    except grading.ResponseInvalid as exc:
        raise validation_error(exc.message, {"path": exc.path})
    g = question.get("grading") or {}
    result = grading.grade(
        question["type"], question["definition"], question["answer_key"], g.get("strategy"), g.get("params", {}),
        normalised,
    )
    previous = session.answers.get(ref) or {}
    feedback = {
        "payload": normalised,
        "score": fraction_to_str(result.score),
        "score_display": display_score(result.score),
        "max_score_display": display_score(result.max_score),
        "classification": result.classification,
        "explanation": result.explanation,
        "correct_answer": describe_answer(question, labelled),
        "solution_md": question.get("solution_md", ""),
        "tries": int(previous.get("tries", 0)) + 1,
    }
    session.answers = {**session.answers, ref: feedback}
    session.save(update_fields=["answers"])
    return feedback


def complete_practice(user, session_id) -> PracticeSession:
    session = get_session(user, session_id)
    if session.completed_at is None:
        session.completed_at = timezone.now()
        session.save(update_fields=["completed_at"])
    return session
