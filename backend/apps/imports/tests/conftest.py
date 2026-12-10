"""Shared fixtures for the ZIP interchange tests."""

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient


@pytest.fixture(autouse=True)
def isolated_storage(settings, tmp_path):
    """Keep staged files and stored assets out of the real media / staging directories."""
    settings.IMPORT_STAGING_ROOT = tmp_path / "staging"
    settings.MEDIA_ROOT = tmp_path / "media"
    # Staging goes through the "imports" storage alias (see apps.imports.stagestore).
    settings.STORAGES = {
        **settings.STORAGES,
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "imports": {"BACKEND": "django.core.files.storage.FileSystemStorage", "OPTIONS": {"location": str(tmp_path / "staging")}},
    }
    return tmp_path


@pytest.fixture
def admin_user(db):
    return get_user_model().objects.create_user(username="setter", role="admin")


@pytest.fixture
def student_user(db):
    return get_user_model().objects.create_user(username="pupil", role="student")


@pytest.fixture
def admin_client(admin_user):
    client = APIClient()
    client.force_login(admin_user)
    return client


@pytest.fixture
def student_client(student_user):
    client = APIClient()
    client.force_login(student_user)
    return client


@pytest.fixture
def anon_client():
    return APIClient()
