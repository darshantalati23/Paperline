# Results module (V2)

Owner: `backend/apps/results`. API reference: the "Results V2" section of
`docs/api/live-exams.md`. Binding contract: `docs/V2-CONTRACTS.md` section 4.

## Layout

| File | Responsibility |
|---|---|
| `models.py` | `QuestionResult` (current rows), `GradeRun`, `GradeAdjustment`, `AttemptGrading`, `AttemptGradeRevision`, `QuestionResultRevision`, `ReleasePolicy`, `QuestionAppeal` |
| `compute.py` | Pure grading: delivery, overrides, best-of-N, totals. No writes. |
| `adjustments.py` | Validation / folding of regrade adjustments into the effective override map |
| `services.py` | Persisting a grading, status, retry, grade runs, locks |
| `regrade.py` | Preview and atomic apply |
| `ranking.py` | `ranked_attempts(exam)` (one attempt per student) |
| `release.py` | Release policy, lazy evaluation, `visible_flags` |
| `appeals.py` | Question appeals |
| `analytics.py`, `student_api.py`, `views.py` | Payloads, flag-aware student access, endpoints |
| `management/commands/apply_scheduled_releases.py` | Safety net for scheduled / after-close releases |

## Grading errors (P0)

`grade_attempt` runs inside `submit_attempt`'s transaction and **never raises**.
Before V2 a question that raised was scored 0 with an ordinary classification,
so a platform defect silently lowered a student's marks. Now:

* the question row has `status = "error"`, `score = NULL`, `classification = ""`;
* the attempt's `AttemptGrading.status` becomes `error`; `Attempt.graded_at`,
  `total_score*`, `max_score` stay empty (so every cohort/rank query that
  requires `graded_at` automatically ignores it);
* `AuditLog grading.error {exam_id, grade_run, errors: [{question_key, error_class, message}]}`
  - exception class and message only (truncated to 300 chars), never responses;
* a failure outside any single question (unexpected exception while computing or
  persisting) is caught the same way (`question_key = ""`); the submission, its
  receipt and the stored responses are always preserved;
* students see `result_state: "pending_review"` (never a score); releases are
  refused (`grading_incomplete`) and scheduled releases wait.

`pending` means "submitted but not (yet) graded under the exam's current
overrides" - normally transient (late submission racing a regrade, or legacy
data). `heal_stale` regrades such attempts on the next admin read; `retry_errors`
re-grades `error`/`pending` attempts on demand.

## Immutable history

Design choice: **current rows + append-only revisions.** `QuestionResult` stays
the current state (one row per attempt and question - every query in
analytics, exports and students keeps working unchanged); each grading writes a
complete snapshot of the attempt's rows as `QuestionResultRevision` under a
`GradeRun`, plus an `AttemptGradeRevision` (status, exact total and maximum).
Revisions and adjustments are `AppendOnlyModel`s; nothing is ever deleted
(only *current* rows of a question that is no longer delivered are replaced).
This was chosen over `is_current` flags on a single table because it keeps the
hot read path simple and removes the risk of a missed filter exposing stale
rows.

* `GradeRun(exam, number, kind initial|retry|regrade, actor, reason, parameters,
  effective, effective_hash)`. `number` is the *grade revision* shown in
  receipts/results. The latest run is the exam's current run. Attempts first
  graded after a regrade join the then-current run; `AttemptGrading.current_run`
  says which run produced an attempt's current rows.
* Migration `0003` creates run 1 (`initial`) for every exam with graded attempts,
  copies existing rows into revisions, creates `AttemptGrading` and a
  `ReleasePolicy` mirroring the old release timestamps.
* `Attempt.total_score*`, `max_score`, `graded_at` are caches of the current run.

## Totals

`compute_grade` grades only `delivered_keys(attempt)` (lazily imported from
`apps.attempts.delivery`; without it every snapshot question is delivered and
there are no groups). Per question: effective key/params = snapshot + overrides.

* total = sum of scores of questions that are `graded` and `counted`
* maximum = sum of the maxima of the same questions (dropped: 0; best-of losers: excluded)
* best-of-N (`scoring_groups`): the N highest scores count, ties by earlier
  paper position. Groups should contain questions with equal maximum marks.
