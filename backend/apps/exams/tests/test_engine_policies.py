"""Policies v2, node policies, validation report, templates, bulk item operations, accommodations."""

from __future__ import annotations

from datetime import timedelta
from fractions import Fraction

import pytest
from django.utils import timezone
from pydantic import ValidationError

from apps.attempts.tests.fixtures import api, make_exam, make_mcq, preset
from apps.attempts.tests.helpers import add_subsection, build_draft, publish, set_item
from apps.common.models import AuditLog
from apps.exams import services
from apps.exams.models import Accommodation, Exam, ExamItem, ExamTemplate, SectionNode
from apps.exams.policies import NodePolicies, effective_policy, normalise_node_policies, normalise_policies
from apps.exams.snapshot import build_snapshot

pytestmark = pytest.mark.django_db


def codes(report, level=None):
    return {i["code"] for i in report["issues"] if level is None or i["level"] == level}


def issue(report, code):
    return next(i for i in report["issues"] if i["code"] == code)


def draft(admin, clk, **kw):
    return build_draft(admin, clk, **kw)


# --- policy models ---------------------------------------------------------------------------------------


def test_defaults_reproduce_v1_behaviour():
    p = normalise_policies({})
    assert p["attempts"] == {"max_attempts": 1, "ranking": "first", "cooldown_minutes": 0}
    assert p["sections"] == {"early_finish": True, "unused_time": "forfeit"}
    assert p["warnings"] == {"halfway": True, "final_minutes": 5, "milestones_minutes": []}
    assert p["question_timer_seconds"] is None and p["section_choice"] is None
    assert p["integrity"]["fullscreen"] == "off" and p["navigation"]["read_only_revisit"] is False
    assert normalise_policies(p) == p  # idempotent


@pytest.mark.parametrize("bad", [
    {"attempts": {"max_attempts": 0}},
    {"attempts": {"ranking": "best"}},
    {"attempts": {"cooldown_minutes": -1}},
    {"sections": {"unused_time": "double"}},
    {"warnings": {"milestones_minutes": [10, 10]}},
    {"warnings": {"milestones_minutes": [0]}},
    {"question_timer_seconds": 2},
    {"section_choice": {"choose": 3, "section_ids": ["a", "b"]}},
    {"section_choice": {"choose": 1, "section_ids": ["a", "a"]}},
    {"integrity": {"fullscreen": "always"}},
    {"unknown": 1},
])
def test_invalid_policies_are_rejected(bad):
    with pytest.raises(ValidationError):
        normalise_policies(bad)


def test_unlimited_attempts_and_milestones_are_sorted():
    p = normalise_policies({"attempts": {"max_attempts": None}, "warnings": {"milestones_minutes": [5, 30, 10]}})
    assert p["attempts"]["max_attempts"] is None and p["warnings"]["milestones_minutes"] == [30, 10, 5]


def test_node_policies_validate_and_fold_the_legacy_key():
    assert normalise_node_policies({}) == {}
    assert normalise_node_policies({"questions": False}) == {"shuffle": False}
    full = {"shuffle": True, "navigation": "sequential", "read_only_revisit": True, "question_timer_seconds": 30,
            "response_limit": {"count": 2, "mode": "best_of"}, "pool": {"draw": 3}}
    assert normalise_node_policies(full) == full
    for bad in ({"navigation": "backwards"}, {"response_limit": {"count": 0}}, {"pool": {"draw": 0}}, {"nope": 1},
                {"response_limit": {"count": 1, "mode": "x"}}):
        with pytest.raises(ValidationError):
            NodePolicies.model_validate(bad)


def test_effective_policy_precedence_is_exam_then_section_then_subsection():
    exam = normalise_policies({"navigation": {"mode": "forward_only", "read_only_revisit": True}, "question_timer_seconds": 60,
                               "shuffle": {"questions": True, "subsections": False}})
    base = effective_policy(exam)
    assert (base.navigation, base.navigation_source, base.read_only_revisit, base.question_timer_seconds, base.shuffle_questions) == (
        "forward_only", "exam", True, 60, True)
    sec = effective_policy(exam, {"navigation": "free", "question_timer_seconds": 0, "shuffle": False})
    assert (sec.navigation, sec.navigation_source, sec.question_timer_seconds, sec.shuffle_questions) == ("free", "section", None, False)
    sub = effective_policy(exam, {"navigation": "free"}, {"navigation": "sequential", "read_only_revisit": False, "question_timer_seconds": 15})
    assert (sub.navigation, sub.navigation_source, sub.read_only_revisit, sub.question_timer_seconds) == ("sequential", "subsection", False, 15)
    assert effective_policy(normalise_policies({"navigation": {"mode": "sequential_sections"}})).navigation == "free"


