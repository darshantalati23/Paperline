"""
Per-attempt ordering (ARCHITECTURE §6 "Shuffling" and §8 "Per-attempt ordering").

The ordering is generated **once**, when the attempt starts, from a
``secrets``-seeded RNG and stored in ``Attempt.ordering``. Nothing is
re-randomised on refresh or resume, so a student always sees the same paper.

Rules implemented here
----------------------
* Questions are shuffled *within their own section / subsection* only.
* Passage groups (``question.group_id``) move as one contiguous block and keep
  their internal order.
* ``pin_position`` items keep their authored index. A pinned item (or a group
  block containing one) therefore stays put; the remaining blocks are shuffled
  into the free slots. When blocks of different sizes cannot fill the free
  slots globally, each run of free slots is shuffled independently (this always
  succeeds and still honours every pin).
* ``settings.shuffle == false`` (or ``settings.questions == false``) on a node
  keeps the order of that node's own content (a section's direct questions and
  subsection order; a subsection's questions).
* Sections are never shuffled when sectional timing is on (they own time
  windows); ``policies.shuffle.subsections`` reorders subsections in a section.
* Pools and variants (``settings.pool.draw``, ``ExamItem.variant_key``) are
  resolved *before* shuffling and only the delivered questions enter
  ``Attempt.ordering``: pinned items are always delivered, items sharing a
  variant key are alternatives (one delivered), passage groups stay whole.
  Everything is derived from one seed, persisted as ``ordering["seed"]``, so an
  ordering can be reproduced from the snapshot and its seed.
* Option order is shuffled when ``policies.shuffle.options`` is on and the
  question has ``shuffle_options``. Ordering-type questions are always
  scrambled and never presented in the authored (usually correct) order.
"""

from __future__ import annotations

import random
import secrets

from apps.exams.snapshot import default_ordering

SHUFFLE_OPTION_TYPES = ("mcq", "msq", "matching", "ordering")


def _node_flag(node: dict) -> bool | None:
    """Node-level shuffle override: True / False, or None to inherit."""
    settings = node.get("settings") or {}
    for key in ("shuffle", "questions"):
        if settings.get(key) is not None:
            return bool(settings[key])
    return None


def _node_allows_shuffle(node: dict) -> bool:
    return _node_flag(node) is not False


def _question_shuffle_enabled(node: dict, exam_flag: bool) -> bool:
    """Exam flag overridden by the node (``shuffle: true`` opts a node in, ``false`` out)."""
    flag = _node_flag(node)
    return exam_flag if flag is None else flag


def _subsection_shuffle_enabled(node: dict, exam_flag: bool) -> bool:
    flag = _node_flag(node)
    return exam_flag if flag is None else flag


# --- Pools and variants -----------------------------------------------------------------


def _slots(keys: list[str], questions: dict) -> list[dict]:
    """Group authored keys into delivery slots: a passage block, a variant
    group (alternatives) or a single question."""
    slots: list[dict] = []
    by_group: dict[str, dict] = {}
    by_variant: dict[str, dict] = {}
    for key in keys:
        q = questions[key]
        variant = q.get("variant_key") or ""
        gid = q.get("group_id")
        if variant:
            slot = by_variant.get(variant)
            if slot is None:
                slot = {"kind": "variant", "alternatives": [], "size": 1}
                by_variant[variant] = slot
                slots.append(slot)
            slot["alternatives"].append(key)
        elif gid:
            slot = by_group.get(gid)
            if slot is None:
                slot = {"kind": "block", "keys": [], "size": 0}
                by_group[gid] = slot
                slots.append(slot)
            slot["keys"].append(key)
            slot["size"] += 1
        else:
            slots.append({"kind": "single", "keys": [key], "size": 1})
    for slot in slots:
        members = slot["alternatives"] if slot["kind"] == "variant" else slot["keys"]
        slot["pinned"] = any(questions[k].get("pin_position") for k in members)
        slot["anchor"] = keys.index(members[0])
    return slots


