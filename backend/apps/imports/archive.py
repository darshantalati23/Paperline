"""
Safe ZIP reader (and deterministic ZIP writer) for the Paperline format.

Threat model: the archive is attacker-controlled. The reader therefore

* never extracts to a path derived from an archive member name - the only
  bytes ever stored are *validated images*, written under a generated name
  through a *sink* (``stagestore.StagingSink``: the ``"imports"`` storage);
* enforces every size limit *before* decompressing (declared sizes, entry
  count, ratio) **and** while decompressing (reads are capped, so a lying
  header cannot inflate memory);
* accepts only an explicit allowlist of member names (see ``TEXT_NAMES`` and
  ``IMAGE_EXTENSIONS``). Everything else - executables, nested archives,
  hidden files, macOS metadata - is rejected with an explanatory message;
* rejects absolute paths, ``..``, backslashes, drive letters, NUL bytes,
  symlinks and other special files, encrypted members, duplicate names
  (case-insensitively) and unusual compression methods.

The reader reports *all* the member-level problems it finds, not only the
first, so an author can fix an archive in one pass. Problems that make the
archive unreadable as a whole (not a ZIP, too many entries, declared size too
large) abort immediately with ``ArchiveRejected``.

Layout rules (which folder may contain which file) are *not* checked here;
``validate.py`` does that on the list of accepted members.
"""

from __future__ import annotations

import hashlib
import io
import re
import stat
import unicodedata
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, Protocol

from django.conf import settings

from apps.common.errors import ApiError
from apps.questions.assets import inspect_image

# --- Allowlist -------------------------------------------------------------------

#: File names that may appear (anywhere; the layout check places them).
TEXT_NAMES = frozenset(
    {
        "exam.json",
        "presets.json",
        "instructions.md",
        "section.json",
        "subsection.json",
        "group.json",
        "question.json",
        "question.md",
        "solution.md",
        "passage.md",
    }
)
JSON_NAMES = frozenset(n for n in TEXT_NAMES if n.endswith(".json"))
IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
ASSETS_DIR = "assets"

_ARCHIVE_EXTENSIONS = frozenset(
    {".zip", ".jar", ".war", ".apk", ".7z", ".rar", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".zst", ".cab", ".iso"}
)
_EXECUTABLE_EXTENSIONS = frozenset(
    {
        ".exe", ".dll", ".com", ".scr", ".msi", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".wsf", ".sh",
        ".bash", ".zsh", ".py", ".pyc", ".pl", ".rb", ".php", ".js", ".mjs", ".cjs", ".ts", ".jsx", ".html",
        ".htm", ".svg", ".xhtml", ".lnk", ".so", ".dylib", ".bin", ".elf", ".class", ".app", ".jse", ".hta",
    }
)  # fmt: skip

# One path component: printable, no separators/reserved characters, no trailing dot or space.
_PART_RE = re.compile(r'^[^\x00-\x1f\x7f<>:"|?*\\/]{1,100}$')
_DRIVE_RE = re.compile(r"^[A-Za-z]:")
MAX_PATH_LENGTH = 300
MAX_DEPTH = 8  # exam/section/subsection/group/question/assets/file with margin
_MIN_RATIO_CHECK_BYTES = 64 * 1024  # tiny members may compress extremely well legitimately
_ALLOWED_COMPRESSION = (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)


# --- Result types ------------------------------------------------------------------


@dataclass
class Finding:
    """One validation error or warning (also used by ``validate.py``)."""

    path: str
    code: str
    message: str
    question_id: str | None = None
    field: str | None = None

    def to_dict(self) -> dict:
        data = {"path": self.path, "code": self.code, "message": self.message}
        if self.question_id:
            data["question_id"] = self.question_id
        if self.field:
            data["field"] = self.field
        return data


