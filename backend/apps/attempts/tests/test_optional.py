"""Optional questions (limit / best-of), choice sections and the delivery API."""

from fractions import Fraction

import pytest

from apps.attempts import delivery
from apps.attempts.models import Attempt
from apps.exams.policies import normalise_policies
from apps.integrity.models import AttemptEvent

from .fixtures import Console, correct_payload
from .helpers import add_subsection, build_draft, publish

pytestmark = pytest.mark.django_db


def code(r):
    return r.data["error"]["code"]


def ans(built, i, section=0):
    return correct_payload(built.sections[section]["questions"][i])


def test_response_limit_blocks_the_n_plus_one_answer_and_clearing_frees_a_slot(admin, alice, clk):
    built = build_draft(admin, clk, n=4, node_settings={0: {"response_limit": {"count": 2, "mode": "limit"}}})
    publish(admin, built)
    c = Console(alice, built)
    c.start()
    k = built.keys()
    assert c.answer(k[0], ans(built, 0)).status_code == 200
    assert c.answer(k[1], ans(built, 1)).status_code == 200
    blocked = c.answer(k[2], ans(built, 2))
    assert blocked.status_code == 409 and code(blocked) == "response_limit_reached"
    assert blocked.data["error"]["details"]["count"] == 2
    # Changing an already answered question is fine; marking for review is not an answer.
    assert c.answer(k[0], {"selected": "a"}, base_revision=1).status_code == 200
    assert c.answer(k[2], None, marked_for_review=True).status_code == 200
    # Clearing one frees a slot.
    assert c.answer(k[1], None, base_revision=1).status_code == 200
    assert c.answer(k[2], ans(built, 2), base_revision=1).status_code == 200
    state = c.state().data
    assert state["response_limits"] == [{"node_id": built.sections[0]["id"], "count": 2, "mode": "limit", "answered": 2}]
    assert state["paper"]["sections"][0]["policy"]["response_limit"]["answered"] == 2


def test_subsection_limit_is_independent_of_the_section_limit(admin, alice, clk):
    built = build_draft(admin, clk, n=1)
    sub, qs = add_subsection(built, 0, "Part B", 3, {"response_limit": {"count": 1, "mode": "limit"}})
    publish(admin, built)
    c = Console(alice, built)
    c.start()
    assert c.answer(str(qs[0].id), correct_payload(qs[0])).status_code == 200
    assert code(c.answer(str(qs[1].id), correct_payload(qs[1]))) == "response_limit_reached"
    assert c.answer(built.keys()[0], ans(built, 0)).status_code == 200  # the section's direct question is not limited


def test_best_of_is_not_enforced_while_answering_but_flagged_for_grading(admin, alice, clk):
    built = build_draft(admin, clk, n=4, node_settings={0: {"response_limit": {"count": 2, "mode": "best_of"}}})
    publish(admin, built)
    c = Console(alice, built)
    c.start()
    for i, key in enumerate(built.keys()):
        assert c.answer(key, ans(built, i)).status_code == 200  # all four answers accepted
    attempt = Attempt.objects.get(pk=c.attempt_id)
    groups = delivery.scoring_groups(attempt)
    assert groups == [{"keys": built.keys(), "best_of": 2, "node_id": built.sections[0]["id"]}]
    assert delivery.best_of_groups(attempt) == groups
    assert delivery.attempt_max_score(attempt) == Fraction(8)  # best 2 of 4 marks-of-4 questions
    assert delivery.delivered_keys(attempt) == built.keys()


def test_limit_mode_caps_the_maximum_too(admin, alice, clk):
    built = build_draft(admin, clk, n=5, node_settings={0: {"response_limit": {"count": 3, "mode": "limit"}}})
    publish(admin, built)
    c = Console(alice, built)
    c.start()
    attempt = Attempt.objects.get(pk=c.attempt_id)
    assert delivery.attempt_max_score(attempt) == Fraction(12)
    # every delivered question is a singleton scoring group
    assert all(g["best_of"] is None and len(g["keys"]) == 1 for g in delivery.scoring_groups(attempt))


