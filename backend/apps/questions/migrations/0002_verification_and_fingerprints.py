"""Academic verification state, provenance and duplicate-detection fingerprints.

Data decisions (documented in docs/api/authoring.md):

* Existing questions created in the builder become ``verified`` - they have been
  in use before verification states existed and flagging the whole bank as
  unverified would only create noise.  ``verified_by`` stays empty and the note
  says why.
* Existing questions that arrived through a committed ZIP import (detected as:
  non-empty ``external_id`` and placed in the examination an ``ImportJob``
  committed) become ``unverified`` with ``source = import``.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models

BATCH = 500


def backfill(apps, schema_editor):
    from apps.questions.fingerprint import fingerprint_question, question_has_image

    Question = apps.get_model("questions", "Question")
    ImportJob = apps.get_model("imports", "ImportJob")
    ExamItem = apps.get_model("exams", "ExamItem")

    exam_ids = list(
        ImportJob.objects.filter(status="committed", committed_exam__isnull=False).values_list("committed_exam_id", flat=True)
    )
    imported = set()
    if exam_ids:
        imported = set(
            ExamItem.objects.filter(exam_id__in=exam_ids).exclude(question__external_id="").values_list("question_id", flat=True)
        )

    pending = []
    for q in Question.objects.all().iterator(chunk_size=BATCH):
        q.content_fingerprint = fingerprint_question(q)
        q.has_image = question_has_image(q)
        if q.id in imported:
            q.source = "import"
            q.verification_status = "unverified"
        else:
            q.source = "manual"
            q.verification_status = "verified"
            q.verification_note = "Marked verified automatically when verification states were introduced."
            q.verified_at = q.updated_at
        pending.append(q)
        if len(pending) >= BATCH:
            Question.objects.bulk_update(
                pending, ["content_fingerprint", "has_image", "source", "verification_status", "verification_note", "verified_at"]
            )
            pending = []
    if pending:
        Question.objects.bulk_update(
            pending, ["content_fingerprint", "has_image", "source", "verification_status", "verification_note", "verified_at"]
        )


class Migration(migrations.Migration):
    dependencies = [
        ("questions", "0001_initial"),
        ("imports", "0001_initial"),
        ("exams", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name="question",
            name="verification_status",
            field=models.CharField(
                choices=[("unverified", "Unverified"), ("verified", "Verified"), ("needs_review", "Needs review")],
                db_index=True,
                default="unverified",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="question",
            name="verified_by",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="+",
                to=settings.AUTH_USER_MODEL,
            ),
        ),
        migrations.AddField(model_name="question", name="verified_at", field=models.DateTimeField(blank=True, null=True)),
        migrations.AddField(
            model_name="question", name="verification_note", field=models.TextField(blank=True, max_length=2000)
        ),
        migrations.AddField(
            model_name="question",
            name="source",
            field=models.CharField(
                choices=[
                    ("manual", "Written in the builder"),
                    ("import", "ZIP import"),
                    ("ai_import", "ZIP import (AI generated)"),
                ],
                db_index=True,
                default="manual",
                max_length=12,
            ),
        ),
        migrations.AddField(
            model_name="question",
            name="content_fingerprint",
            field=models.CharField(blank=True, db_index=True, editable=False, max_length=64),
        ),
        migrations.AddField(
            model_name="question", name="has_image", field=models.BooleanField(default=False, editable=False)
        ),
        migrations.RunPython(backfill, migrations.RunPython.noop),
    ]
