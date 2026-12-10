"""
Administrator exam and item analytics.

Population: one submitted, graded attempt per student (``data.ranked_attempts_for``); attempts
with an unresolved grading error are left out and counted. Every figure reports its sample size.
Results are read from the *current* ``QuestionResult`` rows (the latest grade run).

Definitions (also returned in the payload):

* delivered     participants to whom the item was delivered = a result row exists. Items in a
                section the student did not choose, or not drawn from a pool, were not delivered
                and are excluded from numerator and denominator. Items beaten by a best-of-N rule
                are delivered and attempted, so they stay in; they are reported as ``not_counted``.
                Items dropped from scoring by a regrade are excluded (``dropped``).
* attempted     delivered and answered (classification != unanswered); omitted = delivered - attempted.
* facility      mean over delivered participants of max(score, 0) / max_score. Negative marks are
                floored at 0 so facility stays in [0, 1]; ``mean_score_ratio`` keeps the sign.
* discrimination item-rest Pearson correlation between the item score and the sum of all
                *other* counted item scores of the same participant (n >= 10 and non-zero variance).
* reliability   Cronbach's alpha (= KR-20 for 0/max items) only when every participant received the
                same items and n >= 10.
* flags         "review suggested" prompts, not verdicts.
"""

from __future__ import annotations

import csv
import io
from collections import Counter, defaultdict
from fractions import Fraction

from apps.common.errors import not_found
from apps.exams.models import Exam
from apps.grading.numbers import parse_number

from .config import cfg
from .data import Row, compact_timelines, load_rows, ranked_attempts_for, totals_of
from .stats import mean, median, num, pearson, percentile_nearest_rank, ratio, rounded, sample_sd

DEFINITIONS = {
    "delivered": "Participants to whom the item was delivered (a result row exists). Undelivered items (unchosen sections, pool draws) are excluded from numerator and denominator; items beaten by a best-of-N rule stay in and are reported as not_counted; items dropped by a regrade are excluded.",
    "attempt_rate": "attempted / delivered; omission_rate = 1 - attempt_rate",
    "facility": "mean over delivered participants of max(score, 0) / max_score (negative marks are floored at 0; mean_score_ratio keeps the sign)",
    "full_credit_rate": "fully correct / delivered; partial_credit_rate = partially correct / delivered",
    "discrimination": "item-rest Pearson correlation between the item score and the sum of the other counted item scores; needs n >= 10 and non-zero variance in both",
    "viewing_time": "median and P90 (nearest rank) of per-participant viewing time on the item, from the reconstructed timeline; not solving time",
    "reliability": "Cronbach's alpha (KR-20 when every item is scored 0 or its maximum) only when every participant received the same items and n >= 10",
    "flags": "Wording is 'review suggested': a statistical prompt to look at the item, never a finding that it is defective.",
}


def _csv_safe(text) -> str:
    text = "" if text is None else str(text)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _population(exam: Exam):
    attempts = ranked_attempts_for(exam)
    rows_by = load_rows([a.pk for a in attempts])
    kept, errored = [], 0
    for a in attempts:
        if any(r.status == "error" for r in rows_by.get(a.pk, [])):
            errored += 1
            continue
        kept.append(a)
    return kept, rows_by, errored


def _get_exam(exam_id) -> Exam:
    exam = Exam.objects.select_related("published_version").filter(pk=exam_id).first()
    if exam is None or exam.published_version is None:
        raise not_found("Examination not found or not published.")
    return exam


# --- exam summary ----------------------------------------------------------------------------------------------


def _bins(values: list[Fraction], maximum: Fraction, count: int = 10) -> list[dict]:
    if not values:
        return []
    low = min(Fraction(0), min(values))
    high = max(maximum, max(values))
    if high == low:
        return [{"from": num(low), "to": num(high), "count": len(values)}]
    width = (high - low) / count
    bins = [0] * count
    for v in values:
        bins[min(int((v - low) / width), count - 1)] += 1
    return [{"from": num(low + width * i), "to": num(low + width * (i + 1)), "count": c} for i, c in enumerate(bins)]


