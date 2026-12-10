"""Minimal URLconf so API tests do not depend on other modules' URL files."""

from django.urls import include, path

urlpatterns = [path("api/admin/grading/", include("apps.grading.urls"))]
