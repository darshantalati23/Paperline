# V2 grading: audit, new rules and strategies

Implementation: `backend/apps/grading/`. Reference tables: `docs/GRADING.md`. All arithmetic is exact
(`fractions.Fraction`); rules are declarative data, nothing is evaluated.

## 1. Audit (before V2)

| Area | Status | Example |
|---|---|---|
| mcq / true_false | `fixed` (+4/-1/0), `fractional_negative` (GATE 1/3) | `gate-mcq-2`: +2, wrong -2/3 |
| numerical | accepted rules: exact, range (inclusive/exclusive ends), tolerance (absolute or relative); partial ranges, first match wins | `{"type":"range","min":"9","max":"11","min_inclusive":false}` |
| text | accepted strings, NFC, whitespace/case flags | `text-exact` |
| msq | exact, JEE subset-partial, proportional, weights, correct-minus-incorrect, combination table, accepted alternative sets, rule engine (`msq_rules`) | `msq-jee-advanced`: 4 / +1 per correct / -2 |
| matching, ordering, multi_numerical | `component`: all-or-nothing or per-part with penalty | `matching-per-pair` |
| Gaps found | no significant-figure / decimal-place rules; typed text of numerals only partly relied on; no selection limits for msq; no tiered ("N or more correct") or grouped scoring; overlapping rules only detected when an earlier rule was *statically* always true; no private description of a policy | |

The 22 V1 built-in presets (`mcq-4-1` ... `multi-numeric-per-field`) were audited: every one validates cleanly,
produces a student-safe summary, and is unchanged (their version 1 is never modified).

## 2. Numeric answer keys

Key: `{"accepted": [rule, ...], "partial": [{"match": rule, "fraction": "1/2"}, ...]}`. A `rule` is one of:

```json
{"type":"exact","value":"2.5"}
{"type":"range","min":"9","max":"11","min_inclusive":false,"max_inclusive":true}
{"type":"tolerance","value":"100","absolute":"0.5"}            // or "relative":"0.01"; inclusive
{"type":"significant_figures","value":"0.004050","figures":3,"mode":"round"}
{"type":"decimal_places","value":"3.14159","places":2,"rounding":"half_up","require_exact_places":false}
```

**Precedence:** accepted rules are tried first, in any order (any match = full marks); only if none matches the
`partial` entries are tried in listed order and the first match decides the fraction. Everything works together:
several accepted ranges, exact values, tolerances and the new precision rules may sit in one key; partial entries
accept every rule type too (e.g. half marks for the right value written with the wrong precision).

### `significant_figures`
`figures` 1-15. The target is `value` rounded **half away from zero** to `figures` significant figures. The response
must be numerically equal to the target **and** be written (as typed) with:
* `mode: "round"` (default): exactly `figures` significant figures. `value 0.004050, figures 3` accepts `0.00405` and `.00405`; refuses `0.004050` (4 s.f.), `0.0040`, `0.00406`.
* `mode: "at_least"`: `figures` or more. Because the value must still equal the target, only trailing zeros may be added: accepts `0.00405`, `0.004050`, `0.0040500`; refuses `0.0040501`.

Counting convention for typed text: sign ignored; leading zeros never count; zeros after a decimal point always count;
trailing zeros of a number with **no** decimal point do not count (`1200` is 2 s.f., `1200.` is 4); `0` is 1 s.f. and
`0.00` is 2. Consequence: a target such as `999.5` at 3 s.f. rounds to `1000`, which cannot be typed with exactly 3 s.f.
(use `at_least` with `1000.`). Scientific notation (`4.05e-3`) is **not** accepted as input (unchanged V1 rule: sign,
digits, one decimal point), so very large/small values cannot be typed with a chosen precision.

### `decimal_places`
`places` 0-12. Target = `value` rounded to `places` decimals: `rounding: "half_up"` (half away from zero:
2.675 -> 2.68, -2.675 -> -2.68) or `"truncate"` (toward zero: 2.675 -> 2.67). The response must equal the target;
with `require_exact_places` its typed text must have exactly `places` digits after the point (`3.10` ok, `3.1` not;
for 0 places `3` and `3.` are ok, `3.0` is not).

