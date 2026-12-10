"""
Image upload validation and storage.

Only PNG, JPEG and WebP are accepted. The declared filename/extension and the
client's Content-Type are ignored: the real format is determined by decoding
the bytes with Pillow, which also rejects truncated or malformed files and
"decompression bomb" images above the configured pixel limit.
"""

from __future__ import annotations

import hashlib
import io
import uuid

from django.conf import settings
from django.core.files.base import ContentFile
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


def store_image(data: bytes, original_name: str, uploaded_by=None) -> Asset:
    """Validate and persist an image, re-using an identical existing upload by hash."""
    content_type, ext, width, height = inspect_image(data)
    digest = hashlib.sha256(data).hexdigest()
    existing = Asset.objects.filter(sha256=digest, size=len(data)).first()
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
    asset.save()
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
