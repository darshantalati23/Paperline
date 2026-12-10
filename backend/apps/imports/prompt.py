"""
The "AI conversion prompt" (v2): a self-contained Markdown brief that an admin
pastes into an external LLM together with their source questions, to obtain a
Paperline ZIP (format 1.1).

No AI API is called by Paperline. The prompt is generated per request so that
it always lists the *current* preset library and the *current* JSON Schemas.
Modes: ``complete_paper`` (convert everything supplied), ``selected_sections``
(convert only the named sections) and ``solve_supplied`` (the source has
questions but no answers: the assistant proposes keys and solutions and marks
them as AI generated). Anything imported from AI-generated content arrives
*unverified* and must be reviewed by an admin (the import workspace shows every
question, answer key and warning).
"""

from __future__ import annotations

import json

from django.conf import settings

from apps.grading import api as grading
from apps.grading.models import GradingPreset

from .schemas import FORMAT_VERSION, json_schemas

# A tiny but complete worked example. ``tests`` verifies that it imports without errors,
# so the prompt can never teach the model an invalid layout.
EXAMPLE_FILES: dict[str, str] = {
    "exam.json": json.dumps(
        {
            "format": "paperline-exam",
            "format_version": FORMAT_VERSION,
            "id": "demo-exam",
            "title": "Demo mock test",
            "description": "Three questions that show the layout.",
            "timing": {"mode": "untimed"},
            "policies": {},
        },
        indent=2,
    ),
    "01-physics/section.json": json.dumps({"id": "physics", "title": "Physics", "order": 1}, indent=2),
    "01-physics/001-ohms-law/question.json": json.dumps(
        {
            "id": "phys-001",
            "order": 1,
            "type": "mcq",
            "preset": "mcq-4-1@1",
            "definition": {
                "options": [
                    {"id": "a", "content_md": "$2\\,\\Omega$"},
                    {"id": "b", "content_md": "$4\\,\\Omega$"},
                    {"id": "c", "content_md": "$8\\,\\Omega$"},
                    {"id": "d", "content_md": "$16\\,\\Omega$"},
                ]
            },
            "answer_key": {"correct": ["b"]},
            "difficulty": "easy",
            "topics": ["current electricity"],
            "verification_note": "Key copied from the source answer sheet.",
        },
        indent=2,
    ),
    "01-physics/001-ohms-law/question.md": "A current of $3\\,\\text{A}$ flows through a resistor across $12\\,\\text{V}$. Its resistance is:\n",
    "01-physics/001-ohms-law/solution.md": "$R = V/I = 12/3 = 4\\,\\Omega$.\n",
    "01-physics/01-numerical/subsection.json": json.dumps(
        {"id": "physics-numerical", "title": "Numerical value", "order": 1}, indent=2
    ),
    "01-physics/01-numerical/001-speed/question.json": json.dumps(
        {
            "id": "phys-002",
            "order": 1,
            "type": "numerical",
            "preset": "numerical-no-penalty@1",
            "definition": {"unit": "m/s", "integer_only": False},
            "answer_key": {"accepted": [{"type": "tolerance", "value": "25", "absolute": "0.5"}]},
        },
        indent=2,
    ),
    "01-physics/01-numerical/001-speed/question.md": "A car covers $150\\,\\text{m}$ in $6\\,\\text{s}$ at constant speed. Find its speed in m/s.\n",
    "01-physics/01-numerical/001-speed/solution.md": "$v = 150/6 = 25\\,\\text{m/s}$.\n",
    "01-physics/02-passage/group.json": json.dumps({"id": "grp-1", "title": "Passage", "order": 2}, indent=2),
    "01-physics/02-passage/passage.md": "A body of mass $2\\,\\text{kg}$ is pushed by a constant net force of $6\\,\\text{N}$.\n",
    "01-physics/02-passage/001-acc/question.json": json.dumps(
        {
            "id": "phys-003",
            "order": 1,
            "type": "true_false",
            "preset": "true-false-1@1",
            "definition": {},
            "answer_key": {"correct": True},
        },
        indent=2,
    ),
    "01-physics/02-passage/001-acc/question.md": "The acceleration of the body is $3\\,\\text{m/s}^2$.\n",
    "01-physics/02-passage/001-acc/solution.md": "$a = F/m = 6/2 = 3\\,\\text{m/s}^2$.\n",
}

