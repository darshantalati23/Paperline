"""
Format versions of the Paperline ZIP.

* ``1.1`` is the current format (what the exporter writes).
* ``1.0`` archives are read by migrating each parsed JSON document to 1.1 *in
  memory* (``migrate_document``); the archive itself is never modified.
* An unknown **major** version (``2.x``) is rejected with a clear message: this
  server cannot know what changed. A newer **minor** (``1.2``) is accepted with a
  warning, and any unknown field is then reported as usual.

Migration 1.0 -> 1.1
--------------------
Format 1.1 only *adds* optional keys, so every valid 1.0 document is already a
valid 1.1 document apart from two spellings:

* ``exam.json``: ``format_version`` becomes ``"1.1"``.
* ``section.json`` / ``subsection.json``: the V1 boolean switch
  ``settings: {"questions": false}`` (opt out of question shuffling) becomes
  ``policies: {"shuffle": false}``; other ``settings`` keys are kept.
"""

from __future__ import annotations

import copy
from typing import Any

from .schemas import FORMAT_VERSION, SUPPORTED_MAJOR


def parse_version(value: Any) -> tuple[int, int] | None:
    if not isinstance(value, str):
        return None
    major, dot, minor = value.partition(".")
    if not dot or not major.isdigit() or not minor.isdigit():
        return None
    return int(major), int(minor)


def check_version(value: Any) -> tuple[str, str] | None:
    """``None`` when the version is readable, else ``(code, message)`` for the report."""
    parsed = parse_version(value)
    if parsed is None:
        return "invalid_version", f"format_version must look like '1.1', not {value!r}."
    if parsed[0] != SUPPORTED_MAJOR:
        return (
            "unsupported_version",
            f"format_version {value} is not supported: this Paperline reads format {SUPPORTED_MAJOR}.x "
            f"(current {FORMAT_VERSION}). Archives of major version {parsed[0]} need a newer Paperline.",
        )
    return None


def is_legacy(value: Any) -> bool:
    """True for archives older than the current format (they are migrated while reading)."""
    parsed = parse_version(value)
    return parsed is not None and parsed[0] == SUPPORTED_MAJOR and parsed < parse_version(FORMAT_VERSION)


def migrate_exam_1_0(raw: dict) -> dict:
    out = copy.deepcopy(raw)
    out["format_version"] = FORMAT_VERSION
    return out


def migrate_node_1_0(raw: dict) -> dict:
    out = copy.deepcopy(raw)
    settings = out.get("settings")
    if isinstance(settings, dict) and "questions" in settings:
        legacy = settings.pop("questions")
        policies = out.get("policies")
        if not isinstance(policies, dict):
            policies = {}
        policies.setdefault("shuffle", legacy)
        out["policies"] = policies
        if not settings:
            del out["settings"]
    return out


def migrate_question_1_0(raw: dict) -> dict:
    return copy.deepcopy(raw)  # 1.1 only adds optional question keys


_MIGRATIONS = {
    "exam": migrate_exam_1_0,
    "section": migrate_node_1_0,
    "subsection": migrate_node_1_0,
    "question": migrate_question_1_0,
}


def migrate_document(kind: str, raw: dict, from_version: str) -> dict:
    """Return ``raw`` migrated to the current format (a copy; ``kind``: exam|section|subsection|question|...)."""
    if not is_legacy(from_version):
        return raw
    return _MIGRATIONS.get(kind, copy.deepcopy)(raw)
