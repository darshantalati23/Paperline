"""Cohort comparison and administrator item analytics on a hand-computed 10-student dataset.

Paper: 3 MCQs, +4 correct / -1 wrong / 0 blank.  c = correct, w = wrong, n = blank.

          Qa Qb Qc  total
  p1      c  c  c    12
  p2      c  c  c    12
  p3      c  c  w     7
  p4      c  w  c     7
  p5      c  c  n     8
  p6      w  c  n     3
  p7      w  w  c     2
  p8      n  w  w    -2
  p9      w  n  n    -1
  p10     n  n  n     0

mean 4.8, median 5, sample sd sqrt(26.4) = 5.1381, alpha = 1.5 x (1 - 154.6 / 237.6) = 0.5240,
Qa item-rest r = 44.3 / sqrt(54.1 x 94.9) = 0.6183.
"""

import json
import math

import pytest

from apps.attempts.tests.fixtures import api
from apps.analytics import item as item_module
from apps.analytics.data import completeness
from apps.common import clock
from apps.results.models import QuestionResult
from apps.results.services import set_release

from .helpers import finish, individual, release, student, take

pytestmark = pytest.mark.django_db

PATTERNS = {
    "p1": "ccc", "p2": "ccc", "p3": "ccw", "p4": "cwc", "p5": "ccn",
    "p6": "wcn", "p7": "wwc", "p8": "nww", "p9": "wnn", "p10": "nnn",
}
OPTION = {"c": "b", "w": "a", "n": None}
TOTALS = {"p1": 12, "p2": 12, "p3": 7, "p4": 7, "p5": 8, "p6": 3, "p7": 2, "p8": -2, "p9": -1, "p10": 0}


def run_exam(admin, clk, patterns, **kw):
    built = individual(admin, clk, n=3, **kw)
    attempts = {}
    users = {}
    for name, pattern in patterns.items():
        users[name] = student(name)
        c, keys, _ = take(users[name], built, {i: OPTION[ch] for i, ch in enumerate(pattern)})
        attempts[name] = finish(c, 100, clk)
        clk.set(attempts[name].started_at)
        clk.advance(1)
    return built, users, attempts


@pytest.fixture
def ten(admin, clk):
    built, users, attempts = run_exam(admin, clk, PATTERNS)
    keys = [str(q.id) for q in built.questions]
    return built, users, attempts, keys


def stu(attempt, name):
    return f"/api/student/analytics/attempts/{attempt.pk}/{name}"


# --- sanity of the fixture ------------------------------------------------------------------------------------------


def test_fixture_totals(ten):
    built, users, attempts, keys = ten
    for name, attempt in attempts.items():
        assert attempt.total_score_exact == str(TOTALS[name]), name


# --- compare -----------------------------------------------------------------------------------------------------------


def test_compare_rank_percentile_and_top10(ten, admin):
    built, users, attempts, keys = ten
    release(admin, built, "scores", "breakdown", "ranks", "cohort")
    d = api(users["p6"]).get(stu(attempts["p6"], "compare")).data
    assert d["available"] and d["participants"] == 10 and d["this_attempt_is_ranked"] is True
    assert d["your_marks"]["exact"] == "3"
    assert d["rank"] == {
        "rank": 6, "of": 10, "tied_with": 0,
        "percentile": d["rank"]["percentile"], "beaten_percent": d["rank"]["beaten_percent"],
    }
    assert d["rank"]["percentile"]["percent"] == "50"  # 5 of 10 scored <= 3
    assert d["rank"]["beaten_percent"]["percent"] == "40"  # 4 of 10 scored < 3
    m = d["marks"]
    assert m["mean"]["exact"] == "24/5" and m["median"]["exact"] == "5"
    assert m["difference_from_mean"]["exact"] == "-9/5"
    assert m["top10"]["threshold"]["exact"] == "12" and m["top10"]["group_size"] == 1 and m["top10"]["mean_of_top_group"]["exact"] == "12"
    (sec,) = d["sections"]
    assert sec["cohort"]["participants"] == 10 and sec["cohort"]["mean_marks"]["exact"] == "24/5"
    assert sec["cohort"]["median_marks"]["exact"] == "5"
    assert sec["cohort"]["strict_accuracy"]["ratio"] == "7/11"  # 14 correct of 22 attempted
    assert sec["your_marks"]["exact"] == "3" and sec["your_strict_accuracy"]["ratio"] == "1/2"  # Qb correct, Qa wrong
    assert d["completeness"]["complete"] is True


