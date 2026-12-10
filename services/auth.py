"""
Authentication and account management.

* Passwords are hashed with Werkzeug (scrypt) before they reach the database.
* Roles are read from the users table on every request; the browser never decides a role.
* Sessions are signed cookies carrying user_id + session_version. Changing a password,
  disabling an account or resetting a password bumps session_version, which signs
  out that user's other sessions immediately.
* V5.1: people sign in with their USERNAME (e.g. "sam"). The email address is still accepted
  (backward compatible) and kept for account administration and recovery.
* Sign-in is throttled per ACCOUNT and per IP address (login_attempts table). Attempts are
  recorded under the account's email whether the person typed the username or the email,
  so switching between the two cannot reset the failure count.
"""
import re
import secrets
import string
import unicodedata
from datetime import datetime, timedelta, timezone

from flask import current_app, session
from psycopg import errors as pg_errors
from werkzeug.security import check_password_hash, generate_password_hash

from .common import AppError, Conflict, NotFound, ValidationError, audit, parse_text

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
# Same rule as the database CHECK chk_users_username (migration 0002).
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{2,29}$")
USERNAME_HELP = "Use 3–30 lowercase letters, numbers, dots, dashes or underscores."
# Hash of a random string, used so a login for an unknown account takes as long as a real one.
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))
UNUSABLE_PASSWORD = "!"          # never matches any password (used for demo historical accounts)


class TooManyAttempts(AppError):
    status = 429


# --------------------------------------------------------------------------- passwords

def password_problems(password, email=None, username=None):
    if not password:
        return "Create a password."
    if len(password) < 10:
        return "Use at least 10 characters."
    if len(password) > 128:
        return "Use 128 characters or fewer."
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        return "Use at least one letter and one number."
    if email and password.lower() == email.lower():
        return "Your password cannot be your email address."
    if username and password.lower() == username.lower():
        return "Your password cannot be your username."
    return None


def hash_password(password):
    return generate_password_hash(password)


def verify_password(password_hash, password):
    if not password_hash or password_hash == UNUSABLE_PASSWORD:
        check_password_hash(_DUMMY_HASH, password or "")
        return False
    return check_password_hash(password_hash, password or "")


def generate_temporary_password():
    alphabet = string.ascii_letters + string.digits
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(12))
        if re.search(r"[A-Za-z]", pw) and re.search(r"\d", pw):
            return pw


def normalise_email(email):
    return (email or "").strip().lower()


def normalise_username(username):
    """Usernames are stored and compared in lowercase without surrounding spaces."""
    return (username or "").strip().lower()


def username_problem(username):
    if not username:
        return "Choose a username."
    if not USERNAME_RE.match(username):
        return USERNAME_HELP
    return None


def _slug(text):
    """'Ñoño Dela Cruz' -> 'nonodelacruz' (ASCII letters and digits only)."""
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", plain.lower())


def suggest_username(conn, full_name, email=None):
    """First available of: first name, first.last, first name + number (same rule as migration 0002)."""
    words = (full_name or "").split()
    first = _slug(words[0]) if words else ""
    last = _slug(words[-1]) if len(words) > 1 else ""
    if not first and email:
        first = _slug(email.split("@")[0])
    first = first[:24] or "user"
    # Candidates that are too short (e.g. "al") are skipped by the USERNAME_RE check below,
    # so "Al Cruz" becomes "al.cruz" and a one-word "Al" becomes "al2".
    candidates = [first]
    if last and last != first:
        candidates.append(f"{first}.{last}"[:30])
    candidates += [f"{first[:27]}{n}" for n in range(2, 1000)]
    taken = {r["username"] for r in conn.execute(
        "SELECT username FROM users WHERE username LIKE %s", (first[:3] + "%",)).fetchall()}
    for candidate in candidates:
        if candidate not in taken and USERNAME_RE.match(candidate):
            return candidate
    return "user" + secrets.token_hex(3)


# --------------------------------------------------------------------------- sign in

