"""Move V1 data into the V2 model: one initial grade run per exam holding the existing results,
attempt grading records, immutable revisions and a release policy mirroring the old timestamps."""

import hashlib
from fractions import Fraction

from django.db import migrations

EMPTY_HASH = hashlib.sha256(b"{}").hexdigest()
SCORE_FLAGS = ("scores", "breakdown", "ranks", "cohort")
SOLUTION_FLAGS = ("responses", "answers", "solutions")


def _exact(value) -> str:
    f = Fraction(str(value))
    return str(f.numerator) if f.denominator == 1 else f"{f.numerator}/{f.denominator}"


def forwards(apps, schema_editor):
    Exam = apps.get_model("exams", "Exam")
    Attempt = apps.get_model("attempts", "Attempt")
    QuestionResult = apps.get_model("results", "QuestionResult")
    GradeRun = apps.get_model("results", "GradeRun")
    AttemptGrading = apps.get_model("results", "AttemptGrading")
    AttemptGradeRevision = apps.get_model("results", "AttemptGradeRevision")
    QuestionResultRevision = apps.get_model("results", "QuestionResultRevision")
    ReleasePolicy = apps.get_model("results", "ReleasePolicy")

    for exam in Exam.objects.all().iterator():
        graded = list(Attempt.objects.filter(exam=exam, status="submitted", graded_at__isnull=False))
        if graded:
            run = GradeRun.objects.create(
                exam=exam, number=1, kind="initial", reason="Migrated from the V1 results model",
                parameters={"migrated": True}, effective={}, effective_hash=EMPTY_HASH, status="completed",
            )
            for attempt in graded:
                rows = list(QuestionResult.objects.filter(attempt=attempt).order_by("position"))
                maximum = sum((Fraction(str((r.details or {}).get("max_exact") or r.max_score)) for r in rows), Fraction(0))
                max_exact = _exact(maximum)
                AttemptGrading.objects.create(attempt=attempt, status="graded", current_run=run, max_score_exact=max_exact, errors=[])
                AttemptGradeRevision.objects.create(
                    run=run, attempt=attempt, status="graded",
                    total_score_exact=attempt.total_score_exact or "0", max_score_exact=max_exact,
                )
                QuestionResultRevision.objects.bulk_create(
                    [
                        QuestionResultRevision(
                            run=run, attempt=attempt, question_key=r.question_key, section_id=r.section_id,
                            subsection_id=r.subsection_id, position=r.position, status="graded", counted=True,
                            score=r.score, score_exact=r.score_exact, max_score=r.max_score,
                            classification=r.classification, explanation=r.explanation, details=r.details,
                            response_payload=r.response_payload, marked_for_review=r.marked_for_review,
                            time_spent_seconds=r.time_spent_seconds,
                        )
                        for r in rows
                    ]
                )
        if exam.scores_released_at or exam.solutions_released_at:
            flags, released = {}, {}
            if exam.scores_released_at:
                for f in SCORE_FLAGS:
                    flags[f], released[f] = True, exam.scores_released_at.isoformat()
            if exam.solutions_released_at:
                for f in SOLUTION_FLAGS:
                    flags[f], released[f] = True, exam.solutions_released_at.isoformat()
            ReleasePolicy.objects.get_or_create(exam=exam, defaults={**flags, "released": released})


class Migration(migrations.Migration):
    dependencies = [("results", "0002_grade_runs_release_appeals")]

    # Reverse keeps the (harmless) new tables; QuestionResult rows were never changed.
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
