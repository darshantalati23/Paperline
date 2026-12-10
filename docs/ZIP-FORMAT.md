# Paperline ZIP format

**Format name:** `paperline-exam` &nbsp;·&nbsp; **Version:** 1.0 &nbsp;·&nbsp; **Status:** stable for 1.x

A Paperline ZIP describes **one examination**: its settings, sections, questions,
solutions, images and (optionally) the grading presets the questions need. It is
the interchange format for importing a paper (hand-written, converted by an AI
assistant, or exported from another Paperline installation) and for exporting
a draft. Importing never publishes anything.

Machine-readable definitions are in [`docs/schemas/`](schemas) (generated from the
code with `manage.py export_zip_schemas`, also served at
`GET /api/admin/imports/schemas`). A working example is
[`docs/samples/paperline-sample-exam.zip`](samples/paperline-sample-exam.zip)
(`GET /api/admin/imports/sample.zip`). API details: [`docs/api/imports.md`](api/imports.md).

> **Content from AI tools must be verified by an administrator.** The import
> shows every question, answer key and warning for review before anything is
> created, but only a person can confirm that a converted question still says
> what the source said.

---

## 1. Archive layout

```
exam.json                       required
instructions.md                 optional  exam instructions
presets.json                    optional  grading presets that are not in the library
01-physics/                     a SECTION folder (any number)
  section.json                  required  marker
  instructions.md               optional
  001-kinematics-graph/         a QUESTION placed directly in the section
    question.json               required  marker
    question.md                 required  question text
    solution.md                 recommended
    assets/fig1.png             images used by this question
  01-single-correct/            a SUBSECTION folder
    subsection.json             required  marker
    instructions.md             optional
    001-energy/                 a question (same files as above)
    02-passage-ohm/             a PASSAGE GROUP folder
      group.json                required  marker
      passage.md                required  the shared passage
      assets/circuit.png        images used by the passage
      001-current/              a question of the group
      002-voltage/
  02-passage-ohm/               a passage group may also sit directly in a section
```

Folder types are determined by their **marker file**; exactly one marker per folder.

| Folder | Marker | May contain | Allowed in |
|---|---|---|---|
| section | `section.json` | `instructions.md`, subsections, groups, questions | archive root |
| subsection | `subsection.json` | `instructions.md`, groups, questions | a section |
| group | `group.json` | `passage.md`, `assets/`, questions | a section or subsection |
| question | `question.json` | `question.md`, `solution.md`, `assets/` | a section, subsection or group |

Nothing nests deeper than section → subsection → group → question. In the
examination, the questions placed directly in a section are presented before its
subsections.

### 1.1 Identity and order: ids and `order` are authoritative

* Every section, subsection, group and question has a stable string **`id`**
  matching `[A-Za-z0-9_.:-]{1,100}`, unique **per kind** inside the archive.
  Question ids become the question's `external_id` in the bank and are how
  duplicates are detected on re-import.
* Every one of them has an explicit integer **`order`** (≥ 0), unique among its
  siblings. The sibling sets are: the sections; the subsections of one section;
  the questions **and** passage groups of one section/subsection (one shared
  sequence); the questions of one group.
* Folder names are for humans. A leading number (`01-`, `001-`) that disagrees with
  `order` produces a *warning*, never a different order.

### 1.2 Passage groups

A group is a folder with `group.json` (`id`, optional `title`, `order`), the shared
text in `passage.md`, optional `assets/` for the passage, and the member questions
as sub-folders. Each member is an ordinary question graded on its own. In an
examination the members stay together and move as one block when questions are
shuffled. A group's `order` positions the whole block among its siblings; the
members' `order` values position them inside the group. Images in `passage.md`
resolve against the *group* folder's `assets/`; each member question has its own
`assets/`.

### 1.3 Allowed files

Only these names exist (case-sensitive): `exam.json`, `presets.json`,
`instructions.md`, `section.json`, `subsection.json`, `group.json`,
`question.json`, `question.md`, `solution.md`, `passage.md`, plus images inside an
`assets/` folder of a question or group. **Anything else is rejected**
(see §9).

---

## 2. `exam.json`

```json
{
  "format": "paperline-exam",
  "format_version": "1.0",
  "id": "sample-exam",
  "title": "Paperline sample examination",
  "description": "A small mixed-type paper.",
  "timing": {
    "mode": "window",
    "duration_minutes": 120,
    "opens_at": "2030-01-10T04:00:00+00:00",
    "closes_at": "2030-01-10T10:00:00+00:00",
    "late_entry_minutes": null,
    "latest_start_at": null,
    "allow_shortened_attempts": false,
    "sectional_timing": false
  },
  "policies": {
    "navigation": {"mode": "free", "lock_on_commit": false},
    "shuffle": {"sections": false, "subsections": false, "questions": false, "options": true},
    "integrity": {"tab_switch_limit": 3, "on_exceed": "log", "debounce_ms": 1500},
    "warnings": {"halfway": true, "final_minutes": 5},
    "calculator": "scientific"
  }
}
```

