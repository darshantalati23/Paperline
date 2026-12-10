"""Grading of attempts, release control, student analytics, ranking and admin results."""

import csv
import io
import json
from datetime import timedelta

import pytest

from apps.accounts.models import User
from apps.attempts.models import Attempt
from apps.attempts.tests.fixtures import Console, api, make_exam, make_gate_mcq, make_mcq
from apps.common.models import AuditLog
from apps.results.models import QuestionResult
from apps.results.services import grade_attempt

pytestmark = pytest.mark.django_db


def code(r):
    return r.data["error"]["code"]


def individual(admin, clk, **kw):
    kw.setdefault("latest_start", clk.now() + timedelta(hours=2))
    return make_exam(admin, mode="individual", **kw)


def take(user, built, answers):
    """Start, answer {index: option id or None} and submit. Returns the console."""
    c = Console(user, built)
    assert c.start().status_code == 200
    keys = [str(q.id) for q in built.questions]
    for index, option in answers.items():
        if option is not None:
            assert c.answer(keys[index], {"selected": option}).status_code == 200
    assert c.submit().status_code == 200
    return c


def release(admin, built, **flags):
    return api(admin).post(f"/api/admin/exams/{built.exam.id}/release", flags, format="json")


def student(name, display=""):
    return User.objects.create_user(username=name, password="pw", role="student", display_name=display or name)


# --- grading -------------------------------------------------------------------------------


def test_grading_stores_exact_scores_and_totals(admin, alice, clk):
    built = individual(admin, clk, n=4, question_factory=make_gate_mcq)
    c = take(alice, built, {0: "b", 1: "a", 2: "c", 3: None})  # +1, -1/3, -1/3, 0
    attempt = Attempt.objects.get(pk=c.attempt_id)
    rows = list(QuestionResult.objects.filter(attempt=attempt).order_by("position"))
    assert [r.score_exact for r in rows] == ["1", "-1/3", "-1/3", "0"]
    assert [r.classification for r in rows].count("unanswered") == 1
    assert attempt.total_score_exact == "1/3" and str(attempt.total_score) == "0.3333"
    assert str(attempt.max_score) == "4.0000" and attempt.graded_at is not None
    assert all(r.explanation for r in rows)
    wrong = next(r for r in rows if r.classification == "incorrect")
    assert str(wrong.score) == "-0.3333" and wrong.response_payload["selected"] in ("a", "c")


def test_results_follow_the_students_question_order_and_regrading_is_idempotent(admin, alice, clk):
    built = individual(admin, clk, n=6, policies={"shuffle": {"questions": True}})
    c = take(alice, built, {i: "b" for i in range(6)})
    attempt = Attempt.objects.get(pk=c.attempt_id)
    from apps.attempts.ordering import sequence_of

    ordered = [r.question_key for r in QuestionResult.objects.filter(attempt=attempt).order_by("position")]
    assert ordered == sequence_of(attempt.ordering)
    grade_attempt(attempt)
    grade_attempt(attempt)
    assert QuestionResult.objects.filter(attempt=attempt).count() == 6
    attempt.refresh_from_db()
    assert attempt.total_score_exact == "24"


# --- release -----------------------------------------------------------------------------------


def test_scores_must_be_released_before_students_see_results(admin, alice, clk):
    built = individual(admin, clk)
    c = take(alice, built, {0: "b"})
    r = api(alice).get(f"/api/student/attempts/{c.attempt_id}/result")
    assert r.status_code == 403 and code(r) == "results_not_released"
    mine = api(alice).get("/api/student/results").data["results"][0]
    assert mine["scores_released"] is False and mine["score"] is None and mine["status"] == "submitted"

    r = release(admin, built, scores=True)
    assert r.status_code == 200 and r.data["scores_released"] is True and r.data["solutions_released"] is False
    assert api(alice).get(f"/api/student/attempts/{c.attempt_id}/result").status_code == 200
    mine = api(alice).get("/api/student/results").data["results"][0]
    assert mine["score"]["total"]["exact"] == "4" and mine["score"]["max"]["display"] == "12"
    # Releasing scores does not release the solutions.
    r = api(alice).get(f"/api/student/attempts/{c.attempt_id}/review")
    assert r.status_code == 403 and code(r) == "solutions_not_released"

    assert release(admin, built, scores=False).data["scores_released"] is False  # can be withdrawn
    assert code(api(alice).get(f"/api/student/attempts/{c.attempt_id}/result")) == "results_not_released"
    entries = AuditLog.objects.filter(action="exam.release")
    assert entries.count() == 2 and entries.last().payload == {"scores": True, "solutions": None}


