# V2 Analytics and telemetry

Owner: analytics + integrity (`backend/apps/analytics`, `backend/apps/integrity`).
Binding contract: `docs/V2-CONTRACTS.md` sections 3, 5, 6. Telemetry rules and limits: `docs/INTEGRITY.md`.

All numbers that are marks come back as `{"exact": "7/3", "display": "2.33", "value": 2.3333}`
(exact fraction string, 2-dp display string, float for charts). Ratios come back as
`{"ratio": "2/3", "percent": "66.67", "value": 0.6667}`. Errors use the uniform error shape.
**Viewing time is never solving time or effort.**

## 1. Console telemetry (for the console team)

| Call | Notes |
|---|---|
| `POST /api/student/attempts/{id}/heartbeat` `{visible, focused, question_key?, client_ts?}` | Header `X-Attempt-Session` required. One per 15 s per attempt, otherwise `429 heartbeat_rate_limited` (`details.retry_after_seconds`). Send every 15 s while the exam page is open, also when hidden (`visible:false`). Response: `{ok, stored, server_ts, next_in_seconds: 15, announcements: [{id, message, created_at}]}`. `409 session_superseded` / `409 attempt_closed` as for other writes. |
| `POST /api/student/attempts/{id}/events` `{events:[{id, kind, question_key?, client_ts?, payload?}]}` | Client-safe kinds: `client_offline`, `client_online` (payload `{offline_ms}` when coming back), `instructions_opened/closed`, `calculator_opened/closed`, `focus_lost/gained`, `fullscreen_exit/enter`, `announcement_seen` (payload `{announcement_id}`). Max 50 per batch. |
| `POST /api/student/attempts/{id}/visibility` | unchanged (one completed hidden period). |
| `GET /api/student/attempts/{id}/announcements` | `{announcements:[{id, message, created_at, seen}], unseen}`. Only messages created at or after the attempt started. |

Heartbeat, events and visibility share the throttle scope `telemetry`.

Admin: `POST /api/admin/exams/{id}/announcements {message}` (<= 500 chars, append-only, `201`),
`GET /api/admin/exams/{id}/announcements`, `GET /api/admin/exams/{id}/incidents`,
`GET /api/admin/exams/{id}/monitor?status=` (see `INTEGRITY.md`). Monitor rows gain
`connection {state, last_heartbeat_at, heartbeat_age_seconds, visible, focused}`, `paused`, `grading`.

## 2. Time reconstruction (`apps/analytics/timeline.py`)

Pure and deterministic; uses **server** timestamps only. The attempt `[start, end]` is cut at every
interval boundary and each piece goes to exactly one bucket (they add up to `elapsed_seconds`):

1. `paused` - administrator pause (`attempt_paused` .. `attempt_unpaused`; an unclosed pause runs to the end).
2. If a question is open (server `question_enter` .. `question_exit`), first match of:
   `offline` > `hidden` > `instructions` > `calculator` > `viewing`.
3. Otherwise `unattributed` (between sections, before the first and after the last question).

Evidence:

* **hidden**: `visibility_hidden` event: `[server_ts - duration_ms, server_ts]` (report time is when the page became visible; duration is client-reported, max 24 h).
* **offline**: (a) only when heartbeats exist: for consecutive presence signals (every event, the attempt start and end) more than **45 s** apart, `[previous + 45 s, next]`; (b) `client_online` with `payload.offline_ms`: `[server_ts - offline_ms, server_ts]`.
* **overlays**: `instructions_opened/closed`, `calculator_opened/closed` pairs; an overlay never closed in the log counts as zero time (legacy attempts) and is counted in `anomalies.unclosed_overlays`.
* **focus**: `focus_lost/gained` pairs are reported as `unfocused_viewing_seconds` (informational, not subtracted).
* Open intervals end at the attempt end; every interval is cut to its section window (sectional exams) and to `[start, end]`.
* Dedup: identical (kind, question, timestamp) repeats and repeated `period_id`s are dropped (`anomalies.duplicate_events`); a stray exit is ignored (`stray_exits`); an enter that follows an enter without exit closes the earlier interval at the new enter (`missing_exits`).
* Event scan cap: 20 000 events per attempt (`events_truncated`).

`telemetry` coverage: `legacy` = no heartbeats (offline time cannot be observed; **all** viewing time is
reported in `uncertain_seconds`, nothing is invented); `partial` = heartbeats cover (each heartbeat covers 45 s) less
than 90% of the attempt; `full` otherwise. `uncertain_seconds` = offline time (+ all viewing time when legacy).

Per question: `visits`, `viewing_seconds`, `first_visit_viewing_seconds`, `revisit_viewing_seconds`, `hidden_seconds`,
`offline_seconds`, `instructions_seconds`, `calculator_seconds`, `foreground_seconds`.

