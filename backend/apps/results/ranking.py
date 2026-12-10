"""
Which attempt of a student counts for ranks, cohort statistics and results tables.

``ranked_attempts(exam)`` returns one *submitted* attempt per student, chosen by
``policies.attempts.ranking`` (read from the published snapshot, which is what
students were promised; ``first`` when absent):

* ``first``   - the lowest attempt number (earliest start when numbers are absent).
* ``latest``  - the highest attempt number.
* ``highest`` - the best exact total; ties go to the *earlier* attempt.

Attempts that are not graded (``error`` / ``pending``) are never chosen by
``highest``; for ``first`` / ``latest`` the chosen attempt is kept even when it
is not graded and is dropped from the *graded* list (``graded_only=True``), so
a student is never silently ranked on an attempt the policy did not choose.
History of every attempt stays visible
in the student's results list and the admin tables (``counts_for_ranking``).

Equal totals share a rank (standard competition ranking, "1224"); see
``analytics.competition_ranks``.
"""

from __future__ import annotations

from fractions import Fraction

from apps.attempts.models import Attempt, AttemptStatus
from apps.grading.numbers import parse_number

POLICIES = ("first", "latest", "highest")


def ranking_policy(exam) -> str:
    policies = None
    pv = getattr(exam, "published_version", None)
    if pv is not None:
        policies = (pv.snapshot or {}).get("policies")
    policies = policies or exam.policies or {}
    value = (policies.get("attempts") or {}).get("ranking") or "first"
    return value if value in POLICIES else "first"


def attempt_number(attempt: Attempt) -> int:
    return getattr(attempt, "number", None) or 1


def _order(attempt: Attempt):
    return (attempt_number(attempt), attempt.started_at, str(attempt.pk))


def select_ranked(attempts: list[Attempt], totals: dict, policy: str, *, graded_only: bool = True) -> list[Attempt]:
    """Pure selection: ``attempts`` are submitted attempts; ``totals`` maps attempt pk to an
    exact ``Fraction`` (``None`` = not graded). Used with stored totals for ranks and with
    hypothetical totals for regrade previews."""
    by_user: dict[int, list[Attempt]] = {}
    for a in attempts:
        by_user.setdefault(a.user_id, []).append(a)
    chosen: list[Attempt] = []
    for group in by_user.values():
        group.sort(key=_order)
        if policy == "first":
            pick = group[0]
        elif policy == "latest":
            pick = group[-1]
        else:
            graded = [a for a in group if totals.get(a.pk) is not None]
            # best total; ties go to the earlier attempt
            pick = max(graded, key=lambda a: (totals[a.pk], -group.index(a)), default=group[0])
        chosen.append(pick)
    if graded_only:
        chosen = [a for a in chosen if totals.get(a.pk) is not None]
    return chosen


def ranked_attempts(exam, *, graded_only: bool = True) -> list[Attempt]:
    submitted = list(
        Attempt.objects.filter(exam=exam, status=AttemptStatus.SUBMITTED).select_related("user", "exam_version").order_by("started_at", "pk")
    )
    totals = {a.pk: (parse_number(a.total_score_exact) if a.graded_at is not None else None) for a in submitted}
    return select_ranked(submitted, totals, ranking_policy(exam), graded_only=graded_only)


def ranked_ids(exam) -> set:
    return {a.pk for a in ranked_attempts(exam)}


def exact_total(attempt: Attempt) -> Fraction:
    return parse_number(attempt.total_score_exact)
