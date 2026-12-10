"""V2 results: release policy (granular flags, modes, withholding) and appeals."""

from datetime import timedelta
from io import StringIO

import pytest
from django.core.management import call_command

from apps.accounts.models import User
from apps.attempts.models import Attempt
from apps.attempts.tests.fixtures import Console, api, make_exam
from apps.common.models import AuditLog
from apps.exams.models import Exam
from apps.grading import api as grading_api
from apps.results import appeals as appeals_module
from apps.results import release as release_module
from apps.results.models import QuestionAppeal, ReleasePolicy

pytestmark = pytest.mark.django_db


def code(r):
    return r.data["error"]["code"]


def individual(admin, clk, **kw):
    kw.setdefault("latest_start", clk.now() + timedelta(hours=2))
    return make_exam(admin, mode="individual", **kw)


def student(name):
    return User.objects.create_user(username=name, password="pw", role="student", display_name=name)


def take(user, built, answers):
    c = Console(user, built)
    r = c.start()
    assert r.status_code == 200, r.data
    keys = [str(q.id) for q in built.questions]
    for index, option in answers.items():
        if option is not None:
            assert c.answer(keys[index], {"selected": option}).status_code == 200
    assert c.submit().status_code == 200
    return c


def post_release(admin, built, **body):
    return api(admin).post(f"/api/admin/exams/{built.exam.id}/release", body, format="json")


def close(admin, built):
    assert api(admin).post(f"/api/admin/exams/{built.exam.id}/close", {}, format="json").status_code == 200


def result(user, c):
    return api(user).get(f"/api/student/attempts/{c.attempt_id}/result")


def review(user, c):
    return api(user).get(f"/api/student/attempts/{c.attempt_id}/review")


@pytest.fixture
def cohort(admin, clk):
    """alice b a - (= 3), bob b b b (= 12); exam still open."""
    built = individual(admin, clk, n=3)
    alice, bob = student("alice"), student("bob")
    ca = take(alice, built, {0: "b", 1: "a"})
    cb = take(bob, built, {0: "b", 1: "b", 2: "b"})
    return built, alice, ca, bob, cb


# --- granular flags ---------------------------------------------------------------------------------------------


def test_score_flags_are_enforced_independently(admin, cohort):
    built, alice, ca, bob, cb = cohort
    r = post_release(admin, built, flags={"scores": True})
    assert r.status_code == 200 and r.data["policy"]["effective"]["scores"] is True and r.data["policy"]["effective"]["ranks"] is False
    d = result(alice, ca).data
    assert d["score"]["total"]["exact"] == "3" and d["score"]["max"]["exact"] == "12"
    assert not ({"counts", "sections", "topics", "accuracy", "time_allocation", "rank", "cohort"} & set(d))  # totals only
    assert d["visible"]["breakdown"] is False and d["grade_revision"]["number"] == 1

    post_release(admin, built, flags={"breakdown": True})
    d = result(alice, ca).data
    assert d["counts"]["correct"] == 1 and d["sections"] and "rank" not in d and "cohort" not in d

    post_release(admin, built, flags={"ranks": True})
    d = result(alice, ca).data
    assert (d["rank"]["rank"], d["rank"]["of"], d["rank"]["percentile"]) == (2, 2, "50") and "cohort" not in d

    post_release(admin, built, flags={"cohort": True})
    d = result(alice, ca).data
    assert d["cohort"]["n"] == 2 and d["cohort"]["highest"]["exact"] == "12" and d["cohort"]["percentile"] == "50"

    post_release(admin, built, flags={"ranks": False})  # cohort statistics without rank / percentile
    d = result(alice, ca).data
    assert "rank" not in d and d["cohort"]["n"] == 2 and "percentile" not in d["cohort"]


