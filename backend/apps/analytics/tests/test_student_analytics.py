"""Student analytics on one attempt with a scripted, exactly known event log.

Paper (5 questions, MCQ +4 / -1, setter estimate 60 s each):
  Q1 [kinematics, energy] correct   Q2 [kinematics] wrong, marked   Q3 [energy] correct
  Q4 [optics] unanswered but viewed Q5 [optics] never opened
Attempt: start T0, submission T0 + 600 s. Marks 4 - 1 + 4 = 7 of 20.
"""

import json
from fractions import Fraction

import pytest

from apps.attempts.tests.fixtures import api
from apps.results.models import QuestionResult

from .helpers import exam_with_questions, finish, heartbeats, mark_visited, release, script, student, take

pytestmark = pytest.mark.django_db

SPECS = [(["kinematics", "energy"], 60), (["kinematics"], 60), (["energy"], 60), (["optics"], 60), (["optics"], 60)]


@pytest.fixture
def scene(admin, alice, clk):
    built = exam_with_questions(admin, clk, SPECS)
    c, keys, seconds = take(alice, built, {0: "b", 1: "a", 2: "b"}, marked=(1,))
    attempt = finish(c, 600, clk)
    q1, q2, q3, q4, q5 = keys
    mark_visited(attempt, q4)
    rows = [
        ("question_enter", q1, 0, None), ("question_exit", q1, 40, None),
        ("question_enter", q2, 40, None), ("question_exit", q2, 60, None),
        ("question_enter", q3, 60, None), ("question_exit", q3, 200, None),
        ("question_enter", q4, 200, None), ("question_exit", q4, 400, None),
        ("question_enter", q1, 400, None), ("question_exit", q1, 430, None),
        ("visibility_hidden", q3, 150, {"period_id": "h1", "duration_ms": 30000}),  # hidden 120..150
        ("response_changed", q1, 30, {"revision": 1, "payload": {"selected": "a"}, "marked_for_review": False}),
        ("response_changed", q1, 38, {"revision": 2, "payload": {"selected": "b"}, "marked_for_review": False}),
        ("response_changed", q2, 55, {"revision": 1, "payload": {"selected": "a"}, "marked_for_review": False}),
        ("review_changed", q2, 56, {"marked": True}),
        ("response_changed", q3, 100, {"revision": 1, "payload": {"selected": "b"}, "marked_for_review": False}),
        ("response_changed", q3, 170, {"revision": 2, "payload": {"selected": "a"}, "marked_for_review": False}),
        ("response_changed", q3, 190, {"revision": 3, "payload": {"selected": "b"}, "marked_for_review": False}),
        *heartbeats(),
    ]
    script(attempt, rows)
    return built, attempt, keys, alice


def url(attempt, name):
    return f"/api/student/analytics/attempts/{attempt.pk}/{name}"


def get(user, attempt, name, **params):
    return api(user).get(url(attempt, name), params)


# --- release flags are enforced on every endpoint ---------------------------------------------------------


ENDPOINTS = ["overview", "time-strategy", "sections-topics", "compare", "questions", "review-flags", "response-changes", "recommendations"]


def test_nothing_is_available_before_release(scene):
    built, attempt, keys, alice = scene
    for name in ENDPOINTS:
        r = get(alice, attempt, name)
        assert r.status_code == 403 and r.data["error"]["code"] == "results_not_released", name
    assert api(alice).get("/api/student/analytics/history").data["attempts"][0]["score"] is None


def test_scores_only_release_shows_the_score_and_withholds_the_rest(scene, admin):
    built, attempt, keys, alice = scene
    release(admin, built, "scores")
    r = get(alice, attempt, "overview")
    assert r.status_code == 200
    assert r.data["score"]["marks"]["exact"] == "7" and r.data["score"]["max_attainable"]["exact"] == "20"
    assert "counts" not in r.data and "withheld" in r.data
    for name in ("time-strategy", "sections-topics", "questions", "review-flags", "recommendations"):
        assert get(alice, attempt, name).status_code == 403, name
    assert get(alice, attempt, "response-changes").status_code == 403
    assert get(alice, attempt, "compare").status_code == 403  # neither cohort nor ranks released


