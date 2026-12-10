"""Authentication, registration and role-escalation tests."""

from __future__ import annotations

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import Role, User

pytestmark = pytest.mark.django_db


def csrf_client() -> APIClient:
    """A client that enforces CSRF exactly like a browser would."""
    client = APIClient(enforce_csrf_checks=True)
    client.get("/api/auth/csrf")
    return client


def test_register_always_creates_a_student_even_if_role_is_sent():
    client = csrf_client()
    token = client.cookies["csrftoken"].value
    res = client.post(
        "/api/auth/register",
        {"email": "Mallory@Example.com", "password": "a-long-passphrase-42", "role": "admin", "is_staff": True},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert res.status_code == 201, res.content
    user = User.objects.get(email="mallory@example.com")
    assert user.role == Role.STUDENT
    assert not user.is_staff and not user.is_superuser
    assert res.json()["role"] == "student"


def test_login_requires_csrf_token():
    User.objects.create_user(username="asha", password="a-long-passphrase-42")
    client = APIClient(enforce_csrf_checks=True)
    res = client.post("/api/auth/login", {"username": "asha", "password": "a-long-passphrase-42"}, format="json")
    assert res.status_code == 403


def test_login_logout_and_me():
    User.objects.create_user(username="asha", password="a-long-passphrase-42", display_name="Asha")
    client = csrf_client()
    token = client.cookies["csrftoken"].value
    bad = client.post("/api/auth/login", {"username": "asha", "password": "nope"}, format="json", HTTP_X_CSRFTOKEN=token)
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "invalid_credentials"

    ok = client.post(
        "/api/auth/login", {"username": "asha", "password": "a-long-passphrase-42"}, format="json", HTTP_X_CSRFTOKEN=token
    )
    assert ok.status_code == 200
    assert client.get("/api/auth/me").json()["user"]["display_name"] == "Asha"

    token = client.cookies["csrftoken"].value  # rotated on login
    assert client.post("/api/auth/logout", {}, format="json", HTTP_X_CSRFTOKEN=token).status_code == 200
    assert client.get("/api/auth/me").json()["user"] is None


def test_registration_rejects_weak_and_duplicate():
    User.objects.create_user(username="taken", email="taken@example.com", password="a-long-passphrase-42")
    client = csrf_client()
    token = client.cookies["csrftoken"].value
    weak = client.post("/api/auth/register", {"email": "newbie@example.com", "password": "12345678"}, format="json",
                       HTTP_X_CSRFTOKEN=token)
    assert weak.status_code == 400 and weak.json()["error"]["code"] == "weak_password"
    dup = client.post("/api/auth/register", {"email": " TAKEN@example.com ", "password": "a-long-passphrase-42"},
                      format="json", HTTP_X_CSRFTOKEN=token)
    assert dup.json()["error"]["code"] == "email_taken"


def test_anonymous_and_student_cannot_use_admin_api():
    anon = APIClient()
    assert anon.get("/api/admin/exams").status_code == 401
    student = User.objects.create_user(username="s1", password="a-long-passphrase-42")
    client = APIClient()
    client.force_login(student)
    assert client.get("/api/admin/exams").status_code == 403
    assert client.get("/api/admin/questions").status_code == 403
    assert client.post("/api/admin/exams", {"title": "x"}, format="json").status_code == 403
