"""
PetTrack management commands (run from the project folder with the virtual environment active).

    python scripts/manage.py check                 test the database connection and stock reconciliation
    python scripts/manage.py create-owner          create the first Owner account (prompts for details)
    python scripts/manage.py create-staff          create a Staff account from the command line
    python scripts/manage.py reset-password NAME   local recovery: set a new password (NAME = username or email)
    python scripts/manage.py set-username NAME NEW local recovery: change an account's username
    python scripts/manage.py seed-demo             load the optional fictional demonstration data (not in production)
    python scripts/manage.py backup [FILE]         save a pg_dump backup (needs pg_dump on PATH)

Passwords are typed at a hidden prompt (or taken from DEMO_OWNER_PASSWORD /
DEMO_STAFF_PASSWORD for seed-demo) and are hashed before they are stored.
"""
import argparse
import getpass
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

from config import Config, connection_kwargs  # noqa: E402
from services import auth  # noqa: E402
from services.common import ValidationError  # noqa: E402


def connect():
    try:
        return psycopg.connect(**connection_kwargs(Config, connect_timeout=10), row_factory=dict_row)
    except psycopg.OperationalError as exc:
        sys.exit(f"Could not connect to {Config.DB_NAME} as {Config.DB_USER}: {exc}")


def ask_password(label, email=None, username=None):
    while True:
        pw = getpass.getpass(f"{label}: ")
        problem = auth.password_problems(pw, email, username)
        if problem:
            print(f"  {problem}")
            continue
        if getpass.getpass("Type it again: ") != pw:
            print("  Passwords do not match.")
            continue
        return pw


def cmd_check(_args):
    with connect() as conn:
        version = conn.execute("SELECT version FROM schema_migrations ORDER BY applied_at DESC LIMIT 1").fetchone()
        counts = conn.execute("""SELECT (SELECT COUNT(*) FROM users) AS users, (SELECT COUNT(*) FROM products) AS products,
                                        (SELECT COUNT(*) FROM stock_movements) AS movements""").fetchone()
        bad = conn.execute("SELECT sku, quantity_in_stock, ledger_total FROM v_stock_reconciliation WHERE difference <> 0").fetchall()
    print(f"Connected to {Config.DB_NAME} as {Config.DB_USER}. Latest migration: {version['version'] if version else 'none'}")
    print(f"Users: {counts['users']}  Products: {counts['products']}  Stock movements: {counts['movements']}")
    if bad:
        print("Stock reconciliation PROBLEMS:")
        for row in bad:
            print(f"  {row['sku']}: stock {row['quantity_in_stock']} vs ledger {row['ledger_total']}")
        sys.exit(1)
    print("Stock reconciliation OK: every product's quantity matches its movement ledger.")


def ask_username(conn, name, given=None):
    suggestion = auth.suggest_username(conn, name)
    while True:
        username = auth.normalise_username(given or input(f"Username for signing in [{suggestion}]: ") or suggestion)
        given = None
        problem = auth.username_problem(username)
        if problem:
            print(f"  {problem}")
            continue
        if conn.execute("SELECT 1 FROM users WHERE username = %s", (username,)).fetchone():
            print("  That username is already taken.")
            continue
        return username


def cmd_create_owner(args):
    with connect() as conn:
        existing = conn.execute("SELECT COUNT(*)::int AS n FROM users WHERE role = 'Owner'").fetchone()["n"]
        if existing and not args.additional:
            sys.exit("An Owner account already exists. Use --additional to create another Owner on purpose.")
        name = args.name or input("Owner full name: ").strip()
        username = ask_username(conn, name, args.username)
        email = auth.normalise_email(args.email or input("Owner email address (for account recovery): "))
        password = ask_password("Owner password (10+ characters, letters and numbers)", email, username)
        try:
            user, _ = auth.create_user(conn, None, name, email, role="Owner", password=password, must_change=False,
                                       username=username)
        except ValidationError as exc:
            sys.exit(f"Not created: {exc.message}")
        conn.commit()
    print(f"Owner account created for {user['full_name']}. Sign in with the username: {user['username']}")


def cmd_create_staff(args):
    with connect() as conn:
        name = args.name or input("Staff full name: ").strip()
        username = ask_username(conn, name, args.username)
        email = auth.normalise_email(args.email or input("Staff email address: "))
        try:
            user, temp = auth.create_user(conn, None, name, email, role="Staff", username=username)
        except ValidationError as exc:
            sys.exit(f"Not created: {exc.message}")
        conn.commit()
    print(f"Staff account created for {user['full_name']}. Username: {user['username']}")
    print(f"Temporary password (shown once, must be changed at first sign-in): {temp}")