def _failures_since_last_success(conn, column, value, window_minutes):
    return conn.execute(
        f"""SELECT COUNT(*)::int AS n FROM login_attempts
            WHERE {column} = %(v)s AND NOT succeeded
              AND attempted_at > NOW() - make_interval(mins => %(w)s)
              AND attempted_at > COALESCE((SELECT MAX(attempted_at) FROM login_attempts
                                           WHERE {column} = %(v)s AND succeeded), '-infinity')""",
        {"v": value, "w": window_minutes},
    ).fetchone()["n"]


def find_login_user(conn, identifier):
    """The account for a sign-in name: an email address if it contains '@', otherwise a username."""
    identifier = (identifier or "").strip().lower()
    if not identifier:
        return None
    column = "email" if "@" in identifier else "username"
    return conn.execute(f"SELECT * FROM users WHERE {column} = %s", (identifier,)).fetchone()


def authenticate(conn, identifier, password, ip):
    """Return the user row if the username (or email) and password are valid; raise a friendly error otherwise."""
    cfg = current_app.config
    identifier = (identifier or "").strip().lower()[:150]
    limit, window = cfg["LOGIN_MAX_FAILURES"], cfg["LOGIN_LOCK_MINUTES"]
    if not identifier or not password:
        raise ValidationError("Enter your username and password.")
    user = find_login_user(conn, identifier)
    # One throttling key per account (its email), whichever name was typed. Unknown names use the typed text.
    key = user["email"] if user else identifier
    if (_failures_since_last_success(conn, "email", key, window) >= limit or
            _failures_since_last_success(conn, "ip_address", ip, window) >= limit * 3):
        raise TooManyAttempts(f"Too many sign-in attempts. Please wait {window} minutes and try again.")

    ok = verify_password(user["password_hash"] if user else None, password)
    conn.execute("INSERT INTO login_attempts (email, ip_address, succeeded) VALUES (%s, %s, %s)",
                 (key, ip, bool(ok and user and user["account_status"] == "Active")))
    conn.commit()
    if not user or not ok:
        raise ValidationError("Incorrect username or password.")
    if user["account_status"] == "Pending":
        raise ValidationError("Your account is waiting for the shop owner’s approval.")
    if user["account_status"] != "Active":
        raise ValidationError("This account is disabled. Please contact the shop owner.")
    return user


def start_session(conn, user, remember, ip=None):
    session.clear()
    now = datetime.now(timezone.utc).timestamp()
    session["user_id"] = user["user_id"]
    session["session_version"] = user["session_version"]
    session["login_at"] = now
    session["last_seen"] = now
    session["csrf_token"] = secrets.token_urlsafe(32)
    session.permanent = bool(remember)     # permanent = cookie survives browser restart (Remember me)
    conn.execute("UPDATE users SET last_login_at = NOW() WHERE user_id = %s", (user["user_id"],))
    audit(conn, user, "auth.login", "user", user["user_id"], {"remember": bool(remember)}, ip)
    conn.commit()


def load_session_user(conn):
    """Return (user, expired_flag) for the current request."""
    uid = session.get("user_id")
    if not uid:
        return None, False
    cfg = current_app.config
    now = datetime.now(timezone.utc).timestamp()
    last_seen = session.get("last_seen", 0)
    login_at = session.get("login_at", 0)
    if session.permanent:
        expired = now - login_at > cfg["REMEMBER_ME_DAYS"] * 86400
    else:
        expired = now - last_seen > cfg["IDLE_TIMEOUT_MINUTES"] * 60
    if expired:
        session.clear()
        return None, True
    user = conn.execute(
        """SELECT user_id, full_name, username, email, role, account_status, must_change_password, session_version, profile_photo IS NOT NULL AS has_photo
           FROM users WHERE user_id = %s""",
        (uid,),
    ).fetchone()
    if not user or user["account_status"] != "Active" or user["session_version"] != session.get("session_version"):
        session.clear()
        return None, True
    if now - last_seen > 60:              # avoid rewriting the cookie on every request
        session["last_seen"] = now
    return user, False


