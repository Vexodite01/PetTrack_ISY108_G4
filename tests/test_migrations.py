"""Upgrading an existing V5 database to V5.1 (non-destructive migrations) and fresh installation.

Uses a separate scratch database (default `pettrack_migration_test`) so the shared test database
and the shop database are never touched. Marked no_db: it does its own setup.
"""
import importlib.util
import os
import shutil
from pathlib import Path

import psycopg
import pytest
from psycopg.rows import dict_row

import config
from conftest import ADMIN_PASSWORD, ADMIN_USER, admin_conn
from config import TestConfig

ROOT = Path(__file__).resolve().parent.parent
NAME = os.environ.get("MIGRATION_TEST_DB_NAME", "pettrack_migration_test")
pytestmark = pytest.mark.no_db


def _init_db_module(root=ROOT):
    spec = importlib.util.spec_from_file_location("pettrack_init_db_migr", ROOT / "scripts" / "init_db.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.ROOT = root
    return module


@pytest.fixture()
def scratch(database):
    assert NAME.endswith("_test")
    with admin_conn("postgres") as c:
        c.execute(f'DROP DATABASE IF EXISTS "{NAME}" WITH (FORCE)')
        c.execute(f'CREATE DATABASE "{NAME}" ENCODING \'UTF8\' TEMPLATE template0')
    # autocommit: the checks below must not hold locks while init_db applies the migrations
    conn = psycopg.connect(host=TestConfig.DB_HOST, port=TestConfig.DB_PORT, dbname=NAME, user=ADMIN_USER,
                           password=ADMIN_PASSWORD, row_factory=dict_row, autocommit=True)
    saved = config.Config.DB_NAME
    config.Config.DB_NAME = NAME
    yield conn
    config.Config.DB_NAME = saved
    conn.close()
    with admin_conn("postgres") as c:
        c.execute(f'DROP DATABASE IF EXISTS "{NAME}" WITH (FORCE)')


def _apply(init_db):
    """Run init_db.apply_schema on its own connection, like scripts/init_db.py does (tuple rows)."""
    with psycopg.connect(host=TestConfig.DB_HOST, port=TestConfig.DB_PORT, dbname=NAME, user=ADMIN_USER,
                         password=ADMIN_PASSWORD) as raw:
        init_db.apply_schema(raw)


def _v5_database(conn):
    """Exactly what a V5 installation has: the baseline schema only, plus business records."""
    conn.execute((ROOT / "database" / "schema.sql").read_text(encoding="utf-8"))
    conn.execute("INSERT INTO schema_migrations (version, description) VALUES ('0001_baseline', 'PetTrack V5 baseline schema')")
    people = [("Samantha Reyes", "owner@pettrack.example", "Owner", "hash-owner"),
              ("Miguel Dela Cruz", "staff@pettrack.example", "Staff", "hash-staff"),
              ("Paolo Villanueva", "paolo.villanueva@pettrack.example", "Staff", "hash-p1"),
              ("Paolo Santos", "paolo.santos@pettrack.example", "Staff", "hash-p2"),
              ("Paolo Villanueva", "paolo.v2@pettrack.example", "Staff", "hash-p3"),
              ("Ñiña Peña", "nina@pettrack.example", "Staff", "hash-n"),
              ("Al", "al@pettrack.example", "Staff", "hash-a"),
              ("   ", "blank.name@pettrack.example", "Staff", "hash-b")]
    for name, email, role, pw in people:
        if not name.strip():
            name = "X"            # V5 requires a non-blank name; keep a 1-letter one to test short names
        conn.execute("INSERT INTO users (full_name, email, password_hash, role) VALUES (%s, %s, %s, %s)",
                     (name, email, pw, role))
    conn.execute("INSERT INTO suppliers (supplier_name) VALUES ('Old Supplier')")
    conn.execute("""INSERT INTO products (sku, product_name, category, supplier_id, unit_cost, unit_price, quantity_in_stock,
                                          created_by) VALUES ('DOG-001', 'Dog Food', 'Dog food', 1, 100, 150, 12, 1)""")
    conn.execute("""INSERT INTO stock_movements (product_id, movement_type, quantity_change, balance_after, created_by)
                    VALUES (1, 'Opening balance', 12, 12, 1)""")
    conn.execute("""INSERT INTO defect_logs (source, product_id, issue_type, quantity, unit_cost, incident_date,
                                             stock_deducted, logged_by) VALUES ('Existing inventory', 1, 'Broken', 1, 100,
                                             CURRENT_DATE, TRUE, 2)""")
    conn.commit()


def test_upgrade_existing_v5_database_preserves_everything(scratch):
    _v5_database(scratch)
    before = scratch.execute("SELECT user_id, full_name, email, password_hash, role, account_status FROM users ORDER BY user_id").fetchall()
    stock_before = scratch.execute("SELECT sku, quantity_in_stock FROM products").fetchall()

    init_db = _init_db_module()
    _apply(init_db)

    after = scratch.execute("SELECT user_id, full_name, email, password_hash, role, account_status, username FROM users ORDER BY user_id").fetchall()
    assert [{k: v for k, v in r.items() if k != "username"} for r in after] == before      # nothing else changed
    names = [r["username"] for r in after]
    # requested demo names, first name, first.last on a clash, accents removed, short names get the user id
    assert names == ["sam", "miguel", "paolo", "paolo.santos", "paolo.villanueva", "nina", "al7", "user8"]
    assert len(set(names)) == len(names) and all(3 <= len(n) <= 30 for n in names)
    assert scratch.execute("SELECT sku, quantity_in_stock FROM products").fetchall() == stock_before
    assert scratch.execute("SELECT COUNT(*) AS n FROM v_stock_reconciliation WHERE difference <> 0").fetchone()["n"] == 0
    assert scratch.execute("SELECT issue_type, issue_other FROM defect_logs").fetchone() == {"issue_type": "Broken", "issue_other": None}
    versions = [r["version"] for r in scratch.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()]
    assert versions == ["0001_baseline", "0002_usernames", "0003_incident_other_issue_type", "0004_profile_photos"]

    _apply(init_db)                                                                        # running again is safe
    assert scratch.execute("SELECT COUNT(*) AS n FROM schema_migrations").fetchone()["n"] == 4
    assert [r["username"] for r in scratch.execute("SELECT username FROM users ORDER BY user_id").fetchall()] == names


def test_failed_migration_is_rolled_back(scratch, tmp_path):
    _v5_database(scratch)
    fake_root = tmp_path / "project"
    shutil.copytree(ROOT / "database", fake_root / "database")
    (fake_root / "database" / "migrations" / "0099_broken.sql").write_text(
        "CREATE TABLE should_not_exist (id int);\nALTER TABLE users ADD COLUMN surprise int;\nSELECT 1/0;\n", encoding="utf-8")
    init_db = _init_db_module(fake_root)
    with pytest.raises(psycopg.Error):
        _apply(init_db)
    assert scratch.execute("SELECT to_regclass('public.should_not_exist') IS NULL AS gone").fetchone()["gone"]
    cols = {r["column_name"] for r in scratch.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name = 'users'").fetchall()}
    assert "surprise" not in cols and "username" in cols                                  # earlier migrations kept
    versions = {r["version"] for r in scratch.execute("SELECT version FROM schema_migrations").fetchall()}
    assert "0099_broken" not in versions and "0002_usernames" in versions


def test_fresh_installation_gets_latest_schema(scratch):
    init_db = _init_db_module()
    _apply(init_db)
    cols = {(r["table_name"], r["column_name"], r["is_nullable"]) for r in scratch.execute(
        """SELECT table_name, column_name, is_nullable FROM information_schema.columns
           WHERE table_name IN ('users', 'defect_logs')""").fetchall()}
    assert ("users", "profile_photo", "YES") in cols
    assert ("users", "username", "NO") in cols and ("defect_logs", "issue_other", "YES") in cols
    constraints = {r["conname"] for r in scratch.execute("SELECT conname FROM pg_constraint").fetchall()}
    assert {"uq_users_username", "chk_users_username", "chk_defect_other", "chk_defect_type"} <= constraints


def test_upgrade_v51_database_preserves_accounts_and_inventory(scratch, tmp_path):
    _v5_database(scratch)
    old_root = tmp_path / "v51"
    shutil.copytree(ROOT / "database", old_root / "database")
    (old_root / "database" / "migrations" / "0004_profile_photos.sql").unlink()
    _apply(_init_db_module(old_root))

    people = scratch.execute("SELECT * FROM users ORDER BY user_id").fetchall()
    movements = scratch.execute("SELECT * FROM stock_movements ORDER BY movement_id").fetchall()
    init_db = _init_db_module()
    _apply(init_db)
    _apply(init_db)

    assert scratch.execute("SELECT * FROM users ORDER BY user_id").fetchall() == [
        dict(row, profile_photo=None) for row in people
    ]
    assert scratch.execute("SELECT * FROM stock_movements ORDER BY movement_id").fetchall() == movements
    assert scratch.execute(
        "SELECT COUNT(*) AS n FROM schema_migrations WHERE version = '0004_profile_photos'"
    ).fetchone()["n"] == 1
