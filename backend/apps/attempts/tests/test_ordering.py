"""Per-attempt ordering: pure-function tests on synthetic snapshots (no database)."""

import random

from apps.attempts.ordering import generate_ordering, section_of_question, sequence_of
from apps.exams.snapshot import build_paper, student_view


def q(key, qtype="mcq", group=None, pin=False, shuffle_options=True, options=("a", "b", "c", "d")):
    definition = {"options": [{"id": o, "content_md": o} for o in options]}
    key_ = {"correct": ["b"]}
    if qtype == "ordering":
        definition = {"items": [{"id": o, "content_md": o} for o in options]}
        key_ = {"order": list(options)}
    return {
        "key": key, "id": key, "type": qtype, "title": key, "content_md": key, "definition": definition, "answer_key": key_,
        "solution_md": "", "grading": None, "max_score": "4", "min_score": "-1", "marking_summary": "", "topics": [],
        "shuffle_options": shuffle_options, "pin_position": pin, "group_id": group,
    }


def snapshot(sections, policies=None, sectional=False):
    questions = {}
    out = []
    for s in sections:
        for k in s["items"] + [k for sub in s.get("subsections", []) for k in sub["items"]]:
            questions[k["key"]] = k
        out.append(
            {
                "id": s["id"], "title": s["id"], "instructions_md": "", "duration_seconds": None, "settings": s.get("settings", {}),
                "items": [k["key"] for k in s["items"]],
                "subsections": [
                    {"id": sub["id"], "title": sub["id"], "instructions_md": "", "settings": sub.get("settings", {}),
                     "items": [k["key"] for k in sub["items"]]}
                    for sub in s.get("subsections", [])
                ],
            }
        )
    base = {"shuffle": {"sections": False, "subsections": False, "questions": False, "options": False}}
    base["shuffle"].update((policies or {}).get("shuffle", {}))
    return {"sections": out, "questions": questions, "groups": {}, "policies": base, "timing": {"sectional_timing": sectional}}


def many(n, prefix="q", **kw):
    return [q(f"{prefix}{i}", **kw) for i in range(n)]


def items_of(ordering, sid="S"):
    return next(s for s in ordering["sections"] if s["id"] == sid)["items"]


def test_without_shuffle_policies_the_authored_order_is_kept():
    snap = snapshot([{"id": "S", "items": many(8)}])
    ordering = generate_ordering(snap, random.Random(1))
    assert items_of(ordering) == [f"q{i}" for i in range(8)]
    assert ordering["options"]["q0"] == ["a", "b", "c", "d"]


def test_question_shuffle_is_a_permutation_and_differs_between_attempts():
    snap = snapshot([{"id": "S", "items": many(12)}], {"shuffle": {"questions": True}})
    a = items_of(generate_ordering(snap))
    b = items_of(generate_ordering(snap))
    assert sorted(a) == sorted(f"q{i}" for i in range(12))
    assert a != [f"q{i}" for i in range(12)] or b != [f"q{i}" for i in range(12)]
    assert a != b  # 12! orderings: a collision is not plausible


def test_passage_groups_stay_contiguous_and_keep_internal_order():
    qs = [q("a"), q("g1", group="G"), q("g2", group="G"), q("g3", group="G"), q("b"), q("c"), q("h1", group="H"), q("h2", group="H"), q("d")]
    snap = snapshot([{"id": "S", "items": qs}], {"shuffle": {"questions": True}})
    for seed in range(40):
        order = items_of(generate_ordering(snap, random.Random(seed)))
        assert sorted(order) == sorted(k["key"] for k in qs)
        assert "g1,g2,g3" in ",".join(order)
        assert "h1,h2" in ",".join(order)


def test_pinned_questions_keep_their_authored_index():
    qs = [q("p0", pin=True)] + many(5) + [q("p6", pin=True)] + many(3, prefix="r")
    snap = snapshot([{"id": "S", "items": qs}], {"shuffle": {"questions": True}})
    moved = False
    for seed in range(30):
        order = items_of(generate_ordering(snap, random.Random(seed)))
        assert order[0] == "p0" and order[6] == "p6"
        moved |= order[1:6] != [f"q{i}" for i in range(5)]
    assert moved
    # A pinned member pins its whole passage block.
    qs = [q("x"), q("g1", group="G", pin=True), q("g2", group="G"), q("y"), q("z")]
    snap = snapshot([{"id": "S", "items": qs}], {"shuffle": {"questions": True}})
    for seed in range(30):
        order = items_of(generate_ordering(snap, random.Random(seed)))
        assert order[1:3] == ["g1", "g2"]


