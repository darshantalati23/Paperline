"""seed_demo profile rules and the legacy-demo migration."""

from __future__ import annotations

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings

from apps.accounts.models import Role, User

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _debug_on(settings):
    """pytest-django forces DEBUG off; the local profile is a DEBUG-on convenience."""
    settings.DEBUG = True
EMAILS = ["admin@paperline.com", "a@paperline.com", "b@paperline.com", "c@paperline.com"]


def test_profile_creates_the_four_accounts_with_password_1234():
    call_command("seed_demo", "--profile", "local-demo", "--accounts-only")
    users = {u.email: u for u in User.objects.filter(email__in=EMAILS)}
    assert set(users) == set(EMAILS)
    assert users["admin@paperline.com"].role == Role.ADMIN and users["admin@paperline.com"].is_staff
    assert users["admin@paperline.com"].display_name == "Demo Administrator"
    assert [users[e].display_name for e in EMAILS[1:]] == ["Student A", "Student B", "Student C"]
    assert all(u.check_password("abc@1234") for u in users.values())
    assert all(users[e].role == Role.STUDENT for e in EMAILS[1:])


def test_idempotent_and_repairs_changed_passwords():
    call_command("seed_demo", "--profile", "local-demo", "--accounts-only")
    User.objects.get(email="a@paperline.com").set_password("changed")
    u = User.objects.get(email="a@paperline.com")
    u.set_password("changed-123")
    u.save()
    call_command("seed_demo", "--profile", "local-demo", "--accounts-only")
    assert User.objects.filter(email__in=EMAILS).count() == 4
    assert User.objects.get(email="a@paperline.com").check_password("abc@1234")


def test_validators_and_registration_are_not_weakened():
    from django.contrib.auth.password_validation import validate_password
    from django.core.exceptions import ValidationError

    call_command("seed_demo", "--profile", "local-demo", "--accounts-only")
    with pytest.raises(ValidationError):
        validate_password("1234")


@override_settings(DEBUG=False)
def test_refused_without_debug_unless_flag_and_explicit_profile(monkeypatch):
    monkeypatch.delenv("PAPERLINE_DEMO_PROFILE", raising=False)
    for args in ([], ["--profile", "local-demo"], ["--allow-production"]):
        with pytest.raises(CommandError, match="Refusing"):
            call_command("seed_demo", *args, "--accounts-only")
    assert not User.objects.filter(email__in=EMAILS).exists()
    monkeypatch.setenv("PAPERLINE_DEMO_PROFILE", "local-demo")  # env alone is not enough either
    with pytest.raises(CommandError, match="Refusing"):
        call_command("seed_demo", "--accounts-only")
    call_command("seed_demo", "--allow-production", "--accounts-only")  # flag + env profile
    assert User.objects.filter(email__in=EMAILS).count() == 4


@override_settings(DEBUG=False)
def test_flag_plus_explicit_profile_works_without_debug(monkeypatch):
    monkeypatch.delenv("PAPERLINE_DEMO_PROFILE", raising=False)
    call_command("seed_demo", "--allow-production", "--profile", "local-demo", "--accounts-only")
    assert User.objects.filter(email="admin@paperline.com").exists()


def test_unknown_profile_is_rejected():
    with pytest.raises(CommandError, match="Unknown demo profile"):
        call_command("seed_demo", "--profile", "staging", "--accounts-only")


def test_env_profile_is_honoured(monkeypatch):
    monkeypatch.setenv("PAPERLINE_DEMO_PROFILE", "nonsense")
    with pytest.raises(CommandError, match="Unknown demo profile"):
        call_command("seed_demo", "--accounts-only")


def test_legacy_demo_users_are_migrated_in_place_keeping_their_ids():
    legacy = {n: User.objects.create_user(username=n, password="old-pass-123", display_name=n.title())
              for n in ("setter", "asha", "rohan")}
    call_command("seed_demo", "--profile", "local-demo", "--accounts-only")
    for username, email in [("setter", "admin@paperline.com"), ("asha", "a@paperline.com"),
                            ("rohan", "b@paperline.com")]:
        user = User.objects.get(pk=legacy[username].pk)
        assert user.email == email and user.check_password("abc@1234")
        assert not User.objects.filter(username=username).exists()
    assert User.objects.get(pk=legacy["setter"].pk).role == Role.ADMIN
    assert User.objects.filter(email__in=EMAILS).count() == 4
    call_command("seed_demo", "--profile", "local-demo", "--accounts-only")  # still idempotent
    assert User.objects.filter(email__in=EMAILS).count() == 4


def test_full_demo_seed_gives_released_exam_three_distinct_attempts():
    from apps.attempts.models import Attempt
    from apps.exams.models import Exam

    call_command("seed_demo", "--profile", "local-demo")
    exam = Exam.objects.get(title__startswith="Motion and forces — practice round")
    attempts = Attempt.objects.filter(exam=exam)
    assert sorted(a.user.email for a in attempts) == ["a@paperline.com", "b@paperline.com", "c@paperline.com"]
    scores = {a.user.email: a.total_score for a in attempts}
    assert len({str(v) for v in scores.values()}) == 3, scores
    call_command("seed_demo", "--profile", "local-demo")  # idempotent
    assert Attempt.objects.filter(exam=exam).count() == 3