def exam_summary(exam_id, *, pass_mark: Fraction | None = None) -> dict:
    exam = _get_exam(exam_id)
    attempts, rows_by, errored = _population(exam)
    snap = exam.published_version.snapshot
    totals = {a.pk: totals_of(rows_by.get(a.pk, [])) for a in attempts}
    marks = [t[0] for t in totals.values()]
    maxima = [t[1] for t in totals.values()]
    n = len(marks)
    maximum = max(maxima) if maxima else Fraction(0)
    out: dict = {
        "exam": {"id": str(exam.pk), "title": exam.title, "status": exam.status},
        "participants": n,
        "excluded_grading_errors": errored,
        "population": "one counted attempt per student (the exam's ranking policy)",
        "definitions": DEFINITIONS,
    }
    if n == 0:
        out["scores"] = None
        out["sections"] = []
        return out
    sd = sample_sd([float(m) for m in marks])
    out["scores"] = {
        "n": n,
        "mean": num(mean(marks)),
        "median": num(median(marks)),
        "sd": rounded(sd, 4),
        "sd_definition": "sample standard deviation (n - 1); null when n < 2",
        "lowest": num(min(marks)),
        "highest": num(max(marks)),
        "max_attainable_largest": num(maximum),
        "same_maximum_for_all": len(set(maxima)) == 1,
        "distribution": _bins(marks, maximum),
    }
    if pass_mark is not None:
        passed = sum(1 for m in marks if m >= pass_mark)
        out["pass"] = {"pass_mark": num(pass_mark), "passed": passed, "n": n, "pass_rate": ratio(passed, n), "definition": "marks >= pass mark"}
    # section performance
    acc: dict = defaultdict(lambda: {"marks": [], "max": [], "correct": 0, "attempted": 0})
    for a in attempts:
        per: dict = defaultdict(lambda: [Fraction(0), Fraction(0)])
        for r in rows_by.get(a.pk, []):
            if not r.graded:
                continue
            g = acc[r.section_id]
            g["correct"] += 1 if r.classification == "correct" else 0
            g["attempted"] += 1 if r.attempted else 0
            if r.summed and r.score is not None:
                per[r.section_id][0] += r.score
                per[r.section_id][1] += r.max
        for sid, (m, mx) in per.items():
            acc[sid]["marks"].append(m)
            acc[sid]["max"].append(mx)
    titles = {s["id"]: s["title"] for s in snap["sections"]}
    out["sections"] = [
        {
            "id": sid,
            "title": titles.get(sid, ""),
            "participants": len(g["marks"]),
            "mean_marks": num(mean(g["marks"])),
            "mean_max": num(mean(g["max"])),
            "mean_marks_ratio": ratio(sum(g["marks"], Fraction(0)), sum(g["max"], Fraction(0))),
            "strict_accuracy": ratio(g["correct"], g["attempted"]),
        }
        for sid, g in acc.items()
        if g["marks"]
    ]
    return out


# --- items -------------------------------------------------------------------------------------------------------


def _numeric_value(payload):
    if not isinstance(payload, dict) or payload.get("value") in (None, ""):
        return None
    try:
        return float(Fraction(str(payload["value"])))
    except (ValueError, ZeroDivisionError):
        try:
            return float(payload["value"])
        except (TypeError, ValueError):
            return None


def _selected(payload) -> list[str]:
    if not isinstance(payload, dict):
        return []
    sel = payload.get("selected")
    if sel is None:
        return []
    return [sel] if isinstance(sel, str) else [s for s in sel if isinstance(s, str)]


def _numeric_bins(values: list[float], count: int = 10) -> list[dict]:
    if not values:
        return []
    low, high = min(values), max(values)
    if low == high:
        return [{"from": low, "to": high, "count": len(values)}]
    width = (high - low) / count
    bins = [0] * count
    for v in values:
        bins[min(int((v - low) / width), count - 1)] += 1
    return [{"from": round(low + width * i, 6), "to": round(low + width * (i + 1), 6), "count": c} for i, c in enumerate(bins)]


def _flags(delivered: int, facility, discrimination, omission_rate) -> list[dict]:
    flags = []
    if delivered < 5:
        return flags
    if facility is not None and facility < cfg("facility_low"):
        flags.append({"code": "very_hard", "message": f"Review suggested: facility {facility:.2f} is below {cfg('facility_low')}; very few earned credit."})
    if facility is not None and facility > cfg("facility_high"):
        flags.append({"code": "very_easy", "message": f"Review suggested: facility {facility:.2f} is above {cfg('facility_high')}; almost everybody earned full credit."})
    if discrimination is not None and discrimination < cfg("discrimination_negative"):
        flags.append({"code": "negative_discrimination", "message": f"Review suggested: negative item-rest discrimination ({discrimination:.2f}); stronger participants did worse on this item."})
    if omission_rate is not None and omission_rate >= 0.5:
        flags.append({"code": "high_omission", "message": f"Review suggested: {omission_rate * 100:.0f}% of participants left this item unanswered."})
    return flags


