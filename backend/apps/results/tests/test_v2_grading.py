"""V2 results: grading errors, grade history, regrading, best-of totals, ranking policies."""

import threading
from datetime import timedelta

import pytest
from django.db import connection

from apps.accounts.models import User
from apps.attempts.models import Attempt
from apps.attempts.tests import fixtures
from apps.attempts.tests.fixtures import Console, api, make_exam, make_mcq, make_msq, preset
from apps.common.models import AuditLog
from apps.exams import services as exam_services
from apps.exams.models import Exam, ExamVersion
from apps.grading import api as grading_api
from apps.questions.models import Question
from apps.results import ranking, regrade, services
from apps.results.models import (
    AttemptGradeRevision,
    AttemptGrading,
    GradeAdjustment,
    GradeRun,
    QuestionResult,
    QuestionResultRevision,
)

pytestmark = pytest.mark.django_db


def code(r):
    return r.data["error"]["code"]


def individual(admin, clk, **kw):
    kw.setdefault("latest_start", clk.now() + timedelta(hours=2))
    return make_exam(admin, mode="individual", **kw)


def student(name):
    return User.objects.create_user(username=name, password="pw", role="student", display_name=name)


def take(user, built, answers, *, payloads=None):
    """Start, answer {index: option id / payload} and submit. Returns the console."""
    c = Console(user, built)
    started = c.start()
    assert started.status_code == 200, started.data
    keys = [str(q.id) for q in built.questions]
    for index, value in answers.items():
        if value is None:
            continue
        payload = value if isinstance(value, dict) else {"selected": value}
        assert c.answer(keys[index], payload).status_code == 200
    assert c.submit().status_code == 200
    return c


def attempt_of(c) -> Attempt:
    return Attempt.objects.get(pk=c.attempt_id)


def make_numeric(correct="5"):
    n = next(fixtures._counter)
    return Question.objects.create(
        type="numerical", title=f"N{n}", content_md=f"Value {n}?", definition={},
        answer_key={"accepted": [{"type": "exact", "value": correct}]}, solution_md="n",
        preset_version=preset("t-num-4-1", "fixed", {"correct": "4", "incorrect": "-1", "unanswered": "0"}), topics=["num"],
    )


def preview(admin, built, adjustments, reason="check"):
    return api(admin).post(f"/api/admin/exams/{built.exam.id}/regrade/preview", {"adjustments": adjustments, "reason": reason}, format="json")


def apply(admin, built, adjustments, token, reason="because"):
    return api(admin).post(
        f"/api/admin/exams/{built.exam.id}/regrade/apply",
        {"adjustments": adjustments, "reason": reason, "preview_token": token},
        format="json",
    )


def preview_apply(admin, built, adjustments):
    p = preview(admin, built, adjustments)
    assert p.status_code == 200, p.data
    a = apply(admin, built, adjustments, p.data["preview_token"])
    assert a.status_code == 200, a.data
    return p, a


def totals(built):
    return {a.user.username: (a.total_score_exact, str(a.max_score)) for a in Attempt.objects.filter(exam=built.exam).select_related("user")}


# --- P0: grading errors ----------------------------------------------------------------------------------


@pytest.fixture
def failing_grade(monkeypatch):
    """Make grading raise for any response selecting option "d"; ``state["on"]`` toggles it."""
    state = {"on": True}
    original = grading_api.grade

    def fake(qtype, definition, answer_key, strategy, params, payload):
        if state["on"] and payload and payload.get("selected") == "d":
            raise RuntimeError("boom: simulated grading defect")
        return original(qtype, definition, answer_key, strategy, params, payload)

    monkeypatch.setattr(grading_api, "grade", fake)
    return state


def test_a_question_that_raises_is_an_error_not_a_zero(admin, alice, clk, failing_grade):
    built = individual(admin, clk, n=3)
    c = take(alice, built, {0: "b", 1: "d"})  # q1 raises, q2 unanswered
    attempt = attempt_of(c)
    assert attempt.status == "submitted" and attempt.receipt_code  # the submission is always preserved
    assert services.grading_status(attempt) == "error"
    assert attempt.graded_at is None and attempt.total_score is None and attempt.total_score_exact == ""
    rows = {r.position: r for r in QuestionResult.objects.filter(attempt=attempt)}
    assert rows[0].status == "graded" and rows[0].score_exact == "4" and rows[0].classification == "correct"
    bad = rows[1]
    assert bad.status == "error" and bad.score is None and bad.score_exact == "" and bad.classification == ""
    assert bad.response_payload == {"selected": "d"}  # the response itself is intact
    assert bad.details["error"]["error_class"] == "RuntimeError"
    entry = AuditLog.objects.get(action="grading.error")
    assert entry.target_id == str(attempt.pk)
    assert entry.payload["errors"][0] == {"question_key": str(built.questions[1].id), "error_class": "RuntimeError", "message": "boom: simulated grading defect"}
    assert "selected" not in str(entry.payload)  # no student data in the audit entry
    assert attempt.responses.get(question_key=str(built.questions[1].id)).payload == {"selected": "d"}


