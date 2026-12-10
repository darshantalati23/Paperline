"""
Regrading: preview and atomic apply of administrator adjustments.

``preview`` computes every attempt under the exam's current overrides plus the
requested adjustments **without writing anything**: old vs new exact totals,
maximum (denominator) changes, per-question classification changes, rank changes
and summary counts. It returns a ``preview_token`` - a hash of the base grade
run, the normalised adjustments and every attempt's new outcome.

``apply`` takes the same body plus that token. Under a per-exam lock it
recomputes, refuses (``409 preview_stale``) if the outcome differs from what was
previewed, refuses (``409 regrade_would_error``) if any attempt would end in a
grading error, then in one transaction creates a ``regrade`` ``GradeRun``,
stores the adjustments as immutable ``GradeAdjustment`` rows, and rewrites the
current rows and score caches from the computations that were previewed. Old
rows survive as revisions of earlier runs. Published snapshots and submitted
responses are never touched. A second concurrent apply (or a retry) gets
``409 regrade_in_progress``.
"""

from __future__ import annotations

from fractions import Fraction

from django.db import transaction

from apps.attempts.models import Attempt, AttemptStatus
from apps.common.errors import conflict, validation_error
from apps.common.models import audit
from apps.exams.models import Exam, ExamStatus
from apps.grading.numbers import display_score, fraction_to_str, parse_number

from . import adjustments as adj
from . import ranking, services
from .compute import Computation, compute_grade
from .models import GradeAdjustment, QuestionResult, ResultStatus, RunKind


def _num(value: Fraction | None) -> dict | None:
    return None if value is None else {"exact": fraction_to_str(value), "display": display_score(value)}


def all_questions(exam: Exam, attempts: list[Attempt]) -> dict[str, dict]:
    """Questions of every exam version in use (the latest definition of a key wins)."""
    versions = {a.exam_version_id: a.exam_version for a in attempts}
    if exam.published_version is not None:
        versions.setdefault(exam.published_version_id, exam.published_version)
    questions: dict[str, dict] = {}
    for v in sorted(versions.values(), key=lambda v: v.version):
        questions.update(v.snapshot["questions"])
    return questions


def _old_rows(attempts: list[Attempt]) -> dict[int, dict[str, tuple]]:
    rows: dict = {}
    qs = QuestionResult.objects.filter(attempt__in=attempts).values_list("attempt_id", "question_key", "status", "classification", "score_exact", "counted")
    for attempt_id, key, status, classification, score, counted in qs:
        rows.setdefault(attempt_id, {})[key] = (status, classification, score, counted)
    return rows


def _compute_all(exam: Exam, raw: list) -> dict:
    attempts = list(
        Attempt.objects.filter(exam=exam, status=AttemptStatus.SUBMITTED).select_related("exam_version", "user").order_by("started_at", "pk")
    )
    questions = all_questions(exam, attempts)
    adjustments = adj.normalise(raw, questions)
    base = services.current_run(exam.pk)
    base_effective = base.effective if base else {}
    new_effective = adj.fold_all(base_effective, adjustments)
    old_rows = _old_rows(attempts)
    policy = ranking.ranking_policy(exam)

    comps: dict = {}
    for a in attempts:
        times = dict(QuestionResult.objects.filter(attempt=a).values_list("question_key", "time_spent_seconds"))
        comps[a.pk] = compute_grade(a, new_effective, spent=times)

    old_totals = {a.pk: (parse_number(a.total_score_exact) if a.graded_at is not None else None) for a in attempts}
    new_totals = {a.pk: (comps[a.pk].total if comps[a.pk].status == "graded" else None) for a in attempts}
    old_ranks = _ranks(ranking.select_ranked(attempts, old_totals, policy), old_totals)
    new_ranks = _ranks(ranking.select_ranked(attempts, new_totals, policy), new_totals)

    rows, errors = [], 0
    changed = max_changed = rank_changed = gained = lost = 0
    delta_total = Fraction(0)
    by_question: dict[str, dict] = {}
    for a in attempts:
        comp: Computation = comps[a.pk]
        old_max = services.attempt_max_exact(a) if a.graded_at is not None else None
        new_total, new_max = comp.total, comp.maximum
        old_total = old_totals[a.pk]
        if comp.status == "error":
            errors += 1
        delta = (new_total - old_total) if (new_total is not None and old_total is not None) else None
        class_changes = []
        for r in comp.rows:
            old = old_rows.get(a.pk, {}).get(r.key)
            old_cls = old[1] if old and old[0] == ResultStatus.GRADED else ("dropped" if old and old[0] == ResultStatus.DROPPED else None)
            new_cls = r.classification if r.status == ResultStatus.GRADED else r.status
            old_score = old[2] if old else None
            new_score = fraction_to_str(r.score) if r.score is not None else None
            if (old_cls, old_score, old[3] if old else None) != (new_cls, new_score, r.counted):
                class_changes.append(
                    {"question_key": r.key, "old": {"classification": old_cls, "score": old_score}, "new": {"classification": new_cls, "score": new_score, "counted": r.counted}}
                )
                slot = by_question.setdefault(r.key, {"attempts_changed": 0, "classification_moves": {}})
                slot["attempts_changed"] += 1
                move = f"{old_cls}->{new_cls}"
                slot["classification_moves"][move] = slot["classification_moves"].get(move, 0) + 1
        is_changed = bool(class_changes) or old_total != new_total or old_max != new_max
        if is_changed:
            changed += 1
        if old_max != new_max:
            max_changed += 1
        if delta is not None:
            delta_total += delta
            gained += delta > 0
            lost += delta < 0
        o_rank, n_rank = old_ranks.get(a.pk), new_ranks.get(a.pk)
        if o_rank != n_rank:
            rank_changed += 1
        rows.append(
            {
                "attempt_id": str(a.pk),
                "attempt_number": ranking.attempt_number(a),
                "student": {"id": a.user_id, "username": a.user.username, "display_name": a.user.public_name},
                "counts_for_ranking": a.pk in new_ranks or a.pk in old_ranks,
                "status": comp.status,
                "old": {"total": _num(old_total), "max": _num(old_max), "rank": o_rank},
                "new": {"total": _num(new_total), "max": _num(new_max), "rank": n_rank},
                "delta": _num(delta),
                "max_changed": old_max != new_max,
                "rank_change": (o_rank - n_rank) if (o_rank is not None and n_rank is not None) else None,  # positive = moved up
                "changed": is_changed,
                "classification_changes": class_changes,
                "errors": comp.errors,
            }
        )
    token = adj.digest(
        {
            "exam": str(exam.pk),
            "base_run": str(base.pk) if base else None,
            "adjustments": adjustments,
            "outcomes": [(str(a.pk), comps[a.pk].status, comps[a.pk].total_exact, comps[a.pk].max_exact) for a in attempts],
        }
    )
    return {
        "attempts": attempts,
        "comps": comps,
        "adjustments": adjustments,
        "base": base,
        "new_effective": new_effective,
        "token": token,
        "errors": errors,
        "payload": {
            "exam_id": str(exam.pk),
            "base_run": services.run_payload(base),
            "adjustments": adjustments,
            "preview_token": token,
            "summary": {
                "attempts": len(attempts),
                "changed": changed,
                "unchanged": len(attempts) - changed,
                "errors": errors,
                "max_changed": max_changed,
                "rank_changed": rank_changed,
                "gained": gained,
                "lost": lost,
                "total_delta": _num(delta_total),
                "questions": by_question,
            },
            "rows": rows,
        },
    }


