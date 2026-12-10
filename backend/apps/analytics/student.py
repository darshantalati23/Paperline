"""
Student analytics: everything is computed from the student's own attempt (QuestionResult rows,
events, snapshot) and gated by the release flags (``data.flags_for``). Correct answers and
solutions are never returned here (that is the results module's review endpoint).

Naming: "viewing time" is time a question was the open question on a visible, online page.
It is not solving time and not effort (see timeline.py).
"""

from __future__ import annotations

from collections import Counter, defaultdict
from fractions import Fraction
from functools import cached_property

from django.utils.dateparse import parse_datetime

from apps.attempts.models import Attempt, AttemptStatus
from apps.common.errors import ApiError
from apps.grading.numbers import parse_number

from . import timeline as tl
from .config import cfg, snapshot as config_snapshot
from .data import (
    Row,
    compact_timelines,
    flags_for,
    load_events,
    load_rows,
    ranked_attempts_for,
    require_flags,
    submitted_student_attempt,
    timeline_for,
    totals_of,
)
from .stats import median, num, ratio

TIME_BINS = [0, 15, 30, 60, 120, 240, 480]  # seconds; the last bin is open-ended

CLASS_LABELS = {
    "efficient_correct": "Correct within the expected time",
    "slow_correct": "Correct, but took much longer than expected",
    "fast_incorrect": "Incorrect after a very short time",
    "slow_incorrect": "Incorrect after a long time",
    "incorrect_typical": "Incorrect (time close to expected)",
    "partial": "Partially correct",
    "unanswered_high_time": "Unanswered despite a long time on the question",
    "unanswered": "Unanswered",
    "unclassified_no_reference": "No reference time available",
}


class Ctx:
    """Everything one student analytics request needs, loaded lazily and once."""

    def __init__(self, user, attempt_id):
        self.user = user
        self.attempt: Attempt = submitted_student_attempt(user, attempt_id)
        self.exam = self.attempt.exam
        self.flags = flags_for(self.exam, user)
        self.snapshot = self.attempt.exam_version.snapshot
        self.questions = self.snapshot["questions"]

    @cached_property
    def rows(self) -> list[Row]:
        return load_rows([self.attempt.pk]).get(self.attempt.pk, [])

    @cached_property
    def by_key(self) -> dict[str, Row]:
        return {r.key: r for r in self.rows}

    @cached_property
    def _events(self):
        return load_events(self.attempt)

    @cached_property
    def events(self) -> list[tl.TEvent]:
        return self._events[0]

    @cached_property
    def timeline(self) -> dict:
        t = timeline_for(self.attempt, self.events)
        t["events_truncated"] = self._events[1]
        return t

    @cached_property
    def viewing(self) -> dict[str, dict]:
        return {q["question_key"]: q for q in self.timeline["questions"]}

    @cached_property
    def history(self) -> dict[str, dict]:
        return tl.response_history(self.events, self.attempt.started_at)

    @cached_property
    def visited_keys(self) -> set[str]:
        return set(self.attempt.responses.filter(visited=True).values_list("question_key", flat=True))

    @cached_property
    def cohort(self) -> dict:
        """Reference data from the ranked cohort (only touched when peer data may be used)."""
        attempts = ranked_attempts_for(self.exam)
        rows = load_rows([a.pk for a in attempts])
        return {"attempts": attempts, "rows": rows, "timelines": compact_timelines(attempts)}

    def number(self, key: str) -> int | None:
        r = self.by_key.get(key)
        return r.position + 1 if r else None

    def attempt_block(self) -> dict:
        a = self.attempt
        return {
            "id": str(a.pk),
            "exam_id": str(a.exam_id),
            "exam_title": self.snapshot["exam"]["title"],
            "number": getattr(a, "number", 1),
            "started_at": a.started_at.isoformat(),
            "submitted_at": a.submitted_at.isoformat() if a.submitted_at else None,
            "submit_reason": a.submit_reason,
        }

    @property
    def end(self):
        return self.attempt.submitted_at or self.attempt.last_activity_at


# --- shared per-question analysis ------------------------------------------------------------------


def _viewing(ctx: Ctx, key: str) -> float:
    q = ctx.viewing.get(key)
    return q["viewing_seconds"] if q else 0.0


