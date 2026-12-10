"""Operational endpoints: liveness and readiness probes."""

from __future__ import annotations

import logging

from django.core.files.storage import default_storage
from django.db import connection
from django.http import JsonResponse

log = logging.getLogger(__name__)


def health(request):
    """Liveness: the process answers. Never touches the database."""
    return JsonResponse({"status": "ok"})


def ready(request):
    """Readiness: database reachable and the private file store usable.

    Failure details are logged, never returned (no hostnames or secrets).
    """
    checks: dict[str, str] = {}
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        checks["database"] = "ok"
    except Exception:  # noqa: BLE001 - report as not ready
        log.exception("readiness: database check failed")
        checks["database"] = "error"
    try:
        default_storage.exists(".paperline-ready")
        checks["storage"] = "ok"
    except Exception:  # noqa: BLE001
        log.exception("readiness: storage check failed")
        checks["storage"] = "error"
    ok = all(v == "ok" for v in checks.values())
    return JsonResponse({"status": "ready" if ok else "unavailable", "checks": checks}, status=200 if ok else 503)