def test_compare_ties_share_a_rank_and_the_next_is_skipped(ten, admin):
    built, users, attempts, keys = ten
    release(admin, built, "scores", "ranks", "cohort")
    ranks = {n: api(users[n]).get(stu(attempts[n], "compare")).data["rank"] for n in ("p1", "p2", "p3", "p4", "p5", "p6", "p10")}
    assert (ranks["p1"]["rank"], ranks["p2"]["rank"]) == (1, 1) and ranks["p1"]["tied_with"] == 1
    assert ranks["p5"]["rank"] == 3 and ranks["p5"]["tied_with"] == 0  # "1134": rank 2 is skipped
    assert (ranks["p3"]["rank"], ranks["p4"]["rank"]) == (4, 4) and ranks["p3"]["tied_with"] == 1
    assert ranks["p6"]["rank"] == 6
    assert ranks["p10"]["rank"] == 8  # sorted: 12 12 8 7 7 3 2 0 -1 -2
    assert ranks["p1"]["percentile"]["percent"] == "100" and ranks["p3"]["percentile"]["percent"] == "70"


def test_compare_flags_split_rank_from_aggregates(ten, admin):
    built, users, attempts, keys = ten
    release(admin, built, "scores", "ranks")
    d = api(users["p6"]).get(stu(attempts["p6"], "compare")).data
    assert d["rank"]["rank"] == 6 and "marks" not in d and "sections" not in d and d["withheld"]
    set_release(built.exam.id, admin, flags={"ranks": False, "cohort": True})
    d = api(users["p6"]).get(stu(attempts["p6"], "compare")).data
    assert "rank" not in d and d["marks"]["mean"]["exact"] == "24/5"


def test_compare_never_leaks_peers(ten, admin):
    built, users, attempts, keys = ten
    release(admin, built, "scores", "breakdown", "responses", "answers", "ranks", "cohort")
    me = "p6"
    blob = ""
    for name in ("overview", "time-strategy", "sections-topics", "compare", "questions", "review-flags", "response-changes", "recommendations"):
        r = api(users[me]).get(stu(attempts[me], name))
        assert r.status_code == 200, name
        blob += json.dumps(r.data)
    for other, attempt in attempts.items():
        if other == me:
            continue
        assert f'"{other}"' not in blob and f"{other.title()}" not in blob.replace("P6", ""), other
        assert str(attempt.pk) not in blob
        assert str(users[other].pk) not in blob.split('"id"')[0]  # no user ids of peers
    assert '"lowest"' not in blob and '"highest"' not in blob and '"min"' not in blob and '"max_score_of_peers"' not in blob


def test_small_cohort_is_suppressed(admin, clk):
    four = {k: PATTERNS[k] for k in ("p1", "p3", "p6", "p10")}
    built, users, attempts = run_exam(admin, clk, four)
    release(admin, built, "scores", "ranks", "cohort")
    d = api(users["p6"]).get(stu(attempts["p6"], "compare")).data
    assert d["available"] is False and d["participants"] == 4
    assert "mean" not in json.dumps(d) and "rank" not in d and "marks" not in d
    assert "at least 5" in d["reason"]


def test_five_participants_are_shown_but_without_top10(admin, clk):
    five = {k: PATTERNS[k] for k in ("p1", "p3", "p5", "p6", "p10")}  # 12, 7, 8, 3, 0
    built, users, attempts = run_exam(admin, clk, five)
    release(admin, built, "scores", "ranks", "cohort")
    d = api(users["p6"]).get(stu(attempts["p6"], "compare")).data
    assert d["available"] and d["participants"] == 5
    assert d["marks"]["mean"]["exact"] == "6" and d["marks"]["median"]["exact"] == "7"
    assert d["marks"]["top10"]["available"] is False and "10" in d["marks"]["top10"]["reason"]
    assert d["rank"]["rank"] == 4