def test_review_fields_follow_the_response_answer_and_solution_flags(admin, cohort):
    built, alice, ca, bob, cb = cohort
    close(admin, built)
    assert code(review(alice, ca)) == "solutions_not_released"
    key0 = str(built.questions[0].id)

    post_release(admin, built, flags={"responses": True})
    q = {x["key"]: x for x in review(alice, ca).data["questions"]}[key0]
    assert q["response"]["payload"] == {"selected": "b"} and q["score"]["exact"] == "4" and q["classification"] == "correct"
    assert not ({"answer_key", "explanation", "correct_option_labels", "solution_md"} & set(q))
    post_release(admin, built, flags={"responses": False, "answers": True})
    q = {x["key"]: x for x in review(alice, ca).data["questions"]}[key0]
    assert q["answer_key"] == {"correct": ["b"]} and q["explanation"] and q["correct_option_labels"]
    assert not ({"response", "score", "classification", "solution_md"} & set(q))
    post_release(admin, built, flags={"answers": False, "solutions": True})
    q = {x["key"]: x for x in review(alice, ca).data["questions"]}[key0]
    assert "SOLUTION-SECRET" in q["solution_md"] and not ({"response", "score", "answer_key", "explanation"} & set(q))
    post_release(admin, built, flags={"solutions": False})
    assert code(review(alice, ca)) == "solutions_not_released"


def test_visible_flags_helper(admin, cohort):
    built, alice, ca, bob, cb = cohort
    exam = Exam.objects.get(pk=built.exam.pk)
    assert not any(release_module.visible_flags(exam, alice).values())
    assert all(release_module.visible_flags(exam, admin).values())
    post_release(admin, built, flags={"scores": True, "cohort": True})
    flags = release_module.visible_flags(exam, alice)
    assert flags["scores"] and flags["cohort"] and not flags["answers"] and not flags["ranks"]


def test_legacy_switches_map_to_flags_and_stay_in_sync(admin, cohort):
    built, alice, ca, bob, cb = cohort
    r = post_release(admin, built, scores=True)
    assert r.data["scores_released"] is True and r.data["policy"]["effective"] == {
        "scores": True, "breakdown": True, "responses": False, "answers": False, "solutions": False, "ranks": True, "cohort": True,
    }
    exam = Exam.objects.get(pk=built.exam.pk)
    assert exam.scores_released_at is not None and exam.solutions_released_at is None
    close(admin, built)
    post_release(admin, built, solutions=True)
    exam.refresh_from_db()
    assert exam.solutions_released_at is not None
    assert review(alice, ca).status_code == 200
    post_release(admin, built, scores=False, solutions=False)
    exam.refresh_from_db()
    assert exam.scores_released_at is None and exam.solutions_released_at is None
    assert not any(api(admin).get(f"/api/admin/exams/{built.exam.id}/release").data["policy"]["effective"].values())


def test_unknown_flags_and_modes_are_rejected(admin, cohort):
    built, *_ = cohort
    assert post_release(admin, built, flags={"nonsense": True}).status_code in (400, 409)
    assert post_release(admin, built, mode="whenever").status_code == 400
    assert post_release(admin, built, mode="scheduled", flags={"scores": True}).status_code == 400  # needs release_at


# --- withholding while somebody could still attempt -----------------------------------------------------------------------


def test_answer_flags_wait_until_nobody_can_attempt(admin, cohort, clk):
    built, alice, ca, bob, cb = cohort
    for flag in ("responses", "answers", "solutions"):
        r = post_release(admin, built, flags={flag: True})
        assert r.status_code == 409 and code(r) == "exam_still_running", flag
    assert not ReleasePolicy.objects.filter(exam=built.exam, answers=True).exists()  # refused changes are not stored
    assert post_release(admin, built, flags={"scores": True, "breakdown": True, "ranks": True, "cohort": True}).status_code == 200


def test_release_refused_while_retakes_remain(admin, clk):
    built = individual(admin, clk, n=2, policies={"attempts": {"max_attempts": 3, "ranking": "highest"}})
    alice = student("alice")
    take(alice, built, {0: "b"})
    r = post_release(admin, built, flags={"answers": True})
    assert r.status_code == 409 and code(r) == "exam_still_running" and "Retakes are allowed" in r.data["error"]["message"]
    second = Console(alice, built)
    assert second.start().status_code == 200  # a retake really is possible
    clk.advance(4 * 3600)  # past the last possible deadline: the in-progress retake is finalised lazily
    r = post_release(admin, built, flags={"answers": True})
    assert r.status_code == 200 and r.data["policy"]["effective"]["answers"] is True
    assert Attempt.objects.get(pk=second.attempt_id).status == "submitted"


