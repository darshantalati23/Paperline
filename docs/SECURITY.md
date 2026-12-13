# Paperline security notes (platform layer)

Paperline is a prototype, not an audited examination platform. This document
describes what the platform layer enforces and what it deliberately does not.
Integrity (cheating-deterrence) features are described in `docs/INTEGRITY.md`.

## Authentication and sessions

* **Login identifier: email.** Stored trimmed and lower-cased; unique
  case-insensitively at the database (`UniqueConstraint(Lower("email"))`).
  `username` is an internal identifier, auto-derived (the email itself) for new
  users; legacy usernames can still sign in (`{username, password}`).
* Existing accounts without an email were given
  `<username>@legacy.paperline.invalid` (never deliverable); duplicates after
  normalisation got a `+<id>` suffix (migration `accounts/0002`).
* Registration is for students only (the role is never read from the request)
  and applies the full Django password validators. The published local demo
  password `abc@1234` is set with `set_password` by `seed_demo` only; registration
  rejects it.
* **Login throttle**: after 10 failed sign-ins in 15 minutes for the same
  (client IP, email), further attempts answer `429 too_many_attempts` *before*
  the password is checked. A wider per-IP limit (5x) also applies. A
  successful login clears the pair. Settings: `PAPERLINE_LOGIN_FAILURE_LIMIT`,
  `PAPERLINE_LOGIN_FAILURE_WINDOW`.
* The client IP is the socket address unless `PAPERLINE_TRUSTED_PROXIES` says
  how many proxies append to `X-Forwarded-For` (Render alone: 1; Vercel then
  Render: 2). Only the entry that many positions from the right is believed,
  so a client cannot dodge throttling by spoofing the header. With a wrong
  (too low) value the throttle degrades to "per proxy address", never open.
* Counters live in the Django cache. The default is per-process memory
  (`LocMemCache`): with N gunicorn workers each keeps its own counters, so the
  effective limit is up to N times higher. `PAPERLINE_CACHE=db` shares them
  through a PostgreSQL cache table (`createcachetable`, run by the entrypoint).
  A restart of a free-tier instance clears memory counters.
* Sessions: HttpOnly, `SameSite=Lax`, `Secure` when `DEBUG` is off, rotated at
  login (Django's `login()` also rotates the CSRF token). `SESSION_COOKIE_AGE`
  is 12 h (`PAPERLINE_SESSION_AGE`), chosen to outlast any examination.
* Logout clears the server session and, in the browser, every `paperline.*`
  key in `localStorage`/`sessionStorage` (`clearLocalAttemptData()`), also when a
  different user is detected on the same browser.
* Passwords are never logged or returned; request bodies are not logged
  (`LOGGING` only configures a console handler; Django's request logger records
  method, path and status only). Management commands read passwords from the
  environment/TTY only and never print them.

## Response headers

| Header | Value | Where |
|---|---|---|
| `Cache-Control` | `no-store, private` | every `/api/*` response (also uploads/assets/CSV) and HTML shells |
| `Vary` | `Cookie` | same |
| `X-Content-Type-Options` | `nosniff` | all |
| `Referrer-Policy` | `same-origin` | all |
| `Permissions-Policy` | `camera=(), microphone=(), geolocation=()` | all |
| `X-Frame-Options` | `DENY` | all |
| `Content-Security-Policy` | see below | all except `/django-admin/` |

Private images are delivered only through `/api/assets/<id>` after a permission
check, so they are `no-store` as well (the question assets are therefore
re-requested rather than cached by the browser; correctness over bandwidth).
Fingerprinted build assets served by WhiteNoise keep their long-lived cache.

CSP: `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline';
img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self';
object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'`.
`'unsafe-inline'` is allowed for **styles only** because React and KaTeX set
inline `style` attributes; scripts must come from our own origin (the Vite build
has no inline scripts). In the split deployment the same header is set by
`vercel.json` (a test keeps both strings identical).

## CSRF, cookies and why they stay `SameSite=Lax`

The browser only ever talks to **one origin** (the Vercel site). `vercel.json`
rewrites `/api/*` to the Render service server-side, so cookies are host-only
cookies of the Vercel host and every request is same-site. Therefore no
`SameSite=None`, no cross-site cookies, no CORS and no wildcard origins are
needed or configured. Django sees `Host: <render host>` (Vercel's rewrite
forwards the destination host) but `Origin: https://<vercel host>`; that origin
must be listed in `DJANGO_CSRF_TRUSTED_ORIGINS`, and the Render host in
`DJANGO_ALLOWED_HOSTS` (exact names; wildcards are refused when `DEBUG` is off).
`USE_X_FORWARDED_HOST` stays off: trusting that header is unnecessary here and
would let any client choose the host Django believes it serves.
`SECURE_PROXY_SSL_HEADER` is `X-Forwarded-Proto` (Render and Caddy set it).

## Rate limits for other modules

`apps/common/throttles.py` defines `TelemetryThrottle` (scope `telemetry`,
default `120/min` per user: events, visibility, heartbeat),
`UploadThrottle` (`uploads`, `30/min`) and `RegisterThrottle` (`register`,
`20/hour` per IP). Attach with `throttle_classes = [...]`; exceeded requests get
`429` in the uniform error shape with `Retry-After`. Rates are env-configurable
(`PAPERLINE_RATE_*`). Per-attempt limits (for example the 15 s heartbeat rule)
remain the owning module's responsibility.

## Request limits

`DATA_UPLOAD_MAX_MEMORY_SIZE` and `FILE_UPLOAD_MAX_MEMORY_SIZE` are 5 MB;
`PAPERLINE_LIMITS` bound image (4 MB / 25 MP) and ZIP (25 MB, 100 MB expanded,
3000 entries, 100x ratio) uploads. Note that a hosting edge may impose its own
body limit lower than these (see `docs/DEPLOYMENT.md`, cold starts and limits).

## Object storage

When `PAPERLINE_S3_BUCKET` is set the private-bucket client is configured with
no ACLs (`default_acl=None`), SigV4, `region auto`, a configurable addressing
style and signed URLs. Settings refuse to start if `PAPERLINE_S3_DEFAULT_ACL`
or `AWS_DEFAULT_ACL` asks for anything but `private`, or if signed URLs are
turned off. The bucket itself must be private (no public access, no custom
public domain).

## Accounts on hosted deployments

* Demo accounts must never exist on a public deployment: `seed_demo` refuses
  with `DEBUG` off unless `--allow-production` **and** the profile are both
  given, which only the local compose file does.
* The first administrator is created with `manage.py provision_accounts`
  (opt-in `PAPERLINE_PROVISION=1`, password validated, idempotent, never resets
  a password without `--reset-password`, never promotes an existing non-admin).
* There is no email delivery in this prototype: no password reset and no email
  verification. Addresses are not proven to belong to the registrant.

## Known limitations

* No audit-grade tamper resistance, no MFA, no CAPTCHA.
* Throttle counters are per instance/process unless `PAPERLINE_CACHE=db`.
* The CSP allows inline styles (see above).
* `Cache-Control: no-store` prevents HTTP-cache leaks but cannot erase what a
  user's browser already rendered.
