#!/usr/bin/env python3
"""
Standalone validator for Paperline exam ZIP archives (format 1.0 and 1.1).

Pure Python (standard library). If the optional ``jsonschema`` package is
installed it is used for the JSON documents, otherwise a small built-in checker
that understands the subset of JSON Schema the Paperline schemas use. Pillow, if
installed, additionally decodes the images. No Django, no database, no network.

    python tools/paperline_zip_validator.py my-exam.zip
    python tools/paperline_zip_validator.py my-exam.zip --json
    python tools/paperline_zip_validator.py my-exam.zip --schemas path/to/docs/schemas

Exit status: 0 = no errors (warnings may exist), 1 = errors, 2 = usage problem.

What it checks (mirrors the server's upload validation):

* archive safety: allowlisted file names, no absolute / ``..`` / backslash paths,
  symlinks, encrypted or nested archives, executable or hidden files, duplicate
  names (case-insensitive), compression ratio and size limits, UTF-8 text;
* images: real PNG / JPEG / WebP content (magic bytes; fully decoded when Pillow
  is available), extension / content mismatch;
* layout: marker files (section.json, subsection.json, group.json, question.json),
  allowed nesting, required companion files (question.md, passage.md);
* every JSON document against ``docs/schemas/*.schema.json`` (format 1.0 documents
  are migrated to 1.1 in memory first);
* references: ids unique per kind, ``order`` unique among siblings, presets defined
  in ``presets.json``, image references resolve inside the owning folder, unused
  images, node policies (pool size, response limit) and ``variant_key`` use.

What it does NOT check: **grading semantics**. Whether an answer key is consistent
with a question's definition for its type, whether a preset exists in your
Paperline installation or fits the question type, numeric rule values, preset
parameters and MSQ rule sets are validated only by Paperline itself on upload
(or ``manage.py validate_paper_zip``). A light structural check of option / item
ids is done here, but a clean report from this tool is *not* a guarantee that the
upload will be accepted.
"""

from __future__ import annotations

import argparse
import json
import re
import stat
import sys
import unicodedata
import zipfile
import zlib
from pathlib import Path, PurePosixPath

SUPPORTED_VERSIONS = ("1.0", "1.1")
CURRENT_VERSION = "1.1"

# Defaults equal to the server's PAPERLINE_LIMITS defaults; override on the command line.
LIMITS = {
    "zip_bytes": 25 * 1024 * 1024,
    "uncompressed_bytes": 120 * 1024 * 1024,
    "entries": 2000,
    "ratio": 100,
    "text_bytes": 512 * 1024,
    "image_bytes": 4 * 1024 * 1024,
}

TEXT_NAMES = {
    "exam.json", "presets.json", "instructions.md", "section.json", "subsection.json",
    "group.json", "question.json", "question.md", "solution.md", "passage.md",
}  # fmt: skip
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
ARCHIVE_EXTENSIONS = {".zip", ".jar", ".war", ".apk", ".7z", ".rar", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".zst", ".cab", ".iso"}
EXECUTABLE_EXTENSIONS = {
    ".exe", ".dll", ".com", ".scr", ".msi", ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".vbe", ".wsf", ".sh", ".bash",
    ".zsh", ".py", ".pyc", ".pl", ".rb", ".php", ".js", ".mjs", ".cjs", ".ts", ".jsx", ".html", ".htm", ".svg",
    ".xhtml", ".lnk", ".so", ".dylib", ".bin", ".elf", ".class", ".app", ".jse", ".hta",
}  # fmt: skip
ROOT_FILES = {"exam.json", "presets.json", "instructions.md"}
FOLDER_FILES = {
    "section": {"section.json", "instructions.md"},
    "subsection": {"subsection.json", "instructions.md"},
    "group": {"group.json", "passage.md"},
    "question": {"question.json", "question.md", "solution.md"},
}
MARKERS = {"section.json": "section", "subsection.json": "subsection", "group.json": "group", "question.json": "question"}
ALLOWED_PARENTS = {
    "section": {"root"},
    "subsection": {"section"},
    "group": {"section", "subsection"},
    "question": {"section", "subsection", "group"},
}
SCHEMA_FOR = {
    "exam.json": "exam",
    "presets.json": "presets",
    "section.json": "section",
    "subsection.json": "subsection",
    "group.json": "group",
    "question.json": "question",
}
MAX_PATH = 300
MAX_DEPTH = 8
_PART_RE = re.compile(r'^[^\x00-\x1f\x7f<>:"|?*\\/]{1,100}$')
_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_PREFIX_RE = re.compile(r"^(\d+)(?:[-_. ]|$)")
_EXTERNAL_RE = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.-]*:|//)")
_IMAGE_RE = re.compile(r"(!\[[^\]]*\]\(\s*<?)([^)\s>]+)(>?(?:\s+\"[^\"]*\")?\s*\))")