| Field | Notes |
|---|---|
| `format`, `format_version` | Must be `paperline-exam` and `1.x`. A newer minor version (`1.3`) is accepted with a warning; another major version is rejected. |
| `id` | Informational (the examination gets a new identifier on import). |
| `title` | 1-200 characters. |
| `timing.mode` | `untimed`, `global`, `window` or `individual` (semantics: `docs/ARCHITECTURE.md` section 6). |
| `timing.*_minutes` | Numbers; stored as seconds. |
| `timing.opens_at` / `closes_at` / `latest_start_at` | ISO 8601 **with UTC offset**. |
| `timing.sectional_timing` | Each top-level section then needs `duration_minutes`; the exam duration is their sum. |
| `policies` | The `ExamPolicies` object; every key optional, unknown keys rejected (schema: `docs/schemas/exam.schema.json`). |

Timing that is *incomplete or incoherent* (a `window` exam without dates, a
window shorter than the duration ...) is reported as a **warning**: dates are
normally set in the builder, and publication re-checks them. Malformed values
(wrong types, bad dates, unknown policy keys) are errors.

`instructions.md` (optional) holds the exam-level instructions in Markdown.
Section and subsection folders may also have an `instructions.md`. Images are not
supported in instruction texts.

---

## 3. `section.json`, `subsection.json`, `group.json`

```json
{"id": "physics", "title": "Physics", "order": 1, "duration_minutes": 60, "settings": {"shuffle": false}}
```
```json
{"id": "physics-choice", "title": "Choice questions", "order": 1, "settings": {}}
```
```json
{"id": "grp-circuit", "title": "Series circuit", "order": 1}
```

* `duration_minutes` (sections only) is used when exam `timing.sectional_timing` is on.
* `settings` is a map of boolean per-node switches, e.g. `{"shuffle": false}` keeps the
  node's questions in authored order even when question shuffling is on.
* `title` of a group is optional; it is a label for authors.

---

## 4. `question.json`

```json
{
  "id": "phys-vt-graph",
  "order": 1,
  "type": "mcq",
  "title": "Displacement from a v-t graph",
  "preset": "mcq-4-1@1",
  "params_override": null,
  "definition": {"options": [{"id": "a", "content_md": "12 m"}, {"id": "b", "content_md": "16 m"}]},
  "answer_key": {"correct": ["b"]},
  "difficulty": "easy",
  "topics": ["kinematics", "graphs"],
  "estimated_time_seconds": 90,
  "shuffle_options": true,
  "pin_position": false
}
```

| Field | Required | Notes |
|---|---|---|
| `id`, `order` | yes | see §1.1 |
| `type` | yes | `mcq`, `msq`, `true_false`, `numerical`, `text`, `matching`, `ordering`, `multi_numerical` |
| `preset` | yes | `key@version` of a grading preset (see §6). The version is mandatory. |
| `definition` | yes | what the student sees: options, items, fields (§5) |
| `answer_key` | yes | typed key (§5); never shown to students before solutions are released |
| `title` | no | ≤ 200 characters; a short label for lists |
| `params_override` | no | object shallow-merged over the preset's params for this question only |
| `difficulty` | no | `easy`, `medium`, `hard` or `""` |
| `topics` | no | ≤ 20 tags of ≤ 60 characters |
| `estimated_time_seconds` | no | 0-36000 |
| `shuffle_options` | no | default `true`; `false` keeps the option order when options are shuffled |
| `pin_position` | no | default `false`; keeps the question at its authored position when questions are shuffled |

`question.md` holds the question text. `solution.md` holds the detailed solution
(a missing solution is a warning). Unknown keys in any JSON file are rejected, so a
typo is reported instead of ignored.

### 4.1 Markdown and LaTeX

* Markdown (CommonMark subset) is used everywhere: `question.md`, `solution.md`,
  `passage.md`, `instructions.md` and every `content_md` / label inside `definition`.
* Mathematics: inline `$x^2$`, display `$$\int_0^1 x\,dx$$` (KaTeX syntax).
  Inside JSON strings, backslashes are doubled: `"$\\sqrt{2gh}$"`.
* Raw HTML is **never rendered**; do not use it.
* Do not put option labels (`(A)`, `1.`) inside `content_md`; the letters students
  see are generated per attempt.