`normalize_response` keeps the typed string exactly (trimmed only): `"0.004050"` stays `"0.004050"`; storing code must
not re-format numerals. `api.answer_format_hint(answer_key)` returns a student-safe sentence such as
"Give your answer to 3 significant figures." (never the value).

## 3. MSQ selection limits

`definition.min_selections` / `definition.max_selections` (optional integers, 1..option count, min <= max; errors
`invalid_selection_limit`). Validation also reports `selection_limits_exclude_answer` (error when no correct set /
accepted set fits the limits; warning when only some do).
* More than `max_selections` -> `normalize_response` raises `ResponseInvalid` (path `selected`), so the server rejects the save.
  A *stored* payload over the limit is graded as unanswered with `details.invalid_response`.
* Fewer than `min_selections` (but not blank) is **not rejected and not penalised specially**: it is treated as answered
  and graded by the strategy; `details.facts.below_min` is true. (Decision: no `under_min` switch; keeps grading simple and predictable.)
* Bounds and truth tables leave out selections above the maximum (they cannot occur); rows below the minimum carry `under_min: true`.

## 4. New strategies (both MSQ)

### `msq_threshold`
```json
{"tiers":[{"min_correct":2,"score":"4"},{"min_correct":1,"score":"1"}],"default":"0","any_wrong":"-1","unanswered":"0"}
```
Tiers by `correct_selected`; the tier with the highest reached `min_correct` applies (list order irrelevant);
below the lowest tier -> `default`. If `any_wrong` is set, any incorrect option overrides everything with that score.
Checks: `duplicate_tier` (error), `tier_not_monotonic`, `tier_unreachable` (more correct options needed than exist). 1-10 tiers.

### `msq_groups`
```json
{"groups":[
  {"name":"Statements 1-2","options":["a","b"],"mode":"all_or_nothing","score":"2","otherwise":"0"},
  {"name":"Statements 3-4","options":["c","d"],"mode":"per_correct","per_correct":"1","per_incorrect":"1"}],
 "min_score":"0","max_score":"3","unanswered":"0"}
```
Each group is scored on its own and the scores are summed, then clamped to the optional `min_score`/`max_score`.
`all_or_nothing`: `score` when the selected options inside the group equal the group's correct options (an empty group
selection counts as right when the group has no correct option), else `otherwise`. `per_correct`: `per_correct` x correct
chosen in the group minus `per_incorrect` x wrong chosen in it. Errors: `overlapping_groups`, `duplicate_group_name`;
warnings: `ungrouped_option`, unknown options. 1-10 groups. A blank answer scores `unanswered` (the groups are not consulted).

## 5. Rule-engine diagnostics (`api.rule_stats`, returned by validate as `rule_stats`)

For `msq_rules`, `msq_threshold`, `msq_combination` on questions with <= 12 options (every selection enumerated):
`{"kind","total","items":[{"index","label","matches","fires","shadowed_by":[...]}],"default_fires","unanswered", ...}`.
`matches` = selections whose condition holds, `fires` = selections it decides (first match wins). Warnings:
`rule_never_applies` (message says "never matches" or "already decided by earlier rule N"), `blank_uses_default`
(blank falls through to a non-zero default), and, from the admin validate endpoint only, `default_never_used`.

## 6. Public vs private

* `marking_summary` (student-safe): never lists weights, combinations, tiers, groups or rules naming options.
* `admin_explanation` (private): full plain-language policy including answer-dependent parts. Returned only by
  `POST /api/admin/grading/validate` (`admin_explanation`) and by preset versions in `/api/admin/grading/presets[/key]`
  (`versions[].admin_explanation`). `api.admin_explanation(qtype, strategy, params)`.
* The grading `details.facts` stored with results no longer include the internal `correct_ids` list.

## 7. New built-in presets (added idempotently; V1 versions untouched)

`numerical-sigfig-4-0`, `numerical-decimals-4-1` (fixed marks, meant for keys that use the precision rules),
`msq-pick-2-correct-minus-incorrect` (+2/-1, 0..4, for "choose 2" questions), `msq-threshold-example`, `msq-groups-example`.
Selection limits and precision rules live on the *question*; presets hold only the marking policy.

## 8. Known limits
Scientific notation input is not accepted; stats/truth tables are exhaustive only up to 12 / 6 options respectively
(sampled above); the group strategy has no cross-group conditions (use `msq_rules` for those).