def test_retakes_choose_one_attempt_per_student_and_completeness(admin, clk):
    built = individual(admin, clk, n=3, policies={"attempts": {"max_attempts": 2, "ranking": "highest", "cooldown_minutes": 0}})
    users = {}
    for name in ("t1", "t2", "t3", "t4"):
        users[name] = student(name)
        c, _, _ = take(users[name], built, {0: "b", 1: "b" if name != "t4" else None, 2: None})
        a = finish(c, 60, clk)
        clk.set(a.started_at)
        clk.advance(1)
    r = student("retaker")
    c1, _, _ = take(r, built, {0: "a", 1: "a", 2: "a"})  # -3
    first = finish(c1, 60, clk)
    clk.advance(1)
    c2, _, _ = take(r, built, {0: "b", 1: "b", 2: "b"})  # +12 on the retake
    second = finish(c2, 60, clk)
    assert first.pk != second.pk and (first.total_score_exact, second.total_score_exact) == ("-3", "12")
    set_release(built.exam.id, admin, flags={"scores": True, "breakdown": True, "ranks": True, "cohort": True})
    d1 = api(r).get(stu(first, "compare")).data
    d2 = api(r).get(stu(second, "compare")).data
    # "highest": the retake counts, the first attempt is only placed against everybody else's counted attempt
    assert d2["this_attempt_is_ranked"] is True and d1["this_attempt_is_ranked"] is False
    assert d1["participants"] == d2["participants"] == 5
    assert d2["rank"]["rank"] == 1 and d1["rank"]["rank"] == 5
    codes = {x["code"] for x in d2["completeness"]["reasons"]}
    assert d2["completeness"]["complete"] is False and d2["provisional"] is True
    assert {"start_still_possible", "retakes_remaining"} <= codes
    assert next(x for x in d2["completeness"]["reasons"] if x["code"] == "retakes_remaining")["count"] == 4
    # history labels the attempts of the same paper
    h = api(r).get("/api/student/analytics/history").data
    assert len(h["by_exam"]) == 1 and len(h["by_exam"][0]["attempts"]) == 2


def test_completeness_reports_running_attempts(admin, alice, clk):
    built = individual(admin, clk, n=2)
    c = take(alice, built, {})[0]
    comp = completeness(built.exam, clock.now())
    assert comp["complete"] is False
    assert {x["code"] for x in comp["reasons"]} == {"attempts_in_progress", "start_still_possible"}
    api(admin).post(f"/api/admin/exams/{built.exam.id}/close", {}, format="json")
    built.exam.refresh_from_db()
    assert completeness(built.exam, clock.now()) == {"complete": True, "reasons": []}
    assert c.attempt_id


# --- admin exam summary ----------------------------------------------------------------------------------------------


def test_admin_summary(ten, admin):
    built, users, attempts, keys = ten
    d = api(admin).get(f"/api/admin/analytics/exams/{built.exam.id}/summary", {"pass_mark": "7"}).data
    s = d["scores"]
    assert d["participants"] == 10 and s["n"] == 10
    assert s["mean"]["exact"] == "24/5" and s["median"]["exact"] == "5"
    assert s["sd"] == pytest.approx(math.sqrt(26.4), abs=1e-4)
    assert s["lowest"]["exact"] == "-2" and s["highest"]["exact"] == "12" and s["same_maximum_for_all"] is True
    assert sum(b["count"] for b in s["distribution"]) == 10
    assert d["pass"]["passed"] == 5 and d["pass"]["pass_rate"]["percent"] == "50"
    (sec,) = d["sections"]
    assert sec["participants"] == 10 and sec["mean_marks"]["exact"] == "24/5" and sec["mean_max"]["exact"] == "12"
    assert api(admin).get(f"/api/admin/analytics/exams/{built.exam.id}/summary", {"pass_mark": "x"}).status_code == 400
    assert api(users["p1"]).get(f"/api/admin/analytics/exams/{built.exam.id}/summary").status_code == 403


# --- admin item analysis ------------------------------------------------------------------------------------------------


def pearson_reference(x, y):
    n = len(x)
    mx, my = sum(x) / n, sum(y) / n
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / math.sqrt(sum((a - mx) ** 2 for a in x) * sum((b - my) ** 2 for b in y))