def reference_times(ctx: Ctx) -> dict[str, dict | None]:
    """Reference viewing time per question: the setter's estimate, else the median viewing
    time of fully-correct participants (needs the ``cohort`` flag and enough of them)."""
    refs: dict[str, dict | None] = {}
    need_cohort = []
    for key, q in ctx.questions.items():
        est = q.get("estimated_time_seconds")
        if est:
            refs[key] = {"source": "setter_estimate", "seconds": float(est)}
        else:
            refs[key] = None
            need_cohort.append(key)
    if need_cohort and ctx.flags.get("cohort"):
        cohort = ctx.cohort
        index = {a.pk: {r.key: r for r in cohort["rows"].get(a.pk, [])} for a in cohort["attempts"]}
        for key in need_cohort:
            times = []
            for a in cohort["attempts"]:
                row = index[a.pk].get(key)
                if row is None or not row.graded or row.classification != "correct":
                    continue
                tline = cohort["timelines"].get(a.pk)
                times.append(tline["viewing"].get(key, 0.0) if tline else float(row.stored_seconds))
            if len(times) >= cfg("reference_min_correct"):
                refs[key] = {"source": "median_of_correct_participants", "seconds": float(median(times)), "n": len(times)}
    return refs


def _own_median(ctx: Ctx) -> float:
    vals = [q["viewing_seconds"] for q in ctx.timeline["questions"] if q["viewing_seconds"] > 0]
    return float(median(vals)) if vals else 0.0


def time_class(row: Row, viewing: float, ref: dict | None, own_median: float) -> str | None:
    if not row.graded:
        return None
    slow, fast = cfg("slow_factor"), cfg("fast_factor")
    if row.classification == "partial":
        return "partial"
    if row.classification == "unanswered":
        if ref:
            high = viewing >= slow * ref["seconds"]
        else:
            high = own_median > 0 and viewing >= cfg("intensive_vs_own_median") * own_median
        return "unanswered_high_time" if high else "unanswered"
    if ref is None:
        return "unclassified_no_reference"
    if row.classification == "correct":
        return "slow_correct" if viewing >= slow * ref["seconds"] else "efficient_correct"
    if row.classification == "incorrect":
        if viewing >= slow * ref["seconds"]:
            return "slow_incorrect"
        return "fast_incorrect" if viewing < fast * ref["seconds"] else "incorrect_typical"
    return None


def bookmarked_keys(user, attempt) -> set[str] | None:
    """Hook for the learning module's bookmarks; None when unavailable."""
    try:
        from apps.learning.models import NotebookEntry

        return set(NotebookEntry.objects.filter(user=user, attempt=attempt, bookmarked=True).values_list("question_key", flat=True))
    except Exception:
        return None


def question_rows(ctx: Ctx) -> list[dict]:
    refs = reference_times(ctx)
    own_median = _own_median(ctx)
    bookmarked = bookmarked_keys(ctx.user, ctx.attempt)
    include_response = ctx.flags.get("responses")
    out = []
    for r in ctx.rows:
        q = ctx.questions.get(r.key, {})
        v = ctx.viewing.get(r.key) or {}
        viewing = v.get("viewing_seconds", 0.0)
        ref = refs.get(r.key)
        if ref:
            intensive = viewing >= cfg("slow_factor") * ref["seconds"]
        else:
            intensive = own_median > 0 and viewing >= cfg("intensive_vs_own_median") * own_median
        row = {
            "key": r.key,
            "number": r.position + 1,
            "section_id": r.section_id,
            "subsection_id": r.subsection_id or None,
            "type": q.get("type"),
            "difficulty": q.get("difficulty") or "",
            "topics": q.get("topics") or [],
            "status": r.status,
            "counted": r.counted,
            "score": num(r.score) if r.score is not None else None,
            "max_score": num(r.max),
            "result": r.classification or None,
            "negative": bool(r.score is not None and r.score < 0),
            "marked_for_review": r.marked,
            "bookmarked": (r.key in bookmarked) if bookmarked is not None else None,
            "visits": v.get("visits", 0),
            "revisited": v.get("visits", 0) > 1,
            "viewing_seconds": viewing,
            "first_visit_viewing_seconds": v.get("first_visit_viewing_seconds", 0.0),
            "revisit_viewing_seconds": v.get("revisit_viewing_seconds", 0.0),
            "time_intensive": bool(intensive and viewing > 0),
            "time_reference": ref,
            "time_class": time_class(r, viewing, ref, own_median),
        }
        if include_response:
            row["response"] = r.payload
        out.append(row)
    return out


# --- overview --------------------------------------------------------------------------------------------------