class ArchiveRejected(Exception):
    """The archive cannot be read at all (not a ZIP, limits exceeded)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class ImageSink(Protocol):
    """Where verified images go. ``save_image`` returns the generated object name."""

    def save_image(self, data: bytes, ext: str) -> str: ...


@dataclass
class StagedAsset:
    """A verified image written to the staging storage."""

    archive_path: str
    staged_name: str  # generated object name below the job's staging prefix
    content_type: str
    ext: str  # real extension from the decoded format
    width: int
    height: int
    size: int
    sha256: str

    def to_dict(self) -> dict:
        return {
            "archive_path": self.archive_path,
            "staged_name": self.staged_name,
            "content_type": self.content_type,
            "ext": self.ext,
            "width": self.width,
            "height": self.height,
            "size": self.size,
            "sha256": self.sha256,
        }


@dataclass
class ArchiveContents:
    texts: dict[str, str] = field(default_factory=dict)  # archive path -> decoded text
    assets: dict[str, StagedAsset] = field(default_factory=dict)  # archive path -> staged image
    errors: list[Finding] = field(default_factory=list)
    warnings: list[Finding] = field(default_factory=list)
    entry_count: int = 0
    uncompressed_bytes: int = 0


# --- Name checks ---------------------------------------------------------------------


def check_member_name(name: str) -> str | None:
    """Return a problem description for an unsafe member name, else ``None``.

    The checks are purely lexical and independent of the host OS. (Note: on
    Windows, ``zipfile`` itself turns ``\\`` into ``/`` before we see a name;
    the backslash rule matters on POSIX hosts such as the production image.)
    """
    if "\x00" in name:
        return "The name contains a NUL byte."
    if "\\" in name:
        return "Backslashes are not allowed in paths; use '/'."
    if name.startswith("/"):
        return "Absolute paths are not allowed."
    if _DRIVE_RE.match(name):
        return "Drive-letter paths are not allowed."
    if len(name) > MAX_PATH_LENGTH:
        return f"The path is longer than {MAX_PATH_LENGTH} characters."
    parts = name.rstrip("/").split("/")
    if len(parts) > MAX_DEPTH:
        return "The folder structure is nested too deeply."
    for part in parts:
        if part in ("", ".", ".."):
            return "Paths must not contain empty, '.' or '..' components."
        if not _PART_RE.match(part) or part.endswith((".", " ")):
            return f"The component '{part}' contains characters that are not allowed."
    return None


def _extension(name: str) -> str:
    return Path(name.split("/")[-1]).suffix.lower()


def _rejection_hint(name: str) -> str:
    """Explain *why* a non-allowlisted member is refused."""
    base = name.split("/")[-1]
    ext = _extension(base)
    if "__MACOSX" in name.split("/") or base == ".DS_Store" or base.startswith("._"):
        return "macOS metadata is not allowed. Re-create the ZIP without it (for example with 'zip -r -X')."
    if ext in _ARCHIVE_EXTENSIONS:
        return "Nested archives are not allowed."
    if ext in _EXECUTABLE_EXTENSIONS:
        return "Executable, script and active-content files are not allowed."
    if base.lower() in {n.lower() for n in TEXT_NAMES} and base not in TEXT_NAMES:
        return f"File names are case-sensitive; use the exact lowercase name '{base.lower()}'."
    return (
        "This file is not part of the Paperline ZIP format. Allowed: "
        + ", ".join(sorted(TEXT_NAMES))
        + " and PNG/JPEG/WebP images inside an 'assets/' folder."
    )


def classify_member(name: str) -> tuple[str, str | None]:
    """``("text"|"image"|"reject", reason)`` for a (name-validated) file member."""
    parts = name.split("/")
    base = parts[-1]
    in_assets = len(parts) >= 2 and parts[-2] == ASSETS_DIR
    if in_assets:
        ext = _extension(base)
        if ext in IMAGE_EXTENSIONS:
            return "image", None
        if ext in _ARCHIVE_EXTENSIONS or ext in _EXECUTABLE_EXTENSIONS:
            return "reject", _rejection_hint(name)
        return "reject", "Only PNG, JPEG and WebP images (.png .jpg .jpeg .webp) are allowed in 'assets/'."
    if base in TEXT_NAMES:
        return "text", None
    return "reject", _rejection_hint(name)


# --- Reader -------------------------------------------------------------------------------


def _limits() -> dict:
    return settings.PAPERLINE_LIMITS


def _read_capped(zf: zipfile.ZipFile, info: zipfile.ZipInfo, cap: int) -> bytes | None:
    """Decompress at most ``cap`` bytes; ``None`` if the member would exceed it.

    ``read(cap + 1)`` stops decompressing as soon as one byte more than allowed
    has been produced, so a zip bomb cannot allocate more than ``cap`` bytes.
    """
    with zf.open(info) as handle:
        data = handle.read(cap + 1)
    return None if len(data) > cap else data


def read_archive(fileobj: BinaryIO, sink: ImageSink) -> ArchiveContents:
    """Read and verify an uploaded archive.

    Raises ``ArchiveRejected`` for whole-archive failures. Member-level problems
    are returned in ``ArchiveContents.errors``; when there are any, the caller
    should discard what the sink stored.
    """
    limits = _limits()
    try:
        zf = zipfile.ZipFile(fileobj)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, EOFError, NotImplementedError, ValueError):
        raise ArchiveRejected("not_a_zip", "The file is not a valid ZIP archive.")

    contents = ArchiveContents()
    with zf:
        infos = zf.infolist()
        contents.entry_count = len(infos)
        if len(infos) > limits["ZIP_MAX_ENTRIES"]:
            raise ArchiveRejected(
                "too_many_entries", f"The archive has {len(infos)} entries; the limit is {limits['ZIP_MAX_ENTRIES']}."
            )
        if not infos:
            raise ArchiveRejected("empty_archive", "The archive is empty.")

        declared_total = sum(i.file_size for i in infos)
        if declared_total > limits["ZIP_MAX_UNCOMPRESSED_BYTES"]:
            raise ArchiveRejected(
                "uncompressed_too_large",
                f"The archive would expand to {declared_total // (1024 * 1024)} MB; "
                f"the limit is {limits['ZIP_MAX_UNCOMPRESSED_BYTES'] // (1024 * 1024)} MB.",
            )
        contents.uncompressed_bytes = declared_total

        seen: dict[str, str] = {}
        budget = limits["ZIP_MAX_UNCOMPRESSED_BYTES"]  # decremented by what we really read
        for info in infos:
            name = info.filename
            problem = _member_problem(info, seen)
            if problem:
                code, message = problem
                contents.errors.append(Finding(name, code, message))
                continue
            if info.is_dir():
                continue
            kind, reason = classify_member(name)
            if kind == "reject":
                contents.errors.append(Finding(name, "file_not_allowed", reason or "File not allowed."))
                continue

            cap = limits["IMAGE_MAX_BYTES"] if kind == "image" else limits["TEXT_FILE_MAX_BYTES"]
            if info.file_size > cap:
                contents.errors.append(
                    Finding(name, "file_too_large", f"The file is {info.file_size} bytes; the limit here is {cap} bytes.")
                )
                continue
            try:
                data = _read_capped(zf, info, min(cap, budget))
            except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError, OSError) as exc:
                contents.errors.append(Finding(name, "corrupt_member", f"The file cannot be decompressed ({type(exc).__name__})."))
                continue
            if data is None:
                contents.errors.append(Finding(name, "file_too_large", "The file expands beyond the allowed size."))
                continue
            if len(data) != info.file_size:
                contents.errors.append(Finding(name, "size_mismatch", "The declared and actual file sizes differ."))
                continue
            budget -= len(data)

            if kind == "text":
                _accept_text(contents, name, data)
            else:
                _accept_image(contents, name, data, sink)
    return contents


def _member_problem(info: zipfile.ZipInfo, seen: dict[str, str]) -> tuple[str, str] | None:
    """Lexical and structural checks that do not need the member's data."""
    name = info.filename
    problem = check_member_name(name)
    if problem:
        return "unsafe_path", problem
    key = unicodedata.normalize("NFC", name).lower().rstrip("/")
    if key in seen:
        return "duplicate_name", f"Duplicate entry (also '{seen[key]}'). Names are compared case-insensitively."
    seen[key] = name
    if info.flag_bits & 0x1:
        return "encrypted", "Encrypted entries are not allowed."
    mode = info.external_attr >> 16
    if mode:
        file_type = stat.S_IFMT(mode)
        if file_type == stat.S_IFLNK:
            return "symlink", "Symbolic links are not allowed."
        if file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
            return "special_file", "Only regular files and folders are allowed."
    if info.compress_type not in _ALLOWED_COMPRESSION:
        return "compression", "Only stored and deflate compression are supported."
    if info.is_dir():
        if info.file_size:
            return "bad_directory", "A folder entry must be empty."
        return None
    limits = _limits()
    if info.file_size >= _MIN_RATIO_CHECK_BYTES:
        if info.compress_size == 0 or info.file_size / info.compress_size > limits["ZIP_MAX_RATIO"]:
            return "compression_ratio", (
                f"The compression ratio exceeds {limits['ZIP_MAX_RATIO']}:1 (possible zip bomb)."
            )
    return None