_ANSWER_KEY_TABLE = """\
| `type` | `definition` | `answer_key` |
|---|---|---|
| `mcq` | `{"options":[{"id":"a","content_md":"..."}, ...]}` (2-10 options, ids unique) | `{"correct":["b"]}` |
| `msq` | same as `mcq` | `{"correct":["a","c"]}` (optional `"accepted_sets":[["a","c","d"]]`) |
| `true_false` | `{}` | `{"correct": true}` |
| `numerical` | `{"unit":"m/s","integer_only":false}` (both optional) | `{"accepted":[Rule, ...], "partial":[{"match":Rule,"fraction":"1/2"}]}` (`partial` optional) |
| `text` | `{"max_length":200}` | `{"accepted":["Paris"],"case_sensitive":false,"normalize_whitespace":true}` |
| `matching` | `{"left":[{"id":"l1","content_md":"..."}],"right":[{"id":"r1","content_md":"..."}]}` | `{"pairs":{"l1":"r2","l2":"r1"}}` (every left id) |
| `ordering` | `{"items":[{"id":"i1","content_md":"..."}]}` (list in *any* order) | `{"order":["i3","i1","i2"]}` (correct sequence) |
| `multi_numerical` | `{"fields":[{"id":"f1","label":"x","unit":"m"}]}` | `{"fields":{"f1":{"accepted":[Rule]}}}` |

`Rule` (numbers are always JSON **strings**):

| `type` | Shape | Meaning |
|---|---|---|
| `exact` | `{"type":"exact","value":"2.5"}` | equal to the value |
| `range` | `{"type":"range","min":"2.4","max":"2.6","min_inclusive":true,"max_inclusive":false}` | between the bounds |
| `tolerance` | `{"type":"tolerance","value":"9.8","absolute":"0.05"}` or `...,"relative":"0.01"}` | within an absolute **or** relative tolerance (exactly one) |
| `significant_figures` | `{"type":"significant_figures","value":"0.004050","figures":3,"mode":"round"}` | the value rounded to `figures` significant figures *and written with that many* (`mode` `round` = exactly, `at_least` = at least; default `round`) |
| `decimal_places` | `{"type":"decimal_places","value":"2.675","places":2,"rounding":"half_up","require_exact_places":false}` | the value rounded to `places` decimals (`rounding` `half_up` or `truncate`; `require_exact_places` also demands that many digits are typed) |

Multiple-select (`msq`) definitions may also carry `"min_selections"` and `"max_selections"` (integers, at most the number
of options) when the source says "select exactly/at most N"; use a preset that fits ("select exactly two" presets exist).
Only add them when the source states such a rule.
"""


def preset_catalogue() -> list[dict]:
    """Current presets (latest version each) with a student-safe marking summary."""
    types_by_strategy = {s["key"]: s["types"] for s in grading.strategy_catalogue()}
    rows = []
    for preset in GradingPreset.objects.filter(archived=False).order_by("key"):
        version = preset.latest_version()
        if version is None:
            continue
        types = types_by_strategy.get(version.strategy, [])
        try:
            summary = grading.marking_summary(types[0], version.strategy, version.params) if types else ""
        except Exception:
            summary = ""
        rows.append(
            {
                "ref": version.ref,
                "name": preset.name,
                "strategy": version.strategy,
                "types": types,
                "summary": summary,
            }
        )
    return rows


def _preset_table(rows: list[dict]) -> str:
    lines = ["| `preset` value | Name | Strategy | Question types | Marking |", "|---|---|---|---|---|"]
    for r in rows:
        lines.append(
            f"| `{r['ref']}` | {r['name']} | `{r['strategy']}` | {', '.join(f'`{t}`' for t in r['types'])} | {r['summary']} |"
        )
    return "\n".join(lines)


def _tree(paths: list[str]) -> str:
    return "\n".join(paths)


PROMPT_MODES = ("complete_paper", "selected_sections", "solve_supplied")