def test_grading_errors_block_release_and_students_see_pending_review(admin, alice, clk, failing_grade):
    built = individual(admin, clk, n=3)
    c = take(alice, built, {0: "b", 1: "d"})
    r = api(admin).post(f"/api/admin/exams/{built.exam.id}/release", {"scores": True}, format="json")
    assert r.status_code == 409 and code(r) == "grading_incomplete"
    assert r.data["error"]["details"]["grading"]["error"] == 1
    # Even if scores were released earlier, the student never sees a misleading score.
    from apps.results.models import ReleasePolicy

    ReleasePolicy.objects.create(exam=built.exam, scores=True, released={"scores": "2026-01-01T00:00:00+00:00"})
    res = api(alice).get(f"/api/student/attempts/{c.attempt_id}/result")
    assert res.status_code == 200 and res.data["result_state"] == "pending_review" and res.data["score"] is None
    mine = api(alice).get("/api/student/results").data["results"][0]
    assert mine["result_state"] == "pending_review" and mine["score"] is None and "pending review" in mine["pending_review_message"]


def test_admin_lists_issues_and_retry_fixes_them_with_history(admin, alice, bob, clk, failing_grade):
    built = individual(admin, clk, n=3)
    ca = take(alice, built, {0: "b", 1: "d"})
    cb = take(bob, built, {0: "b", 1: "b"})
    issues = api(admin).get(f"/api/admin/exams/{built.exam.id}/grading-issues").data
    assert issues["counts"]["error"] == 1 and issues["counts"]["graded"] == 1 and issues["counts"]["problems"] == 1
    assert [a["attempt_id"] for a in issues["attempts"]] == [ca.attempt_id]
    assert issues["attempts"][0]["errors"][0]["error_class"] == "RuntimeError"
    assert issues["attempts"][0]["student"]["username"] == "alice"
    results = api(admin).get(f"/api/admin/exams/{built.exam.id}/results").data
    assert results["grading_issues"] == {"error": 1, "pending": 0, "total": 1}
    assert [r["student"]["username"] for r in results["rows"]] == ["bob"]  # no half-graded rows

    still = api(admin).post(f"/api/admin/exams/{built.exam.id}/regrade-errors", {}, format="json")
    assert still.status_code == 200 and still.data["retried"] == 1 and still.data["still_error"] == 1
    failing_grade["on"] = False  # the defect is fixed
    fixed = api(admin).post(f"/api/admin/exams/{built.exam.id}/regrade-errors", {"reason": "hotfix"}, format="json")
    assert fixed.data["fixed"] == 1 and fixed.data["run"]["kind"] == "retry"
    attempt = attempt_of(ca)
    assert services.grading_status(attempt) == "graded" and attempt.total_score_exact == "3"  # +4 -1 +0
    assert AuditLog.objects.filter(action="grading.retry").count() == 2
    # History: the erroring revision is still retrievable.
    runs = list(AttemptGradeRevision.objects.filter(attempt=attempt).order_by("run__number").values_list("status", "total_score_exact"))
    assert runs == [("error", ""), ("error", ""), ("graded", "3")]
    old = QuestionResultRevision.objects.get(attempt=attempt, run__number=1, question_key=str(built.questions[1].id))
    assert old.status == "error" and old.score is None
    assert api(admin).get(f"/api/admin/exams/{built.exam.id}/grading-issues").data["counts"]["problems"] == 0
    api(admin).post(f"/api/admin/exams/{built.exam.id}/close", {}, format="json")
    assert api(admin).post(f"/api/admin/exams/{built.exam.id}/release", {"scores": True}, format="json").status_code == 200
    assert api(alice).get(f"/api/student/attempts/{ca.attempt_id}/result").data["score"]["total"]["exact"] == "3"
    history = api(admin).get(f"/api/admin/attempts/{ca.attempt_id}/grade-history").data
    assert [h["status"] for h in history["revisions"]] == ["error", "error", "graded"]
    assert cb.attempt_id  # bob untouched
    assert attempt_of(cb).grading_record.current_run.number == 1


def test_retry_a_single_attempt(admin, alice, bob, clk, failing_grade):
    built = individual(admin, clk, n=2)
    ca = take(alice, built, {0: "d"})
    cb = take(bob, built, {1: "d"})
    failing_grade["on"] = False
    r = api(admin).post(f"/api/admin/attempts/{ca.attempt_id}/retry-grading", {}, format="json")
    assert r.data["retried"] == 1 and r.data["fixed"] == 1
    assert services.grading_status(attempt_of(cb)) == "error"  # only the requested attempt was retried


def test_a_failure_outside_question_grading_still_preserves_the_submission(admin, alice, clk, monkeypatch):
    from apps.results import services as svc

    def explode(*a, **k):
        raise ValueError("unexpected defect")

    real_compute = svc.compute_grade
    monkeypatch.setattr(svc, "compute_grade", explode)
    built = individual(admin, clk, n=2)
    c = take(alice, built, {0: "b"})
    attempt = attempt_of(c)
    assert attempt.status == "submitted" and services.grading_status(attempt) == "error"
    assert AuditLog.objects.filter(action="grading.error", target_id=str(attempt.pk)).exists()
    monkeypatch.setattr(svc, "compute_grade", real_compute)
    out = services.retry_errors(built.exam, admin)
    assert out["fixed"] == 1 and services.grading_status(attempt_of(c)) == "graded"


