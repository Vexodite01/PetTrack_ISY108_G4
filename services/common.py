"""Shared helpers: user-facing errors, Philippine dates, validation and auditing."""
import uuid
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from psycopg.types.json import Jsonb

MANILA = ZoneInfo("Asia/Manila")


# --------------------------------------------------------------------------- errors

class AppError(Exception):
    """An error whose message is safe to show to shop staff."""

    status = 400

    def __init__(self, message, fields=None, status=None):
        super().__init__(message)
        self.message = message
        self.fields = fields or {}
        if status:
            self.status = status


class ValidationError(AppError):
    status = 422


class NotFound(AppError):
    status = 404


class Forbidden(AppError):
    status = 403


class Conflict(AppError):
    """The record changed or was already processed (e.g. a second confirm click)."""

    status = 409


# --------------------------------------------------------------------------- dates

def now_utc():
    return datetime.now(timezone.utc)


def today_manila():
    return datetime.now(MANILA).date()


def to_manila(value):
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(MANILA)


def iso_manila(value):
    """ISO string in Philippine time, e.g. 2026-12-09T18:27:00+08:00 (for JSON)."""
    v = to_manila(value)
    return v.isoformat(timespec="seconds") if v else None


def parse_date(value, field, errors, required=True):
    if value in (None, ""):
        if required:
            errors[field] = "Choose a date."
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        errors[field] = "Enter a valid date."
        return None


# --------------------------------------------------------------------------- numbers

def parse_int(value, field, errors, minimum=None, maximum=None, required=True, label="a whole number"):
    if value in (None, ""):
        if required:
            errors[field] = f"Enter {label}."
        return None
    if isinstance(value, bool):
        errors[field] = f"Enter {label}."
        return None
    try:
        if isinstance(value, float) and not value.is_integer():
            raise ValueError
        number = int(str(value).strip())
    except (TypeError, ValueError):
        errors[field] = f"Enter {label}."
        return None
    if minimum is not None and number < minimum:
        errors[field] = f"Enter a whole number of {minimum} or more."
        return None
    if maximum is not None and number > maximum:
        errors[field] = f"Enter a whole number no greater than {maximum}."
        return None
    return number


def parse_money(value, field, errors, required=True):
    if value in (None, ""):
        if required:
            errors[field] = "Enter an amount in pesos."
        return None
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        errors[field] = "Enter a valid amount in pesos."
        return None
    if not amount.is_finite() or amount < 0:
        errors[field] = "Enter an amount of 0 or more."
        return None
    if amount > Decimal("9999999999.99"):
        errors[field] = "That amount is too large."
        return None
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def parse_text(value, field, errors, max_len, required=False, label="this field"):
    text = (value or "").strip() if isinstance(value, str) else ("" if value is None else str(value).strip())
    if required and not text:
        errors[field] = f"Enter {label}."
        return None
    if len(text) > max_len:
        errors[field] = f"Keep this under {max_len} characters."
        return None
    return text or None


def parse_request_id(value):
    """Client-generated UUID used to make a submission idempotent (double clicks, retries)."""
    if not value:
        return None
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def money_str(value):
    return f"{Decimal(value or 0):.2f}"


# --------------------------------------------------------------------------- audit

def audit(conn, user, action, entity_type, entity_id=None, details=None, ip=None):
    """Record an important action. Never pass passwords, hashes or session secrets here."""
    conn.execute(
        """INSERT INTO audit_log (actor_user_id, action, entity_type, entity_id, details, ip_address)
           VALUES (%s, %s, %s, %s, %s, %s)""",
        (user["user_id"] if user else None, action, entity_type,
         None if entity_id is None else str(entity_id), Jsonb(details or {}), ip),
    )
