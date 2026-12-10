"""
Published examination snapshots and the student-safe projections of them.

``build_snapshot(exam)``      draft tables  ──▶  self-contained JSON (ExamVersion.snapshot)
``student_view(snapshot)``    snapshot      ──▶  same structure without answers/solutions/grading
``default_ordering(snapshot)``                   authored order (used by preview, and as the
                                                 base for per-attempt shuffling)
``build_paper(view, ordering)``                  the console's "paper" block (ARCHITECTURE §8)

Keeping all four here guarantees that the admin preview and real attempts use
exactly the same rendering contract.
"""

from __future__ import annotations

import hashlib
import json
import random
from fractions import Fraction

from apps.common.markdown_refs import find_asset_ids, iter_markdown_fields
from apps.grading import api as grading
from apps.grading.numbers import fraction_to_str, parse_number
from apps.questions.services import resolved_grading

from .models import Exam, NodeKind
from .policies import normalise_policies, safe_node_policies
from .timing_rules import config_from_exam, derive_schedule

SNAPSHOT_SCHEMA = "paperline.exam-snapshot.v1"

# Keys removed by student_view(); never sent to a student before release.
_SECRET_QUESTION_KEYS = ("answer_key", "solution_md", "grading")


def _iso(value):
    return value.isoformat() if value else None


def _format_hint(q) -> str | None:
    if q.type != "numerical":
        return None
    try:
        return grading.answer_format_hint(q.answer_key or {})
    except Exception:  # an invalid draft key: no hint rather than a failed preview
        return None


def _question_entry(item, strict: bool) -> dict:
    q = item.question
    strategy, params = resolved_grading(q)
    entry = {
        "key": str(q.id),
        "id": str(q.id),
        "external_id": q.external_id,
        "revision": q.revision,
        "type": q.type,
        "title": q.title,
        "content_md": q.content_md,
        "definition": q.definition or {},
        "answer_key": q.answer_key or {},
        "solution_md": q.solution_md,
        "grading": None,
        "max_score": "0",
        "min_score": "0",
        "marking_summary": "Grading not configured",
        "difficulty": q.difficulty,
        "topics": list(q.topics or []),
        "estimated_time_seconds": q.estimated_time_seconds,
        # Student-safe precision instruction ("Give your answer to 3 significant
        # figures."), computed here because the answer key never leaves the snapshot.
        "answer_format_hint": _format_hint(q),
        "shuffle_options": q.shuffle_options,
        "pin_position": item.pin_position,
        "variant_key": item.variant_key or "",
        "group_id": str(q.group_id) if q.group_id else None,
    }
    if strategy is not None:
        pv = q.preset_version
        try:
            low, high = grading.score_bounds(q.type, entry["definition"], entry["answer_key"], strategy, params)
            entry["grading"] = {
                "preset_key": pv.preset.key,
                "preset_version": pv.version,
                "strategy": strategy,
                "params": params,
            }
            entry["max_score"] = fraction_to_str(Fraction(high))
            entry["min_score"] = fraction_to_str(Fraction(low))
            entry["marking_summary"] = grading.marking_summary(q.type, strategy, params)
        except Exception:
            if strict:
                raise
    elif strict:
        raise ValueError(f"Question {q.id} has no grading preset.")
    return entry