* exact `Fraction` arithmetic; strings `"p/q"` in storage and JSON.

## Regrading

Adjustments (`replace_key`, `accept_answers`, `numeric_tolerance`, `award_full`,
`drop`, `marking_params`, `reset`) are validated against the snapshot question
and the grading engine (`validate_answer_key`, `validate_question_grading`), then
folded into the cumulative **effective override map** stored on the run
(`GradeRun.effective`) and, per adjustment, as immutable `GradeAdjustment` rows.
The snapshot and responses are never mutated; every later grading (including
new submissions) uses the latest run's overrides.

* `preview`: computes all submitted attempts with the new overrides and reports
  old/new exact totals and maxima, classification moves, rank changes under the
  ranking policy, and counts. `preview_token = sha256(base run, normalised
  adjustments, every attempt's new outcome)`.
* `apply`: inside one transaction, under a non-blocking PostgreSQL advisory lock
  per exam (`pg_try_advisory_xact_lock`; other databases fall back to a row
  lock) - a second regrade or retry gets `409 regrade_in_progress`. It
  recomputes, compares the token (`preview_stale`), refuses outcomes with errors
  (`regrade_would_error`), creates the run, writes adjustments and new
  rows/revisions from the very computations that were previewed, then grades any
  attempt submitted meanwhile. Submissions are not blocked while a regrade runs;
  an attempt that slips through is graded under the older overrides, reported
  `pending` (hash mismatch) and healed.
* Published results change in place for students (they always read the current
  run); `grade_revision` in results/receipts tells which version they see.

## Retake ranking

`ranked_attempts(exam)`: one submitted attempt per student by
`policies.attempts.ranking` of the published snapshot - `first` (lowest number),
`latest` (highest number), `highest` (best exact total, ties to the earlier
attempt). Students with an ungraded chosen attempt (`first`/`latest`) are not
ranked. Ranks are standard competition ranks across students. The admin table
lists every attempt (`counts_for_ranking`, `rank: null` otherwise); students see
all their attempts, with `rank: null, counts_for_ranking: false` on the ones that
do not count.

## Release policy

Flags `scores, breakdown, responses, answers, solutions, ranks, cohort`
(definitions in the API doc). Desired flags live on `ReleasePolicy`;
`released` holds the materialised time per flag. Evaluation
(`evaluate_release`, called by every student and admin read, and by the command):

1. mode `manual` - effective at once; `after_close` - when nobody can attempt;
   `scheduled` - at `release_at`;
2. any release waits while a submitted attempt is `error`/`pending`;
3. `responses`, `answers`, `solutions` additionally wait until
   `can_still_attempt(exam)` is `None`: exam closed, or past the last possible
   deadline (snapshot `timing.ends_at`, extended by the largest accommodation)
   with nothing in progress. This default applies to every exam - withhold
   answers until nobody can attempt, including competitive exams with retakes.

Manual changes that cannot take effect are refused (`exam_still_running`,
`grading_incomplete`) and not stored; scheduled / after-close ones are stored
and wait. Materialised flags are never retracted by changing circumstances,
only by an administrator. `Exam.scores_released_at` / `solutions_released_at`
(read by catalogue and learning) are rewritten from the `scores` / `solutions`
flags with `Exam.objects.filter().update()`.

`visible_flags(exam, user)` returns the effective flags (all true for
administrators) for other modules (analytics).

## Appeals

`QuestionAppeal` (attempt, question, student, category, message, status,
admin response, optional `regrade_run`). Created only after scores are released,
one active appeal per question and attempt (partial unique constraint), rate
limited (10 per hour per student, 30 per attempt). Admin workflow
`open -> under_review -> accepted | rejected -> resolved`. Accepting does not
change grades; an administrator runs a regrade and may link its run.

## Known limits / deferred

* Notifying students about appeal decisions (they read status via the API).
* Regrade apply holds the exam lock for the duration of the computation (seconds
  for thousands of attempts); very large exams may want a background job.
* Best-of groups of unequal maximum marks produce an answer-dependent maximum.
* Receipts (`attempts` module) do not yet include `grade_revision`; results and
  `my results` payloads do (`services.grade_revision(attempt)`).
