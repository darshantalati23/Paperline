"""
Reusable starting points for new examinations.

Templates are *editable starting configurations*, not replicas of official
examinations: creating an exam from a template copies the structure and
policies into an ordinary draft that the administrator can change freely.
Dates are never pre-filled; the validation report asks for them.
"""

from __future__ import annotations

from copy import deepcopy

_COMMON_INSTRUCTIONS = """\
* Answers are **saved automatically** as soon as you select or type them. The
  indicator in the header shows *Saving*, *Saved*, *Offline* or *Failed*.
* **Save & Next** and **Mark for Review & Next** finish saving before moving on.
* A question that is *answered and marked for review* is evaluated normally.
* The countdown is controlled by the server. Refreshing the page or
  reconnecting does not reset it.
* Switching away from this tab is recorded. Exceeding the permitted number of
  switches may submit your test automatically (see the limit shown before you start).
"""

TEMPLATES: dict[str, dict] = {
    "jee": {
        "label": "JEE-style · free navigation",
        "description": "Physics, Chemistry and Mathematics, each with an MCQ and a numerical-answer "
        "subsection. One synchronised start, 180 minutes, free navigation, +4/−1 marking.",
        "timing": {"timing_mode": "global", "duration_seconds": 3 * 3600, "late_entry_seconds": 30 * 60},
        "policies": {
            "navigation": {"mode": "free", "lock_on_commit": False},
            "shuffle": {"sections": False, "subsections": False, "questions": False, "options": False},
            "integrity": {"tab_switch_limit": 3, "on_exceed": "log", "debounce_ms": 1500},
            "warnings": {"halfway": True, "final_minutes": 5},
            "calculator": "none",
        },
        "sections": [
            {
                "title": subject,
                "subsections": [
                    {"title": "Section A · Single correct option"},
                    {"title": "Section B · Numerical value"},
                ],
            }
            for subject in ("Physics", "Chemistry", "Mathematics")
        ],
        "suggested_presets": {"mcq": "mcq-4-1", "numerical": "numerical-penalty"},
    },
    "gate": {
        "label": "GATE-style · mixed question types",
        "description": "General Aptitude and a technical section mixing MCQ (fractional negative "
        "marking), MSQ (no negative marking) and numerical answers. Scientific calculator.",
        "timing": {"timing_mode": "global", "duration_seconds": 3 * 3600, "late_entry_seconds": 30 * 60},
        "policies": {
            "navigation": {"mode": "free", "lock_on_commit": False},
            "shuffle": {"sections": False, "subsections": False, "questions": False, "options": False},
            "integrity": {"tab_switch_limit": 3, "on_exceed": "log", "debounce_ms": 1500},
            "warnings": {"halfway": True, "final_minutes": 5},
            "calculator": "scientific",
        },
        "sections": [{"title": "General Aptitude"}, {"title": "Technical"}],
        "suggested_presets": {"mcq": "gate-mcq-1", "msq": "msq-exact-no-penalty", "numerical": "numerical-no-penalty"},
    },
    "cat": {
        "label": "CAT-style · timed sections",
        "description": "Three sections with their own fixed 40-minute windows, taken in order. "
        "Earlier sections lock when their time ends; unused time does not carry forward.",
        "timing": {"timing_mode": "individual", "duration_seconds": 120 * 60, "sectional_timing": True},
        "policies": {
            "navigation": {"mode": "sequential_sections", "lock_on_commit": False},
            "shuffle": {"sections": False, "subsections": False, "questions": False, "options": False},
            "integrity": {"tab_switch_limit": 3, "on_exceed": "log", "debounce_ms": 1500},
            "warnings": {"halfway": True, "final_minutes": 5},
            "calculator": "basic",
        },
        "sections": [
            {"title": "Verbal Ability & Reading Comprehension", "duration_seconds": 40 * 60},
            {"title": "Data Interpretation & Logical Reasoning", "duration_seconds": 40 * 60},
            {"title": "Quantitative Ability", "duration_seconds": 40 * 60},
        ],
        "suggested_presets": {"mcq": "mcq-3-1", "numerical": "numerical-no-penalty"},
    },
    "custom": {
        "label": "Custom",
        "description": "One empty section, a 60-minute individual countdown inside an availability window.",
        "timing": {"timing_mode": "window", "duration_seconds": 60 * 60},
        "policies": {},
        "sections": [{"title": "Section 1"}],
        "suggested_presets": {},
    },
}


def template_catalogue() -> list[dict]:
    return [
        {
            "key": key,
            "label": t["label"],
            "description": t["description"],
            "section_titles": [s["title"] for s in t["sections"]],
            "suggested_presets": t["suggested_presets"],
        }
        for key, t in TEMPLATES.items()
    ]


def get_template(key: str) -> dict:
    return deepcopy(TEMPLATES.get(key) or TEMPLATES["custom"])


DEFAULT_INSTRUCTIONS = _COMMON_INSTRUCTIONS
