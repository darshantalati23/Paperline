# Paperline — Progress Log

Concise record of what exists, what is verified and what is next, so work can
resume without reconstructing context. Architecture and contracts:
`docs/ARCHITECTURE.md`.

## Milestones

| # | Milestone | Status |
|---|-----------|--------|
| 1 | Repository scaffold, settings, models, contracts | done |
| 2 | Grading engine + presets API | in progress |
| 3 | Question bank + exam authoring + publish snapshot | in progress |
| 4 | Attempts, timing, navigation, integrity, results | pending |
| 5 | ZIP import/export, spec, sample, AI prompt | pending |
| 6 | Frontend: design system, auth, student portal | pending |
| 7 | Frontend: CBT console | pending |
| 8 | Frontend: admin studio (builder, presets, imports, monitor, results) | pending |
| 9 | Demo seed, Docker, deployment config, README | pending |
| 10 | Playwright end-to-end + viewport review | pending |

## Local environment notes

* PostgreSQL for development runs in Docker on host port **5444**
  (`docker compose up -d db`); the full stack serves on **8010**. Ports 5433
  and 8000 were already used by another project on the development machine.
* Backend virtualenv: `backend/.venv` (Python 3.13).
