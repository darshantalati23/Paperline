"""
URL map. The API is namespaced by audience so that student-facing and
administrator-facing response schemas never mix:

    /api/auth/...      authentication (accounts)
    /api/student/...   student catalogue, attempts, results       (student role)
    /api/admin/...     authoring, presets, imports, monitoring     (admin role)
    /api/assets/<id>   permission-checked private image delivery
    /api/health        liveness probe (no dependencies)
    /api/ready         readiness probe (database + private storage)

Every other path serves the single-page application (same origin).
"""

from django.contrib import admin
from django.urls import include, path, re_path

from apps.common.views import health, ready

from .spa import spa_index


urlpatterns = [
    path("django-admin/", admin.site.urls),
    path("api/health", health),
    path("api/ready", ready),
    path("api/auth/", include("apps.accounts.urls")),
    # Administrator API (each module owns distinct sub-paths)
    path("api/admin/grading/", include("apps.grading.urls")),
    path("api/admin/imports/", include("apps.imports.urls")),
    path("api/admin/", include("apps.questions.urls_admin")),
    path("api/admin/", include("apps.exams.urls_admin")),
    path("api/admin/", include("apps.attempts.urls_admin")),
    path("api/admin/", include("apps.results.urls_admin")),
    path("api/admin/analytics/", include("apps.analytics.urls_admin")),
    # Student API
    path("api/student/", include("apps.attempts.urls_student")),
    path("api/student/", include("apps.results.urls_student")),
    path("api/student/analytics/", include("apps.analytics.urls_student")),
    path("api/student/learning/", include("apps.learning.urls_student")),
    # Private assets
    path("api/assets/", include("apps.questions.urls_assets")),
    # Single-page application for everything else (but never for /api/ or /static/)
    re_path(r"^(?!api/|static/|django-admin/).*$", spa_index),
]