# --- grade history ----------------------------------------------------------------------------------------


def three_students(admin, clk):
    """3 MCQ (+4 / -1, correct = b). s1 b b b = 12; s2 b a - = 3; s3 a a a = -3."""
    built = individual(admin, clk, n=3)
    take(student("s1"), built, {0: "b", 1: "b", 2: "b"})
    take(student("s2"), built, {0: "b", 1: "a"})
    take(student("s3"), built, {0: "a", 1: "a", 2: "a"})
    return built


def test_initial_grading_creates_run_one_and_revisions(admin, clk):
    built = three_students(admin, clk)
    run = GradeRun.objects.get(exam=built.exam)
    assert (run.number, run.kind) == (1, "initial")
    assert QuestionResultRevision.objects.filter(run=run).count() == 9 and AttemptGradeRevision.objects.filter(run=run).count() == 3
    assert {g.status for g in AttemptGrading.objects.all()} == {"graded"} and AttemptGrading.objects.get(attempt__user__username="s1").max_score_exact == "12"


def test_migration_backfills_existing_results_into_an_initial_run(admin, clk):
    import importlib

    from django.apps import apps as django_apps

    built = three_students(admin, clk)
    Exam.objects.filter(pk=built.exam.pk).update(scores_released_at=clk.now(), solutions_released_at=clk.now())
    # Pretend this is V1 data: drop everything the V2 model added.
    AttemptGradeRevision.objects.all().delete()
    QuestionResultRevision.objects.all().delete()
    AttemptGrading.objects.all().delete()
    from apps.results.models import ReleasePolicy

    ReleasePolicy.objects.all().delete()
    GradeRun.objects.all().delete()
    importlib.import_module("apps.results.migrations.0003_backfill_grade_history").forwards(django_apps, None)
    run = GradeRun.objects.get(exam=built.exam)
    assert (run.number, run.kind) == (1, "initial")
    assert QuestionResultRevision.objects.filter(run=run).count() == 9 and QuestionResult.objects.count() == 9
    s1 = Attempt.objects.get(user__username="s1")
    assert s1.grading_record.status == "graded" and s1.grading_record.max_score_exact == "12"
    assert QuestionResultRevision.objects.get(run=run, attempt=s1, position=0).score_exact == "4"
    policy = ReleasePolicy.objects.get(exam=built.exam)
    assert policy.scores and policy.solutions and policy.answers and "scores" in policy.released


# --- regrading ------------------------------------------------------------------------------------------------


def test_replace_key_preview_equals_apply_and_history_is_preserved(admin, clk):
    built = three_students(admin, clk)
    q0 = str(built.questions[0].id)
    adjustments = [{"question_key": q0, "kind": "replace_key", "answer_key": {"correct": ["a"]}}]
    before_runs = GradeRun.objects.count()
    before_rows = list(QuestionResult.objects.order_by("pk").values_list("pk", "score_exact"))

    p = preview(admin, built, adjustments)
    assert p.status_code == 200
    # Nothing was written.
    assert GradeRun.objects.count() == before_runs and list(QuestionResult.objects.order_by("pk").values_list("pk", "score_exact")) == before_rows
    assert GradeAdjustment.objects.count() == 0
    rows = {r["student"]["username"]: r for r in p.data["rows"]}
    # Hand computed: s1 -1+4+4 = 7; s2 -1-1+0 = -2; s3 +4-1-1 = 2.
    assert {u: (r["old"]["total"]["exact"], r["new"]["total"]["exact"], r["delta"]["exact"]) for u, r in rows.items()} == {
        "s1": ("12", "7", "-5"), "s2": ("3", "-2", "-5"), "s3": ("-3", "2", "5"),
    }
    assert {u: (r["old"]["rank"], r["new"]["rank"], r["rank_change"]) for u, r in rows.items()} == {
        "s1": (1, 1, 0), "s2": (2, 3, -1), "s3": (3, 2, 1),
    }
    assert rows["s1"]["old"]["max"]["exact"] == rows["s1"]["new"]["max"]["exact"] == "12" and not rows["s1"]["max_changed"]
    moves = p.data["summary"]["questions"][q0]["classification_moves"]
    assert moves == {"correct->incorrect": 2, "incorrect->correct": 1}
    assert rows["s1"]["classification_changes"][0]["old"]["classification"] == "correct"
    assert p.data["summary"]["changed"] == 3 and p.data["summary"]["rank_changed"] == 2 and p.data["summary"]["errors"] == 0

    a = apply(admin, built, adjustments, p.data["preview_token"], reason="Key was wrong")
    assert a.status_code == 200 and a.data["run"]["number"] == 2 and a.data["run"]["kind"] == "regrade"
    assert totals(built) == {"s1": ("7", "12.0000"), "s2": ("-2", "12.0000"), "s3": ("2", "12.0000")}  # equals the preview
    # History: run 1 rows are still there, run 2 rows added; current rows follow run 2.
    s1 = Attempt.objects.get(user__username="s1")
    revs = list(QuestionResultRevision.objects.filter(attempt=s1, question_key=q0).order_by("run__number").values_list("run__number", "score_exact", "classification"))
    assert revs == [(1, "4", "correct"), (2, "-1", "incorrect")]
    assert list(AttemptGradeRevision.objects.filter(attempt=s1).order_by("run__number").values_list("total_score_exact", flat=True)) == ["12", "7"]
    assert QuestionResult.objects.get(attempt=s1, question_key=q0).score_exact == "-1"
    assert s1.grading_record.current_run.number == 2
    # Snapshot and responses were never touched.
    snapshot = ExamVersion.objects.get(pk=s1.exam_version_id).snapshot
    assert snapshot["questions"][q0]["answer_key"] == {"correct": ["b"]}
    assert s1.responses.get(question_key=q0).payload == {"selected": "b"}
    adj_row = GradeAdjustment.objects.get()
    assert (adj_row.kind, adj_row.question_key, adj_row.run.number) == ("replace_key", q0, 2)
    with pytest.raises(RuntimeError):
        adj_row.delete()  # append-only
    audit = AuditLog.objects.get(action="grading.regrade")
    assert audit.payload["reason"] == "Key was wrong" and audit.payload["changed"] == 3
    # Aggregates follow the current run.
    res = api(admin).get(f"/api/admin/exams/{built.exam.id}/results").data
    assert [(r["student"]["username"], r["rank"], r["score"]["exact"], r["grade_revision"]) for r in res["rows"]] == [
        ("s1", 1, "7", 2), ("s3", 2, "2", 2), ("s2", 3, "-2", 2),
    ]
    assert res["grade_run"]["number"] == 2
    csv_text = api(admin).get(f"/api/admin/exams/{built.exam.id}/results.csv").content.decode()
    assert csv_text.splitlines()[0].endswith("grade_revision") and csv_text.splitlines()[1].endswith(",2")


