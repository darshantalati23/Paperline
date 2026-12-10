"""Hostile and broken archives: each must end as an *invalid* job with a clear message, never a 500."""

import io
import zipfile

import pytest

from apps.imports.archive import _read_capped, check_member_name
from apps.imports.models import ImportJob

from .helpers import Q_DIR, codes, sample_files, upload, upload_files, zip_bytes, symlink_info

pytestmark = pytest.mark.django_db


def invalid(client, files=None, *, data=None, extra=None):
    resp = upload(client, data) if data is not None else upload(client, zip_bytes(files or sample_files(), extra))
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["status"] == "invalid"
    return body


def test_sample_is_valid(admin_client):
    body = upload_files(admin_client, sample_files()).json()
    assert body["status"] == "valid"
    assert body["report"]["errors"] == []


def test_not_a_zip(admin_client):
    body = invalid(admin_client, data=b"this is not a zip file at all")
    assert body["report"]["errors"][0]["code"] == "not_a_zip"


def test_path_traversal(admin_client):
    files = sample_files()
    files["../evil.txt"] = "x"
    body = invalid(admin_client, files)
    assert "unsafe_path" in codes(body["report"]["errors"])


def test_absolute_path(admin_client):
    files = sample_files()
    files["/etc/passwd"] = "x"
    assert "unsafe_path" in codes(invalid(admin_client, files)["report"]["errors"])


def test_drive_letter_path(admin_client):
    files = sample_files()
    files["C:/Windows/evil.txt"] = "x"
    assert "unsafe_path" in codes(invalid(admin_client, files)["report"]["errors"])


@pytest.mark.parametrize(
    "name",
    ["a\\b.txt", "..\\x", "a\x00b", "a//b", "./a", "a/../b", "C:x", "/abs", "dir/ trailing ", "x" * 400],
)
def test_member_name_rules(name):
    assert check_member_name(name) is not None


def test_symlink_rejected(admin_client):
    body = invalid(admin_client, extra=[(symlink_info("01-physics/link"), b"/etc/passwd")])
    assert "symlink" in codes(body["report"]["errors"])


def test_encrypted_flag_rejected(admin_client):
    """Set the 'encrypted' bit in the central directory entry of one member."""
    data = bytearray(zip_bytes(sample_files()))
    name = b"01-physics/section.json"
    start = data.index(b"PK\x01\x02")
    while start != -1:
        name_len = int.from_bytes(data[start + 28 : start + 30], "little")
        if bytes(data[start + 46 : start + 46 + name_len]) == name:
            data[start + 8] |= 0x01
            break
        start = data.find(b"PK\x01\x02", start + 4)
    body = invalid(admin_client, data=bytes(data))
    assert "encrypted" in codes(body["report"]["errors"])


def test_nested_archive_rejected(admin_client):
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w") as zf:
        zf.writestr("a.txt", "x")
    files = sample_files()
    files[f"{Q_DIR}/assets/inner.zip"] = inner.getvalue()
    body = invalid(admin_client, files)
    messages = " ".join(e["message"] for e in body["report"]["errors"])
    assert "Nested archives" in messages


@pytest.mark.parametrize("name", ["setup.exe", "run.sh", "payload.js", "page.html", "logo.svg", "macro.ps1"])
def test_executable_content_rejected(admin_client, name):
    files = sample_files()
    files[f"{Q_DIR}/{name}"] = b"MZ evil"
    body = invalid(admin_client, files)
    assert any(e["code"] == "file_not_allowed" and name in e["path"] for e in body["report"]["errors"])


def test_unknown_file_rejected(admin_client):
    files = sample_files()
    files["notes.txt"] = "hello"
    files[f"{Q_DIR}/Passage.md"] = "wrong case"
    body = invalid(admin_client, files)
    errors = {e["path"]: e for e in body["report"]["errors"]}
    assert errors["notes.txt"]["code"] == "file_not_allowed"
    assert "case-sensitive" in errors[f"{Q_DIR}/Passage.md"]["message"]


def test_non_image_extension_in_assets_rejected(admin_client):
    files = sample_files()
    files[f"{Q_DIR}/assets/doc.pdf"] = b"%PDF"
    body = invalid(admin_client, files)
    assert any("assets" in e["message"] and e["code"] == "file_not_allowed" for e in body["report"]["errors"])


