# Integrity telemetry

Paperline is a functional prototype. This document says exactly what its
integrity features do, what they record, and what they **cannot** do.

## What this is not

* Browser telemetry is **not tamper-proof**. A student controls the browser:
  they can block, delay, replay or fabricate any request the page sends, run a
  second device, use a virtual machine, or disable JavaScript for a moment.
* Paperline therefore **cannot guarantee that cheating is prevented or
  detected**. Tab-switch counts are a deterrent and an audit aid. They are
  never proof of misconduct and should not be the sole basis of a decision
  about a student.
* There is **no camera, no microphone, no screen capture and no keystroke
  logging**. Nothing the student types is recorded as telemetry; answers are
  stored only as the answers themselves.

## What the server enforces (and does not trust the browser for)

These are decided on the server on every request, regardless of what the
client says:

* deadlines, section windows and navigation rules (late writes are rejected,
  the attempt is finalised on the spot);
* one attempt per student, one active editing session per attempt
  (`X-Attempt-Session`; another browser must explicitly take over);
* answer keys, solutions and grading parameters never leave the server before
  release (`student_view` is the only path to the student);
* the clock: the server time is authoritative, the browser clock is only used
  to animate a countdown.

## Telemetry that is recorded

All events are append-only rows (`integrity.AttemptEvent`) stamped with the
**server** clock. A client timestamp, when supplied, is stored for diagnostics
only and never used for a decision.

| Source | Kinds |
|---|---|
| server, from the student's actions | `attempt_started`, `attempt_resumed`, `session_takeover`, `question_enter`, `question_exit`, `response_changed`, `response_cleared`, `review_changed`, `answer_locked`, `section_enter`, `section_finished`, `submitted`, `expired`, `force_submitted`, `integrity_limit` |
| browser, via `POST attempts/{id}/events` (allow-list) | `client_offline`, `client_online`, `instructions_opened`, `calculator_opened`, and (V2) `instructions_closed`, `calculator_closed`, `focus_lost`, `focus_gained`, `fullscreen_exit`, `fullscreen_enter`, `announcement_seen` |
| browser, via `POST attempts/{id}/visibility` | `visibility_hidden` (one per hidden period) |
| browser, via `POST attempts/{id}/heartbeat` (V2) | `heartbeat` (at most one per 15 s per attempt) |
| server, V2 administrative actions | `attempt_paused`, `attempt_unpaused`, `deadline_adjusted`, `sections_selected`, `question_timer_expired` (never accepted from a browser) |

A browser cannot report any other kind: `submitted`, `question_enter` and the
like are rejected with `400`, so they cannot be forged through the telemetry
endpoint. Batches are limited to 50 events and each payload to 1000 characters;
events are de-duplicated by the client-generated event id, so a retried batch
does not create duplicates.

`question_enter` / `question_exit` drive the per-question *time spent*
analytics. An interval that is still open when the attempt ends is closed at
the submission time and never extends past the end of its sectional window.

## Tab switches ("hidden periods")

The console reports a violation only when the page **becomes visible again**,
as one record: `{period_id, hidden_at, visible_at, duration_ms}`. Consequences
that are deliberate:

* A page **refresh**, a browser crash, a closed laptop lid or a **network
  interruption** produce no report, so they are never counted. The server does
  not infer violations from missing heartbeats or from silence.
* Each `period_id` counts once. A retried report is recognised
  (`duplicate: true`, `action: "none"`) and does not increment the counter.
* Only the active session can report (`session_superseded` otherwise).
* The client debounces flicker: hidden periods separated by less than
  `integrity.debounce_ms` of visible time are merged into one report.

### Policy

`policies.integrity` = `{tab_switch_limit, on_exceed, debounce_ms}`.

* Every reported period increments `violation_count`. The response is
  `{violation_count, limit, remaining, exceeded, action}`.
* While `violation_count <= tab_switch_limit` the action is `warn` (the UI
  shows the remaining allowance).