def test_open_start_window_blocks_even_with_no_attempt_running(admin, clk):
    built = individual(admin, clk, n=2)  # nobody has started yet, anybody still could
    assert code(post_release(admin, built, solutions=True)) == "exam_still_running"
    clk.advance(4 * 3600)
    assert post_release(admin, built, solutions=True).status_code == 200


# --- modes -------------------------------------------------------------------------------------------------------------------------


def test_scheduled_release_is_applied_lazily_on_read(admin, cohort, clk):
    built, alice, ca, bob, cb = cohort
    at = clk.now() + timedelta(hours=1)
    r = post_release(admin, built, mode="scheduled", release_at=at.isoformat(), flags={"scores": True, "ranks": True})
    assert r.status_code == 200 and r.data["policy"]["pending"] == ["scores", "ranks"] and r.data["scores_released"] is False
    assert code(result(alice, ca)) == "results_not_released"
    clk.advance(3601)
    d = result(alice, ca)  # first read after the time evaluates the policy
    assert d.status_code == 200 and d.data["rank"]["rank"] == 2
    exam = Exam.objects.get(pk=built.exam.pk)
    assert exam.scores_released_at is not None and abs((exam.scores_released_at - at).total_seconds()) < 1
    assert AuditLog.objects.filter(action="exam.release.applied").count() == 1
    state = api(admin).get(f"/api/admin/exams/{built.exam.id}/release").data
    assert state["policy"]["pending"] == [] and set(state["policy"]["released_at"]) == {"scores", "ranks"}


def test_scheduled_answer_flags_still_wait_for_the_exam_to_end(admin, clk):
    built = individual(admin, clk, n=2)
    alice = student("alice")
    c = take(alice, built, {0: "b"})
    at = clk.now() + timedelta(minutes=10)
    post_release(admin, built, mode="scheduled", release_at=at.isoformat(), flags={"scores": True, "answers": True})
    clk.advance(11 * 60)  # scheduled time reached, but the start window (2 h) is still open
    assert result(alice, c).status_code == 200  # scores go out on schedule
    assert code(review(alice, c)) == "solutions_not_released"  # answers are held back
    clk.advance(4 * 3600)
    assert review(alice, c).status_code == 200  # ... and follow as soon as nobody can attempt


def test_after_close_mode_and_the_management_command_are_idempotent(admin, cohort):
    built, alice, ca, bob, cb = cohort
    r = post_release(admin, built, mode="after_close", flags={"scores": True, "responses": True, "answers": True, "solutions": True})
    assert r.status_code == 200 and not any(r.data["policy"]["effective"].values())
    out = StringIO()
    call_command("apply_scheduled_releases", stdout=out)
    assert "released flags on 0" in out.getvalue() and code(result(alice, ca)) == "results_not_released"
    close(admin, built)  # nobody can attempt any more
    out = StringIO()
    call_command("apply_scheduled_releases", stdout=out)
    assert "released flags on 1" in out.getvalue()
    assert ReleasePolicy.objects.get(exam=built.exam).released.keys() >= {"scores", "responses", "answers", "solutions"}
    out = StringIO()
    call_command("apply_scheduled_releases", stdout=out)
    assert "examined 0" in out.getvalue()  # nothing pending: idempotent
    assert result(alice, ca).status_code == 200 and review(alice, ca).status_code == 200
    assert AuditLog.objects.filter(action="exam.release.applied").count() == 1


def test_scheduled_release_waits_for_grading_problems(admin, alice, clk, monkeypatch):
    built = individual(admin, clk, n=2)
    original = grading_api.grade

    def boom(*a, **k):
        raise RuntimeError("defect")

    monkeypatch.setattr(grading_api, "grade", boom)
    c = take(alice, built, {0: "b"})
    at = clk.now() + timedelta(minutes=5)
    post_release(admin, built, mode="scheduled", release_at=at.isoformat(), flags={"scores": True})
    clk.advance(600)
    assert code(result(alice, c)) == "results_not_released"
    state = api(admin).get(f"/api/admin/exams/{built.exam.id}/release").data
    assert state["policy"]["blocked"]["grading"]["error"] == 1
    monkeypatch.setattr(grading_api, "grade", original)
    assert api(admin).post(f"/api/admin/exams/{built.exam.id}/regrade-errors", {}, format="json").data["fixed"] == 1
    assert result(alice, c).status_code == 200


