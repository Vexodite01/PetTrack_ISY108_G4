"""Schema safety: least-privilege role, history protection, safe re-initialisation."""
import psycopg
import pytest
from psycopg.rows import dict_row

from config import TestConfig


@pytest.fixture()
def app_conn(database):
    conn = psycopg.connect(host=TestConfig.DB_HOST, port=TestConfig.DB_PORT, dbname=database, user=TestConfig.DB_USER,
                           password=TestConfig.DB_PASSWORD, row_factory=dict_row, autocommit=True)
    yield conn
    conn.close()


@pytest.mark.parametrize("sql", [
    "DELETE FROM stock_movements",
    "UPDATE stock_movements SET quantity_change = 1",
    "DELETE FROM products",
    "DELETE FROM audit_log",
    "UPDATE audit_log SET action = 'x'",
    "DROP TABLE products",
    "TRUNCATE sales",
])
def test_app_role_cannot_rewrite_history(app_conn, catalog, sql):
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app_conn.execute(sql)


def test_reconciliation_view_detects_drift(admin, catalog):
    admin.execute("UPDATE products SET quantity_in_stock = quantity_in_stock + 1 WHERE sku = 'DOG-001'")
    rows = admin.execute("SELECT sku, difference FROM v_stock_reconciliation WHERE difference <> 0").fetchall()
    assert [(r["sku"], r["difference"]) for r in rows] == [("DOG-001", 1)]


def test_receipt_quantities_must_balance(admin, catalog, users):
    po_less = admin.execute("""INSERT INTO deliveries (delivery_reference, source, supplier_id, status, direct_reason, created_by)
                               VALUES ('DR-2026-901', 'Direct stock in', %s, 'Pending', 'test', %s) RETURNING delivery_id""",
                            (catalog["supplier"]["supplier_id"], users["owner"]["user_id"])).fetchone()
    with pytest.raises(psycopg.errors.CheckViolation):
        admin.execute("""INSERT INTO delivery_inspections (delivery_id, product_id, ordered_qty, accepted_qty, damaged_qty, missing_qty)
                         VALUES (%s, %s, 10, 5, 1, 1)""", (po_less["delivery_id"], catalog["products"]["DOG-001"]["product_id"]))


def test_init_db_is_idempotent(database, capsys):
    import conftest
    init_db = conftest._load_init_db()
    import config
    saved = config.Config.DB_NAME
    config.Config.DB_NAME = database
    try:
        with psycopg.connect(host=TestConfig.DB_HOST, port=TestConfig.DB_PORT, dbname=database,
                             user=conftest.ADMIN_USER, password=conftest.ADMIN_PASSWORD) as c:
            init_db.apply_schema(c)
    finally:
        config.Config.DB_NAME = saved
    assert "already applied" in capsys.readouterr().out


def test_no_secrets_in_source():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    suspicious = []
    for path in list(root.glob("*.py")) + list(root.glob("routes/*.py")) + list(root.glob("services/*.py")) + \
            list(root.glob("static/js/**/*.js")) + list(root.glob("templates/**/*.html")):
        text = path.read_text(encoding="utf-8", errors="ignore").lower()
        if "jeolee" in text or "pawpetshop" in text or "sandbox_pw" in text:
            suspicious.append(str(path))
    assert suspicious == []
