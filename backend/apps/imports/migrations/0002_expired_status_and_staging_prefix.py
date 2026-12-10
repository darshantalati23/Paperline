"""``expired`` job status and storage-prefix semantics for ``staging_dir``.

Staged files now live in the ``imports`` storage alias under ``jobs/<random>/``.
Legacy rows stored an absolute directory below ``IMPORT_STAGING_ROOT`` (named
after the job id); they are rewritten to the equivalent storage prefix so jobs
that are still valid keep working after the upgrade.
"""

from pathlib import Path

from django.conf import settings
from django.db import migrations, models


def to_prefixes(apps, schema_editor):
    ImportJob = apps.get_model("imports", "ImportJob")
    root = Path(settings.IMPORT_STAGING_ROOT).resolve()
    for job in ImportJob.objects.exclude(staging_dir=""):
        try:
            rel = Path(job.staging_dir).resolve().relative_to(root).as_posix().rstrip("/") + "/"
        except (OSError, ValueError):
            if job.staging_dir.endswith("/") and not Path(job.staging_dir).is_absolute():
                continue  # already a prefix
            rel = ""  # outside the staging root: not trustworthy, the job can no longer be committed
        job.staging_dir = rel
        job.save(update_fields=["staging_dir"])


class Migration(migrations.Migration):
    dependencies = [("imports", "0001_initial")]

    operations = [
        migrations.AlterField(
            model_name="importjob",
            name="status",
            field=models.CharField(
                choices=[
                    ("invalid", "Invalid (errors must be fixed)"),
                    ("valid", "Validated, ready to commit"),
                    ("committed", "Committed"),
                    ("discarded", "Discarded"),
                    ("expired", "Expired (never committed)"),
                ],
                max_length=16,
            ),
        ),
        migrations.RunPython(to_prefixes, migrations.RunPython.noop),
    ]
