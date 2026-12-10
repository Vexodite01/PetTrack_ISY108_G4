"""
Initialise (or upgrade) the PetTrack PostgreSQL database. Safe to run again.

    python scripts/init_db.py

What it does, using an ADMIN login (e.g. the "postgres" superuser):
  1. creates the application login role (DB_USER) if it does not exist,
  2. creates the database (DB_NAME) if it does not exist,
  3. applies database/schema.sql once (recorded in schema_migrations),
  4. applies any new files in database/migrations/ in name order (each once, each in its
     own transaction: a failing migration is rolled back completely),
  5. grants the application role only the privileges it needs.

It never drops, truncates or reseeds anything. If it finds tables from an older
PetTrack version without migration records, it stops and explains what to do.

Options:
  --skip-create   the role and database were already created (e.g. in pgAdmin)
  --admin-user    admin login name (default: DB_ADMIN_USER or "postgres")
"""
import argparse
import getpass
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402

from config import Config, connection_kwargs  # noqa: E402

BUSINESS_TABLES = [
    "users", "suppliers", "products", "sales", "sale_items", "purchase_orders", "purchase_order_items",
    "deliveries", "delivery_inspections", "defect_logs",
]
APPEND_ONLY_TABLES = ["stock_movements", "po_status_history", "defect_followups", "audit_log"]
READ_ONLY_TABLES = ["product_categories", "schema_migrations", "v_stock_reconciliation"]


def admin_connect(dbname, user, password, autocommit=False):
    # Same host, port and SSL settings as the application (see .env), but with the admin login.
    return psycopg.connect(**connection_kwargs(Config, dbname=dbname, user=user, password=password, connect_timeout=10),
                           autocommit=autocommit)


def fmt(conn, template, *values):
    """Build DDL safely with PostgreSQL's format(): %I = identifier, %L = literal."""
    return conn.execute("SELECT format(%s::text" + ", %s::text" * len(values) + ") AS sql", (template, *values)).fetchone()[0]


def ensure_role_and_database(admin_user, admin_password):
    with admin_connect("postgres", admin_user, admin_password, autocommit=True) as conn:
        if Config.DB_USER != admin_user:
            exists = conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (Config.DB_USER,)).fetchone()
            if exists:
                print(f"  role {Config.DB_USER!r} already exists (password left unchanged)")
            else:
                if not Config.DB_PASSWORD:
                    sys.exit("DB_PASSWORD is empty in .env - set a password for the application role first.")
                conn.execute(fmt(conn, "CREATE ROLE %I LOGIN PASSWORD %L NOSUPERUSER NOCREATEDB NOCREATEROLE",
                                 Config.DB_USER, Config.DB_PASSWORD))
                print(f"  created login role {Config.DB_USER!r}")
        exists = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (Config.DB_NAME,)).fetchone()
        if exists:
            print(f"  database {Config.DB_NAME!r} already exists")
        else:
            conn.execute(fmt(conn, "CREATE DATABASE %I ENCODING 'UTF8' TEMPLATE template0", Config.DB_NAME))
            print(f"  created database {Config.DB_NAME!r}")


def apply_schema(conn):
    has_migrations = conn.execute("SELECT to_regclass('public.schema_migrations') IS NOT NULL AS ok").fetchone()[0]
    if not has_migrations:
        legacy = conn.execute("SELECT to_regclass('public.products') IS NOT NULL AS ok").fetchone()[0]
        if legacy:
            sys.exit(
                "\nThis database already contains PetTrack tables but no migration records (probably the\n"
                "old V3.1 schema). Nothing was changed. Use a new, empty database name in .env, or follow\n"
                "'Migrating existing data' in README.md.\n")
        sql = (ROOT / "database" / "schema.sql").read_text(encoding="utf-8")
        conn.execute(sql)                      # no parameters -> sent as one script
        conn.execute("INSERT INTO schema_migrations (version, description) VALUES (%s, %s)",
                     ("0001_baseline", "PetTrack V5 baseline schema"))
        conn.commit()
        print("  applied database/schema.sql (0001_baseline)")
    else:
        print("  baseline schema already applied")

    applied = {r[0] for r in conn.execute("SELECT version FROM schema_migrations").fetchall()}
    for path in sorted((ROOT / "database" / "migrations").glob("*.sql")):
        version = path.stem
        if version in applied:
            continue
        try:
            conn.execute(path.read_text(encoding="utf-8"))
            conn.execute("INSERT INTO schema_migrations (version, description) VALUES (%s, %s)",
                         (version, f"migration {path.name}"))
            conn.commit()
            print(f"  applied migration {path.name}")
        except Exception:
            conn.rollback()
            print(f"  migration {path.name} FAILED - rolled back, database unchanged by this file")
            raise


def grant_privileges(conn, admin_user):
    app = Config.DB_USER
    if app == admin_user:
        print("  application uses the admin login - skipping grants (not recommended for normal use)")
        return
    statements = [
        fmt(conn, "GRANT CONNECT ON DATABASE %I TO %I", Config.DB_NAME, app),
        fmt(conn, "GRANT USAGE ON SCHEMA public TO %I", app),
        fmt(conn, "REVOKE CREATE ON SCHEMA public FROM PUBLIC"),
        fmt(conn, "GRANT SELECT, INSERT, UPDATE ON " + ", ".join(BUSINESS_TABLES) + " TO %I", app),
        fmt(conn, "GRANT SELECT, INSERT ON " + ", ".join(APPEND_ONLY_TABLES) + " TO %I", app),
        fmt(conn, "GRANT SELECT, INSERT, DELETE ON login_attempts TO %I", app),
        fmt(conn, "GRANT SELECT ON " + ", ".join(READ_ONLY_TABLES) + " TO %I", app),
        fmt(conn, "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO %I", app),
    ]
    for sql in statements:
        conn.execute(sql)
    conn.commit()
    print(f"  granted least-privilege access to {app!r} (no DELETE on business tables, ledger is insert-only)")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--skip-create", action="store_true")
    parser.add_argument("--admin-user", default=os.environ.get("DB_ADMIN_USER", "postgres"))
    args = parser.parse_args()
    admin_password = os.environ.get("DB_ADMIN_PASSWORD")
    if admin_password is None:
        admin_password = getpass.getpass(f"PostgreSQL password for admin user {args.admin_user!r}: ")

    print(f"PetTrack database setup -> {Config.DB_HOST}:{Config.DB_PORT}/{Config.DB_NAME}")
    try:
        if not args.skip_create:
            ensure_role_and_database(args.admin_user, admin_password)
        with admin_connect(Config.DB_NAME, args.admin_user, admin_password) as conn:
            apply_schema(conn)
            grant_privileges(conn, args.admin_user)
    except psycopg.OperationalError as exc:
        sys.exit(f"\nCould not connect to PostgreSQL: {exc}\nCheck that PostgreSQL is running and the admin password is correct.")
    print("Done. Next: python scripts/manage.py create-owner   (or seed-demo for demonstration data)")


if __name__ == "__main__":
    main()