def test_breakdown_does_not_reveal_responses(scene, admin):
    built, attempt, keys, alice = scene
    release(admin, built, "scores", "breakdown")
    q = get(alice, attempt, "questions").data["questions"]
    assert all("response" not in row for row in q)
    assert get(alice, attempt, "response-changes").status_code == 403


def test_other_students_cannot_read_my_analytics(scene, admin, bob):
    built, attempt, keys, alice = scene
    release(admin, built, "scores", "breakdown", "responses", "answers", "ranks", "cohort")
    for name in ENDPOINTS:
        assert get(bob, attempt, name).status_code == 404, name
        assert api(admin).get(url(attempt, name)).status_code == 403, name  # admins use the admin endpoints
    assert api(None).get(url(attempt, "overview")).status_code in (401, 403)


# --- overview -----------------------------------------------------------------------------------------------------


def test_overview_exact_numbers(scene, admin):
    built, attempt, keys, alice = scene
    release(admin, built, "scores", "breakdown")
    d = get(alice, attempt, "overview").data
    assert d["score"]["percent_of_max"]["percent"] == "35"
    c = d["counts"]
    assert (c["total_questions"], c["attempted"], c["visited"], c["skipped"], c["unvisited"]) == (5, 3, 4, 1, 1)
    assert (c["correct"], c["partial"], c["incorrect"], c["unanswered"]) == (2, 0, 1, 2)
    assert d["strict_accuracy"]["value"]["ratio"] == "2/3" and d["strict_accuracy"]["value"]["percent"] == "66.67"
    assert "fully correct" in d["strict_accuracy"]["definition"]
    nm = d["negative_marking"]
    assert nm["negatively_marked_questions"] == 1 and nm["marks_lost"]["exact"] == "1" and nm["gross_positive_marks"]["exact"] == "8"
    pc = d["partial_credit"]
    assert pc["any_credit_rate"]["value"]["ratio"] == "2/3"
    assert pc["marks_efficiency"]["value"]["ratio"] == "7/12"  # 7 marks of the 12 attainable on attempted questions
    assert pc["partial_questions"] == 0 and pc["marks_from_partial"]["exact"] == "0"
    assert d["pace"]["marks_per_minute"]["value"] == pytest.approx(0.7)  # 7 marks / 10 min
    assert d["pace"]["telemetry"] == "full" and d["pace"]["viewing_seconds"] == 400
    assert d["pace"]["marks_per_minute"]["definition"]


# --- time & strategy ---------------------------------------------------------------------------------------------