def _accept_text(contents: ArchiveContents, name: str, data: bytes) -> None:
    try:
        text = data.decode("utf-8-sig")  # tolerate a BOM written by some Windows editors
    except UnicodeDecodeError:
        contents.errors.append(Finding(name, "not_utf8", "The file is not valid UTF-8 text."))
        return
    if "\x00" in text:
        contents.errors.append(Finding(name, "not_utf8", "The file contains NUL characters."))
        return
    contents.texts[name] = text.replace("\r\n", "\n").replace("\r", "\n")


def _accept_image(contents: ArchiveContents, name: str, data: bytes, sink: ImageSink) -> None:
    try:
        content_type, ext, width, height = inspect_image(data)
    except ApiError as exc:
        reason = exc.message
        detail = (exc.details or {}).get("reason") if isinstance(exc.details, dict) else None
        contents.errors.append(Finding(name, "invalid_image", reason + (f" ({detail})" if detail else "")))
        return
    declared = _extension(name).lstrip(".")
    declared = "jpg" if declared == "jpeg" else declared
    if declared != ext:
        contents.warnings.append(
            Finding(name, "extension_mismatch", f"The file name says .{declared} but the image is really {ext.upper()}.")
        )
    staged_name = sink.save_image(data, ext)
    contents.assets[name] = StagedAsset(
        archive_path=name,
        staged_name=staged_name,
        content_type=content_type,
        ext=ext,
        width=width,
        height=height,
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
    )


# --- Writer ----------------------------------------------------------------------------------

_FIXED_TIMESTAMP = (2024, 1, 1, 0, 0, 0)


def build_zip(files: dict[str, bytes | str]) -> bytes:
    """Create a ZIP in memory with deterministic timestamps and POSIX regular-file modes."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(files):
            data = files[name]
            if isinstance(data, str):
                data = data.encode("utf-8")
            info = zipfile.ZipInfo(name, date_time=_FIXED_TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (stat.S_IFREG | 0o644) << 16
            zf.writestr(info, data)
    return buffer.getvalue()
