"""
Pre-publication checks beyond per-question validity (used by ``paper_report``).

Everything here is advisory *data* (issues + report sections); ``paper_report``
decides what blocks publication (``error`` level issues do).

Checks
------
* exam policy combinations (carry-forward, early finish, choice sections,
  retakes, milestones, per-question timers)
* scheduling contradictions (late entry, latest start vs close, hard close)
* node policies: validity, response limits, pools, variant groups, fairness of
  maximum marks
* question-level reporting: duplicates (same content), unverified questions,
  missing assets
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from datetime import timedelta
from fractions import Fraction

from pydantic import ValidationError as PydanticValidationError

from apps.common.markdown_refs import find_asset_ids, iter_markdown_fields
from apps.grading.numbers import display_score, fraction_to_str

from .models import NodeKind
from .policies import effective_policy, normalise_node_policies, normalise_policies

_WS = re.compile(r"\s+")


def content_hash(question) -> str:
    """Fingerprint of what a student reads: type + normalised stem + options."""
    stored = getattr(question, "content_fingerprint", "") or ""
    if stored:
        return stored
    text = _WS.sub(" ", (question.content_md or "").strip().casefold())
    definition = json.dumps(question.definition or {}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(f"{question.type}|{text}|{_WS.sub(' ', definition.casefold())}".encode()).hexdigest()


def _top_sum(values: list[Fraction], n: int | None) -> Fraction:
    ordered = sorted(values, reverse=True)
    return sum(ordered[:n] if n is not None else ordered, Fraction(0))


class PaperChecker:
    """Collects issues for one examination. ``add(level, code, message, **where)`` appends an issue."""

    def __init__(self, exam, sections, by_node, max_by_item, add):
        self.exam = exam
        self.sections = sections
        self.by_node = by_node  # node id -> [ExamItem] (ordered)
        self.max_by_item = max_by_item  # item id -> Fraction
        self.add = add
        self.policies: dict | None = None
        try:
            self.policies = normalise_policies(exam.policies)
        except PydanticValidationError:
            pass
        self.node_settings: dict = {}  # node id -> normalised settings (valid nodes only)
        self.children = {s.id: list(s.children.order_by("order", "title")) for s in sections}

    # -- public --------------------------------------------------------------------------------

    def run(self) -> dict:
        self._node_policies()
        self._scheduling()
        if self.policies is not None:
            self._exam_policies()
        return self._delivery_summary()

    # -- helpers -------------------------------------------------------------------------------

    def _items(self, node) -> list:
        return self.by_node.get(node.id, [])

    def _section_items(self, section) -> list:
        items = list(self._items(section))
        for sub in self.children[section.id]:
            items += self._items(sub)
        return items

    def _max(self, item) -> Fraction:
        return self.max_by_item.get(item.id, Fraction(0))

    def _slots(self, items: list):
        """Delivery slots of a node: ``(kind, [items])`` for single / passage block / variant group."""
        slots: list[dict] = []
        by_group: dict = {}
        by_variant: dict = {}
        for item in items:
            if item.variant_key:
                slot = by_variant.setdefault(item.variant_key, {"kind": "variant", "items": []})
                if not slot["items"]:
                    slots.append(slot)
                slot["items"].append(item)
            elif item.question.group_id:
                slot = by_group.setdefault(item.question.group_id, {"kind": "block", "items": []})
                if not slot["items"]:
                    slots.append(slot)
                slot["items"].append(item)
            else:
                slots.append({"kind": "single", "items": [item]})
        for slot in slots:
            slot["pinned"] = any(i.pin_position for i in slot["items"])
            if slot["kind"] == "variant":
                slot["size"] = 1
                slot["marks"] = max(self._max(i) for i in slot["items"])
            else:
                slot["size"] = len(slot["items"])
                slot["marks"] = sum((self._max(i) for i in slot["items"]), Fraction(0))
        return slots

    def _node_delivery(self, node, own_items: list) -> tuple[int, list[Fraction]]:
        """Expected delivered question count and per-question maxima of a node's *own* items."""
        settings = self.node_settings.get(node.id) or {}
        draw = (settings.get("pool") or {}).get("draw")
        if draw is None and not any(i.variant_key for i in own_items):
            return len(own_items), [self._max(i) for i in own_items]
        slots = self._slots(own_items)
        pinned = [s for s in slots if s["pinned"]]
        optional = [s for s in slots if not s["pinned"]]
        count = sum(s["size"] for s in pinned)
        maxima: list[Fraction] = []
        for s in pinned:
            maxima += self._slot_maxima(s)
        remaining = (draw - count) if draw is not None else None
        for s in optional:
            if remaining is not None and s["size"] > remaining:
                continue
            count += s["size"]
            maxima += self._slot_maxima(s)
            if remaining is not None:
                remaining -= s["size"]
        return count, maxima

    def _slot_maxima(self, slot) -> list[Fraction]:
        if slot["kind"] == "variant":
            return [slot["marks"]]
        return [self._max(i) for i in slot["items"]]

    def _expected_section(self, section) -> tuple[int, Fraction]:
        count, maxima = self._expected_section_raw(section)
        limit = (self.node_settings.get(section.id) or {}).get("response_limit")
        if limit:
            maxima = sorted(maxima, reverse=True)[: limit["count"]]
            count = min(count, limit["count"])
        return count, sum(maxima, Fraction(0))

    # -- node policies ---------------------------------------------------------------------------

    def _node_policies(self) -> None:
        seen_variants: dict[str, set] = defaultdict(set)
        for section in self.sections:
            nodes = [section, *self.children[section.id]]
            for node in nodes:
                try:
                    self.node_settings[node.id] = normalise_node_policies(node.settings)
                except PydanticValidationError as exc:
                    self.add(
                        "error", "node_policies_invalid",
                        f"'{node.title}': section settings are invalid.", node_id=str(node.id), path="settings",
                        details=exc.errors(include_url=False, include_context=False),
                    )
                    continue
                items = self._items(node)
                settings = self.node_settings[node.id]
                self._check_variants(node, items, seen_variants)
                self._check_pool(node, items, settings)
            self._check_limits(section)

    def _check_variants(self, node, items, seen_variants) -> None:
        for slot in (s for s in self._slots(items) if s["kind"] == "variant"):
            key = slot["items"][0].variant_key
            members = slot["items"]
            if key in seen_variants and seen_variants[key] - {node.id}:
                self.add("error", "variant_cross_node", f"Variant key '{key}' is used in more than one section.", node_id=str(node.id))
            seen_variants[key].add(node.id)
            if len(members) < 2:
                self.add("warning", "variant_single", f"Variant key '{key}' has only one question, so it is not an alternative to anything.",
                         node_id=str(node.id))
            if any(i.question.group_id for i in members):
                self.add("error", "variant_in_passage", f"Variant '{key}' contains a passage-group question.", node_id=str(node.id))
            if len({self._max(i) for i in members}) > 1:
                self.add("error", "variant_unequal_marks",
                         f"Alternatives of variant '{key}' have different maximum marks, so attempts would not be comparable.",
                         node_id=str(node.id), item_ids=[str(i.id) for i in members])

    def _check_pool(self, node, items, settings) -> None:
        pool = settings.get("pool")
        if not pool:
            return
        draw = pool["draw"]
        slots = self._slots(items)
        pinned = [s for s in slots if s["pinned"]]
        optional = [s for s in slots if not s["pinned"]]
        total = sum(s["size"] for s in slots)
        pinned_q = sum(s["size"] for s in pinned)
        if draw > total:
            self.add("error", "pool_draw_exceeds_candidates",
                     f"'{node.title}' draws {draw} questions but only has {total} to choose from.", node_id=str(node.id))
            return
        if draw < pinned_q:
            self.add("error", "pool_pinned_exceeds_draw",
                     f"'{node.title}' has {pinned_q} pinned questions (always delivered) but draws only {draw}.", node_id=str(node.id))
            return
        if draw == total:
            self.add("warning", "pool_draws_everything", f"'{node.title}' draws all of its questions; the pool changes nothing.",
                     node_id=str(node.id))
        sizes = {s["size"] for s in optional}
        marks = {s["marks"] for s in optional}
        if len(marks) > 1:
            self.add("error", "pool_unequal_marks",
                     f"Questions drawn from the pool of '{node.title}' have different maximum marks "
                     f"({', '.join(sorted(display_score(m) for m in marks))}); students would be scored on different totals.",
                     node_id=str(node.id))
        if len(sizes) > 1:
            self.add("error", "pool_unequal_sizes",
                     f"The pool of '{node.title}' mixes single questions and passages of different sizes.", node_id=str(node.id))
        elif optional and (draw - pinned_q) % next(iter(sizes)) != 0:
            self.add("error", "pool_draw_unreachable",
                     f"'{node.title}' cannot deliver exactly {draw} questions (passages come in blocks of {next(iter(sizes))}).",
                     node_id=str(node.id))

    def _check_limits(self, section) -> None:
        nodes = [section, *self.children[section.id]]
        best_of_nodes = []
        for node in nodes:
            limit = (self.node_settings.get(node.id) or {}).get("response_limit")
            if not limit:
                continue
            if node is section:
                own = self._section_items(section)
                count, maxima = self._expected_section_raw(section)
            else:
                own = self._items(node)
                count, maxima = self._node_delivery(node, own)
            if limit["count"] > count:
                self.add("error", "response_limit_exceeds_items",
                         f"'{node.title}' lets students answer {limit['count']} questions but only {count} are delivered there.",
                         node_id=str(node.id))
            elif limit["count"] == count and count:
                self.add("warning", "response_limit_no_effect",
                         f"'{node.title}': the answer limit equals the number of questions, so it changes nothing.", node_id=str(node.id))
            if len(set(maxima)) > 1:
                self.add("warning", "response_limit_unequal_marks",
                         f"'{node.title}' has optional questions with different maximum marks; only the {limit['count']} "
                         "highest count towards the maximum score.", node_id=str(node.id))
            if limit["mode"] == "best_of":
                best_of_nodes.append(node)
        if len(best_of_nodes) > 1 and best_of_nodes[0] is section:
            self.add("error", "best_of_nested",
                     f"'{section.title}': best-of rules cannot be nested inside a best-of section.", node_id=str(section.id))

    def _expected_section_raw(self, section) -> tuple[int, list[Fraction]]:
        count, maxima = self._node_delivery(section, self._items(section))
        for sub in self.children[section.id]:
            c, m = self._node_delivery(sub, self._items(sub))
            sub_limit = (self.node_settings.get(sub.id) or {}).get("response_limit")
            if sub_limit:
                m = sorted(m, reverse=True)[: sub_limit["count"]]
                c = min(c, sub_limit["count"])
            count += c
            maxima += m
        return count, maxima

    # -- scheduling ------------------------------------------------------------------------------

    def _scheduling(self) -> None:
        exam = self.exam
        hard = exam.hard_close
        duration = exam.duration_seconds
        if hard and not exam.closes_at:
            self.add("error", "hard_close_needs_closes_at", "A hard close needs a closing time.", path="closes_at")
        if exam.timing_mode == "global" and exam.late_entry_seconds and duration and exam.late_entry_seconds > duration:
            self.add("error", "late_entry_exceeds_duration", "Late entry is longer than the examination.", path="late_entry_seconds")
        if exam.timing_mode == "individual" and exam.latest_start_at and exam.closes_at and exam.latest_start_at > exam.closes_at:
            self.add("error" if hard else "warning", "latest_start_after_close",
                     "The latest start time is after the closing time.", path="latest_start_at")
        if exam.closes_at and exam.opens_at and exam.closes_at <= exam.opens_at:
            return  # reported by the timing rules
        if hard and exam.closes_at and duration:
            ends = None
            if exam.timing_mode == "global" and exam.opens_at:
                ends = exam.opens_at + timedelta(seconds=duration)
            elif exam.timing_mode == "individual" and exam.latest_start_at:
                ends = exam.latest_start_at + timedelta(seconds=duration)
            if ends and ends > exam.closes_at:
                level = "error" if exam.timing_mode == "global" else "warning"
                self.add(level, "hard_close_before_end",
                         "The hard close falls before the last attempt would end; "
                         + ("every attempt would be cut short." if level == "error" else "late starters would get a shortened attempt."),
                         path="closes_at")

    # -- exam policies -----------------------------------------------------------------------------

    def _exam_policies(self) -> None:
        p, exam = self.policies, self.exam
        sections_policy, attempts = p["sections"], p["attempts"]
        sectional = exam.sectional_timing
        if sections_policy["unused_time"] == "carry_forward":
            if exam.timing_mode == "global":
                self.add("error", "carry_forward_global",
                         "Unused section time can only be carried forward when every student starts individually.",
                         path="policies.sections.unused_time")
            elif not sectional:
                self.add("warning", "carry_forward_no_sections", "Carry-forward has no effect without sectional timing.",
                         path="policies.sections.unused_time")
        if not sections_policy["early_finish"]:
            if not sectional and p["navigation"]["mode"] == "sequential_sections":
                self.add("error", "early_finish_required",
                         "Sequential sections need early finishing; otherwise students could never leave a section.",
                         path="policies.sections.early_finish")
            elif not sectional:
                self.add("warning", "early_finish_ignored", "Disabling early finish only matters with sectional timing.",
                         path="policies.sections.early_finish")
        if attempts["max_attempts"] != 1 and exam.timing_mode == "global":
            self.add("warning", "retakes_global",
                     "Retakes of a synchronised examination are only possible during the late-entry period.", path="policies.attempts")
        if attempts["max_attempts"] == 1 and (attempts["ranking"] != "first" or attempts["cooldown_minutes"]):
            self.add("warning", "retake_settings_unused", "Ranking and cooldown only matter when students may retake.",
                     path="policies.attempts")
        duration = exam.duration_seconds
        if duration:
            for minutes in p["warnings"]["milestones_minutes"]:
                if minutes * 60 >= duration:
                    self.add("warning", "milestone_beyond_duration",
                             f"A {minutes}-minute warning is not before the examination starts to run out.", path="policies.warnings")
        self._choice()
        self._question_timers()

    def _choice(self) -> None:
        choice = self.policies["section_choice"]
        if not choice:
            return
        by_id = {str(s.id): s for s in self.sections}
        unknown = [sid for sid in choice["section_ids"] if sid not in by_id]
        if unknown:
            self.add("error", "choice_unknown_section", "Optional sections refer to sections that do not exist.",
                     path="policies.section_choice")
            return
        if choice["choose"] == len(choice["section_ids"]):
            self.add("warning", "choice_chooses_all", "Students must select every optional section, so there is no choice.",
                     path="policies.section_choice")
        maxima = {by_id[sid].id: self._expected_section(by_id[sid])[1] for sid in choice["section_ids"]}
        if len(set(maxima.values())) > 1:
            self.add("warning", "choice_unequal_marks",
                     "Optional sections have different maximum marks; the maximum score assumes the "
                     f"{choice['choose']} largest.", path="policies.section_choice")
        if self.exam.sectional_timing:
            self.add("warning", "choice_sectional_dead_time",
                     "With sectional timing the windows of unselected sections still pass as idle time.",
                     path="policies.section_choice")

    def _question_timers(self) -> None:
        duration = self.exam.duration_seconds
        total = 0
        for section in self.sections:
            for node in (section, *self.children[section.id]):
                eff = effective_policy(
                    self.policies, self.node_settings.get(section.id), self.node_settings.get(node.id) if node is not section else None
                )
                if eff.question_timer_seconds:
                    total += eff.question_timer_seconds * len(self._items(node))
        if duration and total > duration:
            self.add("warning", "question_timers_exceed_duration",
                     "The per-question time limits add up to more than the examination duration.", path="policies.question_timer_seconds")

    # -- delivery summary ------------------------------------------------------------------------

    def _delivery_summary(self) -> dict:
        choice = (self.policies or {}).get("section_choice")
        entries = [(s, *self._expected_section(s)) for s in self.sections]
        if choice:
            choice_ids = set(choice["section_ids"])
            fixed = [e for e in entries if str(e[0].id) not in choice_ids]
            chosen = sorted((e for e in entries if str(e[0].id) in choice_ids), key=lambda e: e[2], reverse=True)[: choice["choose"]]
            entries = fixed + chosen
        return {
            "question_count": sum(e[1] for e in entries),
            "max_score": fraction_to_str(sum((e[2] for e in entries), Fraction(0))),
            "max_score_display": display_score(sum((e[2] for e in entries), Fraction(0))),
        }


