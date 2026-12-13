#!/usr/bin/env node
/**
 * Smoke test for the simulated Vercel -> Render topology (and, with
 * SMOKE_BASE_URL + real credentials, for a real deployment).
 *
 *   node deploy/proxy-sim/smoke.mjs
 *
 * Environment:
 *   SMOKE_BASE_URL   default https://localhost:8443
 *   SMOKE_EMAIL / SMOKE_PASSWORD   administrator (default: the local demo admin)
 *   SMOKE_STUDENT_EMAIL / SMOKE_STUDENT_PASSWORD   optional student (demo: a@paperline.com)
 *   NODE_EXTRA_CA_CERTS   path to Caddy's root certificate (see docs/v2/platform.md);
 *   SMOKE_INSECURE=1      only for localhost: skip TLS verification.
 *
 * Exits non-zero on the first failed group of checks. Passwords are never printed.
 */
const BASE = (process.env.SMOKE_BASE_URL ?? 'https://localhost:8443').replace(/\/$/, '');
const ADMIN = { email: process.env.SMOKE_EMAIL ?? 'admin@paperline.com', password: process.env.SMOKE_PASSWORD ?? 'abc@1234' };
const STUDENT = {
  email: process.env.SMOKE_STUDENT_EMAIL ?? 'a@paperline.com',
  password: process.env.SMOKE_STUDENT_PASSWORD ?? 'abc@1234',
};
if (process.env.SMOKE_INSECURE === '1' && new URL(BASE).hostname === 'localhost') {
  process.env.NODE_TLS_REJECT_UNAUTHORIZED = '0';
}

// 1x1 PNG
const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==',
  'base64',
);

