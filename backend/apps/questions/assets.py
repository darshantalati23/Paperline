"""
Image upload validation and storage.

Only PNG, JPEG and WebP are accepted. The declared filename/extension and the
client's Content-Type are ignored: the real format is determined by decoding
the bytes with Pillow, which also rejects truncated or malformed files and
"decompression bomb" images above the configured pixel limit.
"""

from __future__ import annotations

import contextvars
import hashlib
import io
import uuid
from contextlib import contextmanager

from django.conf import settings
from django.core.files.base import ContentFile
from django.db import connection
from PIL import Image, UnidentifiedImageError

from apps.common.errors import validation_error

from .models import Asset

ALLOWED_FORMATS = {"PNG": ("image/png", "png"), "JPEG": ("image/jpeg", "jpg"), "WEBP": ("image/webp", "webp")}


def inspect_image(data: bytes) -> tuple[str, str, int, int]:
    """Return (content_type, extension, width, height) or raise a validation error."""
    limits = settings.PAPERLINE_LIMITS
    if len(data) > limits["IMAGE_MAX_BYTES"]:
        raise validation_error(
            f"Image is larger than {limits['IMAGE_MAX_BYTES'] // (1024 * 1024)} MB.", {"code": "image_too_large"}
        )
    if not data:
        raise validation_error("The uploaded file is empty.")
    Image.MAX_IMAGE_PIXELS = limits["IMAGE_MAX_PIXELS"]
    try:
        with Image.open(io.BytesIO(data)) as probe:
            fmt = probe.format
            width, height = probe.size
            probe.verify()  # structural check; image must be reopened to be used further
        with Image.open(io.BytesIO(data)) as full:
            full.load()  # fully decode to catch truncated payloads
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError) as exc:
        raise validation_error("The file is not a valid PNG, JPEG or WebP image.", {"reason": str(exc)[:200]})
    if fmt not in ALLOWED_FORMATS:
        raise validation_error(f"Unsupported image format {fmt}. Use PNG, JPEG or WebP.")
    if width * height > limits["IMAGE_MAX_PIXELS"]:
        raise validation_error("Image dimensions are too large.")
    content_type, ext = ALLOWED_FORMATS[fmt]
    return content_type, ext, width, height


class WrittenFiles:
    """Files newly written to storage while a transaction runs, so a rollback can remove them."""

    def __init__(self) -> None:
        self.files: list[tuple[object, str]] = []  # (storage, name)

    def add(self, storage, name: str) -> None:
        self.files.append((storage, name))

    def discard_all(self) -> int:
        removed = 0
        for storage, name in self.files:
            try:
                storage.delete(name)
                removed += 1
            except Exception:  # best effort; the cleanup command catches leftovers
                pass
        self.files.clear()
        return removed


_tracker: contextvars.ContextVar[WrittenFiles | None] = contextvars.ContextVar("asset_file_tracker", default=None)


@contextmanager
def track_written_files():
    """Collect the files ``store_image`` creates inside the block.

    Use around a database transaction that stores images::

        with track_written_files() as written:
            try:
                with transaction.atomic(): ...
            except BaseException:
                written.discard_all()
                raise
    """
    tracker = WrittenFiles()
    token = _tracker.set(tracker)
    try:
        yield tracker
    finally:
        _tracker.reset(token)


def store_image(data: bytes, original_name: str, uploaded_by=None) -> Asset:
    """Validate and persist an image, re-using an identical existing upload by hash."""
    content_type, ext, width, height = inspect_image(data)
    digest = hashlib.sha256(data).hexdigest()
    existing = Asset.objects.filter(sha256=digest, size=len(data))
    if connection.in_atomic_block:
        # Hold a row lock until the surrounding transaction ends so the orphan
        # cleanup (which skips locked rows) cannot delete the file under us.
        existing = existing.select_for_update()
    existing = existing.first()
    if existing:
        return existing
    asset = Asset(
        original_name=(original_name or "")[:255],
        content_type=content_type,
        size=len(data),
        width=width,
        height=height,
        sha256=digest,
        uploaded_by=uploaded_by if getattr(uploaded_by, "is_authenticated", False) else None,
    )
    # Random stored filename: never derived from user input.
    asset.file.save(f"{uuid.uuid4().hex}.{ext}", ContentFile(data), save=False)
    tracker = _tracker.get()
    if tracker is not None:
        tracker.add(asset.file.storage, asset.file.name)
    try:
        asset.save()
    except BaseException:
        asset.file.storage.delete(asset.file.name)  # never leave a file without a row
        raise
    return asset


def serialize_asset(asset: Asset) -> dict:
    return {
        "id": str(asset.id),
        "url": f"/api/assets/{asset.id}",
        "markdown": f"![{asset.original_name or 'image'}](asset:{asset.id})",
        "original_name": asset.original_name,
        "content_type": asset.content_type,
        "size": asset.size,
        "width": asset.width,
        "height": asset.height,
    }