def test_apply_needs_the_matching_preview(admin, clk):
    built = three_students(admin, clk)
    q0 = str(built.questions[0].id)
    adjustments = [{"question_key": q0, "kind": "replace_key", "answer_key": {"correct": ["a"]}}]
    p = preview(admin, built, adjustments)
    assert code(apply(admin, built, adjustments, "")) == "validation_error"
    other = [{"question_key": q0, "kind": "replace_key", "answer_key": {"correct": ["c"]}}]
    r = apply(admin, built, other, p.data["preview_token"])
    assert r.status_code == 409 and code(r) == "preview_stale"
    assert apply(admin, built, adjustments, p.data["preview_token"], reason="  ").status_code == 400  # a reason is required
    assert GradeRun.objects.filter(exam=built.exam).count() == 1
    ok = apply(admin, built, adjustments, p.data["preview_token"])
    assert ok.status_code == 200
    # The same token cannot be replayed: the base run changed.
    assert code(apply(admin, built, adjustments, p.data["preview_token"])) == "preview_stale"


def test_invalid_adjustments_are_rejected(admin, clk):
    built = three_students(admin, clk)
    q0 = str(built.questions[0].id)
    bad = [
        {"question_key": "nope", "kind": "drop"},
        {"question_key": q0, "kind": "replace_key", "answer_key": {"correct": ["zzz"]}},
        {"question_key": q0, "kind": "award_full"},
        {"question_key": q0, "kind": "numeric_tolerance", "absolute": "1"},
        {"question_key": q0, "kind": "bogus"},
    ]
    r = preview(admin, built, bad)
    assert r.status_code == 400 and len(r.data["error"]["details"]["problems"]) == 5
    assert preview(admin, built, []).status_code == 400
    assert api(admin).post(f"/api/admin/exams/{built.exam.id}/regrade/preview", {}, format="json").status_code == 400


def test_accept_additional_answer_for_mcq(admin, clk):
    built = individual(admin, clk, n=2)
    take(student("x"), built, {0: "c"})  # wrong: -1
    take(student("y"), built, {0: "b"})  # right: +4
    q0 = str(built.questions[0].id)
    preview_apply(admin, built, [{"question_key": q0, "kind": "accept_answers", "values": ["c"]}])
    assert totals(built) == {"x": ("4", "8.0000"), "y": ("4", "8.0000")}
    # "accept" keeps working after a later change on another question.
    p = preview(admin, built, [{"question_key": str(built.questions[1].id), "kind": "drop"}])
    assert {r["student"]["username"]: r["new"]["total"]["exact"] for r in p.data["rows"]} == {"x": "4", "y": "4"}


def test_accept_alternative_set_for_msq(admin, clk):
    built = individual(admin, clk, n=1, question_factory=make_msq)
    take(student("x"), built, {0: ["a"]})  # exact-set policy: wrong -> -2
    take(student("y"), built, {0: ["a", "c"]})  # +4
    q0 = str(built.questions[0].id)
    assert totals(built) == {"x": ("-2", "4.0000"), "y": ("4", "4.0000")}
    preview_apply(admin, built, [{"question_key": q0, "kind": "accept_answers", "values": [["a"]]}])
    assert totals(built) == {"x": ("4", "4.0000"), "y": ("4", "4.0000")}