**Response history**: from `response_changed/response_cleared` events whose `payload` has the V2 key `payload`.
Per question `state`: `available | partial | unavailable` (events without payload are shown as `"unavailable"`, never reconstructed).

**Cumulative score progression**: each question's *final* score is credited at the server time its *final*
response was saved. Unanswered questions contribute 0 and are not plotted.

## 3. Student API: `/api/student/analytics/`

Own attempts only (someone else's attempt id is `404`), submitted attempts only (`409 not_submitted`), and only
what the release flags allow (`apps.results.services.visible_flags`, V1 fallback: scores timestamp gives
`scores/breakdown/ranks/cohort`, solutions timestamp gives `responses/answers/solutions`).
Anything not allowed is `403 results_not_released` (`details.required`).

| Endpoint | Needs flag | Content |
|---|---|---|
| `attempts/{id}/overview` | `scores` (rest: `breakdown`) | score, exact marks, max attainable, counts (attempted/visited/skipped/unvisited/correct/partial/incorrect/unanswered), strict accuracy, partial-credit metrics, negative marking, marks per minute. Without `breakdown` only `score` plus `withheld: [...]`. |
| `attempts/{id}/time-strategy` | `breakdown` | totals, `timeline` (visits, transitions with `section_change`/`revisit`, section spans, offline intervals), per-question times, `speed_vs_correctness` points, `time_distribution` (bins, median, P90), early/late `halves`, `progression`, `anomalies`, `definitions`. |
| `attempts/{id}/sections-topics` | `breakdown` | sections and subsections, by question type, by difficulty, topics (each with its own denominator), `topic_weaknesses`, `topic_overlap`. |
| `attempts/{id}/compare` | `scores` + `cohort` and/or `ranks` | anonymised cohort, see 3.1. |
| `attempts/{id}/questions?filter=&classification=&section=` | `breakdown` (+ `responses` for the `response` field) | filterable list, see 3.2. |
| `attempts/{id}/review-flags` | `breakdown` | marked-for-review outcomes. |
| `attempts/{id}/response-changes` | `responses` (+ `answers` for transitions) | per-question change sequence; transitions only when answers are released. |
| `attempts/{id}/recommendations` | `breakdown` | deterministic rules with supporting question keys. |
| `history` | per exam `scores` | this student's submitted attempts across exams, `distinct_maxima`, `by_exam` grouping, "different papers" note. |

### Definitions (overview)

* **marks** = sum of final scores of the questions that count (`status=graded`, `counted=true`; best-of losers and dropped/errored questions are excluded). **max attainable** = sum of maxima of the same questions (from the delivered set, never snapshot totals).
* **attempted** = graded question with a saved answer; **visited** = opened at least once (`Response.visited`); **skipped** = visited, not answered; **unvisited** = never opened.
* **strict accuracy** = fully correct / attempted (partial credit is not correct).
* partial credit: `any_credit_rate` = attempted with score > 0 / attempted; `partial_share_of_positive_marks`; `marks_efficiency` = net marks / maximum marks of attempted questions.
* negative marking: `marks_lost` = sum of |negative scores|; count of negatively marked questions.
* **marks per minute** = net marks / (start to submission minus pauses, in minutes).
* **halves**: attempt split at the midpoint between start and submission; a question belongs to the half where its final answer was saved; viewing time to the half where the visit started.
* **P90** = nearest rank: the ceil(0.9 n)-th smallest.

### 3.1 Compare (anonymised)

* Cohort = one attempt per student (`apps.results.services.ranked_attempts`/`apps.results.ranking`; fallback: first attempt) plus *this* attempt when it is not the student's counted one (`this_attempt_is_ranked: false`); attempts with a grading error are left out.
* Fewer than **5** participants: `available:false` with a reason; no peer figure at all. Minimum and maximum scores are never exposed; no identities, responses or individual peer scores.
* `rank` (needs `ranks`): standard competition ranking over total marks ("1224"); `tied_with`; `percentile` = % of participants who scored the same or less; `beaten_percent` = % who scored strictly less.
* `marks` (needs `cohort`): mean, median, `difference_from_mean`, `top10` only when n >= **10**: `threshold` = lowest score inside the best ceil(n/10), `mean_of_top_group`, `group_size`.
* `sections[]` (and `subsections[]`): your marks/accuracy/viewing seconds vs. cohort mean and median marks, pooled strict accuracy, mean/median viewing seconds, per part suppressed when fewer than 5 participants had that part.
* `completeness {complete, reasons[]}` + `provisional`: reasons are `attempts_in_progress`, `start_still_possible` (exam open and before `latest_start_at`/`closes_at`), `retakes_remaining` / `retakes_unlimited`, `grading_unresolved`, `excluded_grading_errors`.

### 3.2 Questions

Row fields: `key, number, section_id, subsection_id, type, difficulty, topics, status, counted, score, max_score, result, negative, marked_for_review, bookmarked (null until the learning module exists), visits, revisited, viewing_seconds, first_visit_viewing_seconds, revisit_viewing_seconds, time_intensive, time_reference, time_class` (+ `response` when `responses` is released). Never an answer key or solution.

`filter=` is comma separated and AND-combined: `incorrect, partial, unanswered, negative, marked, bookmarked, revisited, time_intensive`.

`time_class` (configurable thresholds in `apps/analytics/config.py`, override with `settings.PAPERLINE_ANALYTICS`):

| class | rule |
|---|---|
| `efficient_correct` | fully correct, viewing < `slow_factor` (1.5) x reference |
| `slow_correct` | fully correct, viewing >= 1.5 x reference |
| `fast_incorrect` | incorrect, viewing < `fast_factor` (0.5) x reference |
| `slow_incorrect` | incorrect, viewing >= 1.5 x reference |
| `incorrect_typical` | incorrect, in between |
| `partial` | partially correct (any time) |
| `unanswered_high_time` | unanswered, viewing >= 1.5 x reference (no reference: >= `intensive_vs_own_median` (2.0) x the attempt's median per-question viewing time) |
| `unanswered` | unanswered otherwise |
| `unclassified_no_reference` | correct/incorrect but no reference available |

Reference = setter `estimated_time_seconds`; else the median viewing time of fully-correct participants when at least `reference_min_correct` (5) exist **and** the `cohort` flag is released; else none. `time_intensive` uses the same reference.

### 3.3 Recommendations

Rules (each lists `question_keys`, `numbers`, `evidence`): `negative_marking` (>= 3 negative answers or >= 10% of the maximum lost), `weak_topic` (marks ratio < 0.5 over >= 2 questions; top 3), `time_sink` (slow incorrect / high-time unanswered), `fast_incorrect` (>= 2), `partial_credit` (>= 2), `unvisited`, `late_half_drop` (strict accuracy falls >= 15 points, >= 3 answers per half), `second_guessing` / `review_pays_off` (needs `responses` + `answers`), `time_data_quality` (telemetry not `full` or >= 25% uncertain). No generated text.

## 4. Admin API: `/api/admin/analytics/` (administrators only)

Population: one counted attempt per student; attempts with grading errors are excluded and counted. Reads current `QuestionResult` rows. Every block reports its sample size.

* `exams/{id}/summary[?pass_mark=]`: `scores` (n, mean, median, sample sd (n-1), lowest, highest, distribution in 10 bins), `pass` (marks >= pass mark), `sections` (mean marks, mean max, marks ratio, strict accuracy).
* `exams/{id}/items`: per item - `delivered`, `not_delivered`, `grading_errors`, `dropped`, `not_counted`, `attempted`, `omitted`, `attempt_rate`, `omission_rate`, `facility`, `mean_score_ratio`, `full_credit_rate`, `partial_credit_rate`, `incorrect_rate`, `negative_score_rate`, `discrimination {value, n, available, reason}`, `viewing_time {n, median_seconds, p90_seconds, source}`, `response_distribution` (MCQ/MSQ/true-false option counts and MSQ combinations; numerical: 10 bins), `flags`; plus `reliability` and `thresholds`.
* `exams/{id}/items.csv`: the same per-item table as CSV (formula-injection safe).

Definitions: **delivered** = a result row exists (items in unchosen sections or undrawn from a pool were not delivered and are in neither numerator nor denominator; best-of-N losers stay in and are reported as `not_counted`; items dropped by a regrade are excluded). **facility** = mean of max(score, 0) / max score over delivered participants (negative marks floored at 0; `mean_score_ratio` keeps the sign). **discrimination** = item-rest Pearson correlation between the item score and the sum of the other counted item scores, needs n >= 10 and non-zero variance, otherwise `available:false` with the reason. **reliability** = Cronbach's alpha (method `kr20` when every item is scored 0 or its maximum) only when every participant received the same items and n >= 10, else `{available:false, reason}`.
**Flags** are worded "Review suggested: ..." (never "defective") and need >= 5 participants: facility < 0.10 (`very_hard`), > 0.95 (`very_easy`), discrimination < 0 (`negative_discrimination`), omission >= 50% (`high_omission`).

## 5. Integration hooks and known limits

* Lazy imports with fallbacks: `visible_flags`, `ranked_attempts` (results), `grading_status`/`AttemptGrading` (monitor), `NotebookEntry.bookmarked` (learning). Questions with `status = error` are excluded and reported; `counted = false` rows are not summed.
* Admin-side time statistics rebuild timelines for the whole population in chunked queries (up to 1000 attempts; above that the per-question time stored at grading is used and `source` says so).
* Heartbeat-based offline detection assumes the console sends heartbeats at 15 s; a console that does not send them is `legacy` coverage.
* Cohort time and accuracy use the same one-counted-attempt-per-student population as ranks.
