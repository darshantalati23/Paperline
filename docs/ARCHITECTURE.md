# Paperline — Architecture and Data Contracts

This document is the single reference for how Paperline is put together and
for the data shapes every module agrees on. Keep it current when contracts
change. Progress and open work are tracked in `docs/PROGRESS.md`.

> Paperline is a functional **prototype**. It is not an audited, production
> examination system. Browser telemetry is not tamper-proof (see
> `docs/INTEGRITY.md`).

---

## 1. Stack and layout

| Layer      | Choice |
|------------|--------|
| Backend    | Django 5.2, Django REST Framework, PostgreSQL (psycopg 3), pydantic v2 for JSON contracts |
| Frontend   | React 18 + TypeScript + Vite, custom CSS design tokens (+ Tailwind utilities where useful), react-router |
| Content    | Markdown rendered client-side with raw HTML **disabled** (react-markdown), KaTeX for `$…$`/`$$…$$` |
| Interaction| dnd-kit (accessible drag-and-drop), Recharts (basic analytics) |
| Auth       | Django session cookie + CSRF header, same origin (Vite proxy in dev, Django serves the built SPA in prod) |
| Runtime    | Docker Compose (`db` + `app`), WhiteNoise for static files, gunicorn |

```
backend/
  paperline/            settings, root urls, SPA view
  apps/common/          errors, permissions, audit log, markdown asset refs
  apps/accounts/        User (role: student|admin), auth endpoints, createadmin
  apps/grading/         response types, strategy registry, rule engine, presets
  apps/questions/       question bank, passage groups, private image assets
  apps/exams/           drafts (section tree), templates, validation, publish → ExamVersion
  apps/attempts/        catalogue, start/resume, timing, ordering, navigation, autosave, submit, close, monitor
  apps/integrity/       append-only attempt events, tab-switch accounting
  apps/results/         grading of attempts, release control, analytics, CSV
  apps/imports/         ZIP interchange: staging, validation, merge/commit, export, spec, AI prompt
frontend/
  src/styles/           tokens.css (design tokens), base.css
  src/lib/              api client, types, server clock, formatting
  src/components/       shared UI primitives (Button, Field, Dialog, Markdown, Table …)
  src/features/auth/    login / register
  src/features/student/ catalogue, exam intro, results, review
  src/features/console/ the fixed CBT examination console (also used for admin preview)
  src/features/admin/   exams list, paper builder, question bank, presets, imports, monitor, results
docs/                   architecture, API, grading, ZIP spec, integrity, progress
```

### Module boundaries

Modules call each other only through **service functions**, never through
another module's views:

