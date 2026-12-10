# ZIP import / export API

Base path: `/api/admin/imports/` - **administrator role only** (students get `403`, anonymous users `401`).
Errors use the uniform shape `{"error": {"code", "message", "details"}}`.
Format specification: [`docs/ZIP-FORMAT.md`](../ZIP-FORMAT.md). JSON Schemas: [`docs/schemas/`](../schemas).

| Method and path | Purpose |
|---|---|
| `GET schemas` | `{"format_version": "1.0", "schemas": {exam, presets, section, subsection, group, question, commit-request}}` (JSON Schema, draft 2020-12) |
| `GET spec` | The specification (`docs/ZIP-FORMAT.md`) as `text/markdown` |
| `GET prompt?verify_solutions=0\|1&exam_title=...&notes=...` | A Markdown prompt for an external LLM, generated from the **current** preset library and schemas. `exam_title` <= 200, `notes` <= 4000 characters. No AI service is called. |
| `GET sample.zip` | A generated sample archive (`application/zip`) |
| `POST upload` | multipart field `file` -> `201` job (below) |
| `GET jobs[?status=]` | `{"results": [job summaries]}` (newest first; discarded jobs hidden unless `status=discarded`) |
| `GET jobs/<id>` | Job detail: report, workspace tree, conflicts |
| `DELETE jobs/<id>` | Discard (deletes staged files) -> `204`; `409 already_committed` for committed jobs |
| `POST jobs/<id>/commit` | Create the exam / merge (below) |
| `GET export/<exam_id>` | The exam as a ZIP (`application/zip`, attachment) |

## Upload and job

`POST upload` always returns `201` when the file could be processed; an unusable archive is a job with
`status: "invalid"`. `413 payload_too_large` if the file exceeds the size limit; `400` if no `file` was sent.

```json
{
  "id": "uuid", "status": "valid | invalid | committed | discarded",
  "original_filename": "paper.zip", "size_bytes": 47671, "sha256": "...", "format_version": "1.0",
  "created_at": "ISO", "created_by": "setter",
  "summary": {"sections": 2, "subsections": 4, "groups": 1, "questions": 13,
              "by_type": {"mcq": 4, "msq": 1}, "assets": 4, "presets_new": 1, "presets_conflicting": 0},
  "error_count": 0, "warning_count": 0, "committed_at": null, "committed_exam_id": null,
  "report": {"errors": [Finding], "warnings": [Finding], "summary": {...}},
  "tree": {"exam": {...}, "sections": [Node]},
  "conflicts": {"duplicates": [Duplicate], "presets": [PresetStatus]},
  "commit_summary": {}
}
```

`Finding` = `{"path": "01-physics/001-x/question.json", "code": "schema_invalid", "message": "...",
"question_id"?: "phys-1", "field"?: "answer_key.correct[0]"}`.

`tree` (valid jobs only; no answer keys or solutions) drives the merge workspace:
`Node` = `{"id", "kind": "section|subsection", "title", "order", "path", "entries": [Entry], "subsections": [Node]}`;
`Entry` is either `{"kind": "question", "id", "title", "type", "preset", "order", "has_solution", "path", "duplicate": bool}`
or `{"kind": "group", "id", "title", "order", "path", "questions": [question entries]}`.

`conflicts` is computed against the *current* database every time the job is read:

* `Duplicate` = `{"question_id", "title", "type", "existing": {"id", "external_id", "title", "type", "revision", "is_archived", "preset", "same_type"}}`
  - an archive question whose `id` equals an existing `Question.external_id`.
* `PresetStatus` = `{"ref": "key@version", "name", "strategy", "params", "status": "new|identical|conflict|version_missing", "existing", "needs_resolution"}`.

## Commit

`POST jobs/<id>/commit`, JSON body (schema: `docs/schemas/commit-request.schema.json`). Unknown keys are rejected.

```json
{
  "mode": "new_exam",
  "title": "Optional title override (new_exam only)",
  "preset_resolutions": {"custom-a@1": "use_existing", "custom-b@1": "import_as:my-new-key"},
  "duplicates": {"phys-1": "skip", "phys-2": "copy", "phys-3": "use_existing"}
}
```
```json
{
  "mode": "merge",
  "target_exam_id": "uuid of a DRAFT exam",
  "preset_resolutions": {},
  "duplicates": {},
  "nodes": {
    "<archive section or subsection id>": {"action": "create"}
                                        | {"action": "existing", "node_id": "<node uuid in the target exam>"}
                                        | {"action": "skip"}
  },
  "placements": {
    "<archive question id or passage group id>": {"action": "default"}
                                               | {"action": "skip"}
                                               | {"action": "existing", "node_id": "<node uuid>", "position": 0}
  }
}
```

