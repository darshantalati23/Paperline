"""
Anonymised cohort comparison for one student attempt.

Rules (documented in docs/v2/analytics.md):

* Cohort = one attempt per student, chosen by ``apps.results.services.ranked_attempts`` when it
  exists (else the V1 single attempt), plus *this* attempt if it is not the student's ranked one
  (so a retake can still be placed against everybody else's counted attempt).
* Only aggregates are returned: never a peer's identity, response or individual score.
  The minimum and maximum scores are deliberately not exposed.
* Fewer than ``cohort_suppress_below`` (5) participants: every peer-derived figure is withheld.
  "Top 10%" needs at least ``top10_min_n`` (10) participants.
* Rank = standard competition ranking over total marks ("1224": ties share a rank and the next
  rank is skipped). Percentile = percentage of participants who scored the same or less;
  ``beaten_percent`` = percentage who scored strictly less.
* Which figures appear depends on the release flags: ``cohort`` -> aggregates, ``ranks`` -> rank/percentile.
"""

from __future__ import annotations

from collections import defaultdict
from fractions import Fraction

from apps.common import clock

from .config import cfg
from .data import Row, completeness, compact_timelines, load_rows, ranked_attempts_for, require_flags, totals_of
from .stats import competition_ranks, mean, median, num, ratio
from .student import Ctx