def test_solutions_need_a_finished_exam(admin, alice, clk):
    built = individual(admin, clk, duration=600)
    c = take(alice, built, {0: "b"})
    running = Console(student("walker"), built)
    running.start()
    r = release(admin, built, solutions=True)
    assert r.status_code == 409 and code(r) == "exam_still_running"
    assert api(alice).get(f"/api/student/attempts/{c.attempt_id}/review").status_code == 403

    # Past the last possible deadline (latest start + duration) nobody can attempt any more;
    # the walker's overdue attempt is finalised first, so the release goes through.
    clk.set(clk.now() + timedelta(hours=2, seconds=601))
    r = release(admin, built, solutions=True)
    assert r.status_code == 200 and r.data["solutions_released"] is True
    assert Attempt.objects.get(pk=running.attempt_id).submit_reason == "expired"


def test_untimed_exam_without_end_must_be_closed_before_releasing_solutions(admin, alice, clk):
    built = make_exam(admin, mode="untimed", duration=None)
    c = take(alice, built, {0: "b"})
    assert code(release(admin, built, solutions=True)) == "exam_still_running"
    api(admin).post(f"/api/admin/exams/{built.exam.id}/close", {}, format="json")
    assert release(admin, built, solutions=True, scores=True).status_code == 200
    assert api(alice).get(f"/api/student/attempts/{c.attempt_id}/review").status_code == 200


def test_release_requires_a_published_exam_and_admin_rights(admin, alice, clk):
    draft = make_exam(admin, mode="untimed", duration=None, publish=False)
    assert code(release(admin, draft, scores=True)) == "not_published"
    built = individual(admin, clk)
    assert api(alice).post(f"/api/admin/exams/{built.exam.id}/release", {"scores": True}, format="json").status_code == 403
    assert release(admin, built).status_code == 200  # no flags: nothing changes


def test_in_progress_attempt_has_no_result_even_when_released(admin, alice, clk):
    built = individual(admin, clk)
    c = Console(alice, built)
    c.start()
    release(admin, built, scores=True)
    r = api(alice).get(f"/api/student/attempts/{c.attempt_id}/result")
    assert r.status_code == 409 and code(r) == "not_submitted"


# --- student analytics ------------------------------------------------------------------------------


def test_student_result_payload(admin, alice, clk):
    built = individual(
        admin, clk, question_factory=make_gate_mcq,
        sections=[("Physics", 3, None), ("Chemistry", 2, None)],
    )
    # Physics: correct, wrong, wrong. Chemistry: correct, unanswered.
    keys = [str(q.id) for q in built.questions]
    c = Console(alice, built)
    c.start()
    for index, option in {0: "b", 1: "a", 2: "d", 3: "b"}.items():
        c.answer(keys[index], {"selected": option})
    clk.advance(120)
    c.submit()
    release(admin, built, scores=True)
    r = api(alice).get(f"/api/student/attempts/{c.attempt_id}/result")
    assert r.status_code == 200
    d = r.data
    assert d["score"] == {"total": {"exact": "4/3", "display": "1.33"}, "max": {"exact": "5", "display": "5"}}
    assert d["counts"] == {"correct": 2, "partial": 0, "incorrect": 2, "unanswered": 1, "attempted": 4, "total": 5}
    assert d["accuracy"]["value"] == {"ratio": "1/2", "percent": "50"}
    assert "fully correct" in d["accuracy"]["definition"]
    assert d["negative_marks_lost"] == {"exact": "2/3", "display": "0.67"}
    phys, chem = d["sections"]
    assert (phys["title"], phys["marks"]["exact"], phys["max_marks"]["exact"]) == ("Physics", "1/3", "3")
    assert phys["counts"]["incorrect"] == 2 and phys["accuracy"]["percent"] == "33.33"
    assert (chem["marks"]["exact"], chem["counts"]["unanswered"], chem["accuracy"]["ratio"]) == ("1", 1, "1")
    assert d["time_spent_seconds"] == 120 and sum(a["seconds"] for a in d["time_allocation"]) == 120
    assert {a["title"] for a in d["time_allocation"]} == {"Physics", "Chemistry"}
    assert d["topics"][0]["topic"] == "kinematics" and d["topics"][0]["questions"] == 5
    assert (d["rank"]["rank"], d["rank"]["of"]) == (1, 1) and d["rank"]["counts_for_ranking"] is True
    assert d["cohort"]["n"] == 1 and d["cohort"]["small_cohort"] is True and d["cohort"]["incomplete"] is False
    # No per-question correctness anywhere in the payload.
    text = json.dumps(d)
    assert "questions" not in d and not any(k in text for k in keys)
    assert "SOLUTION-SECRET" not in text and "answer_key" not in text


