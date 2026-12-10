# Live examination API

Student endpoints live under `/api/student/`, administrator endpoints under
`/api/admin/`. All requests use the session cookie; unsafe methods send
`X-CSRFToken`. Attempt **writes** also send `X-Attempt-Session: <token>`.
Errors always look like `{"error": {"code", "message", "details"}}`.
Contract details (shapes of the paper, ordering, timing table) are in
`docs/ARCHITECTURE.md` §6-§9; this page lists what is implemented and the
decisions made where the contract left room.

## Student - catalogue and start

| Method & path | Purpose |
|---|---|
| `GET exams` | `{server_now, exams: [...], groups: {available, upcoming, in_progress, completed, missed, closed}}`. Each exam: `id, title, description, question_count, max_score(_display), duration_seconds, timing_mode, sectional_timing, schedule{start_from,start_until,ends_at}, availability, attempt{id,status}\|null, results{scores_released,solutions_released}`. `groups` holds exam ids per availability for the UI lists. |
| `GET exams/{id}` | Pre-start page from the published snapshot: instructions, sections/subsections with question counts, max marks and distinct marking summaries with counts, navigation / timing / integrity explanations, `can_start`, `start_blocked_reason {code,message}\|null`, `attempt`. Never contains keys, solutions or grading params. |
| `POST exams/{id}/start` `{acknowledged:true, takeover?:bool}` | Start or resume (see below). |

**Availability** (per student): `in_progress`, `completed` (an attempt exists);
otherwise `available` (could start now), `upcoming` (`not_open_yet`), `missed`
(start window over, or too little time left in a window), `closed`
(administrator closed it). A *closed* exam is listed only if the student has an
attempt or the exam had already opened when it was closed; drafts are never
listed.

**Start rules** (read from `snapshot.timing`, never the draft columns):

| mode | allowed when | deadline |
|---|---|---|
| global | `opens_at <= now <= opens_at + late_entry` | `opens_at + duration` (same for all) |
| window | `now >= opens_at`, `now < closes_at`, and the full duration fits unless `allow_shortened_attempts` | `min(start + duration, closes_at)` |
| individual | `opens_at <= now <= latest_start_at` | `start + duration` |
| untimed | inside the optional window | `closes_at` or none |

Refusals are `409` with `details.start_blocked = true` and one of
`not_open_yet`, `late_entry_closed`, `insufficient_time`, `window_closed`,
`exam_closed`. Missing acknowledgement is `400 acknowledgement_required`.

**Resume**: an existing in-progress attempt is returned (never re-created).
Without `takeover` the answer is `{attempt_id, session_token: null,
requires_takeover: true, resumed: true}`; with `takeover: true` a fresh token is
issued and the previous one stops working. A submitted attempt gives
`409 already_submitted`. Resuming is always allowed, even after the start window.

## Student - attempt

| Method & path | Purpose |
|---|---|
| `GET attempts/{id}` | Console state exactly as ARCHITECTURE §8. Lazy expiry runs first. `session.is_current` compares `X-Attempt-Session` with the active token. |
| `GET attempts/{id}/clock` | `{server_now, deadline_at, status, section_windows, current_section_id, section_states}` |
| `POST attempts/{id}/takeover` | `{session_token}`; event `session_takeover`. |
| `PUT attempts/{id}/responses/{qkey}` | Body `{payload?, marked_for_review?, base_revision, op_id, commit?}`. `payload` absent = unchanged, `null` = clear. Returns `{revision, payload, marked_for_review, locked, saved_at}`. |
| `POST attempts/{id}/navigate` `{question_key, op_id?}` | Moves the current question; returns the `nav` block. |
| `POST attempts/{id}/finish-section` `{section_id}` | Locks a section early (sequential sections / sectional timing). Returns `nav` plus `section_states`. |
| `POST attempts/{id}/events` | `{events:[{id, kind, question_key?, client_ts?, payload?}]}`, max 50, client-safe kinds only. Returns `{accepted, duplicates}`. |
| `POST attempts/{id}/visibility` | `{period_id, hidden_at, visible_at, duration_ms}` -> `{violation_count, limit, remaining, exceeded, action: none\|warn\|auto_submitted, duplicate}`. |
| `POST attempts/{id}/submit` | Idempotent; returns the receipt. |
| `GET attempts/{id}/receipt` | `{attempt_id, exam_title, submitted_at, reason, receipt_code, answered, marked_for_review, total_questions, responses_digest, digest_algorithm}` |

### Error codes