let failures = 0;
const results = [];
function check(name, ok, detail = '') {
  results.push({ name, ok, detail });
  if (!ok) failures += 1;
  console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? `  [${detail}]` : ''}`);
}

class Browser {
  constructor() {
    this.jar = new Map();
    this.rawSetCookies = [];
  }
  cookieHeader() {
    return [...this.jar].map(([k, v]) => `${k}=${v}`).join('; ');
  }
  async fetch(path, { method = 'GET', json, form, headers = {} } = {}) {
    const h = { Cookie: this.cookieHeader() };
    let body;
    if (json !== undefined) {
      h['Content-Type'] = 'application/json';
      body = JSON.stringify(json);
    }
    if (form) body = form;
    if (method !== 'GET') {
      h['X-CSRFToken'] = this.jar.get('csrftoken') ?? '';
      h.Origin = BASE; // browsers send Origin on unsafe requests
      h.Referer = `${BASE}/`;
    }
    Object.assign(h, headers); // explicit headers win (used to simulate a cross-site Origin)
    const res = await fetch(`${BASE}${path}`, { method, headers: h, body, redirect: 'manual' });
    for (const line of res.headers.getSetCookie?.() ?? []) {
      this.rawSetCookies.push(line);
      const [pair] = line.split(';');
      const eq = pair.indexOf('=');
      const name = pair.slice(0, eq).trim();
      const value = pair.slice(eq + 1).trim();
      if (/max-age=0|expires=thu, 01 jan 1970/i.test(line) || value === '') this.jar.delete(name);
      else this.jar.set(name, value);
    }
    return res;
  }
}

async function main() {
  const b = new Browser();

  // 1. SPA shell over HTTPS with security headers; client routes fall back to index.html.
  let res = await b.fetch('/');
  const html = await res.text();
  check('SPA index served', res.status === 200 && html.includes('<div id="root">'), `status ${res.status}`);
  const csp = res.headers.get('content-security-policy') ?? '';
  check('SPA has CSP + nosniff + frame deny', csp.includes("default-src 'self'") && res.headers.get('x-content-type-options') === 'nosniff' && res.headers.get('x-frame-options') === 'DENY');
  res = await b.fetch('/admin/exams/some-client-route');
  check('SPA fallback for client route', res.status === 200 && (await res.text()).includes('<div id="root">'));
  const asset = html.match(/(?:src|href)="(\/assets\/[^"]+\.js)"/)?.[1];
  if (asset) {
    res = await b.fetch(asset);
    check('hashed asset served from the edge, not the API', res.status === 200 && /javascript/.test(res.headers.get('content-type') ?? ''), asset);
  } else check('asset path in index.html uses base "/"', false, 'no /assets/*.js reference found');

  // 2. CSRF cookie via the rewrite.
  res = await b.fetch('/api/auth/csrf');
  const csrfCookie = b.rawSetCookies.find((c) => c.startsWith('csrftoken='));
  check('GET /api/auth/csrf sets a Secure SameSite=Lax csrftoken cookie', res.status === 200 && /;\s*Secure/i.test(csrfCookie ?? '') && /SameSite=Lax/i.test(csrfCookie ?? '') && !/Domain=/i.test(csrfCookie ?? ''), csrfCookie?.replace(/csrftoken=[^;]+/, 'csrftoken=<redacted>'));
  const tokenBefore = b.jar.get('csrftoken');

  // 3. Wrong password, then login.
  res = await b.fetch('/api/auth/login', { method: 'POST', json: { email: ADMIN.email, password: 'definitely-wrong' } });
  const wrong = await res.json();
  check('wrong password -> 400 invalid_credentials', res.status === 400 && wrong.error?.code === 'invalid_credentials');
  res = await b.fetch('/api/auth/login', { method: 'POST', json: ADMIN });
  const me = await res.json();
  check('login succeeds (email)', res.status === 200 && me.email === ADMIN.email && me.role === 'admin', `status ${res.status}`);
  const sess = b.rawSetCookies.find((c) => c.startsWith('sessionid='));
  check('sessionid forwarded as Secure; HttpOnly; SameSite=Lax; host-only', /;\s*Secure/i.test(sess ?? '') && /HttpOnly/i.test(sess ?? '') && /SameSite=Lax/i.test(sess ?? '') && !/Domain=/i.test(sess ?? ''), sess?.replace(/sessionid=[^;]+/, 'sessionid=<redacted>'));
  check('CSRF token rotated by login', b.jar.get('csrftoken') !== tokenBefore && !!b.jar.get('csrftoken'));

  // 4. Authenticated JSON + cache policy on private responses.
  res = await b.fetch('/api/auth/me');
  const meBody = await res.json();
  check('GET /api/auth/me authenticated', res.status === 200 && meBody.user?.email === ADMIN.email);
  check('private JSON: Cache-Control no-store, private', res.headers.get('cache-control') === 'no-store, private', res.headers.get('cache-control') ?? '');
  check('private JSON: Vary includes Cookie', /cookie/i.test(res.headers.get('vary') ?? ''), res.headers.get('vary') ?? '');
  res = await b.fetch('/api/admin/exams');
  const exams = await res.json();
  check('authenticated admin JSON list', res.status === 200 && Array.isArray(exams.results), `${exams.results?.length ?? 0} exams`);

  // 5. Multipart image upload as admin, then authenticated asset download.
  const form = new FormData();
  form.append('file', new Blob([PNG], { type: 'image/png' }), 'smoke.png');
  res = await b.fetch('/api/admin/assets', { method: 'POST', form });
  const uploaded = await res.json().catch(() => ({}));
  check('multipart image upload as admin -> 201', res.status === 201 && !!uploaded.id, `status ${res.status} ${uploaded.error?.code ?? ''}`);
  if (uploaded.id) {
    res = await b.fetch(`/api/assets/${uploaded.id}`);
    const bytes = Buffer.from(await res.arrayBuffer());
    check('authenticated asset download returns the image bytes', res.status === 200 && /image\/png/.test(res.headers.get('content-type') ?? '') && bytes.length > 0, `${bytes.length} bytes`);
    check('asset response is private/no-store', /no-store/.test(res.headers.get('cache-control') ?? '') && /private/.test(res.headers.get('cache-control') ?? ''), res.headers.get('cache-control') ?? '');
    const anon = await fetch(`${BASE}/api/assets/${uploaded.id}`);
    check('asset is not available without a session', anon.status === 401 || anon.status === 403, `status ${anon.status}`);
  }

  // 6. CSV download.
  const published =
    (exams.results ?? []).find((e) => /results released/i.test(e.title)) ?? (exams.results ?? []).find((e) => e.status !== 'draft');
  if (published) {
    res = await b.fetch(`/api/admin/exams/${published.id}/results.csv`);
    const csv = await res.text();
    check('CSV download', res.status === 200 && /text\/csv/.test(res.headers.get('content-type') ?? '') && csv.trim().split(/\r?\n/).length >= 2, `${csv.trim().split(/\r?\n/).length} lines (header + rows)`);
    check('CSV: attachment + no-store', /attachment/.test(res.headers.get('content-disposition') ?? '') && /no-store/.test(res.headers.get('cache-control') ?? ''));
  } else check('CSV download', false, 'no published exam found (was the demo profile seeded?)');

  // 7. Logout kills the session.
  res = await b.fetch('/api/auth/logout', { method: 'POST', json: {} });
  check('logout', res.status === 200);
  res = await b.fetch('/api/auth/me');
  check('after logout /me is anonymous', (await res.json()).user === null);
  res = await b.fetch('/api/admin/exams');
  check('after logout admin API is 401', res.status === 401);

  // 8. Student cannot reach admin APIs; CSRF is enforced.
  const s = new Browser();
  await s.fetch('/api/auth/csrf');
  res = await s.fetch('/api/auth/login', { method: 'POST', json: STUDENT });
  check('student login', res.status === 200, `status ${res.status}`);
  res = await s.fetch('/api/admin/exams');
  check('student -> admin API is 403', res.status === 403);
  const noCsrf = await fetch(`${BASE}/api/auth/login`, { method: 'POST', headers: { 'Content-Type': 'application/json', Origin: BASE }, body: JSON.stringify(STUDENT) });
  check('login without CSRF token is refused', noCsrf.status === 403, `status ${noCsrf.status}`);
  const evil = new Browser();
  await evil.fetch('/api/auth/csrf');
  res = await evil.fetch('/api/auth/login', { method: 'POST', json: STUDENT, headers: { Origin: 'https://evil.example' } });
  check('cross-site Origin is refused', res.status === 403, `status ${res.status}`);
  await s.fetch('/api/auth/logout', { method: 'POST', json: {} });

  // 9. Login throttle (uses a made-up address, so no real account is locked).
  const t = new Browser();
  await t.fetch('/api/auth/csrf');
  let throttledAt = 0;
  for (let i = 1; i <= 12 && !throttledAt; i += 1) {
    res = await t.fetch('/api/auth/login', { method: 'POST', json: { email: 'smoke-throttle@example.com', password: 'wrong-password' } });
    if (res.status === 429) throttledAt = i;
  }
  const throttled = await res.json().catch(() => ({}));
  check('repeated failed logins -> 429 too_many_attempts', throttledAt > 0 && throttled.error?.code === 'too_many_attempts', `429 on attempt ${throttledAt}`);

  // 10. Probes.
  res = await fetch(`${BASE}/api/health`);
  check('/api/health', res.status === 200);
  res = await fetch(`${BASE}/api/ready`);
  const ready = await res.json();
  check('/api/ready (database + storage)', res.status === 200 && ready.status === 'ready', JSON.stringify(ready.checks));

  console.log(`\n${results.length - failures}/${results.length} checks passed against ${BASE}`);
  process.exit(failures ? 1 : 0);
}

main().catch((err) => {
  console.error('smoke test crashed:', err);
  process.exit(2);
});