def test_zip_bomb_ratio_rejected(admin_client):
    files = sample_files()
    files[f"{Q_DIR}/solution.md"] = "0" * (400 * 1024)  # compresses ~1000:1
    body = invalid(admin_client, files)
    assert "compression_ratio" in codes(body["report"]["errors"])


def test_oversized_text_file_rejected(admin_client):
    import os

    files = sample_files()
    files[f"{Q_DIR}/solution.md"] = os.urandom(300 * 1024).hex()  # incompressible, > 512 KB
    body = invalid(admin_client, files)
    assert "file_too_large" in codes(body["report"]["errors"])


def test_total_uncompressed_limit(admin_client, settings):
    settings.PAPERLINE_LIMITS = {**settings.PAPERLINE_LIMITS, "ZIP_MAX_UNCOMPRESSED_BYTES": 10_000}
    body = invalid(admin_client)
    assert body["report"]["errors"][0]["code"] == "uncompressed_too_large"


def test_too_many_entries(admin_client, settings):
    settings.PAPERLINE_LIMITS = {**settings.PAPERLINE_LIMITS, "ZIP_MAX_ENTRIES": 5}
    body = invalid(admin_client)
    assert body["report"]["errors"][0]["code"] == "too_many_entries"


def test_upload_larger_than_limit_is_413(admin_client, settings):
    settings.PAPERLINE_LIMITS = {**settings.PAPERLINE_LIMITS, "ZIP_MAX_BYTES": 1000}
    resp = upload(admin_client, zip_bytes(sample_files()))
    assert resp.status_code == 413
    assert resp.json()["error"]["code"] == "payload_too_large"
    assert ImportJob.objects.count() == 0


def test_streamed_read_is_capped():
    """A member that expands beyond the cap is cut off, whatever its header claims."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("big.md", b"0" * 5_000_000)
    with zipfile.ZipFile(io.BytesIO(buffer.getvalue())) as zf:
        assert _read_capped(zf, zf.getinfo("big.md"), 1000) is None
        assert len(_read_capped(zf, zf.getinfo("big.md"), 5_000_000)) == 5_000_000


def test_duplicate_entry_names_rejected(admin_client):
    body = invalid(admin_client, extra=[(zipfile.ZipInfo("exam.json"), b"{}")])
    assert "duplicate_name" in codes(body["report"]["errors"])


def test_case_insensitive_duplicates_rejected(admin_client):
    files = sample_files()
    files["EXAM.JSON"] = "{}"
    assert "duplicate_name" in codes(invalid(admin_client, files)["report"]["errors"])


def test_non_utf8_json_rejected(admin_client):
    files = sample_files()
    files[f"{Q_DIR}/question.md"] = b"caf\xe9 \xff\xfe"
    assert "not_utf8" in codes(invalid(admin_client, files)["report"]["errors"])


def test_image_that_is_not_an_image(admin_client):
    files = sample_files()
    files[f"{Q_DIR}/assets/vt-graph.png"] = b"<html>definitely not a png</html>"
    body = invalid(admin_client, files)
    err = next(e for e in body["report"]["errors"] if e["code"] == "invalid_image")
    assert err["path"].endswith("assets/vt-graph.png")


def test_image_with_wrong_extension_warns(admin_client):
    files = sample_files()
    png = files[f"{Q_DIR}/assets/vt-graph.png"]
    del files[f"{Q_DIR}/assets/vt-graph.png"]
    files[f"{Q_DIR}/assets/vt-graph.jpg"] = png
    files[f"{Q_DIR}/question.md"] = files[f"{Q_DIR}/question.md"].replace("vt-graph.png", "vt-graph.jpg")
    body = upload_files(admin_client, files).json()
    assert body["status"] == "valid"
    assert "extension_mismatch" in codes(body["report"]["warnings"])


def test_invalid_job_keeps_no_staging_files(admin_client, settings):
    files = sample_files()
    files["notes.txt"] = "x"
    invalid(admin_client, files)
    root = settings.IMPORT_STAGING_ROOT
    assert not root.exists() or not any(p.is_file() or p.name != "jobs" for p in root.rglob("*"))  # no staged files or job folders left