def test_released_flags_are_not_taken_back_by_later_changes(admin, cohort, clk):
    built, alice, ca, bob, cb = cohort
    close(admin, built)
    post_release(admin, built, flags={"scores": True, "answers": True})
    Console(student("late"), built)  # constructing a console changes nothing; the exam is closed anyway
    assert result(alice, ca).status_code == 200 and review(alice, ca).status_code == 200
    ReleasePolicy.objects.filter(exam=built.exam).update(mode="scheduled", release_at=clk.now() + timedelta(days=1))
    assert result(alice, ca).status_code == 200  # materialised releases survive a policy edit


# --- appeals --------------------------------------------------------------------------------------------------------------------------------


def appeal_url(c):
    return f"/api/student/attempts/{c.attempt_id}/appeals"


def file_appeal(user, c, key, category="wrong_key", message="The key looks wrong to me."):
    return api(user).post(appeal_url(c), {"question_key": key, "category": category, "message": message}, format="json")


def test_appeals_only_after_scores_are_released_and_only_for_own_attempts(admin, cohort):
    built, alice, ca, bob, cb = cohort
    key = str(built.questions[0].id)
    r = file_appeal(alice, ca, key)
    assert r.status_code == 403 and code(r) == "results_not_released"
    post_release(admin, built, scores=True)
    assert file_appeal(alice, ca, key).status_code == 201
    assert api(bob).get(appeal_url(ca)).status_code == 404 and file_appeal(bob, ca, key).status_code == 404
    assert api(admin).get(appeal_url(ca)).status_code == 403  # admins use their own endpoints
    assert api(None).get(appeal_url(ca)).status_code in (401, 403)
    # An attempt still in progress cannot be appealed.
    running = Console(student("walker"), built)
    running.start()
    post_release(admin, built, scores=True)
    assert code(file_appeal(User.objects.get(username="walker"), running, key)) in ("results_not_released", "not_submitted")


def test_appeal_validation_and_uniqueness(admin, cohort):
    built, alice, ca, bob, cb = cohort
    post_release(admin, built, scores=True)
    key = str(built.questions[0].id)
    assert file_appeal(alice, ca, key, category="nope").status_code == 400
    assert file_appeal(alice, ca, key, message="   ").status_code == 400
    assert file_appeal(alice, ca, key, message="x" * 2001).status_code == 400
    assert file_appeal(alice, ca, "unknown-key").status_code == 404
    first = file_appeal(alice, ca, key, category="ambiguous")
    assert first.status_code == 201 and first.data["status"] == "open" and first.data["category"] == "ambiguous"
    dup = file_appeal(alice, ca, key)
    assert dup.status_code == 409 and code(dup) == "appeal_exists"
    other = file_appeal(alice, ca, str(built.questions[1].id))
    assert other.status_code == 201  # a different question is fine
    mine = api(alice).get(appeal_url(ca)).data["appeals"]
    assert len(mine) == 2 and {a["status"] for a in mine} == {"open"}
    assert api(bob).get(appeal_url(cb)).data["appeals"] == []


def test_appeals_are_rate_limited(admin, cohort, monkeypatch):
    built, alice, ca, bob, cb = cohort
    post_release(admin, built, scores=True)
    monkeypatch.setattr(appeals_module, "RATE_PER_HOUR", 2)
    keys = [str(q.id) for q in built.questions]
    assert file_appeal(alice, ca, keys[0]).status_code == 201
    assert file_appeal(alice, ca, keys[1]).status_code == 201
    r = file_appeal(alice, ca, keys[2])
    assert r.status_code == 429 and code(r) == "rate_limited"
    assert file_appeal(bob, cb, keys[0]).status_code == 201  # per student


