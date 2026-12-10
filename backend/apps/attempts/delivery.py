"""
What an attempt actually delivers and what it can score at most.

``Attempt.ordering["sections"]`` is the delivered question set (after pools and
variants; after the student's section choice, which prunes the unselected
sections). The functions here are the single place that turns it into

* ``delivered_keys(attempt)``   the questions that count for this attempt
* ``selected_sections(attempt)``  the student's section choice
* ``scoring_groups(attempt)``   how delivered questions combine into the score
* ``attempt_max_score(attempt)``  the exact maximum marks of this attempt

Results and analytics must use these (never the snapshot totals) so optional
questions, best-of groups, pools and choice sections are all respected.

Rules
-----
* ``response_limit`` (either mode) caps what a node can contribute: its
  maximum is the sum of its ``count`` largest question maxima. Section and
  subsection limits compose (each subsection is capped first).
* Section choice, selection pending (not chosen yet / never chosen): choice
  sections are *not* delivered, and the maximum assumes the ``choose`` choice
  sections with the largest maxima (validation warns when they differ).
* ``best_of`` limits are not enforced while answering; ``scoring_groups`` tells
  the grader to count only the ``best_of`` best scores of such a group.
"""

from __future__ import annotations

from fractions import Fraction

from apps.grading.numbers import fraction_to_str, parse_number

from .ordering import sequence_of

SELECTION_KEY = "selected_sections"  # nav_state key: list of section ids once the student has chosen


# --- Snapshot helpers -----------------------------------------------------------------------


def choice_policy(snapshot: dict) -> dict | None:
    return (snapshot.get("policies") or {}).get("section_choice") or None


def _limit(settings: dict | None) -> dict | None:
    return (settings or {}).get("response_limit") or None


def _top_sum(values: list[Fraction], n: int | None) -> Fraction:
    ordered = sorted(values, reverse=True)
    if n is not None:
        ordered = ordered[:n]
    return sum(ordered, Fraction(0))


def _top(values: list[Fraction], n: int | None) -> list[Fraction]:
    ordered = sorted(values, reverse=True)
    return ordered[:n] if n is not None else ordered


def _qmax(snapshot: dict, key: str) -> Fraction:
    return parse_number(snapshot["questions"][key]["max_score"])


def _section_max(snapshot: dict, section_order: dict, section_node: dict) -> Fraction:
    """Maximum a delivered section can contribute (limits applied)."""
    candidates = [_qmax(snapshot, k) for k in section_order["items"]]
    subs_by_id = {sub["id"]: sub for sub in section_node.get("subsections", [])}
    for sub_order in section_order["subsections"]:
        values = [_qmax(snapshot, k) for k in sub_order["items"]]
        limit = _limit((subs_by_id.get(sub_order["id"]) or {}).get("settings"))
        candidates += _top(values, limit["count"] if limit else None)
    limit = _limit(section_node.get("settings"))
    return _top_sum(candidates, limit["count"] if limit else None)


def _section_keys(section_order: dict) -> list[str]:
    keys = list(section_order["items"])
    for sub in section_order["subsections"]:
        keys += sub["items"]
    return keys


def _live_sections(snapshot: dict, ordering: dict, selected: list[str] | None, assume: bool = False) -> list[dict]:
    """Ordering sections that count. With a choice policy and no selection the
    choice sections are dropped (``assume`` keeps the best ``choose`` of them)."""
    choice = choice_policy(snapshot)
    sections = ordering.get("sections", [])
    if not choice:
        return list(sections)
    choice_ids = set(choice["section_ids"])
    if selected is not None:
        # A pruned ordering already lacks the unselected sections; filter anyway for unpruned orderings.
        return [s for s in sections if s["id"] not in choice_ids or s["id"] in selected]
    nodes = {s["id"]: s for s in snapshot["sections"]}
    live = [s for s in sections if s["id"] not in choice_ids]
    if assume:
        pool = [s for s in sections if s["id"] in choice_ids]
        pool.sort(key=lambda s: _section_max(snapshot, s, nodes[s["id"]]), reverse=True)
        keep = {s["id"] for s in pool[: choice["choose"]]}
        live = [s for s in sections if s["id"] not in choice_ids or s["id"] in keep]
    return live


