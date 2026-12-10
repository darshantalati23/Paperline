"""
Asset references inside Markdown.

Question, option, passage and solution Markdown refer to uploaded images with
the URI scheme ``asset:<uuid>``, for example::

    ![Free-body diagram](asset:6f1c2c9e-0f0e-4c1e-9a55-0d6b1d0e7a11)

The backend never renders Markdown to HTML. It only needs to *find* asset
references (to build per-version asset access indexes and for ZIP export).
The frontend renders Markdown with raw HTML disabled and rewrites ``asset:``
URLs to the permission-checked ``/api/assets/<uuid>`` endpoint.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterable

ASSET_REF_RE = re.compile(r"asset:([0-9a-fA-F-]{36})")


def find_asset_ids(*texts: str | None) -> list[str]:
    """Return the distinct, valid asset UUIDs referenced in the given Markdown texts."""
    seen: dict[str, None] = {}
    for text in texts:
        if not text:
            continue
        for match in ASSET_REF_RE.finditer(text):
            raw = match.group(1).lower()
            try:
                uuid.UUID(raw)
            except ValueError:
                continue
            seen.setdefault(raw, None)
    return list(seen)


def replace_asset_refs(text: str, mapping: dict[str, str]) -> str:
    """Replace ``asset:<id>`` references using ``mapping`` (id -> replacement URI)."""

    def _sub(match: re.Match) -> str:
        key = match.group(1).lower()
        return mapping.get(key, match.group(0))

    return ASSET_REF_RE.sub(_sub, text or "")


def iter_markdown_fields(obj) -> Iterable[str]:
    """Yield every string found anywhere inside a JSON-like structure."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for value in obj.values():
            yield from iter_markdown_fields(value)
    elif isinstance(obj, (list, tuple)):
        for value in obj:
            yield from iter_markdown_fields(value)