def test_time_strategy_reconstruction(scene, admin):
    built, attempt, keys, alice = scene
    release(admin, built, "scores", "breakdown")
    d = get(alice, attempt, "time-strategy").data
    q1, q2, q3, q4, q5 = keys
    t = d["totals"]
    assert d["telemetry"] == "full"
    assert (t["elapsed_seconds"], t["foreground_seconds"], t["viewing_seconds"], t["hidden_seconds"]) == (600, 430, 400, 30)
    assert (t["offline_seconds"], t["unattributed_seconds"], t["paused_seconds"], t["uncertain_seconds"]) == (0, 170, 0, 0)
    per = {q["key"]: q for q in d["questions"]}
    assert per[q1]["visits"] == 2 and per[q1]["first_visit_viewing_seconds"] == 40 and per[q1]["revisit_viewing_seconds"] == 30
    assert per[q2]["viewing_seconds"] == 20 and per[q3]["viewing_seconds"] == 110 and per[q3]["hidden_seconds"] == 30
    assert per[q4]["viewing_seconds"] == 200 and per[q5]["viewing_seconds"] == 0 and per[q5]["visits"] == 0
    assert [(x["from_question"], x["to_question"]) for x in d["timeline"]["transitions"]] == [(q1, q2), (q2, q3), (q3, q4), (q4, q1)]
    assert d["timeline"]["transitions"][-1]["revisit"] is True
    assert d["time_distribution"]["questions_with_viewing_time"] == 4
    assert d["time_distribution"]["median_seconds"] == 90  # viewing: 20, 70, 110, 200 -> (70 + 110) / 2
    assert d["time_distribution"]["p90_seconds"] == 200  # ceil(0.9 * 4) = 4th smallest
    bins = {b["label"]: b["count"] for b in d["time_distribution"]["bins"]}
    assert bins["15-30"] == 1 and bins["60-120"] == 2 and bins["120-240"] == 1
    speed = {p["key"]: p for p in d["speed_vs_correctness"]}
    assert speed[q2]["score_ratio"] == -0.25 and speed[q1]["score_ratio"] == 1.0 and speed[q4]["score_ratio"] == 0.0
    # halves split at T0 + 300: every answer was saved before it
    assert d["halves"]["early"]["answered"] == 3 and d["halves"]["early"]["correct"] == 2
    assert d["halves"]["early"]["accuracy"]["ratio"] == "2/3" and d["halves"]["late"]["answered"] == 0
    assert d["halves"]["early"]["viewing_seconds"] == 20 + 40 + 110 + 200  # visits that started before the midpoint
    assert d["halves"]["late"]["viewing_seconds"] == 30
    # progression: final scores credited at the final save
    pts = [(p["question_key"], p["offset_seconds"], p["cumulative"]["exact"]) for p in d["progression"]["points"]]
    assert pts == [(q1, 38, "4"), (q2, 55, "3"), (q3, 190, "7")]


def test_legacy_attempt_marks_time_uncertain_and_history_unavailable(admin, alice, clk):
    built = exam_with_questions(admin, clk, SPECS[:2])
    c, keys, _ = take(alice, built, {0: "b", 1: "a"})
    attempt = finish(c, 120, clk)
    script(
        attempt,
        [
            ("question_enter", keys[0], 0, None), ("question_exit", keys[0], 100, None),
            ("response_changed", keys[0], 50, {"revision": 1}),  # written before V2: no payload
            ("response_changed", keys[1], 60, {"revision": 1}),
        ],
    )
    release(admin, built, "scores", "breakdown", "responses", "answers")
    d = get(alice, attempt, "time-strategy").data
    assert d["telemetry"] == "legacy" and d["heartbeat_count"] == 0
    assert d["totals"]["viewing_seconds"] == 100 and d["totals"]["uncertain_seconds"] == 100  # never fabricated as certain
    assert d["totals"]["offline_seconds"] == 0
    ch = get(alice, attempt, "response-changes").data
    assert {q["state"] for q in ch["questions"]} == {"unavailable"}
    assert all(q["detail"] == "unavailable" for q in ch["questions"])
    assert ch["transitions"] == {} and ch["unavailable_questions"] == 2
    rec = get(alice, attempt, "recommendations").data["recommendations"]
    assert any(r["rule"] == "time_data_quality" for r in rec)


# --- sections & topics -----------------------------------------------------------------------------------------------


def test_sections_and_overlapping_topics(scene, admin):
    built, attempt, keys, alice = scene
    release(admin, built, "scores", "breakdown")
    d = get(alice, attempt, "sections-topics").data
    (sec,) = d["sections"]
    assert sec["questions"] == 5 and sec["marks"]["exact"] == "7" and sec["max_marks"]["exact"] == "20"
    assert sec["viewing_seconds"] == 400
    topics = {t["topic"]: t for t in d["topics"]}
    assert set(topics) == {"kinematics", "energy", "optics"}
    assert topics["kinematics"]["marks"]["exact"] == "3" and topics["kinematics"]["max_marks"]["exact"] == "8"
    assert topics["kinematics"]["marks_ratio"]["ratio"] == "3/8" and topics["kinematics"]["denominator_questions"] == 2
    assert topics["energy"]["marks_ratio"]["ratio"] == "1"
    assert topics["optics"]["marks_ratio"]["ratio"] == "0" and topics["optics"]["unanswered"] == 2
    # overlapping topics: the topic rows add up to more questions than exist
    assert d["topic_overlap"]["sum_of_topic_question_counts"] == 6 and sec["questions"] == 5
    assert "must not be added" in d["topic_overlap"]["note"]
    assert [t["topic"] for t in d["topic_weaknesses"]] == ["optics", "kinematics"]
    assert d["by_question_type"][0]["type"] == "mcq" and d["by_question_type"][0]["questions"] == 5