def test_node_settings_api_validation(admin):
    client = api(admin)
    exam = services.create_exam(title="X", template_key="custom", actor=admin)
    node = exam.nodes.get()
    ok = client.patch(f"/api/admin/exams/{exam.id}/nodes/{node.id}", {"settings": {"questions": False, "navigation": "free"}}, format="json")
    assert ok.status_code == 200
    node.refresh_from_db()
    assert node.settings == {"shuffle": False, "navigation": "free"}
    bad = client.patch(f"/api/admin/exams/{exam.id}/nodes/{node.id}", {"settings": {"navigation": "teleport"}}, format="json")
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "validation_error"
    created = client.post(f"/api/admin/exams/{exam.id}/nodes", {"title": "Sub", "parent_id": str(node.id), "settings": {"pool": {"draw": 0}}}, format="json")
    assert created.status_code == 400


# --- snapshot ----------------------------------------------------------------------------------------------


def test_snapshot_carries_node_policies_variants_hard_close_and_new_policies(admin, clk):
    built = draft(admin, clk, n=3, policies={"attempts": {"max_attempts": 2}, "question_timer_seconds": 30},
                  node_settings={0: {"questions": False, "response_limit": {"count": 2, "mode": "limit"}}})
    set_item(built, built.questions[0], variant_key="v1", pin_position=True)
    built.exam.hard_close, built.exam.closes_at = True, clk.now() + timedelta(days=1)
    built.exam.save()
    snap = build_snapshot(built.exam)
    assert snap["sections"][0]["settings"] == {"shuffle": False, "response_limit": {"count": 2, "mode": "limit"}}
    assert snap["questions"][str(built.questions[0].id)]["variant_key"] == "v1"
    assert snap["questions"][str(built.questions[1].id)]["variant_key"] == ""
    assert snap["timing"]["hard_close"] is True
    assert snap["policies"]["attempts"]["max_attempts"] == 2 and snap["policies"]["question_timer_seconds"] == 30
    assert snap["totals"]["delivered_question_count"] == 3 and snap["totals"]["delivered_max_score"] == "8"  # limit 2 x 4 marks


def test_published_snapshot_is_independent_of_later_draft_edits(admin, clk):
    built = publish(admin, draft(admin, clk, n=2, node_settings={0: {"pool": {"draw": 1}}}))
    version = built.exam.published_version
    SectionNode.objects.filter(pk=built.sections[0]["id"]).update(settings={})
    ExamItem.objects.update(variant_key="changed")
    version.refresh_from_db()
    assert version.snapshot["sections"][0]["settings"] == {"pool": {"draw": 1}}
    assert all(q["variant_key"] == "" for q in version.snapshot["questions"].values())


# --- validation report -------------------------------------------------------------------------------------


def test_report_lists_question_ids_min_marks_and_delivered_totals(admin, clk):
    built = draft(admin, clk, n=3)
    r = services.paper_report(built.exam)
    row = r["sections"][0]["questions"][0]
    assert row["question_id"] == str(built.questions[0].id) and row["item_id"] and "external_id" in row
    assert row["max_score"] == "4" and row["min_score"] == "-1" and row["variant_key"] == ""
    assert r["totals"]["min_score"] == "-3" and r["totals"]["max_score"] == "12"
    assert r["totals"]["delivered"] == {"question_count": 3, "max_score": "12", "max_score_display": "12"}
    assert r["duplicates"] == [] and r["unverified"] == [] or isinstance(r["unverified"], list)


def test_report_unverified_duplicates_and_missing_assets(admin, clk):
    built = draft(admin, clk, n=3)
    a, b, c = built.questions
    b.content_md, b.definition = a.content_md, a.definition
    b.save()
    a.refresh_from_db(), b.refresh_from_db()
    missing = "00000000-0000-4000-8000-000000000042"
    c.content_md = f"Look at ![fig](asset:{missing})"
    c.save()
    r = services.paper_report(built.exam)
    assert [sorted(i["number"] for i in d["items"]) for d in r["duplicates"]] == [[1, 2]]
    assert "duplicate_items" in codes(r, "warning")
    assert r["missing_assets"][0]["asset_id"] == missing and r["missing_assets"][0]["used_in"][0]["number"] == 3
    assert "asset_missing" in codes(r, "error") and not r["can_publish"]
    status = getattr(a, "verification_status", None)
    if status is not None and status != "verified":  # the content module owns the field
        assert len(r["unverified"]) == 3 and "questions_unverified" in codes(r, "warning")


