"""Security headers, no-store policy, readiness, settings validation."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from django.conf import settings
from django.db import connection
from rest_framework.test import APIClient

from apps.accounts.models import User

pytestmark = pytest.mark.django_db
REPO = Path(settings.BASE_DIR).parent


def test_api_responses_are_never_cacheable_and_vary_on_cookie():
    client = APIClient()
    for path in ["/api/auth/me", "/api/health", "/api/auth/csrf", "/api/admin/exams"]:
        res = client.get(path)
        assert res["Cache-Control"] == "no-store, private", path
        assert "Cookie" in res["Vary"], path


def test_authenticated_and_error_api_responses_also_no_store():
    admin = User.objects.create_user(username="a", password="a-long-passphrase-42", role="admin")
    client = APIClient()
    client.force_login(admin)
    assert client.get("/api/admin/exams")["Cache-Control"] == "no-store, private"
    assert client.get("/api/admin/exams/00000000-0000-0000-0000-000000000000")["Cache-Control"] == "no-store, private"


def test_security_headers_present_on_api_and_spa_routes():
    client = APIClient()
    for path in ["/api/auth/me", "/login"]:
        res = client.get(path)
        assert res["X-Content-Type-Options"] == "nosniff"
        assert res["Referrer-Policy"] == "same-origin"
        assert res["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"
        assert res["X-Frame-Options"] == "DENY"
        csp = res["Content-Security-Policy"]
        assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp and "object-src 'none'" in csp
        assert "script-src 'self'" in csp and "'unsafe-eval'" not in csp
        assert "style-src 'self' 'unsafe-inline'" in csp  # KaTeX / React inline styles
        assert "font-src 'self' data:" in csp


def test_vercel_json_repeats_the_django_csp_and_orders_api_rewrite_first():
    config = json.loads((REPO / "vercel.json").read_text(encoding="utf-8"))
    rewrites = config["rewrites"]
    assert rewrites[0]["source"].startswith("/api/") and rewrites[0]["destination"].startswith("https://")
    assert rewrites[-1] == {"source": "/(.*)", "destination": "/index.html"}
    headers = {h["key"]: h["value"] for rule in config["headers"] for h in rule["headers"]}
    assert headers["Content-Security-Policy"] == settings.CONTENT_SECURITY_POLICY
    assert headers["X-Frame-Options"] == "DENY" and headers["Referrer-Policy"] == "same-origin"
    assert headers["Permissions-Policy"] == settings.PERMISSIONS_POLICY


def test_health_is_dependency_free_and_ready_checks_database_and_storage(settings, tmp_path):
    settings.MEDIA_ROOT = tmp_path
    client = APIClient()
    assert client.get("/api/health").json() == {"status": "ok"}
    res = client.get("/api/ready")
    assert res.status_code == 200
    assert res.json() == {"status": "ready", "checks": {"database": "ok", "storage": "ok"}}


def test_ready_reports_503_without_leaking_details(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("password=hunter2 host=db.internal")

    monkeypatch.setattr("apps.common.views.default_storage.exists", boom)
    res = APIClient().get("/api/ready")
    assert res.status_code == 503
    body = res.content.decode()
    assert "hunter2" not in body and "db.internal" not in body
    assert res.json()["checks"] == {"database": "ok", "storage": "error"}


def test_session_cookie_settings():
    assert settings.SESSION_COOKIE_HTTPONLY is True and settings.SESSION_COOKIE_SAMESITE == "Lax"
    assert settings.CSRF_COOKIE_SAMESITE == "Lax"
    assert settings.SESSION_COOKIE_AGE == 12 * 3600
    assert settings.DATA_UPLOAD_MAX_MEMORY_SIZE <= 5 * 1024 * 1024
    assert {"telemetry", "uploads"} <= set(settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"])


def _settings_probe(env: dict[str, str]) -> subprocess.CompletedProcess:
    code = "import django, os; os.environ['DJANGO_SETTINGS_MODULE']='paperline.settings'; from django.conf import settings; settings.INSTALLED_APPS; print('OK', settings.STORAGES['default']['BACKEND'])"
    base = {k: v for k, v in __import__("os").environ.items() if not k.startswith(("PAPERLINE_S3", "AWS_"))}
    return subprocess.run([sys.executable, "-c", code], cwd=settings.BASE_DIR, env={**base, **env},
                          capture_output=True, text=True)


def test_public_acls_are_refused_for_object_storage():
    bad = _settings_probe({"PAPERLINE_S3_BUCKET": "b", "PAPERLINE_S3_DEFAULT_ACL": "public-read"})
    assert bad.returncode != 0 and "ACL" in bad.stderr
    bad = _settings_probe({"PAPERLINE_S3_BUCKET": "b", "AWS_DEFAULT_ACL": "public-read"})
    assert bad.returncode != 0
    bad = _settings_probe({"PAPERLINE_S3_BUCKET": "b", "AWS_QUERYSTRING_AUTH": "0"})
    assert bad.returncode != 0


def test_private_r2_configuration_is_accepted_and_sends_no_acl():
    pytest.importorskip("storages")
    ok = _settings_probe({"PAPERLINE_S3_BUCKET": "b", "PAPERLINE_S3_ENDPOINT": "https://x.r2.cloudflarestorage.com"})
    assert ok.returncode == 0, ok.stderr
    assert "S3Storage" in ok.stdout


def test_wildcard_hosts_refused_in_production():
    out = _settings_probe({"DJANGO_DEBUG": "0", "DJANGO_SECRET_KEY": "k" * 40, "DJANGO_ALLOWED_HOSTS": "*.onrender.com"})
    assert out.returncode != 0 and "Wildcard" in out.stderr
    out = _settings_probe({"DJANGO_DEBUG": "0", "DJANGO_SECRET_KEY": "k" * 40,
                           "DJANGO_ALLOWED_HOSTS": "api.example.com",
                           "DJANGO_CSRF_TRUSTED_ORIGINS": "https://app.example.com"})
    assert out.returncode == 0, out.stderr


def test_database_cache_backend_is_selectable():
    code = "import os; os.environ['DJANGO_SETTINGS_MODULE']='paperline.settings'; from django.conf import settings; print(settings.CACHES['default']['BACKEND'])"
    import os
    out = subprocess.run([sys.executable, "-c", code], cwd=settings.BASE_DIR,
                         env={**os.environ, "PAPERLINE_CACHE": "db"}, capture_output=True, text=True)
    assert "DatabaseCache" in out.stdout