def test_node_can_opt_out_of_shuffling():
    snap = snapshot(
        [
            {"id": "S", "items": many(6), "settings": {"shuffle": False}},
            {"id": "T", "items": many(6, prefix="t")},
        ],
        {"shuffle": {"questions": True}},
    )
    ordering = generate_ordering(snap, random.Random(3))
    assert items_of(ordering, "S") == [f"q{i}" for i in range(6)]
    assert items_of(ordering, "T") != [f"t{i}" for i in range(6)]


def test_options_are_shuffled_unless_the_question_opts_out():
    qs = [q("shuffled", options=tuple("abcdefgh")), q("fixed", shuffle_options=False, options=tuple("abcdefgh"))]
    snap = snapshot([{"id": "S", "items": qs}], {"shuffle": {"options": True}})
    results = [generate_ordering(snap, random.Random(s))["options"] for s in range(10)]
    assert all(r["fixed"] == list("abcdefgh") for r in results)
    assert any(r["shuffled"] != list("abcdefgh") for r in results)
    assert all(sorted(r["shuffled"]) == list("abcdefgh") for r in results)


def test_ordering_questions_are_never_presented_in_the_authored_order():
    qs = [q("o", qtype="ordering", options=("i1", "i2", "i3", "i4"))]
    for options_policy in (False, True):
        snap = snapshot([{"id": "S", "items": qs}], {"shuffle": {"options": options_policy}})
        for seed in range(30):
            assert generate_ordering(snap, random.Random(seed))["options"]["o"] != ["i1", "i2", "i3", "i4"]


def test_sections_are_shuffled_only_without_sectional_timing():
    sections = [{"id": f"S{i}", "items": many(1, prefix=f"s{i}")} for i in range(6)]
    snap = snapshot(sections, {"shuffle": {"sections": True}})
    orders = {tuple(s["id"] for s in generate_ordering(snap, random.Random(i))["sections"]) for i in range(20)}
    assert len(orders) > 1
    sectional = snapshot(sections, {"shuffle": {"sections": True}}, sectional=True)
    assert {tuple(s["id"] for s in generate_ordering(sectional, random.Random(i))["sections"]) for i in range(20)} == {
        tuple(f"S{i}" for i in range(6))
    }


def test_subsections_and_their_questions_shuffle_independently():
    sections = [
        {
            "id": "S", "items": many(2, prefix="d"),
            "subsections": [{"id": f"U{i}", "items": many(4, prefix=f"u{i}_")} for i in range(4)],
        }
    ]
    snap = snapshot(sections, {"shuffle": {"questions": True, "subsections": True}})
    ordering = generate_ordering(snap, random.Random(5))
    assert sorted(sub["id"] for sub in ordering["sections"][0]["subsections"]) == ["U0", "U1", "U2", "U3"]
    for sub in ordering["sections"][0]["subsections"]:
        n = sub["id"][1]  # "U2" -> items u2_0 .. u2_3 stay inside their own subsection
        assert sorted(sub["items"]) == [f"u{n}_{i}" for i in range(4)]


def test_stored_ordering_renders_with_build_paper_and_helpers_agree():
    sections = [{"id": "S", "items": many(3), "subsections": [{"id": "U", "items": many(2, prefix="u")}]}, {"id": "T", "items": many(2, prefix="t")}]
    snap = snapshot(sections, {"shuffle": {"questions": True, "options": True}})
    snap["totals"] = {}
    ordering = generate_ordering(snap, random.Random(9))
    paper = build_paper(student_view(snap), ordering)
    assert paper["sequence"] == sequence_of(ordering)
    meta = section_of_question(ordering)
    assert all(paper["questions"][k]["section_id"] == meta[k][0] and paper["questions"][k]["subsection_id"] == meta[k][1] for k in paper["sequence"])
    assert [paper["questions"][k]["number"] for k in paper["sequence"]] == list(range(1, 8))