_MODE_TEXT = {
    "complete_paper": """\
## Mode: complete paper

Convert **every** question, passage, instruction and solution that the administrator supplies into one ZIP.
Keep the source's section structure. If the source has no sections, use a single section named after the exam.""",
    "selected_sections": """\
## Mode: selected sections only

Convert **only** the sections listed below, and nothing else - ignore every other part of the source, even if it
is obviously part of the same paper. Keep the section ids and question ids that the source uses (or, when it has
none, follow the numbering of the source) so that the result can later be merged with other conversions.
Sections to convert: {sections}""",
    "solve_supplied": """\
## Mode: solve the supplied questions

The source contains questions **without** (complete) answer keys or solutions. For each question:

1. Copy the question text, options and figures exactly as supplied. **Never alter a question.**
2. Solve it carefully and write the `answer_key` and a step-by-step `solution.md` yourself.
3. Mark every question whose key or solution *you* produced with `"generated_by": "ai"` and `"source": "ai_import"` in
   `question.json`, and put a one-line summary of your confidence in `"verification_note"`
   (for example "Solved by the assistant; checked twice; ambiguity in part (b)").
4. Leave `verification_status` out (or `"unverified"`): AI answers are *never* verified. Use `"needs_review"` when you
   are unsure about the interpretation or the answer.
5. If a question cannot be solved from the information given (missing data, missing figure), do not guess: keep the
   question out of the ZIP and list it under *Missing information* with the reason.
6. If the source *does* supply a key or solution for some questions, copy that one and do not mark it as AI generated.""",
}


