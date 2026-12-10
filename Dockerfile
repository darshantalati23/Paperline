# Paperline single-image build: the React app is compiled in a Node stage and
# served by Django (WhiteNoise) from the same origin as the API.

# --- 1. Frontend build --------------------------------------------------------
FROM node:22-alpine AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# Type-check the application (e2e tests are not part of the image) and bundle it.
RUN npx tsc -p tsconfig.app.json --noEmit && npx vite build

# --- 2. Python application ------------------------------------------------------
FROM python:3.13-slim AS app
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1
WORKDIR /app/backend

# requirements-s3.txt includes requirements.txt and adds django-storages[s3],
# so a private S3/R2 bucket works on hosted deployments without rebuilding.
COPY backend/requirements.txt backend/requirements-s3.txt ./
RUN pip install -r requirements-s3.txt

COPY backend/ ./
COPY docs/ /app/docs/
COPY --from=frontend /app/frontend/dist /app/frontend/dist

# Static files are collected at build time; the dummy key is only for this step.
RUN DJANGO_SECRET_KEY=collectstatic-only DJANGO_DEBUG=0 python manage.py collectstatic --noinput

# Run as an unprivileged user; uploads and import staging are the only writable paths.
RUN useradd --create-home --uid 10001 paperline \
    && mkdir -p /app/backend/media /app/backend/import_staging \
    && chown -R paperline /app/backend/media /app/backend/import_staging
USER paperline

EXPOSE 8000
CMD ["sh", "/app/backend/docker-entrypoint.sh"]