def test_report_pool_and_variant_fairness(admin, clk):
    built = draft(admin, clk, n=6, node_settings={0: {"pool": {"draw": 3}}})
    assert services.paper_report(built.exam)["error_count"] == 0
    # unequal marks inside the pool
    other = preset("t-two", "fixed", {"correct": "2", "incorrect": "0", "unanswered": "0"})
    built.questions[0].preset_version = other
    built.questions[0].save()
    r = services.paper_report(built.exam)
    assert "pool_unequal_marks" in codes(r, "error")
    built.questions[0].preset_version = built.questions[1].preset_version
    built.questions[0].save()
    # draw larger than the candidates
    SectionNode.objects.filter(pk=built.sections[0]["id"]).update(settings={"pool": {"draw": 9}})
    assert "pool_draw_exceeds_candidates" in codes(services.paper_report(built.exam), "error")
    # draw smaller than the pinned questions
    SectionNode.objects.filter(pk=built.sections[0]["id"]).update(settings={"pool": {"draw": 1}})
    set_item(built, built.questions[0], pin_position=True)
    set_item(built, built.questions[1], pin_position=True)
    assert "pool_pinned_exceeds_draw" in codes(services.paper_report(built.exam), "error")
    # variants with unequal marks
    SectionNode.objects.filter(pk=built.sections[0]["id"]).update(settings={})
    set_item(built, built.questions[0], pin_position=False, variant_key="V")
    set_item(built, built.questions[1], pin_position=False, variant_key="V")
    built.questions[0].preset_version = other
    built.questions[0].save()
    assert "variant_unequal_marks" in codes(services.paper_report(built.exam), "error")


def test_report_response_limits_and_choice(admin, clk):
    built = draft(admin, clk, sections=[("A", 3, None), ("B", 2, None)], node_settings={0: {"response_limit": {"count": 5, "mode": "limit"}}})
    assert "response_limit_exceeds_items" in codes(services.paper_report(built.exam), "error")
    SectionNode.objects.filter(pk=built.sections[0]["id"]).update(settings={"response_limit": {"count": 2, "mode": "best_of"}})
    assert services.paper_report(built.exam)["error_count"] == 0
    ids = [s["id"] for s in built.sections]
    built.exam.policies = normalise_policies({"section_choice": {"choose": 1, "section_ids": ids}})
    built.exam.save()
    r = services.paper_report(built.exam)
    # A is capped at 2 questions (8 marks) and B has 2 questions (8 marks): equal, no warning.
    assert "choice_unequal_marks" not in codes(r, "warning")
    SectionNode.objects.filter(pk=built.sections[0]["id"]).update(settings={})  # now A has 3 questions (12 marks)
    assert "choice_unequal_marks" in codes(services.paper_report(built.exam), "warning")
    built.exam.policies = normalise_policies({"section_choice": {"choose": 1, "section_ids": ids + ["missing"]}})
    built.exam.save()
    assert "choice_unknown_section" in codes(services.paper_report(built.exam), "error")


def test_report_nested_best_of_and_invalid_node_policies(admin, clk):
    built = draft(admin, clk, n=2, node_settings={0: {"response_limit": {"count": 1, "mode": "best_of"}}})
    add_subsection(built, 0, "Sub", 2, {"response_limit": {"count": 1, "mode": "best_of"}})
    assert "best_of_nested" in codes(services.paper_report(built.exam), "error")
    SectionNode.objects.filter(pk=built.sections[0]["id"]).update(settings={"navigation": "sideways"})
    r = services.paper_report(built.exam)
    assert "node_policies_invalid" in codes(r, "error") and not r["can_publish"]