def build_prompt(
    *,
    verify_solutions: bool = False,
    exam_title: str = "",
    notes: str = "",
    mode: str = "complete_paper",
    sections: str = "",
    preserve_diagrams: bool = True,
    report_issues: bool = True,
) -> str:
    if mode not in PROMPT_MODES:
        raise ValueError(f"unknown prompt mode {mode!r}")
    limits = settings.PAPERLINE_LIMITS
    schemas = json_schemas()
    rows = preset_catalogue()
    schema_blocks = "\n\n".join(
        f"### `{name}` schema\n\n```json\n{json.dumps(schemas[name], indent=1)}\n```"
        for name in ("exam", "presets", "section", "subsection", "group", "question")
    )
    example_tree = _tree(sorted(EXAMPLE_FILES))
    example_files = "\n\n".join(
        f"=== FILE: {path} ===\n{EXAMPLE_FILES[path].rstrip()}\n=== END FILE ===" for path in sorted(EXAMPLE_FILES)
    )
    title_line = f'The exam title is: "{exam_title.strip()}".' if exam_title.strip() else "Use the title found in the source; if none, ask or use a neutral placeholder and list it under *Ambiguities*."
    notes_block = f"\n## Notes from the administrator\n\n{notes.strip()}\n" if notes.strip() else ""
    mode_block = _MODE_TEXT[mode].format(sections=sections.strip() or "(the administrator will name them in the next message)")
    diagrams = (
        """\
## Diagrams and figures

**Preserve every diagram, graph, circuit, table image and photograph as a separate image file.**

* Store each figure as its own PNG/JPEG/WebP in the `assets/` folder of the question (or passage group) that uses it and
  reference it with `![short description](assets/<file>)` at the place where it appears in the source.
* A figure that is part of an option goes into the same `assets/` folder and is referenced from the option's `content_md`.
* A question that is *only* an image is allowed: `question.md` then contains just the image reference. Give the image a
  meaningful alt text.
* Never replace a figure by a verbal description, ASCII art, or a redrawn approximation. If you cannot produce the image
  file itself, write the reference marker `[FIGURE MISSING]` in the Markdown instead and list the question under
  *Missing images*.
* A figure used only in the worked solution goes into the same folder and is referenced from `solution.md`.
"""
        if preserve_diagrams
        else """\
## Diagrams and figures

The administrator does **not** need images: describe a figure in words only if the source already does. Do not draw or
invent figures. List every question whose meaning depends on a figure under *Ambiguities*.
"""
    )
    verification = (
        """\
## Solution verification (requested)

The administrator asked you to **verify the solutions**. For every question that has an answer key or solution:

1. Solve the question independently *before* looking at the supplied answer.
2. Compare your result with the supplied key.
3. **Never change the supplied key or solution yourself.** Keep the source's answer in the ZIP and list every
   disagreement under *Verification findings* in your chat reply: question id, supplied answer, your answer, one-line reasoning.
4. If you cannot solve a question with confidence, say "not verified" for it rather than guessing.
"""
        if verify_solutions
        else """\
## Solution verification (NOT requested)

Do **not** solve or second-guess the questions. Transcribe the supplied answer keys and solutions exactly as given.
If a question has no answer key in the source, do not invent one: see *Missing information* below.
"""
    )
    if mode == "solve_supplied":
        verification = (
            """\
## Solution checking

Where the source supplies an answer key or solution, solve the question independently first, then compare. **Never
overwrite the supplied key**: keep it in the ZIP and list every disagreement under *Verification findings*.
"""
            if verify_solutions
            else """\
## Solution checking (NOT requested for supplied keys)

Where the source already supplies a key or solution, copy it unchanged. Your own solving applies only to questions
that have none.
"""
        )
    reply_items = [
        "1. The ZIP (or the file blocks).",
    ]
    if report_issues:
        reply_items += [
            "2. **Ambiguities**: every place where the source was unclear (unreadable text, doubtful numbering, possible typos) and what you did.",
            "3. **Missing information**: missing answers, solutions, marks, figures. Name the question ids. Also list **missing images** separately.",
            "4. **Assumptions**: presets chosen, option mapping, section grouping.",
        ]
    else:
        reply_items += ["2. A one-line list of any question you could not convert (id and reason). Nothing else is needed."]
    n = len(reply_items) + 1
    reply_items.append(
        f"{n}. **Verification findings**: disagreements with the supplied answers (see above)."
        if (verify_solutions or mode == "solve_supplied")
        else f"{n}. (No verification was requested.)"
    )
    reply_items.append(f"{n + 1}. A closing reminder: *This content was machine-converted and must be reviewed by an administrator before use.*")
    reply_block = "\n".join(reply_items)

    return f"""\
# Task: convert exam questions into a Paperline ZIP (format {FORMAT_VERSION})

You are a careful data-conversion assistant. The administrator will give you exam questions (and possibly
solutions and images). Convert them into a ZIP archive that the **Paperline** examination portal can import.
{title_line}
{notes_block}
{mode_block}

## Golden rules

1. **Preserve the source verbatim.** Copy question text, option text and solutions exactly. Do not rewrite,
   shorten, translate, "improve" or re-number. Only change formatting to Markdown + LaTeX.
2. **Never invent** questions, options, answers, solutions, marks or images. If something is missing or unclear,
   leave the minimum required placeholder out of the ZIP and list it in your reply (see *Missing information*).
   The one exception is `solve_supplied` mode, where you write keys and solutions yourself and flag them as AI generated.
3. **Mathematics in LaTeX**: inline `$...$`, display `$$...$$`. Chemistry as `$\\ce{{...}}$` is *not* supported; write
   `$\\mathrm{{H_2O}}$`. Do not use HTML (it is not rendered).
4. **Images**: only PNG, JPEG or WebP, stored in the `assets/` folder of the question (or passage group) that uses
   them and referenced as `![description](assets/<file>)` (see *Diagrams and figures*). If the source mentions a figure
   that you do not have, do **not** draw or fabricate it: leave a visible marker `[FIGURE MISSING]` in the Markdown so
   the admin notices.
5. Every question needs an **answer key** that matches its type, a **grading preset** from the catalogue below, and
   (strongly recommended) a **solution**. Never guess a preset: if the marking scheme is not stated, use the most
   common preset for that type and list the choice under *Assumptions*.
6. The administrator **must review everything you produce** before it is used for a real examination. Say so at the end.

{verification}
{diagrams}
## Output

* If you can create files: produce **one ZIP file** with exactly the layout below and give it to the administrator.
* If you cannot create files: output **every file** of the archive in this exact format (one block per file, paths
  relative to the archive root, no extra commentary inside blocks; binary images cannot be output, list them under
  *Missing information*):

```
=== FILE: path/in/archive ===
<file contents>
=== END FILE ===
```

* **Do not add any other file to the ZIP** (no README, no report). Anything not in the allowed list is rejected.
  Put your notes in the chat reply, not in the archive.

## Layout (format {FORMAT_VERSION})

```
exam.json                  required
instructions.md            optional exam instructions (Markdown, no images)
presets.json               optional, only for presets that are NOT in the catalogue below
NN-section-name/           one folder per section
  section.json             required marker file
  instructions.md          optional
  NNN-question-name/       a question placed directly in the section
    question.json          required marker file
    question.md            required question text
    solution.md            recommended solution
    assets/*.png|jpg|jpeg|webp
  NN-subsection-name/      optional subsection
    subsection.json        required marker file
    instructions.md        optional
    NNN-question-name/ ...
  NN-passage-name/         a passage group (shared passage + several questions)
    group.json             required marker file
    passage.md             required, the shared passage text
    assets/...             images used by the passage
    NNN-question-name/ ... the group's questions (folder layout as above)
```

Rules:

* Folder numbers are only for humans. The **`id` and `order` fields are authoritative.** `order` is a positive
  integer, unique among siblings (questions and passage groups of one folder share one sequence; subsections form
  their own; sections form their own). Keep a folder's number equal to its `order`.
* Ids match `[A-Za-z0-9_.:-]{{1,100}}` and are unique per kind (section, subsection, group, question). Use ids from
  the source when it has them (for example `Q17`), otherwise `q001`, `q002`, ...
* Folder names: letters, digits, `-`, `_`, spaces; no `..`, no leading `/`, no backslashes.
* Only these file names exist: `exam.json presets.json instructions.md section.json subsection.json group.json
  question.json question.md solution.md passage.md` plus images in `assets/`. Names are case-sensitive.
* A subsection may hold questions and passage groups; a section may hold subsections, questions and passage groups
  (direct questions are shown before its subsections). Nothing nests deeper.
* In JSON, the optional keys may be omitted. Unknown keys are rejected.
* Format {FORMAT_VERSION} adds optional keys that you normally do **not** set: `variant_key` and `pin_position` (question pools),
  `policies` in `section.json`/`subsection.json` (shuffle, navigation, response limits, pools) and the optional exam
  `policies`. Use them only when the administrator's notes ask for them. The keys you *may* set on a question are
  `"generated_by": "ai"` and `"source": "ai_import"` (for content you wrote), `"verification_note"` (short text) and
  `"verification_status"` (`unverified` or `needs_review` only - **never `verified`**: only a human can verify).
* Assets are referenced relative to the folder that contains `assets/`, e.g. `![Circuit](assets/circuit.png)`.
  Option texts inside `question.json` may also contain such references.

## Question types

{_ANSWER_KEY_TABLE}
* Option, item and field `id`s are short stable keys (`a`, `b`, `c`, ...). The letters students see are generated
  later; **do not** put "(A)" or "1." labels into `content_md`.
* `answer_key` ids must exist in `definition`. For `mcq` exactly the correct option id(s); for `msq` all correct ids.
* If the source marks answers as letters (A, B, C, D), map them to the option ids in the order listed (A -> `a`).

## Grading presets available right now

Use the `preset` value exactly as written (`key@version`). Only use a preset for the question types listed.

{_preset_table(rows)}

If the source's marking scheme matches none of these, define a new preset in `presets.json` (key = lowercase
letters, digits, `-`; version = 1) using a strategy from the table; otherwise use the closest catalogue preset and
list it under *Assumptions*. Parameters are strings. Do not redefine a preset key that is in the catalogue.

## JSON Schemas

{schema_blocks}

## Worked example

File tree:

```
{example_tree}
```

File contents:

```
{example_files}
```

## Validation requirements (the import rejects the archive otherwise)

* `exam.json` has `format` = `paperline-exam`, `format_version` = `{FORMAT_VERSION}`, a `title`, a `timing.mode`
  (`untimed`, `global`, `window` or `individual`; dates/durations may be left out - the admin sets them) and `policies`
  (an object, `{{}}` is fine).
* Every JSON file validates against its schema; text files are UTF-8; JSON has no comments or trailing commas.
* Every question has `question.json` and a non-empty `question.md`; every passage group has `passage.md`.
* `answer_key` is consistent with `definition` and the type (ids exist, an MCQ has at least one correct option, matching
  covers every left id, an ordering is a permutation of the item ids, numerical rules are valid numbers).
* `preset` exists in the catalogue or in `presets.json`, and fits the question type.
* All ids unique per kind; `order` unique among siblings.
* Every `assets/...` reference resolves to a file in the same folder; images are real PNG/JPEG/WebP files.
  No external image URLs, no `asset:` references, no other file types, no archives, no scripts.
* Limits: archive at most {limits['ZIP_MAX_BYTES'] // (1024 * 1024)} MB, {limits['ZIP_MAX_ENTRIES']} entries, each text file at most
  {limits['TEXT_FILE_MAX_BYTES'] // 1024} KB, each image at most {limits['IMAGE_MAX_BYTES'] // (1024 * 1024)} MB.

## Your reply must contain

{reply_block}

Now wait for the administrator's questions and files.
"""