def select_delivered(keys: list[str], node: dict, questions: dict, rng: random.Random) -> list[str]:
    """Keys delivered from one node's own items (authored order preserved).

    No ``pool`` and no variant keys: everything. Otherwise one alternative per
    variant group, then a random choice of non-pinned slots until ``draw``
    questions are delivered (pinned slots always are; a slot never straddles
    the limit, so passage blocks stay whole)."""
    settings = node.get("settings") or {}
    draw = (settings.get("pool") or {}).get("draw")
    if draw is None and not any(questions[k].get("variant_key") for k in keys):
        return list(keys)
    slots = _slots(keys, questions)
    chosen: list[tuple[int, list[str]]] = []
    optional: list[dict] = []
    delivered = 0
    for slot in slots:
        if slot["kind"] == "variant":
            alts = slot["alternatives"]
            pinned_alts = [k for k in alts if questions[k].get("pin_position")]
            slot["keys"] = [rng.choice(pinned_alts or alts)]
        if slot["pinned"]:
            chosen.append((slot["anchor"], slot["keys"]))
            delivered += slot["size"]
        else:
            optional.append(slot)
    if draw is None:
        picked = optional
    else:
        order = optional[:]
        rng.shuffle(order)
        picked = []
        for slot in order:
            if delivered + slot["size"] <= draw:
                picked.append(slot)
                delivered += slot["size"]
    chosen += [(slot["anchor"], slot["keys"]) for slot in picked]
    chosen.sort(key=lambda pair: pair[0])
    return [k for _, block in chosen for k in block]


def _blocks(keys: list[str], questions: dict) -> list[list[str]]:
    """Split ``keys`` into blocks: members of one passage group form one block
    (anchored at the group's first member, even if authoring left a gap)."""
    blocks: list[list[str]] = []
    by_group: dict[str, list[str]] = {}
    for key in keys:
        gid = questions[key].get("group_id")
        if gid:
            if gid in by_group:
                by_group[gid].append(key)
                continue
            block = [key]
            by_group[gid] = block
            blocks.append(block)
        else:
            blocks.append([key])
    return blocks


def shuffle_keys(keys: list[str], questions: dict, rng: random.Random) -> list[str]:
    """Shuffle question keys honouring passage blocks and pinned positions."""
    blocks = _blocks(keys, questions)
    if len(blocks) < 2:
        return list(keys)

    # Authored start index of every block.
    starts, cursor = [], 0
    for block in blocks:
        starts.append(cursor)
        cursor += len(block)
    pinned = [any(questions[k].get("pin_position") for k in b) for b in blocks]
    free = [b for b, p in zip(blocks, pinned) if not p]
    if len(free) < 2:
        return list(keys)

    # Free runs: maximal groups of consecutive non-pinned blocks (a pinned block separates runs).
    runs: list[list[int]] = []
    for i, p in enumerate(pinned):
        if p:
            continue
        if runs and runs[-1][-1] == i - 1:
            runs[-1].append(i)
        else:
            runs.append([i])

    shuffled = free[:]
    rng.shuffle(shuffled)
    placed = _place_globally(blocks, pinned, starts, shuffled)
    if placed is None:  # sizes do not tile the free slots: shuffle each run independently
        placed = [None] * len(blocks)
        for i, p in enumerate(pinned):
            if p:
                placed[i] = blocks[i]
        for run in runs:
            run_blocks = [blocks[i] for i in run]
            rng.shuffle(run_blocks)
            for i, b in zip(run, run_blocks):
                placed[i] = b
    return [k for b in placed for k in b]


def _place_globally(blocks, pinned, starts, shuffled) -> list[list[str]] | None:
    """Fill free index ranges with the globally shuffled blocks (first fit).

    Returns the blocks in presentation order, or None if some gap cannot be
    filled exactly (variable-sized passage blocks)."""
    total = sum(len(b) for b in blocks)
    result: list[list[str]] = []
    queue = list(shuffled)
    index = 0
    pinned_at = {starts[i]: blocks[i] for i, p in enumerate(pinned) if p}
    while index < total:
        if index in pinned_at:
            block = pinned_at[index]
            result.append(block)
            index += len(block)
            continue
        next_pin = min((s for s in pinned_at if s > index), default=total)
        room = next_pin - index
        pick = next((b for b in queue if len(b) <= room), None)
        if pick is None:
            return None
        queue.remove(pick)
        result.append(pick)
        index += len(pick)
    return result if not queue else None