def test_numeric_tolerance_and_accepted_values(admin, clk):
    built = individual(admin, clk, n=1, question_factory=make_numeric)
    for name, value in (("exact", "5"), ("near", "5.04"), ("far", "5.5")):
        take(student(name), built, {0: {"value": value}})
    q0 = str(built.questions[0].id)
    assert totals(built)["near"][0] == "-1"
    preview_apply(admin, built, [{"question_key": q0, "kind": "numeric_tolerance", "absolute": "0.05"}])
    assert {u: t[0] for u, t in totals(built).items()} == {"exact": "4", "near": "4", "far": "-1"}
    preview_apply(admin, built, [{"question_key": q0, "kind": "accept_answers", "values": ["5.5"]}])
    assert {u: t[0] for u, t in totals(built).items()} == {"exact": "4", "near": "4", "far": "4"}
    # Replacing the key resets earlier tolerance / accepted additions.
    preview_apply(admin, built, [{"question_key": q0, "kind": "replace_key", "answer_key": {"accepted": [{"type": "exact", "value": "6"}]}}])
    assert {u: t[0] for u, t in totals(built).items()} == {"exact": "-1", "near": "-1", "far": "-1"}


def test_award_full_marks_scope_is_explicit(admin, clk):
    built = individual(admin, clk, n=2)
    take(student("answered_wrong"), built, {0: "a"})  # -1
    take(student("blank"), built, {})  # 0
    take(student("right"), built, {0: "b"})  # +4
    q0 = str(built.questions[0].id)
    p = preview(admin, built, [{"question_key": q0, "kind": "award_full", "scope": "attempted"}])
    assert {r["student"]["username"]: r["new"]["total"]["exact"] for r in p.data["rows"]} == {"answered_wrong": "4", "blank": "0", "right": "4"}
    apply(admin, built, [{"question_key": q0, "kind": "award_full", "scope": "attempted"}], p.data["preview_token"])
    assert {u: t[0] for u, t in totals(built).items()} == {"answered_wrong": "4", "blank": "0", "right": "4"}
    row = QuestionResult.objects.get(attempt__user__username="answered_wrong", question_key=q0)
    assert row.classification == "correct" and "administrative review" in row.explanation and row.details["original_score"] == "-1"
    assert QuestionResult.objects.get(attempt__user__username="blank", question_key=q0).classification == "unanswered"
    preview_apply(admin, built, [{"question_key": q0, "kind": "award_full", "scope": "all"}])
    row = QuestionResult.objects.get(attempt__user__username="blank", question_key=q0)
    assert {u: t[0] for u, t in totals(built).items()} == {"answered_wrong": "4", "blank": "4", "right": "4"}
    assert row.classification == "unanswered" and row.score_exact == "4"  # marks awarded; still not "attempted"


def test_dropping_a_question_changes_scores_and_the_denominator(admin, clk):
    built = individual(admin, clk, n=3)
    take(student("a"), built, {0: "b", 1: "b", 2: "a"})  # 4+4-1 = 7 / 12
    take(student("b"), built, {0: "a", 1: "b"})  # -1+4+0 = 3 / 12
    q0 = str(built.questions[0].id)
    p = preview(admin, built, [{"question_key": q0, "kind": "drop"}])
    rows = {r["student"]["username"]: r for r in p.data["rows"]}
    assert (rows["a"]["new"]["total"]["exact"], rows["a"]["new"]["max"]["exact"], rows["a"]["max_changed"]) == ("3", "8", True)
    assert (rows["b"]["new"]["total"]["exact"], rows["b"]["new"]["max"]["exact"]) == ("4", "8")
    assert p.data["summary"]["max_changed"] == 2
    apply(admin, built, [{"question_key": q0, "kind": "drop"}], p.data["preview_token"])
    assert totals(built) == {"a": ("3", "8.0000"), "b": ("4", "8.0000")}
    a = Attempt.objects.get(user__username="a")
    assert a.grading_record.max_score_exact == "8"
    dropped = QuestionResult.objects.get(attempt=a, question_key=q0)
    assert dropped.status == "dropped" and dropped.max_score == 0 and dropped.classification == ""
    # Student analytics exclude it everywhere: counts, section marks and maximum.
    api(admin).post(f"/api/admin/exams/{built.exam.id}/close", {}, format="json")
    api(admin).post(f"/api/admin/exams/{built.exam.id}/release", {"scores": True}, format="json")
    d = api(a.user).get(f"/api/student/attempts/{a.pk}/result").data
    assert d["score"] == {"total": {"exact": "3", "display": "3"}, "max": {"exact": "8", "display": "8"}}
    assert d["counts"]["total"] == 2 and d["sections"][0]["max_marks"]["exact"] == "8"
    assert d["grade_revision"]["number"] == 2 and d["grade_revision"]["kind"] == "regrade"
    mine = api(a.user).get("/api/student/results").data["results"][0]
    assert mine["score"]["max"]["exact"] == "8" and mine["grade_revision"]["number"] == 2
    # Restoring the question brings the original maximum back.
    preview_apply(admin, built, [{"question_key": q0, "kind": "reset"}])
    assert totals(built) == {"a": ("7", "12.0000"), "b": ("3", "12.0000")}