* `grading.api` — the only entry point into grading (validation, scoring).
* `exams.snapshot` — `build_snapshot(exam)` and `student_view(snapshot)`.
* `exams.services` — draft mutations, validation report, `publish(exam, actor)`.
* `attempts.services` — `start_attempt`, `save_response`, `submit_attempt(attempt, reason, actor)`, `ensure_finalized(attempt)`.
* `results.services` — `grade_attempt(attempt)` (called inside `submit_attempt`'s transaction).

Business rules and security decisions are made on the backend only.

---

## 2. Roles and access

* **student** — public registration; sees all *published* exams; reads/writes only own attempts; sees results only when released.
* **admin** — created by `python manage.py createadmin` or the demo seed. Full authoring and monitoring.
* The role is never accepted from the client. Every view declares `IsAdminRole` or `IsStudentRole` and every object lookup is scoped (`Attempt.objects.get(pk=…, user=request.user)` for students).

---

## 3. Data model (relational core)

```
accounts.User(role, display_name)
grading.GradingPreset(key, name, is_builtin) 1─* grading.GradingPresetVersion(version, strategy, params)  [immutable]
questions.Asset(id, file, content_type, sha256 …)                         [private files]
questions.PassageGroup(id, title, content_md)
questions.Question(id, external_id, type, content_md, definition, answer_key, solution_md,
                   preset_version→GradingPresetVersion, params_override, difficulty, topics[],
                   estimated_time_seconds, shuffle_options, group→PassageGroup, revision)
exams.Exam(id, title, status, timing columns, policies{}, published_version, release timestamps, draft_revision)
exams.SectionNode(id, exam, parent?, kind=section|subsection, title, instructions_md, order, duration_seconds, settings{})
exams.ExamItem(id, exam, node, question, order, pin_position)
exams.ExamVersion(id, exam, version, snapshot{}, content_hash)            [immutable]
attempts.Attempt(id, exam, exam_version, user, status, timing, ordering{}, nav_state{}, session_token, …)
attempts.Response(attempt, question_key, payload, marked_for_review, visited, locked, revision, last_op_id)
integrity.AttemptEvent(attempt, kind, question_key, payload, client_ts, server_ts, client_event_id) [append-only]
results.QuestionResult(attempt, question_key, score, score_exact, max_score, classification, explanation, …)
common.AuditLog(actor, action, target, payload)                           [append-only]
imports.ImportJob(id, status, manifest{}, report{}, staging_dir)
```

UUID primary keys are used for everything exposed in URLs. Presets are
referenced as `<key>@<version>` (e.g. `mcq-4-1@1`).

---

## 4. Question types (definition / answer key / response)

Markdown fields support LaTeX (`$x^2$`, `$$\int$$`) and images (`![alt](asset:<uuid>)`).
Option/item/field `id`s are **stable keys chosen by the author** (default
`a`, `b`, `c` …). The letters a student sees (A/B/C/D) are computed from the
per-attempt order and are never used for grading.

| type | `definition` | `answer_key` | response `payload` |
|---|---|---|---|
| `mcq` | `{"options":[{"id":"a","content_md":"…"}, …]}` (2–10 options) | `{"correct":["b"]}` — usually one id; several = any accepted | `{"selected":"b"}` |
| `msq` | same as mcq | `{"correct":["a","c"], "accepted_sets":[["a","c","d"]]}` (`accepted_sets` optional: extra fully-correct sets) | `{"selected":["a","c"]}` |
| `true_false` | `{}` | `{"correct":true}` | `{"value":true}` |
| `numerical` | `{"unit":"m/s"?, "integer_only":false}` | `{"accepted":[Rule…], "partial":[{"match":Rule,"fraction":"1/2"}]?}` | `{"value":"2.50"}` |
| `text` | `{"max_length":200}` | `{"accepted":["Paris"], "case_sensitive":false, "normalize_whitespace":true}` | `{"value":"paris"}` |
| `matching` | `{"left":[{"id","content_md"}], "right":[{"id","content_md"}]}` | `{"pairs":{"l1":"r2", …}}` (every left id) | `{"pairs":{"l1":"r2"}}` (partial allowed) |
| `ordering` | `{"items":[{"id","content_md"}]}` | `{"order":["i3","i1","i2"]}` | `{"order":[…]}` (a permutation) |
| `multi_numerical` | `{"fields":[{"id":"f1","label":"x","unit"?}]}` | `{"fields":{"f1":{"accepted":[Rule…]}}}` | `{"values":{"f1":"3.2","f2":""}}` |

Numeric `Rule`:
```json
{"type":"exact","value":"2.5"}
{"type":"range","min":"2.4","max":"2.6","min_inclusive":true,"max_inclusive":false}
{"type":"tolerance","value":"9.8","absolute":"0.05"}
{"type":"tolerance","value":"9.8","relative":"0.01"}
```
Numbers are always JSON strings. A response of `null` means "no answer"
(also produced by *Clear Response*). Empty selections / blank strings are
normalised to `null` by `grading.api.normalize_response`.

Shared passages: questions with the same `group` share the group's
`content_md`; each is graded independently. Assertion–reason is an MCQ
authored from a template (fixed four standard options).

---

## 5. Grading

Response type evaluation produces **facts** (e.g. `correct_selected`,
`incorrect_selected`, `exact`, `components_correct`); a **strategy** turns
facts + params into a score. Strategies are registered in
`apps/grading/strategies.py`; presets pin a strategy and params.

Strategy keys and applicable types (params are strings unless noted):

| strategy | types | params |
|---|---|---|
| `fixed` | mcq, true_false, numerical, text | `correct`, `incorrect`, `unanswered` (numerical partial ranges award `correct × fraction`) |
| `fractional_negative` | mcq, true_false | `marks`, `negative_fraction` (e.g. "1/3" → wrong = −marks/3), `unanswered` |
| `msq_exact` | msq | `correct`, `incorrect`, `unanswered` (exact match against `correct` or any `accepted_sets`) |
| `msq_subset_partial` | msq | `full`, `per_correct`, `incorrect`, `unanswered` (JEE Advanced style: any wrong → `incorrect`; proper subset of correct → `per_correct × count`) |
| `msq_proportional` | msq | `full`, `incorrect`, `unanswered` (no wrong → `full × correct_selected/total_correct`) |
| `msq_weighted` | msq | `weights` ({option id: score}), `min_score`, `max_score`, `unanswered` |
| `msq_correct_minus_incorrect` | msq | `per_correct`, `per_incorrect`, `min_score`, `max_score`, `unanswered` |
| `msq_combination` | msq | `combinations` ([{`options`:[ids], `score`}]), `default`, `unanswered` |
| `msq_rules` | msq | ordered `rules`, `default`, `min_score`, `max_score` (see below) |
| `component` | matching, ordering, multi_numerical | `mode` (`all_or_nothing`/`per_component`), `full`, `per_component`, `per_wrong`, `incorrect`, `unanswered` |

### Rule engine (`msq_rules`)

Rules are evaluated top to bottom; the first rule whose condition holds
decides the score; otherwise `default` applies. The result is clamped to
`[min_score, max_score]`. No code is ever executed.

```json
{
  "rules": [
    {"label": "Blank", "when": {"type": "unanswered"}, "then": {"type": "score", "value": "0"}},
    {"label": "Any wrong option", "when": {"type": "compare", "var": "incorrect_selected", "op": ">", "value": "0"},
     "then": {"type": "score", "value": "-2"}},
    {"label": "Exact", "when": {"type": "exact_match"}, "then": {"type": "score", "value": "4"}},
    {"label": "Partial", "when": {"type": "and", "conditions": [
        {"type": "compare", "var": "correct_selected", "op": ">=", "value": "1"},
        {"type": "not", "condition": {"type": "selection_includes", "options": ["d"]}}]},
     "then": {"type": "expression", "expr": {"op": "mul", "args": [{"var": "correct_selected"}, {"const": "1"}]}}}
  ],
  "default": {"type": "score", "value": "0"},
  "min_score": "-2",
  "max_score": "4"
}
```

* Conditions: `unanswered`, `exact_match`, `compare` (`var` ∈ `correct_selected, incorrect_selected, total_selected, total_correct, total_incorrect, total_options, missed_correct`; `op` ∈ `== != < <= > >=`; `value` string number or `{"var": …}`), `selection_equals` / `selection_includes` / `selection_excludes` (`options`: ids), `and` / `or` (`conditions`), `not` (`condition`).
* Actions: `{"type":"score","value":"4"}` or `{"type":"expression","expr":Expr}` with `Expr` = `{"const":"1.5"}` | `{"var":name}` | `{"op":"add|sub|mul|div|min|max","args":[Expr…]}` (depth ≤ 6, ≤ 8 args). Division by zero evaluates to 0 (documented, deterministic).

Validation: schema, references to unknown option ids, unreachable rules, score bounds, missing default. Truth tables enumerate every subset (including the empty response) for ≤ 6 options and a representative sample otherwise.

Classification: `unanswered` (no answer), `correct` (fully correct facts), `partial` (score > 0 but not fully correct, or partial numeric range), otherwise `incorrect`.

Arithmetic is exact (`Fraction`). Display rounding: 2 dp, half-up (`grading.numbers.display_score`).

---

## 6. Examination policies, timing and navigation

`Exam.policies` (validated by `apps/exams/policies.py`; every key is optional and the
defaults reproduce V1):

```json
{
  "navigation": {"mode": "free|sequential_sections|forward_only", "lock_on_commit": false, "read_only_revisit": false},
  "shuffle": {"sections": false, "subsections": false, "questions": false, "options": false},
  "integrity": {"tab_switch_limit": 3, "on_exceed": "log|auto_submit", "debounce_ms": 1500, "fullscreen": "off|prompt|required"},
  "warnings": {"halfway": true, "final_minutes": 5, "milestones_minutes": []},
  "calculator": "none|basic|scientific",
  "attempts": {"max_attempts": 1, "ranking": "first|latest|highest", "cooldown_minutes": 0},
  "sections": {"early_finish": true, "unused_time": "forfeit|carry_forward"},
  "question_timer_seconds": null,
  "section_choice": null
}
```

`SectionNode.settings` (sections and subsections; validated by `NodePolicies`, only set keys are stored):
`shuffle`, `navigation` (`free|sequential|forward_only`), `read_only_revisit`, `question_timer_seconds`
(`0` = no limit), `response_limit {count, mode: limit|best_of}`, `pool {draw}`.
**Precedence**: exam policy, overridden by the section's settings, overridden by the subsection's
(`apps.exams.policies.effective_policy`); the server enforces the effective value on every write and
navigation. Details of every key, retakes, optional questions/sections, pools and the administrator
operations are in `docs/api/live-exams.md` ("Exam engine V2") and `docs/v2/exam-engine.md`.

### Timing modes (`Exam.timing_mode`)

| mode | required | start allowed when | attempt deadline |
|---|---|---|---|
| `untimed` | – (`opens_at`/`closes_at` optional) | within the optional window | `closes_at` or none |
| `global` | `opens_at`, `duration_seconds`, `late_entry_seconds` (0 = only at start) | `opens_at ≤ now ≤ opens_at + late_entry` | `opens_at + duration` (same for everyone) |
| `window` | `opens_at`, `closes_at`, `duration_seconds` | `opens_at ≤ now` and (`now + duration ≤ closes_at` or `allow_shortened_attempts`) and `now < closes_at` | `min(start + duration, closes_at)` |
| `individual` | `duration_seconds`, `latest_start_at` (`opens_at` optional) | `opens_at ≤ now ≤ latest_start_at` | `start + duration` |

With `Exam.hard_close` and `closes_at`, every attempt deadline is capped at `closes_at` (accommodation
time and retakes included); manual closing always finalises everything. Retakes
(`policies.attempts`) start new attempts under the same timing rules.

Sectional timing (`sectional_timing = true`): every top-level section has
`duration_seconds`; the exam duration equals their sum. Section windows are
fixed when the attempt starts — derived from `opens_at` in `global` mode and
from the attempt start otherwise. Only the section whose window contains
"now" is accessible; earlier sections are locked; unused time does not carry
forward. A student may *finish a section early* (unless `sections.early_finish` is
false): it locks immediately and they wait for the next window - or, with
`sections.unused_time = "carry_forward"` (individual-start exams), the next window opens at once and keeps
its original end. Not allowed with: section shuffling, `window`
mode with shortened attempts, `untimed`.

Navigation (`policies.navigation.mode`), enforced on every server write:

* `free` — any question in an accessible section.
* `sequential_sections` — sections in order; *Next section* (confirmed) locks the previous one.
* `forward_only` — the student may move only forward; questions before the furthest-reached position are locked.
* `lock_on_commit` — *Save & Next* commits the answer (`locked=true`); later writes are rejected.

Shuffling is generated once at attempt start with a server-side random seed
and persisted in `Attempt.ordering`. Passage groups move as one block and
keep internal order; `ExamItem.pin_position` keeps a question at its authored
index; `Question.shuffle_options=false` opts a question out of option shuffle.

All times are stored in UTC; the client displays them in the user's
timezone. Countdowns use server time (see §8).

---

## 7. Published snapshot (`ExamVersion.snapshot`)

Built by `exams.snapshot.build_snapshot(exam)` at publication. Self-contained:
grading and rendering of attempts never read the mutable draft tables.

```json
{
  "schema": "paperline.exam-snapshot.v1",
  "exam": {"id": "uuid", "title": "…", "description": "…", "instructions_md": "…", "version": 1},
  "timing": {"mode": "window", "duration_seconds": 3600, "opens_at": "ISO|null", "closes_at": "ISO|null",
             "late_entry_seconds": null, "latest_start_at": null, "allow_shortened_attempts": false,
             "sectional_timing": false},
  "policies": { "...": "ExamPolicies (all keys present)" },
  "sections": [
    {"id": "uuid", "title": "Physics", "instructions_md": "…", "duration_seconds": null,
     "settings": {}, "items": ["<qkey>", "…"],
     "subsections": [{"id": "uuid", "title": "…", "instructions_md": "…", "settings": {}, "items": ["<qkey>"]}]}
  ],
  "questions": {
    "<qkey>": {
      "key": "<qkey>", "id": "<question uuid>", "external_id": "…", "revision": 3, "type": "msq",
      "title": "…", "content_md": "…", "definition": {}, "answer_key": {}, "solution_md": "…",
      "grading": {"preset_key": "msq-jee-adv", "preset_version": 1, "strategy": "msq_subset_partial", "params": {}},
      "max_score": "4", "min_score": "-2", "marking_summary": "+4 full, +1 per correct option, −2 any wrong",
      "difficulty": "medium", "topics": ["kinematics"], "estimated_time_seconds": 120,
      "shuffle_options": true, "pin_position": false, "group_id": "uuid|null"
    }
  },
  "groups": {"<uuid>": {"id": "uuid", "title": "…", "content_md": "…"}},
  "asset_index": {"<asset uuid>": "content|solution"},
  "totals": {"question_count": 30, "max_score": "120"}
}
```

`qkey` is the question UUID as a string. `exams.snapshot.student_view(snapshot)`
removes `answer_key`, `solution_md`, `grading`, `asset_index` and every
`solution`-only asset reference. It is the **only** way question content
reaches students (attempts) and the admin preview.

---

## 8. Student attempt API (contract shared by backend and console)

Base: `/api/student/`. All unsafe requests send `X-CSRFToken`. Attempt
writes also send `X-Attempt-Session: <session_token>`.

| Method & path | Purpose |
|---|---|
| `GET exams` | Catalogue with computed availability (`available`, `upcoming`, `in_progress`, `completed`, `closed`, `missed`) |
| `GET exams/{exam_id}` | Pre-start information: instructions, structure, marking, navigation, timing, integrity |
| `POST exams/{exam_id}/start` `{"acknowledged": true}` | Start, or resume an in-progress attempt → `{attempt_id, session_token}` |
| `GET attempts/{id}` | Full console state (below) |
| `GET attempts/{id}/clock` | `{server_now, deadline_at, status, section_windows, current_section_id}` for resync |
| `POST attempts/{id}/takeover` | New session token for this browser (old session's writes start failing) |
| `PUT attempts/{id}/responses/{qkey}` | Save `{payload, marked_for_review, base_revision, op_id, commit}` |
| `POST attempts/{id}/navigate` | `{question_key, op_id}` → records visit/current question; enforces navigation |
| `POST attempts/{id}/finish-section` | `{section_id}` → locks the section (sequential / sectional) |
| `POST attempts/{id}/select-sections` | `{section_ids}` → final choice of optional sections (`policies.section_choice`) |
| `POST attempts/{id}/events` | Batched telemetry `{events:[{id, kind, question_key?, client_ts, payload?}]}` |
| `POST attempts/{id}/visibility` | One hidden period `{period_id, hidden_at, visible_at, duration_ms}` → `{violation_count, limit, action}` |
| `POST attempts/{id}/submit` | `{op_id}` → idempotent; returns receipt |
| `GET attempts/{id}/receipt` | Durable submission receipt |
| `GET results` | My attempts and their release state |
| `GET attempts/{id}/result` | Released scores and analytics (403 `results_not_released` otherwise) |
| `GET attempts/{id}/review` | Question-wise review (403 `solutions_not_released` otherwise) |

`GET attempts/{id}` response:

```json
{
  "server_now": "ISO",
  "attempt": {"id": "uuid", "status": "in_progress|submitted", "started_at": "ISO", "deadline_at": "ISO|null",
              "submitted_at": null, "submit_reason": "", "receipt_code": "", "violation_count": 0},
  "exam": {"id": "uuid", "title": "…", "instructions_md": "…", "policies": {}, "timing": {}},
  "paper": {
    "sections": [{"id": "uuid", "title": "…", "instructions_md": "…",
                  "window": {"starts_at": "ISO", "ends_at": "ISO"} | null,
                  "state": "active|locked|upcoming|finished",
                  "subsections": [{"id": "uuid", "title": "…", "instructions_md": "…", "question_keys": ["…"]}],
                  "question_keys": ["… direct questions …"]}],
    "sequence": ["qkey in display order across the whole paper"],
    "questions": {"<qkey>": {"key": "…", "number": 1, "type": "mcq", "content_md": "…",
                  "definition": {"options": [{"id": "c", "label": "A", "content_md": "…"}]},
                  "marking_summary": "…", "max_score": "4", "group_id": null,
                  "section_id": "uuid", "subsection_id": "uuid|null"}},
    "groups": {"<id>": {"id": "…", "title": "…", "content_md": "…"}}
  },
  "responses": {"<qkey>": {"payload": null, "marked_for_review": false, "visited": true, "locked": false, "revision": 0}},
  "nav": {"current_question": "qkey", "furthest_index": 0, "finished_sections": ["uuid"],
          "accessible_question_keys": ["…"]},
  "session": {"is_current": true},
  "integrity": {"tab_switch_limit": 3, "on_exceed": "log", "debounce_ms": 1500, "violation_count": 0}
}
```

Sessions: `POST exams/{id}/start` returns a `session_token` the console keeps
in `sessionStorage` (per tab). `GET attempts/{id}` reports whether the
`X-Attempt-Session` header carries the active token; if not, the console
offers *Take over here* (`POST attempts/{id}/takeover`). Reads never need the
token; writes always do.

The admin preview (`GET /api/admin/exams/{id}/preview`) returns the same
shape with `"preview": true` and `attempt.id = "preview"`; the console then
keeps everything local and never calls attempt endpoints.

Per-attempt ordering (`Attempt.ordering`) has the shape produced by
`exams.snapshot.default_ordering`: `{"sections": [{"id", "items": [qkey],
"subsections": [{"id", "items": [qkey]}]}], "options": {qkey: [ids]}}` and
is rendered with `exams.snapshot.build_paper`. Ordering-type items are always
presented scrambled. A node with `settings.shuffle = false` keeps its
questions in authored order even when question shuffling is enabled.

Write rules (`PUT responses/{qkey}`):

* `409 stale_revision` when `base_revision` ≠ stored revision, unless the
  stored `last_op_id` equals `op_id` (retried request → 200 with stored state).
* `409 session_superseded` when the session token is not the active one.
* `403 question_locked` / `section_locked` / `navigation_forbidden` for navigation-policy violations.
* `409 attempt_closed` once submitted or past the deadline (the attempt is
  finalised on the spot; late writes are never accepted).
* `400 invalid_response` for payloads that don't fit the question.
* Success → `{"revision": n, "payload": …, "marked_for_review": …, "locked": …, "saved_at": "ISO"}`.

Clock: the console computes `offset = server_now − (client receive time)`
and counts down with `performance.now()` (monotonic, immune to device-clock
changes), resynchronising every 30 s and on focus/online. The server is the
authority: deadlines are enforced on every write and by `ensure_finalized`
on every read; `manage.py expire_attempts` sweeps stragglers.

---

## 9. Results and release

* Grading runs once, server-side, inside the submission transaction, from the snapshot.
* `Exam.scores_released_at` → students see totals, section breakdown, counts, accuracy, rank, cohort and time analytics.
* `Exam.solutions_released_at` → question-wise review with correct answers, solutions, scores and explanations. Allowed only when no participant can still attempt the exam (closed, or after the last possible deadline).
* Accuracy = fully correct ÷ attempted (answered) questions. Rank = standard competition ranking ("1224") on total score. Cohorts under 5 submissions are flagged as small.

---

## 10. Conventions

* Errors: `{"error": {"code", "message", "details"}}` (see `apps/common/errors.py`).
* Times: ISO 8601 UTC strings in JSON.
* Scores: exact strings (`"4/3"`) plus display strings (`"1.33"`).
* Every mutation of privileged state writes an `AuditLog` row; every attempt action writes an `AttemptEvent`.