def test_item_analysis_hand_computed(ten, admin):
    built, users, attempts, keys = ten
    d = api(admin).get(f"/api/admin/analytics/exams/{built.exam.id}/items").data
    items = {i["key"]: i for i in d["items"]}
    qa, qb, qc = (items[k] for k in keys)
    assert d["participants"] == 10
    # Qa: scores 4 x5, -1 x3, 0 x2
    assert (qa["delivered"], qa["attempted"], qa["omitted"]) == (10, 8, 2)
    assert qa["attempt_rate"]["percent"] == "80" and qa["omission_rate"]["percent"] == "20"
    assert qa["facility"] == 0.5 and qa["mean_score_ratio"] == 0.425
    assert qa["full_credit_rate"]["percent"] == "50" and qa["incorrect_rate"]["percent"] == "30" and qa["partial_credit_rate"]["percent"] == "0"
    assert qa["negative_score_rate"]["percent"] == "30"
    assert qa["discrimination"] == {"value": 0.6183, "n": 10, "available": True}
    options = {o["id"]: o for o in qa["response_distribution"]["options"]}
    assert options["b"]["selected"] == 5 and options["b"]["is_correct"] is True and options["a"]["selected"] == 3
    assert options["c"]["selected"] == 0 and qa["response_distribution"]["omitted"] == 2
    # Qb and Qc against an independent Pearson over the table above
    col = {"a": [4, 4, 4, 4, 4, -1, -1, 0, -1, 0], "b": [4, 4, 4, -1, 4, 4, -1, -1, 0, 0], "c": [4, 4, -1, 4, 0, 0, 4, -1, 0, 0]}
    total = [sum(v) for v in zip(*col.values())]
    assert total == [12, 12, 7, 7, 8, 3, 2, -2, -1, 0]
    for name, it in (("b", qb), ("c", qc)):
        rest = [t - x for t, x in zip(total, col[name])]
        assert it["discrimination"]["value"] == pytest.approx(pearson_reference(col[name], rest), abs=1e-4)
    assert qc["facility"] == 0.4
    assert d["definitions"]["facility"] and "never a finding" in d["definitions"]["flags"]
    # reliability: same items for everybody, n = 10
    rel = d["reliability"]
    assert rel["available"] and rel["items"] == 3 and rel["alpha"] == pytest.approx(0.5240, abs=1e-4)
    assert rel["method"] == "cronbach_alpha"  # negative marks: not a 0/max item


def test_undelivered_items_leave_numerators_denominators_and_reliability(ten, admin):
    built, users, attempts, keys = ten
    QuestionResult.objects.filter(attempt=attempts["p10"], question_key=keys[2]).delete()  # Qc not delivered to p10
    d = api(admin).get(f"/api/admin/analytics/exams/{built.exam.id}/items").data
    qc = {i["key"]: i for i in d["items"]}[keys[2]]
    assert qc["delivered"] == 9 and qc["not_delivered"] == 1 and qc["omitted"] == 3  # p5, p6 and p9 left Qc blank
    assert qc["facility"] == pytest.approx(4 / 9, abs=1e-4)  # four full-credit answers over 9 delivered
    assert qc["discrimination"]["available"] is False and "at least 10" in qc["discrimination"]["reason"]
    assert d["reliability"]["available"] is False and "same items" in d["reliability"]["reason"]


def test_small_samples_make_statistics_unavailable(admin, clk):
    built, users, attempts = run_exam(admin, clk, {k: PATTERNS[k] for k in ("p1", "p3", "p6", "p10")})
    d = api(admin).get(f"/api/admin/analytics/exams/{built.exam.id}/items").data
    assert d["reliability"] == {"available": False, "n": 4, "reason": "needs at least 10 participants (have 4)"}
    for it in d["items"]:
        assert it["discrimination"]["available"] is False and it["delivered"] == 4
        assert it["flags"] == []  # no "review suggested" prompts on fewer than 5 participants


def test_flags_use_review_suggested_wording():
    flags = item_module._flags(30, 0.05, -0.2, 0.6)
    assert {f["code"] for f in flags} == {"very_hard", "negative_discrimination", "high_omission"}
    assert all(f["message"].startswith("Review suggested") for f in flags)
    assert "defective" not in json.dumps(flags).lower()
    assert [f["code"] for f in item_module._flags(30, 0.97, 0.3, 0.0)] == ["very_easy"]
    assert item_module._flags(4, 0.0, -1.0, 1.0) == []