def _ranks(selected: list[Attempt], totals: dict) -> dict:
    from .analytics import competition_ranks

    ranks = competition_ranks([(str(a.pk), totals[a.pk]) for a in selected])
    return {a.pk: ranks[str(a.pk)] for a in selected}


def current_state(exam: Exam) -> dict:
    run = services.current_run(exam.pk)
    return {
        "current_run": services.run_payload(run),
        "effective_adjustments": adj.describe(run.effective) if run else [],
        "grading": services.public_summary(services.grading_summary(exam.pk)),
    }


def _published(exam: Exam) -> None:
    if exam.status == ExamStatus.DRAFT or exam.published_version is None:
        raise conflict("not_published", "Only a published or closed examination can be regraded.")


def preview(exam: Exam, raw: list) -> dict:
    _published(exam)
    return _compute_all(exam, raw)["payload"]


def apply(exam: Exam, actor, raw: list, reason: str, preview_token: str) -> dict:
    _published(exam)
    reason = (reason or "").strip()
    if not reason:
        raise validation_error("A reason is required to apply a regrade.")
    if not preview_token:
        raise validation_error("preview_token is required; preview the regrade first.")
    with transaction.atomic():
        services.require_exam_lock(exam.pk)
        data = _compute_all(exam, raw)
        if data["token"] != preview_token:
            raise conflict("preview_stale", "The results changed since the preview was computed. Preview again before applying.")
        if data["errors"]:
            raise conflict(
                "regrade_would_error",
                "Some attempts would end in a grading error under these adjustments; fix them first.",
                {"attempts": [r["attempt_id"] for r in data["payload"]["rows"] if r["status"] == "error"]},
            )
        summary = data["payload"]["summary"]
        run = services.create_run(
            exam.pk,
            RunKind.REGRADE,
            actor=actor,
            reason=reason,
            parameters={"adjustments": data["adjustments"], "preview_token": data["token"], "summary": {k: v for k, v in summary.items() if k != "questions"}},
            effective=data["new_effective"],
        )
        GradeAdjustment.objects.bulk_create(
            [GradeAdjustment(run=run, question_key=a["question_key"], kind=a["kind"], payload={k: v for k, v in a.items() if k not in ("question_key", "kind")}) for a in data["adjustments"]]
        )
        done = set()
        for a in data["attempts"]:
            services.persist_computation(a, data["comps"][a.pk], run)
            done.add(a.pk)
        # Attempts submitted while we were working are graded under the new overrides too.
        for late in Attempt.objects.filter(exam=exam, status=AttemptStatus.SUBMITTED).exclude(pk__in=done).select_related("exam_version"):
            services._grade_into(late, run)
        audit(
            actor, "grading.regrade", "exam", exam.pk,
            grade_run=run.number, reason=reason, adjustments=data["adjustments"],
            attempts=summary["attempts"], changed=summary["changed"],
        )
    return {"run": services.run_payload(run), "summary": {k: v for k, v in summary.items() if k != "questions"}, "preview_token": data["token"]}
