"""VIRMS backend settings. Business policy remains in the canonical documents."""

import os
import sys
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from dotenv import load_dotenv

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
if not os.getenv("DJANGO_ENV"):
    load_dotenv(BASE_DIR / ".env")
DJANGO_ENV = os.getenv("DJANGO_ENV")
if DJANGO_ENV not in {"local", "staging", "production"}:
    raise ImproperlyConfigured("DJANGO_ENV must be local, staging or production")
if DJANGO_ENV == "local":
    load_dotenv(BASE_DIR / ".env")


def required(name):
    value = os.getenv(name)
    if not value:
        raise ImproperlyConfigured(f"{name} must be set")
    return value


def positive_int_setting(name, default):
    try:
        value = int(os.getenv(name, str(default)))
    except ValueError as error:
        raise ImproperlyConfigured(f"{name} must be a positive integer") from error
    if value <= 0:
        raise ImproperlyConfigured(f"{name} must be a positive integer")
    return value


def csv_setting(name):
    return [item.strip() for item in os.getenv(name, "").split(",") if item.strip()]


SECRET_KEY = required("DJANGO_SECRET_KEY")
if SECRET_KEY.startswith("<") or (DJANGO_ENV != "local" and len(SECRET_KEY) < 50):
    raise ImproperlyConfigured("DJANGO_SECRET_KEY is not suitable for this environment")
DEBUG = DJANGO_ENV == "local" and os.getenv("DJANGO_DEBUG", "False") == "True"
ALLOWED_HOSTS = csv_setting("DJANGO_ALLOWED_HOSTS")
if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:
    raise ImproperlyConfigured("DJANGO_ALLOWED_HOSTS must list explicit hosts")
for _health_host in ("localhost", "127.0.0.1"):
    if _health_host not in ALLOWED_HOSTS:
        ALLOWED_HOSTS.append(_health_host)
CSRF_TRUSTED_ORIGINS = csv_setting("DJANGO_CSRF_TRUSTED_ORIGINS")
try:
    import ipaddress

    VIRMS_TRUSTED_PROXY_NETWORKS = tuple(
        ipaddress.ip_network(value, strict=False)
        for value in csv_setting("VIRMS_TRUSTED_PROXY_CIDRS")
    )
except ValueError as error:
    raise ImproperlyConfigured("VIRMS_TRUSTED_PROXY_CIDRS is invalid") from error
VIRMS_FORWARDED_FOR_HEADER = os.getenv(
    "VIRMS_FORWARDED_FOR_HEADER", "HTTP_X_FORWARDED_FOR"
)
if not VIRMS_FORWARDED_FOR_HEADER.startswith("HTTP_"):
    raise ImproperlyConfigured("VIRMS_FORWARDED_FOR_HEADER must be an HTTP_ header")
VIRMS_LOGIN_GLOBAL_LIMIT = positive_int_setting("VIRMS_LOGIN_GLOBAL_LIMIT", 300)
VIRMS_LOGIN_GLOBAL_WINDOW_SECONDS = positive_int_setting(
    "VIRMS_LOGIN_GLOBAL_WINDOW_SECONDS", 60
)
VIRMS_LOGIN_SOURCE_LIMIT = positive_int_setting("VIRMS_LOGIN_SOURCE_LIMIT", 30)
VIRMS_LOGIN_SOURCE_WINDOW_SECONDS = positive_int_setting(
    "VIRMS_LOGIN_SOURCE_WINDOW_SECONDS", 60
)
VIRMS_LOGIN_IDENTIFIER_LIMIT = positive_int_setting("VIRMS_LOGIN_IDENTIFIER_LIMIT", 3)
VIRMS_LOGIN_IDENTIFIER_WINDOW_SECONDS = positive_int_setting(
    "VIRMS_LOGIN_IDENTIFIER_WINDOW_SECONDS", 300
)

INSTALLED_APPS = [
    "unfold",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "apps.accounts",
    "apps.tenants",
    "apps.accounting",
    "apps.investment",
    "apps.vehicles",
    "apps.garage",
    "apps.inventory",
    "apps.common",
]

MIDDLEWARE = [
    "core.http.RequestIDMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.gzip.GZipMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.middleware.ActiveAccountMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
if DJANGO_ENV != "local" or (BASE_DIR / "staticfiles").exists():
    MIDDLEWARE.insert(2, "whitenoise.middleware.WhiteNoiseMiddleware")

ROOT_URLCONF = "core.urls"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]
WSGI_APPLICATION = "core.wsgi.application"
ASGI_APPLICATION = "core.asgi.application"