def test_admin_appeal_workflow_and_regrade_link(admin, cohort):
    built, alice, ca, bob, cb = cohort
    post_release(admin, built, scores=True)
    key = str(built.questions[0].id)
    appeal_id = file_appeal(alice, ca, key).data["id"]
    listing = api(admin).get(f"/api/admin/exams/{built.exam.id}/appeals").data
    assert listing["counts"]["open"] == 1 and listing["appeals"][0]["student"]["username"] == "alice"
    assert listing["appeals"][0]["question_title"].startswith("Q")
    assert api(admin).get(f"/api/admin/exams/{built.exam.id}/appeals?status=accepted").data["appeals"] == []
    assert api(admin).get(f"/api/admin/exams/{built.exam.id}/appeals?status=bogus").status_code == 400
    assert api(alice).get(f"/api/admin/exams/{built.exam.id}/appeals").status_code == 403
    assert api(alice).patch(f"/api/admin/appeals/{appeal_id}", {"status": "accepted"}, format="json").status_code == 403

    url = f"/api/admin/appeals/{appeal_id}"
    assert api(admin).patch(url, {"status": "under_review"}, format="json").data["status"] == "under_review"
    # Still active: a second report for the same question is refused.
    assert code(file_appeal(alice, ca, key)) == "appeal_exists"
    # Run a regrade that fixes the key, then link it.
    adjustments = [{"question_key": key, "kind": "accept_answers", "values": ["a"]}]
    base = f"/api/admin/exams/{built.exam.id}"
    token = api(admin).post(f"{base}/regrade/preview", {"adjustments": adjustments}, format="json").data["preview_token"]
    run = api(admin).post(f"{base}/regrade/apply", {"adjustments": adjustments, "reason": "appeal", "preview_token": token}, format="json").data["run"]
    done = api(admin).patch(url, {"status": "accepted", "admin_response": "You were right.", "regrade_run_id": run["id"]}, format="json")
    assert done.status_code == 200 and done.data["status"] == "accepted" and done.data["regrade_run"] == 2
    assert done.data["resolved_at"] and done.data["admin_response"] == "You were right." and done.data["resolved_by"] == "Ada Admin"
    student_view = api(alice).get(appeal_url(ca)).data["appeals"][0]
    assert student_view["status"] == "accepted" and student_view["admin_response"] == "You were right." and student_view["regrade_run"] == 2
    assert api(admin).patch(url, {"status": "resolved"}, format="json").data["status"] == "resolved"
    r = api(admin).patch(url, {"status": "open"}, format="json")
    assert r.status_code == 409 and code(r) == "invalid_transition"
    # Resolved appeals no longer block a new report on the same question.
    assert file_appeal(alice, ca, key, message="Another problem with the same question.").status_code == 201
    assert AuditLog.objects.filter(action__in=["appeal.created", "appeal.updated"]).count() == 5


def test_rejecting_needs_an_explanation_and_foreign_runs_are_refused(admin, cohort):
    built, alice, ca, bob, cb = cohort
    post_release(admin, built, scores=True)
    appeal_id = file_appeal(alice, ca, str(built.questions[0].id)).data["id"]
    url = f"/api/admin/appeals/{appeal_id}"
    assert api(admin).patch(url, {"status": "rejected"}, format="json").status_code == 400
    assert QuestionAppeal.objects.get(pk=appeal_id).status == "open"  # nothing half-applied
    other = make_exam(admin, mode="untimed", duration=None)
    take(student("o"), other, {0: "b"})
    from apps.results.models import GradeRun

    foreign = GradeRun.objects.get(exam=other.exam)
    r = api(admin).patch(url, {"status": "under_review", "regrade_run_id": str(foreign.pk)}, format="json")
    assert r.status_code == 400
    ok = api(admin).patch(url, {"status": "rejected", "admin_response": "The key is correct."}, format="json")
    assert ok.status_code == 200 and ok.data["status"] == "rejected"
    assert api(admin).patch("/api/admin/appeals/00000000-0000-0000-0000-000000000000", {"status": "resolved"}, format="json").status_code == 404
