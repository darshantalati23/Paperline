#!/bin/sh
# Container start: apply migrations, optionally seed local demo data, serve.
set -e

python manage.py migrate --noinput

# Local Docker Compose only. Never set SEED_DEMO on a public deployment:
# the demonstration passwords are published in the README.
if [ "${SEED_DEMO:-0}" = "1" ]; then
  python manage.py seed_demo --allow-production
fi

exec gunicorn paperline.wsgi:application \
  --bind "0.0.0.0:${PORT:-8000}" \
  --workers "${WEB_CONCURRENCY:-3}" \
  --timeout 60 \
  --access-logfile -