class Report:
    def __init__(self) -> None:
        self.errors: list[dict] = []
        self.warnings: list[dict] = []

    def err(self, path: str, code: str, message: str, qid: str | None = None) -> None:
        self.errors.append(_finding(path, code, message, qid))

    def warn(self, path: str, code: str, message: str, qid: str | None = None) -> None:
        self.warnings.append(_finding(path, code, message, qid))


def _finding(path: str, code: str, message: str, qid: str | None) -> dict:
    out = {"path": path, "code": code, "message": message}
    if qid:
        out["question_id"] = qid
    return out


# --- JSON Schema (subset) -----------------------------------------------------------------------------


def _type_ok(value, expected: str) -> bool:
    if expected == "object":
        return isinstance(value, dict)
    if expected == "array":
        return isinstance(value, list)
    if expected == "string":
        return isinstance(value, str)
    if expected == "boolean":
        return isinstance(value, bool)
    if expected == "integer":
        return (isinstance(value, int) and not isinstance(value, bool)) or (isinstance(value, float) and value.is_integer())
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "null":
        return value is None
    return True


class MiniSchema:
    """Validates the JSON Schema subset the Paperline schemas use (used when ``jsonschema`` is not installed)."""

    def __init__(self, root: dict):
        self.root = root

    def errors(self, instance, schema=None, path: str = "") -> list[tuple[str, str]]:
        schema = self.root if schema is None else schema
        out: list[tuple[str, str]] = []
        if "$ref" in schema:
            ref = schema["$ref"]
            target = self.root
            for part in ref.lstrip("#/").split("/"):
                target = target[part]
            return self.errors(instance, target, path)
        if "anyOf" in schema:
            options = [self.errors(instance, sub, path) for sub in schema["anyOf"]]
            if not any(not o for o in options):
                best = min(options, key=len)
                return best or [(path, "does not match any allowed shape")]
            return []
        if "const" in schema and instance != schema["const"]:
            out.append((path, f"must be {schema['const']!r}"))
        if "enum" in schema and instance not in schema["enum"]:
            out.append((path, "must be one of " + ", ".join(repr(v) for v in schema["enum"])))
        expected = schema.get("type")
        if expected is not None:
            types = expected if isinstance(expected, list) else [expected]
            if not any(_type_ok(instance, t) for t in types):
                return out + [(path, f"must be of type {'/'.join(types)}")]
        if isinstance(instance, str):
            if "minLength" in schema and len(instance) < schema["minLength"]:
                out.append((path, f"must have at least {schema['minLength']} character(s)"))
            if "maxLength" in schema and len(instance) > schema["maxLength"]:
                out.append((path, f"must have at most {schema['maxLength']} characters"))
            if "pattern" in schema and not re.search(schema["pattern"], instance):
                out.append((path, f"does not match the required pattern {schema['pattern']}"))
            if schema.get("format") == "date-time" and not re.match(r"^\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d(\.\d+)?)?(Z|[+-]\d\d:?\d\d)$", instance):
                out.append((path, "must be an ISO 8601 date-time with a UTC offset"))
        if isinstance(instance, (int, float)) and not isinstance(instance, bool):
            if "minimum" in schema and instance < schema["minimum"]:
                out.append((path, f"must be at least {schema['minimum']}"))
            if "maximum" in schema and instance > schema["maximum"]:
                out.append((path, f"must be at most {schema['maximum']}"))
            if "exclusiveMinimum" in schema and instance <= schema["exclusiveMinimum"]:
                out.append((path, f"must be greater than {schema['exclusiveMinimum']}"))
            if "exclusiveMaximum" in schema and instance >= schema["exclusiveMaximum"]:
                out.append((path, f"must be less than {schema['exclusiveMaximum']}"))
        if isinstance(instance, list):
            if "maxItems" in schema and len(instance) > schema["maxItems"]:
                out.append((path, f"must have at most {schema['maxItems']} items"))
            if "minItems" in schema and len(instance) < schema["minItems"]:
                out.append((path, f"must have at least {schema['minItems']} item(s)"))
            if "items" in schema:
                for i, item in enumerate(instance):
                    out += self.errors(item, schema["items"], f"{path}[{i}]")
        if isinstance(instance, dict):
            props = schema.get("properties", {})
            for key in schema.get("required", []):
                if key not in instance:
                    out.append((f"{path}.{key}" if path else key, "required field is missing"))
            for key, value in instance.items():
                where = f"{path}.{key}" if path else key
                if key in props:
                    out += self.errors(value, props[key], where)
                elif schema.get("additionalProperties") is False:
                    out.append((where, "unknown field"))
                elif isinstance(schema.get("additionalProperties"), dict):
                    out += self.errors(value, schema["additionalProperties"], where)
        return out


