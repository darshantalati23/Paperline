"""
Result payloads and analytics. Every number is derived from stored data:
``QuestionResult`` rows (exact fraction strings), attempt totals and the
attempt's snapshot. Aggregation is done with ``Fraction`` so no rounding
error accumulates; display strings are rounded once at the edge.

Definitions (also returned in the payloads so the UI never has to guess):

* attempted  = questions with a response (classification != unanswered)
* accuracy   = fully correct / attempted   (None when nothing was attempted)
* rank       = standard competition ranking ("1224") by total score over the
               *ranked* attempts of the exam: one attempt per student chosen by
               ``policies.attempts.ranking`` (see ranking.py)
* percentile = 100 x (participants scoring <= you) / participants
* cohort     = the ranked attempts; ``small_cohort`` when n < 5;
               ``incomplete`` while attempts are still in progress

Totals, maxima, counts and rows always come from the *current* grade run
(``QuestionResult`` / the attempt score cache); a dropped question counts
nowhere, a question beaten by a best-of-N rule shows but is not summed.
What a student may see is decided by ``release.visible_flags`` (granular flags).
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from fractions import Fraction

from apps.attempts.models import Attempt, AttemptStatus
from apps.exams.snapshot import build_paper, student_view
from apps.grading.numbers import display_score, fraction_to_str, parse_number

from . import ranking, services
from .models import RELEASE_FLAGS, QuestionResult, ResultStatus

ALL_FLAGS = {f: True for f in RELEASE_FLAGS}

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
        if r.status != ResultStatus.GRADED:  # dropped questions count nowhere; errors have no result
            return
        self.counts[r.classification] += 1
        self.seconds += r.time_spent_seconds
        self.questions += 1
        if not r.counted:  # lost a best-of-N selection: shown, not summed
            return
        score = parse_number(r.score_exact)
        self.marks += score
        self.maximum += parse_number(r.details.get("max_exact") or str(r.max_score))
        if score < 0:
            self.negative += -score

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


def cohort_scores(exam) -> list[tuple[str, Fraction]]:
    """(attempt id, exact total) for the ranked attempt of every student."""
    return [(str(a.pk), parse_number(a.total_score_exact)) for a in ranking.ranked_attempts(exam)]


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


def cohort_block(exam, attempt: Attempt, total: Fraction, flags: dict | None = None) -> dict:
    flags = flags or ALL_FLAGS
    scores = cohort_scores(exam)
    values = [s for _, s in scores]
    n = len(values)
    ranks = competition_ranks(scores)
    counted = str(attempt.pk) in ranks
    at_or_below = sum(1 for v in values if v <= total)
    percentile = display_score(Fraction(100 * at_or_below, n)) if n else None
    out: dict = {}
    if flags["ranks"]:
        out["rank"] = {
            "rank": ranks.get(str(attempt.pk)),
            "of": n,
            "counts_for_ranking": counted,
            "ranking_policy": ranking.ranking_policy(exam),
            "percentile": percentile,
            "percentile_definition": PERCENTILE_DEFINITION,
        }
    if flags["cohort"]:
        cohort = {
            **summary_stats(values),
            "small_cohort": n < SMALL_COHORT,
            "incomplete": Attempt.objects.filter(exam_id=exam.pk, status=AttemptStatus.IN_PROGRESS).exists(),
        }
        if flags["ranks"]:
            cohort["percentile"] = percentile
            cohort["percentile_definition"] = PERCENTILE_DEFINITION
        out["cohort"] = cohort
    return out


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


def attempt_summary(attempt: Attempt, results: list[QuestionResult], flags: dict | None = None) -> dict:
    """The result page payload. ``flags`` (release flags, default all) decides what is included."""
    flags = flags or ALL_FLAGS
    snapshot = attempt.exam_version.snapshot
    base = parse_number(attempt.total_score_exact)
    head = {
        "attempt": {
            "id": str(attempt.pk),
            "exam_id": str(attempt.exam_id),
            "exam_title": snapshot["exam"]["title"],
            "number": ranking.attempt_number(attempt),
            "started_at": attempt.started_at.isoformat(),
            "submitted_at": attempt.submitted_at.isoformat() if attempt.submitted_at else None,
            "submit_reason": attempt.submit_reason,
            "duration_seconds": int((attempt.submitted_at - attempt.started_at).total_seconds()) if attempt.submitted_at else None,
        },
        "score": {"total": num(base), "max": num(services.attempt_max_exact(attempt))},
        "grade_revision": services.grade_revision(attempt),
        "visible": {f: bool(flags[f]) for f in RELEASE_FLAGS},
    }
    out = dict(head)
    if flags["breakdown"]:
        b = _breakdowns(attempt, results)
        total = b["total"]
        out.update(
            {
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
            }
        )
    out.update(cohort_block(attempt.exam, attempt, base, flags))
    return out


def load_results(attempt: Attempt) -> list[QuestionResult]:
    return list(QuestionResult.objects.filter(attempt=attempt).order_by("position"))


def question_details(attempt: Attempt, results: list[QuestionResult], flags: dict | None = None) -> list[dict]:
    """Per-question rows in the student's order, filtered by release ``flags`` (default: everything,
    for administrators).

    * always: content, options as this student saw them, marking summary, topics, status;
    * ``responses``: the student's response, score, maximum, classification, time;
    * ``answers``: answer key, correct option labels, explanation;
    * ``solutions``: the worked solution."""
    flags = flags or ALL_FLAGS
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
            "status": r.status,
            "counted": r.counted,
        }
        if r.status == ResultStatus.DROPPED:
            row["note"] = r.explanation
        if flags["responses"]:
            row["response"] = {"payload": r.response_payload, "marked_for_review": r.marked_for_review}
            row["time_spent_seconds"] = r.time_spent_seconds
            if r.status == ResultStatus.GRADED:
                row["score"] = num(parse_number(r.score_exact))
                row["max_score"] = num(parse_number(r.details.get("max_exact") or str(r.max_score)))
                row["classification"] = r.classification
            elif r.status == ResultStatus.ERROR:
                row["score"] = row["max_score"] = row["classification"] = None
            else:
                row["score"] = num(parse_number("0"))
                row["max_score"] = num(parse_number("0"))
                row["classification"] = None
        if flags["answers"]:
            row["explanation"] = r.explanation
            row["answer_key"] = q["answer_key"]
            if q["type"] in ("mcq", "msq"):
                labels = {o["id"]: o["label"] for o in shown["definition"].get("options", [])}
                correct = q["answer_key"].get("correct", [])
                row["correct_option_labels"] = [labels[c] for c in correct if c in labels]
        if flags["solutions"]:
            row["solution_md"] = q["solution_md"]
        if r.status == ResultStatus.ERROR and flags["responses"] and flags["answers"] and flags["solutions"]:
            row["error"] = (r.details or {}).get("error")  # administrators only (all flags true)
        out.append(row)
    return out


def review_payload(attempt: Attempt, flags: dict | None = None) -> dict:
    flags = flags or ALL_FLAGS
    snapshot = attempt.exam_version.snapshot
    results = load_results(attempt)
    paper = build_paper(student_view(snapshot), attempt.ordering)
    shown_keys = {r.question_key for r in results}
    return {
        "attempt": {"id": str(attempt.pk), "exam_title": snapshot["exam"]["title"]},
        "visible": {f: bool(flags[f]) for f in RELEASE_FLAGS},
        "sections": [
            {
                "id": s["id"],
                "title": s["title"],
                "question_keys": [k for k in s["question_keys"] if k in shown_keys],
                "subsections": [
                    {"id": x["id"], "title": x["title"], "question_keys": [k for k in x["question_keys"] if k in shown_keys]}
                    for x in s["subsections"]
                ],
            }
            for s in paper["sections"]
        ],
        "groups": paper["groups"],
        "questions": question_details(attempt, results, flags),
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
    """Administrator table. Every graded, submitted attempt is a row (history stays visible);
    only the ranked attempt of each student gets a rank and enters the statistics."""
    snapshot = exam.published_version.snapshot
    attempts = list(
        Attempt.objects.filter(exam=exam, status=AttemptStatus.SUBMITTED, graded_at__isnull=False).select_related("user")
    )
    ranked = {a.pk for a in ranking.ranked_attempts(exam)}
    counts: dict[int, Counter] = defaultdict(Counter)
    for attempt_id, classification in QuestionResult.objects.filter(
        attempt__in=attempts, status=ResultStatus.GRADED
    ).values_list("attempt_id", "classification"):
        counts[attempt_id][classification] += 1
    maxima = {a.pk: services.attempt_max_exact(a) for a in attempts}
    revisions = {a.pk: services.grade_revision(a) for a in attempts}
    scores = [(str(a.pk), parse_number(a.total_score_exact)) for a in attempts if a.pk in ranked]
    ranks = competition_ranks(scores)
    rows = []
    for a in attempts:
        c = counts[a.pk]
        attempted = sum(c.values()) - c["unanswered"]
        rev = revisions[a.pk]
        rows.append(
            {
                "rank": ranks.get(str(a.pk)),
                "counts_for_ranking": a.pk in ranked,
                "attempt_id": str(a.pk),
                "attempt_number": ranking.attempt_number(a),
                "student": {"id": a.user_id, "username": a.user.username, "display_name": a.user.public_name},
                "score": num(parse_number(a.total_score_exact)),
                "max_score": num(maxima[a.pk]),
                "counts": {k: c[k] for k in ("correct", "partial", "incorrect", "unanswered")},
                "attempted": attempted,
                "accuracy": _ratio(c["correct"], attempted),
                "submitted_at": a.submitted_at.isoformat(),
                "submit_reason": a.submit_reason,
                "duration_seconds": int((a.submitted_at - a.started_at).total_seconds()),
                "violation_count": a.violation_count,
                "grade_revision": rev["number"] if rev else None,
            }
        )
    rows.sort(key=lambda r: (r["rank"] is None, r["rank"] or 0, r["submitted_at"]))
    values = [s for _, s in scores]
    maximum = max(maxima.values(), default=parse_number(snapshot["totals"]["max_score"]))
    summary = services.grading_summary(exam.pk)
    run = services.current_run(exam.pk)
    return {
        "exam": {"id": str(exam.pk), "title": exam.title, "status": exam.status, "max_score": num(maximum)},
        "summary": {
            **summary_stats(values),
            "in_progress": Attempt.objects.filter(exam=exam, status=AttemptStatus.IN_PROGRESS).count(),
            "small_cohort": len(values) < SMALL_COHORT,
            "ranking_policy": ranking.ranking_policy(exam),
            "attempts_total": len(attempts),
        },
        "grading_issues": {"error": summary["error"], "pending": summary["pending"], "total": summary["problems"]},
        "grade_run": services.run_payload(run),
        "distribution": distribution(values, maximum),
        "rows": rows,
    }


CSV_COLUMNS = [
    "rank", "username", "name", "score", "max_score", "correct", "partial", "incorrect",
    "unanswered", "attempted", "accuracy_percent", "submitted_at", "submit_reason",
    "duration_seconds", "tab_switches", "attempt_number", "counts_for_ranking", "grade_revision",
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
                r["rank"] if r["rank"] is not None else "",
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
                r["attempt_number"],
                "yes" if r["counts_for_ranking"] else "no",
                r["grade_revision"] if r["grade_revision"] is not None else "",
            ]
        )
    return out