def _max_for(snapshot: dict, ordering: dict, selected: list[str] | None, assume: bool = False) -> Fraction:
    nodes = {s["id"]: s for s in snapshot["sections"]}
    total = Fraction(0)
    for s in _live_sections(snapshot, ordering, selected, assume):
        total += _section_max(snapshot, s, nodes[s["id"]])
    choice = choice_policy(snapshot)
    if choice and selected is None and not assume:
        # Selection pending: assume the best ``choose`` choice sections for the denominator.
        ids = set(choice["section_ids"])
        pool = [s for s in ordering.get("sections", []) + ordering.get("unselected", []) if s["id"] in ids]
        values = [_section_max(snapshot, s, nodes[s["id"]]) for s in pool]
        total += _top_sum(values, choice["choose"])
    return total


def snapshot_delivery_summary(snapshot: dict) -> dict:
    """Expected per-attempt totals of a snapshot (used by the catalogue and
    stored in ``snapshot.totals``). Falls back to the plain totals when the
    snapshot is not well-formed (e.g. an admin preview of a broken draft)."""
    try:
        from .ordering import generate_ordering

        ordering = generate_ordering(snapshot, seed="summary")
        live = _live_sections(snapshot, ordering, None, assume=True)
        count = sum(len(_section_keys(s)) for s in live)
        maximum = _max_for(snapshot, ordering, [s["id"] for s in live])
        return {"question_count": count, "max_score": fraction_to_str(maximum)}
    except Exception:
        totals = snapshot.get("totals") or {}
        return {"question_count": totals.get("question_count", 0), "max_score": totals.get("max_score", "0")}


# --- Attempt API (used by results / analytics) --------------------------------------------------


def selected_sections(attempt) -> list[str] | None:
    """The student's section choice.

    ``None``  no ``section_choice`` policy;
    ``[]``    policy present, nothing chosen yet;
    ``[ids]`` the final selection (in the order of the paper)."""
    snapshot = attempt.exam_version.snapshot
    if not choice_policy(snapshot):
        return None
    return list((attempt.nav_state or {}).get(SELECTION_KEY) or [])


def _selection_or_none(attempt) -> list[str] | None:
    """Internal: ``None`` unless a choice policy exists *and* a selection was made."""
    snapshot = attempt.exam_version.snapshot
    if not choice_policy(snapshot):
        return [s["id"] for s in snapshot["sections"]]  # everything counts
    chosen = (attempt.nav_state or {}).get(SELECTION_KEY)
    return list(chosen) if chosen else None


def delivered_keys(attempt) -> list[str]:
    """Question keys that count for this attempt, in presentation order."""
    snapshot = attempt.exam_version.snapshot
    live = _live_sections(snapshot, attempt.ordering, _selection_or_none(attempt))
    return [k for s in live for k in _section_keys(s)]


def scoring_groups(attempt) -> list[dict]:
    """Partition of ``delivered_keys`` into ``{"keys": [...], "best_of": N | None, "node_id": id}``.

    A node with ``response_limit.mode == "best_of"`` yields one group holding all
    its delivered questions (``best_of`` = count: only the best ``count`` scores
    are summed). Every other delivered question is a singleton group
    (``best_of`` None) tagged with its nearest node. Sum over groups; for a
    ``best_of`` group take the ``best_of`` highest question scores. A best-of
    section wins over best-of subsections inside it (validation rejects nesting)."""
    snapshot = attempt.exam_version.snapshot
    nodes = {s["id"]: s for s in snapshot["sections"]}
    groups: list[dict] = []
    for s_order in _live_sections(snapshot, attempt.ordering, _selection_or_none(attempt)):
        node = nodes[s_order["id"]]
        limit = _limit(node.get("settings"))
        if limit and limit["mode"] == "best_of":
            groups.append({"keys": _section_keys(s_order), "best_of": limit["count"], "node_id": s_order["id"]})
            continue
        for k in s_order["items"]:
            groups.append({"keys": [k], "best_of": None, "node_id": s_order["id"]})
        subs = {sub["id"]: sub for sub in node.get("subsections", [])}
        for sub_order in s_order["subsections"]:
            sub_limit = _limit((subs.get(sub_order["id"]) or {}).get("settings"))
            if sub_limit and sub_limit["mode"] == "best_of" and sub_order["items"]:
                groups.append({"keys": list(sub_order["items"]), "best_of": sub_limit["count"], "node_id": sub_order["id"]})
            else:
                for k in sub_order["items"]:
                    groups.append({"keys": [k], "best_of": None, "node_id": sub_order["id"]})
    return groups


