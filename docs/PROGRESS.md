# Paperline — Progress Log

Concise record of what exists, what is verified and what is next, so work can
resume without reconstructing context. Architecture and contracts:
`docs/ARCHITECTURE.md`. API references: `docs/api/`.

## Milestones

| # | Milestone | Status |
|---|-----------|--------|
| 1 | Repository scaffold, settings, models, contracts | done |
| 2 | Grading engine + presets API | done |
| 3 | Question bank + exam authoring + publish snapshot | done |
| 4 | Attempts, timing, navigation, integrity, results | done |
| 5 | ZIP import/export, spec, sample, AI prompt | done |
| 6 | Frontend: design system, auth, app shell | done |
| 7 | Frontend: CBT console + admin preview | done |
| 8 | Frontend: admin authoring studio | done |
| 9 | Frontend: admin operations (presets, imports, monitor, results) | done |
| 10 | Frontend: student portal (catalogue, intro, receipt, results, review) | done |
| 11 | Demo seed, Docker, deployment config, README | done |
| 12 | Playwright end-to-end + viewport review | in progress |

## Module ownership map

| Area | Backend | Frontend |
|---|---|---|
| Accounts | `apps/accounts` | `features/auth` |
| Grading | `apps/grading` | `features/admin/ops/presets`, `features/admin/authoring/grading` |
| Authoring | `apps/questions`, `apps/exams` | `features/admin/authoring` |
| Imports | `apps/imports` | `features/admin/ops` (imports) |
| Live exams | `apps/attempts`, `apps/integrity` | `features/console`, `features/admin/ops` (monitor) |
| Results | `apps/results` | `features/student`, `features/admin/ops` (results) |

## Decisions worth remembering

* Published exams are frozen into `ExamVersion.snapshot`; attempts never read draft tables. Re-publishing is refused once any attempt exists — duplicate the exam instead.
* Grading uses exact `Fraction`s; JSON carries numbers as strings; display rounds to 2 dp half-up.
* One attempt per student per exam (v1). Sessions: one active editing token per attempt, explicit takeover.
* Solutions can be released only when nobody can still attempt; scores can be released at any time.
* Time decisions go through `apps.common.clock.now()` (tests and the demo seed move time).
* Development ports: PostgreSQL 5444, Django 8011, Vite 5173, e2e Django 8012, Docker app 8010 (5433/8000 were taken by another local project).

## Verification record

| Date | Check | Result |
|---|---|---|
| 2026-12-10 | `pytest` (all backend apps, isolated DB) | 406 passed |
| 2026-12-10 | Independent leak probe (fresh student: catalogue, pre-start, console state) | no answer keys, solutions, grading params or solution-image ids; solution image → 404 |
| 2026-12-10 | Console unit tests (`vitest`) | 33 passed |
| 2026-12-10 | `docker compose build app` + `up` (DEBUG off, gunicorn, WhiteNoise) | image builds; `/api/health` ok; SPA + hashed bundle 200; CSRF login and student catalogue work on :8010 |
