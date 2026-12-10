"""
Application configuration.

All secrets and connection details come from environment variables (usually
stored in a local .env file, see .env.example). Nothing secret is hard-coded.

V5.1: the same settings work for the shop computer and for a hosted server:
* DB_SSLMODE / DB_SSLROOTCERT for hosted PostgreSQL that requires SSL,
* DATABASE_URL (optional) for hosts that hand out a single connection URL,
* APP_ENV=production switches on secure cookies and refuses weak settings,
* TRUST_PROXY_HOPS when PetTrack runs behind the hosting provider's HTTPS proxy.
"""
import os
import secrets
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _bool(name, default=False):
    value = os.environ.get(name)
    if value is None or value.strip() == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(name, default):
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def _database_url():
    """Split an optional DATABASE_URL (postgresql://user:pass@host:port/dbname?sslmode=require) into parts."""
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        return {}
    parsed = urlparse(url)
    if parsed.scheme not in ("postgres", "postgresql"):
        return {}
    query = parse_qs(parsed.query)
    parts = {
        "DB_HOST": parsed.hostname,
        "DB_PORT": parsed.port,
        "DB_NAME": unquote(parsed.path.lstrip("/")) or None,
        "DB_USER": unquote(parsed.username) if parsed.username else None,
        "DB_PASSWORD": unquote(parsed.password) if parsed.password else None,
        "DB_SSLMODE": (query.get("sslmode") or [None])[0],
    }
    return {k: v for k, v in parts.items() if v not in (None, "")}


_URL = _database_url()
APP_ENV = os.environ.get("APP_ENV", "development").strip().lower() or "development"
IS_PRODUCTION = APP_ENV == "production"


def _db(name, default):
    """Explicit DB_* variables win over DATABASE_URL, which wins over the local default."""
    value = os.environ.get(name)
    if value not in (None, ""):
        return value
    return _URL.get(name, default)


class Config:
    APP_ENV = APP_ENV
    IS_PRODUCTION = IS_PRODUCTION

    # --- Flask -------------------------------------------------------------
    SECRET_KEY = os.environ.get("SECRET_KEY")
    MAX_CONTENT_LENGTH = 1 * 1024 * 1024          # 1 MB request bodies are plenty
    JSON_SORT_KEYS = False
    DEBUG = False                                  # never enabled by configuration (see README)
    PREFERRED_URL_SCHEME = "https" if IS_PRODUCTION else "http"

    # --- PostgreSQL (application role, NOT the superuser) ------------------
    DB_HOST = _db("DB_HOST", "localhost")
    DB_PORT = int(_db("DB_PORT", 5432))
    DB_NAME = _db("DB_NAME", "pettrack_db")
    DB_USER = _db("DB_USER", "pettrack_app")
    DB_PASSWORD = _db("DB_PASSWORD", "")
    # disable | allow | prefer | require | verify-ca | verify-full (libpq names). Empty = libpq default (prefer).
    DB_SSLMODE = _db("DB_SSLMODE", "") or None
    DB_SSLROOTCERT = os.environ.get("DB_SSLROOTCERT") or None
    DB_CONNECT_TIMEOUT = _int("DB_CONNECT_TIMEOUT", 5)

    # --- Sessions ------------------------------------------------------------
    SESSION_COOKIE_NAME = "pettrack_session"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    # Off for http://localhost; on by default in production (HTTPS). Override with SESSION_COOKIE_SECURE.
    SESSION_COOKIE_SECURE = _bool("SESSION_COOKIE_SECURE", IS_PRODUCTION)
    IDLE_TIMEOUT_MINUTES = _int("IDLE_TIMEOUT_MINUTES", 30)     # without "Remember me"
    REMEMBER_ME_DAYS = _int("REMEMBER_ME_DAYS", 7)              # with "Remember me"
    PERMANENT_SESSION_LIFETIME = timedelta(days=REMEMBER_ME_DAYS)

    # --- Reverse proxy ---------------------------------------------------------
    # Number of trusted proxies in front of PetTrack (0 = none, e.g. on the shop computer).
    # Only set this when the hosting provider documents its proxy, otherwise clients could fake their IP.
    TRUST_PROXY_HOPS = _int("TRUST_PROXY_HOPS", 0)

    # --- Sign-in throttling ------------------------------------------------
    LOGIN_MAX_FAILURES = _int("LOGIN_MAX_FAILURES", 5)
    LOGIN_LOCK_MINUTES = _int("LOGIN_LOCK_MINUTES", 15)

    # --- Localisation --------------------------------------------------------
    APP_TIMEZONE = "Asia/Manila"
    SHOP_NAME = "Sam’s Pet Corner"

    TESTING = False


def connection_kwargs(cfg, **override):
    """Keyword arguments for psycopg.connect() built from a config object or mapping (shared by app and scripts)."""
    get = cfg.get if isinstance(cfg, dict) else (lambda k, d=None: getattr(cfg, k, d))
    kwargs = {
        "host": get("DB_HOST"), "port": get("DB_PORT"), "dbname": get("DB_NAME"),
        "user": get("DB_USER"), "password": get("DB_PASSWORD"),
        "connect_timeout": get("DB_CONNECT_TIMEOUT", 5),
    }
    if get("DB_SSLMODE"):
        kwargs["sslmode"] = get("DB_SSLMODE")
    if get("DB_SSLROOTCERT"):
        kwargs["sslrootcert"] = get("DB_SSLROOTCERT")
    kwargs.update(override)
    return kwargs


class TestConfig(Config):
    TESTING = True
    SECRET_KEY = secrets.token_hex(32)            # fresh random key for every test run
    DB_NAME = os.environ.get("TEST_DB_NAME", "pettrack_test")
    DB_USER = os.environ.get("TEST_DB_USER", os.environ.get("DB_USER", "pettrack_app"))
    DB_PASSWORD = os.environ.get("TEST_DB_PASSWORD", os.environ.get("DB_PASSWORD", ""))
    SESSION_COOKIE_SECURE = False