# --- questions list, classifications, filters ----------------------------------------------------------------------


def test_question_classification_and_filters(scene, admin):
    built, attempt, keys, alice = scene
    release(admin, built, "scores", "breakdown")
    q1, q2, q3, q4, q5 = keys
    d = get(alice, attempt, "questions").data
    cls = {q["key"]: q["time_class"] for q in d["questions"]}
    assert cls == {
        q1: "efficient_correct",  # 70 s < 1.5 x 60
        q2: "fast_incorrect",  # 20 s < 0.5 x 60
        q3: "slow_correct",  # 110 s >= 90
        q4: "unanswered_high_time",  # 200 s >= 90, no answer
        q5: "unanswered",
    }
    assert d["questions"][0]["time_reference"] == {"source": "setter_estimate", "seconds": 60.0}
    assert d["thresholds"]["slow_factor"] == 1.5 and d["thresholds"]["fast_factor"] == 0.5
    assert d["bookmarks_available"] in (True, False)

    def keys_of(**params):
        return [q["key"] for q in get(alice, attempt, "questions", **params).data["questions"]]

    assert keys_of(filter="incorrect") == [q2]
    assert keys_of(filter="negative") == [q2]
    assert keys_of(filter="marked") == [q2]
    assert keys_of(filter="revisited") == [q1]
    assert keys_of(filter="unanswered") == [q4, q5]
    assert keys_of(filter="time_intensive") == [q3, q4]
    assert keys_of(filter="incorrect,marked") == [q2]
    assert keys_of(filter="incorrect,revisited") == []
    assert keys_of(classification="slow_correct") == [q3]
    assert keys_of(filter="partial") == []
    assert get(alice, attempt, "questions", filter="nonsense").status_code == 400
    # the list never carries answers or solutions
    text = json.dumps(d)
    assert "SOLUTION-SECRET" not in text and "answer_key" not in text and "solution" not in text.replace("solutions", "")


def test_classification_uses_cohort_median_when_there_is_no_estimate(admin, alice, clk):
    """No setter estimate: the median viewing time of >= 5 fully-correct participants is the reference."""
    built = exam_with_questions(admin, clk, [(["t"], None)])
    users = [student(n) for n in ("p1", "p2", "p3", "p4", "p5")]
    times = [30, 40, 50, 60, 70]  # correct participants' viewing seconds -> median 50
    attempts = []
    for u, tsec in zip(users + [alice], times + [100]):
        c, keys, _ = take(u, built, {0: "b"})
        a = finish(c, 300, clk)
        script(a, [("question_enter", keys[0], 0, None), ("question_exit", keys[0], tsec, None), *heartbeats(15, 300)])
        attempts.append(a)
        clk.set(a.started_at)  # let the next student start "at the same time"
        clk.advance(1)
    release(admin, built, "scores", "breakdown", "cohort")
    d = get(alice, attempts[-1], "questions").data
    (q,) = d["questions"]
    # 6 correct participants: 30,40,50,60,70,100 -> median 55; alice 100 >= 1.5 x 55 = 82.5
    assert q["time_reference"]["source"] == "median_of_correct_participants" and q["time_reference"]["seconds"] == 55.0
    assert q["time_reference"]["n"] == 6
    assert q["time_class"] == "slow_correct"
    # without the cohort flag no peer data is used
    from apps.results.services import set_release

    set_release(built.exam.id, admin, flags={"cohort": False})
    q = get(alice, attempts[-1], "questions").data["questions"][0]
    assert q["time_reference"] is None and q["time_class"] == "unclassified_no_reference"


# --- review flags, response changes, recommendations -------------------------------------------------------------