def test_marking_policy_parameters_can_change(admin, clk):
    built = individual(admin, clk, n=2)
    take(student("a"), built, {0: "a", 1: "b"})  # -1 + 4
    q0 = str(built.questions[0].id)
    preview_apply(admin, built, [{"question_key": q0, "kind": "marking_params", "params": {"incorrect": "-2"}}])
    assert totals(built)["a"][0] == "2"
    r = preview(admin, built, [{"question_key": q0, "kind": "marking_params", "params": {"incorrect": "banana"}}])
    assert r.status_code == 400


def test_student_submitting_after_a_regrade_is_graded_with_the_adjustments(admin, clk):
    built = individual(admin, clk, n=2)
    take(student("early"), built, {0: "b"})
    q0 = str(built.questions[0].id)
    preview_apply(admin, built, [{"question_key": q0, "kind": "drop"}])
    c = take(student("late"), built, {0: "a", 1: "b"})
    late = attempt_of(c)
    assert late.total_score_exact == "4" and str(late.max_score) == "4.0000"
    assert late.grading_record.current_run.number == 2  # joined the current run
    assert services.grading_status(late) == "graded"
    assert QuestionResult.objects.get(attempt=late, question_key=q0).status == "dropped"


def test_stale_grade_is_reported_pending_and_healed(admin, clk):
    built = individual(admin, clk, n=2)
    c = take(student("a"), built, {0: "b"})
    preview_apply(admin, built, [{"question_key": str(built.questions[0].id), "kind": "drop"}])
    attempt = attempt_of(c)
    old = GradeRun.objects.get(exam=built.exam, number=1)
    AttemptGrading.objects.filter(attempt=attempt).update(current_run=old)  # as if graded just before the regrade committed
    assert services.grading_status(attempt) == "pending"
    issues = api(admin).get(f"/api/admin/exams/{built.exam.id}/grading-issues").data
    assert issues["counts"]["pending"] == 1 and issues["attempts"][0]["status"] == "stale"
    api(admin).get(f"/api/admin/exams/{built.exam.id}/results")  # reading heals
    assert services.grading_status(attempt) == "graded" and attempt_of(c).total_score_exact == "0"


def test_regrade_refuses_when_an_attempt_would_error(admin, clk, monkeypatch):
    built = individual(admin, clk, n=2)
    take(student("a"), built, {0: "b"})
    q0 = str(built.questions[0].id)
    adjustments = [{"question_key": q0, "kind": "accept_answers", "values": ["c"]}]
    p = preview(admin, built, adjustments)
    original = grading_api.grade

    def boom(*a, **k):
        raise RuntimeError("late defect")

    monkeypatch.setattr(grading_api, "grade", boom)
    q = preview(admin, built, adjustments)
    assert q.data["summary"]["errors"] == 1 and q.data["rows"][0]["status"] == "error"
    r = apply(admin, built, adjustments, q.data["preview_token"])
    assert r.status_code == 409 and code(r) == "regrade_would_error"
    monkeypatch.setattr(grading_api, "grade", original)
    assert GradeRun.objects.filter(exam=built.exam).count() == 1 and p.data["summary"]["errors"] == 0


def test_regrade_rejected_for_students_and_drafts(admin, alice, clk):
    built = three_students(admin, clk)
    r = api(alice).post(f"/api/admin/exams/{built.exam.id}/regrade/preview", {"adjustments": []}, format="json")
    assert r.status_code == 403
    assert api(alice).get(f"/api/admin/exams/{built.exam.id}/grading-issues").status_code == 403
    draft = make_exam(admin, mode="untimed", duration=None, publish=False)
    r = preview(admin, draft, [{"question_key": str(draft.questions[0].id), "kind": "drop"}])
    assert r.status_code == 409 and code(r) == "not_published"


# --- concurrency --------------------------------------------------------------------------------------------------


@pytest.mark.django_db(transaction=True)
def test_only_one_of_two_concurrent_regrades_is_applied(admin, clk):
    built = three_students(admin, clk)
    q0 = str(built.questions[0].id)
    adjustments = [{"question_key": q0, "kind": "replace_key", "answer_key": {"correct": ["a"]}}]
    token = preview(admin, built, adjustments).data["preview_token"]
    barrier = threading.Barrier(2)
    results = []

    def worker():
        try:
            barrier.wait()
            r = apply(admin, built, adjustments, token)
            results.append((r.status_code, r.data.get("error", {}).get("code")))
        finally:
            connection.close()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(s for s, _ in results) == [200, 409], results
    assert [c for s, c in results if s == 409][0] in ("regrade_in_progress", "preview_stale")
    assert GradeRun.objects.filter(exam=built.exam, kind="regrade").count() == 1
    assert GradeAdjustment.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_second_apply_while_the_lock_is_held_is_regrade_in_progress(admin, clk):
    from django.db import transaction

    built = three_students(admin, clk)
    q0 = str(built.questions[0].id)
    adjustments = [{"question_key": q0, "kind": "drop"}]
    token = preview(admin, built, adjustments).data["preview_token"]
    outcome = {}

    def other():
        try:
            r = apply(admin, built, adjustments, token)
            outcome["r"] = (r.status_code, r.data["error"]["code"])
        finally:
            connection.close()

    with transaction.atomic():
        assert services.try_exam_lock(built.exam.pk)  # a regrade is "running" in this transaction
        t = threading.Thread(target=other)
        t.start()
        t.join()
    assert outcome["r"] == (409, "regrade_in_progress")
    assert GradeRun.objects.filter(exam=built.exam).count() == 1
    # Retrying errors also respects the lock.
    with transaction.atomic():
        assert services.try_exam_lock(built.exam.pk)
        t = threading.Thread(target=lambda: outcome.update(retry=_retry_status(admin, built)))
        t.start()
        t.join()
    assert outcome["retry"] == (409, "regrade_in_progress")


