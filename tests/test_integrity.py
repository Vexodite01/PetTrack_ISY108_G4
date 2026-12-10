"""Rollback on mid-operation failure, repeated submissions, and persistence across restarts."""
from services.common import today_manila

from conftest import OWNER_EMAIL, OWNER_PW, ApiClient, reconciled, stock


def counts(admin):
    return admin.execute("""SELECT (SELECT COUNT(*) FROM deliveries WHERE status = 'Received') AS received,
                                   (SELECT COUNT(*) FROM delivery_inspections) AS inspections,
                                   (SELECT COUNT(*) FROM defect_logs) AS defects,
                                   (SELECT COUNT(*) FROM stock_movements) AS movements,
                                   (SELECT status FROM purchase_orders LIMIT 1) AS po_status""").fetchone()


def test_receipt_rolls_back_completely_when_a_late_step_fails(owner, catalog, admin, monkeypatch):
    from services import procurement
    from test_procurement import make_po, receive_body
    po = make_po(owner, catalog)
    owner.post(f"/api/orders/{po['po_id']}/approve")
    owner.post(f"/api/orders/{po['po_id']}/send")            # V5.1: must be marked as sent first
    before = counts(admin)
    real_audit = procurement.audit

    def failing_audit(conn, user, action, *a, **kw):
        if action.startswith("delivery."):          # the very last step of the receipt transaction
            raise RuntimeError("simulated failure after stock was updated")
        return real_audit(conn, user, action, *a, **kw)
    monkeypatch.setattr(procurement, "audit", failing_audit)
    r = owner.post(f"/api/orders/{po['po_id']}/receive",
                   receive_body(po, catalog, [("DOG-001", 8, 1, 1), ("CAT-001", 24, 0, 0)]))
    assert r.status_code == 500
    assert "simulated" not in r.get_data(as_text=True)          # internal errors are not shown to users
    assert counts(admin) == before                               # nothing half-saved
    assert stock(admin, "DOG-001") == 20 and stock(admin, "CAT-001") == 5 and reconciled(admin)
    monkeypatch.setattr(procurement, "audit", real_audit)
    r = owner.post(f"/api/orders/{po['po_id']}/receive",
                   receive_body(po, catalog, [("DOG-001", 8, 1, 1), ("CAT-001", 24, 0, 0)]))
    assert r.status_code in (200, 201)                           # the same receipt can then be completed once


def test_sale_rolls_back_when_ledger_write_fails(staff, catalog, admin, monkeypatch):
    from services import inventory

    def broken(*a, **kw):
        raise RuntimeError("ledger unavailable")
    monkeypatch.setattr(inventory, "apply_movement", broken)
    r = staff.post("/api/sales", {"product_id": catalog["products"]["DOG-001"]["product_id"], "quantity": 2,
                                  "unit_price": "850"})
    assert r.status_code == 500
    assert admin.execute("SELECT COUNT(*) AS n FROM sales").fetchone()["n"] == 0
    assert stock(admin, "DOG-001") == 20


def test_repeated_incident_submission_creates_one_record(staff, catalog, admin):
    body = {"product_id": catalog["products"]["DOG-001"]["product_id"], "quantity": 2, "issue_type": "Expired",
            "incident_date": today_manila().isoformat(), "request_id": "0b7e6a52-1c33-4f0e-9d7c-5a2b8e1f4c90"}
    first = staff.post("/api/defects", body).get_json()["data"]
    second = staff.post("/api/defects", body).get_json()["data"]
    assert first["defect_id"] == second["defect_id"]
    assert admin.execute("SELECT COUNT(*) AS n FROM defect_logs").fetchone()["n"] == 1
    assert stock(admin, "DOG-001") == 18 and reconciled(admin)


def test_records_persist_after_app_restart(owner, catalog):
    from app import create_app
    from config import TestConfig
    owner.post("/api/products", {"sku": "AQU-777", "product_name": "Test Aquarium Gravel", "category": "Aquarium",
                                 "unit_cost": "50", "unit_price": "80", "minimum_stock": 2, "quantity_in_stock": 4})
    restarted = create_app(TestConfig)                           # a brand-new application instance
    client = ApiClient(restarted.test_client())
    client.login(OWNER_EMAIL, OWNER_PW)
    rows = client.get("/api/products?q=AQU-777").get_json()["data"]["list"]["rows"]
    assert [r["product_name"] for r in rows] == ["Test Aquarium Gravel"]


def test_database_outage_shows_setup_page_without_details(database):
    from app import create_app
    from config import TestConfig

    class Offline(TestConfig):
        DB_PORT = 1                                              # nothing listens here
        DB_CONNECT_TIMEOUT = 2
    client = create_app(Offline).test_client()
    with client.session_transaction() as s:                     # a signed-in browser: every request reads the DB
        s.update(user_id=1, session_version=1, last_seen=9e12, login_at=9e12)
    r = client.get("/overview")
    assert r.status_code == 503
    body = r.get_data(as_text=True)
    assert "Database unavailable" in body and "connection refused" not in body.lower()
    api = client.get("/api/products", headers={"Accept": "application/json"})
    assert api.status_code == 503 and "cannot reach the database" in api.get_json()["error"]
