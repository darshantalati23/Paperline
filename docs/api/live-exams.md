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

**Resume**: an existing in-progress attempt is returned (never re-created; with retakes, "the" attempt
is the running one, see *Exam engine V2*).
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
| 409 | `already_submitted` | start requested after submission when `attempts.max_attempts` is 1 (otherwise `attempt_limit_reached`) |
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


<!-- BEGIN EXAM ENGINE V2 (owned by the exams/attempts modules; design in docs/v2/exam-engine.md) -->

## Exam engine V2

Everything below is additive: with default policies an exam behaves exactly as in
V1. Paths are relative to `/api/student/` or `/api/admin/` as marked. Everything
is enforced on the server for direct API calls; the console only mirrors it.

### Policies (`Exam.policies`, snapshot `policies`)

| key | values (default) | meaning |
|---|---|---|
| `attempts.max_attempts` | int >= 1 or `null` (`1`) | Attempts per student; `null` = unlimited. |
| `attempts.ranking` | `first \| latest \| highest` (`first`) | Which submitted attempt counts for ranks/cohorts (read by results; never affects who may start). |
| `attempts.cooldown_minutes` | int >= 0 (`0`) | Minimum wait after a *submitted* attempt (counted from `submitted_at`). |
| `sections.early_finish` | bool (`true`) | `false`: `finish-section` -> `403 early_finish_disabled` (sectional timing; sequential non-sectional exams reject `false` in validation). |
| `sections.unused_time` | `forfeit \| carry_forward` (`forfeit`) | `carry_forward` (individual-start sectional exams only): finishing a section early ends its window now and opens the next window now, **keeping the next window's original end** - the unused time is added to the next section; the deadline is unchanged. |
| `warnings.milestones_minutes` | list of distinct ints 1-600, max 10 (`[]`) | Extra "N minutes left" warnings (stored sorted, largest first). |
| `question_timer_seconds` | int 5-7200 or `null` (`null`) | Time allowed per question (see *Per-question timers*). |
| `section_choice` | `null` or `{choose: K, section_ids: [section node ids]}` | Student must select exactly K of these top-level sections. |
| `navigation.read_only_revisit` | bool (`false`) | After leaving a question it is view-only. |
| `integrity.fullscreen` | `off \| prompt \| required` (`off`) | Expectation reported to the console. |
| `Exam.hard_close` (column, `PATCH exams/{id}`) | bool (`false`) | With `closes_at`: no attempt may run past `closes_at` (accommodations and retakes included). |

### Node policies (`SectionNode.settings`, validated on `POST/PATCH exams/{id}/nodes`)

```json
{"shuffle": true, "navigation": "free|sequential|forward_only", "read_only_revisit": false,
 "question_timer_seconds": 30, "response_limit": {"count": 5, "mode": "limit|best_of"}, "pool": {"draw": 10}}
```

Only the keys a node sets are stored (`{}` = inherit everything); the legacy
`{"questions": false}` is stored as `{"shuffle": false}`. Invalid settings are
`400 validation_error` with `details.settings`.

