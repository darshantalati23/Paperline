"""Pools, variants and pinned questions: deterministic per-attempt selection."""

import random

import pytest

from apps.attempts import delivery
from apps.attempts.models import Attempt
from apps.attempts.ordering import generate_ordering, sequence_of
from apps.exams.snapshot import build_paper, student_view
from apps.exams.policies import normalise_policies

from .fixtures import Console, api, make_mcq
from .helpers import build_draft, publish, set_item
from .test_ordering import many, q, snapshot


def pool_snapshot(n=10, draw=4, **kw):
    return snapshot([{"id": "S", "items": many(n, **kw), "settings": {"pool": {"draw": draw}}}])


def items(ordering):
    return next(s for s in ordering["sections"] if s["id"] == "S")["items"]


def test_pool_draws_requested_count_deterministically_from_seed():
    snap = pool_snapshot()
    a = generate_ordering(snap, seed="fixed-seed")
    b = generate_ordering(snap, seed="fixed-seed")
    assert a == b and a["seed"] == "fixed-seed"
    assert len(items(a)) == 4 and set(items(a)) <= {f"q{i}" for i in range(10)}
    drawn = {tuple(items(generate_ordering(snap, seed=str(s)))) for s in range(30)}
    assert len(drawn) > 5  # different attempts get different papers
    assert generate_ordering(snap)["seed"]  # a seed is generated and persisted when none is given


def test_authored_order_is_kept_inside_the_drawn_set_without_shuffle():
    drawn = items(generate_ordering(pool_snapshot(), seed="x"))
    assert drawn == sorted(drawn, key=lambda k: int(k[1:]))


def test_pinned_questions_are_always_delivered():
    snap = snapshot([{"id": "S", "items": [q("p0", pin=True), q("p1", pin=True)] + many(8), "settings": {"pool": {"draw": 3}}}])
    for seed in range(40):
        got = items(generate_ordering(snap, seed=str(seed)))
        assert len(got) == 3 and {"p0", "p1"} <= set(got)


def variant(key, v):
    d = q(key)
    d["variant_key"] = v
    return d


def test_one_alternative_per_variant_key():
    snap = snapshot([{"id": "S", "items": [variant("a1", "A"), variant("a2", "A"), variant("a3", "A"), variant("b1", "B"), variant("b2", "B"), q("solo")]}])
    seen_a = set()
    for seed in range(40):
        got = items(generate_ordering(snap, seed=str(seed)))
        assert len(got) == 3 and "solo" in got
        assert len([k for k in got if k.startswith("a")]) == 1 and len([k for k in got if k.startswith("b")]) == 1
        seen_a |= {k for k in got if k.startswith("a")}
    assert seen_a == {"a1", "a2", "a3"}  # every alternative can be drawn


def test_passage_groups_stay_whole_in_a_pool():
    block = [q(f"g{i}", group="G1") for i in range(3)]
    block2 = [q(f"h{i}", group="G2") for i in range(3)]
    snap = snapshot([{"id": "S", "items": block + block2 + many(3, "s"), "settings": {"pool": {"draw": 6}}}])
    for seed in range(40):
        got = items(generate_ordering(snap, seed=str(seed)))
        assert len(got) == 6
        for prefix in ("g", "h"):
            n = len([k for k in got if k.startswith(prefix)])
            assert n in (0, 3)


def test_subsection_pool_and_shuffle_after_selection():
    snap = snapshot(
        [{"id": "S", "items": many(2, "d"), "subsections": [{"id": "T", "items": many(8, "t"), "settings": {"pool": {"draw": 3}}}]}],
        {"shuffle": {"questions": True}},
    )
    ordering = generate_ordering(snap, seed="s1")
    assert len(ordering["sections"][0]["subsections"][0]["items"]) == 3
    assert sorted(ordering["sections"][0]["items"]) == ["d0", "d1"]


def test_paper_shows_only_delivered_questions_with_consecutive_numbers():
    snap = pool_snapshot()
    ordering = generate_ordering(snap, seed="n")
    paper = build_paper(student_view(snap | {"questions": snap["questions"]}), ordering)
    assert len(paper["sequence"]) == 4
    assert sorted(v["number"] for v in paper["questions"].values()) == [1, 2, 3, 4]


def test_node_shuffle_true_overrides_exam_default():
    snap = snapshot([{"id": "S", "items": many(12), "settings": {"shuffle": True}}])
    orders = {tuple(items(generate_ordering(snap, random.Random(i)))) for i in range(6)}
    assert len(orders) > 1
    snap2 = snapshot([{"id": "S", "items": many(12), "settings": {"shuffle": False}}], {"shuffle": {"questions": True}})
    assert items(generate_ordering(snap2, random.Random(1))) == [f"q{i}" for i in range(12)]


# --- integration -----------------------------------------------------------------------------------


def test_pool_exam_delivers_subset_and_persists_seed(admin, alice, bob, clk):
    built = build_draft(admin, clk, n=8, node_settings={0: {"pool": {"draw": 3}}})
    publish(admin, built)
    ca, cb = Console(alice, built), Console(bob, built)
    ca.start(), cb.start()
    state = ca.state().data
    assert len(state["paper"]["sequence"]) == 3
    assert sorted(v["number"] for v in state["paper"]["questions"].values()) == [1, 2, 3]
    attempt = Attempt.objects.get(pk=ca.attempt_id)
    assert attempt.ordering["seed"] and len(sequence_of(attempt.ordering)) == 3
    assert delivery.delivered_keys(attempt) == sequence_of(attempt.ordering)
    assert delivery.attempt_max_score(attempt) == 12  # 3 questions x 4 marks (not the bank total 32)
    # A refresh shows the same paper; an undelivered question cannot be written.
    assert ca.state().data["paper"]["sequence"] == state["paper"]["sequence"]
    undelivered = next(k for k in built.keys() if k not in state["paper"]["sequence"])
    assert ca.answer(undelivered, {"selected": "b"}).status_code == 404
    # Catalogue shows what an attempt delivers.
    row = next(e for e in api(alice).get("/api/student/exams").data["exams"] if e["id"] == str(built.exam.id))
    assert row["question_count"] == 3 and row["max_score"] == "12"


def test_pinned_and_variant_items_in_published_exam(admin, alice, clk):
    built = build_draft(admin, clk, n=6, node_settings={0: {"pool": {"draw": 3}}})
    qs = built.questions
    set_item(built, qs[0], pin_position=True)
    set_item(built, qs[1], variant_key="v")
    set_item(built, qs[2], variant_key="v")
    publish(admin, built)
    for name in ("u1", "u2", "u3", "u4"):
        from apps.accounts.models import User

        c = Console(User.objects.create_user(username=name, password="x" * 9, role="student"), built)
        c.start()
        keys = set(c.state().data["paper"]["sequence"])
        assert str(qs[0].id) in keys
        assert len(keys & {str(qs[1].id), str(qs[2].id)}) <= 1
        assert len(keys) == 3
