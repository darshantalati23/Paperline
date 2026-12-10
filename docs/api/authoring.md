# Authoring API (administrators)

All routes require an authenticated **admin** session (`401` anonymous,
`403` students). Unsafe methods need the `X-CSRFToken` header. Errors use the
uniform shape `{"error": {"code", "message", "details"}}`.

Related references: grading presets — `docs/GRADING.md`; imports —
`docs/api/imports.md`; live exams and results — `docs/api/live-exams.md`.

## Authentication — `/api/auth/`

| Method | Path | Body | Notes |
|---|---|---|---|
| GET | `csrf` | – | Sets the `csrftoken` cookie |
| POST | `register` | `{username, password, display_name?, email?}` | Always creates a **student**; any `role` field is ignored. `username_taken`, `weak_password` |
| POST | `login` | `{username, password}` | `invalid_credentials`; rotates the session |
| POST | `logout` | – | |
| GET | `me` | – | `{"user": null \| {id, username, display_name, role}}` |

## Question bank — `/api/admin/`

| Method | Path | Purpose |
|---|---|---|
| GET | `questions?q=&type=&difficulty=&topic=&preset=&exclude_exam=&archived=1&limit=&offset=` | Search; `{count, results: [brief question]}` |
| POST | `questions` | Create (incomplete drafts are accepted and reported through `issues`) |
| GET | `questions/{id}` | Full question incl. answer key, solution, usage, `issues`, `grading` (bounds + marking summary when valid) |
| PATCH | `questions/{id}` | Partial update; send `base_revision` for autosave → `409 stale_revision` on conflict |
| DELETE | `questions/{id}` | `409 question_in_use` when placed in any exam |
| POST | `questions/{id}/duplicate` | Independent copy (no external id) |
| POST | `questions/validate` | Dry-run validation: `{issues, grading, truth_table}` (truth table for MSQ) |
| GET | `topics` | Distinct topic tags |
| GET/POST | `groups` | Shared passages |
| GET/PATCH/DELETE | `groups/{id}` | |
| POST | `assets` | Multipart `file` (PNG/JPEG/WebP, Pillow-verified, size/pixel limits) → `{id, url, markdown, …}` |

Question write fields: `type, external_id, title, content_md, definition,
answer_key, solution_md, preset ("key@version" or "key" for latest),
params_override, difficulty, topics[], estimated_time_seconds,
shuffle_options, group_id, is_archived` (shapes in ARCHITECTURE §4).

## Examinations — `/api/admin/`

| Method | Path | Purpose |
|---|---|---|
| GET | `exams/templates` | Template catalogue (jee, gate, cat, custom) |
| GET | `exams?status=` | List with counts (questions, attempts, submitted, in progress) |
| POST | `exams` | `{title, template}` → draft created from the template |
| GET | `exams/{id}` | Settings, release state, published version summary |
| PATCH | `exams/{id}` | Settings & policies; `base_revision` → `409 stale_revision`; `409 exam_closed` |
| DELETE | `exams/{id}` | `409 attempts_exist` |
| POST | `exams/{id}/duplicate` | New draft sharing the same bank questions |
| GET | `exams/{id}/tree` | Sections → subsections → items (brief questions) + `draft_revision` |
| POST | `exams/{id}/nodes` | `{kind, parent_id?, title, instructions_md?, duration_seconds?, settings?}` |
| PATCH/DELETE | `exams/{id}/nodes/{node_id}` | Rename / instructions / duration / settings; delete removes placements only |
| POST | `exams/{id}/layout` | `{"sections": [{id, items: [item ids], subsections: [{id, items}]}]}` — must list every node and item → `409 stale_layout` otherwise |
| POST | `exams/{id}/items` | `{node_id, question_ids: []}` — add bank questions; `409 question_already_in_exam` |
| PATCH/DELETE | `exams/{id}/items/{item_id}` | `{pin_position}` / remove from paper |
| POST | `exams/{id}/questions` | Create a question and place it: `{node_id, …question fields}` |
| GET | `exams/{id}/summary` | Paper summary + validation report (`issues`, `can_publish`) |
| POST | `exams/{id}/publish` | Freeze into a new immutable `ExamVersion`; `400 publish_blocked` with `details.issues`; `409 attempts_exist` / `exam_closed` |
| POST | `exams/{id}/unpublish` | Back to draft while nobody has started |
| GET | `exams/{id}/preview` | Student console payload built from the draft (`"preview": true`, no answers) |
| GET | `exams/{id}/versions` | Published versions with hashes and attempt counts |
| GET | `exams/{id}/audit` | Audit log entries for the exam |

## Private images — `/api/assets/{id}`

Authenticated. Admins can read any asset. Students can read an image only
when it belongs to a published version they have an attempt on: content
images always, solution images only after solutions are released and their
attempt is submitted. Anything else is a `404` (existence is not revealed).


## Question bank V2

Question objects gain `verification_status`, `verification {status, verified_by, verified_at, note, source}`, `source`
(`manual|import|ai_import`), `has_image`, `has_solution`; list rows add `has_duplicates`; detail adds `possible_duplicates`
(same normalised text and option set: case, whitespace and Markdown markers ignored).

* `POST /api/admin/questions/{id}/verify {status, note}`: `verified` requires a question without errors (409
  `question_has_errors`); audit `question.verify`.
* Editing `type`, `content_md`, `definition`, `answer_key` or `solution_md` of a **verified** question sets it to
  `needs_review` (enforced in `Question.save`, audit `question.verification_reset`). Preset, topics, title etc. do not reset it.
* Existing questions were migrated as: builder-made `verified` (note says so), questions placed in an import-committed exam
  `unverified` + `source=import`.
* List filters: `verification`, `source` (comma lists), `has_image`, `has_solution`, `in_exam`, `duplicates` (0/1), `group`
  (id or `none`), `external_prefix`, `updated_after`, `updated_before`, `archived=1|only`, `sort`
  (`updated|created|title|type|difficulty|verification|external_id`, `-` prefix descending).
* `POST /api/admin/questions/bulk {question_ids (max 200), action, value, atomic=true}`; actions `set_preset`, `set_difficulty`,
  `add_topics`, `remove_topics`, `set_estimated_time`, `set_verification` (`{status, note}`), `archive`, `unarchive`,
  `duplicate`. Response `{applied, succeeded, failed, results:[{id, ok, code?, message?, new_id?}]}`. With `atomic` any failed
  item rolls everything back (`applied: false`); `atomic: false` keeps the successful ones.
* A question consisting only of an image is valid (warning `image_only_without_alt` if the alt text is empty).
