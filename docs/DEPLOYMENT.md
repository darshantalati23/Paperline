# Deploying Paperline

Paperline runs in three shapes. All use the same image / code.

| Mode | Browser talks to | Use |
|---|---|---|
| **Local Docker** | `http://localhost:8010` (Django serves API + app) | development, demos |
| **Same-origin Render-only** | the Render URL (Django serves API + app) | simplest hosted setup |
| **Split: Vercel + Render + Neon** | the Vercel URL; `/api/*` is rewritten to Render | recommended free-tier layout |

> Paperline is a prototype, not an audited examination platform. Read
> `docs/SECURITY.md` and `docs/INTEGRITY.md` before real use. Nothing in this
> repository deploys automatically, and this document was written without
> access to the real services: **verify every step in the cloud** (see the
> smoke tests at the end).

## 1. Local, fully containerised

```powershell
docker compose up --build
```

* App: http://localhost:8010. Migrations run on start; `SEED_DEMO=1` plus
  `PAPERLINE_DEMO_PROFILE=local-demo` create `admin@paperline.com`,
  `a@`, `b@`, `c@paperline.com`, all with password `abc@1234` (local only).
* PostgreSQL: `127.0.0.1:5444` (user `paperline`, local-only password). Both
  ports bind to loopback only.

## 2. Split deployment: Neon + Cloudflare R2 + Render + Vercel

```
Browser --https--> Vercel (static SPA, /api/* external rewrite)
                      \--https--> Render (Django + gunicorn) --> Neon (PostgreSQL)
                                                           \--> Cloudflare R2 (private bucket)
```

### 2.1 Neon (database)

1. Create a project and database. Copy two connection strings:
   * **Pooled** (host contains `-pooler`): used by the running app. Append
     `?sslmode=require` if absent. -> `DATABASE_URL`.
   * **Direct** (no `-pooler`): used only for migrations. -> `DATABASE_MIGRATION_URL`.
2. The settings detect `-pooler` hosts and turn off server-side cursors and
   prepared statements (PgBouncer transaction mode). `DB_CONN_MAX_AGE=60`
   keeps connections warm; set `0` if Neon's pooler complains about idle
   connections. Free projects suspend when idle: the first request after a
   pause waits for the database to wake (a few seconds).

### 2.2 Cloudflare R2 (private image storage)

1. Create a bucket (private; do **not** enable the public `r2.dev` URL or a
   custom public domain).
2. Create an API token with *Object Read & Write* limited to that bucket; note
   the Access Key ID, Secret Access Key and the account endpoint
   `https://<account-id>.r2.cloudflarestorage.com`.
3. Settings used by Render: `PAPERLINE_S3_BUCKET`, `PAPERLINE_S3_ENDPOINT`,
   `PAPERLINE_S3_ACCESS_KEY_ID`, `PAPERLINE_S3_SECRET_ACCESS_KEY`,
   `PAPERLINE_S3_REGION=auto`, `AWS_S3_ADDRESSING_STYLE=path`. No ACLs are sent
   and signatures are SigV4. Settings refuse a public ACL setting.
4. Images are served only by `/api/assets/<id>` after a permission check; the
   bucket never needs to be reachable by browsers. Import staging also lives in
   the bucket (prefix `import-staging/`), so it survives restarts.

### 2.3 Render (Django)

1. New **Blueprint** from this repository (`render.yaml`) or create a Docker web
   service manually with the same variables. Free plan; no Render database.
2. Environment (see `.env.example` for every name):
   * `DJANGO_SECRET_KEY` (generated), `DJANGO_DEBUG=0`
   * `DJANGO_ALLOWED_HOSTS=<service>.onrender.com` (exact, no scheme)
   * `DJANGO_CSRF_TRUSTED_ORIGINS=https://<project>.vercel.app` (the Vercel origin
     the browser sees; add a custom domain here too). For Render-only mode use the
     Render URL instead.
   * `DJANGO_SECURE_COOKIES=1`, `PAPERLINE_TRUSTED_PROXIES=2` (Vercel + Render;
     use `1` for Render-only).
   * `DATABASE_URL` (Neon pooled), `DATABASE_MIGRATION_URL` (Neon direct),
     `DB_CONN_MAX_AGE`.
   * `WEB_CONCURRENCY=2`, `GUNICORN_MAX_REQUESTS=500` (workers are recycled
     regularly: keeps the 512 MB free instance from creeping upward).
   * `PAPERLINE_CACHE=db` so both workers share login/API throttle counters.
   * the R2 variables above; `SEED_DEMO=0`.
3. Health checks: Render polls `/api/health` (liveness, no database, so it never
   wakes Neon). `/api/ready` additionally checks the database and storage and
   answers `503` with per-check status (no internals) when something is wrong.
4. On each start the entrypoint runs `migrate` using `DATABASE_MIGRATION_URL`
   (when set) and `createcachetable` (when `PAPERLINE_CACHE=db`), then gunicorn.
5. Optional: schedule `python manage.py expire_attempts` (Render cron job, every
   minute) as a safety net; deadlines are enforced on every request anyway.

### 2.4 Provision the first administrator

