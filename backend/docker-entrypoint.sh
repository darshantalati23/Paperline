#!/bin/sh
# Container start: migrate, optional cache table / provisioning / demo seed, serve.
set -e

# Migrations may use a direct (non-pooled) connection: Neon's pooled host
# (PgBouncer, transaction mode) is not suitable for DDL. Only this step reads
# DATABASE_MIGRATION_URL; the running app always uses DATABASE_URL.
if [ -n "${DATABASE_MIGRATION_URL:-}" ]; then
  DATABASE_URL="$DATABASE_MIGRATION_URL" python manage.py migrate --noinput
  if [ "${PAPERLINE_CACHE:-locmem}" = "db" ]; then
    DATABASE_URL="$DATABASE_MIGRATION_URL" python manage.py createcachetable
  fi
else
  python manage.py migrate --noinput
  if [ "${PAPERLINE_CACHE:-locmem}" = "db" ]; then
    python manage.py createcachetable
  fi
fi

# Hosted first-admin provisioning: runs only with an explicit opt-in and is a
# no-op once the administrator exists (never resets a password). Prefer running
# it from a trusted local terminal; see docs/DEPLOYMENT.md.
if [ "${PAPERLINE_PROVISION:-0}" = "1" ]; then
  python manage.py provision_accounts
fi

# Local Docker Compose only. Never set SEED_DEMO on a public deployment:
# the demonstration password is published in the README.
if [ "${SEED_DEMO:-0}" = "1" ]; then
  python manage.py seed_demo --profile local-demo --allow-production
fi

# --max-requests recycles workers regularly: keeps memory flat on the free tier.
exec gunicorn paperline.wsgi:application \
  --bind "0.0.0.0:${PORT:-8000}" \
  --workers "${WEB_CONCURRENCY:-2}" \
  --max-requests "${GUNICORN_MAX_REQUESTS:-500}" \
  --max-requests-jitter "${GUNICORN_MAX_REQUESTS_JITTER:-50}" \
  --timeout 60 \
  --access-logfile -