def item_analysis(exam_id) -> dict:
    exam = _get_exam(exam_id)
    attempts, rows_by, errored = _population(exam)
    snap = exam.published_version.snapshot
    questions = snap["questions"]
    n_min = cfg("item_min_n")
    n = len(attempts)

    # Participant totals over counted items, for item-rest correlations.
    total_by = {a.pk: sum((r.score for r in rows_by.get(a.pk, []) if r.summed and r.score is not None), Fraction(0)) for a in attempts}
    timelines = compact_timelines(attempts)
    per_item: dict = defaultdict(list)
    for a in attempts:
        for r in rows_by.get(a.pk, []):
            per_item[r.key].append((a, r))

    items = []
    for key, entries in per_item.items():
        q = questions.get(key, {})
        errors = sum(1 for _, r in entries if r.status == "error")
        dropped = sum(1 for _, r in entries if r.status == "dropped")
        live = [(a, r) for a, r in entries if r.graded and r.max > 0]
        delivered = len(live)
        attempted = sum(1 for _, r in live if r.attempted)
        counts = Counter(r.classification for _, r in live)
        fac_vals = [max(r.score, Fraction(0)) / r.max for _, r in live if r.score is not None]
        raw_vals = [r.score / r.max for _, r in live if r.score is not None]
        facility = float(sum(fac_vals, Fraction(0)) / len(fac_vals)) if fac_vals else None
        mean_ratio = float(sum(raw_vals, Fraction(0)) / len(raw_vals)) if raw_vals else None

        disc: dict
        if delivered < n_min:
            disc = {"value": None, "n": delivered, "available": False, "reason": f"needs at least {n_min} participants who received the item (have {delivered})"}
        else:
            pairs = [(float(r.score), float(total_by[a.pk] - (r.score if r.summed else 0))) for a, r in live if r.summed and r.score is not None]
            if len(pairs) < n_min:
                disc = {"value": None, "n": len(pairs), "available": False, "reason": f"needs at least {n_min} participants whose score counts (have {len(pairs)})"}
            else:
                value = pearson([p[0] for p in pairs], [p[1] for p in pairs])
                disc = (
                    {"value": rounded(value, 4), "n": len(pairs), "available": True}
                    if value is not None
                    else {"value": None, "n": len(pairs), "available": False, "reason": "no variance in the item score or in the rest score"}
                )

        times = []
        for a, r in live:
            tline = timelines.get(a.pk)
            if tline is not None:
                if r.key in tline["viewing"]:
                    times.append(float(tline["viewing"][r.key]))
            elif r.stored_seconds:
                times.append(float(r.stored_seconds))
        item = {
            "key": key,
            "title": q.get("title", ""),
            "type": q.get("type"),
            "section_id": entries[0][1].section_id,
            "difficulty": q.get("difficulty") or "",
            "topics": q.get("topics") or [],
            "delivered": delivered,
            "of_participants": n,
            "not_delivered": n - len(entries),
            "grading_errors": errors,
            "dropped": dropped,
            "not_counted": sum(1 for _, r in live if not r.counted),
            "attempted": attempted,
            "omitted": delivered - attempted,
            "attempt_rate": ratio(attempted, delivered),
            "omission_rate": ratio(delivered - attempted, delivered),
            "facility": rounded(facility, 4),
            "mean_score_ratio": rounded(mean_ratio, 4),
            "full_credit_rate": ratio(counts["correct"], delivered),
            "partial_credit_rate": ratio(counts["partial"], delivered),
            "incorrect_rate": ratio(counts["incorrect"], delivered),
            "negative_score_rate": ratio(sum(1 for _, r in live if r.score is not None and r.score < 0), delivered),
            "discrimination": disc,
            "viewing_time": {
                "n": len(times),
                "median_seconds": rounded(float(median(times)), 3) if times else None,
                "p90_seconds": rounded(float(percentile_nearest_rank(times, 90)), 3) if times else None,
                "source": "timeline" if timelines else "recorded_at_grading",
            },
        }
        omission = (delivered - attempted) / delivered if delivered else None
        item["flags"] = _flags(delivered, facility, disc["value"], omission)
        item.update(_responses(q, live))
        items.append(item)
    order = {k: i for i, k in enumerate(questions)}
    items.sort(key=lambda it: order.get(it["key"], 10**9))
    return {
        "exam": {"id": str(exam.pk), "title": exam.title},
        "participants": n,
        "excluded_grading_errors": errored,
        "thresholds": {k: cfg(k) for k in ("item_min_n", "facility_low", "facility_high", "discrimination_negative")},
        "definitions": DEFINITIONS,
        "reliability": _reliability(attempts, rows_by, n_min),
        "items": items,
    }