def overview(ctx: Ctx) -> dict:
    require_flags(ctx.flags, "scores")
    marks, maximum = totals_of(ctx.rows)
    out: dict = {
        "attempt": ctx.attempt_block(),
        "flags": ctx.flags,
        "score": {
            "marks": num(marks),
            "max_attainable": num(maximum),
            "percent_of_max": ratio(marks, maximum),
            "definition": "Marks = sum of the final scores of the questions that count; max attainable = sum of the maxima of those questions (computed from the questions delivered to you).",
        },
        "grading_incomplete": any(r.status == "error" for r in ctx.rows),
    }
    if not ctx.flags.get("breakdown"):
        out["withheld"] = ["counts", "strict_accuracy", "partial_credit", "negative_marking", "pace"]
        return out

    graded = [r for r in ctx.rows if r.graded]
    attempted = [r for r in graded if r.attempted]
    counts = Counter(r.classification for r in graded)
    visited = {k for k in ctx.visited_keys if k in ctx.by_key}
    skipped = visited - {r.key for r in attempted}
    total_q = len(graded)
    positives = [r.score for r in graded if r.summed and r.score is not None and r.score > 0]
    negatives = [-r.score for r in graded if r.summed and r.score is not None and r.score < 0]
    partial_marks = sum((r.score for r in graded if r.summed and r.classification == "partial" and r.score is not None and r.score > 0), Fraction(0))
    attempted_max = sum((r.max for r in attempted if r.summed), Fraction(0))
    any_credit = sum(1 for r in attempted if r.score is not None and r.score > 0)
    t = ctx.timeline
    active_seconds = max(0.0, t["totals"]["elapsed_seconds"] - t["totals"]["paused_seconds"])
    minutes = active_seconds / 60.0

    out.update(
        {
            "counts": {
                "total_questions": total_q,
                "attempted": len(attempted),
                "visited": len(visited),
                "skipped": len(skipped),
                "unvisited": max(0, total_q - len(visited)),
                "correct": counts["correct"],
                "partial": counts["partial"],
                "incorrect": counts["incorrect"],
                "unanswered": counts["unanswered"],
                "definitions": {
                    "attempted": "questions with a saved answer",
                    "visited": "questions you opened at least once",
                    "skipped": "visited but not answered",
                    "unvisited": "never opened",
                },
            },
            "strict_accuracy": {
                "value": ratio(counts["correct"], len(attempted)),
                "definition": "fully correct questions divided by attempted questions (partial credit does not count as correct)",
            },
            "partial_credit": {
                "partial_questions": counts["partial"],
                "marks_from_partial": num(partial_marks),
                "any_credit_rate": {
                    "value": ratio(any_credit, len(attempted)),
                    "definition": "attempted questions that earned more than zero marks divided by attempted questions",
                },
                "partial_share_of_positive_marks": {
                    "value": ratio(partial_marks, sum(positives, Fraction(0))),
                    "definition": "marks earned on partially correct questions divided by all positive marks earned",
                },
                "marks_efficiency": {
                    "value": ratio(marks, attempted_max),
                    "definition": "net marks divided by the maximum marks of the questions you attempted (negative marking included)",
                },
            },
            "negative_marking": {
                "negatively_marked_questions": len(negatives),
                "marks_lost": num(sum(negatives, Fraction(0))),
                "gross_positive_marks": num(sum(positives, Fraction(0))),
                "definition": "marks lost = sum of the absolute value of negative question scores",
            },
            "pace": {
                "marks_per_minute": {
                    "value": float(marks) / minutes if minutes > 0 else None,
                    "definition": "net marks divided by the active attempt time in minutes (start to submission, minus administrator pauses)",
                },
                "active_minutes": round(minutes, 3),
                "viewing_seconds": t["totals"]["viewing_seconds"],
                "telemetry": t["telemetry"],
            },
        }
    )
    return out


# --- time & strategy ----------------------------------------------------------------------------------------------


def _bin_label(i: int) -> str:
    lo = TIME_BINS[i]
    return f"{lo}+" if i == len(TIME_BINS) - 1 else f"{lo}-{TIME_BINS[i + 1]}"


def _half() -> dict:
    return {"answered": 0, "correct": 0, "marks": Fraction(0), "max": Fraction(0), "viewing_seconds": 0.0}


