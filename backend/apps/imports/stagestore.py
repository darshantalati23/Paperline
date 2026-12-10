"""
Object storage for staged import files.

Validated images of an uploaded archive wait here until the import is
committed or discarded. Everything goes through the ``"imports"`` storage alias
(``django.core.files.storage.storages["imports"]``) - never the filesystem
directly - so hosted deployments keep staged files in the private bucket and
they survive restarts and multiple instances.

Layout: ``jobs/<48 hex chars>/<32 hex chars>.<ext>``. The prefix is random and
independent of the job id (staged objects are unguessable); object names are
generated, never derived from archive member names. ``ImportJob.staging_dir``
stores the prefix (legacy rows stored an absolute directory below
``IMPORT_STAGING_ROOT``; ``normalise_prefix`` and migration 0002 convert them).
"""

from __future__ import annotations

import re
import secrets
import uuid
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.files.storage import storages

ALIAS = "imports"
ROOT = "jobs/"
_PREFIX_RE = re.compile(r"^(?:jobs/[0-9a-f]{48}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})/$")
_NAME_RE = re.compile(r"^[0-9a-f]{32}\.(?:png|jpg|webp)$")


def storage():
    return storages[ALIAS]


def new_prefix() -> str:
    return f"{ROOT}{secrets.token_hex(24)}/"


def normalise_prefix(stored: str | None) -> str | None:
    """A valid storage prefix for ``ImportJob.staging_dir``, or ``None`` when it is empty or not trustworthy."""
    value = (stored or "").strip()
    if not value:
        return None
    if _PREFIX_RE.match(value):
        return value
    # Legacy: an absolute directory inside the old staging root.
    try:
        path = Path(value).resolve()
        rel = path.relative_to(Path(settings.IMPORT_STAGING_ROOT).resolve())
    except (OSError, ValueError):
        return None
    candidate = rel.as_posix().rstrip("/") + "/"
    return candidate if _PREFIX_RE.match(candidate) else None


class StagingSink:
    """Receives the verified images of an archive while it is read."""

    def __init__(self, prefix: str | None = None):
        self.prefix = prefix or new_prefix()
        self.names: list[str] = []

    def save_image(self, data: bytes, ext: str) -> str:
        wanted = f"{self.prefix}{uuid.uuid4().hex}.{ext}"
        stored = storage().save(wanted, ContentFile(data))
        name = stored[len(self.prefix) :] if stored.startswith(self.prefix) else stored.rsplit("/", 1)[-1]
        self.names.append(name)
        return name

    def discard(self) -> None:
        delete_prefix(self.prefix)
        self.names.clear()


class NullSink:
    """Validation-only sink (``validate_paper_zip``): nothing is stored."""

    prefix = ""

    def __init__(self) -> None:
        self.names: list[str] = []

    def save_image(self, data: bytes, ext: str) -> str:
        name = f"{len(self.names):032x}.{ext}"
        self.names.append(name)
        return name

    def discard(self) -> None:
        self.names.clear()


def read_object(prefix: str, name: str) -> bytes:
    """Bytes of one staged object (``OSError`` when it is gone). ``name`` must be a plain generated name."""
    if not _PREFIX_RE.match(prefix) or not _NAME_RE.match(name):
        raise OSError("not a staged object name")
    with storage().open(prefix + name, "rb") as handle:
        return handle.read()


def list_objects(prefix: str) -> list[str]:
    try:
        _dirs, files = storage().listdir(prefix)
    except (FileNotFoundError, NotADirectoryError):
        return []
    return sorted(files)


def delete_prefix(prefix: str | None) -> int:
    """Delete every object below a staging prefix (idempotent). Returns how many objects were removed."""
    if not prefix or not _PREFIX_RE.match(prefix):
        return 0
    store = storage()
    removed = 0
    for name in list_objects(prefix):
        try:
            store.delete(prefix + name)
            removed += 1
        except OSError:
            pass
    try:
        store.delete(prefix.rstrip("/"))  # removes the (now empty) directory on filesystem storage
    except (OSError, ValueError):
        pass
    return removed


def list_prefixes() -> list[str]:
    """Every job prefix currently present in the staging storage (new layout and legacy uuid folders)."""
    store = storage()
    found: list[str] = []
    try:
        dirs, _ = store.listdir(ROOT)
        found += [f"{ROOT}{d}/" for d in dirs]
    except (FileNotFoundError, NotADirectoryError):
        pass
    try:
        dirs, _ = store.listdir("")
        found += [f"{d}/" for d in dirs if _PREFIX_RE.match(f"{d}/")]
    except (FileNotFoundError, NotADirectoryError):
        pass
    return [p for p in found if _PREFIX_RE.match(p)]


def prefix_modified_at(prefix: str):
    """Most recent modification time of the objects below a prefix, or ``None`` if unknown/empty."""
    store = storage()
    times = []
    for name in list_objects(prefix):
        try:
            times.append(store.get_modified_time(prefix + name))
        except (NotImplementedError, OSError):
            return None
    if not times:
        try:
            return store.get_modified_time(prefix.rstrip("/"))
        except (NotImplementedError, OSError):
            return None
    return max(times)