def _responses(q: dict, live: list[tuple]) -> dict:
    qtype = q.get("type")
    if qtype in ("mcq", "msq", "true_false"):
        key = q.get("answer_key") or {}
        if qtype == "true_false":
            # True/false keys are a boolean ({"correct": true}), not a list of option ids.
            options = [{"id": "true", "content_md": "True"}, {"id": "false", "content_md": "False"}]
            correct = {"true" if key.get("correct") else "false"}
        else:
            options = (q.get("definition") or {}).get("options") or []
            correct = set(key.get("correct") or [])
        per_option = Counter()
        combos = Counter()
        for _, r in live:
            sel = _selected(r.payload) if qtype != "true_false" else []
            if qtype == "true_false" and isinstance(r.payload, dict) and r.payload.get("value") is not None:
                sel = ["true" if r.payload["value"] else "false"]
            for s in sel:
                per_option[s] += 1
            if sel:
                combos[",".join(sorted(sel))] += 1
        omitted = sum(1 for _, r in live if not r.attempted)
        base = {
            "options": [
                {"id": o["id"], "label": (o.get("content_md") or "")[:80], "is_correct": o["id"] in correct, "selected": per_option[o["id"]]} for o in options
            ]
            or [{"id": k, "label": k, "is_correct": None, "selected": v} for k, v in sorted(per_option.items())],
            "omitted": omitted,
        }
        if qtype == "msq":
            base["combinations"] = [{"selection": k, "count": v} for k, v in combos.most_common(20)]
        return {"response_distribution": base}
    if qtype == "numerical":
        values = [v for v in (_numeric_value(r.payload) for _, r in live) if v is not None]
        return {"response_distribution": {"n_numeric": len(values), "bins": _numeric_bins(values), "omitted": sum(1 for _, r in live if not r.attempted)}}
    return {}


def _reliability(attempts, rows_by, n_min: int) -> dict:
    n = len(attempts)
    if n < n_min:
        return {"available": False, "n": n, "reason": f"needs at least {n_min} participants (have {n})"}
    item_sets = []
    for a in attempts:
        item_sets.append(frozenset(r.key for r in rows_by.get(a.pk, []) if r.graded and r.summed))
    if len(set(item_sets)) != 1:
        return {"available": False, "n": n, "reason": "participants did not all receive the same items (pools, choices or optional questions)"}
    keys = sorted(item_sets[0])
    k = len(keys)
    if k < 2:
        return {"available": False, "n": n, "reason": "needs at least 2 items"}
    matrix = []
    dichotomous = True
    for a in attempts:
        by_key = {r.key: r for r in rows_by[a.pk] if r.graded and r.summed}
        row = [by_key[x] for x in keys]
        matrix.append([float(r.score) for r in row])
        if any(r.score not in (Fraction(0), r.max) for r in row):
            dichotomous = False
    totals = [sum(r) for r in matrix]
    var_total = sample_sd(totals)
    if not var_total:
        return {"available": False, "n": n, "reason": "total scores have no variance"}
    var_total **= 2
    var_items = 0.0
    for j in range(k):
        sd = sample_sd([row[j] for row in matrix])
        var_items += (sd or 0.0) ** 2
    alpha = k / (k - 1) * (1 - var_items / var_total)
    return {
        "available": True,
        "n": n,
        "items": k,
        "alpha": rounded(alpha, 4),
        "method": "kr20" if dichotomous else "cronbach_alpha",
        "note": "All participants received the same items.",
    }


# --- CSV ---------------------------------------------------------------------------------------------------------


CSV_COLUMNS = [
    "key", "title", "type", "section_id", "difficulty", "topics", "participants", "delivered", "attempted", "omitted",
    "attempt_rate_percent", "facility", "mean_score_ratio", "full_credit_percent", "partial_credit_percent", "incorrect_percent",
    "discrimination", "discrimination_n", "discrimination_note", "median_viewing_seconds", "p90_viewing_seconds", "flags",
]


def _pct(block):
    return block["percent"] if block else ""


def items_csv(exam_id) -> str:
    data = item_analysis(exam_id)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(CSV_COLUMNS)
    for it in data["items"]:
        d = it["discrimination"]
        w.writerow(
            [
                _csv_safe(it["key"]), _csv_safe(it["title"]), it["type"], _csv_safe(it["section_id"]), it["difficulty"], _csv_safe(";".join(it["topics"])),
                data["participants"], it["delivered"], it["attempted"], it["omitted"], _pct(it["attempt_rate"]),
                "" if it["facility"] is None else it["facility"], "" if it["mean_score_ratio"] is None else it["mean_score_ratio"],
                _pct(it["full_credit_rate"]), _pct(it["partial_credit_rate"]), _pct(it["incorrect_rate"]),
                "" if d["value"] is None else d["value"], d["n"], "" if d["available"] else d.get("reason", ""),
                "" if it["viewing_time"]["median_seconds"] is None else it["viewing_time"]["median_seconds"],
                "" if it["viewing_time"]["p90_seconds"] is None else it["viewing_time"]["p90_seconds"],
                _csv_safe(";".join(f["code"] for f in it["flags"])),
            ]
        )
    return buf.getvalue()