class SchemaSet:
    def __init__(self, directory: Path | None):
        self.schemas: dict[str, dict] = {}
        self.engine = "none"
        if directory is not None and directory.is_dir():
            for name in set(SCHEMA_FOR.values()):
                path = directory / f"{name}.schema.json"
                if path.is_file():
                    self.schemas[name] = json.loads(path.read_text(encoding="utf-8"))
        try:
            import jsonschema  # type: ignore

            self._jsonschema = jsonschema
            self.engine = "jsonschema"
        except ImportError:
            self._jsonschema = None
            self.engine = "built-in" if self.schemas else "none"

    def errors(self, kind: str, instance) -> list[tuple[str, str]]:
        schema = self.schemas.get(kind)
        if schema is None:
            return []
        if self._jsonschema is not None:
            validator = self._jsonschema.Draft202012Validator(schema)
            out = []
            for e in sorted(validator.iter_errors(instance), key=lambda e: list(e.absolute_path)):
                loc = ""
                for part in e.absolute_path:
                    loc += f"[{part}]" if isinstance(part, int) else (f".{part}" if loc else str(part))
                msg = e.message
                if e.validator == "additionalProperties":
                    msg = "unknown field"
                    extra = re.findall(r"'([^']+)'", e.message)
                    if extra:
                        loc = f"{loc}.{extra[0]}" if loc else extra[0]
                out.append((loc, msg))
            return out
        return MiniSchema(schema).errors(instance)


# --- Archive reading ---------------------------------------------------------------------------------------


def check_member_name(name: str) -> str | None:
    if "\x00" in name:
        return "The name contains a NUL byte."
    if "\\" in name:
        return "Backslashes are not allowed in paths; use '/'."
    if name.startswith("/"):
        return "Absolute paths are not allowed."
    if _DRIVE_RE.match(name):
        return "Drive-letter paths are not allowed."
    if len(name) > MAX_PATH:
        return f"The path is longer than {MAX_PATH} characters."
    parts = name.rstrip("/").split("/")
    if len(parts) > MAX_DEPTH:
        return "The folder structure is nested too deeply."
    for part in parts:
        if part in ("", ".", ".."):
            return "Paths must not contain empty, '.' or '..' components."
        if not _PART_RE.match(part) or part.endswith((".", " ")):
            return f"The component '{part}' contains characters that are not allowed."
    return None


def classify(name: str) -> tuple[str, str | None]:
    parts = name.split("/")
    base = parts[-1]
    ext = PurePosixPath(base).suffix.lower()
    if len(parts) >= 2 and parts[-2] == "assets":
        if ext in IMAGE_EXTENSIONS:
            return "image", None
        return "reject", "Only PNG, JPEG and WebP images (.png .jpg .jpeg .webp) are allowed in 'assets/'."
    if base in TEXT_NAMES:
        return "text", None
    if "__MACOSX" in parts or base == ".DS_Store" or base.startswith("._"):
        return "reject", "macOS metadata is not allowed. Re-create the ZIP without it (for example with 'zip -r -X')."
    if ext in ARCHIVE_EXTENSIONS:
        return "reject", "Nested archives are not allowed."
    if ext in EXECUTABLE_EXTENSIONS:
        return "reject", "Executable, script and active-content files are not allowed."
    if base.lower() in {n.lower() for n in TEXT_NAMES}:
        return "reject", f"File names are case-sensitive; use the exact lowercase name '{base.lower()}'."
    return "reject", "This file is not part of the Paperline ZIP format. Allowed: " + ", ".join(sorted(TEXT_NAMES)) + " and images in an 'assets/' folder."


def sniff_image(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    return None


class Archive:
    def __init__(self) -> None:
        self.texts: dict[str, str] = {}
        self.images: dict[str, bytes] = {}


def read_archive(path: Path, report: Report) -> Archive | None:
    size = path.stat().st_size
    if size > LIMITS["zip_bytes"]:
        report.err(path.name, "payload_too_large", f"The archive is larger than {LIMITS['zip_bytes'] // (1024 * 1024)} MB.")
        return None
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError, EOFError, NotImplementedError, ValueError):
        report.err(path.name, "not_a_zip", "The file is not a valid ZIP archive.")
        return None
    out = Archive()
    with zf:
        infos = zf.infolist()
        if not infos:
            report.err(path.name, "empty_archive", "The archive is empty.")
            return None
        if len(infos) > LIMITS["entries"]:
            report.err(path.name, "too_many_entries", f"The archive has {len(infos)} entries; the limit is {LIMITS['entries']}.")
            return None
        declared = sum(i.file_size for i in infos)
        if declared > LIMITS["uncompressed_bytes"]:
            report.err(path.name, "uncompressed_too_large", f"The archive would expand to {declared // (1024 * 1024)} MB; the limit is {LIMITS['uncompressed_bytes'] // (1024 * 1024)} MB.")
            return None
        seen: dict[str, str] = {}
        for info in infos:
            name = info.filename
            problem = member_problem(info, seen)
            if problem:
                report.err(name, *problem)
                continue
            if info.is_dir():
                continue
            kind, reason = classify(name)
            if kind == "reject":
                report.err(name, "file_not_allowed", reason or "File not allowed.")
                continue
            cap = LIMITS["image_bytes"] if kind == "image" else LIMITS["text_bytes"]
            if info.file_size > cap:
                report.err(name, "file_too_large", f"The file is {info.file_size} bytes; the limit here is {cap} bytes.")
                continue
            try:
                with zf.open(info) as handle:
                    data = handle.read(cap + 1)
            except (zipfile.BadZipFile, zlib.error, EOFError, RuntimeError, NotImplementedError, OSError) as exc:
                report.err(name, "corrupt_member", f"The file cannot be decompressed ({type(exc).__name__}).")
                continue
            if len(data) > cap:
                report.err(name, "file_too_large", "The file expands beyond the allowed size.")
                continue
            if len(data) != info.file_size:
                report.err(name, "size_mismatch", "The declared and actual file sizes differ.")
                continue
            if kind == "text":
                try:
                    text = data.decode("utf-8-sig")
                except UnicodeDecodeError:
                    report.err(name, "not_utf8", "The file is not valid UTF-8 text.")
                    continue
                if "\x00" in text:
                    report.err(name, "not_utf8", "The file contains NUL characters.")
                    continue
                out.texts[name] = text.replace("\r\n", "\n").replace("\r", "\n")
            else:
                check_image(name, data, report)
                out.images[name] = data
    return out