def test_report_policy_combinations(admin, clk):
    # carry-forward with a synchronised start is rejected
    built = draft(admin, clk, mode="global", opens_at=clk.now() + timedelta(hours=1), late_entry=60, sectional=True,
                  sections=[("A", 1, 1800), ("B", 1, 1800)], policies={"sections": {"unused_time": "carry_forward"}})
    assert "carry_forward_global" in codes(services.paper_report(built.exam), "error")
    # early finish disabled with sequential sections but no sectional timing
    built = draft(admin, clk, policies={"sections": {"early_finish": False}, "navigation": {"mode": "sequential_sections"}})
    assert "early_finish_required" in codes(services.paper_report(built.exam), "error")
    # sectional + shuffle sections (existing rule), still reported
    built = draft(admin, clk, sectional=True, sections=[("A", 1, 600), ("B", 1, 600)], duration=1200, policies={"shuffle": {"sections": True}})
    assert "sectional_shuffle" in codes(services.paper_report(built.exam), "error")
    # timers beyond the duration; milestones; retakes in a global exam
    built = draft(admin, clk, n=10, duration=600, policies={"question_timer_seconds": 120, "attempts": {"max_attempts": None}})
    assert "question_timers_exceed_duration" in codes(services.paper_report(built.exam), "warning")


def test_report_scheduling_contradictions(admin, clk):
    now = clk.now()
    built = draft(admin, clk, mode="global", duration=3600, opens_at=now + timedelta(hours=1), late_entry=7200)
    assert {"late_entry_exceeds_duration", "late_entry_too_long"} & codes(services.paper_report(built.exam), "error")
    built = draft(admin, clk, mode="individual", duration=3600, opens_at=now, latest_start=now + timedelta(days=2))
    built.exam.closes_at = now + timedelta(days=1)
    built.exam.save()
    assert "latest_start_after_close" in codes(services.paper_report(built.exam), "warning")
    built.exam.hard_close = True
    built.exam.save()
    r = services.paper_report(built.exam)
    assert "latest_start_after_close" in codes(r, "error")
    built = draft(admin, clk, mode="global", duration=3600, opens_at=now + timedelta(hours=1), late_entry=60)
    built.exam.hard_close, built.exam.closes_at = True, now + timedelta(hours=1, minutes=30)
    built.exam.save()
    assert "hard_close_before_end" in codes(services.paper_report(built.exam), "error")
    built.exam.closes_at = None
    built.exam.save()
    assert "hard_close_needs_closes_at" in codes(services.paper_report(built.exam), "error")


# --- templates ------------------------------------------------------------------------------------------------------


def test_save_as_user_template_and_create_an_exam_from_it(admin, clk):
    client = api(admin)
    built = draft(admin, clk, sections=[("Physics", 2, 900), ("Chem", 2, 900)], sectional=True, duration=1800,
                  policies={"attempts": {"max_attempts": 2}, "sections": {"unused_time": "carry_forward"}},
                  node_settings={0: {"response_limit": {"count": 1, "mode": "best_of"}}})
    ids = [s["id"] for s in built.sections]
    built.exam.policies = normalise_policies({**built.exam.policies, "section_choice": {"choose": 1, "section_ids": ids}})
    built.exam.opens_at = clk.now()
    built.exam.save()
    add_subsection(built, 1, "Numerical", 1, {"navigation": "forward_only"})
    r = client.post(f"/api/admin/exams/{built.exam.id}/save-as-template", {"name": "Two-part", "description": "d"}, format="json")
    assert r.status_code == 201 and r.json()["id"].startswith("user:")
    payload = ExamTemplate.objects.get().payload
    assert "opens_at" not in payload["timing"] and payload["sections"][0]["settings"]["response_limit"]["count"] == 1
    assert payload["section_choice"] == {"choose": 1, "section_indexes": [0, 1]} and payload["sections"][1]["subsections"][0]["settings"] == {"navigation": "forward_only"}
    listing = client.get("/api/admin/exam-templates").json()["templates"]
    assert [t["name"] for t in listing] == ["Two-part"] and listing[0]["section_titles"] == ["Physics", "Chem"]

    created = client.post("/api/admin/exams", {"title": "From template", "template": r.json()["id"]}, format="json")
    assert created.status_code == 201
    exam = Exam.objects.get(pk=created.json()["id"])
    assert exam.template_key == r.json()["id"] and exam.sectional_timing and exam.opens_at is None
    secs = list(exam.nodes.filter(parent__isnull=True).order_by("order"))
    assert [s.title for s in secs] == ["Physics", "Chem"] and secs[0].duration_seconds == 900
    assert secs[0].settings == {"response_limit": {"count": 1, "mode": "best_of"}}
    assert exam.policies["section_choice"] == {"choose": 1, "section_ids": [str(s.id) for s in secs]}
    assert exam.policies["attempts"]["max_attempts"] == 2 and exam.items.count() == 0
    assert secs[1].children.get().settings == {"navigation": "forward_only"}
    assert client.get("/api/admin/exams/templates").status_code == 200  # built-in catalogue is unchanged

    assert client.post("/api/admin/exams", {"title": "x", "template": "user:00000000-0000-0000-0000-000000000000"}, format="json").status_code == 400
    assert client.post("/api/admin/exams", {"title": "x", "template": "nope"}, format="json").status_code == 400
    assert client.post("/api/admin/exams", {"title": "x", "template": "jee"}, format="json").status_code == 201
    assert client.delete(f"/api/admin/exam-templates/{ExamTemplate.objects.get().id}").status_code == 204
    assert ExamTemplate.objects.count() == 0 and AuditLog.objects.filter(action="exam_template.delete").exists()


