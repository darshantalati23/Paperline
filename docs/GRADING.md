# Grading reference

Implementation: `backend/apps/grading/`. Contract overview: `docs/ARCHITECTURE.md` §4–5.
Other modules use only `apps.grading.api`.

## Pipeline

```
payload ──normalize_response──▶ canonical response | None
        ──evaluate_facts (response_types.py)──▶ facts
        ──strategy.grade(facts, params) (strategies.py)──▶ exact Fraction score + explanation
        ──classify──▶ correct | partial | incorrect | unanswered
```

* Arithmetic is exact (`fractions.Fraction`); numbers travel as JSON strings
  (`"4"`, `"-1"`, `"0.25"`, `"1/3"`). Floats are rejected.
* **Rounding / display:** scores are never rounded in storage. `display_score`
  rounds to 2 decimal places, half-up, trailing zeros removed (`-1/3` → `-0.33`).
  Totals are summed exactly first and rounded once. Exact strings use
  `fraction_to_str` (`"-1/3"`).
* `grade()` never raises for a stored payload that no longer fits the question:
  it is graded as unanswered and `details.invalid_response` records why.
  Strategy / params problems raise `GradingConfigError` (a `ValueError`).
* `GradeResult.max_score` is the exact maximum achievable under the policy (`score_bounds`).

## Facts per type

| type | facts |
|---|---|
| mcq | `correct` (selected id is in `answer_key.correct`) |
| msq | `selected`, `correct_selected`, `incorrect_selected`, `total_selected`, `total_correct`, `total_incorrect`, `total_options`, `missed_correct`, `exact` (equals `correct` or any `accepted_sets`), `correct` (= `exact`). "Incorrect" is always relative to `answer_key.correct`. |
| true_false | `correct` |
| numerical | `correct` (an `accepted` rule matched), `partial` + `fraction` + `rule_index` (a `partial` entry matched; first match wins) |
| text | `correct` (after NFC, optional whitespace collapse/trim, optional case folding per key flags) |
| matching / ordering / multi_numerical | `components_total`, `components_correct`, `components_attempted`, `all_correct`, `correct` |

Numeric rule edges: `exact` equality; `range` honours `min_inclusive`/`max_inclusive`
(default both true); `tolerance` is inclusive (`|x − v| ≤ absolute` or `≤ relative × |v|`).
Student numbers: optional sign, digits, optional decimal point (`-2.5`, `3`, `.5`);
exponents, commas and fractions are rejected; `integer_only` rejects non-integers.

Matching is one-to-one: a right item may be used at most once in a response and in a key.
Blank answers (`""`, `[]`, `{}`, `null`, empty pairs/values) normalise to `None`.

## Strategies

Money-style params are signed **scores** (`incorrect: "-1"`); params named `per_incorrect`
and `per_wrong` are positive **magnitudes** that are subtracted.

| strategy | types | params (defaults) |
|---|---|---|
| `fixed` | mcq, true_false, numerical, text | `correct`, `incorrect`=0, `unanswered`=0. Numerical partial ranges award `correct × fraction`. |
| `fractional_negative` | mcq, true_false | `marks`, `negative_fraction` (wrong = −marks×fraction), `unanswered`=0 |
| `msq_exact` | msq | `correct`, `incorrect`=0, `unanswered`=0 |
| `msq_subset_partial` | msq | `full`, `per_correct`=0, `incorrect`=0, `unanswered`=0. Exact → `full`; any incorrect option → `incorrect`; else `per_correct × correct_selected`. |
| `msq_proportional` | msq | `full`, `incorrect`=0, `unanswered`=0. No incorrect option → `full × correct_selected / total_correct`. |
| `msq_weighted` | msq | `weights` {id: score}, `min_score`/`max_score` (optional clamp), `unanswered`=0. Score = sum of selected weights. |
| `msq_correct_minus_incorrect` | msq | `per_correct`, `per_incorrect`=0, `min_score`/`max_score` (optional), `unanswered`=0 |
| `msq_combination` | msq | `combinations` [{`options`, `score`}], `default`=0, `unanswered`=0. Exact set match, order irrelevant. |
| `msq_rules` | msq | `rules`, `default`, `min_score`, `max_score` (all required; see below). Blank answers also run through the rules (use an `unanswered` rule). |
| `msq_threshold` | msq | `tiers` [{`min_correct`, `score`}], `default`=0, `any_wrong` (optional override), `unanswered`=0 |
| `msq_groups` | msq | `groups` [{`name`, `options`, `mode`, ...}], `min_score`/`max_score`, `unanswered`=0 |
| `component` | matching, ordering, multi_numerical | `mode` = `all_or_nothing` (`full` if all parts right else `incorrect`) or `per_component` (`per_component × correct − per_wrong × (attempted − correct)`), `unanswered`=0 |

Unknown params are errors (`extra="forbid"`). `GET /api/admin/grading/strategies`
returns each strategy's label, description, types, params JSON Schema and defaults.

### Classification