def test_review_shows_answers_in_the_students_own_order(admin, alice, clk):
    built = individual(admin, clk, n=5, policies={"shuffle": {"options": True, "questions": True}})
    c = take(alice, built, {0: "b", 1: "a"})
    api(admin).post(f"/api/admin/exams/{built.exam.id}/close", {}, format="json")
    release(admin, built, scores=True, solutions=True)
    r = api(alice).get(f"/api/student/attempts/{c.attempt_id}/review")
    assert r.status_code == 200
    questions = r.data["questions"]
    attempt = Attempt.objects.get(pk=c.attempt_id)
    from apps.attempts.ordering import sequence_of

    assert [q["key"] for q in questions] == sequence_of(attempt.ordering)
    by_key = {q["key"]: q for q in questions}
    answered_correct = str(built.questions[0].id)
    q = by_key[answered_correct]
    assert q["answer_key"] == {"correct": ["b"]} and "SOLUTION-SECRET" in q["solution_md"]
    shown = {o["id"]: o["label"] for o in q["definition"]["options"]}
    assert q["correct_option_labels"] == [shown["b"]]  # the letter this student saw for option "b"
    assert q["response"]["payload"] == {"selected": "b"} and q["classification"] == "correct" and q["score"]["exact"] == "4"
    assert q["explanation"] and q["number"] == questions.index(q) + 1
    wrong = by_key[str(built.questions[1].id)]
    assert wrong["classification"] == "incorrect" and wrong["score"]["exact"] == "-1"
    unanswered = by_key[str(built.questions[2].id)]
    assert unanswered["classification"] == "unanswered" and unanswered["response"]["payload"] is None
    assert r.data["sections"][0]["question_keys"] == sequence_of(attempt.ordering)
    assert "params" not in json.dumps(r.data) and "grading" not in json.dumps(r.data)


# --- ranking and cohort -----------------------------------------------------------------------------------


def run_cohort(admin, clk):
    built = individual(admin, clk, n=3)
    scenarios = {
        "top": {0: "b", 1: "b", 2: "b"},    # 12
        "mid1": {0: "b", 1: "b"},           # 8
        "mid2": {0: "b", 1: "b", 2: None},  # 8 (tie)
        "low": {0: "b"},                    # 4
    }
    consoles = {name: take(student(name), built, answers) for name, answers in scenarios.items()}
    return built, consoles


def test_rank_uses_standard_competition_ranking(admin, clk):
    built, consoles = run_cohort(admin, clk)
    release(admin, built, scores=True)
    ranks = {}
    for name, c in consoles.items():
        d = api(User.objects.get(username=name)).get(f"/api/student/attempts/{c.attempt_id}/result").data
        ranks[name] = (d["rank"]["rank"], d["cohort"]["percentile"])
    assert ranks == {"top": (1, "100"), "mid1": (2, "75"), "mid2": (2, "75"), "low": (4, "25")}  # 1, 2, 2, 4


def test_cohort_statistics_and_flags(admin, clk):
    built, consoles = run_cohort(admin, clk)
    release(admin, built, scores=True)
    d = api(User.objects.get(username="top")).get(f"/api/student/attempts/{consoles['top'].attempt_id}/result").data
    c = d["cohort"]
    assert (c["n"], c["mean"]["display"], c["median"]["display"], c["highest"]["display"], c["lowest"]["display"]) == (4, "8", "8", "12", "4")
    assert c["small_cohort"] is True and c["incomplete"] is False and "same as you or less" in c["percentile_definition"]
    # Someone still writing makes the cohort incomplete (ranks may change).
    Console(student("slowpoke"), built).start()
    d = api(User.objects.get(username="top")).get(f"/api/student/attempts/{consoles['top'].attempt_id}/result").data
    assert d["cohort"]["incomplete"] is True and d["cohort"]["n"] == 4


