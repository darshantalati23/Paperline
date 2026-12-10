# Paperline V2 — Feature-Gap Matrix

Assessed on 2026-12-10 against the V2 brief by reading the code (not only the
documentation) at commit `197da70`. Status legend: **present** (implemented and
tested), **partial** (exists but incomplete or untested), **missing**.
"Owner" is the module that implements the gap in V2. The matrix is updated as
milestones land (see `docs/PROGRESS.md`).

**Status at the end of V2 implementation:** every row below has been
implemented on the V2 branch; see `docs/PROGRESS.md` (V2 section) for what is
verified, and "Known limitations" in the final report for partial items
(cloud deployment not verified; KaTeX/vitest upgrades deferred).

## P0 — correctness, accounts, security, deployment

| Area | V1 state (evidence) | Gap | Owner |
|---|---|---|---|
| Email login | missing — `accounts.User` logs in by `username` | email identifier, case-insensitive unique, migration of existing users, legacy username login | accounts |
| Demo accounts | `setter/asha/rohan`, password ≥ 8 chars (`common/management/commands/seed_demo.py`) | `admin@paperline.com`, `a@`, `b@`, `c@` / `1234` only via explicit local demo profile; migrate legacy demo users | accounts/common |
| Production provisioning | `createadmin` (interactive/env password) | idempotent, opt-in env bootstrap; never resets passwords or promotes unrelated users | accounts |
| Docker port binding | `5444:5432`, `8010:8000` bind all interfaces | bind `127.0.0.1` by default | deploy |
| Grading error path | **defect** — `results/services.py:101` scores a failing question 0 with `details.grading_error` | explicit error/pending state, admin notification, retry, release blocked | results |
| Sensitive cache headers | missing | `Cache-Control: no-store, private` on API | common |
| Login throttling / rate limits | missing | login throttle, event/visibility/heartbeat rate limits, request size limits | common/integrity |
| Orphaned assets / stale staging | missing (no cleanup commands) | expiry + concurrency-aware cleanup, audited | questions/imports |
| Staging durability | local disk `IMPORT_STAGING_ROOT` | storage alias usable with private S3/R2 | imports |
| Split deployment (Vercel + Render + Neon) | missing; Vite `base` fixed to `/static/` | configurable base, `vercel.json` rewrites, Neon-based `render.yaml`, S3 deps in image, readiness, HTTPS proxy simulation | deploy |
| Offline answer cache privacy | partial — `localStorage` keyed by attempt only, not cleared on logout/submit | scope by user+attempt, clear on logout/submit/account change | console |

## Examination configurability

| Area | V1 state | Gap | Owner |
|---|---|---|---|
| Attempts per student | one (`uniq_attempt_per_student`) | limited/unlimited retakes, numbering, one active attempt, ranking policy first/latest/highest | exams/attempts/results |
| Optional questions | missing | attempt any N of M (hard limit) and best-of-N evaluation | exams/attempts/results |
| Optional sections | missing | choose-K sections, locked selection | exams/attempts/results |
| Random pools / variants | missing | per-node draw N, variant groups, pinned, seeded, fair max marks | exams/attempts |
| Hierarchical policies | partial — exam-level policies + node `settings.shuffle` | validated section/subsection overrides (navigation, shuffle, timers, read-only revisit) | exams/attempts |
| Per-question timers | missing | optional per-question time limit | attempts/console |
| Read-only revisits | missing | revisit without editing | attempts/console |
| Early section finish / unused time | partial — early finish always allowed (sectional), time forfeited | admin-configurable; carry-forward where compatible | exams/attempts |
| Warning milestones | partial — halfway + final minutes | configurable milestone list | exams/console |
| Extra time / pause / deadline adjust | missing | accommodations, exceptional pause/resume, adjustments; documented hard-close interaction | attempts/integrity |
| User-defined exam templates | missing (code-defined templates only) | save/reuse exam structures | exams |
| Response history | partial — `response_changed` events carry no payload | record payload/revision per change | attempts |

## Authoring, grading engine, imports

| Area | V1 state | Gap | Owner |
|---|---|---|---|
| Numeric rules | exact, range (incl./excl.), tolerance abs/rel, partial ranges | significant figures, decimal-place rules | grading |
| MSQ patterns | exact + accepted sets, subset, proportional, weighted, correct−incorrect, combinations, rules | cardinality constraints (min/max selections), thresholds, group-based credit | grading |
| Preset builder | visual forms, rule builder, truth table | templates/examples, plain-language explanations, overlap/unreachable/default checks surfaced, public vs private config distinction | grading UI |
| Builder bulk ops | missing | multi-select, bulk move/duplicate/preset/tags/difficulty/time | authoring |
| Question verification states | missing | unverified/verified/needs review; imported/AI-generated flagged | questions/imports |
| Duplicate warnings | partial — external_id uniqueness only | content-similarity duplicate warnings | questions |
| Pre-publication summary | present (issues, totals) | min marks, question ids, unverified solutions, duplicates, missing assets, shuffle/schedule contradictions | exams |
| ZIP format | v1.0 complete with round trip | v1.1 (policies, pools, verification, new grading fields) + 1.0→1.1 migration, selective import, standalone validator, prompt for sections/solving | imports |
| Pointer drag-and-drop | partial — keyboard/buttons verified only | browser-verified pointer DnD incl. passage groups | authoring/QA |

## Analytics, regrading, release

| Area | V1 state | Gap | Owner |
|---|---|---|---|
| Time reconstruction | partial — enter/exit pairs; hidden/offline time attributed to questions | deterministic timeline with hidden, offline, unattributed time; heartbeats | analytics/integrity |
| Student result views | partial — single page with totals, sections, topics, charts | Overview, Time & Strategy, Sections & Topics, Compare, Solutions; filters; classifications; recommendations | analytics/student UI |
| Cohort | partial — mean/median/rank/percentile, small-cohort flag | top-10%, per-section cohort, eligibility-aware completeness, retake ranking policy | analytics |
| Item analytics (admin) | missing | facility, discrimination (item-rest), distractors, time percentiles, flags, CSV | analytics |
| Regrading | missing | immutable grade runs/revisions, key corrections, drop/marks-to-all, preview, atomic apply | results |
| Release controls | partial — scores and solutions timestamps | granular flags, after-close and scheduled release, retake-aware withholding | results |
| Appeals | missing | student issue reports, admin review workflow | results |

## Learning and reporting

| Area | V1 state | Gap | Owner |
|---|---|---|---|
| Mistake notebook, bookmarks, notes, practice | missing | new learning module | learning |
| Historical comparison | missing | across attempts/exams with distinct maxima | analytics |
| Print-friendly reports / admin exports | partial — receipt print, results CSV | result/solution print views, item CSV | student UI / analytics |

## QA and operations

| Area | V1 state | Gap |
|---|---|---|
| Concurrency tests | missing | simultaneous starts/submits, deadline races, takeover with concurrent clients |
| Load test | missing | 10/25/50 participants, measured latency/errors |
| Dependency audit | not run | `npm audit`, `pip-audit` with triage |
| Playwright | 26 tests | extend to V2 flows, pointer DnD, calculator memory, connection recovery |
