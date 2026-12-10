# Paperline V2 — Shared Contracts

Binding decisions shared by every V2 module. They extend (never replace)
`docs/ARCHITECTURE.md`. If an implementation must deviate, document the
deviation here in the same commit.

## 0. Ownership (migrations stay conflict-free)

| Module (app) | Owns models/migrations in | Notes |
|---|---|---|
| Accounts & platform | `accounts`, `common`, `paperline/settings.py`, deployment files | email auth, demo profile, provisioning, security middleware, throttling config |
| Grading engine | `grading` | new numeric rules, cardinality, threshold/group strategies, preset builder UI |
| Exam engine | `exams`, `attempts` | policies v2, retakes, optional/choice, pools, accommodations, pause, templates, response history |
| Results | `results` | grading status, grade runs/regrades, release policy, appeals |
| Analytics | `analytics` (new, no models unless needed), `integrity` | time reconstruction, heartbeats, student/admin analytics APIs |
| Content | `questions`, `imports` | verification states, asset/staging cleanup, ZIP v1.1, validator, prompt, bulk question ops |
| Learning | `learning` (new) | notebook, bookmarks, notes, practice sessions |

Every time-sensitive decision uses `apps.common.clock.now()`. Numbers that are
marks are exact strings. Errors use the uniform error shape.

## 1. Accounts

* `User.email` is the login identifier: trimmed + lower-cased on save, unique
  case-insensitively (`UniqueConstraint(Lower("email"))`). `username` remains
  as an internal/legacy identifier (auto-derived from email for new users).
* Existing users without an email receive `<username>@legacy.paperline.invalid`
  in a data migration (never deliverable, clearly marked); duplicates after
  normalisation get a `+<id>` suffix. No attempts or exams are touched.
* `POST /api/auth/login {email, password}`; `{username, password}` still
  accepted for legacy accounts. `POST /api/auth/register {email, password,
  display_name}` (students only, full password validation). `serialize_user`
  adds `email`.
* Demo profile: `manage.py seed_demo --profile local-demo` (or
  `PAPERLINE_DEMO_PROFILE=local-demo`) creates/updates `admin@paperline.com`
  (admin), `a@paperline.com`, `b@paperline.com`, `c@paperline.com`
  (students), password `1234` set directly (validators are *not* changed).
  Refused when `DEBUG` is off unless the explicit local profile flag is given;
  legacy `setter/asha/rohan` are migrated to `admin@/a@/b@` (attempts kept).

Implemented deviations/additions (platform module): duplicate registration
email → `400 email_taken`; login lockout after 10 failures per IP+email in
15 minutes → `429 too_many_attempts`; `GET /api/ready` (database + storage
readiness, 503 on failure); `PAPERLINE_TRUSTED_PROXIES` controls how many
proxy hops are trusted for client IPs (`2` behind Vercel → Render).

## 2. Exam policies v2 (`apps/exams/policies.py`)

New keys (all optional; defaults reproduce V1 behaviour exactly):

```json
{
  "attempts": {"max_attempts": 1, "ranking": "first", "cooldown_minutes": 0},
  "sections": {"early_finish": true, "unused_time": "forfeit"},
  "warnings": {"halfway": true, "final_minutes": 5, "milestones_minutes": []},
  "question_timer_seconds": null,
  "section_choice": null,
  "integrity": {"tab_switch_limit": 3, "on_exceed": "log", "debounce_ms": 1500, "fullscreen": "off"}
}
```

* `attempts.max_attempts`: integer ≥ 1 or `null` (unlimited practice).
  `ranking`: `first | latest | highest` — which submitted attempt per student
  counts for ranks/cohorts. Exactly one in-progress attempt per (exam, user).
* `sections.unused_time`: `forfeit` (V1) or `carry_forward` (individual-start
  sectional exams only; validation rejects it for global mode).
* `section_choice`: `{"choose": K, "section_ids": [...]}` — the student must
  select exactly K of these sections (selection is final). Writes into an
  unselected choice section → `403 section_not_selected`. Validation warns
  when choice sections have different maximum marks.

Node policies (`SectionNode.settings`, validated by `NodePolicies`):

