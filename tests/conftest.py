"""
Shared pytest fixtures.

The tests run against a REAL PostgreSQL database that is created only for testing
(default name `pettrack_test`, which must end in `_test`). It is dropped and recreated
at the start of each test session, so never point TEST_DB_NAME at real shop data.

Required environment (usually in .env):
    DB_ADMIN_USER / DB_ADMIN_PASSWORD   admin login used to (re)create the test database
    DB_USER / DB_PASSWORD               the restricted application login (created by init_db.py)
Optional: TEST_DB_NAME, TEST_DB_USER, TEST_DB_PASSWORD.

If PostgreSQL cannot be reached the whole suite is SKIPPED (reported as skipped, not passed).
"""
import importlib.util
import os
import sys
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("TEST_DB_NAME", "pettrack_test")

import psycopg  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

import config  # noqa: E402
from config import TestConfig  # noqa: E402

ADMIN_USER = os.environ.get("DB_ADMIN_USER", "postgres")
ADMIN_PASSWORD = os.environ.get("DB_ADMIN_PASSWORD", "")
OWNER_EMAIL, OWNER_PW = "owner@pettrack.example", "OwnerTest2026"
STAFF_EMAIL, STAFF_PW = "staff@pettrack.example", "StaffTest2026"
OWNER_USERNAME, STAFF_USERNAME = "testowner", "teststaff"          # V5.1 sign-in names
KEEP_TABLES = {"product_categories", "schema_migrations"}


def _load_init_db():
    spec = importlib.util.spec_from_file_location("pettrack_init_db", ROOT / "scripts" / "init_db.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def admin_conn(dbname, autocommit=True):
    return psycopg.connect(host=TestConfig.DB_HOST, port=TestConfig.DB_PORT, dbname=dbname, user=ADMIN_USER,
                           password=ADMIN_PASSWORD, autocommit=autocommit, row_factory=dict_row, connect_timeout=5)


@pytest.fixture(scope="session")
def database():
    name = TestConfig.DB_NAME
    if not name.endswith("_test"):
        pytest.exit(f"TEST_DB_NAME must end in _test (got {name!r}); refusing to drop it.", returncode=2)
    try:
        conn = admin_conn("postgres")
    except psycopg.OperationalError as exc:
        pytest.skip(f"PostgreSQL admin connection unavailable: {exc}")
    with conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        conn.execute(f'CREATE DATABASE "{name}" ENCODING \'UTF8\' TEMPLATE template0')
        if not conn.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (TestConfig.DB_USER,)).fetchone():
            pytest.skip(f"Application role {TestConfig.DB_USER!r} does not exist; run scripts/init_db.py first.")

    init_db = _load_init_db()
    saved = (config.Config.DB_NAME, config.Config.DB_USER)
    config.Config.DB_NAME, config.Config.DB_USER = name, TestConfig.DB_USER
    try:
        with psycopg.connect(host=TestConfig.DB_HOST, port=TestConfig.DB_PORT, dbname=name, user=ADMIN_USER,
                             password=ADMIN_PASSWORD) as c:
            init_db.apply_schema(c)
            init_db.grant_privileges(c, ADMIN_USER)
    finally:
        config.Config.DB_NAME, config.Config.DB_USER = saved
    yield name


@pytest.fixture()
def admin(database):
    """Admin connection to the test database (for setup and for checking results directly)."""
    conn = admin_conn(database)
    yield conn
    conn.close()