Do this **from a trusted local terminal** against the hosted database, not by
leaving credentials in the Render dashboard:

```powershell
cd backend
$env:PAPERLINE_PROVISION = "1"
$env:PAPERLINE_ADMIN_EMAIL = "you@example.org"
$env:PAPERLINE_ADMIN_PASSWORD = "<a long unique passphrase>"
$env:PAPERLINE_ADMIN_NAME = "Your Name"            # optional
$env:DATABASE_URL = "<Neon DIRECT url>"
.\.venv\Scripts\python manage.py provision_accounts
Remove-Item Env:PAPERLINE_ADMIN_PASSWORD, Env:DATABASE_URL
```

```sh
# POSIX shell equivalent
PAPERLINE_PROVISION=1 PAPERLINE_ADMIN_EMAIL=you@example.org PAPERLINE_ADMIN_PASSWORD='...' \
DATABASE_URL='postgres://...direct...' python manage.py provision_accounts
```

Behaviour: validates the password with the project's validators; creates the
administrator if absent; does nothing if that email is already an administrator
(it never resets the password unless you pass `--reset-password`); refuses if
the email belongs to a non-administrator (no automatic promotion); never prints
or logs the password. Run migrations first (a deploy does that). The
entrypoint can run the same command when `PAPERLINE_PROVISION=1` is set on the
service, which is a no-op after the first start; prefer the local terminal so
the password is not stored in the dashboard.

### 2.5 Vercel (frontend + rewrite)

1. Import the repository as a project with root directory `.` (the repo root);
   `vercel.json` sets the install/build commands and output directory
   (`frontend/dist-vercel`, built with `npm run build:vercel`, asset base `/`).
2. Edit `vercel.json`: replace `https://paperline-api.onrender.com` with your
   Render URL. **The `/api/(.*)` rewrite must stay before the SPA fallback**
   `/(.*) -> /index.html`.
3. `vercel.json` also sets the security headers and the same
   Content-Security-Policy as Django (`docs/SECURITY.md`).
4. No environment variables are needed on Vercel; the bundle contains no secrets
   and calls relative `/api/...` URLs, so cookies are host-only cookies of the
   Vercel site (`SameSite=Lax`, no CORS).

### 2.6 Cold starts and limits (read this)

* Render free instances sleep after ~15 minutes without traffic; the first
  request can take about a minute. **Do not run a real examination on a sleeping
  instance**: open the site (or `/api/ready`) a few minutes before the start
  time and consider an external uptime ping during exam windows.
  `/api/health` is deliberately dependency-free so pings do not wake Neon.
* Neon free compute also suspends when idle (see 2.1).
* Instance memory is small: two workers, request recycling, 5 MB request body
  cap. Large ZIP imports (up to 25 MB) pass through the Vercel rewrite; Vercel
  may enforce its own request-body limit lower than that. Not verified here:
  test a large import through the Vercel URL, and if it fails import against
  the Render URL directly (it works in same-origin Render-only mode).
* Counters for throttling are shared only with `PAPERLINE_CACHE=db`.
* One free instance is a single point of failure; there is no horizontal
  scaling or background worker.

## 3. Same-origin Render-only mode

Build and serve everything from Django (the default `Dockerfile`; Vite base
`/static/`). Set `DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS` to the
Render host/URL and `PAPERLINE_TRUSTED_PROXIES=1`. Everything else above applies
(Neon, R2, provisioning). No Vercel project is required.

## 4. Production checklist

* `DJANGO_DEBUG=0`, long random `DJANGO_SECRET_KEY`, exact hosts and origins.
* HTTPS only: `DJANGO_SECURE_COOKIES=1`; once verified end to end set
  `DJANGO_HSTS_SECONDS` (for example `31536000`) and `DJANGO_SSL_REDIRECT=1`.
* **Never** seed demonstration accounts (`SEED_DEMO=0`).
* Secrets only in environment variables; never in the repository or logs.
* Back up PostgreSQL (Neon point-in-time restore on paid plans, or `pg_dump`).
  Published `ExamVersion` snapshots and attempt events are the audit trail.
* Keep the R2 bucket private.

## 5. Smoke tests

Local rehearsal of the Vercel -> Render topology (HTTPS, Caddy as the edge) is in
`deploy/proxy-sim/` (results in `docs/v2/platform.md`). Against the real cloud:

```sh
SMOKE_BASE_URL=https://<project>.vercel.app SMOKE_EMAIL=<admin email> SMOKE_PASSWORD=<password> \
SMOKE_STUDENT_EMAIL=<student email> SMOKE_STUDENT_PASSWORD=<password> \
node deploy/proxy-sim/smoke.mjs
```

It checks: SPA and fallback routes, `Secure; HttpOnly; SameSite=Lax` cookies
through the rewrite, CSRF rotation at login, an authenticated JSON call, an
image upload (this creates one small private asset), authenticated asset and CSV
downloads, logout, `Cache-Control: no-store, private` and the probes. Use a
dedicated test administrator and rotate or remove it afterwards. Also check
manually: a Render cold start, an R2 image in a question, a large import, and the
login throttle (`429` after repeated failures).