def _retry_status(admin, built):
    try:
        r = api(admin).post(f"/api/admin/exams/{built.exam.id}/regrade-errors", {}, format="json")
        return (r.status_code, r.data["error"]["code"])
    finally:
        connection.close()


# --- best-of-N totals (real delivery module) --------------------------------------------------------------------------------


def best_of_exam(admin, clk, *, n=3, count=2):
    built = individual(admin, clk, n=n, publish=False)
    node = built.exam.nodes.get(parent__isnull=True)
    node.settings = {"response_limit": {"count": count, "mode": "best_of"}}
    node.save()
    exam_services.publish(built.exam.id, admin)
    built.exam.refresh_from_db()
    return built


def test_best_of_counts_only_the_best_n_scores(admin, clk):
    built = best_of_exam(admin, clk)
    keys = [str(q.id) for q in built.questions]
    take(student("p"), built, {0: "b", 1: "a", 2: "a"})  # 4, -1, -1 -> best 2 = 4 + (-1) (tie: earlier position q1 counts) = 3
    take(student("q"), built, {0: "b", 1: "a"})  # 4, -1, 0 -> 4 + 0 = 4
    take(student("r"), built, {0: "b", 1: "b", 2: "b"})  # 12 -> 8
    assert totals(built) == {"p": ("3", "8.0000"), "q": ("4", "8.0000"), "r": ("8", "8.0000")}
    p = Attempt.objects.get(user__username="p")
    counted = {r.question_key: r.counted for r in QuestionResult.objects.filter(attempt=p)}
    assert counted == {keys[0]: True, keys[1]: True, keys[2]: False}
    excluded = QuestionResult.objects.get(attempt=p, question_key=keys[2])
    assert excluded.status == "graded" and excluded.details["best_of_excluded"] is True and excluded.score_exact == "-1"
    q = Attempt.objects.get(user__username="q")
    assert {r.question_key: r.counted for r in QuestionResult.objects.filter(attempt=q)}[keys[1]] is False
    # Dropping a question inside a best-of group: 2 left, both count.
    preview_apply(admin, built, [{"question_key": keys[0], "kind": "drop"}])
    t = {u: v[0] for u, v in totals(built).items()}
    assert t == {"p": "-2", "q": "-1", "r": "8"}


def test_limit_mode_caps_the_maximum_like_the_catalogue(admin, clk):
    """"Answer at most N" (mode limit) must not inflate the denominator with questions nobody may answer."""
    built = individual(admin, clk, n=3, publish=False)
    node = built.exam.nodes.get(parent__isnull=True)
    node.settings = {"response_limit": {"count": 2, "mode": "limit"}}
    node.save()
    exam_services.publish(built.exam.id, admin)
    take(student("p"), built, {0: "b", 1: "b"})
    attempt = Attempt.objects.get(user__username="p")
    from apps.attempts.delivery import attempt_max_score

    assert totals(built) == {"p": ("8", "8.0000")}
    assert attempt_max_score(attempt) == 8


def test_best_of_in_student_result_aggregates(admin, clk):
    built = best_of_exam(admin, clk)
    c = take(student("p"), built, {0: "b", 1: "a", 2: "a"})
    api(admin).post(f"/api/admin/exams/{built.exam.id}/close", {}, format="json")
    api(admin).post(f"/api/admin/exams/{built.exam.id}/release", {"scores": True}, format="json")
    d = api(attempt_of(c).user).get(f"/api/student/attempts/{c.attempt_id}/result").data
    assert d["score"] == {"total": {"exact": "3", "display": "3"}, "max": {"exact": "8", "display": "8"}}
    assert d["sections"][0]["marks"]["exact"] == "3" and d["sections"][0]["max_marks"]["exact"] == "8"
    assert d["negative_marks_lost"]["exact"] == "1"  # only the counted -1


def test_stub_delivery_fallback_and_best_of(admin, clk, monkeypatch):
    """compute.py works with a delivery module that lacks the functions, and with a stub providing them."""
    from apps.results import compute

    built = individual(admin, clk, n=3)
    c = take(student("a"), built, {0: "b", 1: "a", 2: "b"})
    attempt = attempt_of(c)
    monkeypatch.setattr(compute, "_delivery", lambda: None)
    plain = compute.compute_grade(attempt)
    assert (plain.total_exact, plain.max_exact) == ("7", "12")

    class Stub:
        @staticmethod
        def delivered_keys(a):
            return [str(built.questions[1].id), str(built.questions[2].id)]  # q0 not delivered

        @staticmethod
        def scoring_groups(a):
            keys = Stub.delivered_keys(a)
            return [{"keys": keys, "best_of": 1, "node_id": "n"}]

    monkeypatch.setattr(compute, "_delivery", lambda: Stub)
    stubbed = compute.compute_grade(attempt)
    assert [r.key for r in stubbed.rows] == Stub.delivered_keys(attempt)  # undelivered question is not graded or counted
    assert (stubbed.total_exact, stubbed.max_exact) == ("4", "4")  # best 1 of (-1, +4)


