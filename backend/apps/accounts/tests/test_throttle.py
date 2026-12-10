"""Failed-login throttling."""

from __future__ import annotations

import pytest
from django.test import override_settings
from rest_framework.test import APIClient

from apps.accounts.models import User

pytestmark = pytest.mark.django_db
STRONG = "a-long-passphrase-42"


def login(client, token, email, password, **extra):
    return client.post("/api/auth/login", {"email": email, "password": password}, format="json",
                       HTTP_X_CSRFTOKEN=token, **extra)


def fresh():
    client = APIClient(enforce_csrf_checks=True)
    client.get("/api/auth/csrf")
    return client, client.cookies["csrftoken"].value


def test_ten_failures_lock_the_pair_even_for_the_right_password():
    User.objects.create_user(username="u", email="t@example.com", password=STRONG)
    client, token = fresh()
    for _ in range(10):
        assert login(client, token, "t@example.com", "wrong").status_code == 400
    locked = login(client, token, "t@example.com", STRONG)
    assert locked.status_code == 429 and locked.json()["error"]["code"] == "too_many_attempts"


def test_lock_is_per_email_and_per_ip():
    User.objects.create_user(username="u", email="t@example.com", password=STRONG)
    User.objects.create_user(username="v", email="v@example.com", password=STRONG)
    client, token = fresh()
    for _ in range(10):
        login(client, token, "t@example.com", "wrong")
    assert login(client, token, "v@example.com", STRONG).status_code == 200  # other email unaffected
    other, other_token = fresh()
    assert login(other, other_token, "t@example.com", STRONG, REMOTE_ADDR="10.9.9.9").status_code == 200


def test_success_clears_the_counter():
    User.objects.create_user(username="u", email="t@example.com", password=STRONG)
    client, token = fresh()
    for _ in range(9):
        login(client, token, "t@example.com", "wrong")
    assert login(client, token, "t@example.com", STRONG).status_code == 200
    client2, token2 = fresh()
    for _ in range(9):
        assert login(client2, token2, "t@example.com", "wrong").status_code == 400


def test_forwarded_for_is_ignored_without_trusted_proxies():
    User.objects.create_user(username="u", email="t@example.com", password=STRONG)
    client, token = fresh()
    for i in range(10):  # spoofing a new address each time must not dodge the limit
        login(client, token, "t@example.com", "wrong", HTTP_X_FORWARDED_FOR=f"1.2.3.{i}")
    assert login(client, token, "t@example.com", STRONG, HTTP_X_FORWARDED_FOR="9.9.9.9").status_code == 429


@override_settings(PAPERLINE_TRUSTED_PROXIES=1)
def test_trusted_proxy_uses_the_rightmost_appended_address():
    User.objects.create_user(username="u", email="t@example.com", password=STRONG)
    client, token = fresh()
    for i in range(10):  # client-supplied left entries vary; the proxy-appended one is constant
        login(client, token, "t@example.com", "wrong", HTTP_X_FORWARDED_FOR=f"6.6.6.{i}, 203.0.113.7")
    assert login(client, token, "t@example.com", STRONG, HTTP_X_FORWARDED_FOR="1.1.1.1, 203.0.113.7").status_code == 429
    assert login(client, token, "t@example.com", STRONG, HTTP_X_FORWARDED_FOR="1.1.1.1, 198.51.100.9").status_code == 200


@override_settings(LOGIN_FAILURE_LIMIT=3)
def test_limit_is_configurable():
    client, token = fresh()
    for _ in range(3):
        login(client, token, "nobody@example.com", "wrong")
    assert login(client, token, "nobody@example.com", "wrong").status_code == 429


def test_registration_is_throttled_per_ip(settings):
    from rest_framework.throttling import SimpleRateThrottle

    from apps.common.throttles import RegisterThrottle

    original = RegisterThrottle.THROTTLE_RATES
    RegisterThrottle.THROTTLE_RATES = {**original, "register": "3/min"}
    try:
        client, token = fresh()
        codes = [client.post("/api/auth/register", {"email": f"r{i}@example.com", "password": STRONG},
                             format="json", HTTP_X_CSRFTOKEN=token).status_code for i in range(5)]
        assert codes[:3] == [201, 201, 201] or codes[0] == 201
        assert 429 in codes
        body = client.post("/api/auth/register", {"email": "z@example.com", "password": STRONG}, format="json",
                           HTTP_X_CSRFTOKEN=token).json()
        assert body["error"]["code"] == "throttled"
    finally:
        RegisterThrottle.THROTTLE_RATES = original