def member_problem(info: zipfile.ZipInfo, seen: dict[str, str]) -> tuple[str, str] | None:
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
        kind = stat.S_IFMT(mode)
        if kind == stat.S_IFLNK:
            return "symlink", "Symbolic links are not allowed."
        if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
            return "special_file", "Only regular files and folders are allowed."
    if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
        return "compression", "Only stored and deflate compression are supported."
    if info.is_dir():
        return ("bad_directory", "A folder entry must be empty.") if info.file_size else None
    if info.file_size >= 64 * 1024 and (info.compress_size == 0 or info.file_size / info.compress_size > LIMITS["ratio"]):
        return "compression_ratio", f"The compression ratio exceeds {LIMITS['ratio']}:1 (possible zip bomb)."
    return None


def check_image(name: str, data: bytes, report: Report) -> None:
    real = sniff_image(data)
    if real is None:
        report.err(name, "invalid_image", "The file is not a valid PNG, JPEG or WebP image.")
        return
    try:  # optional deep check
        import io

        from PIL import Image  # type: ignore

        with Image.open(io.BytesIO(data)) as im:
            im.load()
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001 - any decoding failure means a broken image
        report.err(name, "invalid_image", f"The image cannot be decoded ({type(exc).__name__}).")
        return
    declared = PurePosixPath(name).suffix.lower().lstrip(".")
    declared = "jpg" if declared == "jpeg" else declared
    if declared != real:
        report.warn(name, "extension_mismatch", f"The file name says .{declared} but the image is really {real.upper()}.")


# --- Content ---------------------------------------------------------------------------------------------------


def strict_json(text: str):
    def hook(pairs):
        seen = {}
        for key, value in pairs:
            if key in seen:
                raise ValueError(f"duplicate key '{key}'")
            seen[key] = value
        return seen

    return json.loads(text, object_pairs_hook=hook)


def strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings(v)


def image_targets(text: str) -> list[str]:
    return [m.group(2) for m in _IMAGE_RE.finditer(text or "")]


def migrate_node_1_0(raw: dict) -> dict:
    out = json.loads(json.dumps(raw))
    settings = out.get("settings")
    if isinstance(settings, dict) and "questions" in settings:
        legacy = settings.pop("questions")
        policies = out.get("policies") if isinstance(out.get("policies"), dict) else {}
        policies.setdefault("shuffle", legacy)
        out["policies"] = policies
        if not settings:
            del out["settings"]
    return out


