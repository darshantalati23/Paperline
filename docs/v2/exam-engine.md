# Exam engine V2 (`exams`, `attempts`)

Design notes for the V2 exam engine. The endpoint-level reference is the
"Exam engine V2" section of `docs/api/live-exams.md`; the shared rules are in
`docs/V2-CONTRACTS.md` §2-§3. Defaults reproduce V1 exactly (all V1 tests pass
unchanged).

## Data model and migrations

| Migration | Changes |
|---|---|
| `exams.0002_v2_engine` | `Exam.hard_close`, `Exam.template_key` widened to 64, `ExamItem.variant_key`, `Accommodation`, `ExamTemplate` |
| `attempts.0002_v2_engine` | `Attempt.number` (existing rows = 1), `extra_seconds`, `paused_at`, `paused_total_seconds`; drops `uniq_attempt_per_student`; adds `uniq_attempt_number (exam,user,number)` and the partial `uniq_active_attempt (exam,user) WHERE status='in_progress'` |

The migration is safe on existing data: V1 allowed exactly one attempt per
(exam, user), so number 1 and at most one running attempt hold for every row.
`attempts.tests.test_retakes::test_migration_...` migrates back to `0001`,
inserts an old-style row and migrates forward.

## Where things live

| Concern | Module |
|---|---|
| Policy models (exam + node), inheritance (`effective_policy`) | `exams/policies.py` |
| Snapshot (node policies, `variant_key`, `hard_close`, delivered totals) | `exams/snapshot.py` |
| Validation report | `exams/services.py::paper_report` + `exams/paper_checks.py` |
| Templates, accommodations, bulk item operations | `exams/services.py`, `exams/views.py` |
| Pool/variant selection, seeds, shuffling | `attempts/ordering.py` |
| Delivered set, scoring groups, maximum marks | `attempts/delivery.py` (**API for results/analytics**) |
| Navigation rules (hierarchical modes, choice, read-only, timers) | `attempts/navigation.py` (pure) |
| Start / retake / writes / events | `attempts/services.py` |
| Pause, resume, adjust deadline, bulk force-submit | `attempts/admin_ops.py`, `attempts/views_admin.py` |
| Console serialisation | `attempts/console.py`, `attempts/catalogue.py` |

## Decisions where the contract left room

* **Retake start rules** do not depend on `ranking`. After an answer-revealing
  release (`Exam.solutions_released_at`, or `ReleasePolicy.released["answers"|"solutions"]`)
  a new attempt is refused (`retake_closed_after_release`) unless the exam is
  *practice* (`max_attempts: null` and `untimed`). A retake obeys the normal timing
  rules (global exams therefore only allow retakes inside the late-entry period).
* **Hard close** is `Exam.hard_close` + `closes_at`. It caps *every* attempt's deadline
  (also those without extra time and in individual mode); accommodations never pass it;
  without it only `window` mode truncates at `closes_at` (V1). Pause/resume and
  admin deadline adjustment: resume is not capped (compensation for lost time), an explicit
  adjustment beyond a hard close is refused.
* **Carry-forward** means the *next* section opens immediately and keeps its original end
  (it gains the unused time); the attempt deadline does not move. Rejected for `global`
  timing (synchronised windows).
* **Node `navigation: sequential`** = no skipping ahead, revisits allowed (no `forward_only`
  lock); `forward_only` frontiers are tracked per overriding node (`nav_state.node_furthest`),
  the exam-level mode keeps the exam-wide frontier (V1).
* **Pools** draw questions, not slots: pinned slots are always delivered, passage groups stay
  whole, and validation makes the arithmetic exact (equal marks and sizes among drawable slots,
  reachable draw). `pin_position` therefore means "always delivered" inside a pool node and
  "keeps its authored index" under shuffling.
* **Choice sections**: the selection prunes the unselected sections from
  `ordering["sections"]` (moved to `ordering["unselected"]`, which keeps them for maximum-marks
  arithmetic), so `sequence_of(ordering)` is the delivered set as the contract says. A choice never made
  is pruned at submit. Until chosen, `attempt_max_score` assumes the `choose` largest choice sections.
* **Limits**: both modes cap a node's *maximum* at its `count` largest question maxima; only `limit`
  is enforced while answering; `best_of` is a grading rule (`scoring_groups`).
* **Per-question timers** are measured by navigation enter/exit (server clock, frozen while paused).
  Expiry is recorded (event `question_timer_expired`) on the first write attempt, on leaving the
  question, or when the console state is built after a write attempt; the lock itself is computed, not stored.
* **Read-only revisit** is based on having *left* a question (`nav_state.left`), so returning to it
  does not unlock it.
* Writes that fail (`403`/`409`) roll back, except the deliberate cases that must persist an event
  (`CommitThenRaise`): a timer expiry detected on a write.

## Integration notes for other modules

* **Results**: use `delivery.delivered_keys`, `scoring_groups`/`best_of_groups`, `attempt_max_score`
  (never `snapshot.totals`; `totals.delivered_*` is only the catalogue's expectation). The unique
  `(exam, user)` lookup is gone: filter by `number`/`status`. `submit_attempt` prunes never-chosen
  choice sections *before* calling `grade_attempt`.
* **Integrity / analytics**: new `attempt` fields for monitors: `number`, `extra_seconds`, `paused_at`,
  `paused_total_seconds`; a paused attempt must not be shown as "idle"; `deadline_at` moves on resume and
  on `deadline_adjusted`. `apps.attempts.services.run_locked_write` now defaults to `allow_paused=True`
  (heartbeats/telemetry keep working while paused). Time reconstruction should treat the interval between
  `attempt_paused` and `attempt_unpaused` events as paused time.
* **Imports**: `ExamPolicies` gained keys (`attempts`, `sections`, `warnings.milestones_minutes`,
  `question_timer_seconds`, `section_choice`, `navigation.read_only_revisit`, `integrity.fullscreen`);
  node `settings` follow `NodePolicies` (strict); `ExamItem.variant_key` and `Exam.hard_close` are new
  columns; `section_choice.section_ids` are section node ids (map them when importing).

## Tests

`apps/attempts/tests/`: `test_retakes`, `test_pools`, `test_optional`, `test_engine_timing`,
`test_response_history`, `test_concurrency` (threads with separate connections);
`apps/exams/tests/test_engine_policies` (policies, report, templates, bulk, accommodations).