database_url = os.getenv("DATABASE_URL")
if database_url:
    parsed = urlsplit(database_url)
    if parsed.scheme not in {"postgres", "postgresql"} or not parsed.hostname:
        raise ImproperlyConfigured("DATABASE_URL must be a PostgreSQL URL")
    database_config = {
        "NAME": unquote(parsed.path.lstrip("/")),
        "USER": unquote(parsed.username or ""),
        "PASSWORD": unquote(parsed.password or ""),
        "HOST": parsed.hostname,
        "PORT": parsed.port or 5432,
    }
    if not all(database_config[key] for key in ("NAME", "USER", "PASSWORD")):
        raise ImproperlyConfigured("DATABASE_URL is incomplete")
    sslmode = parse_qs(parsed.query).get("sslmode")
    if sslmode:
        database_config["OPTIONS"] = {"sslmode": sslmode[0]}
else:
    database_config = {
        "NAME": required("DB_NAME"),
        "USER": required("DB_USER"),
        "PASSWORD": required("DB_PASSWORD"),
        "HOST": required("DB_HOST"),
        "PORT": os.getenv("DB_PORT", "5432"),
    }
if database_config["PASSWORD"].startswith("<"):
    raise ImproperlyConfigured("Database password placeholder cannot be used")
DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "CONN_MAX_AGE": int(os.getenv("DB_CONN_MAX_AGE", "60")),
        "CONN_HEALTH_CHECKS": True,
        **database_config,
    }
}

AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 6},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
]
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "core.authentication.BrowserSessionAuthentication"
    ],
    "DEFAULT_PERMISSION_CLASSES": ["core.permissions.DenyByDefault"],
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 20,
    "EXCEPTION_HANDLER": "core.http.api_exception_handler",
}

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STORAGES = {
    "staticfiles": {
        "BACKEND": (
            "django.contrib.staticfiles.storage.StaticFilesStorage"
            if DJANGO_ENV == "local" and os.getenv("DJANGO_STATIC_MANIFEST") != "True"
            else "whitenoise.storage.CompressedManifestStaticFilesStorage"
        )
    },
}
_object_storage_keys = (
    "OBJECT_STORAGE_ENDPOINT",
    "OBJECT_STORAGE_BUCKET",
    "OBJECT_STORAGE_ACCESS_KEY",
    "OBJECT_STORAGE_SECRET_KEY",
)
if DJANGO_ENV == "local" and (
    "test" in sys.argv or not all(os.getenv(name) for name in _object_storage_keys)
):
    MEDIA_URL = "/media/"
    STORAGES["default"] = {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
        "OPTIONS": {"location": BASE_DIR / ".local-media"},
    }
else:
    for name in _object_storage_keys:
        required(name)
    STORAGES["default"] = {"BACKEND": "core.storage.PrivateObjectStorage"}

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SECURE = DJANGO_ENV != "local"
CSRF_COOKIE_SECURE = DJANGO_ENV != "local"
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
if DJANGO_ENV != "local":
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    SECURE_REDIRECT_EXEMPT = [r"^health/live/$", r"^health/ready/$"]
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True

VIRMS_SESSION_ABSOLUTE_SECONDS = int(
    os.getenv("VIRMS_SESSION_ABSOLUTE_SECONDS", "31536000")
)
VIRMS_SESSION_IDLE_SECONDS = int(os.getenv("VIRMS_SESSION_IDLE_SECONDS", "2592000"))
if min(VIRMS_SESSION_ABSOLUTE_SECONDS, VIRMS_SESSION_IDLE_SECONDS) <= 0:
    raise ImproperlyConfigured("Session lifetimes must be positive")
SESSION_COOKIE_AGE = VIRMS_SESSION_IDLE_SECONDS
# ActiveAccountMiddleware slides both SessionActivity and session expiry at most
# once per 60s, avoiding Postgres row-lock contention across parallel GET bursts.
SESSION_SAVE_EVERY_REQUEST = False

UNFOLD = {
    "SITE_TITLE": "VIRMS Admin",
    "SITE_HEADER": "VIRMS Platform Admin",
    "SITE_SUBHEADER": "Mullas Garage Operations Suite",
    "COLORS": {
        "primary": {
            "50": "239 246 255",
            "100": "219 234 254",
            "200": "191 219 254",
            "300": "147 197 253",
            "400": "96 165 250",
            "500": "30 78 140",
            "600": "23 62 115",
            "700": "16 45 84",
            "800": "15 36 68",
            "900": "12 28 54",
            "950": "8 18 36",
        },
    },
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "WARNING",
    },
    "loggers": {
        "django.request": {
            "handlers": ["console"],
            "level": "ERROR",
            "propagate": False,
        },
        "core": {
            "handlers": ["console"],
            "level": "ERROR",
            "propagate": False,
        },
    },
}