def build_snapshot(exam: Exam, *, strict: bool = True) -> dict:
    """Freeze the current draft. ``strict=False`` tolerates invalid grading (preview)."""
    sections = list(
        exam.nodes.filter(parent__isnull=True).prefetch_related("children").order_by("order", "title")
    )
    items = list(
        exam.items.select_related("question__preset_version__preset", "question__group").order_by("order")
    )
    items_by_node: dict = {}
    for item in items:
        items_by_node.setdefault(item.node_id, []).append(item)

    questions: dict[str, dict] = {}
    groups: dict[str, dict] = {}
    section_entries = []
    for section in sections:
        sec_items = items_by_node.get(section.id, [])
        sub_entries = []
        for sub in sorted(section.children.all(), key=lambda n: (n.order, n.title)):
            if sub.kind != NodeKind.SUBSECTION:
                continue
            sub_items = items_by_node.get(sub.id, [])
            sub_entries.append(
                {
                    "id": str(sub.id),
                    "title": sub.title,
                    "instructions_md": sub.instructions_md,
                    "settings": safe_node_policies(sub.settings),
                    "items": [str(i.question_id) for i in sub_items],
                }
            )
            for i in sub_items:
                questions[str(i.question_id)] = _question_entry(i, strict)
        for i in sec_items:
            questions[str(i.question_id)] = _question_entry(i, strict)
        section_entries.append(
            {
                "id": str(section.id),
                "title": section.title,
                "instructions_md": section.instructions_md,
                "duration_seconds": section.duration_seconds,
                "settings": safe_node_policies(section.settings),
                "items": [str(i.question_id) for i in sec_items],
                "subsections": sub_entries,
            }
        )

    for item in items:
        g = item.question.group
        if g is not None:
            groups[str(g.id)] = {"id": str(g.id), "title": g.title, "content_md": g.content_md}

    # Asset index: which uploaded images may be shown, and when.
    asset_index: dict[str, str] = {}
    content_texts = [exam.instructions_md] + [s["instructions_md"] for s in section_entries]
    for s in section_entries:
        content_texts += [sub["instructions_md"] for sub in s["subsections"]]
    content_texts += [g["content_md"] for g in groups.values()]
    for q in questions.values():
        content_texts.append(q["content_md"])
        content_texts += list(iter_markdown_fields(q["definition"]))
    for asset_id in find_asset_ids(*content_texts):
        asset_index[asset_id] = "content"
    for q in questions.values():
        for asset_id in find_asset_ids(q["solution_md"]):
            asset_index.setdefault(asset_id, "solution")

    cfg = config_from_exam(exam, sections)
    total = sum((parse_number(q["max_score"]) for q in questions.values()), Fraction(0))
    snapshot = {
        "schema": SNAPSHOT_SCHEMA,
        "exam": {
            "id": str(exam.id),
            "title": exam.title,
            "description": exam.description,
            "instructions_md": exam.instructions_md,
            "version": None,  # filled in by publish()
        },
        "timing": {
            "mode": exam.timing_mode,
            "duration_seconds": cfg.effective_duration,
            "opens_at": _iso(exam.opens_at),
            "closes_at": _iso(exam.closes_at),
            "late_entry_seconds": exam.late_entry_seconds,
            "latest_start_at": _iso(exam.latest_start_at),
            "allow_shortened_attempts": exam.allow_shortened_attempts,
            "sectional_timing": exam.sectional_timing,
            "hard_close": exam.hard_close,
            **derive_schedule(cfg),
        },
        "policies": normalise_policies(exam.policies),
        "sections": section_entries,
        "questions": questions,
        "groups": groups,
        "asset_index": asset_index,
        "totals": {"question_count": len(questions), "max_score": fraction_to_str(total)},
    }
    # What one attempt delivers after pools, variants, optional questions and
    # choice sections (equal for every attempt when marks are fair).
    from apps.attempts.delivery import snapshot_delivery_summary

    delivered = snapshot_delivery_summary(snapshot)
    snapshot["totals"]["delivered_question_count"] = delivered["question_count"]
    snapshot["totals"]["delivered_max_score"] = delivered["max_score"]
    return snapshot


def content_hash(snapshot: dict) -> str:
    canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def student_view(snapshot: dict) -> dict:
    """Strip everything a student must not see before results are released."""
    solution_only = {aid for aid, role in snapshot.get("asset_index", {}).items() if role == "solution"}
    view = {k: v for k, v in snapshot.items() if k not in ("asset_index", "questions")}
    view["questions"] = {}
    for key, q in snapshot["questions"].items():
        clean = {k: v for k, v in q.items() if k not in _SECRET_QUESTION_KEYS}
        view["questions"][key] = clean
    # Defensive: a solution-only asset id must never appear in student content.
    if solution_only:
        text = json.dumps(view)
        if any(aid in text for aid in solution_only):
            raise RuntimeError("A solution-only asset is referenced from student-visible content.")
    return view


# --- Ordering and paper -----------------------------------------------------------

OPTION_BEARING_TYPES = ("mcq", "msq", "matching", "ordering")


def _option_ids(question: dict) -> list[str]:
    d = question.get("definition") or {}
    if question["type"] in ("mcq", "msq"):
        return [o["id"] for o in d.get("options", [])]
    if question["type"] == "matching":
        return [o["id"] for o in d.get("right", [])]
    if question["type"] == "ordering":
        return [o["id"] for o in d.get("items", [])]
    return []