def _top10(values: list[Fraction]) -> dict:
    ordered = sorted(values, reverse=True)
    k = -(-len(ordered) // 10)  # ceil(n / 10)
    top = ordered[:k]
    return {
        "threshold": num(top[-1]),
        "mean_of_top_group": num(sum(top, Fraction(0)) / len(top)),
        "group_size": k,
        "definition": "threshold = lowest score inside the best ceil(10% of participants); ties at the threshold may make the group larger",
    }


def _group_stats(own: Row | None, per_attempt: list[dict], n_min: int) -> dict:
    """Aggregate one section/subsection over the participants that had it."""
    n = len(per_attempt)
    if n < n_min:
        return {"participants": n, "available": False, "reason": f"fewer than {n_min} participants had this part"}
    marks = [p["marks"] for p in per_attempt]
    correct = sum(p["correct"] for p in per_attempt)
    attempted = sum(p["attempted"] for p in per_attempt)
    seconds = [p["seconds"] for p in per_attempt if p["seconds"] is not None]
    return {
        "participants": n,
        "available": True,
        "mean_marks": num(mean(marks)),
        "median_marks": num(median(marks)),
        "strict_accuracy": ratio(correct, attempted),
        "mean_viewing_seconds": round(sum(seconds) / len(seconds), 3) if seconds else None,
        "median_viewing_seconds": round(float(median(seconds)), 3) if seconds else None,
    }


def compare(ctx: Ctx) -> dict:
    require_flags(ctx.flags, "scores")
    require_flags(ctx.flags, "cohort", "ranks", any_of=True)
    me = ctx.attempt
    show_stats, show_rank = bool(ctx.flags.get("cohort")), bool(ctx.flags.get("ranks"))
    n_min, top_min = cfg("cohort_suppress_below"), cfg("top10_min_n")

    ranked = ranked_attempts_for(ctx.exam)
    others = [a for a in ranked if a.user_id != me.user_id]
    cohort_attempts = others + [me]
    rows_by = load_rows([a.pk for a in cohort_attempts])
    # An attempt with an unresolved grading error never enters the cohort.
    usable = [a for a in cohort_attempts if a.pk == me.pk or not any(r.status == "error" for r in rows_by.get(a.pk, []))]
    excluded = len(cohort_attempts) - len(usable)
    n = len(usable)
    marks_by = {a.pk: totals_of(rows_by.get(a.pk, []))[0] for a in usable}
    my_marks = marks_by[me.pk]

    comp = completeness(ctx.exam, clock.now())
    if excluded:
        comp["complete"] = False
        comp["reasons"].append({"code": "excluded_grading_errors", "count": excluded, "message": "Some attempts were left out because they could not be graded."})
    out: dict = {
        "attempt": ctx.attempt_block(),
        "participants": n,
        "this_attempt_is_ranked": any(a.pk == me.pk for a in ranked),
        "completeness": comp,
        "rules": {
            "cohort": "one counted attempt per student (the exam's ranking policy), plus this attempt",
            "suppress_below": n_min,
            "top10_min_participants": top_min,
            "rank": "standard competition ranking: ties share a rank, the next rank is skipped",
            "percentile": "percentage of participants who scored the same as you or less",
            "privacy": "only aggregates are shown; no identities, responses or individual peer scores",
        },
        "your_marks": num(my_marks),
    }
    if n < n_min:
        out["available"] = False
        out["reason"] = f"Comparison needs at least {n_min} participants; this examination has {n}."
        return out
    out["available"] = True
    out["provisional"] = not comp["complete"]

    values = list(marks_by.values())
    if show_rank:
        ranks = competition_ranks(marks_by)
        at_or_below = sum(1 for v in values if v <= my_marks)
        below = sum(1 for v in values if v < my_marks)
        out["rank"] = {
            "rank": ranks[me.pk],
            "of": n,
            "tied_with": sum(1 for v in values if v == my_marks) - 1,
            "percentile": ratio(at_or_below, n),
            "beaten_percent": ratio(below, n),
        }
    if not show_stats:
        out["withheld"] = ["mean", "median", "top10", "sections", "subsections"]
        return out

    mean_marks = mean(values)
    out["marks"] = {
        "mean": num(mean_marks),
        "median": num(median(values)),
        "difference_from_mean": num(my_marks - mean_marks),
        "top10": _top10(values) if n >= top_min else {"available": False, "reason": f"needs at least {top_min} participants"},
    }

    # Per-section / subsection aggregates over the participants that had the part.
    timelines = compact_timelines(usable)
    sec: dict = defaultdict(list)
    sub: dict = defaultdict(list)
    for a in usable:
        by_sec: dict = defaultdict(lambda: {"marks": Fraction(0), "correct": 0, "attempted": 0, "seconds": 0.0, "timed": False})
        by_sub: dict = defaultdict(lambda: {"marks": Fraction(0), "correct": 0, "attempted": 0, "seconds": 0.0, "timed": False})
        tl_a = timelines.get(a.pk)
        for r in rows_by.get(a.pk, []):
            if not r.graded:
                continue
            seconds = tl_a["viewing"].get(r.key, 0.0) if tl_a else float(r.stored_seconds)
            for table, gid in ((by_sec, r.section_id), (by_sub, r.subsection_id)):
                if not gid:
                    continue
                g = table[gid]
                if r.summed and r.score is not None:
                    g["marks"] += r.score
                g["correct"] += 1 if r.classification == "correct" else 0
                g["attempted"] += 1 if r.attempted else 0
                g["seconds"] += seconds
        for gid, g in by_sec.items():
            sec[gid].append(g)
        for gid, g in by_sub.items():
            sub[gid].append(g)

    def mine(table_key: str, gid: str) -> dict:
        mine_rows = [r for r in rows_by.get(me.pk, []) if r.graded and (r.section_id if table_key == "s" else r.subsection_id) == gid]
        marks = sum((r.score for r in mine_rows if r.summed and r.score is not None), Fraction(0))
        att = [r for r in mine_rows if r.attempted]
        my_tl = timelines.get(me.pk)
        seconds = sum((my_tl["viewing"].get(r.key, 0.0) if my_tl else float(r.stored_seconds)) for r in mine_rows)
        return {
            "your_marks": num(marks),
            "your_strict_accuracy": ratio(sum(1 for r in att if r.classification == "correct"), len(att)),
            "your_viewing_seconds": round(seconds, 3),
        }

    snap = {s["id"]: s for s in ctx.snapshot["sections"]}
    sections = []
    for s_order in ctx.attempt.ordering.get("sections", []):
        sid = s_order["id"]
        node = snap.get(sid, {})
        subs_meta = {x["id"]: x for x in node.get("subsections", [])}
        sections.append(
            {
                "id": sid,
                "title": node.get("title", ""),
                **mine("s", sid),
                "cohort": _group_stats(None, sec.get(sid, []), n_min),
                "subsections": [
                    {"id": x["id"], "title": subs_meta.get(x["id"], {}).get("title", ""), **mine("u", x["id"]), "cohort": _group_stats(None, sub.get(x["id"], []), n_min)}
                    for x in s_order.get("subsections", [])
                ],
            }
        )
    out["sections"] = sections
    out["time_basis"] = "viewing time from the reconstructed timeline" if timelines else "viewing time recorded at grading (question enter/exit)"
    return out
