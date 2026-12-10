"""
!!! DESTRUCTIVE - DEVELOPMENT ONLY !!!

Deletes EVERY table, record and sequence in a PetTrack development database, recreates the
schema and (optionally) loads the fictional demo data again.

    python scripts/reset_dev_db.py --database pettrack_dev [--seed]

Safety rules (all enforced):
  * the database name must be given explicitly AND end in _dev, _test or _demo;
  * it refuses to run when APP_ENV=production;
  * you must type the database name to confirm (no --yes flag for unattended use);
  * a pg_dump backup is offered first.
Never use this on the shop's real database (normally `pettrack_db`).
"""
import argparse
import getpass
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import psycopg  # noqa: E402

from config import Config  # noqa: E402

ALLOWED_SUFFIXES = ("_dev", "_test", "_demo")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--database", required=True, help="development database name (must end in _dev, _test or _demo)")
    ap.add_argument("--seed", action="store_true", help="load the fictional demo data afterwards")
    ap.add_argument("--admin-user", default=os.environ.get("DB_ADMIN_USER", "postgres"))
    args = ap.parse_args()

    name = args.database
    if os.environ.get("APP_ENV", "").lower() == "production":
        sys.exit("Refusing: APP_ENV=production.")
    if not name.endswith(ALLOWED_SUFFIXES):
        sys.exit(f"Refusing: '{name}' does not end in {', '.join(ALLOWED_SUFFIXES)}. This script is for development copies only.")

    print("=" * 70)
    print(f" This will PERMANENTLY DELETE all data in database '{name}' on {Config.DB_HOST}:{Config.DB_PORT}.")
    print("=" * 70)
    if input("Make a backup with pg_dump first? [Y/n] ").strip().lower() != "n":
        out = ROOT / "backups" / f"{name}_before_reset.dump"
        out.parent.mkdir(exist_ok=True)
        env = dict(os.environ, PGPASSWORD=os.environ.get("DB_ADMIN_PASSWORD", ""))
        r = subprocess.run(["pg_dump", "-h", Config.DB_HOST, "-p", str(Config.DB_PORT), "-U", args.admin_user,
                            "-F", "c", "-f", str(out), name], env=env)
        if r.returncode != 0:
            sys.exit("Backup failed; nothing was deleted.")
        print(f"Backup written to {out}")
    if input(f"Type the database name ({name}) to confirm deletion: ").strip() != name:
        sys.exit("Confirmation did not match; nothing was deleted.")

    password = os.environ.get("DB_ADMIN_PASSWORD") or getpass.getpass(f"Password for PostgreSQL user {args.admin_user}: ")
    with psycopg.connect(host=Config.DB_HOST, port=Config.DB_PORT, dbname=name, user=args.admin_user,
                         password=password, autocommit=True) as conn:
        conn.execute("DROP SCHEMA public CASCADE")
        conn.execute("CREATE SCHEMA public")          # init_db.py below re-grants the application role
    print("Schema removed. Recreating ...")
    env = dict(os.environ, DB_NAME=name, DB_ADMIN_PASSWORD=password)
    if subprocess.run([sys.executable, str(ROOT / "scripts" / "init_db.py"), "--skip-create",
                       "--admin-user", args.admin_user], env=env).returncode != 0:
        sys.exit("init_db.py failed.")
    if args.seed:
        subprocess.run([sys.executable, str(ROOT / "scripts" / "manage.py"), "seed-demo"], env=env, check=False)
    print("Reset complete.")


if __name__ == "__main__":
    main()