* Once `violation_count > tab_switch_limit`:
  * `on_exceed = "log"`: the attempt continues; an `integrity_limit` event is
    logged once and the monitor shows the count.
  * `on_exceed = "auto_submit"`: the attempt is submitted (`reason =
    integrity`) in the same transaction, graded like any other submission, and
    the response action is `auto_submitted`. A limit of `0` therefore submits
    on the first switch.

Submitting early is irreversible for the student, so choose `log` unless the
examination genuinely warrants the harsher policy, and tell students the rule
beforehand (the pre-start page shows it).

## Heartbeats (V2)

`POST /api/student/attempts/{id}/heartbeat {visible, focused, question_key?, client_ts?}`:

* requires the active session token (`409 session_superseded` otherwise), so a
  superseded window cannot vouch for presence;
* accepted at most once per 15 s per attempt; faster requests get `429`
  (`heartbeat_rate_limited`, `details.retry_after_seconds`);
* stored as a bounded `heartbeat` event (at most 5000 rows per attempt; beyond
  that the response says `stored: false`);
* never decides anything about the attempt: it does not count violations,
  extend a deadline or change grading. It feeds the monitor's connection state
  and the time reconstruction (`docs/v2/analytics.md`).

All three telemetry endpoints (`events`, `visibility`, `heartbeat`) share the
DRF throttle scope `telemetry` (per user; `PAPERLINE_RATE_TELEMETRY`, default
`120/min`, and a built-in `240/min` fallback when the scope is missing).

Silence is **not** a violation. The server uses heartbeat gaps (more than 45 s
without any event) only to label time as *offline/uncertain* in analytics and
to show a connection state to administrators.

## Announcements (V2)

`POST /api/admin/exams/{id}/announcements {message}` stores an append-only
`integrity.Announcement` (audited as `exam.announcement`). Students receive the
messages created at or after the start of their attempt through
`GET /api/student/attempts/{id}/announcements` and, in a light form, in every
heartbeat response (`announcements: [{id, message, created_at}]`, unseen only).
The console acknowledges one with the client-safe event
`{"id": "...", "kind": "announcement_seen", "payload": {"announcement_id": <id>}}`.

## Administration

* `GET /api/admin/exams/{id}/monitor` - polled table: student, status, start,
  deadline, answered/total, marked count, current section, last activity,
  violation count, submit reason. Reading it also finalises overdue attempts.
  V2 adds, per row: `connection` (`online | idle | offline | unknown` from the
  latest heartbeat: older than 45 s = `offline`; fresh but hidden/unfocused or no
  activity for 5 min = `idle`; none yet or not in progress = `unknown`),
  `last_heartbeat_at`, `paused`, `grading` (`pending | graded | error`, from the
  results module) and the filter `?status=` (comma separated, any of
  `in_progress, submitted, online, idle, offline, unknown, violations, paused,
  grading_issue`; a row matches when it satisfies any token). `counts_unfiltered`
  always describes the whole exam.
* `GET /api/admin/exams/{id}/incidents[?kind=violation|focus|fullscreen|offline|limit&attempt_id=]` -
  per attempt, timestamped tab switches, lost focus, fullscreen exits, offline
  periods (client-reported, or silence longer than 45 s) and integrity-limit
  events. These are observations, not findings.
* `POST /api/admin/attempts/{id}/force-submit` - audited (`attempt.force_submit`).
* `POST /api/admin/exams/{id}/close` - closes the examination, submits every
  open attempt (`exam_closed`, or `expired` for those already overdue) and
  rejects further starts and writes; audited (`exam.close`).
* `GET /api/admin/attempts/{id}/events` - the full event timeline of one attempt.

## Privacy

Events carry question and section ids, timestamps and small structured values
(for example hidden-period duration). They contain no answer text, no page
content and no device fingerprint. Students are told what is recorded on the
pre-start page.
