# V2 security audit notes (2026-12-10)

Scope: authentication, authorisation, snapshots, assets, CSRF/sessions,
imports, Markdown/LaTeX, input validation, secrets/logging, abuse limits and
answer leakage. Paperline remains a prototype, not an audited examination
system; telemetry is bypassable (docs/INTEGRITY.md).

## Verified controls (with evidence)

| Area | Control | Evidence |
|---|---|---|
| Accounts | Email login, case-insensitive unique; roles never client-supplied; registration keeps full validators (`1234` rejected); demo passwords only via explicit local profile | `apps/accounts/tests/*`, `apps/common/tests/test_demo_profile.py` |
| Provisioning | Opt-in, idempotent, no password reset/promotion, password never printed | `apps/accounts/tests/test_provisioning.py` |
| Sessions/CSRF | Session rotated at login; CSRF enforced on anonymous login/register and all authenticated writes; cross-site Origin refused; cookies `Secure; HttpOnly; SameSite=Lax` over HTTPS | proxy simulation 29/29 (`docs/v2/platform.md`) |
| Abuse limits | Login lockout (10 failures / 15 min per IP+email → 429), registration, telemetry (heartbeat 1 per 15 s, events/visibility throttled), appeals rate limits, request body caps | `apps/accounts/tests/test_throttle.py`, `apps/integrity/tests/test_v2_telemetry.py`, results appeal tests |
| Caching | `Cache-Control: no-store, private` + `Vary: Cookie` on every `/api/` response incl. assets and CSV | `apps/common/tests/test_security.py`, proxy simulation |
| Headers | CSP (KaTeX-compatible), nosniff, `Referrer-Policy`, `Permissions-Policy` (camera/microphone/geolocation off), `X-Frame-Options: DENY`; identical CSP in `vercel.json` (test keeps them in sync) | `apps/common/tests/test_security.py` |
| Authorisation | Every admin view `IsAdminRole`, every student view `IsStudentRole`; object lookups scoped to the user (other students' attempts → 404) | per-module tests; `apps/common/tests/test_leak_sweep.py` |
| Answer secrecy | 23 student endpoints (catalogue, console, receipt, results, review, appeals, 8 analytics views, history, learning) swept before release, after scores-only release and after full release: no solutions, answer keys, grading params, staff explanations or peer identities | `apps/common/tests/test_leak_sweep.py`; earlier independent HTTP probe |
| Private assets | Content images only via attempts on versions that contain them; solution images only after release; existence not revealed (404) | `apps/questions/tests`, e2e security spec |
| Snapshots | Published versions immutable at model level; regrades never mutate snapshots or submitted responses | exams/results tests |
| Imports | Path traversal, absolute/drive paths, symlinks, nested archives, unknown/executable files, zip bombs, duplicate names, malformed JSON, fake images rejected; staging behind private storage with unguessable prefixes; cleanup under advisory lock | `apps/imports/tests/*` |
| Markdown/LaTeX | react-markdown without raw HTML; URL transform drops `javascript:`; KaTeX `trust` off | `frontend/src/components/Markdown.tsx` |
| Grading | Declarative rules only; no eval/exec/Function anywhere (repository grep); calculator uses a parser | grep audit; console calculator tests |
| Secrets | No secrets in the frontend bundle (relative `/api` only); `.env` ignored; production refuses missing secret key, wildcard hosts/origins and public bucket ACLs | settings checks, `.env.example` |

## Dependency audit

* `pip-audit -r backend/requirements-s3.txt`: **no known vulnerabilities**.
* `npm audit`:
  * `vitest` / `@vitest/mocker` / `tinypool` (moderate): dev/test-only runner;
    the advisories concern vitest's own dev server and mock registration. Not
    shipped; upgrade to vitest 5 is a breaking change — deferred.
  * `katex` ≤ 0.18 (prototype-pollution-assisted trust bypass) via
    `rehype-katex`/`remark-math`: exploitation needs an existing prototype
    pollution in the page and KaTeX `trust` (off here). Fixed only in a major
    bump of the Markdown/KaTeX plugin chain — deferred, tracked as a known
    low-risk item.

## Residual risks / not covered

* Browser telemetry (tab switches, focus, fullscreen) can be suppressed or
  forged by a determined student; it is a deterrent and audit aid only.
* Throttle counters are per process unless `PAPERLINE_CACHE=db`.
* Real HTTPS/HSTS, Vercel body-size limits for large ZIP uploads, Render cold
  starts and Neon pooling were not verified in the cloud.
* No external penetration test; no WAF; single free instance is a single point
  of failure.
