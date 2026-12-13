# Paperline

Exam-portal for DevEdge.

An online examination portal prototype: administrators author papers with
their own structures, question types, grading rules, schedules and
navigation policies; students take them in a fixed CBT console modelled on
JEE / GATE / CAT computer-based tests, then review released results.

> **Prototype.** Paperline is not an audited production examination system.
> Browser telemetry (tab switches) is not tamper-proof and cannot guarantee
> cheating prevention — see [`docs/INTEGRITY.md`](docs/INTEGRITY.md).

## What is in the box

* **Authoring studio** — exam templates (JEE-style, GATE-style, CAT-style, custom), a three-pane paper builder (section/subsection/question tree · question & solution editor · grading & metadata), accessible drag-and-drop reordering, autosave with conflict detection, question bank, paper summary with validation, preview in the real student console, publication into immutable versions.
* **Eight response types** — MCQ, MSQ, true/false, numerical (exact, ranges, tolerances, partial-credit ranges), short text, matching, ordering, multiple numerical fields; shared passages; images; Markdown + LaTeX.
* **Grading engine** — ten strategies and 22 built-in presets (+4/−1, GATE fractional negatives, JEE Advanced partial MSQ, proportional, weighted, combinations, correct-minus-incorrect …), a visual preset editor with a declarative MSQ rule builder (no code execution), truth tables, exact rational arithmetic.
* **ZIP interchange** — versioned format with JSON Schemas, safe staged import with question-level errors, merge workspace, export, sample ZIP, AI prompt generator.
* **Live examinations** — global / window / individual timing, untimed practice, sectional timing, free / sequential / forward-only navigation, answer locking, shuffling, server-authoritative countdown, autosave with offline queue, session takeover, tab-switch limits, live monitor, force submit, close.
* **Results** — deterministic server-side grading, separate release of scores and solutions, analytics (sections, topics, time), rank and cohort comparison, question-wise review, CSV export.

## Quick start (Docker)

Requires Docker Desktop.

```powershell
docker compose up --build
```

Open http://localhost:8010. The local stack seeds demonstration data (see
below). PostgreSQL is exposed on host port 5444. Both ports bind to `127.0.0.1` only.

## Local development

Requires Python 3.12+, Node 22+, Docker (for PostgreSQL).

```powershell
docker compose up -d db
```

```powershell
cd backend; python -m venv .venv; .\.venv\Scripts\pip install -r requirements-dev.txt
```

```powershell
cd backend; .\.venv\Scripts\python manage.py migrate; .\.venv\Scripts\python manage.py seed_demo
```

```powershell
cd backend; .\.venv\Scripts\python manage.py runserver 127.0.0.1:8011
```

```powershell
cd frontend; npm install; npm run dev
```

Open http://127.0.0.1:5173 (Vite proxies `/api` to Django on port 8011).

## Demonstration access (local only)

`python manage.py seed_demo --profile local-demo` (or `PAPERLINE_DEMO_PROFILE=local-demo`)
creates these accounts, signed in with **Email**. **Never run it on a public deployment** �
it refuses when `DEBUG` is off unless `--allow-production` *and* the profile are both given
(only the local Docker compose stack does that).

| Role | Email | Password |
|---|---|---|
| Administrator | `admin@paperline.com` | `abc@1234` |
| Student A | `a@paperline.com` | `abc@1234` |
| Student B | `b@paperline.com` | `abc@1234` |
| Student C | `c@paperline.com` | `abc@1234` |

`abc@1234` is set directly for these local accounts only; public registration and the
password validators are unchanged (registering still applies the normal validators). Accounts from
earlier versions (`setter`, `asha`, `rohan`) are migrated in place to `admin@`, `a@` and
`b@`, keeping their attempts.

Demo papers (titles end with "(demo)") are original content written for Paperline:
a mixed-type practice paper (every response type, a shared passage, figures, partial
credit), a CAT-style paper with timed sequential sections, a synchronised-start paper
scheduled for the next day, and a closed paper that Students A, B and C have already taken
(three different answer patterns) with scores and solutions released.

Create a real administrator instead with:

```powershell
cd backend; .\.venv\Scripts\python manage.py createadmin --email you@example.org --display-name "Your Name"
```

## Deployment

Paperline runs as one container (Django serves the API and the built app) or split:
**Vercel** (static frontend, `/api/*` rewritten to Render) + **Render** (Django, free tier)
+ **Neon** (PostgreSQL) + **Cloudflare R2** (private images). Exact steps, the first-admin
provisioning command (`manage.py provision_accounts`) and the security model are in
[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md), [`docs/SECURITY.md`](docs/SECURITY.md) and
[`docs/v2/platform.md`](docs/v2/platform.md). A local HTTPS simulation of the Vercel to
Render topology lives in [`deploy/proxy-sim/`](deploy/proxy-sim/).

## Tests and checks

Last full verification (2026-12-10): backend **406 passed**, frontend type-check clean,
**33** unit tests passed, production build OK, **26** Playwright end-to-end tests passed
(complete admin → student → release → review workflow, security, tab-switch integrity,
global/individual/sectional timing, and a three-viewport sweep). Details and known
limitations: [`docs/PROGRESS.md`](docs/PROGRESS.md).

```powershell
cd backend; .\.venv\Scripts\python -m pytest
```

```powershell
cd frontend; npm run typecheck; npm test; npm run build
```

```powershell
cd frontend; npm run e2e
```

End-to-end tests need the compose `db` service running; they recreate a separate
`paperline_e2e` database, build the frontend and serve it from Django on port 8012.
On Windows they use the installed Microsoft Edge (set `PW_CHANNEL=` to use Playwright's
bundled Chromium after `npx playwright install chromium`).

## Documentation

| Document | Contents |
|---|---|
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | Modules, data model, contracts (question types, snapshot, attempt API) |
| [`docs/PROGRESS.md`](docs/PROGRESS.md) | Progress log, verification record, known limitations |
| [`docs/GRADING.md`](docs/GRADING.md) | Strategies, presets, rule schema, rounding policy |
| [`docs/ZIP-FORMAT.md`](docs/ZIP-FORMAT.md) | ZIP interchange specification (schemas in `docs/schemas/`) |
| [`docs/INTEGRITY.md`](docs/INTEGRITY.md) | Telemetry, tab-switch accounting and its limits |
| [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) | Docker, Render outline, production checklist |
| [`docs/api/`](docs/api/) | Endpoint references |
