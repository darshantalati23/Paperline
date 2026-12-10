"""
Content fingerprints for duplicate detection.

Two questions have the same fingerprint when their *student-visible content*
matches after normalisation: type, question text and the set of option / item
texts. Normalisation is deliberately forgiving - case, whitespace, Markdown
emphasis/heading/list markers and punctuation-only differences are ignored -
because the common duplicates are re-typed or re-imported copies of the same
question. The answer key, solution and grading preset are *not* part of the
fingerprint (a duplicate with a different key is still a duplicate).
"""

from __future__ import annotations

import hashlib
import re
import unicodedata

from apps.common.markdown_refs import find_asset_ids

_IMAGE_RE = re.compile(r"!\[[^\]]*\]\(\s*<?asset:([0-9a-fA-F-]{36})>?[^)]*\)")
_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_MARKUP_RE = re.compile(r"[*_`~#>|\\]+")
_LIST_MARKER_RE = re.compile(r"(?m)^\s*(?:[-+*]|\d+[.)])\s+")
_SPACE_RE = re.compile(r"\s+")
_ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍⁠﻿"))


def normalise_text(text: str | None) -> str:
    """Whitespace-, case- and Markdown-marker-insensitive form of a text."""
    value = unicodedata.normalize("NFKC", text or "").translate(_ZERO_WIDTH)
    value = _IMAGE_RE.sub(lambda m: f" [img:{m.group(1).lower()}] ", value)
    value = _LINK_RE.sub(r"\1", value)
    value = _LIST_MARKER_RE.sub("", value)
    value = _MARKUP_RE.sub(" ", value)
    return _SPACE_RE.sub(" ", value).strip().lower()


def _definition_texts(definition) -> list[str]:
    """Normalised option/item/field texts of a definition, order-insensitive."""
    out: list[str] = []

    def walk(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key in ("content_md", "label", "unit") and isinstance(value, str):
                    out.append(normalise_text(value))
                else:
                    walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(definition or {})
    return sorted(t for t in out if t)


def fingerprint_question(question) -> str:
    text = normalise_text(question.content_md)
    options = _definition_texts(question.definition)
    group = str(question.group_id) if question.group_id else ""
    if not text and not options:
        return ""  # nothing to compare yet (an empty draft is not a duplicate of another empty draft)
    payload = "\x1f".join([question.type or "", group, text, *options])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def question_has_image(question) -> bool:
    if find_asset_ids(question.content_md):
        return True
    return _definition_has_image(question.definition)


def _definition_has_image(node) -> bool:
    if isinstance(node, str):
        return bool(find_asset_ids(node))
    if isinstance(node, dict):
        return any(_definition_has_image(v) for v in node.values())
    if isinstance(node, list):
        return any(_definition_has_image(v) for v in node)
    return False