```json
{
  "shuffle": true,
  "navigation": "free | sequential | forward_only",
  "read_only_revisit": false,
  "question_timer_seconds": null,
  "response_limit": {"count": 5, "mode": "limit | best_of"},
  "pool": {"draw": 10}
}
```

* `response_limit.mode = limit`: at most `count` answered questions in the
  node; the next answer → `409 response_limit_reached`. `best_of`: any number
  may be answered; only the best `count` scores count (grading-time rule).
* `pool.draw`: deliver `draw` items from the node per attempt, chosen with the
  attempt's persisted seed. Pinned items are always delivered; items sharing
  `ExamItem.variant_key` are alternatives (one delivered); passage groups move
  as a block. Validation requires equal maximum marks among interchangeable
  items (error) so totals stay fair.

## 3. Attempts

* Event kinds for V2 (heartbeat, focus, fullscreen, pause, deadline
  adjustment, section selection, question timer, announcements, instructions/
  calculator close) already exist in `integrity.EventKind` (migration 0003);
  record them with `apps.integrity.services.record_event`.
* `Attempt.number` (1-based per exam+user); constraint: one `in_progress`
  attempt per (exam, user) (partial unique index); `UniqueConstraint(exam,
  user, number)`. Existing rows get `number = 1` in the migration.
* Delivered question set = `attempt.ordering["sections"]` (after pools and
  choices). Maximum marks for an attempt are computed from the delivered set
  and its rules; results and analytics never use snapshot totals directly.
* `Attempt.ordering["seed"]` persists the per-attempt seed.
* Accommodations: `exams.Accommodation(exam, user, extra_seconds, note)`
  applies to attempts started afterwards; `Attempt.extra_seconds` stores what
  was applied. Admin deadline adjustment endpoint changes `deadline_at` of one
  in-progress attempt (audit logged).
* Hard close: an accommodation may extend an individual attempt beyond the
  exam's normal end, **but never beyond `closes_at` when the admin has set a
  hard close**, and manual "close exam" always finalises everything.
* Exceptional pause: admin `POST attempts/{id}/pause|resume`. While paused,
  writes → `409 attempt_paused`; resume shifts `deadline_at` (and the attempt's
  future section windows) by the paused duration. Paused time is recorded.
* Response history: every successful save records an `AttemptEvent`
  `response_changed` (or `response_cleared`) with `payload =
  {"payload": <normalised>, "marked_for_review": bool, "revision": n}`.
  Events written before V2 lack `payload` → analytics report "unavailable".

## 4. Results

* Grading status `pending | graded | error` per attempt is stored by the
  **results** module (its own model; the attempts app's existing
  `graded_at/total_score*` columns stay as the current-score cache) and read
  through `apps.results.services.grading_status(attempt)`. A question that
  raises during grading is stored with `status = "error"` (no score
  classification), the attempt becomes `error`, an `AuditLog` entry
  `grading.error` is written, and admins can retry. Releases are refused while any counted attempt is
  `error` or `pending`.
* Grade history is immutable: every grading or regrade creates a `GradeRun`;
  previous per-question results are preserved (never deleted). Current results
  are the latest run.
* Release policy (`results.ReleasePolicy`, one per exam): independent flags
  `scores, breakdown, responses, answers, solutions, ranks, cohort`; mode
  `manual | after_close | scheduled(release_at)`. The V1 timestamps on `Exam`
  remain in sync for backward compatibility. Answer-revealing flags are
  refused while any eligible participant could still attempt (including
  retakes).

## 5. Analytics and telemetry

* `POST /api/student/attempts/{id}/heartbeat {visible, focused,
  question_key, client_ts}` — accepted at most once per 15 s per attempt
  (excess → `429`), requires the session token, stored as a bounded
  `heartbeat` event.
* Time reconstruction (deterministic, `apps/analytics/timeline.py`) splits
  elapsed attempt time into: question foreground time, hidden time, offline
  gaps (no heartbeat/events > 45 s), instructions/calculator intervals where
  observed, and unattributed time — capped at section/attempt boundaries.
  Viewing time is never called solving time or effort.

## 6. URL prefixes (new)

* `/api/student/analytics/...`, `/api/admin/analytics/...` → `apps.analytics`
* `/api/student/learning/...` → `apps.learning`
