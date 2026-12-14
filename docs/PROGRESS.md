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
| 12 | Playwright end-to-end + viewport review | done |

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

## Verification record (final, 2026-12-10)

| Check | Command | Result |
|---|---|---|
| Backend unit + API tests | `pytest` (isolated DB) | **406 passed** |
| Migrations up to date | `manage.py makemigrations --check` | no changes |
| Deployment checks | `manage.py check --deploy` with production env | only optional HSTS subdomain/preload advisories |
| Frontend type-check | `npx tsc -b --noEmit` | clean |
| Frontend unit tests | `npx vitest run` | **33 passed** (5 files) |
| Production build | `npx vite build` | succeeds |
| End-to-end (Edge, fresh DB, built SPA served by Django) | `npx playwright test` | **26 passed**: workflow (11), security (5), integrity (1), timing (3), viewports (3 sizes × 20+ screens) |
| Independent leak probe | fresh student: catalogue, pre-start, console state | no answer keys, solutions, grading params or solution-image ids; solution image → 404 |
| Docker | `docker compose build app` + `up` | image builds; DEBUG off, gunicorn, WhiteNoise; health, SPA, CSRF login and catalogue verified on :8010 |

## Known limitations

* Browser telemetry (tab switches) is not tamper-proof; it is a deterrent and audit aid only (`docs/INTEGRITY.md`).
* One attempt per student per exam; no re-attempts or accommodations (extra time) yet.
* Concurrency is protected by row locks and revisions, but simultaneous-request races are not load-tested.
* Unused import staging directories for valid-but-never-committed jobs are not swept automatically.
* Asset files written during a failed import transaction could be orphaned (validation runs first, so unlikely).
* Monitor uses polling (5 s); there are no push updates.
* Admin preview ignores sectional time windows (finishing a section simply advances).
* Uploaded images need an S3-compatible private bucket on hosts with ephemeral disks (documented, not exercised).
* Not exercised in a browser: pointer drag-and-drop (keyboard and button reordering are), auto-submit triggered exactly at a sectional window boundary, calculator memory keys.

## Deferred (by design for v1)

Psychometrics (item difficulty/discrimination), behavioural classifications, detailed timeline replay,
advanced regrading, predictions, institutions/batches/eligibility, payments, invitations, proctoring
media, WebSockets, background job queues. Snapshots, question revisions and append-only events are kept
so these can be added later.

---

# V2 (branch `feature/paperline-v2-complete-exam-platform`)

Plan, contracts and gap analysis: `docs/V2-GAP-MATRIX.md`, `docs/V2-CONTRACTS.md`.
Module notes: `docs/v2/*.md`. Nothing has been pushed, merged or deployed.

## Baseline (re-established independently at `197da70`, 2026-12-10)

| Check | Result |
|---|---|
| Backend `pytest` | 406 passed |
| `makemigrations --check` | no changes |
| `tsc -b --noEmit` | clean |
| `vitest` | 33 passed |
| `vite build` | succeeds |
| Playwright | 26 passed |
| `docker compose build app` | succeeds |
| `npm audit --omit=dev` | 4 low |

## Milestones

| Priority | Milestone | Status |
|---|---|---|
| P0 | Email accounts, demo profile, provisioning, security headers/throttles, loopback Docker ports | done |
| P0 | Grading-error state (no silent zeros), retry, release blocking | done |
| P0 | Storage hygiene: staging via storage alias, orphan/expired cleanup | done |
| P0 | Vercel + Render + Neon + R2 profile; HTTPS proxy simulation | done locally (cloud unverified) |
| Config | Policies v2, retakes, optional/choice, pools/variants, accommodations, pause, timers, read-only revisits, templates | done |
| Grading | Significant figures, decimal places, selection limits, threshold/group strategies, preset builder diagnostics | done |
| Analytics | Timeline reconstruction, heartbeats, student analytics views, cohort, item analysis | done |
| Results | Grade history, regrades with preview, granular/scheduled release, appeals | done |
| Content | Verification states, bank bulk ops, duplicates, ZIP 1.1, validator, prompt v2 | done |
| Learning | Notebook, bookmarks, notes, practice, history, print views | done |
| QA | V2 Playwright suite, viewport review | in progress |

## Verification record (V2)

| Check | Result |
|---|---|
| Backend `pytest` (fresh DB) | 918 passed, 2 skipped, 0 failed |
| Leak sweep (23 student endpoints, 3 release states) | no leaks |
| Concurrency tests (simultaneous starts/submits, deadline race, takeover, concurrent regrade, cleanup lock) | pass (in backend suite) |
| Load test (production image, 2 sync workers) | 10/25/50 students: 0 failed journeys, 0 errors (`docs/v2/load/README.md`) |
| Proxy simulation (Caddy HTTPS → app) | 29/29 (`docs/v2/platform.md`) |
| `pip-audit` | no known vulnerabilities |
| `npm audit` | vitest (dev-only) moderate; katex low-risk — triaged in `docs/v2/security-audit.md` |

## 2026-12-13: sign-in page refresh

* Sign-in and register pages: animated ruled lines behind the card (CSS + inline SVG,
  `features/auth/auth.css`, still when the system asks for reduced motion), a larger
  wordmark, and a show/hide button on every password field. No CSP or API change.
* Checked: type-check, 111 unit tests, production build, and the sign-in page in a
  browser at desktop and phone widths (no backend running). Playwright was not run.

## 2026-12-14: printed reports

* The solutions report no longer starts a new page for every question. Questions flow as
  boxed cards that are not cut across pages.
* One print type scale for all reports (`styles/base.css`), a letterhead with candidate and
  print date (`components/PrintHeader.tsx`), compact tables and notebook entries, and charts
  that scale to the paper instead of making Chrome shrink the whole document.
* Checked by rendering A4 PDFs in headless Edge from made-up API data (not a live backend):
  16-question solutions report 15 -> 7 pages, 8-entry notebook 4 -> 3, time report 3 pages
  with full-size text. Type-check, 111 unit tests and the build pass. Playwright was not run.