**Inheritance** (`apps.exams.policies.effective_policy`): exam policy, overridden
by the section's settings, overridden by the subsection's; first set value wins.
`navigation`, `read_only_revisit`, `question_timer_seconds` (`0` cancels an
inherited timer) and `shuffle` inherit; `response_limit` and `pool` belong to the
node that declares them (a section's limit counts its subsections' questions too;
its pool draws from the section's *own* questions).
Navigation at question level: `free` any order; `forward_only` questions before the
furthest question reached **inside the node that sets it** are locked
(`403 question_locked` on write, `403 navigation_forbidden` on navigate; the exam-level
`forward_only` keeps using the exam-wide frontier); `sequential` no skipping ahead
(one question beyond the furthest entered one may be *entered*; only entered ones may be
*written*; revisits are allowed). Exam `sequential_sections` governs sections only and behaves
as `free` for questions.

### Retakes

`POST student exams/{id}/start` decisions, in order (all under the exam row lock, so
simultaneous starts by one student create exactly one attempt):

1. A running attempt is finalised if overdue, else resumed (unchanged V1 semantics).
2. No attempt yet: the normal timing rules; creates attempt `number` 1.
3. All attempts submitted - refusals are `409` with `details.start_blocked = true`:
   `already_submitted` (`max_attempts` is 1; V1 code), `attempt_limit_reached`
   (`details.attempts_used`, `details.max_attempts`), `exam_closed`,
   `retake_closed_after_release` (answer-revealing release has happened - `solutions_released_at`
   or the release policy's `answers`/`solutions` - and the exam is not practice),
   `cooldown_active` (`details.available_at`, `details.seconds_remaining`), then the same
   timing refusals as a first attempt (`not_open_yet`, `late_entry_closed`, `insufficient_time`, `window_closed`).
   *Practice* = `max_attempts: null` and `timing_mode: untimed`; only practice exams accept retakes after release.
4. Otherwise a new attempt with `number = previous + 1` (new seed, new pool draw). The response
   adds `attempt_number`.

`Attempt.number` is unique per (exam, user); at most one attempt per (exam, user) is
`in_progress` (partial unique index). Existing attempts migrate to `number = 1`.

Catalogue rows (`GET exams`) keep `attempt` (now `{id, status, number}`: the running attempt, else the
latest) and add:

```json
"attempts": {"used": 1, "max": 3, "remaining": 2, "cooldown_minutes": 10, "ranking": "first",
  "can_retake": false, "retake_blocked_reason": {"code": "cooldown_active", "message": "...", "details": {"available_at": "ISO", "seconds_remaining": 600}},
  "history": [{"id": "uuid", "number": 1, "status": "submitted", "started_at": "ISO", "submitted_at": "ISO", "submit_reason": "manual"}]}
```

`availability` stays `completed` while no attempt runs; the console offers *Retake* when `can_retake`.
`question_count`/`max_score` describe what an attempt *delivers* (pools, limits, choice applied).
`GET exams/{id}` adds the same `attempts` block, `bank_question_count`, `section_rules`,
`question_timer_seconds`, `section_choice`, `timing.hard_close`, `navigation.read_only_revisit`; per section/subsection
`response_limit`, `navigation`, `choice`; section counts are the delivered counts. `can_start` /
`start_blocked_reason` apply to the *next* attempt (resume of a running one is always allowed).

### Console state additions (`GET attempts/{id}`, `GET attempts/{id}/clock`)

* `attempt`: `number`, `extra_seconds`, `paused`, `paused_at`, `paused_total_seconds`. `clock` adds `paused`, `paused_at`, `extra_seconds`.
  While paused all section states and `nav` are computed at `paused_at`, `server_now` keeps moving, and
  `deadline_at` is the *pre-resume* deadline (it moves on resume). Keep the timer frozen while `paused`.
* `paper.sections[i]`: `choice` (bool), `policy`; `paper.sections[i].subsections[j].policy`:
  `{navigation, navigation_source: exam|section|subsection, read_only_revisit, question_timer_seconds, shuffle_questions, response_limit: {count, mode, answered}|null}`.
* `nav.read_only_question_keys`: questions that are view-only (`read_only_revisit`).
* `question_timers`: `{qkey: {limit_seconds, used_seconds, remaining_seconds, expired}}` for questions that have a timer
  (the open question's `used_seconds` includes the running interval at `server_now`).
* `response_limits`: `[{node_id, count, mode, answered}]` for nodes with a limit.
* `choice`: `null` or `{choose, sections: [{id, title}], selected: [ids]|null, pending: bool}`. While `pending`, choice
  sections have state `choice_pending` and are not accessible; after selection the unselected sections disappear from `paper`.
* `warnings`: the policy plus `milestones: [{kind: halfway|final|final_minute|milestone, minutes_remaining, at: ISO}]` as absolute instants
  (coinciding instants are listed once; after a pause/resume or deadline adjustment the list reflects the new deadline).
* Section `state` gains `choice_pending` and `not_selected` (normally pruned).

### Optional questions and sections

| Method & path | Purpose |
|---|---|
| `POST student attempts/{id}/select-sections` `{section_ids}` | Choose exactly `choose` of `section_choice.section_ids` (needs the session token). Final: the same set again is `200` (retry), another set is `409 selection_final`; wrong count/ids `400 invalid_selection`; no policy `400 no_section_choice`. Records `sections_selected`. Returns `{selected, nav, section_states}`; refetch the attempt. |

* `response_limit.mode = limit`: answering a question in a node that already has `count` other answered questions ->
  `409 response_limit_reached` (`details {node_id, count, answered}`). Clearing an answer frees a slot; a review mark alone is not an answer.
* `mode = best_of`: unrestricted answering; grading counts the best `count` (see delivery API).
* Writes/navigation into a choice section before selection or into an unselected one -> `403 section_not_selected`.
  At submit without a selection the choice sections are removed from the delivered paper.

**Delivery API for other modules** (`apps.attempts.delivery`): `delivered_keys(attempt)` (counted questions, presentation order;
excludes pending/unselected choice sections), `selected_sections(attempt)` (`None` no policy, `[]` not chosen yet, else ids),
`scoring_groups(attempt)` (a partition of delivered keys into `{keys, best_of: N|None, node_id}`; best-of nodes are one group with
`best_of = count`, every other question a singleton), `best_of_groups(attempt)` (only the best-of ones),
`attempt_max_score(attempt)` (exact `Fraction`: delivered maxima, nodes with a limit contribute their `count` largest maxima,
subsection limits applied first; with a choice policy and no selection the `choose` largest choice sections are assumed).

### Pools and variants

Per attempt a seed is generated (`ordering["seed"]`, hex string; never sent to students) and everything random derives from it, so the
paper is reproducible from snapshot + seed. Order of work: pools/variants -> shuffles. In a node: items sharing a non-empty
`ExamItem.variant_key` are alternatives (one is delivered; a pinned alternative wins); `pin_position` items are always delivered; passage
groups are drawn whole; `pool.draw` = number of *questions* delivered; non-pinned slots are drawn at random while they fit.
`Attempt.ordering["sections"]` holds only delivered questions; the console numbers them consecutively; a write to an undelivered
question is `404 not_found`. Question keys are the real question ids (stable). Authoring: `PATCH exams/{id}/items/{iid}` accepts `variant_key`,
the tree items expose it, bulk actions below set it.

### Timing and administration

**Accommodations** (`Accommodation(exam, user, extra_seconds, note)`, applies to attempts started afterwards, stored as `Attempt.extra_seconds`).
Deadline = V1 deadline + extra; then capped at `closes_at` if the exam has `hard_close` (also for attempts without extra time). Without
`hard_close` an accommodation may run past `closes_at`. Manual `POST exams/{id}/close` always finalises everything. The start rule uses the base
duration (an accommodation never makes a start impossible). A running attempt is changed with *adjust-deadline*.

**Per-question timers.** The server accumulates time between `navigate` enter/exit of a question (only for questions that have a timer, frozen
while paused). When `used >= limit`: writes -> `403 question_time_expired` (the first detection records `question_timer_expired` once, committed);
viewing/navigating stay allowed; a missed timer never blocks `submit`.

**Read-only revisit.** A question becomes read-only when the student navigates away from it (or finishes its section); afterwards writes ->
`403 read_only_revisit` even if the question is open again. A question never navigated away from stays editable. The console must finish saving before navigating.

**Early finish / carry-forward** see policies. **Pause**: writes (`PUT responses`, `navigate`, `finish-section`, `select-sections`) -> `409 attempt_paused`
(`details.paused_at`); telemetry, heartbeats, `takeover` and `submit` keep working; the sweep and lazy expiry ignore the deadline of a paused attempt;
closing the exam still finalises it.

| Method & path | Purpose |
|---|---|
| `GET admin exams/{id}/accommodations` | `{results: [{id, exam_id, user {id, username, display_name, email}, extra_seconds, note, created_at, updated_at, running_attempt_id}]}` |
| `POST admin exams/{id}/accommodations` `{user_id\|email\|username, extra_seconds (1-86400), note?}` | `201`; `409 accommodation_exists` (one per student); `400` unknown/non-student user; `409 exam_closed`. Audit `accommodation.create`. |
| `PATCH admin exams/{id}/accommodations/{aid}` `{extra_seconds?, note?}` / `DELETE` | Audit `accommodation.update` / `.delete`. Never touches running attempts. |
| `GET admin attempts/{id}/timing` | `{attempt_id, status, number, started_at, deadline_at, extra_seconds, paused, paused_at, paused_total_seconds, section_windows, adjustments: [{kind: attempt_paused\|attempt_unpaused\|deadline_adjusted, at, ...event payload}]}` |
| `POST admin attempts/{id}/pause` `{reason?}` | Freezes the clock. `409 already_paused`, `409 already_submitted`. Event `attempt_paused`, audit `attempt.pause`. Returns the timing object above. |
| `POST admin attempts/{id}/resume` `{reason?}` | Moves `deadline_at` and the not-yet-ended section windows later by the paused time (not capped by a hard close); `paused_total_seconds` grows. `409 not_paused`. Event `attempt_unpaused {paused_seconds, deadline_at}`, audit `attempt.resume`. |
| `POST admin attempts/{id}/adjust-deadline` `{extra_seconds \| deadline_at, reason?}` | Exactly one of the two (`extra_seconds` may be negative, within one day). The new deadline must be in the future (`400 deadline_in_past`; use force-submit to end), not past a hard close (`400 beyond_hard_close`), and in sectional exams after the last window's start (`400 deadline_before_section`); the last window ends with it. Event `deadline_adjusted {previous, new, delta_seconds, reason, actor_id}`, audit `attempt.adjust_deadline`. Overdue attempts are finalised first (`409 already_submitted`). |
| `POST admin exams/{id}/force-submit` `{attempt_ids}` (max 500) | Bulk `forced` submission, each in its own transaction: `{submitted: [{attempt_id, status, submit_reason}], skipped: [{attempt_id, reason: not_found\|already_submitted}]}` (ids of other exams are `not_found`). Audit `attempt.force_submit` per attempt and `exam.force_submit_bulk`. The single-attempt `POST attempts/{id}/force-submit` is unchanged. |

### Authoring endpoints

| Method & path | Purpose |
|---|---|
| `POST admin exams/{id}/items/bulk` `{item_ids, action: move\|remove\|pin\|unpin\|set_variant, node_id?, variant_key?}` | All-or-nothing. `move` appends in current order to `node_id`; `set_variant` with `""` clears. `{action, count, tree}`; `400` for unknown ids (nothing changes). Audit `exam.items_bulk`. |
| `POST admin exams/{id}/items/duplicate` `{item_ids}` | Copies the bank questions (new ids, empty `external_id`, title `... (copy)`, verification reset) and places each copy right after its original (same node, same pin, no variant key). `201 {created_item_ids, tree}`. Audit `exam.items_duplicate`. |
| `POST admin exams/{id}/save-as-template` `{name, description?}` | Stores structure + node policies + exam policies + timing defaults (no questions, no dates; `section_choice` stored by section position). `201` template. |
| `GET admin exam-templates` | `{templates: [{id: "user:<uuid>", key, label, name, description, built_in: false, section_titles, timing_mode, created_by, created_at}]}` |
| `DELETE admin exam-templates/{uuid}` | `204`. |
| `POST admin exams` `{title, template}` | `template` is a built-in key or `user:<uuid>`; unknown -> `400`. `template_key` of the exam is stored as given. |
| `PATCH admin exams/{id}` | Accepts `hard_close`. Exam objects expose `hard_close`. |
| `GET admin exams/{id}/tree` | Items add `variant_key`. |

### Validation report (`GET admin exams/{id}/summary`, run before publish)

New data: per question row `min_score`, `variant_key`, `verification_status`; `totals.min_score` (`null` when a question is invalid),
`totals.delivered {question_count, max_score}` (pools/limits/choice applied); top-level `duplicates [{hash, items: [{item_id, question_id,
external_id, number}]}]`, `unverified [{item_id, question_id, external_id, number, status}]` (any status other than `verified`),
`missing_assets [{asset_id, used_in: [...]}]`. Issues (`level`, `code`, `message`, optional `node_id`/`item_id(s)`/`path`):

| level | codes |
|---|---|
| error | `node_policies_invalid`, `response_limit_exceeds_items`, `best_of_nested`, `pool_draw_exceeds_candidates`, `pool_pinned_exceeds_draw`, `pool_unequal_marks`, `pool_unequal_sizes`, `pool_draw_unreachable`, `variant_unequal_marks`, `variant_cross_node`, `variant_in_passage`, `carry_forward_global`, `early_finish_required`, `choice_unknown_section`, `late_entry_exceeds_duration`, `hard_close_needs_closes_at`, `hard_close_before_end` (global; also `latest_start_after_close` with a hard close), `asset_missing`, plus the V1 timing errors |
| warning | `response_limit_unequal_marks`, `response_limit_no_effect`, `pool_draws_everything`, `variant_single`, `choice_unequal_marks`, `choice_chooses_all`, `choice_sectional_dead_time`, `carry_forward_no_sections`, `early_finish_ignored`, `retakes_global`, `retake_settings_unused`, `milestone_beyond_duration`, `question_timers_exceed_duration`, `latest_start_after_close`, `hard_close_before_end` (individual), `duplicate_items`, `questions_unverified` |

### Response history

Every *actual* change writes `response_changed` or `response_cleared` with `payload = {"payload": <normalised answer or null>, "marked_for_review": bool,
"revision": n}`; a review-flag-only change writes `review_changed {revision, marked}`; unchanged saves and retried `op_id`s write nothing. Events from before V2
have an empty payload.

### Error codes added

| status | code | meaning |
|---|---|---|
| 409 | `attempt_limit_reached`, `cooldown_active`, `retake_closed_after_release`, `exam_closed` | retake refusals (see *Retakes*) |
| 409 | `response_limit_reached` | (N+1)-th answered question of a limited node |
| 409 | `attempt_paused` | write while paused |
| 409 | `selection_final` | section selection already made |
| 409 | `already_paused`, `not_paused`, `accommodation_exists` | admin operations |
| 403 | `section_not_selected` | choice section not selected / not yet selected |
| 403 | `read_only_revisit`, `question_time_expired`, `early_finish_disabled` | see above |
| 400 | `invalid_selection`, `no_section_choice`, `deadline_in_past`, `beyond_hard_close`, `deadline_before_section`, `no_deadline` | validation |

<!-- END EXAM ENGINE V2 -->

<!-- BEGIN RESULTS V2 (owned by the results module; design in docs/v2/results.md) -->

## Results V2

Paths below are relative to `/api/student/` or `/api/admin/` as marked. Marks are
exact strings plus 2-dp display strings (`{"exact": "4/3", "display": "1.33"}`).
Errors use the uniform error shape.

### Grading status, errors and retry

Every submitted attempt has a grading status `pending | graded | error`
(`apps.results.services.grading_status(attempt)`). A question that raises while
grading is stored with `status = "error"` and **no score and no classification**;
the attempt becomes `error`, its score cache (`total_score*`, `graded_at`) stays
empty, an `AuditLog` entry `grading.error` records the exception class and
message (never student data), and the submission itself is kept. Releases are
refused (`409 grading_incomplete`) while any submitted attempt is `error` or
`pending`. Students see `result_state: "pending_review"` and no score.

| Method & path | Purpose |
|---|---|
| `GET admin exams/{id}/grading-issues` | `{counts: {graded, error, pending, total, problems}, attempts: [{attempt_id, student, status: error\|pending\|stale, errors: [{question_key, error_class, message}], updated_at}]}`. |
| `POST admin exams/{id}/regrade-errors` `{reason?}` | Re-grades every error/pending/stale attempt as a new `retry` grade run. `{run, retried, fixed, still_error, attempts}`. Audit `grading.retry`. `409 regrade_in_progress` if a regrade/retry is running. |
| `POST admin attempts/{id}/retry-grading` `{reason?}` | Same for one attempt. |
| `GET admin exams/{id}/results` | Adds `grading_issues {error, pending, total}`, `grade_run`, `summary.ranking_policy`, `summary.attempts_total`; rows add `attempt_number`, `counts_for_ranking`, `grade_revision`. |

### Grade runs and regrading

Every grading, retry and regrade belongs to a `GradeRun` (`number` is the public
*grade revision*). Per-question results are preserved as immutable revisions;
the current rows (what all analytics read) follow the latest run. Published
snapshots and submitted responses are never modified.

| Method & path | Purpose |
|---|---|
| `GET admin exams/{id}/grade-runs` | `{current_run, effective_adjustments, grading, runs: [{number, kind, reason, actor, created_at, adjustments, summary, attempts}]}`. |
| `GET admin attempts/{id}/grade-history` | Per run: status, total, max and every question's score/classification at that time. |
| `POST admin exams/{id}/regrade/preview` `{adjustments, reason?}` | Computes without writing. Returns `preview_token`, `summary {attempts, changed, unchanged, errors, max_changed, rank_changed, gained, lost, total_delta, questions: {key: {attempts_changed, classification_moves}}}` and `rows` (per attempt: `old`/`new` `{total, max, rank}`, `delta`, `max_changed`, `rank_change` (positive = moved up), `classification_changes`, `errors`). |
| `POST admin exams/{id}/regrade/apply` `{adjustments, reason, preview_token}` | Atomic. `400` without reason/token; `409 preview_stale` if the outcome differs from the preview; `409 regrade_would_error` if any attempt would error; `409 regrade_in_progress` for a concurrent regrade. Creates a `regrade` run, records immutable adjustments, audit `grading.regrade`. Returns `{run, summary, preview_token}`. |

Adjustments (`question_key` always required; later ones in the list apply on top of earlier ones):

| `kind` | Fields | Effect |
|---|---|---|
| `replace_key` | `answer_key` | New key for the question (validated by the grading module); resets earlier accept/tolerance additions. |
| `accept_answers` | `values` (+ `field` for `multi_numerical`) | mcq: option ids; msq: list of option-id lists (accepted sets); text: strings; numerical: numbers or numeric rule objects. |
| `numeric_tolerance` | `absolute` or `relative` | Exact/tolerance rules of a numerical question become that tolerance. |
| `award_full` | `scope: "attempted" \| "all"` (explicit) | Full marks for those who answered / for everyone. |
| `drop` | - | Excluded from score **and** maximum. |
| `marking_params` | `params` | Shallow merge over the question's marking parameters (e.g. `{"incorrect": "-2"}`). |
| `reset` | - | Removes every override of the question. |

Question rows gain `status` (`graded | error | dropped`) and `counted` (false when
a best-of-N rule excluded the question: shown, not summed).

### Totals with delivery

The delivered set, best-of groups and section choice come from
`apps.attempts.delivery`. Totals = sum of counted graded questions; the maximum is
the sum of their maxima (so a dropped or best-of-excluded question lowers it).
Best-of-N: the N highest scores of a group count; ties by earlier position.

### Retake ranking

`policies.attempts.ranking` (`first | latest | highest`, snapshot value) selects
one submitted attempt per student for ranks, cohort statistics and
`counts_for_ranking`. `highest` ties go to the earlier attempt. All attempts stay
listed in `GET student results` and the admin table (non-counted rows have
`rank: null`). Standard competition ranking ("1224") applies across students.

### Release policy

| Method & path | Purpose |
|---|---|
| `GET admin exams/{id}/release` | `{scores_released, solutions_released, *_at, policy: {mode, release_at, flags, effective, released_at, pending, blocked}}`; evaluates scheduled releases. |
| `POST admin exams/{id}/release` | Body (all optional): V1 `{scores, solutions}` (`scores` = scores+breakdown+ranks+cohort; `solutions` = responses+answers+solutions), `flags: {scores, breakdown, responses, answers, solutions, ranks, cohort}`, `mode: manual\|after_close\|scheduled`, `release_at` (ISO, required for `scheduled`). `false` withdraws. Audit `exam.release`. |

Errors: `409 exam_still_running` (an answer-revealing flag - `responses`,
`answers`, `solutions` - while anybody could still attempt: open start window,
attempt in progress, retake or accommodation inside the window; manual mode),
`409 grading_incomplete`, `409 not_published`. In `after_close` / `scheduled`
mode flags wait (they are `pending`, with `blocked` explaining why) and are
materialised lazily on any read and by `manage.py apply_scheduled_releases`
(idempotent). A released flag stays released until withdrawn. `Exam.scores_released_at`
and `solutions_released_at` mirror the `scores` and `solutions` flags.

Student endpoints honour the flags:

| Flag | Controls |
|---|---|
| `scores` | `GET attempts/{id}/result` (else `403 results_not_released`); `score`, `grade_revision`, `visible`. |
| `breakdown` | `counts`, `accuracy`, `negative_marks_lost`, `time_spent_seconds`, `sections`, `time_allocation`, `topics`. |
| `ranks` / `cohort` | `rank {rank, of, counts_for_ranking, ranking_policy, percentile}` / `cohort {n, mean, median, highest, lowest, std_dev, small_cohort, incomplete[, percentile]}`. |
| `responses` | In `attempts/{id}/review`: `response`, `score`, `max_score`, `classification`, `time_spent_seconds`. |
| `answers` | `answer_key`, `correct_option_labels`, `explanation`. |
| `solutions` | `solution_md`. |

`review` returns `403 solutions_not_released` when none of `responses|answers|solutions`
is effective, and `409 result_pending_review` while grading is incomplete.
`GET student results` rows add `attempt_number`, `result_state`
(`in_progress | not_released | pending_review | available`), `visible`, `review_available`,
`grade_revision`.

### Appeals

| Method & path | Purpose |
|---|---|
| `POST student attempts/{id}/appeals` `{question_key, category, message}` | `201`. Categories: `wrong_key, ambiguous, content_error, wrong_marking, technical, other`. Needs a submitted own attempt and released scores (`403 results_not_released`); `409 appeal_exists` while one is open/under review for the question; `429 rate_limited` (10/hour, 30/attempt); message <= 2000 chars. |
| `GET student attempts/{id}/appeals` | The student's reports for that attempt, with status and admin response. |
| `GET admin exams/{id}/appeals` `?status=` | `{counts, appeals: [...]}` with student and question title. |
| `PATCH admin appeals/{id}` `{status?, admin_response?, regrade_run_id?}` | `open -> under_review -> accepted \| rejected -> resolved`. `rejected` needs `admin_response`; `409 invalid_transition`; the run must belong to the same exam. |

CSV (`results.csv`) appends `attempt_number, counts_for_ranking, grade_revision`.

<!-- END RESULTS V2 -->