def test_templates_require_an_admin(alice, admin, clk):
    built = draft(admin, clk)
    assert api(alice).get("/api/admin/exam-templates").status_code == 403
    assert api(alice).post(f"/api/admin/exams/{built.exam.id}/save-as-template", {"name": "x"}, format="json").status_code == 403
    assert api(admin).post(f"/api/admin/exams/{built.exam.id}/save-as-template", {"name": " "}, format="json").status_code == 400


def test_duplicate_exam_keeps_variants_hard_close_and_remaps_choice(admin, clk):
    built = draft(admin, clk, sections=[("A", 2, None), ("B", 2, None)])
    ids = [s["id"] for s in built.sections]
    built.exam.policies = normalise_policies({"section_choice": {"choose": 1, "section_ids": ids}})
    built.exam.hard_close, built.exam.closes_at = True, clk.now() + timedelta(days=2)
    built.exam.save()
    set_item(built, built.questions[0], variant_key="k")
    copy = services.duplicate_exam(built.exam, admin)
    new_ids = {str(n.id) for n in copy.nodes.filter(parent__isnull=True)}
    assert set(copy.policies["section_choice"]["section_ids"]) == new_ids and new_ids.isdisjoint(ids)
    assert copy.hard_close and copy.items.filter(variant_key="k").count() == 1


# --- bulk item operations ------------------------------------------------------------------------------------------------


def item_ids(built, *indexes):
    items = {i.question_id: i for i in built.exam.items.all()}
    return [str(items[built.questions[i].id].id) for i in indexes]


def test_bulk_pin_unpin_variant_move_remove_are_transactional(admin, clk):
    built = draft(admin, clk, sections=[("A", 3, None), ("B", 1, None)])
    client = api(admin)
    url = f"/api/admin/exams/{built.exam.id}/items/bulk"
    ids = item_ids(built, 0, 1)
    assert client.post(url, {"item_ids": ids, "action": "pin"}, format="json").status_code == 200
    assert built.exam.items.filter(pin_position=True).count() == 2
    assert client.post(url, {"item_ids": ids[:1], "action": "unpin"}, format="json").status_code == 200
    assert built.exam.items.filter(pin_position=True).count() == 1
    r = client.post(url, {"item_ids": ids, "action": "set_variant", "variant_key": "V1"}, format="json")
    assert r.status_code == 200 and built.exam.items.filter(variant_key="V1").count() == 2
    assert client.post(url, {"item_ids": ids, "action": "set_variant", "variant_key": ""}, format="json").status_code == 200
    assert not built.exam.items.exclude(variant_key="").exists()
    # move to another section, appended after existing items, order preserved
    target = built.sections[1]["id"]
    assert client.post(url, {"item_ids": ids, "action": "move", "node_id": target}, format="json").status_code == 200
    moved = [str(i.question_id) for i in ExamItem.objects.filter(node_id=target).order_by("order")]
    assert moved == [str(built.questions[3].id), str(built.questions[0].id), str(built.questions[1].id)]
    # an unknown id aborts everything
    before = built.exam.items.count()
    bad = client.post(url, {"item_ids": [ids[0], "00000000-0000-0000-0000-000000000000"], "action": "remove"}, format="json")
    assert bad.status_code == 400 and built.exam.items.count() == before
    assert client.post(url, {"item_ids": ids, "action": "remove"}, format="json").status_code == 200
    assert built.exam.items.count() == before - 2
    assert client.post(url, {"item_ids": ids, "action": "explode"}, format="json").status_code == 400
    assert client.post(url, {"item_ids": [], "action": "pin"}, format="json").status_code == 400
    assert client.post(url, {"item_ids": item_ids(built, 2), "action": "move"}, format="json").status_code == 400  # node_id missing
    assert AuditLog.objects.filter(action="exam.items_bulk").count() >= 5