def best_of_groups(attempt) -> list[dict]:
    """Only the groups that need best-of treatment."""
    return [g for g in scoring_groups(attempt) if g["best_of"] is not None]


def limit_groups(attempt) -> list[dict]:
    """Nodes whose delivered questions cap the *maximum* marks, innermost first.

    ``{"keys": [...], "count": N, "node_id": id}`` for every delivered node with a
    ``response_limit`` (either mode): the node contributes at most its ``count``
    largest question maxima. Subsection groups come before their section's group
    so a caller can apply them in order (see ``attempt_max_score``)."""
    snapshot = attempt.exam_version.snapshot
    nodes = {s["id"]: s for s in snapshot["sections"]}
    groups: list[dict] = []
    for s_order in _live_sections(snapshot, attempt.ordering, _selection_or_none(attempt)):
        node = nodes[s_order["id"]]
        subs = {sub["id"]: sub for sub in node.get("subsections", [])}
        for sub_order in s_order["subsections"]:
            sub_limit = _limit((subs.get(sub_order["id"]) or {}).get("settings"))
            if sub_limit and sub_order["items"]:
                groups.append({"keys": list(sub_order["items"]), "count": sub_limit["count"], "node_id": sub_order["id"]})
        limit = _limit(node.get("settings"))
        if limit:
            groups.append({"keys": _section_keys(s_order), "count": limit["count"], "node_id": s_order["id"]})
    return groups


def attempt_max_score(attempt) -> Fraction:
    """Exact maximum marks of this attempt (see module docstring for the rules)."""
    snapshot = attempt.exam_version.snapshot
    chosen = (attempt.nav_state or {}).get(SELECTION_KEY)
    if not choice_policy(snapshot):
        return _max_for(snapshot, attempt.ordering, [s["id"] for s in snapshot["sections"]])
    return _max_for(snapshot, attempt.ordering, list(chosen) if chosen else None)


# --- Helpers shared with services -------------------------------------------------------------


def prune_unselected(ordering: dict, keep_ids: set[str], choice_ids: set[str]) -> list[str]:
    """Move choice sections that are not in ``keep_ids`` from ``ordering["sections"]`` to
    ``ordering["unselected"]`` (kept for maximum-marks arithmetic). Returns the pruned ids."""
    kept, pruned = [], []
    for s in ordering["sections"]:
        (pruned if s["id"] in choice_ids and s["id"] not in keep_ids else kept).append(s)
    ordering["sections"] = kept
    ordering.setdefault("unselected", []).extend(pruned)
    return [s["id"] for s in pruned]


def unselected_keys(ordering: dict) -> dict[str, str]:
    """question key -> section id for questions of pruned (unselected) choice sections."""
    return {k: s["id"] for s in ordering.get("unselected", []) for k in _section_keys(s)}


def delivered_keys_of(snapshot: dict, ordering: dict) -> list[str]:
    """Delivered keys for a (snapshot, ordering) pair assuming the best ``choose`` choice sections."""
    live = _live_sections(snapshot, ordering, None, assume=True)
    return [k for s in live for k in _section_keys(s)]


def node_keys(ordering: dict) -> dict[str, list[str]]:
    """node id (section or subsection) -> delivered keys; a section includes its subsections."""
    out: dict[str, list[str]] = {}
    for s in ordering.get("sections", []):
        out[s["id"]] = _section_keys(s)
        for sub in s["subsections"]:
            out[sub["id"]] = list(sub["items"])
    return out


__all__ = [
    "attempt_max_score",
    "best_of_groups",
    "limit_groups",
    "delivered_keys",
    "scoring_groups",
    "selected_sections",
    "snapshot_delivery_summary",
    "node_keys",
    "delivered_keys_of",
    "prune_unselected",
    "unselected_keys",
    "sequence_of",
]