@pytest.fixture(autouse=True)
def clean_db(request, database):
    """Empty every business table (keeping reference categories) before each test."""
    if "no_db" in request.keywords:
        yield
        return
    with admin_conn(database) as conn:
        tables = [r["tablename"] for r in conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public'").fetchall() if r["tablename"] not in KEEP_TABLES]
        conn.execute("TRUNCATE " + ", ".join(f'"{t}"' for t in tables) + " RESTART IDENTITY CASCADE")
        for seq in conn.execute("SELECT sequencename FROM pg_sequences WHERE schemaname = 'public'").fetchall():
            conn.execute(f'ALTER SEQUENCE "{seq["sequencename"]}" RESTART')
    yield


@pytest.fixture()
def app(database):
    from app import create_app
    application = create_app(TestConfig)
    application.config.update(TESTING=True)
    return application


class ApiClient:
    """Flask test client that signs in and sends the CSRF token like the browser does."""

    def __init__(self, flask_client):
        self.c = flask_client

    def csrf(self):
        self.c.get("/login")              # any request issues the session's CSRF token
        with self.c.session_transaction() as s:
            return s.get("csrf_token", "")

    def login(self, username, password, remember=False, field="username"):
        """Sign in like the login form does. `username` may also be an email address (both are accepted)."""
        token = self.csrf()
        data = {field: username, "password": password, "csrf_token": token}
        if remember:
            data["remember"] = "on"
        return self.c.post("/login", data=data)

    def _token(self):
        with self.c.session_transaction() as s:
            return s.get("csrf_token", "")

    def get(self, url, **kw):
        return self.c.get(url, **kw)

    def post(self, url, json=None, **kw):
        headers = {"X-CSRFToken": self._token(), "Accept": "application/json", **kw.pop("headers", {})}
        return self.c.post(url, json=json if json is not None else {}, headers=headers, **kw)

    def patch(self, url, json=None):
        return self.c.patch(url, json=json or {}, headers={"X-CSRFToken": self._token(), "Accept": "application/json"})


@pytest.fixture()
def users(admin):
    from services.auth import hash_password
    rows = {}
    for key, name, username, email, pw, role in (
            ("owner", "Test Owner", OWNER_USERNAME, OWNER_EMAIL, OWNER_PW, "Owner"),
            ("staff", "Test Staff", STAFF_USERNAME, STAFF_EMAIL, STAFF_PW, "Staff")):
        rows[key] = admin.execute(
            """INSERT INTO users (full_name, username, email, password_hash, role) VALUES (%s, %s, %s, %s, %s)
               RETURNING *""",
            (name, username, email, hash_password(pw), role)).fetchone()
    return rows


@pytest.fixture()
def catalog(admin, users):
    """One supplier and three products with opening balances recorded in the ledger."""
    owner = users["owner"]["user_id"]
    sup = admin.execute(
        """INSERT INTO suppliers (supplier_name, contact_person, email)
           VALUES ('Test Supplier Trading', 'Test Contact', 'orders@supplier.example') RETURNING *""").fetchone()
    products = {}
    for sku, name, cat, cost, price, qty, minimum in (
            ("DOG-001", "Test Dog Food 5kg", "Dog food", "650.00", "850.00", 20, 10),
            ("CAT-001", "Test Cat Food Can", "Cat food", "40.00", "65.00", 5, 10),
            ("BRD-001", "Test Bird Seed 1kg", "Bird supplies", "120.00", "180.00", 0, 5)):
        p = admin.execute(
            """INSERT INTO products (sku, product_name, category, supplier_id, unit_cost, unit_price, quantity_in_stock,
                                     minimum_stock, critical_threshold, created_by, updated_by)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *""",
            (sku, name, cat, sup["supplier_id"], Decimal(cost), Decimal(price), qty, minimum, 2, owner, owner)).fetchone()
        if qty:
            admin.execute(
                """INSERT INTO stock_movements (product_id, movement_type, quantity_change, balance_after,
                                                reference_code, created_by)
                   VALUES (%s, 'Opening balance', %s, %s, %s, %s)""",
                (p["product_id"], qty, qty, sku, owner))
        products[sku] = p
    return {"supplier": sup, "products": products}


@pytest.fixture()
def owner(app, users):
    client = ApiClient(app.test_client())
    assert client.login(OWNER_USERNAME, OWNER_PW).status_code == 302
    return client


@pytest.fixture()
def staff(app, users):
    client = ApiClient(app.test_client())
    assert client.login(STAFF_USERNAME, STAFF_PW).status_code == 302
    return client


@pytest.fixture()
def anon(app):
    return ApiClient(app.test_client())


def stock(admin, sku):
    return admin.execute("SELECT quantity_in_stock FROM products WHERE sku = %s", (sku,)).fetchone()["quantity_in_stock"]


def reconciled(admin):
    return admin.execute("SELECT COUNT(*) AS n FROM v_stock_reconciliation WHERE difference <> 0").fetchone()["n"] == 0


def pytest_configure(config):
    config.addinivalue_line("markers", "no_db: test does not need the database cleaned")
    config.addinivalue_line("markers", "browser: end-to-end test in a real browser (Playwright)")