* Text files are UTF-8, any line ending (normalised to `\n`); leading and trailing blank
  lines are trimmed.

### 4.2 Images and assets

* Allowed image types: **PNG, JPEG, WebP**, stored in the `assets/` folder next to the
  `question.json` (or `group.json`) that uses them. The *real* format is detected by
  decoding the bytes; file extension and any declared type are not trusted (a
  mismatch is a warning, a non-image is an error).
* Reference an image **relative to its folder**: `![Velocity-time graph](assets/vt-graph.png)`.
  This works in `question.md`, `solution.md`, `passage.md` and in any Markdown string inside
  `definition` (option text, matching items ...).
* A reference to a missing file is an error. An image that nothing references is a warning.
  External URLs (`https://...`), `data:` URIs, `asset:<uuid>` references and any other
  path form are errors.
* An **image-only question** is a `question.md` that contains just the image
  (`![](assets/q.png)`); the options still live in `definition`.
* **Solution images** are images referenced from `solution.md`; they are only shown to students
  once solutions are released.
* On import every image is stored through the normal asset pipeline (private files, de-duplicated
  by hash) and the references are rewritten to `asset:<uuid>`; on export they are copied
  back and rewritten to `assets/<name>`.
* Limits: 4 MB per image (see §8).

---

## 5. Question types

`definition` and `answer_key` use exactly the shapes of the question bank
(`docs/ARCHITECTURE.md` section 4) and are validated by the same code. Option, item and field
`id`s are short stable keys chosen by the author (`a`, `b`, `l1`, `f1` ...).

Numeric `Rule` (numbers are always JSON **strings**):

```json
{"type": "exact", "value": "2.5"}
{"type": "range", "min": "2.4", "max": "2.6", "min_inclusive": true, "max_inclusive": false}
{"type": "tolerance", "value": "9.8", "absolute": "0.05"}
{"type": "tolerance", "value": "9.8", "relative": "0.01"}
```

**mcq** - one correct option (several ids = any accepted):
```json
"definition": {"options": [{"id": "a", "content_md": "$\\sqrt{gh}$"}, {"id": "b", "content_md": "$\\sqrt{2gh}$"}]},
"answer_key": {"correct": ["b"]}
```

**msq** - several correct options; the preset decides partial marking:
```json
"definition": {"options": [{"id": "a", "content_md": "..."}, {"id": "b", "content_md": "..."}, {"id": "c", "content_md": "..."}]},
"answer_key": {"correct": ["a", "c"], "accepted_sets": [["a", "b", "c"]]}
```
(`accepted_sets` is optional: extra sets that count as fully correct.)

**true_false**:
```json
"definition": {}, "answer_key": {"correct": true}
```

**numerical** - accepted rules and optional partial-credit ranges:
```json
"definition": {"unit": "m/s^2", "integer_only": false},
"answer_key": {
  "accepted": [{"type": "tolerance", "value": "9.8", "absolute": "0.05"}],
  "partial": [{"match": {"type": "range", "min": "9.5", "max": "10.1"}, "fraction": "1/2"}]
}
```

**text** - short text:
```json
"definition": {"max_length": 40},
"answer_key": {"accepted": ["centroid", "the centroid"], "case_sensitive": false, "normalize_whitespace": true}
```

**matching** - every left id must be paired:
```json
"definition": {"left": [{"id": "l1", "content_md": "$\\sin x$"}], "right": [{"id": "r1", "content_md": "$\\cos x$"}, {"id": "r2", "content_md": "$1/x$"}]},
"answer_key": {"pairs": {"l1": "r1"}}
```

**ordering** - list the items in any order; the key gives the correct sequence (a permutation of the item ids):
```json
"definition": {"items": [{"id": "i1", "content_md": "$\\sqrt2$"}, {"id": "i2", "content_md": "$2$"}, {"id": "i3", "content_md": "$\\tfrac12$"}]},
"answer_key": {"order": ["i3", "i1", "i2"]}
```

**multi_numerical** - several numeric fields, each with its own rules:
```json
"definition": {"fields": [{"id": "f1", "label": "Time of flight $T$", "unit": "s"}, {"id": "f2", "label": "Height $H$", "unit": "m"}]},
"answer_key": {"fields": {"f1": {"accepted": [{"type": "exact", "value": "2"}]}, "f2": {"accepted": [{"type": "tolerance", "value": "5", "absolute": "0.1"}]}}}
```

Assertion-reason questions are MCQs with the four standard options written out.

---

## 6. Grading presets

