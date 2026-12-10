"""
Result payloads and analytics. Every number is derived from stored data:
``QuestionResult`` rows (exact fraction strings), attempt totals and the
attempt's snapshot. Aggregation is done with ``Fraction`` so no rounding
error accumulates; display strings are rounded once at the edge.

Definitions (also returned in the payloads so the UI never has to guess):

* attempted  = questions with a response (classification != unanswered)
* accuracy   = fully correct / attempted   (None when nothing was attempted)
* rank       = standard competition ranking ("1224") by total score over all
               submitted attempts of the exam
* percentile = 100 x (participants scoring <= you) / participants
* cohort     = all submitted attempts; ``small_cohort`` when n < 5;
               ``incomplete`` while attempts are still in progress
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from fractions import Fraction

from apps.attempts.models import Attempt, AttemptStatus
from apps.exams.snapshot import build_paper, student_view
from apps.grading.numbers import display_score, fraction_to_str, parse_number

from .models import QuestionResult

SMALL_COHORT = 5
ACCURACY_DEFINITION = "fully correct questions divided by attempted questions"
PERCENTILE_DEFINITION = "percentage of participants who scored the same as you or less"
DISTRIBUTION_BINS = 10


def num(value: Fraction) -> dict:
    """A score as exact string plus the 2-dp display string."""
    return {"exact": fraction_to_str(value), "display": display_score(value)}


def _ratio(numerator: int, denominator: int) -> dict | None:
    if denominator == 0:
        return None
    pct = Fraction(100 * numerator, denominator)
    return {"ratio": fraction_to_str(Fraction(numerator, denominator)), "percent": display_score(pct)}


class Agg:
    """Running totals for a set of question results."""

    def __init__(self) -> None:
        self.marks = Fraction(0)
        self.maximum = Fraction(0)
        self.counts: Counter = Counter()
        self.negative = Fraction(0)
        self.seconds = 0
        self.questions = 0

    def add(self, r: QuestionResult) -> None:
        score = parse_number(r.score_exact)
        self.marks += score
        self.maximum += parse_number(r.details.get("max_exact") or str(r.max_score))
        self.counts[r.classification] += 1
        if score < 0:
            self.negative += -score
        self.seconds += r.time_spent_seconds
        self.questions += 1

    @property
    def attempted(self) -> int:
        return self.questions - self.counts["unanswered"]

    def to_dict(self) -> dict:
        return {
            "questions": self.questions,
            "marks": num(self.marks),
            "max_marks": num(self.maximum),
            "counts": {k: self.counts[k] for k in ("correct", "partial", "incorrect", "unanswered")},
            "attempted": self.attempted,
            "accuracy": _ratio(self.counts["correct"], self.attempted),
            "negative_marks_lost": num(self.negative),
            "time_spent_seconds": self.seconds,
        }


# --- Cohort ------------------------------------------------------------------------------------


def cohort_scores(exam_id) -> list[tuple[str, Fraction]]:
    """(attempt id, exact total) for every graded, submitted attempt."""
    rows = Attempt.objects.filter(exam_id=exam_id, status=AttemptStatus.SUBMITTED, graded_at__isnull=False).values_list(
        "pk", "total_score_exact"
    )
    return [(str(pk), parse_number(exact)) for pk, exact in rows]


def competition_ranks(scores: list[tuple[str, Fraction]]) -> dict[str, int]:
    """Standard competition ranking: equal scores share a rank, the next rank skips ("1224")."""
    ordered = sorted(scores, key=lambda item: item[1], reverse=True)
    ranks: dict[str, int] = {}
    previous: Fraction | None = None
    rank = 0
    for position, (pk, score) in enumerate(ordered, start=1):
        if previous is None or score != previous:
            rank = position
            previous = score
        ranks[pk] = rank
    return ranks


def _median(values: list[Fraction]) -> Fraction:
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    return ordered[mid] if n % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def summary_stats(values: list[Fraction]) -> dict:
    n = len(values)
    if n == 0:
        return {"n": 0, "mean": None, "median": None, "highest": None, "lowest": None, "std_dev": None}
    mean = sum(values, Fraction(0)) / n
    variance = sum(((v - mean) ** 2 for v in values), Fraction(0)) / n
    return {
        "n": n,
        "mean": num(mean),
        "median": num(_median(values)),
        "highest": num(max(values)),
        "lowest": num(min(values)),
        "std_dev": display_score(Fraction(str(round(math.sqrt(float(variance)), 4)))),
    }


def cohort_block(exam_id, attempt_pk: str, total: Fraction) -> dict:
    scores = cohort_scores(exam_id)
    values = [s for _, s in scores]
    n = len(values)
    stats = summary_stats(values)
    ranks = competition_ranks(scores)
    at_or_below = sum(1 for v in values if v <= total)
    return {
        "rank": {"rank": ranks.get(attempt_pk), "of": n},
        "cohort": {
            **stats,
            "percentile": display_score(Fraction(100 * at_or_below, n)) if n else None,
            "percentile_definition": PERCENTILE_DEFINITION,
            "small_cohort": n < SMALL_COHORT,
            "incomplete": Attempt.objects.filter(exam_id=exam_id, status=AttemptStatus.IN_PROGRESS).exists(),
        },
    }


# --- One attempt ---------------------------------------------------------------------------------


def _breakdowns(attempt: Attempt, results: list[QuestionResult]) -> dict:
    snapshot = attempt.exam_version.snapshot
    by_section: dict[str, Agg] = defaultdict(Agg)
    by_sub: dict[str, Agg] = defaultdict(Agg)
    by_topic: dict[str, Agg] = defaultdict(Agg)
    total = Agg()
    for r in results:
        total.add(r)
        by_section[r.section_id].add(r)
        if r.subsection_id:
            by_sub[r.subsection_id].add(r)
        topics = snapshot["questions"][r.question_key].get("topics") or ["(untagged)"]
        for t in topics:
            by_topic[t].add(r)

    spent_total = sum(a.seconds for a in by_section.values())
    sections = []
    allocation = []
    for s_order in attempt.ordering["sections"]:
        sid = s_order["id"]
        node = next(s for s in snapshot["sections"] if s["id"] == sid)
        agg = by_section.get(sid) or Agg()
        subsections = []
        for sub in s_order["subsections"]:
            sub_node = next(x for x in node["subsections"] if x["id"] == sub["id"])
            subsections.append({"id": sub["id"], "title": sub_node["title"], **(by_sub.get(sub["id"]) or Agg()).to_dict()})
        sections.append({"id": sid, "title": node["title"], **agg.to_dict(), "subsections": subsections})
        allocation.append(
            {
                "section_id": sid,
                "title": node["title"],
                "seconds": agg.seconds,
                "share": _ratio(agg.seconds, spent_total),
            }
        )
    topics = [{"topic": t, **a.to_dict()} for t, a in sorted(by_topic.items())]
    return {"total": total, "sections": sections, "time_allocation": allocation, "topics": topics}


def attempt_summary(attempt: Attempt, results: list[QuestionResult]) -> dict:
    snapshot = attempt.exam_version.snapshot
    b = _breakdowns(attempt, results)
    total = b["total"]
    base = parse_number(attempt.total_score_exact)
    return {
        "attempt": {
            "id": str(attempt.pk),
            "exam_id": str(attempt.exam_id),
            "exam_title": snapshot["exam"]["title"],
            "started_at": attempt.started_at.isoformat(),
            "submitted_at": attempt.submitted_at.isoformat() if attempt.submitted_at else None,
            "submit_reason": attempt.submit_reason,
            "duration_seconds": int((attempt.submitted_at - attempt.started_at).total_seconds()) if attempt.submitted_at else None,
        },
        "score": {"total": num(base), "max": num(parse_number(snapshot["totals"]["max_score"]))},
        "counts": {
            **{k: total.counts[k] for k in ("correct", "partial", "incorrect", "unanswered")},
            "attempted": total.attempted,
            "total": total.questions,
        },
        "accuracy": {"definition": ACCURACY_DEFINITION, "value": _ratio(total.counts["correct"], total.attempted)},
        "negative_marks_lost": num(total.negative),
        "time_spent_seconds": total.seconds,
        "sections": b["sections"],
        "time_allocation": b["time_allocation"],
        "topics": b["topics"],
        **cohort_block(attempt.exam_id, str(attempt.pk), base),
    }


def load_results(attempt: Attempt) -> list[QuestionResult]:
    return list(QuestionResult.objects.filter(attempt=attempt).order_by("position"))


def question_details(attempt: Attempt, results: list[QuestionResult], *, with_answers: bool) -> list[dict]:
    """Per-question rows in the student's order. With ``with_answers`` the correct
    answer and the solution are included (admin view, or student review after release)."""
    snapshot = attempt.exam_version.snapshot
    paper = build_paper(student_view(snapshot), attempt.ordering)
    out = []
    for r in results:
        q = snapshot["questions"][r.question_key]
        shown = paper["questions"][r.question_key]
        row = {
            "key": r.question_key,
            "number": shown["number"],
            "type": q["type"],
            "title": q.get("title", ""),
            "section_id": r.section_id,
            "subsection_id": r.subsection_id or None,
            "group_id": shown["group_id"],
            "content_md": shown["content_md"],
            "definition": shown["definition"],  # options in the order (and with the labels) this student saw
            "marking_summary": shown["marking_summary"],
            "topics": q.get("topics", []),
            "difficulty": q.get("difficulty", ""),
            "response": {"payload": r.response_payload, "marked_for_review": r.marked_for_review},
            "score": num(parse_number(r.score_exact)),
            "max_score": num(parse_number(r.details.get("max_exact") or str(r.max_score))),
            "classification": r.classification,
            "explanation": r.explanation,
            "time_spent_seconds": r.time_spent_seconds,
        }
        if with_answers:
            row["answer_key"] = q["answer_key"]
            row["solution_md"] = q["solution_md"]
            if q["type"] in ("mcq", "msq"):
                labels = {o["id"]: o["label"] for o in shown["definition"].get("options", [])}
                correct = q["answer_key"].get("correct", [])
                row["correct_option_labels"] = [labels[c] for c in correct if c in labels]
        out.append(row)
    return out


def review_payload(attempt: Attempt) -> dict:
    snapshot = attempt.exam_version.snapshot
    results = load_results(attempt)
    paper = build_paper(student_view(snapshot), attempt.ordering)
    return {
        "attempt": {"id": str(attempt.pk), "exam_title": snapshot["exam"]["title"]},
        "sections": [
            {
                "id": s["id"],
                "title": s["title"],
                "question_keys": s["question_keys"],
                "subsections": [{"id": x["id"], "title": x["title"], "question_keys": x["question_keys"]} for x in s["subsections"]],
            }
            for s in paper["sections"]
        ],
        "groups": paper["groups"],
        "questions": question_details(attempt, results, with_answers=True),
    }


# --- Administrator exam results ------------------------------------------------------------------


def distribution(values: list[Fraction], maximum: Fraction) -> list[dict]:
    """Score histogram with equal-width bins from min(0, lowest) to the maximum score."""
    if not values:
        return []
    low = min(Fraction(0), min(values))
    high = max(maximum, max(values))
    if high == low:
        return [{"from": num(low), "to": num(high), "count": len(values)}]
    width = (high - low) / DISTRIBUTION_BINS
    counts = [0] * DISTRIBUTION_BINS
    for v in values:
        index = min(int((v - low) / width), DISTRIBUTION_BINS - 1)
        counts[index] += 1
    return [
        {"from": num(low + width * i), "to": num(low + width * (i + 1)), "count": c}
        for i, c in enumerate(counts)
    ]


def exam_results(exam) -> dict:
    snapshot = exam.published_version.snapshot
    maximum = parse_number(snapshot["totals"]["max_score"])
    attempts = list(
        Attempt.objects.filter(exam=exam, status=AttemptStatus.SUBMITTED, graded_at__isnull=False).select_related("user")
    )
    counts: dict[int, Counter] = defaultdict(Counter)
    for attempt_id, classification in QuestionResult.objects.filter(attempt__in=attempts).values_list("attempt_id", "classification"):
        counts[attempt_id][classification] += 1
    scores = [(str(a.pk), parse_number(a.total_score_exact)) for a in attempts]
    ranks = competition_ranks(scores)
    rows = []
    for a in attempts:
        c = counts[a.pk]
        attempted = sum(c.values()) - c["unanswered"]
        rows.append(
            {
                "rank": ranks[str(a.pk)],
                "attempt_id": str(a.pk),
                "student": {"id": a.user_id, "username": a.user.username, "display_name": a.user.public_name},
                "score": num(parse_number(a.total_score_exact)),
                "max_score": num(maximum),
                "counts": {k: c[k] for k in ("correct", "partial", "incorrect", "unanswered")},
                "attempted": attempted,
                "accuracy": _ratio(c["correct"], attempted),
                "submitted_at": a.submitted_at.isoformat(),
                "submit_reason": a.submit_reason,
                "duration_seconds": int((a.submitted_at - a.started_at).total_seconds()),
                "violation_count": a.violation_count,
            }
        )
    rows.sort(key=lambda r: (r["rank"], r["submitted_at"]))
    values = [s for _, s in scores]
    return {
        "exam": {"id": str(exam.pk), "title": exam.title, "status": exam.status, "max_score": num(maximum)},
        "summary": {
            **summary_stats(values),
            "in_progress": Attempt.objects.filter(exam=exam, status=AttemptStatus.IN_PROGRESS).count(),
            "small_cohort": len(values) < SMALL_COHORT,
        },
        "distribution": distribution(values, maximum),
        "rows": rows,
    }


CSV_COLUMNS = [
    "rank", "username", "name", "score", "max_score", "correct", "partial", "incorrect",
    "unanswered", "attempted", "accuracy_percent", "submitted_at", "submit_reason",
    "duration_seconds", "tab_switches",
]


def csv_safe(text: str) -> str:
    """Neutralise spreadsheet formula injection in user-controlled text cells."""
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def csv_rows(exam) -> list[list]:
    data = exam_results(exam)
    out = [CSV_COLUMNS]
    for r in data["rows"]:
        out.append(
            [
                r["rank"],
                csv_safe(r["student"]["username"]),
                csv_safe(r["student"]["display_name"]),
                r["score"]["display"],
                r["max_score"]["display"],
                r["counts"]["correct"],
                r["counts"]["partial"],
                r["counts"]["incorrect"],
                r["counts"]["unanswered"],
                r["attempted"],
                r["accuracy"]["percent"] if r["accuracy"] else "",
                r["submitted_at"],
                r["submit_reason"],
                r["duration_seconds"],
                r["violation_count"],
            ]
        )
    return out