class Validator:
    def __init__(self, archive: Archive, schemas: SchemaSet, report: Report):
        self.a, self.schemas, self.r = archive, schemas, report
        self.version = CURRENT_VERSION
        self.folders: dict[str, dict] = {}
        self.docs: dict[str, dict] = {}
        self.library_refs: dict[str, list[str]] = {}
        self.summary = {"sections": 0, "subsections": 0, "groups": 0, "questions": 0, "assets": len(archive.images)}

    # -- JSON -------------------------------------------------------------------------------------
    def load(self, path: str, kind: str, qid: str | None = None) -> dict | None:
        text = self.a.texts.get(path)
        if text is None:
            return None
        try:
            raw = strict_json(text)
        except (json.JSONDecodeError, ValueError, RecursionError) as exc:
            where = f" (line {exc.lineno}, column {exc.colno})" if isinstance(exc, json.JSONDecodeError) else ""
            self.r.err(path, "invalid_json", f"Malformed JSON{where}: {str(exc)[:160]}", qid)
            return None
        if not isinstance(raw, dict):
            self.r.err(path, "invalid_json", "The file must contain a JSON object.", qid)
            return None
        if self.version == "1.0" and kind in ("section", "subsection"):
            raw = migrate_node_1_0(raw)
        if kind == "exam" and self.version == "1.0":
            raw = {**raw, "format_version": CURRENT_VERSION}
        for loc, msg in self.schemas.errors(kind, raw):
            self.r.err(path, "schema_invalid", f"{loc}: {msg}" if loc else msg, qid or (raw.get("id") if isinstance(raw.get("id"), str) else None))
        return raw

    # -- run -----------------------------------------------------------------------------------------
    def run(self) -> None:
        self.build_folders()
        exam = self.check_exam()
        if exam is False:
            return
        presets = self.check_presets()
        ids: dict[str, dict[str, str]] = {k: {} for k in ("section", "subsection", "group", "question")}
        siblings: dict[tuple[str, str], dict[int, str]] = {}
        questions: dict[str, dict] = {}
        nodes: dict[str, dict] = {}
        used_presets: set[str] = set()

        def register(kind: str, doc: dict, path: str, group_key: str) -> None:
            ident = doc.get("id")
            if isinstance(ident, str):
                if ident in ids[kind]:
                    self.r.err(path, "duplicate_id", f"The {kind} id '{ident}' is already used by '{ids[kind][ident]}'.")
                else:
                    ids[kind][ident] = path
            order = doc.get("order")
            if isinstance(order, int):
                bucket = siblings.setdefault((group_key, "q" if kind in ("question", "group") and group_key.startswith("entries") else kind), {})
                if order in bucket:
                    self.r.err(path, "duplicate_order", f"order {order} is also used by '{bucket[order]}'; orders must be unique among siblings.")
                else:
                    bucket[order] = path
            m = _PREFIX_RE.match(path.rsplit("/", 1)[-1])
            if m and isinstance(order, int) and int(m.group(1)) != order:
                self.r.warn(path, "folder_order_mismatch", f"Folder number {int(m.group(1))} differs from order {order}; the 'order' field is authoritative.")

        for path, folder in sorted(self.folders.items(), key=lambda kv: (kv[0].count("/"), kv[0])):
            kind = folder["kind"]
            doc = self.load(f"{path}/{kind}.json", kind)
            folder["doc"] = doc
            if doc is None:
                continue
            parent = folder["parent"]
            if kind in ("section", "subsection"):
                register(kind, doc, path, "sections" if kind == "section" else f"subs:{parent}")
                nodes[path] = {"doc": doc, "path": path, "questions": 0, "kind": kind, "parent": parent}
                self.summary["sections" if kind == "section" else "subsections"] += 1
                self.check_instructions(folder)
            elif kind == "group":
                register(kind, doc, path, f"entries:{parent}")
                self.summary["groups"] += 1
                self.check_group(folder)
            else:
                container = parent if parent in nodes else self.folders.get(parent, {}).get("parent", "")
                key = f"entries:{parent}" if parent in nodes else f"members:{parent}"
                register(kind, doc, path, key)
                self.summary["questions"] += 1
                self.check_question(folder, doc, presets, used_presets)
                if container in nodes:
                    nodes[container]["questions"] += 1
                if isinstance(doc.get("id"), str):
                    questions[doc["id"]] = {"doc": doc, "path": path, "node": container}
        for ref, users in sorted(self.library_refs.items()):
            shown = ", ".join(users[:3]) + (f" and {len(users) - 3} more" if len(users) > 3 else "")
            self.r.warn("presets.json", "preset_not_in_archive", f"preset '{ref}' (used by {shown}) is not defined in presets.json; it must exist in the Paperline preset library (not checked here).")
        for ref in presets:
            if ref not in used_presets:
                self.r.warn("presets.json", "unused_preset", f"Preset {ref} is defined but no question uses it; it will not be imported.")
        if not any(n["kind"] == "section" for n in nodes.values()):
            self.r.err("", "no_sections", "The archive contains no section folder (with a section.json).")
        self.check_empty(nodes)
        self.check_policies(nodes, questions)

    # -- layout --------------------------------------------------------------------------------------
    def build_folders(self) -> None:
        by_dir: dict[str, dict] = {}

        def folder_for(path: str) -> dict:
            return by_dir.setdefault(path, {"path": path, "kind": "", "parent": path.rpartition("/")[0], "files": {}, "assets": {}})

        for path in self.a.texts:
            directory, _, name = path.rpartition("/")
            if directory == "":
                if name not in ROOT_FILES:
                    self.r.err(path, "misplaced_file", f"'{name}' must be inside a section, subsection, group or question folder.")
                continue
            folder_for(directory)["files"][name] = path
        for path in self.a.images:
            parts = path.split("/")
            owner = "/".join(parts[:-2])
            if not owner:
                self.r.err(path, "misplaced_file", "'assets/' must be inside a question or passage-group folder.")
                continue
            folder_for(owner)["assets"][parts[-1]] = path
        for directory in list(by_dir):
            parent = directory.rpartition("/")[0]
            while parent:
                folder_for(parent)
                parent = parent.rpartition("/")[0]
        for path, folder in by_dir.items():
            markers = [MARKERS[n] for n in folder["files"] if n in MARKERS]
            if len(markers) != 1:
                if not markers:
                    self.r.err(path, "missing_marker", "Folder has none of section.json, subsection.json, group.json or question.json.")
                else:
                    self.r.err(path, "ambiguous_folder", f"Folder contains several marker files ({', '.join(sorted(markers))}).")
                continue
            folder["kind"] = markers[0]
            for name, member in folder["files"].items():
                if name not in FOLDER_FILES[folder["kind"]]:
                    self.r.err(member, "misplaced_file", f"'{name}' is not allowed in a {folder['kind']} folder.")
            if folder["assets"] and folder["kind"] not in ("question", "group"):
                self.r.err(path, "assets_not_allowed", f"A {folder['kind']} folder cannot have images; put 'assets/' in a question or passage-group folder.")
        for path, folder in by_dir.items():
            if folder["kind"]:
                parent_kind = "root" if not folder["parent"] else (by_dir[folder["parent"]]["kind"] or "invalid")
                if parent_kind not in ALLOWED_PARENTS[folder["kind"]]:
                    self.r.err(path, "invalid_nesting", f"A {folder['kind']} folder cannot be inside a {parent_kind} folder.")
                    continue
                self.folders[path] = folder
        changed = True
        while changed:
            changed = False
            for path in list(self.folders):
                parent = self.folders[path]["parent"]
                if parent and parent not in self.folders:
                    del self.folders[path]
                    changed = True

    # -- exam / presets ----------------------------------------------------------------------------------
    def check_exam(self):
        if "exam.json" not in self.a.texts:
            self.r.err("exam.json", "missing_file", "exam.json is required at the root of the archive.")
            return None
        try:
            raw = strict_json(self.a.texts["exam.json"])
        except (json.JSONDecodeError, ValueError, RecursionError) as exc:
            self.r.err("exam.json", "invalid_json", f"Malformed JSON: {str(exc)[:160]}")
            return None
        if not isinstance(raw, dict):
            self.r.err("exam.json", "invalid_json", "The file must contain a JSON object.")
            return None
        declared = raw.get("format_version")
        m = re.match(r"^(\d+)\.(\d+)$", declared) if isinstance(declared, str) else None
        if not m:
            self.r.err("exam.json", "invalid_version", f"format_version must look like '1.1', not {declared!r}.")
            return False
        if m.group(1) != "1":
            self.r.err("exam.json", "unsupported_version", f"format_version {declared} is not supported: this validator reads format 1.x (current {CURRENT_VERSION}).")
            return False
        self.version = declared
        if declared == "1.0":
            self.r.warn("exam.json", "migrated_from_older_version", f"format_version 1.0 is converted to {CURRENT_VERSION} while reading; the archive itself is unchanged.")
        elif declared != CURRENT_VERSION:
            self.r.warn("exam.json", "newer_minor_version", f"format_version {declared} is newer than {CURRENT_VERSION}; unknown features may be ignored.")
        doc = self.load("exam.json", "exam")
        if doc is not None and doc.get("format") != "paperline-exam":
            self.r.err("exam.json", "unsupported_format", "format must be 'paperline-exam'.")
        if "instructions.md" in self.a.texts and image_targets(self.a.texts["instructions.md"]):
            self.r.err("instructions.md", "image_not_supported", "Images are only supported in question, solution and passage text, not here.")
        return doc

    def check_presets(self) -> set[str]:
        refs: set[str] = set()
        if "presets.json" not in self.a.texts:
            return refs
        doc = self.load("presets.json", "presets")
        for i, entry in enumerate((doc or {}).get("presets", [])):
            if not isinstance(entry, dict) or not {"key", "version"} <= set(entry):
                continue
            ref = f"{entry['key']}@{entry['version']}"
            if ref in refs:
                self.r.err("presets.json", "duplicate_preset", f"presets[{i}]: preset {ref} is defined twice.")
            refs.add(ref)
        return refs

    def check_instructions(self, folder: dict) -> None:
        member = folder["files"].get("instructions.md")
        if member and image_targets(self.a.texts[member]):
            self.r.err(member, "image_not_supported", "Images are only supported in question, solution and passage text, not here.")

    # -- groups / questions -----------------------------------------------------------------------------------
    def check_group(self, folder: dict) -> None:
        member = folder["files"].get("passage.md")
        if member is None:
            self.r.err(f"{folder['path']}/passage.md", "missing_file", "A passage group needs passage.md.")
            text = ""
        else:
            text = self.a.texts[member]
            if not text.strip():
                self.r.err(member, "empty_passage", "passage.md is empty.")
        used = self.check_images(folder, [("passage.md", text)], None)
        self.warn_unused(folder, used, None)

    def check_question(self, folder: dict, doc: dict, presets: set[str], used_presets: set[str]) -> None:
        qid = doc.get("id") if isinstance(doc.get("id"), str) else None
        path = folder["path"]
        md = folder["files"].get("question.md")
        if md is None:
            self.r.err(f"{path}/question.md", "missing_file", "question.md (the question text) is required.", qid)
            content = ""
        else:
            content = self.a.texts[md]
            if not content.strip():
                self.r.err(md, "empty_content", "question.md is empty.", qid)
        sol = folder["files"].get("solution.md")
        solution = self.a.texts[sol] if sol else ""
        if not sol:
            self.r.warn(f"{path}/solution.md", "missing_solution", "solution.md is missing; students will have no detailed solution after release.", qid)
        ref = doc.get("preset")
        if isinstance(ref, str):
            used_presets.add(ref)
            if ref not in presets:
                self.library_refs.setdefault(ref, []).append(qid or path)
        self.light_key_check(doc, f"{path}/question.json", qid)
        if (doc.get("generated_by") == "ai" or doc.get("source") == "ai_import") and doc.get("verification_status") == "verified":
            self.r.warn(f"{path}/question.json", "ai_verified_ignored", "AI generated content cannot be imported as verified; it will be unverified.", qid)
        content_docs = [("question.md", content), ("question.json", json.dumps(doc.get("definition", {}), ensure_ascii=False))]
        used = self.check_images(folder, content_docs, qid, definition=doc.get("definition"))
        used_sol = self.check_images(folder, [("solution.md", solution)], qid) if solution else set()
        self.warn_unused(folder, used | used_sol, qid)

    def check_images(self, folder: dict, docs: list[tuple[str, str]], qid: str | None, definition=None) -> set[str]:
        used: set[str] = set()
        texts: list[tuple[str, str]] = []
        for where, text in docs:
            if where == "question.json":
                texts += [("question.json", s) for s in strings(definition or {})]
            else:
                texts.append((where, text))
        for where, text in texts:
            for target in image_targets(text):
                loc = f"{folder['path']}/{where}"
                if target.startswith("assets/") and "/" not in target[len("assets/"):] and target != "assets/":
                    name = target[len("assets/"):]
                    if name in folder["assets"]:
                        used.add(name)
                    else:
                        self.r.err(loc, "missing_asset", f"{target} is referenced but '{folder['path']}/{target}' is not in the archive.", qid)
                elif target.startswith("asset:"):
                    self.r.err(loc, "asset_scheme", f"'{target}' is an internal reference; reference images as assets/<file> instead.", qid)
                elif _EXTERNAL_RE.match(target):
                    self.r.err(loc, "external_image", f"External image '{target[:80]}' is not allowed; add the image to assets/ and reference it as assets/<file>.", qid)
                else:
                    self.r.err(loc, "bad_image_ref", f"Image reference '{target[:80]}' is not of the form assets/<file>.", qid)
        return used

    def warn_unused(self, folder: dict, used: set[str], qid: str | None) -> None:
        for name, path in sorted(folder["assets"].items()):
            if name not in used:
                self.r.warn(path, "unused_asset", f"assets/{name} is not referenced by any Markdown in this folder.", qid)

    def light_key_check(self, doc: dict, path: str, qid: str | None) -> None:
        """Structural id checks only - NOT grading semantics (see the module docstring)."""
        qtype, definition, key = doc.get("type"), doc.get("definition"), doc.get("answer_key")
        if not isinstance(definition, dict) or not isinstance(key, dict):
            return

        def ids(field: str) -> list[str]:
            items = definition.get(field)
            return [i.get("id") for i in items if isinstance(i, dict) and isinstance(i.get("id"), str)] if isinstance(items, list) else []

        def dup(field: str) -> None:
            seen = ids(field)
            if len(seen) != len(set(seen)):
                self.r.err(path, "duplicate_item_id", f"definition.{field}: item ids must be unique.", qid)

        if qtype in ("mcq", "msq"):
            dup("options")
            correct = key.get("correct")
            if isinstance(correct, list):
                unknown = [c for c in correct if c not in ids("options")]
                if unknown:
                    self.r.err(path, "unknown_option", f"answer_key.correct names option id(s) that do not exist: {', '.join(map(str, unknown))}.", qid)
        elif qtype == "matching":
            dup("left")
            dup("right")
            pairs = key.get("pairs")
            if isinstance(pairs, dict):
                bad = [k for k in pairs if k not in ids("left")] + [v for v in pairs.values() if v not in ids("right")]
                if bad:
                    self.r.err(path, "unknown_item", f"answer_key.pairs names item id(s) that do not exist: {', '.join(map(str, bad))}.", qid)
        elif qtype == "ordering":
            dup("items")
            order = key.get("order")
            if isinstance(order, list) and sorted(map(str, order)) != sorted(ids("items")):
                self.r.err(path, "order_not_permutation", "answer_key.order must list every item id exactly once.", qid)

    # -- cross checks ---------------------------------------------------------------------------------------------
    def check_empty(self, nodes: dict[str, dict]) -> None:
        for group_path, folder in self.folders.items():
            if folder["kind"] == "group" and not any(f["parent"] == group_path and f["kind"] == "question" for f in self.folders.values()):
                self.r.warn(group_path, "empty_group", "This passage group has no questions; it will not be imported.")

    def check_policies(self, nodes: dict[str, dict], questions: dict[str, dict]) -> None:
        pooled: set[str] = set()
        for path, node in nodes.items():
            policies = (node["doc"].get("policies") or {}) if isinstance(node["doc"].get("policies"), dict) else {}
            total = node["questions"]
            if node["kind"] == "section":
                total += sum(n["questions"] for n in nodes.values() if n["parent"] == path)
            pool = policies.get("pool")
            if isinstance(pool, dict):
                pooled.add(path)
                if isinstance(pool.get("draw"), int) and pool["draw"] > total:
                    self.r.warn(path, "pool_draw_exceeds_questions", f"pool.draw is {pool['draw']} but the node has only {total} question(s).")
            limit = policies.get("response_limit")
            if isinstance(limit, dict) and isinstance(limit.get("count"), int) and limit["count"] > total:
                self.r.warn(path, "response_limit_exceeds_questions", f"response_limit.count is {limit['count']} but the node has only {total} question(s).")
        by_key: dict[tuple[str, str], list[str]] = {}
        for qid, q in questions.items():
            key = q["doc"].get("variant_key")
            if isinstance(key, str) and key:
                by_key.setdefault((q["node"], key), []).append(qid)
        for (node_path, key), members in by_key.items():
            section_path = node_path if nodes.get(node_path, {}).get("kind") == "section" else nodes.get(node_path, {}).get("parent", "")
            if node_path not in pooled and section_path not in pooled:
                self.r.warn(node_path, "variant_without_pool", f"variant_key '{key}' is used but its section has no pool policy; variants only take effect in a pool.", members[0])
            if len(members) == 1:
                self.r.warn(node_path, "single_variant", f"variant_key '{key}' is used by only one question, so it has no alternatives.", members[0])