def default_ordering(snapshot: dict) -> dict:
    """Authored order. Ordering-type items are still scrambled (deterministically
    per question) because the authored list is often the correct answer."""
    ordering = {"sections": [], "options": {}}
    for s in snapshot["sections"]:
        ordering["sections"].append(
            {
                "id": s["id"],
                "items": list(s["items"]),
                "subsections": [{"id": sub["id"], "items": list(sub["items"])} for sub in s["subsections"]],
            }
        )
    for key, q in snapshot["questions"].items():
        ids = _option_ids(q)
        if q["type"] == "ordering" and len(ids) > 1:
            rng = random.Random(key)
            scrambled = ids[:]
            for _ in range(10):  # avoid presenting the correct order by chance
                rng.shuffle(scrambled)
                if scrambled != ids:
                    break
            ids = scrambled
        if ids:
            ordering["options"][key] = ids
    return ordering


def _letters(n: int) -> list[str]:
    return [chr(ord("A") + i) if i < 26 else str(i + 1) for i in range(n)]


def _present_definition(question: dict, option_order: list[str] | None) -> dict:
    """Definition with options in attempt order and display labels attached."""
    d = dict(question.get("definition") or {})
    qtype = question["type"]
    if qtype in ("mcq", "msq"):
        by_id = {o["id"]: o for o in d.get("options", [])}
        order = option_order or list(by_id)
        d["options"] = [{**by_id[oid], "label": lab} for oid, lab in zip(order, _letters(len(order))) if oid in by_id]
    elif qtype == "matching":
        right = {o["id"]: o for o in d.get("right", [])}
        order = option_order or list(right)
        d["right"] = [{**right[oid], "label": lab} for oid, lab in zip(order, _letters(len(order))) if oid in right]
        d["left"] = [{**o, "label": str(i + 1)} for i, o in enumerate(d.get("left", []))]
    elif qtype == "ordering":
        items = {o["id"]: o for o in d.get("items", [])}
        order = option_order or list(items)
        d["items"] = [items[oid] for oid in order if oid in items]
    return d


def build_paper(view: dict, ordering: dict) -> dict:
    """The console's ``paper`` block for a given ordering (ARCHITECTURE §8)."""
    questions = view["questions"]
    sections_by_id = {s["id"]: s for s in view["sections"]}
    paper_sections = []
    sequence: list[str] = []
    meta: dict[str, tuple[str, str | None]] = {}
    for s_order in ordering["sections"]:
        s = sections_by_id[s_order["id"]]
        subs_by_id = {sub["id"]: sub for sub in s["subsections"]}
        direct = list(s_order["items"])
        sequence += direct
        for key in direct:
            meta[key] = (s["id"], None)
        subsections = []
        for sub_order in s_order["subsections"]:
            sub = subs_by_id[sub_order["id"]]
            keys = list(sub_order["items"])
            sequence += keys
            for key in keys:
                meta[key] = (s["id"], sub["id"])
            subsections.append(
                {"id": sub["id"], "title": sub["title"], "instructions_md": sub["instructions_md"], "question_keys": keys}
            )
        paper_sections.append(
            {
                "id": s["id"],
                "title": s["title"],
                "instructions_md": s["instructions_md"],
                "duration_seconds": s.get("duration_seconds"),
                "question_keys": direct,
                "subsections": subsections,
            }
        )
    paper_questions = {}
    for number, key in enumerate(sequence, start=1):
        q = questions[key]
        section_id, subsection_id = meta[key]
        paper_questions[key] = {
            "key": key,
            "number": number,
            "type": q["type"],
            "content_md": q["content_md"],
            "definition": {
                **_present_definition(q, ordering.get("options", {}).get(key)),
                **({"answer_format_hint": q["answer_format_hint"]} if q.get("answer_format_hint") else {}),
            },
            "marking_summary": q["marking_summary"],
            "max_score": q["max_score"],
            "min_score": q["min_score"],
            "group_id": q.get("group_id"),
            "section_id": section_id,
            "subsection_id": subsection_id,
        }
    return {
        "sections": paper_sections,
        "sequence": sequence,
        "questions": paper_questions,
        "groups": view.get("groups", {}),
    }