def test_a_cohort_of_five_is_not_small(admin, clk):
    built = individual(admin, clk, n=2)
    consoles = [take(student(f"s{i}"), built, {0: "b"}) for i in range(5)]
    release(admin, built, scores=True)
    d = api(User.objects.get(username="s0")).get(f"/api/student/attempts/{consoles[0].attempt_id}/result").data
    assert d["cohort"]["small_cohort"] is False and d["rank"]["rank"] == 1


# --- administrator -----------------------------------------------------------------------------------------


def test_admin_results_table_summary_and_distribution(admin, clk):
    built, consoles = run_cohort(admin, clk)
    r = api(admin).get(f"/api/admin/exams/{built.exam.id}/results")
    assert r.status_code == 200
    rows = r.data["rows"]
    assert [(row["student"]["username"], row["rank"]) for row in rows[:1]] == [("top", 1)]
    assert sorted(row["rank"] for row in rows) == [1, 2, 2, 4]
    top = rows[0]
    assert top["score"]["exact"] == "12" and top["counts"] == {"correct": 3, "partial": 0, "incorrect": 0, "unanswered": 0}
    assert top["attempted"] == 3 and top["accuracy"]["percent"] == "100" and top["submit_reason"] == "manual"
    assert top["submitted_at"] and top["duration_seconds"] == 0 and top["violation_count"] == 0
    s = r.data["summary"]
    assert (s["n"], s["mean"]["display"], s["median"]["display"], s["highest"]["display"], s["lowest"]["display"]) == (4, "8", "8", "12", "4")
    assert s["in_progress"] == 0 and s["std_dev"] == "2.83"
    bins = r.data["distribution"]
    assert len(bins) == 10 and sum(b["count"] for b in bins) == 4
    assert bins[0]["from"]["exact"] == "0" and bins[-1]["to"]["exact"] == "12"
    assert bins[-1]["count"] == 1  # the top score falls in the last (inclusive) bin


def test_distribution_handles_negative_totals(admin, alice, clk):
    built = individual(admin, clk, n=2)
    take(alice, built, {0: "a", 1: "a"})  # -2
    bins = api(admin).get(f"/api/admin/exams/{built.exam.id}/results").data["distribution"]
    assert bins[0]["from"]["exact"] == "-2" and sum(b["count"] for b in bins) == 1 and bins[0]["count"] == 1


def test_results_csv(admin, clk):
    built, _ = run_cohort(admin, clk)
    User.objects.filter(username="low").update(display_name='=HYPERLINK("http://evil","click")')
    r = api(admin).get(f"/api/admin/exams/{built.exam.id}/results.csv")
    assert r.status_code == 200 and r["Content-Type"].startswith("text/csv")
    assert "attachment" in r["Content-Disposition"]
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8"))))
    assert rows[0][:5] == ["rank", "username", "name", "score", "max_score"]
    assert len(rows) == 5
    assert [row[0] for row in rows[1:]] == ["1", "2", "2", "4"]
    low = rows[-1]
    assert low[1] == "low" and low[3] == "4" and low[2].startswith("'=")  # formula injection neutralised


def test_admin_attempt_result_has_question_level_detail(admin, alice, clk):
    built = individual(admin, clk, n=3)
    c = take(alice, built, {0: "b", 1: "a"})
    r = api(admin).get(f"/api/admin/attempts/{c.attempt_id}/result")
    assert r.status_code == 200
    assert r.data["student"]["username"] == "alice" and r.data["score"]["total"]["exact"] == "3"
    classes = [q["classification"] for q in r.data["questions"]]
    assert classes == ["correct", "incorrect", "unanswered"]
    assert all("answer_key" in q and "solution_md" in q and q["explanation"] for q in r.data["questions"])
    still = Console(student("w"), built)
    still.start()
    assert code(api(admin).get(f"/api/admin/attempts/{still.attempt_id}/result")) == "not_submitted"


def test_results_endpoints_404_for_unknown_or_draft_exams(admin, clk):
    draft = make_exam(admin, mode="untimed", duration=None, publish=False)
    assert api(admin).get(f"/api/admin/exams/{draft.exam.id}/results").status_code == 404
    assert api(admin).get("/api/admin/exams/00000000-0000-0000-0000-000000000000/results.csv").status_code == 404


def test_empty_exam_results(admin, clk):
    built = individual(admin, clk)
    r = api(admin).get(f"/api/admin/exams/{built.exam.id}/results")
    assert r.data["rows"] == [] and r.data["summary"]["n"] == 0 and r.data["distribution"] == []
