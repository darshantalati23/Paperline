"""Email as the login identifier: normalisation, uniqueness, legacy login, registration."""

from __future__ import annotations

import logging

import pytest
from django.db import IntegrityError, transaction
from rest_framework.test import APIClient

from apps.accounts.models import LEGACY_EMAIL_DOMAIN, Role, User

pytestmark = pytest.mark.django_db
STRONG = "a-long-passphrase-42"


def csrf_client() -> tuple[APIClient, str]:
    client = APIClient(enforce_csrf_checks=True)
    client.get("/api/auth/csrf")
    return client, client.cookies["csrftoken"].value


def post(client, token, path, body):
    return client.post(path, body, format="json", HTTP_X_CSRFTOKEN=token)


def test_email_is_trimmed_and_lowercased_on_save():
    user = User.objects.create_user(username="u1", email="  Mixed.Case@Example.COM ", password=STRONG)
    assert User.objects.get(pk=user.pk).email == "mixed.case@example.com"


def test_email_unique_case_insensitively_at_the_database():
    User.objects.create_user(username="u1", email="dup@example.com", password=STRONG)
    with pytest.raises(IntegrityError), transaction.atomic():
        # bypass save() normalisation to prove the constraint itself is case-insensitive
        User.objects.bulk_create([User(username="u2", email="DUP@example.com")])


def test_users_created_without_email_get_a_unique_legacy_placeholder():
    a = User.objects.create_user(username="alpha", password=STRONG)
    b = User.objects.create_user(username="beta", password=STRONG)
    assert a.email == f"alpha@{LEGACY_EMAIL_DOMAIN}" and b.email == f"beta@{LEGACY_EMAIL_DOMAIN}"


def test_register_by_email_derives_username_and_serialises_email():
    client, token = csrf_client()
    res = post(client, token, "/api/auth/register", {"email": " New.Student@Example.com", "password": STRONG,
                                                      "display_name": "New Student"})
    assert res.status_code == 201, res.content
    body = res.json()
    assert body["email"] == "new.student@example.com" and body["role"] == "student"
    assert User.objects.get(pk=body["id"]).username == "new.student@example.com"
    assert client.get("/api/auth/me").json()["user"]["email"] == "new.student@example.com"


def test_register_rejects_duplicate_email_in_any_case_and_bad_addresses():
    User.objects.create_user(username="x", email="taken@example.com", password=STRONG)
    client, token = csrf_client()
    dup = post(client, token, "/api/auth/register", {"email": "TAKEN@EXAMPLE.COM", "password": STRONG})
    assert dup.status_code == 400 and dup.json()["error"]["code"] == "email_taken"
    for bad in ["not-an-email", "x@legacy.paperline.invalid", ""]:
        res = post(client, token, "/api/auth/register", {"email": bad, "password": STRONG})
        assert res.status_code == 400, bad


def test_registration_still_rejects_weak_demo_style_passwords():
    client, token = csrf_client()
    for weak in ["1234", "12345678", "password", "newbie@example.com"]:
        res = post(client, token, "/api/auth/register", {"email": "newbie@example.com", "password": weak})
        assert res.status_code == 400, weak
        assert User.objects.filter(email="newbie@example.com").count() == 0


def test_login_by_email_is_case_insensitive_and_rotates_session_and_csrf():
    User.objects.create_user(username="u", email="login@example.com", password=STRONG)
    client, token = csrf_client()
    anon_session = client.cookies.get("sessionid")
    res = post(client, token, "/api/auth/login", {"email": "  LOGIN@Example.com ", "password": STRONG})
    assert res.status_code == 200 and res.json()["email"] == "login@example.com"
    assert client.cookies["csrftoken"].value != token  # CSRF token rotated at login
    assert client.cookies["sessionid"].value
    assert anon_session is None or client.cookies["sessionid"].value != anon_session.value


def test_legacy_username_login_still_accepted():
    User.objects.create_user(username="asha", password=STRONG, display_name="Asha")
    client, token = csrf_client()
    ok = post(client, token, "/api/auth/login", {"username": "asha", "password": STRONG})
    assert ok.status_code == 200 and ok.json()["email"].endswith(LEGACY_EMAIL_DOMAIN)


def test_invalid_credentials_message_and_no_enumeration():
    User.objects.create_user(username="u", email="real@example.com", password=STRONG)
    client, token = csrf_client()
    a = post(client, token, "/api/auth/login", {"email": "real@example.com", "password": "wrong"})
    b = post(client, token, "/api/auth/login", {"email": "nobody@example.com", "password": "wrong"})
    assert a.status_code == b.status_code == 400
    assert a.json() == b.json() and a.json()["error"]["code"] == "invalid_credentials"


def test_inactive_user_cannot_login():
    User.objects.create_user(username="u", email="off@example.com", password=STRONG, is_active=False)
    client, token = csrf_client()
    assert post(client, token, "/api/auth/login", {"email": "off@example.com", "password": STRONG}).status_code == 400


def test_passwords_never_reach_the_logs(caplog):
    User.objects.create_user(username="u", email="log@example.com", password=STRONG)
    client, token = csrf_client()
    with caplog.at_level(logging.DEBUG):
        post(client, token, "/api/auth/login", {"email": "log@example.com", "password": "Sup3r-Secret-Value"})
        post(client, token, "/api/auth/login", {"email": "log@example.com", "password": STRONG})
    assert "Sup3r-Secret-Value" not in caplog.text and STRONG not in caplog.text


def test_roles_cannot_be_escalated_via_register_even_with_email():
    client, token = csrf_client()
    res = post(client, token, "/api/auth/register", {"email": "m@example.com", "password": STRONG, "role": "admin"})
    assert User.objects.get(email="m@example.com").role == Role.STUDENT and res.status_code == 201