def test_numeric_and_msq_response_distributions():
    from fractions import Fraction

    from apps.analytics.data import Row

    def row(payload, classification="correct"):
        r = Row("k", "s", "", 0, "graded", True, Fraction(1), Fraction(1), classification, False, payload, 0)
        return (None, r)

    bins = item_module._numeric_bins([1, 2, 3, 4, 10])
    assert [b["count"] for b in bins] == [1, 1, 1, 1, 0, 0, 0, 0, 0, 1] and bins[0]["from"] == 1 and bins[-1]["to"] == 10
    assert item_module._numeric_bins([5, 5]) == [{"from": 5, "to": 5, "count": 2}]
    live = [row({"value": "2.5"}), row({"value": "7"}), row(None, "unanswered")]
    dist = item_module._responses({"type": "numerical"}, live)["response_distribution"]
    assert dist["n_numeric"] == 2 and dist["omitted"] == 1 and sum(b["count"] for b in dist["bins"]) == 2
    msq = {"type": "msq", "definition": {"options": [{"id": i, "content_md": f"opt {i}"} for i in "abcd"]}, "answer_key": {"correct": ["a", "c"]}}
    live = [row({"selected": ["a", "c"]}), row({"selected": ["a", "c"]}), row({"selected": ["a"]}, "partial"), row(None, "unanswered")]
    dist = item_module._responses(msq, live)["response_distribution"]
    assert {o["id"]: o["selected"] for o in dist["options"]} == {"a": 3, "b": 0, "c": 2, "d": 0}
    assert dist["combinations"] == [{"selection": "a,c", "count": 2}, {"selection": "a", "count": 1}] and dist["omitted"] == 1


def test_item_csv_export(ten, admin):
    built, users, attempts, keys = ten
    r = api(admin).get(f"/api/admin/analytics/exams/{built.exam.id}/items.csv")
    assert r.status_code == 200 and r["Content-Type"].startswith("text/csv")
    import csv
    import io

    rows = list(csv.reader(io.StringIO(r.content.decode())))
    assert rows[0][:3] == ["key", "title", "type"] and len(rows) == 4
    by_key = {row[0]: dict(zip(rows[0], row)) for row in rows[1:]}
    qa = by_key[keys[0]]
    assert qa["facility"] == "0.5" and qa["discrimination"] == "0.6183" and qa["attempt_rate_percent"] == "80"
    assert api(users["p1"]).get(f"/api/admin/analytics/exams/{built.exam.id}/items.csv").status_code == 403
    assert item_module._csv_safe("=1+1") == "'=1+1" and item_module._csv_safe("ok") == "ok"


# --- performance: no per-attempt / per-event queries ------------------------------------------------------------------


def test_query_counts_do_not_grow_with_participants(ten, admin, django_assert_max_num_queries):
    built, users, attempts, keys = ten
    release(admin, built, "scores", "breakdown", "responses", "answers", "ranks", "cohort")
    client = api(admin)
    with django_assert_max_num_queries(25):
        assert client.get(f"/api/admin/analytics/exams/{built.exam.id}/items").status_code == 200
    with django_assert_max_num_queries(15):
        assert client.get(f"/api/admin/analytics/exams/{built.exam.id}/summary").status_code == 200
    me = api(users["p6"])
    with django_assert_max_num_queries(30):
        assert me.get(stu(attempts["p6"], "compare")).status_code == 200
    with django_assert_max_num_queries(40):
        assert me.get(stu(attempts["p6"], "questions")).status_code == 200
    with django_assert_max_num_queries(25):
        assert client.get(f"/api/admin/exams/{built.exam.id}/incidents").status_code == 200
    with django_assert_max_num_queries(25):
        assert client.get(f"/api/admin/exams/{built.exam.id}/monitor").status_code == 200


def test_true_false_items_do_not_crash_distribution():
    """Regression: true/false answer keys are booleans, not option-id lists."""
    from types import SimpleNamespace

    from apps.analytics.item import _responses

    q = {"type": "true_false", "definition": {}, "answer_key": {"correct": True}}
    live = [(None, SimpleNamespace(payload={"value": True}, attempted=True)),
            (None, SimpleNamespace(payload={"value": False}, attempted=True)),
            (None, SimpleNamespace(payload=None, attempted=False))]
    out = _responses(q, live)
    by_id = {o["id"]: o for o in out["response_distribution"]["options"]}
    assert by_id["true"]["is_correct"] is True and by_id["true"]["selected"] == 1
    assert by_id["false"]["is_correct"] is False and by_id["false"]["selected"] == 1