def _find_account(conn, identifier):
    user = auth.find_login_user(conn, identifier)
    if not user:
        sys.exit("No account with that username or email address.")
    return user


def cmd_reset_password(args):
    with connect() as conn:
        user = _find_account(conn, args.name)
        password = ask_password(f"New password for {user['full_name']} ({user['role']}, username {user['username']})",
                                user["email"], user["username"])
        conn.execute("""UPDATE users SET password_hash = %s, must_change_password = FALSE, account_status = 'Active',
                               session_version = session_version + 1, updated_at = NOW() WHERE user_id = %s""",
                     (auth.hash_password(password), user["user_id"]))
        conn.execute("""INSERT INTO audit_log (actor_user_id, action, entity_type, entity_id, details)
                        VALUES (NULL, 'account.local_recovery', 'user', %s, '{"via": "manage.py"}'::jsonb)""",
                     (str(user["user_id"]),))
        conn.commit()
    print("Password updated. All existing sessions for this account were signed out.")


def cmd_set_username(args):
    with connect() as conn:
        user = _find_account(conn, args.name)
        try:
            auth.change_username(conn, None, user["user_id"], args.new_username)
        except ValidationError as exc:
            sys.exit(f"Not changed: {exc.message}")
        conn.commit()
    print(f"{user['full_name']} now signs in with the username: {auth.normalise_username(args.new_username)}")


def cmd_seed_demo(_args):
    from scripts.seed_demo import DEMO_OWNER, DEMO_STAFF, seed
    if Config.IS_PRODUCTION:
        sys.exit("APP_ENV=production: fictional demonstration data is never loaded into a production database.")
    owner_pw = os.environ.get("DEMO_OWNER_PASSWORD") or ask_password(
        f"Password for the demo Owner ({DEMO_OWNER})", username=DEMO_OWNER)
    staff_pw = os.environ.get("DEMO_STAFF_PASSWORD") or ask_password(
        f"Password for the demo Staff ({DEMO_STAFF})", username=DEMO_STAFF)
    for label, pw, name in (("DEMO_OWNER_PASSWORD", owner_pw, DEMO_OWNER), ("DEMO_STAFF_PASSWORD", staff_pw, DEMO_STAFF)):
        problem = auth.password_problems(pw, username=name)
        if problem:
            sys.exit(f"{label}: {problem}")
    with connect() as conn:
        try:
            result = seed(conn, owner_pw, staff_pw, auth.hash_password)
        except Exception:
            conn.rollback()
            raise
        conn.commit()
    c = result["counts"]
    print("Demonstration data loaded (all names, suppliers and contacts are fictional):")
    print(f"  {c['products']} products, {c['purchase_orders']} purchase orders, {c['deliveries']} deliveries, "
          f"{c['sales']} sales, {c['incidents']} incidents, {c['movements']} stock movements")
    print(f"  Sign in with the username {DEMO_OWNER} (Samantha Reyes, Owner) or {DEMO_STAFF} (Miguel Dela Cruz, Staff).")


def cmd_backup(args):
    pg_dump = shutil.which("pg_dump")
    if not pg_dump:
        sys.exit("pg_dump was not found. Add PostgreSQL's bin folder to PATH (see README, Backup and restore).")
    target = Path(args.file or f"backups/pettrack_{datetime.now():%Y%m%d_%H%M}.dump")
    target.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PGPASSWORD=Config.DB_PASSWORD)
    cmd = [pg_dump, "-h", Config.DB_HOST, "-p", str(Config.DB_PORT), "-U", Config.DB_USER, "-F", "c", "-f", str(target),
           Config.DB_NAME]
    subprocess.run(cmd, check=True, env=env)
    print(f"Backup written to {target}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check").set_defaults(fn=cmd_check)
    p = sub.add_parser("create-owner")
    p.add_argument("--name")
    p.add_argument("--username")
    p.add_argument("--email")
    p.add_argument("--additional", action="store_true")
    p.set_defaults(fn=cmd_create_owner)
    p = sub.add_parser("create-staff")
    p.add_argument("--name")
    p.add_argument("--username")
    p.add_argument("--email")
    p.set_defaults(fn=cmd_create_staff)
    p = sub.add_parser("reset-password")
    p.add_argument("name", help="username or email address")
    p.set_defaults(fn=cmd_reset_password)
    p = sub.add_parser("set-username")
    p.add_argument("name", help="current username or email address")
    p.add_argument("new_username")
    p.set_defaults(fn=cmd_set_username)
    sub.add_parser("seed-demo").set_defaults(fn=cmd_seed_demo)
    p = sub.add_parser("backup")
    p.add_argument("file", nargs="?")
    p.set_defaults(fn=cmd_backup)
    args = parser.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