def test_review_flags(scene, admin):
    built, attempt, keys, alice = scene
    release(admin, built, "scores", "breakdown")
    d = get(alice, attempt, "review-flags").data
    assert d["marked_count"] == 1 and d["outcomes"] == {"correct": 0, "partial": 0, "incorrect": 1, "unanswered": 0}
    assert d["strict_accuracy_marked"]["ratio"] == "0" and d["strict_accuracy_unmarked"]["ratio"] == "1"
    assert d["questions"][0]["key"] == keys[1] and d["questions"][0]["flag_changes"] == 1


def test_response_changes_transitions(scene, admin):
    built, attempt, keys, alice = scene
    release(admin, built, "scores", "breakdown", "responses", "answers")
    q1, q2, q3, _, _ = keys
    d = get(alice, attempt, "response-changes").data
    assert d["questions_changed"] == 3
    assert d["transitions"] == {"correct->correct": 1, "incorrect->correct": 1, "incorrect->incorrect": 1}
    assert d["net_marks_from_changes"]["exact"] == "5"  # Q1: -1 -> +4
    by = {q["key"]: q for q in d["questions"]}
    assert by[q1]["transition"] == "incorrect->correct" and by[q1]["change_count"] == 2
    assert [s["payload"] for s in by[q1]["sequence"]] == [{"selected": "a"}, {"selected": "b"}]
    assert [s["result"] for s in by[q3]["sequence_results"]] == ["correct", "incorrect", "correct"]
    # Responses released but not answers: sequences only, no grading of intermediate answers
    from apps.results.services import set_release

    set_release(built.exam.id, admin, flags={"answers": False, "solutions": False})
    d2 = get(alice, attempt, "response-changes").data
    assert "transitions" not in d2 and d2["withheld"]
    assert "transition" not in d2["questions"][0] and "sequence" in d2["questions"][0]


def test_recommendations_link_to_questions(scene, admin):
    built, attempt, keys, alice = scene
    release(admin, built, "scores", "breakdown", "responses", "answers")
    q1, q2, q3, q4, q5 = keys
    d = get(alice, attempt, "recommendations").data
    by = {}
    for r in d["recommendations"]:
        by.setdefault(r["rule"], []).append(r)
    assert set(by) == {"weak_topic", "time_sink", "unvisited"}  # one improved answer is below the rule threshold of 2
    assert {r["evidence"]["topic"] for r in by["weak_topic"]} == {"optics", "kinematics"}
    assert by["time_sink"][0]["question_keys"] == [q4]
    assert by["unvisited"][0]["question_keys"] == [q5] and by["unvisited"][0]["numbers"]
    assert "negative_marking" not in by  # 1 negative answer, 1/20 of the maximum
    assert all(r["question_keys"] is not None for r in d["recommendations"])
    assert "no machine-generated" in d["method"]


# --- history ------------------------------------------------------------------------------------------------------------


def test_history_across_exams_with_distinct_maxima(admin, alice, clk):
    small = exam_with_questions(admin, clk, SPECS[:2])
    big = exam_with_questions(admin, clk, SPECS[:4], title="Bigger paper")
    c1, _, _ = take(alice, small, {0: "b", 1: "b"})
    a1 = finish(c1, 60, clk)
    c2, _, _ = take(alice, big, {0: "b", 1: "a"})
    a2 = finish(c2, 60, clk)
    release(admin, small, "scores")  # `big` stays unreleased
    d = api(alice).get("/api/student/analytics/history").data
    rows = {r["exam_title"]: r for r in d["attempts"]}
    assert rows["Mock exam"]["score"]["marks"]["exact"] == "8" and rows["Mock exam"]["score"]["max_attainable"]["exact"] == "8"
    assert rows["Bigger paper"]["score"] is None and rows["Bigger paper"]["scores_released"] is False
    assert d["distinct_maxima"] == ["8"]
    assert "different paper" in d["note"].lower()
    assert len(d["by_exam"]) == 2
    other = api(student("zed")).get("/api/student/analytics/history").data
    assert other["attempts"] == []
    del a1, a2
