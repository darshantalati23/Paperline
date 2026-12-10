"""Helpers that build archives in memory for the tests (plain ``zipfile``, not the production writer)."""

from __future__ import annotations

import copy
import io
import json
import stat
import warnings
import zipfile

from django.core.files.uploadedfile import SimpleUploadedFile

from apps.imports.sample import build_sample_files

BASE = "/api/admin/imports"

Q_DIR = "01-physics/001-velocity-time-graph"  # a question directly under a section in the sample
CHOICE_DIR = "01-physics/01-choice"


_SAMPLE_CACHE: dict | None = None


def sample_files() -> dict:
    """A fresh, mutable copy of the sample archive's files (path -> str | bytes).

    Drawing the images takes a moment, so the build is done once per test run.
    """
    global _SAMPLE_CACHE
    if _SAMPLE_CACHE is None:
        _SAMPLE_CACHE = build_sample_files()
    return copy.deepcopy(_SAMPLE_CACHE)


def zip_bytes(files: dict, extra_infos: list[tuple[zipfile.ZipInfo, bytes]] | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data if isinstance(data, bytes) else data.encode("utf-8"))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # duplicate names are the point of some tests
            for info, data in extra_infos or []:
                zf.writestr(info, data)
    return buffer.getvalue()


def symlink_info(name: str) -> zipfile.ZipInfo:
    info = zipfile.ZipInfo(name)
    info.external_attr = (stat.S_IFLNK | 0o777) << 16
    return info


def upload(client, data: bytes, name: str = "exam.zip"):
    return client.post(f"{BASE}/upload", {"file": SimpleUploadedFile(name, data, content_type="application/zip")}, format="multipart")


def upload_files(client, files: dict):
    return upload(client, zip_bytes(files))


def codes(report_list: list[dict]) -> set[str]:
    return {item["code"] for item in report_list}


def load(files: dict, path: str) -> dict:
    return json.loads(files[path])


def dump(files: dict, path: str, data: dict) -> None:
    files[path] = json.dumps(data, indent=2)


def commit(client, job_id, **payload):
    return client.post(f"{BASE}/jobs/{job_id}/commit", payload, format="json")