| status | code | meaning |
|---|---|---|
| 404 | `not_found` | unknown attempt/question, or someone else's attempt |
| 409 | `stale_revision` | `base_revision` is behind; `details` = `{revision, payload, marked_for_review, locked}` |
| 409 | `session_superseded` | another browser took over; call `takeover` |
| 409 | `attempt_closed` | submitted or past the deadline / exam closed (the attempt was finalised first); `details.submit_reason` |
| 409 | `already_submitted` | start requested after submission |
| 409 | `not_submitted` | receipt/result requested for a running attempt |
| 403 | `question_locked` | committed answer (`lock_on_commit`) or forward-only question behind the frontier |
| 403 | `section_locked` | section finished, window ended, or not open yet |
| 403 | `navigation_forbidden` | backward move in forward-only; `finish-section` where sections do not lock; finishing a section that is not current |
| 400 | `invalid_response` | payload does not fit the question (`details.path`) |
| 413 | `batch_too_large` | more than 50 telemetry events |

### Writes: how they are processed

1. The attempt row is locked; if the deadline has passed or the exam is closed
   the attempt is **submitted first** (committed) and then `attempt_closed` is
   returned. A write exactly at the deadline is rejected.
2. Session token check (`session_superseded`).
3. Idempotency: if `op_id` equals the stored `last_op_id`, the stored state is
   returned with `200` (a retried request never conflicts).
4. `base_revision` must equal the stored revision (`stale_revision`).
5. Navigation rules (`section_locked` / `question_locked`).
6. The payload is validated with `grading.api.normalize_response`.
7. Revision increases only when something changed. `commit: true` locks the
   answer when `lock_on_commit` is on **and the answer is not blank**.

Responses rows are created lazily (first visit or first write); the console
state fills in defaults for every question.

### Navigation details

* `free`: any question of an accessible section.
* `sequential_sections`: only the first unfinished section is active; later
  ones are `upcoming`; leaving requires `finish-section`.
* `forward_only`: indexes below the furthest reached are locked. Skipping ahead
  is allowed and forfeits what was skipped.
* Sectional timing: only the section whose window contains "now" is active.
  Finishing early leaves the student waiting (`nav.waiting_until`, no
  accessible questions). The **content of sections that have not opened is
  withheld** (`withheld: true`, empty content); the console refetches the
  attempt when the next window opens. In global mode windows are fixed from
  `opens_at`, so a latecomer starts inside a later section.

### Section state values

`active`, `upcoming`, `finished` (student finished it), `locked` (window ended).
For a submitted attempt all sections report `finished`.

## Student - results

| Method & path | Purpose |
|---|---|
| `GET results` | My attempts with release flags and, when scores are released, the total. |
| `GET attempts/{id}/result` | `403 results_not_released` until scores are released. Score, counts, accuracy, negative marks lost, section/subsection breakdown (marks, max, accuracy, time), time allocation, topic breakdown, `rank {rank, of}`, `cohort {n, mean, median, highest, lowest, std_dev, percentile, small_cohort, incomplete}`. No per-question data. |
| `GET attempts/{id}/review` | `403 solutions_not_released` until solutions are released. Per question in the student's order: content with the student's labels, `answer_key`, `correct_option_labels`, `solution_md`, response, score, classification, explanation, time spent. |

Definitions: *accuracy* = fully correct / attempted; *attempted* = not
unanswered; *rank* = standard competition ranking over submitted attempts
(scores 12, 8, 8, 4 rank 1, 2, 2, 4); *percentile* = percentage of participants
scoring the same or less; `small_cohort` when n < 5; `incomplete` while attempts
are still in progress. Scores are exact fractions (`"4/3"`) plus 2-dp display
strings (`"1.33"`).

## Administrator

| Method & path | Purpose |
|---|---|
| `GET exams/{id}/monitor` | Live table + counts; polling. |
| `POST exams/{id}/close` | Close and finalise all open attempts. Audit `exam.close`. |
| `POST attempts/{id}/force-submit` | Audit `attempt.force_submit`. `409 already_submitted` if done. |
| `GET attempts/{id}/events` | Event timeline (`?kind=`, `?limit=`). |
| `POST exams/{id}/release` `{scores?, solutions?}` | `true` sets (keeps an existing timestamp), `false` clears, absent leaves unchanged. Solutions need the exam closed, or past the snapshot `ends_at` with no attempt in progress; else `409 exam_still_running`. Audit `exam.release`. |
| `GET exams/{id}/results` | Rows (rank, student, score, counts, accuracy, submitted_at, reason, duration, tab switches), summary stats, 10-bin score distribution. |
| `GET exams/{id}/results.csv` | The same rows as CSV; text cells starting with `=+-@` are prefixed with `'`. |
| `GET attempts/{id}/result` | Student analytics plus per-question detail including answer key and solution. |

## Submission and expiry

`submit_attempt(attempt, reason, actor)` is idempotent and row-locked; it sets
the receipt code (10 characters from an alphabet without `0 O 1 I L`), logs the
event and grades inside the same transaction. For `expired` the recorded
`submitted_at` is the deadline, not the time of the sweep. Reasons: `manual`,
`expired`, `forced`, `integrity`, `exam_closed`.

Overdue attempts are finalised lazily on every read/write and by
`python manage.py expire_attempts` (run it every minute from cron or a loop).