A question names a preset *version* as `key@version` (e.g. `mcq-4-1@1`,
`msq-jee-advanced@1`). It resolves from, in this order:

1. `presets.json` in the archive;
2. the preset library of the installation (built-in and administrator-created presets).

`GET /api/admin/imports/prompt` lists the library's current presets.

`presets.json` carries presets that the library lacks:

```json
{
  "presets": [
    {
      "key": "sample-numerical-3-0",
      "version": 1,
      "name": "Sample numerical +3 / 0",
      "description": "3 marks for a correct value.",
      "strategy": "fixed",
      "params": {"correct": "3", "incorrect": "0", "unanswered": "0"}
    }
  ]
}
```

`key` is lowercase letters, digits, `-`/`_`; `strategy` is one of the registered
grading strategies (`fixed`, `fractional_negative`, `msq_exact`, `msq_subset_partial`,
`msq_proportional`, `msq_weighted`, `msq_correct_minus_incorrect`, `msq_combination`,
`msq_rules`, `component`; see `docs/ARCHITECTURE.md` section 5); `params` is checked against the strategy.

On import, each `presets.json` entry is compared with the library:

| Library state | Status | What happens |
|---|---|---|
| key unknown | `new` | created (only if a question being imported uses it) |
| same key and version, same strategy and params | `identical` | reused |
| same key and version, **different** content | `conflict` | the admin must choose `use_existing` or `import_as:<new-key>` |
| key exists but not that version | `version_missing` | must be imported under a new key (`import_as:<new-key>`) |

Presets are **never overwritten**: preset versions are immutable. Presets defined
in the archive but not used by any question produce a warning and are not imported.

---

## 7. Validation rules

An archive is **valid** when there are no errors; warnings do not block an import.
Every finding is `{"path", "code", "message"}` plus, when relevant, `question_id`
and `field` (the JSON path inside the file, e.g. `answer_key.correct[0]`).

**Errors (blocking)**

* structure: missing `exam.json`; folder without exactly one marker file; wrong nesting; a file
  in the wrong kind of folder; no section;
* JSON: malformed, duplicate keys, not an object, not UTF-8, schema violations (missing / unknown /
  wrongly typed fields, bad enum values, bad dates);
* ids: duplicates per kind; `order`: duplicates among siblings;
* per question: missing/empty `question.md`; unknown `preset`; invalid `definition` or `answer_key`
  for the `type`; preset incompatible with the type or the key (same checks as publishing a question);
* passage groups: missing/empty `passage.md`;
* images: missing file; invalid image; external, `data:` or `asset:` references; images in instruction
  texts; `assets/` outside a question or group folder;
* `presets.json`: invalid params, duplicate `key@version`;
* `format` / `format_version` not supported.

**Warnings (non-blocking)**

* missing `solution.md`; unused image; image extension that does not match its real format;
* folder number differs from `order`;
* empty section / subsection / group; preset defined but unused;
* incomplete or incoherent timing (`timing_*` codes); newer minor `format_version`;
* grading warnings (for example partial-marking tables that need attention).

Typical, actionable messages:

```
01-physics/001-kinematics-graph/question.json  answer_key.correct[0] 'e' is not an option id   (question phys-vt-graph)
01-physics/001-kinematics-graph/question.md    assets/vt-graph.png is referenced but '.../assets/vt-graph.png' is not in the archive
01-physics/001-kinematics-graph/question.json  preset 'mcq-9-9@1' is not defined in presets.json or in the preset library
```

---

## 8. Limits

| Limit | Default (configurable via `PAPERLINE_*` environment variables) |
|---|---|
| archive size | 25 MB |
| total uncompressed size | 100 MB |
| entries | 3000 |
| compression ratio per file (files ≥ 64 KB) | 100 : 1 |
| each text/JSON file | 512 KB |
| each image | 4 MB and 25 million pixels |
| path length / depth | 300 characters / 8 components; each component ≤ 100 characters |

---

## 9. Security rules

The reader treats the archive as hostile:

* Size and count limits are enforced **before** decompression (declared sizes) **and during** it
  (reads are capped), so a lying header cannot exhaust memory.
* Rejected entries: absolute paths, `..`, backslashes, drive letters, NUL bytes, empty or `.`
  components, symbolic links and other special files, encrypted entries, duplicate names
  (compared case-insensitively), unusual compression methods.
* Rejected files: **everything outside the allowlist of §1.3** - including nested archives,
  executables and scripts (`.exe .sh .js .py .ps1 ...`), HTML/SVG (active content), hidden files and macOS
  metadata (`__MACOSX/`, `.DS_Store`). Create the ZIP without them (`zip -r -X`, or "Compress" from a clean folder).