def end_session(conn, user, ip=None):
    if user:
        audit(conn, user, "auth.logout", "user", user["user_id"], {}, ip)
        conn.commit()
    session.clear()


# --------------------------------------------------------------------------- accounts

def _validate_new_account(conn, full_name, email, password, confirm=None, check_confirm=True, username=None,
                          require_username=False):
    errors = {}
    name = parse_text(full_name, "full_name", errors, 100, required=True, label="your full name")
    email = normalise_email(email)
    if not email:
        errors["email"] = "Enter your email address."
    elif not EMAIL_RE.match(email) or len(email) > 150:
        errors["email"] = "Enter a valid email address."
    username = normalise_username(username)
    if not username and name and not require_username:
        username = suggest_username(conn, name, email)        # sensible default from the full name
    problem = username_problem(username)
    if problem:
        errors["username"] = problem
    if password is not None:
        problem = password_problems(password, email, username)
        if problem:
            errors["password"] = problem
        elif check_confirm and password != confirm:
            errors["confirm_password"] = "Passwords do not match."
    return name, email, username, errors


def _duplicate_error(exc):
    """Friendly message for a unique-constraint clash on users (username or email)."""
    if getattr(exc.diag, "constraint_name", None) == "uq_users_username":
        return ValidationError("That username is already taken. Choose another one.",
                               {"username": "This username is already taken."})
    return ValidationError("An account with this email address already exists.",
                           {"email": "This email address is already registered."})


def request_account(conn, full_name, email, password, confirm, ip=None, username=None):
    """Public 'Request access' form. Creates a Pending Staff account with no access until approved."""
    name, email, username, errors = _validate_new_account(conn, full_name, email, password, confirm,
                                                          username=username, require_username=True)
    if errors:
        raise ValidationError(next(iter(errors.values())), errors)
    try:
        user = conn.execute(
            """INSERT INTO users (full_name, username, email, password_hash, role, account_status)
               VALUES (%s, %s, %s, %s, 'Staff', 'Pending') RETURNING user_id, full_name, username, email, role""",
            (name, username, email, hash_password(password)),
        ).fetchone()
    except pg_errors.UniqueViolation as exc:
        raise _duplicate_error(exc)
    audit(conn, None, "account.request", "user", user["user_id"], {"email": email, "username": username}, ip)
    return user


def create_user(conn, actor, full_name, email, role="Staff", password=None, must_change=True, ip=None,
                status="Active", username=None):
    """Owner-created account (or CLI provisioning when actor is None). Username defaults to a suggestion."""
    if role not in ("Owner", "Staff"):
        raise ValidationError("Choose a valid role.")
    temp = password or generate_temporary_password()
    name, email, username, errors = _validate_new_account(conn, full_name, email, temp, check_confirm=False,
                                                          username=username)
    if errors:
        raise ValidationError(next(iter(errors.values())), errors)
    try:
        user = conn.execute(
            """INSERT INTO users (full_name, username, email, password_hash, role, account_status,
                                  must_change_password, created_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               RETURNING user_id, full_name, username, email, role, account_status""",
            (name, username, email, hash_password(temp), role, status, must_change,
             actor["user_id"] if actor else None),
        ).fetchone()
    except pg_errors.UniqueViolation as exc:
        raise _duplicate_error(exc)
    audit(conn, actor, "account.create", "user", user["user_id"],
          {"email": email, "username": username, "role": role}, ip)
    return user, (None if password else temp)


def change_username(conn, actor, user_id, new_username, ip=None):
    """Owner: set or correct an account's username. Passwords and sessions are not affected."""
    username = normalise_username(new_username)
    problem = username_problem(username)
    if problem:
        raise ValidationError(problem, {"username": problem})
    target = _lock_user(conn, user_id)
    if target["username"] == username:
        return target
    try:
        conn.execute("UPDATE users SET username = %s, updated_at = NOW() WHERE user_id = %s", (username, user_id))
    except pg_errors.UniqueViolation as exc:
        raise _duplicate_error(exc)
    audit(conn, actor, "account.change_username", "user", user_id,
          {"from": target["username"], "to": username}, ip)
    return {**target, "username": username}


