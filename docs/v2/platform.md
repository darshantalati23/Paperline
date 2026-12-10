# Platform module (accounts, security, deployment)

Scope: `apps.accounts`, `apps.common`, `paperline/`, container and hosting files,
`frontend/src/features/auth`, `frontend/src/lib`. Binding contract: `docs/V2-CONTRACTS.md` section 1.
Operational detail lives in `docs/DEPLOYMENT.md` and `docs/SECURITY.md`.

## What changed

* **Email authentication.** `User.email` is trimmed and lower-cased on save and
  unique case-insensitively (`accounts_user_email_ci_unique`). Migrations:
  `accounts/0002_normalise_emails` (data: blank -> `<username>@legacy.paperline.invalid`,
  duplicates after normalisation -> `local+<id>@domain`, lowest id keeps the plain
  address; nothing else is touched) and `0003_email_unique_ci` (constraint).
  `User.save()` fills the legacy placeholder for accounts created in code without an
  email, so other modules' `create_user(username=...)` fixtures keep working.
  `POST /api/auth/login {email,password}` (legacy `{username,password}` accepted;
  failed attempts counted per IP+email, `429 too_many_attempts` after 10 in 15 min).
  `POST /api/auth/register {email,password,display_name}` (error code `email_taken`;
  username derived from the email; full password validation). `serialize_user` has `email`.
  `createadmin --email`.
* **Demo profile.** `seed_demo --profile local-demo` / `PAPERLINE_DEMO_PROFILE=local-demo`:
  `admin@/a@/b@/c@paperline.com`, password `1234` via `set_password`. Refused when
  `DEBUG` is off unless `--allow-production` and the profile are both given. Legacy
  `setter/asha/rohan` are migrated in place to `admin@/a@/b@` (ids, attempts, exams kept).
  The released-results demo exam now has attempts by A, B and C (three distinct answer
  patterns). `frontend/e2e/env.ts` and all specs use the new accounts.
* **Provisioning.** `manage.py provision_accounts` (opt-in `PAPERLINE_PROVISION=1`;
  `PAPERLINE_ADMIN_EMAIL/PASSWORD/NAME`; idempotent; `--reset-password` explicit; refuses
  non-admin accounts; never prints the password). Optional entrypoint hook.
* **Security hardening.** `apps/common/middleware.py` (no-store on `/api/`, nosniff,
  referrer, permissions, frame, CSP), `apps/common/throttles.py` (`telemetry`, `uploads`,
  `register` scopes), `apps/common/net.py` (proxy-aware client IP), cache config
  (`PAPERLINE_CACHE=locmem|db`), wildcard host/origin refusal, public-ACL refusal.
  See `docs/SECURITY.md`.
* **Ops endpoints.** `/api/health` (liveness) and new `/api/ready` (database + storage).
* **Docker/local.** Compose binds `127.0.0.1`, seeds with the explicit demo profile;
  the image installs `requirements-s3.txt`; entrypoint supports `DATABASE_MIGRATION_URL`,
  `createcachetable`, provisioning and gunicorn `--max-requests`.
* **Split deployment files.** `render.yaml` (web service only, Neon via secrets),
  `vercel.json` (api rewrite before SPA fallback + headers), `npm run build:vercel`
  (base `/`, output `frontend/dist-vercel`), `VITE_BASE`.
* **Logout hygiene.** `frontend/src/lib/localData.ts`: `clearLocalAttemptData()` removes
  `paperline.*` keys from both storages; called on logout and when the signed-in user
  changes (`syncLocalDataOwner`, remembers the owner in `paperline.auth.user`).

## Proxy simulation results (local, not the real cloud)

`deploy/proxy-sim/`: Caddy (internal CA, `https://localhost:8443`) serves the
`build:vercel` output and proxies `/api/*` to the app container with `Host` rewritten
to the upstream (like a Vercel external rewrite); the app runs with `DEBUG=0`,
`DJANGO_SECURE_COOKIES=1`, `CSRF_TRUSTED_ORIGINS=https://localhost:8443`,
`PAPERLINE_TRUSTED_PROXIES=1`, `PAPERLINE_CACHE=db` and the demo profile. Run on
2026-12-10 with `node deploy/proxy-sim/smoke.mjs`:

```
PASS  SPA index served  [status 200]
PASS  SPA has CSP + nosniff + frame deny
PASS  SPA fallback for client route
PASS  hashed asset served from the edge, not the API  [/assets/index-DDmwwhRZ.js]
PASS  GET /api/auth/csrf sets a Secure SameSite=Lax csrftoken cookie  [csrftoken=<redacted>; expires=Thu, 09 Dec 2027 11:38:56 GMT; Max-Age=31449600; Path=/; SameSite=Lax; Secure]
PASS  wrong password -> 400 invalid_credentials
PASS  login succeeds (email)  [status 200]
PASS  sessionid forwarded as Secure; HttpOnly; SameSite=Lax; host-only  [sessionid=<redacted>; expires=Thu, 10 Dec 2026 23:38:57 GMT; HttpOnly; Max-Age=43200; Path=/; SameSite=Lax; Secure]
PASS  CSRF token rotated by login
PASS  GET /api/auth/me authenticated
PASS  private JSON: Cache-Control no-store, private  [no-store, private]
PASS  private JSON: Vary includes Cookie  [Cookie]
PASS  authenticated admin JSON list  [4 exams]
PASS  multipart image upload as admin -> 201  [status 201 ]
PASS  authenticated asset download returns the image bytes  [70 bytes]
PASS  asset response is private/no-store  [no-store, private]
PASS  asset is not available without a session  [status 401]
PASS  CSV download  [4 lines (header + rows)]
PASS  CSV: attachment + no-store
PASS  logout
PASS  after logout /me is anonymous
PASS  after logout admin API is 401
PASS  student login  [status 200]
PASS  student -> admin API is 403
PASS  login without CSRF token is refused  [status 403]
PASS  cross-site Origin is refused  [status 403]
PASS  repeated failed logins -> 429 too_many_attempts  [429 on attempt 11]
PASS  /api/health
PASS  /api/ready (database + storage)  [{"database":"ok","storage":"ok"}]

29/29 checks passed against https://localhost:8443
```

Not covered by the simulation (must be verified in the real cloud, see
`docs/DEPLOYMENT.md` section 5): Vercel's actual rewrite behaviour (header
forwarding, request-body limits for large ZIP imports, `Set-Cookie` pass-through),
Render's proxy and cold starts, Neon's pooler and suspend/resume, Cloudflare R2
signing and latency, real TLS certificates and HSTS.

## Known limitations

* Emails are not verified and there is no password reset (no mail delivery).
* Login/DRF throttle counters are per process unless `PAPERLINE_CACHE=db`.
* CSP allows inline styles (React/KaTeX).
* Question images are `no-store`: the browser re-requests them.
* Results CSV still prints `username` (equal to the email for new and demo accounts);
  the results module may add an explicit email column.

## Re-run on the final V2 code (2026-12-10)

`node deploy/proxy-sim/smoke.mjs` against the simulated Vercel → Render topology after all V2 modules landed: **29/29 checks passed** (same checks as above). Real Vercel/Render/Neon/R2 behaviour remains unverified.