def time_strategy(ctx: Ctx) -> dict:
    require_flags(ctx.flags, "breakdown")
    t = ctx.timeline
    qrows = {q["key"]: q for q in question_rows(ctx)}

    spans: list[dict] = []
    for v in t["visits"]:
        end_off = round(v["offset_seconds"] + v["foreground_seconds"], 3)
        if spans and spans[-1]["section_id"] == v["section_id"]:
            spans[-1]["end_offset_seconds"] = end_off
            spans[-1]["viewing_seconds"] = round(spans[-1]["viewing_seconds"] + v["viewing_seconds"], 3)
        else:
            spans.append({"section_id": v["section_id"], "start_offset_seconds": v["offset_seconds"], "end_offset_seconds": end_off, "viewing_seconds": v["viewing_seconds"]})

    per_question = []
    for r in ctx.rows:
        q = qrows[r.key]
        v = ctx.viewing.get(r.key) or {}
        per_question.append(
            {
                "key": r.key,
                "number": q["number"],
                "section_id": q["section_id"],
                "visits": q["visits"],
                "viewing_seconds": q["viewing_seconds"],
                "first_visit_viewing_seconds": q["first_visit_viewing_seconds"],
                "revisit_viewing_seconds": q["revisit_viewing_seconds"],
                "hidden_seconds": v.get("hidden_seconds", 0.0),
                "offline_seconds": v.get("offline_seconds", 0.0),
                "overlay_seconds": round(v.get("instructions_seconds", 0.0) + v.get("calculator_seconds", 0.0), 3),
                "result": q["result"],
                "time_class": q["time_class"],
            }
        )

    speed = []
    for r in ctx.rows:
        if not r.graded or r.score is None:
            continue
        speed.append(
            {
                "key": r.key,
                "number": r.position + 1,
                "viewing_seconds": qrows[r.key]["viewing_seconds"],
                "score": num(r.score),
                "max_score": num(r.max),
                "score_ratio": float(r.score / r.max) if r.max else None,
                "result": r.classification,
            }
        )

    visited_times = sorted(q["viewing_seconds"] for q in per_question if q["viewing_seconds"] > 0)
    bins = [0] * len(TIME_BINS)
    for s in visited_times:
        bins[max(i for i, lo in enumerate(TIME_BINS) if s >= lo)] += 1
    n_v = len(visited_times)
    distribution = {
        "bins": [{"label": _bin_label(i), "from_seconds": TIME_BINS[i], "count": bins[i]} for i in range(len(TIME_BINS))],
        "questions_with_viewing_time": n_v,
        "median_seconds": float(median(visited_times)) if visited_times else None,
        "p90_seconds": visited_times[-(-n_v * 9 // 10) - 1] if visited_times else None,
        "p90_definition": "nearest rank: the ceil(0.9 n)-th smallest per-question viewing time",
    }

    start, end = ctx.attempt.started_at, ctx.end
    mid = start + (end - start) / 2
    last_saved = {k: h["last_saved_at"] for k, h in ctx.history.items() if h.get("last_saved_at")}
    halves = {"early": _half(), "late": _half()}
    for r in ctx.rows:
        ts = last_saved.get(r.key)
        if ts is None or not r.attempted:
            continue
        h = halves["early" if ts <= mid else "late"]
        h["answered"] += 1
        h["correct"] += 1 if r.classification == "correct" else 0
        if r.summed and r.score is not None:
            h["marks"] += r.score
            h["max"] += r.max
    for v in t["visits"]:
        halves["early" if parse_datetime(v["start"]) <= mid else "late"]["viewing_seconds"] += v["viewing_seconds"]
    for h in halves.values():
        h["accuracy"] = ratio(h["correct"], h["answered"])
        h["marks"], h["max"] = num(h["marks"]), num(h["max"])
        h["viewing_seconds"] = round(h["viewing_seconds"], 3)

    scores = {r.key: r.score for r in ctx.rows if r.summed and r.score is not None}
    prog = tl.score_progression(start, last_saved, scores)
    progression = {
        "definition": "Each question's final score is credited at the server time its final response was saved; unanswered questions contribute 0 and are not plotted.",
        "points": [
            {
                "offset_seconds": p["offset_seconds"],
                "at": p["at"],
                "question_key": p["question_key"],
                "number": ctx.number(p["question_key"]),
                "credited": num(p["credited"]),
                "cumulative": num(p["cumulative"]),
            }
            for p in prog["points"]
        ],
        "uncredited_question_keys": prog["uncredited"],
    }
    return {
        "attempt": ctx.attempt_block(),
        "telemetry": t["telemetry"],
        "telemetry_note": t["telemetry_note"],
        "heartbeat_count": t["heartbeat_count"],
        "totals": t["totals"],
        "timeline": {"visits": t["visits"], "transitions": t["transitions"], "section_spans": spans, "offline_intervals": t["offline_intervals"]},
        "questions": per_question,
        "speed_vs_correctness": speed,
        "time_distribution": distribution,
        "halves": {
            "definition": "The attempt is split at the midpoint between start and submission. A question belongs to the half in which its final answer was saved; viewing time belongs to the half in which the visit started.",
            "midpoint": mid.isoformat(),
            **halves,
        },
        "progression": progression,
        "anomalies": t["anomalies"],
        "definitions": {**tl.DEFINITIONS, "viewing_time_is_not_effort": "Viewing time is not solving time or effort."},
    }


# --- sections / topics ---------------------------------------------------------------------------------------------


class _Agg:
    def __init__(self) -> None:
        self.questions = 0
        self.counts: Counter = Counter()
        self.marks = Fraction(0)
        self.maximum = Fraction(0)
        self.viewing = 0.0
        self.keys: list[str] = []

    def add(self, r: Row, viewing: float) -> None:
        if not r.graded:
            return
        self.questions += 1
        self.counts[r.classification] += 1
        if r.summed and r.score is not None:
            self.marks += r.score
            self.maximum += r.max
        self.viewing += viewing
        self.keys.append(r.key)

    @property
    def attempted(self) -> int:
        return self.questions - self.counts["unanswered"]

    def to_dict(self, total_viewing: float | None = None) -> dict:
        out = {
            "questions": self.questions,
            "attempted": self.attempted,
            "correct": self.counts["correct"],
            "partial": self.counts["partial"],
            "incorrect": self.counts["incorrect"],
            "unanswered": self.counts["unanswered"],
            "marks": num(self.marks),
            "max_marks": num(self.maximum),
            "marks_ratio": ratio(self.marks, self.maximum),
            "strict_accuracy": ratio(self.counts["correct"], self.attempted),
            "viewing_seconds": round(self.viewing, 3),
        }
        if total_viewing:
            out["viewing_share"] = {"value": round(self.viewing / total_viewing, 4)}
        return out


def sections_topics(ctx: Ctx) -> dict:
    require_flags(ctx.flags, "breakdown")
    snap_sections = {s["id"]: s for s in ctx.snapshot["sections"]}
    by_sec: dict = defaultdict(_Agg)
    by_sub: dict = defaultdict(_Agg)
    by_type: dict = defaultdict(_Agg)
    by_diff: dict = defaultdict(_Agg)
    by_topic: dict = defaultdict(_Agg)
    total_viewing = sum(_viewing(ctx, r.key) for r in ctx.rows)
    tagged = untagged = 0
    for r in ctx.rows:
        q = ctx.questions.get(r.key, {})
        v = _viewing(ctx, r.key)
        by_sec[r.section_id].add(r, v)
        if r.subsection_id:
            by_sub[r.subsection_id].add(r, v)
        by_type[q.get("type") or "(unknown)"].add(r, v)
        by_diff[q.get("difficulty") or "(unspecified)"].add(r, v)
        topics = q.get("topics") or []
        if topics:
            tagged += 1
        else:
            untagged += 1
        for topic in topics or ["(untagged)"]:
            by_topic[topic].add(r, v)

    sections = []
    for s_order in ctx.attempt.ordering.get("sections", []):
        sid = s_order["id"]
        node = snap_sections.get(sid, {})
        subs = {x["id"]: x for x in node.get("subsections", [])}
        sections.append(
            {
                "id": sid,
                "title": node.get("title", ""),
                **by_sec[sid].to_dict(total_viewing),
                "subsections": [
                    {"id": sub["id"], "title": subs.get(sub["id"], {}).get("title", ""), **by_sub[sub["id"]].to_dict(total_viewing)}
                    for sub in s_order.get("subsections", [])
                ],
            }
        )

    min_q, weak_ratio = cfg("weak_topic_min_questions"), cfg("weak_topic_ratio")
    topics_out = []
    for topic, a in sorted(by_topic.items()):
        d = a.to_dict(total_viewing)
        mr = d["marks_ratio"]["value"] if d["marks_ratio"] else None
        topics_out.append(
            {
                "topic": topic,
                **d,
                "denominator_questions": a.questions,
                "question_keys": a.keys,
                "weak": bool(mr is not None and a.questions >= min_q and mr < weak_ratio and topic != "(untagged)"),
            }
        )
    weaknesses = sorted((t for t in topics_out if t["weak"]), key=lambda t: (t["marks_ratio"]["value"], -t["denominator_questions"], t["topic"]))
    return {
        "attempt": ctx.attempt_block(),
        "sections": sections,
        "by_question_type": [{"type": k, **a.to_dict(total_viewing)} for k, a in sorted(by_type.items())],
        "by_difficulty": [{"difficulty": k, **a.to_dict(total_viewing)} for k, a in sorted(by_diff.items())],
        "topics": topics_out,
        "topic_weaknesses": [
            {"topic": t["topic"], "marks_ratio": t["marks_ratio"], "questions": t["denominator_questions"], "question_keys": t["question_keys"]} for t in weaknesses
        ],
        "topic_overlap": {
            "note": "A question tagged with several topics appears in each of them. Topic rows overlap and must not be added together; compare each topic with its own denominator.",
            "tagged_questions": tagged,
            "untagged_questions": untagged,
            "sum_of_topic_question_counts": sum(t["denominator_questions"] for t in topics_out),
        },
        "thresholds": {"weak_topic_ratio": weak_ratio, "weak_topic_min_questions": min_q},
    }


# --- questions -------------------------------------------------------------------------------------------------------


FILTERS = {"incorrect", "partial", "unanswered", "negative", "marked", "bookmarked", "revisited", "time_intensive"}


def _passes(row: dict, name: str) -> bool:
    if name in ("incorrect", "partial", "unanswered"):
        return row["result"] == name
    if name == "negative":
        return row["negative"]
    if name == "marked":
        return row["marked_for_review"]
    if name == "bookmarked":
        return bool(row["bookmarked"])
    if name == "revisited":
        return row["revisited"]
    return row["time_intensive"]


def questions(ctx: Ctx, *, filters: set[str], time_class_filter: str = "", section: str = "") -> dict:
    require_flags(ctx.flags, "breakdown")
    unknown = filters - FILTERS
    if unknown:
        raise ApiError("validation_error", "Unknown filter.", 400, {"allowed": sorted(FILTERS), "unknown": sorted(unknown)})
    rows = question_rows(ctx)
    items = [
        r
        for r in rows
        if all(_passes(r, f) for f in filters) and (not time_class_filter or r["time_class"] == time_class_filter) and (not section or r["section_id"] == section)
    ]
    return {
        "attempt": ctx.attempt_block(),
        "filters": sorted(filters),
        "filter_semantics": "All requested filters must match (AND).",
        "total": len(rows),
        "count": len(items),
        "bookmarks_available": bookmarked_keys(ctx.user, ctx.attempt) is not None,
        "classification_counts": dict(Counter(r["time_class"] for r in rows if r["time_class"])),
        "classification_labels": CLASS_LABELS,
        "thresholds": {k: v for k, v in config_snapshot().items() if k in ("slow_factor", "fast_factor", "reference_min_correct", "intensive_vs_own_median")},
        "reference_note": "Time is compared with the setter's estimated time, else the median viewing time of fully-correct participants "
        f"(only when at least {cfg('reference_min_correct')} of them exist and the cohort is released).",
        "questions": items,
    }


# --- review flags ------------------------------------------------------------------------------------------------------


def review_flags(ctx: Ctx) -> dict:
    require_flags(ctx.flags, "breakdown")
    rows = [r for r in ctx.rows if r.graded]
    marked = [r for r in rows if r.marked]
    unmarked = [r for r in rows if not r.marked]
    outcome = Counter(r.classification for r in marked)

    def acc(group):
        att = [r for r in group if r.attempted]
        return ratio(sum(1 for r in att if r.classification == "correct"), len(att))

    items = [
        {
            "key": r.key,
            "number": r.position + 1,
            "result": r.classification,
            "score": num(r.score) if r.score is not None else None,
            "max_score": num(r.max),
            "flag_changes": len((ctx.history.get(r.key) or {}).get("review_changes") or []),
            "viewing_seconds": _viewing(ctx, r.key),
        }
        for r in marked
    ]
    return {
        "attempt": ctx.attempt_block(),
        "marked_count": len(marked),
        "outcomes": {k: outcome[k] for k in ("correct", "partial", "incorrect", "unanswered")},
        "marked_then_correct": ratio(outcome["correct"], len(marked)),
        "strict_accuracy_marked": acc(marked),
        "strict_accuracy_unmarked": acc(unmarked),
        "questions": items,
        "definition": "Questions flagged 'marked for review' when the attempt ended, with their final result. Accuracy is fully correct / attempted within each group.",
    }


# --- response changes --------------------------------------------------------------------------------------------------


def _grade_state(question: dict, payload):
    """Score of a historic payload, graded with the attempt's own snapshot (the key never leaves the server)."""
    from apps.grading import api as grading

    spec = question.get("grading")
    if not spec:
        return None
    try:
        res = grading.grade(question["type"], question["definition"], question["answer_key"], spec["strategy"], spec["params"], payload)
    except Exception:
        return None
    return {"classification": res.classification, "score": Fraction(res.score), "max": Fraction(res.max_score)}


def response_changes(ctx: Ctx) -> dict:
    require_flags(ctx.flags, "responses")
    classify = bool(ctx.flags.get("answers"))
    items = []
    transitions: Counter = Counter()
    net_gain = Fraction(0)
    unavailable = 0
    for r in ctx.rows:
        h = ctx.history.get(r.key)
        if not h or not h["changes"]:
            continue
        state = h["state"]
        item = {"key": r.key, "number": r.position + 1, "change_count": h["change_count"], "state": state, "final_result": r.classification}
        if state == "unavailable":
            unavailable += 1
            item["detail"] = "unavailable"
        else:
            item["sequence"] = [
                {"at": c["at"], "offset_seconds": c["offset_seconds"], "revision": c["revision"], "payload": c["payload"], "kind": c["kind"]} for c in h["changes"]
            ]
            if classify and state == "available":
                q = ctx.questions.get(r.key, {})
                graded = [(c, _grade_state(q, c["payload"])) for c in h["changes"]]
                if all(g is not None for _, g in graded):
                    first, last = graded[0][1], graded[-1][1]
                    label = f"{first['classification']}->{last['classification']}"
                    item["transition"] = label
                    item["sequence_results"] = [{"revision": c["revision"], "result": g["classification"], "score": num(g["score"])} for c, g in graded]
                    transitions[label] += 1
                    if r.summed:
                        net_gain += last["score"] - first["score"]
        items.append(item)
    out = {
        "attempt": ctx.attempt_block(),
        "questions_changed": len(items),
        "unavailable_questions": unavailable,
        "note": "Answer history exists only for attempts recorded after response payloads were logged; older attempts report 'unavailable'. 'first state' is the first saved answer.",
        "questions": items,
    }
    if classify:
        out["transitions"] = dict(sorted(transitions.items()))
        out["net_marks_from_changes"] = num(net_gain)
        out["net_marks_definition"] = "sum over changed questions of (score of the final answer - score of the first saved answer)"
    else:
        out["withheld"] = ["transitions", "net_marks_from_changes", "sequence_results"]
    return out


# --- recommendations ----------------------------------------------------------------------------------------------------


def recommendations(ctx: Ctx) -> dict:
    require_flags(ctx.flags, "breakdown")
    qrows = question_rows(ctx)
    topics = sections_topics(ctx)
    recs: list[dict] = []

    def add(rule, severity, title, text, keys, evidence=None):
        recs.append({"rule": rule, "severity": severity, "title": title, "text": text, "question_keys": keys, "numbers": [ctx.number(k) for k in keys], "evidence": evidence or {}})

    neg = [q for q in qrows if q["negative"]]
    marks, maximum = totals_of(ctx.rows)
    lost = sum((-r.score for r in ctx.rows if r.summed and r.score is not None and r.score < 0), Fraction(0))
    if len(neg) >= 3 or (maximum and lost / maximum >= Fraction(1, 10)):
        add(
            "negative_marking",
            "high",
            "Negative marking cost you marks",
            f"{len(neg)} answers lost marks. Where you are not reasonably sure, leaving a question blank can be the better choice under negative marking.",
            [q["key"] for q in neg],
            {"marks_lost": num(lost)},
        )
    for t in topics["topic_weaknesses"][:3]:
        add(
            "weak_topic",
            "medium",
            f"Revise: {t['topic']}",
            f"You earned {t['marks_ratio']['percent']}% of the available marks on {t['questions']} question(s) in this topic.",
            t["question_keys"],
            {"topic": t["topic"], "marks_ratio": t["marks_ratio"]},
        )
    sinks = [q["key"] for q in qrows if q["time_class"] in ("slow_incorrect", "unanswered_high_time")]
    if sinks:
        add("time_sink", "medium", "Long time without marks", "These questions took much longer than expected and did not earn marks. In a timed paper, move on earlier and return if time remains.", sinks)
    fast = [q["key"] for q in qrows if q["time_class"] == "fast_incorrect"]
    if len(fast) >= 2:
        add("fast_incorrect", "medium", "Quick wrong answers", "These were answered very quickly and were incorrect. Re-read the question before answering.", fast)
    partial = [q["key"] for q in qrows if q["result"] == "partial"]
    if len(partial) >= 2:
        add("partial_credit", "low", "Partly correct answers", "You earned partial credit on these. Check the selections or steps you missed to turn them into full marks.", partial)
    unvisited = [r.key for r in ctx.rows if r.graded and r.key not in ctx.visited_keys]
    if unvisited:
        add(
            "unvisited",
            "high" if ctx.attempt.submit_reason == "expired" else "medium",
            "Questions never opened",
            f"{len(unvisited)} question(s) were never opened. Time allocation or order may need adjusting next time.",
            unvisited,
            {"submit_reason": ctx.attempt.submit_reason},
        )
    t = ctx.timeline
    ts = time_strategy(ctx)
    early, late = ts["halves"]["early"], ts["halves"]["late"]
    if early["accuracy"] and late["accuracy"] and early["answered"] >= 3 and late["answered"] >= 3:
        drop = early["accuracy"]["value"] * 100 - late["accuracy"]["value"] * 100
        if drop >= cfg("late_half_drop_points"):
            add(
                "late_half_drop",
                "medium",
                "Accuracy fell in the second half",
                f"Strict accuracy was {early['accuracy']['percent']}% in the first half and {late['accuracy']['percent']}% in the second. Consider pacing and short breaks in practice.",
                [],
                {"early": early["accuracy"], "late": late["accuracy"]},
            )
    if ctx.flags.get("responses") and ctx.flags.get("answers"):
        ch = response_changes(ctx)
        tr = ch["transitions"]
        good = tr.get("incorrect->correct", 0) + tr.get("unanswered->correct", 0)
        bad = tr.get("correct->incorrect", 0) + tr.get("correct->unanswered", 0)
        if bad > good and bad >= 2:
            add(
                "second_guessing",
                "medium",
                "Changing answers cost marks",
                f"{bad} answer(s) changed from correct to wrong against {good} improved. Stay with your first instinct unless you find a concrete error.",
                [q["key"] for q in ch["questions"] if q.get("transition", "").startswith("correct->")],
            )
        elif good > bad and good >= 2:
            add(
                "review_pays_off",
                "low",
                "Reviewing paid off",
                f"{good} answer(s) improved after you changed them.",
                [q["key"] for q in ch["questions"] if q.get("transition", "").endswith("->correct") and not q["transition"].startswith("correct")],
            )
    totals = t["totals"]
    foreground = totals["foreground_seconds"] or 0
    if t["telemetry"] != "full" or (foreground and totals["uncertain_seconds"] / foreground >= cfg("uncertain_time_share")):
        add(
            "time_data_quality",
            "info",
            "Time figures are approximate",
            "Part of this attempt has incomplete connection data, so viewing times are estimates.",
            [],
            {"telemetry": t["telemetry"], "uncertain_seconds": totals["uncertain_seconds"]},
        )
    order = {"high": 0, "medium": 1, "low": 2, "info": 3}
    recs.sort(key=lambda r: (order[r["severity"]], r["rule"]))
    return {
        "attempt": ctx.attempt_block(),
        "method": "Deterministic rules over your own results; no machine-generated text. Each recommendation lists the questions it is based on.",
        "recommendations": recs,
        "thresholds": config_snapshot(),
    }


# --- history -------------------------------------------------------------------------------------------------------------


def history(user) -> dict:
    attempts = list(
        Attempt.objects.filter(user=user, status=AttemptStatus.SUBMITTED).select_related("exam", "exam_version").order_by("submitted_at", "started_at", "pk")
    )
    rows_by = load_rows([a.pk for a in attempts])
    items = []
    flag_cache: dict = {}
    for a in attempts:
        flags = flag_cache.setdefault(a.exam_id, flags_for(a.exam, user))
        item = {
            "attempt_id": str(a.pk),
            "exam_id": str(a.exam_id),
            "exam_title": a.exam.title,
            "attempt_number": getattr(a, "number", 1),
            "submitted_at": a.submitted_at.isoformat() if a.submitted_at else None,
            "scores_released": bool(flags.get("scores")),
            "score": None,
        }
        if flags.get("scores"):
            marks, maximum = totals_of(rows_by.get(a.pk, []))
            item["score"] = {"marks": num(marks), "max_attainable": num(maximum), "percent_of_max": ratio(marks, maximum)}
        items.append(item)
    exams: dict = defaultdict(list)
    for i in items:
        exams[i["exam_id"]].append(i)
    return {
        "note": "Each examination is a different paper with its own maximum marks. Compare percentages cautiously: papers differ in difficulty, length and marking scheme. Attempts of the same examination are retakes of the same paper.",
        "attempts": items,
        "by_exam": [{"exam_id": k, "exam_title": v[0]["exam_title"], "attempts": [x["attempt_id"] for x in v]} for k, v in exams.items()],
        "distinct_maxima": sorted({i["score"]["max_attainable"]["exact"] for i in items if i["score"]}),
    }