# --- Question-level reporting ----------------------------------------------------------------------


def question_findings(exam, items, numbers: dict, add) -> dict:
    """Duplicates, unverified questions and missing assets for the report."""
    from apps.questions.models import Asset

    duplicates, unverified = [], []
    by_hash: dict[str, list] = defaultdict(list)
    for item in items:
        q = item.question
        by_hash[content_hash(q)].append(item)
        status = getattr(q, "verification_status", None)
        if status is not None and status != "verified":
            unverified.append(
                {"item_id": str(item.id), "question_id": str(q.id), "external_id": q.external_id, "number": numbers[item.id], "status": status}
            )
    for digest, members in by_hash.items():
        if len(members) > 1:
            duplicates.append(
                {
                    "hash": digest[:16],
                    "items": [
                        {"item_id": str(i.id), "question_id": str(i.question_id), "external_id": i.question.external_id, "number": numbers[i.id]}
                        for i in members
                    ],
                }
            )
            add("warning", "duplicate_items",
                "Questions " + ", ".join(f"Q{numbers[i.id]}" for i in members) + " have the same content.",
                item_ids=[str(i.id) for i in members])
    if unverified:
        add("warning", "questions_unverified", f"{len(unverified)} question(s) have not been verified.", item_ids=[u["item_id"] for u in unverified])

    referenced: dict[str, list[dict]] = defaultdict(list)

    def collect(ids, where):
        for asset_id in ids:
            referenced[asset_id].append(where)

    collect(find_asset_ids(exam.instructions_md), {"where": "exam_instructions"})
    for node in exam.nodes.all():
        collect(find_asset_ids(node.instructions_md), {"where": "node_instructions", "node_id": str(node.id)})
    for item in items:
        q = item.question
        texts = [q.content_md, q.solution_md, *iter_markdown_fields(q.definition or {})]
        if q.group_id:
            texts.append(q.group.content_md)
        collect(find_asset_ids(*texts), {"where": "question", "item_id": str(item.id), "question_id": str(q.id), "number": numbers[item.id]})
    existing = {str(i) for i in Asset.objects.filter(pk__in=list(referenced)).values_list("pk", flat=True)} if referenced else set()
    missing = [{"asset_id": aid, "used_in": where} for aid, where in referenced.items() if aid not in existing]
    for entry in missing:
        add("error", "asset_missing", f"An image ({entry['asset_id'][:8]}…) is referenced but no longer exists.",
            asset_id=entry["asset_id"], used_in=entry["used_in"])
    return {"duplicates": duplicates, "unverified": unverified, "missing_assets": missing}


__all__ = ["PaperChecker", "question_findings", "content_hash", "NodeKind"]
