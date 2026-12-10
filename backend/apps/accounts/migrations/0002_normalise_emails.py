"""Data migration: give every existing user a normalised, unique email.

* trimmed + lower-cased;
* blank -> ``<username>@legacy.paperline.invalid`` (undeliverable by design);
* duplicates after normalisation (lowest id keeps the plain address) get a
  ``+<id>`` suffix on the local part.

Only the ``email`` column changes: no attempt, exam or other row is touched.
"""

from django.db import migrations

LEGACY_DOMAIN = "legacy.paperline.invalid"


def _legacy(username: str) -> str:
    local = "".join(ch if ch.isalnum() or ch in "._-+" else "_" for ch in (username or "user").lower())
    return f"{local or 'user'}@{LEGACY_DOMAIN}"


def _suffixed(email: str, pk: int) -> str:
    local, _, domain = email.rpartition("@")
    return f"{local}+{pk}@{domain}"


def normalise_emails(apps, schema_editor):
    User = apps.get_model("accounts", "User")
    seen: set[str] = set()
    for user in User.objects.order_by("pk"):
        email = (user.email or "").strip().lower() or _legacy(user.username)
        if "@" not in email:
            email = _legacy(user.username)
        if email in seen:
            email = _suffixed(email, user.pk)
            while email in seen:  # pathological: a real address already looks like local+id@domain
                email = _suffixed(email, user.pk)
        seen.add(email)
        if email != user.email:
            User.objects.filter(pk=user.pk).update(email=email)


class Migration(migrations.Migration):

    dependencies = [("accounts", "0001_initial")]

    operations = [migrations.RunPython(normalise_emails, migrations.RunPython.noop)]