def choice_exam(admin, clk, choose=1, extra=None):
    built = build_draft(admin, clk, sections=[("A", 2, None), ("B", 2, None), ("C", 2, None)])
    ids = [s["id"] for s in built.sections]
    built.exam.policies = normalise_policies({**(extra or {}), "section_choice": {"choose": choose, "section_ids": ids[:2]}})
    built.exam.save()
    return publish(admin, built), ids


def test_choice_sections_selection_is_exact_final_and_enforced(admin, alice, clk):
    built, ids = choice_exam(admin, clk)
    c = Console(alice, built)
    c.start()
    state = c.state().data
    assert state["choice"]["pending"] is True and state["choice"]["choose"] == 1
    assert {s["id"]: s["state"] for s in state["paper"]["sections"]}[ids[0]] == "choice_pending"
    assert state["paper"]["sections"][0]["choice"] is True and state["paper"]["sections"][2]["choice"] is False
    # Writes before selecting are refused for choice sections, allowed elsewhere.
    pending = c.answer(built.keys(0)[0], ans(built, 0, 0))
    assert pending.status_code == 403 and code(pending) == "section_not_selected"
    assert c.answer(built.keys(2)[0], ans(built, 0, 2)).status_code == 200

    url = c.url("/select-sections")
    post = lambda ids_: c.client.post(url, {"section_ids": ids_}, format="json", **c.headers())  # noqa: E731
    assert code(post([ids[0], ids[1]])) == "invalid_selection"  # too many
    assert code(post([ids[2]])) == "invalid_selection"  # not a choice section
    ok = post([ids[1]])
    assert ok.status_code == 200 and ok.data["selected"] == [ids[1]]
    assert post([ids[1]]).status_code == 200  # a retried identical request is accepted
    final = post([ids[0]])
    assert final.status_code == 409 and code(final) == "selection_final"

    state = c.state().data
    assert [s["id"] for s in state["paper"]["sections"]] == [ids[1], ids[2]]
    assert state["choice"]["selected"] == [ids[1]] and state["choice"]["pending"] is False
    denied = c.answer(built.keys(0)[0], ans(built, 0, 0))
    assert denied.status_code == 403 and code(denied) == "section_not_selected"
    assert c.navigate(built.keys(0)[0]).status_code == 403
    assert c.answer(built.keys(1)[0], ans(built, 0, 1)).status_code == 200
    assert AttemptEvent.objects.filter(attempt_id=c.attempt_id, kind="sections_selected").count() == 1

    attempt = Attempt.objects.get(pk=c.attempt_id)
    assert delivery.selected_sections(attempt) == [ids[1]]
    assert delivery.delivered_keys(attempt) == built.keys(1) + built.keys(2)
    assert delivery.attempt_max_score(attempt) == Fraction(16)


def test_unselected_choice_attempt_submits_with_best_case_maximum(admin, alice, clk):
    built, ids = choice_exam(admin, clk)
    c = Console(alice, built)
    c.start()
    assert delivery.selected_sections(Attempt.objects.get(pk=c.attempt_id)) == []
    assert c.submit().status_code == 200
    attempt = Attempt.objects.get(pk=c.attempt_id)
    assert delivery.delivered_keys(attempt) == built.keys(2)  # nothing from the choice sections counts
    assert delivery.attempt_max_score(attempt) == Fraction(16)  # 1 chosen section (8) + the compulsory one (8)
    assert [s["id"] for s in attempt.ordering["sections"]] == [ids[2]]


def test_select_sections_without_policy_is_rejected(admin, alice, clk):
    built = publish(admin, build_draft(admin, clk))
    c = Console(alice, built)
    c.start()
    r = c.client.post(c.url("/select-sections"), {"section_ids": [built.sections[0]["id"]]}, format="json", **c.headers())
    assert r.status_code == 400 and code(r) == "no_section_choice"
    assert delivery.selected_sections(Attempt.objects.get(pk=c.attempt_id)) is None


def test_choice_with_sequential_sections_skips_pending_sections(admin, alice, clk):
    built, ids = choice_exam(admin, clk, extra={"navigation": {"mode": "sequential_sections"}})
    c = Console(alice, built)
    c.start()
    states = {s["id"]: s["state"] for s in c.state().data["paper"]["sections"]}
    assert states == {ids[0]: "choice_pending", ids[1]: "choice_pending", ids[2]: "active"}