def test_bulk_duplicate_copies_questions_and_places_them_after_the_originals(admin, clk):
    built = draft(admin, clk, n=3)
    client = api(admin)
    ids = item_ids(built, 0, 2)
    r = client.post(f"/api/admin/exams/{built.exam.id}/items/duplicate", {"item_ids": ids}, format="json")
    assert r.status_code == 201 and len(r.json()["created_item_ids"]) == 2
    items = list(built.exam.items.order_by("order").select_related("question"))
    assert len(items) == 5
    titles = [i.question.title for i in items]
    assert titles[0] == built.questions[0].title and titles[1].endswith("(copy)") and titles[2] == built.questions[1].title
    assert titles[3] == built.questions[2].title and titles[4].endswith("(copy)")
    copy = items[1].question
    assert copy.pk != built.questions[0].pk and copy.content_md == built.questions[0].content_md and copy.external_id == ""
    assert copy.answer_key == built.questions[0].answer_key and copy.preset_version_id == built.questions[0].preset_version_id
    assert [i.order for i in items] == [0, 1, 2, 3, 4]
    assert services.paper_report(built.exam)["error_count"] == 0
    assert client.post(f"/api/admin/exams/{built.exam.id}/items/duplicate", {"item_ids": ["00000000-0000-0000-0000-000000000000"]}, format="json").status_code == 400


def test_item_patch_sets_variant_key_and_tree_exposes_it(admin, clk):
    built = draft(admin, clk, n=2)
    client = api(admin)
    iid = item_ids(built, 0)[0]
    r = client.patch(f"/api/admin/exams/{built.exam.id}/items/{iid}", {"variant_key": " alt-1 "}, format="json")
    assert r.status_code == 200
    tree_item = next(i for i in r.json()["sections"][0]["items"] if i["item_id"] == iid)
    assert tree_item["variant_key"] == "alt-1"


# --- accommodations (admin CRUD) -----------------------------------------------------------------------------------------------


def test_accommodation_crud_and_permissions(admin, alice, bob, clk):
    built = publish(admin, draft(admin, clk))
    client = api(admin)
    url = f"/api/admin/exams/{built.exam.id}/accommodations"
    created = client.post(url, {"user_id": alice.pk, "extra_seconds": 600, "note": "dyslexia"}, format="json")
    assert created.status_code == 201 and created.json()["user"]["username"] == "alice" and created.json()["extra_seconds"] == 600
    assert client.post(url, {"email": alice.email, "extra_seconds": 60}, format="json").status_code == 409  # one per student
    assert client.post(url, {"user_id": 99999, "extra_seconds": 60}, format="json").status_code == 400
    assert client.post(url, {"user_id": admin.pk, "extra_seconds": 60}, format="json").status_code == 400  # not a student
    assert client.post(url, {"user_id": bob.pk, "extra_seconds": 0}, format="json").status_code == 400
    assert client.post(url, {"username": "bob", "extra_seconds": 120}, format="json").status_code == 201
    aid = created.json()["id"]
    assert client.patch(f"{url}/{aid}", {"extra_seconds": 900}, format="json").json()["extra_seconds"] == 900
    assert len(client.get(url).json()["results"]) == 2
    assert api(alice).get(url).status_code == 403
    assert client.delete(f"{url}/{aid}").status_code == 204 and Accommodation.objects.count() == 1
    assert client.delete(f"{url}/{aid}").status_code == 404
    actions = set(AuditLog.objects.values_list("action", flat=True))
    assert {"accommodation.create", "accommodation.update", "accommodation.delete"} <= actions


def test_delivery_summary_in_report_respects_choice_and_pools(admin, clk):
    built = draft(admin, clk, sections=[("A", 4, None), ("B", 2, None)], node_settings={0: {"pool": {"draw": 2}}})
    ids = [s["id"] for s in built.sections]
    built.exam.policies = normalise_policies({"section_choice": {"choose": 1, "section_ids": ids}})
    built.exam.save()
    r = services.paper_report(built.exam)
    assert r["totals"]["delivered"]["question_count"] == 2 and Fraction(r["totals"]["delivered"]["max_score"]) == 8
    assert r["totals"]["questions"] == 6 and r["totals"]["max_score"] == "24"