# --- CLI --------------------------------------------------------------------------------------------------------


def validate_file(path: Path, schemas_dir: Path | None) -> dict:
    report = Report()
    schemas = SchemaSet(schemas_dir)
    archive = read_archive(path, report)
    summary: dict = {}
    if archive is not None:
        validator = Validator(archive, schemas, report)
        validator.run()
        summary = validator.summary
    return {
        "valid": not report.errors,
        "file": path.name,
        "schema_engine": schemas.engine,
        "summary": summary,
        "errors": report.errors,
        "warnings": report.warnings,
        "note": "Grading semantics (answer keys vs. definitions, preset fit, numeric rules, MSQ rule sets) are NOT validated here; "
        "Paperline validates them on upload.",
    }


def default_schemas_dir() -> Path | None:
    here = Path(__file__).resolve().parent
    for candidate in (here.parent / "docs" / "schemas", here / "schemas", Path.cwd() / "docs" / "schemas"):
        if candidate.is_dir():
            return candidate
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a Paperline exam ZIP (format 1.0 / 1.1) without Django.")
    parser.add_argument("zip", help="Path of the .zip file")
    parser.add_argument("--schemas", help="Folder with the *.schema.json files (default: <repo>/docs/schemas)")
    parser.add_argument("--json", action="store_true", help="Print the report as JSON")
    parser.add_argument("--strict", action="store_true", help="Treat warnings as errors for the exit status")
    parser.add_argument("--max-zip-mb", type=int, help="Archive size limit (default 25)")
    args = parser.parse_args(argv)
    path = Path(args.zip)
    if not path.is_file():
        print(f"error: {path} is not a file", file=sys.stderr)
        return 2
    if args.max_zip_mb:
        LIMITS["zip_bytes"] = args.max_zip_mb * 1024 * 1024
    schemas_dir = Path(args.schemas) if args.schemas else default_schemas_dir()
    result = validate_file(path, schemas_dir)
    if schemas_dir is None or result["schema_engine"] == "none":
        result["warnings"].insert(0, {"path": "", "code": "schemas_not_found", "message": "docs/schemas was not found; JSON documents were not checked against the schemas (pass --schemas)."})
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        s = result["summary"]
        print(f"{path.name}: {len(result['errors'])} error(s), {len(result['warnings'])} warning(s)  [schemas: {result['schema_engine']}]")
        if s:
            print(f"  {s['sections']} section(s), {s['subsections']} subsection(s), {s['groups']} group(s), {s['questions']} question(s), {s['assets']} image(s)")
        for label, items in (("ERROR", result["errors"]), ("WARNING", result["warnings"])):
            for item in items:
                who = f" [{item['question_id']}]" if item.get("question_id") else ""
                print(f"  {label} {item['path']}{who}: {item['code']}: {item['message']}")
        print("Note: " + result["note"])
        print("RESULT: " + ("VALID (structure)" if result["valid"] else "INVALID"))
    failed = bool(result["errors"]) or (args.strict and bool(result["warnings"]))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