* Nothing is extracted by name. The only bytes written to disk are **decoded and verified images**,
  stored under generated names in a per-import staging folder that is deleted on commit, discard,
  or if validation fails. Text is read into memory only (with size caps).
* Markdown is data: it is never executed or rendered to HTML on the server, and raw HTML does not render
  in the browser.

---

## 10. Import workflow (summary)

1. **Upload** the archive: it is validated into a staging *job* (nothing else changes).
2. Review the **report** (errors / warnings / summary), the **structure** and the **conflicts**
   (questions whose `id` already exists in the bank; presets that differ from the library).
3. **Commit** in one of two modes:
   * `new_exam` - creates a new **draft** exam from the archive's structure, timing and policies;
   * `merge` - adds the archive's questions to an existing **draft** exam: each section/subsection and
     each question can be mapped to an existing node, created as a new node, or skipped; the order can be kept
     or changed.
4. Duplicate questions are resolved per question (`skip`, `copy` with a new suffixed id, or `use_existing`),
   preset conflicts per preset. Unresolved conflicts block the commit. Existing questions and presets are
   never overwritten.
5. Everything is created in a single transaction. Imported exams are always drafts; publishing is a separate,
   explicit action.

## 11. Export

`GET /api/admin/imports/export/<exam_id>` returns the current draft state of any exam in this
format. Stable ids are the stored `external_id`s (generated when a question has none), images are copied into
`assets/`, only non-built-in presets are written to `presets.json`. Exporting then importing (`new_exam`) then
exporting again yields equivalent content (ids of questions are unchanged only when the existing bank
questions are reused).

## 12. Versioning

* `format_version` is `MAJOR.MINOR`. Minor versions only add optional fields; a reader of 1.0 accepts
  `1.x` with a warning. A new major version may change anything and is rejected by older readers.
* Version 1.0 is the first release.


## 13. Format 1.1 (current)

Format 1.1 is backward compatible: it only **adds optional keys**. Archives that declare `"format_version": "1.0"` are
read by converting every JSON document to 1.1 in memory (the file is never modified) and produce the warning
`migrated_from_older_version`. The only rewrite: section/subsection `settings: {"questions": false}` becomes
`policies: {"shuffle": false}`. A **major** version other than 1 is rejected with `unsupported_version` (and nothing else is
reported); a newer **minor** (`1.2`) is accepted with a warning, unknown fields still being errors.

New optional keys:

| File | Key | Meaning |
|---|---|---|
| `exam.json` | `policies.*` | all exam policy keys of docs/V2-CONTRACTS.md section 2 (attempts, sections, warnings, question timer, section choice, integrity) |
| `section.json`, `subsection.json` | `policies` | node policies: `shuffle`, `navigation` (`free`/`sequential`/`forward_only`), `read_only_revisit`, `question_timer_seconds`, `response_limit {count, mode: limit/best_of}`, `pool {draw}`. Stored in `SectionNode.settings`. |
| `question.json` | `variant_key` | questions of one pool sharing a key are alternatives (max 64 characters); stored on the placement |
| | `pin_position` | already 1.0; in a pool a pinned question is always delivered |
| | `source` | `manual` / `import` / `ai_import` (provenance) |
| | `generated_by` | `"ai"` when an AI wrote the key or solution; imports record `source = ai_import` |
| | `verification_status`, `verification_note` | `unverified` / `verified` / `needs_review` and a short note |

Import rules: questions always arrive `unverified` (or `needs_review` when declared). `verified` is honoured only when the
administrator sets `trust_verification` in the commit request, and never for AI generated questions (warning
`ai_verified_ignored`). `definition`, `answer_key` and preset `params` are open objects here; grading.api validates them, so
new rule types (`significant_figures`, `decimal_places`, MSQ `min_selections`/`max_selections`) need no schema change.
Validation warnings added: `pool_draw_exceeds_questions`, `response_limit_exceeds_questions`, `variant_without_pool`,
`single_variant`, `image_only_without_alt`.

Export writes 1.1 with node policies, variant keys, pins, verification state, presets, groups, images and instructions.

### Tooling

* `tools/paperline_zip_validator.py <zip> [--json] [--schemas docs/schemas]`: standalone (stdlib; uses `jsonschema` if installed)
  structural validator: archive safety, layout, JSON schemas, references, ids/orders, policies. It does **not** validate grading
  semantics (answer key vs. definition, preset fit, numeric rules) and cannot see the preset library.
* `manage.py validate_paper_zip <zip> [--json]`: the full server validation without creating a job.
* Selective import: `include: {"question_ids": [...]}` or `{"section_ids": [...]}` in the commit request.