def _lock_user(conn, user_id):
    row = conn.execute("SELECT * FROM users WHERE user_id = %s FOR UPDATE", (user_id,)).fetchone()
    if not row:
        raise NotFound("That account was not found.")
    return row


def set_account_status(conn, actor, user_id, status, ip=None):
    if status not in ("Active", "Disabled"):
        raise ValidationError("Choose a valid status.")
    target = _lock_user(conn, user_id)
    if target["user_id"] == actor["user_id"]:
        raise Conflict("You cannot change the status of your own account.")
    if target["role"] == "Owner" and status == "Disabled":
        active_owners = conn.execute(
            "SELECT COUNT(*)::int AS n FROM users WHERE role = 'Owner' AND account_status = 'Active'").fetchone()["n"]
        if active_owners <= 1:
            raise Conflict("At least one active Owner account is required.")
    conn.execute(
        """UPDATE users SET account_status = %s, session_version = session_version + 1, updated_at = NOW()
           WHERE user_id = %s""",
        (status, user_id),
    )
    action = {"Active": "account.approve" if target["account_status"] == "Pending" else "account.enable",
              "Disabled": "account.disable"}[status]
    audit(conn, actor, action, "user", user_id,
          {"username": target["username"], "email": target["email"], "from": target["account_status"]}, ip)


def reset_password(conn, actor, user_id, ip=None):
    """Owner-assisted reset: returns a one-time temporary password that must be changed at next sign-in."""
    target = _lock_user(conn, user_id)
    if actor and target["user_id"] == actor["user_id"]:
        raise Conflict("Use Change password for your own account.")
    if actor and target["role"] == "Owner":
        # Owner recovery is a local, physical-access task: python scripts/manage.py reset-password USERNAME
        raise Conflict("Owner passwords are reset on the shop computer with scripts/manage.py reset-password.")
    temp = generate_temporary_password()
    conn.execute(
        """UPDATE users SET password_hash = %s, must_change_password = TRUE, session_version = session_version + 1,
                  updated_at = NOW()
           WHERE user_id = %s""",
        (hash_password(temp), user_id),
    )
    audit(conn, actor, "account.reset_password", "user", user_id, {"username": target["username"]}, ip)
    return temp


def change_password(conn, user, current_password, new_password, confirm, ip=None):
    row = _lock_user(conn, user["user_id"])
    if not verify_password(row["password_hash"], current_password):
        raise ValidationError("Your current password is incorrect.", {"current_password": "Incorrect password."})
    problem = password_problems(new_password, row["email"], row["username"])
    if problem:
        raise ValidationError(problem, {"new_password": problem})
    if new_password != confirm:
        raise ValidationError("Passwords do not match.", {"confirm_password": "Passwords do not match."})
    if verify_password(row["password_hash"], new_password):
        raise ValidationError("Choose a password different from the current one.", {"new_password": "Same as current."})
    updated = conn.execute(
        """UPDATE users SET password_hash = %s, must_change_password = FALSE, session_version = session_version + 1,
                  updated_at = NOW()
           WHERE user_id = %s RETURNING session_version""",
        (hash_password(new_password), user["user_id"]),
    ).fetchone()
    audit(conn, user, "account.change_password", "user", user["user_id"], {}, ip)
    # keep THIS session signed in; other sessions are invalidated by the version bump
    session["session_version"] = updated["session_version"]


def list_accounts(conn):
    return conn.execute(
        """SELECT user_id, full_name, username, email, role, account_status, must_change_password, last_login_at,
                  created_at, profile_photo IS NOT NULL AS has_photo
           FROM users ORDER BY (account_status = 'Pending') DESC, role, full_name"""
    ).fetchall()


def cleanup_login_attempts(conn, days=30):
    conn.execute("DELETE FROM login_attempts WHERE attempted_at < NOW() - make_interval(days => %s)", (days,))


def remember_cutoff():
    return timedelta(days=current_app.config["REMEMBER_ME_DAYS"])
