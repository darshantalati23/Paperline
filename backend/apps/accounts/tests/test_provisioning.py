"""manage.py provision_accounts and createadmin."""

from __future__ import annotations

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.accounts.models import Role, User

pytestmark = pytest.mark.django_db
STRONG = "Correct-Horse-Battery-77"


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("PAPERLINE_PROVISION", "1")
    monkeypatch.setenv("PAPERLINE_ADMIN_EMAIL", "  Boss@Example.com ")
    monkeypatch.setenv("PAPERLINE_ADMIN_PASSWORD", STRONG)
    monkeypatch.setenv("PAPERLINE_ADMIN_NAME", "The Boss")
    return monkeypatch


def run(capsys, *args):
    call_command("provision_accounts", *args)
    out = capsys.readouterr()
    return out.out + out.err


def test_requires_explicit_opt_in(env, monkeypatch):
    monkeypatch.delenv("PAPERLINE_PROVISION")
    with pytest.raises(CommandError, match="opt-in"):
        call_command("provision_accounts")
    assert not User.objects.filter(email="boss@example.com").exists()
    monkeypatch.setenv("PAPERLINE_PROVISION", "true")  # only the literal 1 counts
    with pytest.raises(CommandError):
        call_command("provision_accounts")


def test_creates_admin_once_and_is_idempotent(env, capsys):
    out = run(capsys)
    admin = User.objects.get(email="boss@example.com")
    assert admin.role == Role.ADMIN and admin.is_staff and admin.display_name == "The Boss"
    assert admin.check_password(STRONG)
    assert STRONG not in out
    first_hash = admin.password
    out2 = run(capsys)
    assert "nothing changed" in out2 and STRONG not in out2
    assert User.objects.filter(email="boss@example.com").count() == 1
    assert User.objects.get(pk=admin.pk).password == first_hash


def test_never_resets_the_password_unless_asked(env, capsys, monkeypatch):
    run(capsys)
    monkeypatch.setenv("PAPERLINE_ADMIN_PASSWORD", "Another-Strong-Pass-99")
    run(capsys)
    assert User.objects.get(email="boss@example.com").check_password(STRONG)
    out = run(capsys, "--reset-password")
    assert User.objects.get(email="boss@example.com").check_password("Another-Strong-Pass-99")
    assert "Another-Strong-Pass-99" not in out and STRONG not in out


def test_existing_non_admin_is_never_promoted(env):
    student = User.objects.create_user(username="s", email="boss@example.com", password="whatever-pass-123")
    with pytest.raises(CommandError, match="non-administrator"):
        call_command("provision_accounts")
    with pytest.raises(CommandError, match="non-administrator"):
        call_command("provision_accounts", "--reset-password")
    student.refresh_from_db()
    assert student.role == Role.STUDENT and not student.is_staff and student.check_password("whatever-pass-123")


@pytest.mark.parametrize("weak", ["1234", "password", "12345678", "short"])
def test_weak_passwords_are_refused_without_echoing_them(env, monkeypatch, weak):
    monkeypatch.setenv("PAPERLINE_ADMIN_PASSWORD", weak)
    with pytest.raises(CommandError) as exc:
        call_command("provision_accounts")
    assert "weak" in str(exc.value) and STRONG not in str(exc.value)
    assert not User.objects.filter(email="boss@example.com").exists()


def test_email_and_password_are_required(env, monkeypatch):
    monkeypatch.delenv("PAPERLINE_ADMIN_PASSWORD")
    with pytest.raises(CommandError, match="PAPERLINE_ADMIN_PASSWORD"):
        call_command("provision_accounts")
    monkeypatch.setenv("PAPERLINE_ADMIN_PASSWORD", STRONG)
    monkeypatch.setenv("PAPERLINE_ADMIN_EMAIL", "nonsense")
    with pytest.raises(CommandError, match="valid email"):
        call_command("provision_accounts")
    monkeypatch.setenv("PAPERLINE_ADMIN_EMAIL", "x@legacy.paperline.invalid")
    with pytest.raises(CommandError, match="deliverable"):
        call_command("provision_accounts")


def test_existing_admin_without_password_env_is_a_no_op(env, capsys, monkeypatch):
    run(capsys)
    monkeypatch.delenv("PAPERLINE_ADMIN_PASSWORD")
    assert "nothing changed" in run(capsys)


def test_createadmin_accepts_email(monkeypatch):
    monkeypatch.setenv("PAPERLINE_ADMIN_PASSWORD", STRONG)
    call_command("createadmin", "--email", "Setter@Example.com", "--display-name", "Setter")
    user = User.objects.get(email="setter@example.com")
    assert user.role == Role.ADMIN and user.is_staff and user.check_password(STRONG)
    # re-running promotes/updates the same account rather than duplicating it
    call_command("createadmin", "--email", "setter@example.com")
    assert User.objects.filter(email="setter@example.com").count() == 1
