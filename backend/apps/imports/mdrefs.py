"""
Image references in Markdown, in both directions.

* In a ZIP, an image is referenced *relative to its folder*:
  ``![alt](assets/fig1.png)``.
* In the database it is ``![alt](asset:<uuid>)`` (see ``apps.common.markdown_refs``).

Only the standard Markdown image syntax ``![alt](target "optional title")``
(optionally with ``<target>``) is recognised - the same syntax the front end
renders. Raw HTML never renders, so ``<img>`` tags cannot smuggle references.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from typing import Any

IMAGE_RE = re.compile(r"(!\[[^\]]*\]\(\s*<?)([^)\s>]+)(>?(?:\s+\"[^\"]*\")?\s*\))")


def image_targets(text: str) -> list[str]:
    """All image targets in ``text`` in order of appearance."""
    return [m.group(2) for m in IMAGE_RE.finditer(text or "")]


def rewrite_image_targets(text: str, mapping: Callable[[str], str | None]) -> str:
    """Replace image targets using ``mapping`` (return ``None`` to leave one unchanged)."""

    def _sub(match: re.Match) -> str:
        new = mapping(match.group(2))
        return match.group(0) if new is None else f"{match.group(1)}{new}{match.group(3)}"

    return IMAGE_RE.sub(_sub, text or "")


def walk_strings(obj: Any) -> Iterable[str]:
    """Every string *value* inside a JSON-like structure (dict keys are not yielded)."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for value in obj.values():
            yield from walk_strings(value)
    elif isinstance(obj, (list, tuple)):
        for value in obj:
            yield from walk_strings(value)


def map_strings(obj: Any, fn: Callable[[str], str]) -> Any:
    """Deep copy of a JSON-like structure with ``fn`` applied to every string value."""
    if isinstance(obj, str):
        return fn(obj)
    if isinstance(obj, dict):
        return {k: map_strings(v, fn) for k, v in obj.items()}
    if isinstance(obj, list):
        return [map_strings(v, fn) for v in obj]
    return obj
