# Vercel -> Render topology simulation

Caddy (local TLS) plays Vercel: it serves the `npm run build:vercel` output at
`https://localhost:8443` and reverse-proxies `/api/*` to the app container,
rewriting the `Host` header like a Vercel external rewrite. The app container
runs exactly as it would on Render (`DEBUG=0`, secure cookies, trusted CSRF
origin, DB-backed cache). It is a rehearsal, **not** proof that Vercel, Render
or Neon behave identically: repeat the smoke test against the real URLs.

```sh
cd frontend && npm run build:vercel && cd ..
docker compose -p paperline-sim -f docker-compose.yml -f deploy/proxy-sim/compose.override.yml up -d --build

# trust Caddy's local CA for Node (or set SMOKE_INSECURE=1, localhost only)
docker compose -p paperline-sim -f docker-compose.yml -f deploy/proxy-sim/compose.override.yml \
  cp edge:/data/caddy/pki/authorities/local/root.crt deploy/proxy-sim/caddy-root.crt
NODE_EXTRA_CA_CERTS=deploy/proxy-sim/caddy-root.crt node deploy/proxy-sim/smoke.mjs

docker compose -p paperline-sim -f docker-compose.yml -f deploy/proxy-sim/compose.override.yml down -v
```

The `-p paperline-sim` project name gives the simulation its own database volume
and no published database port, so the normal local stack is untouched.
Run the smoke script with `SMOKE_BASE_URL`, `SMOKE_EMAIL`, `SMOKE_PASSWORD` to
point it at a real deployment (use a throw-away administrator).