# --- ranking policies --------------------------------------------------------------------------------------------------------------


def retake_exam(admin, clk, policy):
    return individual(admin, clk, n=3, policies={"attempts": {"max_attempts": 3, "ranking": policy}})


def run_retakes(admin, clk, policy):
    built = retake_exam(admin, clk, policy)
    alice, bob = student("alice2"), student("bob2")
    take(alice, built, {0: "b", 1: "b", 2: "b"})  # 12
    take(alice, built, {0: "b"})  # 4
    take(bob, built, {0: "b"})  # 4
    take(bob, built, {0: "b", 1: "b"})  # 8
    take(bob, built, {0: "a"})  # -1
    return built


@pytest.mark.parametrize(
    "policy, expected",
    [
        ("first", {"alice2": "12", "bob2": "4"}),
        ("latest", {"alice2": "4", "bob2": "-1"}),
        ("highest", {"alice2": "12", "bob2": "8"}),
    ],
)
def test_ranking_policy_chooses_one_attempt_per_student(admin, clk, policy, expected):
    built = run_retakes(admin, clk, policy)
    assert ranking.ranking_policy(built.exam) == policy
    chosen = {a.user.username: a.total_score_exact for a in ranking.ranked_attempts(built.exam)}
    assert chosen == expected
    res = api(admin).get(f"/api/admin/exams/{built.exam.id}/results").data
    assert res["summary"]["ranking_policy"] == policy and res["summary"]["n"] == 2 and res["summary"]["attempts_total"] == 5
    assert len(res["rows"]) == 5  # the history of every attempt stays visible
    ranked_rows = [r for r in res["rows"] if r["counts_for_ranking"]]
    assert {r["student"]["username"]: r["score"]["exact"] for r in ranked_rows} == expected
    assert sorted(r["rank"] for r in ranked_rows) == [1, 2]
    assert all(r["rank"] is None for r in res["rows"] if not r["counts_for_ranking"])
    assert res["rows"][0]["counts_for_ranking"] is True  # ranked rows first
    # The non-counted attempt shows no rank to the student, the counted one does.
    api(admin).post(f"/api/admin/exams/{built.exam.id}/close", {}, format="json")
    api(admin).post(f"/api/admin/exams/{built.exam.id}/release", {"scores": True}, format="json")
    by_user = {}
    for a in Attempt.objects.filter(exam=built.exam, user__username="alice2").order_by("number"):
        d = api(a.user).get(f"/api/student/attempts/{a.pk}/result").data
        by_user[a.number] = (d["rank"]["rank"], d["rank"]["counts_for_ranking"])
    counted = [n for n, (_, flag) in by_user.items() if flag]
    assert len(counted) == 1 and by_user[counted[0]][0] in (1, 2)
    assert all(r is None for n, (r, flag) in by_user.items() if not flag)
    mine = api(User.objects.get(username="alice2")).get("/api/student/results").data["results"]
    assert len(mine) == 2 and sorted(m["attempt_number"] for m in mine) == [1, 2]  # both attempts remain listed


def test_ranking_ties_share_a_rank_and_highest_prefers_the_earlier_attempt(admin, clk):
    built = retake_exam(admin, clk, "highest")
    a, b = student("t1"), student("t2")
    take(a, built, {0: "b", 1: "b"})  # 8
    take(a, built, {0: "b", 1: "b"})  # 8 again (tie within the student: the earlier attempt counts)
    take(b, built, {0: "b", 1: "b"})  # 8 (ties with t1)
    chosen = ranking.ranked_attempts(built.exam)
    assert {x.user.username: x.number for x in chosen} == {"t1": 1, "t2": 1}
    res = api(admin).get(f"/api/admin/exams/{built.exam.id}/results").data
    assert sorted(r["rank"] for r in res["rows"] if r["rank"]) == [1, 1]


def test_rank_changes_after_regrade_with_retakes(admin, clk):
    built = retake_exam(admin, clk, "highest")
    a, b = student("u1"), student("u2")
    take(a, built, {0: "b"})  # 4
    take(a, built, {0: "a", 1: "b", 2: "b"})  # 7
    take(b, built, {0: "b", 1: "b"})  # 8
    q0 = str(built.questions[0].id)
    p = preview(admin, built, [{"question_key": q0, "kind": "drop"}])
    # u1: max(0, 8) = 8 ; u2 = 4  -> u1 now first.
    ranks = {(r["student"]["username"], r["attempt_number"]): (r["old"]["rank"], r["new"]["rank"]) for r in p.data["rows"]}
    assert ranks[("u1", 2)] == (2, 1) and ranks[("u2", 1)] == (1, 2) and ranks[("u1", 1)] == (None, None)
