from __future__ import annotations

import os
from pathlib import Path

from .base import *

DEBUG = True
EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

ALLOWED_HOSTS = ALLOWED_HOSTS or ["127.0.0.1", "localhost"]
CORS_ALLOWED_ORIGINS = CORS_ALLOWED_ORIGINS or [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5174",
    "http://localhost:8087",
    "http://127.0.0.1:8087",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]
CSRF_TRUSTED_ORIGINS = CSRF_TRUSTED_ORIGINS or [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:5174",
    "http://127.0.0.1:5174",
    "http://localhost:8087",
    "http://127.0.0.1:8087",
    "http://localhost:3000",
    "http://127.0.0.1:3000",
]

def _running_in_container() -> bool:
    return Path("/.dockerenv").exists() or os.getenv("DOCGEN_RUNNING_IN_CONTAINER") == "1"


def _local_database_host() -> str:
    host = os.getenv("DB_HOST", "127.0.0.1")
    if host == "db" and not _running_in_container():
        return "127.0.0.1"
    return host


DATABASE_ENGINE = os.getenv("DB_ENGINE", "django.db.backends.postgresql")
if DATABASE_ENGINE.endswith("sqlite3"):
    database_name = os.getenv("DB_NAME", "docgen")
    database_path = Path(database_name)
    if not database_path.suffix:
        database_path = database_path.with_suffix(".sqlite3")
    if not database_path.is_absolute():
        database_path = BASE_DIR / database_path
    DATABASES = {
        "default": {
            "ENGINE": DATABASE_ENGINE,
            "NAME": database_path,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": DATABASE_ENGINE,
            "NAME": os.getenv("DB_NAME", "docgen"),
            "USER": os.getenv("DB_USER", "postgres"),
            "PASSWORD": os.getenv("DB_PASSWORD", "postgres"),
            "HOST": _local_database_host(),
            "PORT": os.getenv("DB_PORT", "5432"),
        }
    }

if DATABASE_ENGINE.endswith("mysql"):
    DATABASES["default"]["OPTIONS"] = {"charset": "utf8mb4"}


DOCGEN_PUBLIC_BASE_URL = os.getenv("DOCGEN_PUBLIC_BASE_URL", "http://127.0.0.1:8000").strip().rstrip("/")
DOCGEN_FRONTEND_BASE_URL = os.getenv("DOCGEN_FRONTEND_BASE_URL", "http://localhost:5173").strip().rstrip("/")
DOCGEN_VERIFICATION_FRONTEND_PATH_TEMPLATE = os.getenv(
    "DOCGEN_VERIFICATION_FRONTEND_PATH_TEMPLATE",
    "/verify/{code}",
).strip() or "/verify/{code}"