**Fields**

* `mode`
  * `new_exam` - creates a new draft exam: title (or `title`), description, instructions, timing, policies, the whole
    section tree. `nodes`, `placements`, `target_exam_id` are rejected (400).
  * `merge` - adds questions to the draft exam `target_exam_id`. A published or closed exam answers
    `409 exam_not_draft`. The archive's timing/policies/instructions are **not** applied.
* `duplicates` - required for **every** archive question whose id matches an existing question's `external_id`:
  `skip` (not imported), `copy` (imported as a new question with external id `<id>-copy`, `<id>-copy2` ...),
  `use_existing` (the existing bank question is placed; it must have the same type and not already be in the target exam).
  `skip` is also allowed for questions that are not duplicates; `use_existing` is not.
* `preset_resolutions` - required for every `conflict` / `version_missing` preset: `use_existing` (questions use the library
  preset of the same `key@version`; only possible for `conflict`) or `import_as:<new-key>` (created as `<new-key>@1`; the key
  must be a free slug). Identical presets are reused and new presets are created automatically (only those used by imported
  questions).
* `nodes` (merge) - per archive section/subsection; default `create`:
  * `create` - a new section (or a new subsection under the section's mapped parent). Only created if at least one question
    ends up in it. A subsection cannot be created under a skipped section or inside an existing subsection.
  * `existing` - questions go into that existing section/subsection of the target exam (`node_id`).
  * `skip` - nothing in it is imported (its subsections default to skip too).
* `placements` (merge) - per question **or whole passage group**; overrides the container's decision. `position` is the 0-based
  index among the node's *existing* items before the import (omitted = append); archive order is kept among items with the same
  position. A passage group's members cannot be moved individually (place the group), but a member may be `skip`ped.

**Resolution of conflicts and validation errors** (nothing is written in any of these cases)

| Status | Code | Meaning |
|---|---|---|
| 400 | `unresolved_conflicts` | `details: {"duplicates": [{"question_id", "existing_id"}], "presets": [{"ref", "status", "existing"}]}` lists every open decision |
| 400 | `import_revalidation_failed` | a question is invalid under the preset it would really get (e.g. after `use_existing`); `details.errors` is question-level |
| 400 | `question_already_in_exam` | a `use_existing` question is already in the target exam |
| 400 | `validation_error` | malformed request, unknown ids, foreign `node_id`, nothing left to import, invalid preset key |
| 404 | `not_found` | job or target exam |
| 409 | `exam_not_draft` | merge into a published/closed exam |
| 409 | `import_not_valid` / `already_committed` | job status does not allow committing |
| 409 | `import_conflict` / `staging_missing` | the bank changed concurrently / staged files are gone: re-upload |

**Success** - `201` (`new_exam`) or `200` (`merge`):

```json
{
  "job_id": "uuid", "mode": "merge", "exam_id": "uuid", "created_exam": false,
  "counts": {"sections_created": 1, "subsections_created": 2, "groups_created": 1,
             "questions_created": 11, "questions_copied": 0, "questions_reused": 1, "questions_skipped": 1,
             "items_placed": 12, "presets_created": 1, "assets_stored": 4},
  "paper": {"error_count": 0, "warning_count": 0, "can_publish": true}
}
```

Everything runs in **one transaction**; the job becomes `committed`, its staged files are deleted, and an
`import.commit` audit record is written. Imports never publish and never modify existing questions, presets or
the content already in a target exam (they only add; `position` shifts the order numbers of existing items).

## Export

`GET export/<exam_id>` returns the exam (any status) in format 1.0 and writes an `import.export` audit record.
`409 export_incomplete` if a question has no grading preset; `409 export_missing_asset` if Markdown references an image
that no longer exists.


## V2 additions (format 1.1)

* `GET schemas` returns `format_version: "1.1"` and `supported_versions`.
* `GET prompt?mode=complete_paper|selected_sections|solve_supplied&sections=&verify_solutions=&preserve_diagrams=1&report_issues=1&exam_title=&notes=`
  (`sections` is required for `selected_sections`).
* Commit request additions: `include` (exactly one of `question_ids` / `section_ids`; unknown or empty selections are 400;
  duplicate and preset decisions are only required for what is selected) and `trust_verification` (bool). The result carries
  `selection: {mode, questions}`.
* Job `tree`: nodes carry `policies`; questions carry `variant_key`, `pin_position`, `source`, `generated_by`,
  `verification_status`, `verification_note`.
* Job status `expired` (never committed, removed by `manage.py cleanup_storage`); hidden from the default list.
* Staging lives in the `imports` storage alias under `jobs/<random>/`; `ImportJob.staging_dir` is that prefix.
* A commit that fails after writing images deletes those images again (compensating delete).
