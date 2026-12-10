"""Data migration for existing users (accounts/0002) and the constraint added by 0003.

The migration function is run against the live schema with the case-insensitive
constraint temporarily dropped inside the test transaction (PostgreSQL DDL is
transactional, so everything is rolled back). A real ``MigrationExecutor``
round trip is deliberately avoided: it needs ``transaction=True`` and leaves
content-type rows that break other modules' transactional tests.
"""

from __future__ import annotations

import importlib

import pytest
from django.apps import apps
from django.db import IntegrityError, connection, transaction

from apps.accounts.models import User

pytestmark = pytest.mark.django_db

migration = importlib.import_module("apps.accounts.migrations.0002_normalise_emails")


def _drop_ci_constraint():
    constraint = next(c for c in User._meta.constraints if c.name == "accounts_user_email_ci_unique")
    with connection.schema_editor() as editor:
        editor.remove_constraint(User, constraint)
    return constraint


def _raw_user(username: str, email: str) -> int:
    user = User.objects.create(username=username, password="x")
    User.objects.filter(pk=user.pk).update(email=email)  # bypass save() normalisation, like pre-V2 rows
    return user.pk


def test_existing_users_get_unique_normalised_emails():
    _drop_ci_constraint()
    ids = {}
    for username, email in [
        ("blank", ""),
        ("Spacey", "  Shared@Example.com "),
        ("dupe", "shared@example.com"),
        ("dupe2", "SHARED@EXAMPLE.COM"),
        ("plain", "plain@example.com"),
        ("with@at", ""),
    ]:
        ids[username] = _raw_user(username, email)

    migration.normalise_emails(apps, None)

    got = dict(User.objects.values_list("username", "email"))
    assert got["blank"] == "blank@legacy.paperline.invalid"
    assert got["Spacey"] == "shared@example.com"  # lowest id keeps the plain address
    assert got["dupe"] == f"shared+{ids['dupe']}@example.com"
    assert got["dupe2"] == f"shared+{ids['dupe2']}@example.com"
    assert got["plain"] == "plain@example.com"
    assert got["with@at"] == "with_at@legacy.paperline.invalid"
    assert len(set(got.values())) == len(got)


def test_migration_is_idempotent_and_touches_only_email():
    _drop_ci_constraint()
    pk = _raw_user("keep", "Keep@Example.com")
    before = User.objects.filter(pk=pk).values("username", "password", "role", "display_name", "is_active").get()
    migration.normalise_emails(apps, None)
    migration.normalise_emails(apps, None)
    after = User.objects.filter(pk=pk).values("username", "password", "role", "display_name", "is_active", "email").get()
    assert after.pop("email") == "keep@example.com" and after == before


def test_database_enforces_case_insensitive_uniqueness():
    User.objects.create_user(username="first", email="plain@example.com", password="x")
    with pytest.raises(IntegrityError), transaction.atomic():
        User.objects.bulk_create([User(username="late", email="PLAIN@example.com", password="x")])
