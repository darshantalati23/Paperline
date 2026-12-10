"""
Django settings for Paperline.

All deployment-specific values come from environment variables so that the
same code runs locally, inside Docker Compose and on a hosted service such as
Render. Nothing secret is committed: local defaults are deliberately weak and
only valid for development (DEBUG on, localhost hosts).
"""

from __future__ import annotations

import os
from pathlib import Path

import dj_database_url

BASE_DIR = Path(__file__).resolve().parent.parent  # .../backend
REPO_DIR = BASE_DIR.parent


def env_bool(name: str, default: bool) -> bool:
    """Read a boolean environment variable ("1", "true", "yes" are truthy)."""
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    return [item.strip() for item in os.environ.get(name, default).split(",") if item.strip()]


# --- Core -----------------------------------------------------------------

DEBUG = env_bool("DJANGO_DEBUG", True)

# A development-only key is used when nothing is configured. Production must
# provide DJANGO_SECRET_KEY; we refuse to start without it when DEBUG is off.
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY") or ""
if not SECRET_KEY:
    if not DEBUG:
        raise RuntimeError("DJANGO_SECRET_KEY must be set when DJANGO_DEBUG is off.")
    SECRET_KEY = "dev-only-insecure-key-do-not-use-in-production"

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1],testserver")
CSRF_TRUSTED_ORIGINS = env_list(
    "DJANGO_CSRF_TRUSTED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
)

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    # Paperline modules (modular monolith; see docs/ARCHITECTURE.md)
    "apps.common",
    "apps.accounts",
    "apps.grading",
    "apps.questions",
    "apps.exams",
    "apps.attempts",
    "apps.integrity",
    "apps.results",
    "apps.imports",
    "apps.analytics",
    "apps.learning",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "paperline.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        # The built single-page app's index.html is served as a template so
        # that Django can deliver it from the same origin as the API.
        "DIRS": [REPO_DIR / "frontend" / "dist"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "paperline.wsgi.application"

# --- Database ---------------------------------------------------------------

DATABASES = {
    "default": dj_database_url.config(
        env="DATABASE_URL",
        default="postgres://paperline:paperline-local-only@localhost:5444/paperline",
        conn_max_age=60,
    )
}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# --- Authentication -----------------------------------------------------------

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Session cookie auth for a same-origin SPA. Cookies are HttpOnly; the CSRF
# cookie must be readable by JavaScript so the SPA can echo it in a header.
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 60 * 60 * 12  # 12 hours: longer than any examination
CSRF_COOKIE_HTTPONLY = False
CSRF_COOKIE_SAMESITE = "Lax"

SECURE_COOKIES = env_bool("DJANGO_SECURE_COOKIES", not DEBUG)
SESSION_COOKIE_SECURE = SECURE_COOKIES
CSRF_COOKIE_SECURE = SECURE_COOKIES
if not DEBUG:
    # Behind Render/most PaaS proxies TLS terminates upstream.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env_bool("DJANGO_SSL_REDIRECT", False)
    SECURE_HSTS_SECONDS = int(os.environ.get("DJANGO_HSTS_SECONDS", "0"))
    SECURE_CONTENT_TYPE_NOSNIFF = True
    X_FRAME_OPTIONS = "DENY"

# --- REST framework -----------------------------------------------------------

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["apps.common.auth.CsrfEnforcedSessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": [
        "rest_framework.parsers.JSONParser",
        "rest_framework.parsers.MultiPartParser",
    ],
    "EXCEPTION_HANDLER": "apps.common.errors.exception_handler",
    "UNAUTHENTICATED_USER": "django.contrib.auth.models.AnonymousUser",
}

# --- Internationalisation -------------------------------------------------------

LANGUAGE_CODE = "en-gb"
TIME_ZONE = "UTC"  # all authoritative times are stored and computed in UTC
USE_I18N = False
USE_TZ = True

# --- Static files and uploads -----------------------------------------------------

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# The Vite build output (hashed JS/CSS under assets/) is served by WhiteNoise.
FRONTEND_DIST = REPO_DIR / "frontend" / "dist"
STATICFILES_DIRS = [FRONTEND_DIST] if FRONTEND_DIST.exists() else []
STORAGES = {
    # Uploaded images are private: they are never exposed under a public URL
    # and are streamed only through permission-checked API views.
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedStaticFilesStorage"},
}
MEDIA_ROOT = Path(os.environ.get("PAPERLINE_MEDIA_ROOT", BASE_DIR / "media"))
MEDIA_URL = "/_private-media-not-served/"  # intentionally not routed

# Optional S3-compatible private bucket (e.g. Render + Cloudflare R2/Backblaze).
# Requires `pip install django-storages[s3]`; see docs/DEPLOYMENT.md.
if os.environ.get("PAPERLINE_S3_BUCKET"):
    STORAGES["default"] = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {
            "bucket_name": os.environ["PAPERLINE_S3_BUCKET"],
            "endpoint_url": os.environ.get("PAPERLINE_S3_ENDPOINT"),
            "default_acl": "private",
            "querystring_auth": True,
            "file_overwrite": False,
        },
    }

# --- Upload / import limits (conservative, configurable) ------------------------

DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
PAPERLINE_LIMITS = {
    "IMAGE_MAX_BYTES": int(os.environ.get("PAPERLINE_IMAGE_MAX_BYTES", 4 * 1024 * 1024)),
    "IMAGE_MAX_PIXELS": int(os.environ.get("PAPERLINE_IMAGE_MAX_PIXELS", 25_000_000)),
    "ZIP_MAX_BYTES": int(os.environ.get("PAPERLINE_ZIP_MAX_BYTES", 25 * 1024 * 1024)),
    "ZIP_MAX_UNCOMPRESSED_BYTES": int(os.environ.get("PAPERLINE_ZIP_MAX_UNCOMPRESSED", 100 * 1024 * 1024)),
    "ZIP_MAX_ENTRIES": int(os.environ.get("PAPERLINE_ZIP_MAX_ENTRIES", 3000)),
    "ZIP_MAX_RATIO": int(os.environ.get("PAPERLINE_ZIP_MAX_RATIO", 100)),
    "TEXT_FILE_MAX_BYTES": 512 * 1024,
}
IMPORT_STAGING_ROOT = Path(os.environ.get("PAPERLINE_IMPORT_STAGING", BASE_DIR / "import_staging"))

# Import staging goes through its own storage alias so that hosted deployments
# can keep staged archives in the private bucket (survives restarts) while
# local development uses a plain directory. Code must use
# ``django.core.files.storage.storages["imports"]``, never the filesystem.
STORAGES["imports"] = {
    "BACKEND": "django.core.files.storage.FileSystemStorage",
    "OPTIONS": {"location": str(IMPORT_STAGING_ROOT)},
}
if os.environ.get("PAPERLINE_S3_BUCKET"):
    STORAGES["imports"] = {
        "BACKEND": "storages.backends.s3.S3Storage",
        "OPTIONS": {**STORAGES["default"]["OPTIONS"], "location": "import-staging"},
    }

# --- Logging ------------------------------------------------------------------
# Request bodies (answers, passwords) are never logged.

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": os.environ.get("DJANGO_LOG_LEVEL", "INFO")},
}