`unanswered` (no answer) → `correct` (facts say fully correct) → `partial`
(score > 0, or a numeric partial range matched) → otherwise `incorrect`.

### Bounds and marking summaries

`score_bounds` returns the exact (min, max) including the unanswered score. MSQ
strategies enumerate all 2ⁿ selections (n ≤ 12; questions are limited to 10 options).
`marking_summary` is student-safe: it never lists option weights, combination tables or
rules naming options, e.g. `Partial credit by option weights; max 4, min −2`.

## Rule engine (`msq_rules`)

Rules are data, interpreted by a pure evaluator (`rules.py`); nothing is executed.
First matching rule wins, else `default`; the result is clamped to `[min_score, max_score]`.
Schema: see ARCHITECTURE §5. Limits: ≤ 50 rules; expression depth ≤ 6, ≤ 8 args per op;
condition nesting ≤ 6; `sub`/`div` need ≥ 2 args; `div` by zero (any later divisor) yields `0`.
Compare variables: `correct_selected, incorrect_selected, total_selected, total_correct,
total_incorrect, total_options, missed_correct`.

## Validation

* `validate_definition`, `validate_answer_key` — structure (ids unique, 2–10 options, key ids exist, permutations, matching covers every left id, numeric rules well formed, `min ≤ max`, partial fractions in [0,1] …).
* `validate_strategy_params` — schema errors with paths (`params.rules[2].when.var`), `min_exceeds_max`, `negative_max_score`, `negative_magnitude`, `conflicting_combinations` (error) / `duplicate_combination` (warning), `unreachable_rule`, `unreachable_default`, `never_matches` (warnings), `unknown_strategy`.
* `validate_question_grading` — adds `strategy_type_mismatch`, `unknown_option_ref` (weights / combinations / rule conditions), `option_without_weight` (warning), `outcome_clamped` (warning), `rule_never_applies` (warning; semantic check over all selections), `negative_max_score`.

Errors block saving; warnings do not.

## Truth tables

`truth_table(...)` (mcq, msq) lists every selection with `selected`, exact `score`,
`display_score`, `classification`, `explanation`. Exhaustive (including the empty answer)
for ≤ 6 options (`exhaustive: true`); otherwise a sample: empty, each single option, the
correct set, the correct set ± one option, all options.

## Presets and versions

A preset (`key`, name, description) owns immutable versions `(version, strategy, params, notes)`.
Questions reference `key@version`; editing a policy always creates the next version, so
published exams keep the exact behaviour they were built with. Built-in presets
(`is_builtin`, version 1) are created idempotently after every `migrate`; they can receive
new versions but existing versions are never changed.

Built-in keys: `mcq-4-1`, `mcq-3-1`, `mcq-1-0`, `gate-mcq-1`, `gate-mcq-2`, `true-false-1`,
`msq-exact-no-penalty`, `msq-exact-penalty`, `msq-jee-advanced`, `msq-proportional`,
`msq-weighted`, `msq-correct-minus-incorrect`, `msq-combination`, `msq-rules-example`,
`numerical-no-penalty`, `numerical-penalty`, `text-exact`, `matching-all-or-nothing`,
`matching-per-pair`, `ordering-all-or-nothing`, `ordering-per-position`, `multi-numeric-per-field`.

## Admin API (`/api/admin/grading/`, admin role only)

| request | result |
|---|---|
| `GET strategies` | `{"strategies": [{key, label, description, types, params_schema, defaults}]}` |
| `GET presets` | `{"presets": [preset]}` |
| `GET presets/<key>` | `preset` |
| `POST presets` `{key, name, description?, strategy, params, notes?, clone_from?: "key@version"}` | 201 `preset` (v1); 409 `preset_exists`; 400 `validation_error` with `details.issues` |
| `POST presets/<key>/versions` `{strategy?, params, notes?}` | 201 `preset` with the new version appended; 409 `preset_archived` |
| `PATCH presets/<key>` | only `name`, `description`, `archived` |
| `POST validate` `{strategy, params, sample?: {type, definition, answer_key}}` | `{issues, bounds: {min, max, display_min, display_max} \| null, summary, truth_table \| null}` |

`preset` = `{key, name, description, is_builtin, archived, created_at, latest_version, usage_count,
versions: [{id, version, ref, strategy, params, notes, summary, created_at, usage_count}]}`.
`usage_count` is the number of `questions.Question` rows referencing the version (0 if the
question bank is unavailable). Without a `sample`, `validate` uses a built-in sample for the
strategy's first applicable type (MSQ: options a–d, correct a and c); option-reference
findings against that sample are downgraded to warnings. Bounds, summary and truth table are
withheld while any error exists.

## V2 additions

See `docs/v2/grading.md` for the full definitions: `significant_figures` and `decimal_places` numeric rules (and
precedence), msq `min_selections`/`max_selections`, `msq_threshold`, `msq_groups`, `rule_stats`, `admin_explanation`
(private; admin endpoints only) and the five new built-in presets (27 in total).