def _shuffle_container(keys: list[str], node: dict, questions: dict, rng: random.Random, enabled: bool) -> list[str]:
    if not enabled or not _node_allows_shuffle(node):
        return list(keys)
    return shuffle_keys(keys, questions, rng)


def _option_order(question: dict, shuffle_options: bool, rng: random.Random, base: list[str] | None) -> list[str] | None:
    ids = base
    if not ids:
        return None
    if question["type"] == "ordering":
        correct = (question.get("answer_key") or {}).get("order") or []
        if not shuffle_options:
            return ids  # default_ordering already scrambled it
        candidate = ids[:]
        for _ in range(20):
            rng.shuffle(candidate)
            if candidate != correct:
                break
        return candidate
    if shuffle_options and question.get("shuffle_options", True):
        candidate = ids[:]
        rng.shuffle(candidate)
        return candidate
    return ids


def generate_ordering(snapshot: dict, rng: random.Random | None = None, seed: str | None = None) -> dict:
    """Build ``Attempt.ordering`` (same shape as ``default_ordering``) for a new attempt.

    ``seed`` (a string) fully determines pools, variants and shuffles; it is
    generated when neither ``seed`` nor ``rng`` is given and stored in the
    result as ``ordering["seed"]``."""
    if rng is None:
        seed = seed or secrets.token_hex(16)
        rng = random.Random(seed)
    policies = snapshot["policies"]["shuffle"]
    sectional = bool(snapshot["timing"].get("sectional_timing"))
    questions = snapshot["questions"]
    base = default_ordering(snapshot)
    section_nodes = {s["id"]: s for s in snapshot["sections"]}

    sections_out = []
    for s_order in base["sections"]:
        node = section_nodes[s_order["id"]]
        subs_by_id = {sub["id"]: sub for sub in node["subsections"]}
        direct_keys = select_delivered(s_order["items"], node, questions, rng)
        direct = _shuffle_container(direct_keys, node, questions, rng, _question_shuffle_enabled(node, policies["questions"]))
        subs = []
        for sub_order in s_order["subsections"]:
            sub_node = subs_by_id[sub_order["id"]]
            sub_keys = select_delivered(sub_order["items"], sub_node, questions, rng)
            subs.append(
                {
                    "id": sub_order["id"],
                    "items": _shuffle_container(
                        sub_keys, sub_node, questions, rng, _question_shuffle_enabled(sub_node, policies["questions"])
                    ),
                }
            )
        if _subsection_shuffle_enabled(node, policies["subsections"]):
            rng.shuffle(subs)
        sections_out.append({"id": s_order["id"], "items": direct, "subsections": subs})
    if policies["sections"] and not sectional:
        rng.shuffle(sections_out)

    delivered = {k for s in sections_out for k in s["items"]} | {k for s in sections_out for sub in s["subsections"] for k in sub["items"]}
    options = {}
    for key, ids in base["options"].items():
        if key not in delivered:
            continue
        q = questions[key]
        order = _option_order(q, policies["options"], rng, ids)
        if order:
            options[key] = order
    ordering = {"sections": sections_out, "options": options}
    if seed is not None:
        ordering["seed"] = seed
    return ordering


# --- Helpers over a stored ordering ----------------------------------------------------------


def sequence_of(ordering: dict) -> list[str]:
    """Question keys in presentation order (same traversal as ``build_paper``)."""
    out: list[str] = []
    for s in ordering["sections"]:
        out += s["items"]
        for sub in s["subsections"]:
            out += sub["items"]
    return out


def section_of_question(ordering: dict) -> dict[str, tuple[str, str | None]]:
    """question key -> (section id, subsection id or None)."""
    meta: dict[str, tuple[str, str | None]] = {}
    for s in ordering["sections"]:
        for k in s["items"]:
            meta[k] = (s["id"], None)
        for sub in s["subsections"]:
            for k in sub["items"]:
                meta[k] = (s["id"], sub["id"])
    return meta
